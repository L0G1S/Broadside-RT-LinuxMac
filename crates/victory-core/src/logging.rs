//! One tracing setup for every binary.
//!
//! Filter with `VICTORY_LOG` (falls back to `RUST_LOG`), e.g.
//! `VICTORY_LOG=victory_loader=trace,info`. Debug and trace output exist
//! only in builds with the `diagnostics` feature; a plain release build
//! logs info and above whatever the filter asks for.
//!
//! `VICTORY_LOG_FILE=<path>`: every line is added to that file too, without
//! colours (`victory play` names one for each start).
//!
//! Lines are written by a thread of their own: the thread that logs only
//! hands its formatted line over. Written where they were logged, every line
//! was a write to the console's pipe on that thread, which a launcher that
//! reads the pipe line by line (`play-foxhound.ps1`) held up when it fell
//! behind: the submitting thread and the title's threads stood in a log
//! call, and the frames' statistics, some eighty lines every five seconds,
//! were a hitch of 30-40 ms in every five-second window (RTX 5060 Laptop,
//! Ryzen 7 H 260). A line that finds the queue full is dropped and counted,
//! never waited for. `VICTORY_LOG_SYNC=1`: written where they are logged,
//! as before.
//!
//! [`drain`] waits, for a time it is given, until what was handed over before
//! the call is written: for an end that wants the log's last lines in the file.

use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::OnceLock;
use std::sync::mpsc::{Receiver, SyncSender, TrySendError};
use std::time::{Duration, Instant};
use tracing_subscriber::EnvFilter;
use tracing_subscriber::filter::LevelFilter;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::util::SubscriberInitExt;

/// The most verbose level this build can log.
const CAP: LevelFilter = if cfg!(feature = "diagnostics") {
    LevelFilter::TRACE
} else {
    LevelFilter::INFO
};

/// Lines waiting for the writing thread at most.
const QUEUE: usize = 16_384;

/// Lines dropped because the queue was full, since the last time that was said.
static DROPPED: AtomicU64 = AtomicU64::new(0);

/// Where a line goes.
#[derive(Clone, Copy)]
enum To {
    Console,
    File,
    /// Not a line: a mark that [`drain`] puts in the queue behind the lines handed over so far.
    /// The writing thread, when it gets to it, has written all that came before (the queue
    /// is in order), and says so in [`Marks::reached`].
    Mark(u64),
}

/// The marks [`drain`] puts in the queue, and the last one the writing thread got to.
struct Marks {
    /// The number of the last mark made.
    made: AtomicU64,
    /// The highest number of a mark the writing thread has been to (all before it is written).
    reached: AtomicU64,
}

impl Marks {
    const fn new() -> Self {
        Self { made: AtomicU64::new(0), reached: AtomicU64::new(0) }
    }
}

static MARKS: Marks = Marks::new();

/// The queue of the writing thread, for [`drain`]: set when it was started; unset with
/// `VICTORY_LOG_SYNC=1` (nothing is queued then) and before [`init`].
static WRITER: OnceLock<SyncSender<(To, Vec<u8>)>> = OnceLock::new();

/// What [`drain`] found when it returned.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Drained {
    /// Every line handed over before the call is written (or there is no writing thread:
    /// nothing was queued).
    Written { waited: Duration },
    /// The limit passed first: the writing thread had not got to the end of the queue, being
    /// behind, or stuck in a write that does not return (a console nobody reads).
    Limit { waited: Duration },
}

impl Drained {
    /// Whether the lines are written.
    pub fn is_written(self) -> bool {
        matches!(self, Drained::Written { .. })
    }
}

/// Waits until every line logged before this call is written, or `limit` has passed,
/// whichever comes first, and says which.
///
/// For the thread that ends the process, once, so that the log's last lines are in the file when
/// the process is gone (the writing thread's queue is otherwise emptied by nothing that waits for
/// it). It blocks the thread that calls it for up to `limit`, so it is never called on a thread
/// the title waits for (the one that presents, a title's own): a thread of ours that does the end.
/// It takes no lock and holds none, may be called from several threads, and puts one mark in the
/// queue, behind the lines already there: nothing is added to the cost of a line. A line logged
/// from another thread after the call began may or may not be written when it returns. Not called
/// from the writing thread itself (it never logs). Before [`init`], and with `VICTORY_LOG_SYNC=1`,
/// it answers at once: nothing is queued.
pub fn drain(limit: Duration) -> Drained {
    match WRITER.get() {
        Some(queue) => drain_through(queue, &MARKS, limit),
        None => Drained::Written { waited: Duration::ZERO },
    }
}

/// [`drain`] on the queue and marks it is given (the process's own, or a test's).
fn drain_through(queue: &SyncSender<(To, Vec<u8>)>, marks: &Marks, limit: Duration) -> Drained {
    let began = Instant::now();
    let over = |began: Instant| began.elapsed() >= limit;
    let id = marks.made.fetch_add(1, Ordering::AcqRel) + 1;
    // A full queue is the writing thread being behind: tried again until the limit.
    loop {
        match queue.try_send((To::Mark(id), Vec::new())) {
            Ok(()) => break,
            Err(TrySendError::Disconnected(_)) => return Drained::Limit { waited: began.elapsed() },
            Err(TrySendError::Full(_)) if over(began) => return Drained::Limit { waited: began.elapsed() },
            Err(TrySendError::Full(_)) => std::thread::sleep(Duration::from_millis(1).min(limit)),
        }
    }
    while marks.reached.load(Ordering::Acquire) < id {
        if over(began) {
            return Drained::Limit { waited: began.elapsed() };
        }
        std::thread::sleep(Duration::from_millis(1).min(limit));
    }
    Drained::Written { waited: began.elapsed() }
}

/// A formatted line on its way to the writing thread: sent when the layer is
/// done writing it (dropped).
struct Line {
    to: To,
    bytes: Vec<u8>,
    queue: SyncSender<(To, Vec<u8>)>,
}

impl Write for Line {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        self.bytes.extend_from_slice(buf);
        Ok(buf.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

impl Drop for Line {
    fn drop(&mut self) {
        if self.bytes.is_empty() {
            return;
        }
        let bytes = std::mem::take(&mut self.bytes);
        if let Err(TrySendError::Full(_) | TrySendError::Disconnected(_)) = self.queue.try_send((self.to, bytes)) {
            DROPPED.fetch_add(1, Ordering::Relaxed);
        }
    }
}

/// Makes a [`Line`] for each event, for one destination.
struct Queued {
    to: To,
    queue: SyncSender<(To, Vec<u8>)>,
}

impl<'a> tracing_subscriber::fmt::MakeWriter<'a> for Queued {
    type Writer = Line;
    fn make_writer(&'a self) -> Line {
        Line { to: self.to, bytes: Vec::with_capacity(256), queue: self.queue.clone() }
    }
}

/// The writing thread: lines in the order they were handed over, to the
/// console and the file; a note of lines dropped, when there were some.
fn write_lines<C: Write>(lines: Receiver<(To, Vec<u8>)>, mut console: C, mut file: Option<std::fs::File>, marks: &Marks) {
    while let Ok((to, bytes)) = lines.recv() {
        match to {
            To::Console => {
                let _ = console.write_all(&bytes);
            }
            To::File => {
                if let Some(file) = file.as_mut() {
                    let _ = file.write_all(&bytes);
                }
            }
            To::Mark(id) => {
                marks.reached.fetch_max(id, Ordering::AcqRel);
            }
        }
        let dropped = DROPPED.swap(0, Ordering::Relaxed);
        if dropped > 0 {
            let note = format!("[log] {dropped} lines dropped: the writing thread fell behind\n");
            let _ = console.write_all(note.as_bytes());
            if let Some(file) = file.as_mut() {
                let _ = file.write_all(note.as_bytes());
            }
        }
    }
}

pub fn init(default_level: &str) {
    let filter = std::env::var("VICTORY_LOG")
        .or_else(|_| std::env::var("RUST_LOG"))
        .ok()
        .and_then(|v| EnvFilter::try_new(v).ok())
        .unwrap_or_else(|| EnvFilter::new(default_level));
    // (Opened again right after it was made: a virus scanner may hold a new
    // file for a moment, so a refusal is tried again a few times.)
    let open = |path: &std::ffi::OsString| {
        let mut tries = 0;
        loop {
            match std::fs::OpenOptions::new().create(true).append(true).open(path) {
                Ok(file) => return Some(file),
                Err(_) if tries < 20 => {
                    tries += 1;
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                Err(e) => {
                    eprintln!("VICTORY_LOG_FILE: no log file ({e}); this run logs to this window only");
                    return None;
                }
            }
        }
    };
    let file = std::env::var_os("VICTORY_LOG_FILE").filter(|path| !path.is_empty()).and_then(|path| open(&path));
    let sync = std::env::var_os("VICTORY_LOG_SYNC").is_some_and(|v| v == "1");
    if !sync {
        let (queue, lines) = std::sync::mpsc::sync_channel::<(To, Vec<u8>)>(QUEUE);
        let has_file = file.is_some();
        let writer_file = file;
        let started = std::thread::Builder::new()
            .name("victory-log".to_owned())
            .spawn(move || write_lines(lines, std::io::stderr(), writer_file, &MARKS))
            .is_ok();
        if started {
            let _ = WRITER.set(queue.clone());
            let file_layer = has_file.then(|| {
                tracing_subscriber::fmt::layer()
                    .with_target(true)
                    .with_ansi(false)
                    .with_writer(Queued { to: To::File, queue: queue.clone() })
            });
            let _ = tracing_subscriber::registry()
                .with(CAP)
                .with(filter)
                .with(tracing_subscriber::fmt::layer().with_target(true).with_writer(Queued { to: To::Console, queue }))
                .with(file_layer)
                .try_init();
            return;
        }
        // No thread for the lines: written where they are logged after all
        // (the file was handed to the thread that did not start).
        let file = std::env::var_os("VICTORY_LOG_FILE").filter(|path| !path.is_empty()).and_then(|path| open(&path));
        init_sync(filter, file);
        return;
    }
    init_sync(filter, file);
}

/// Lines written where they are logged (`VICTORY_LOG_SYNC=1`), as before.
fn init_sync(filter: EnvFilter, file: Option<std::fs::File>) {
    let file = file.map(|file| {
        tracing_subscriber::fmt::layer()
            .with_target(true)
            .with_ansi(false)
            .with_writer(std::sync::Mutex::new(file))
    });
    let _ = tracing_subscriber::registry()
        .with(CAP)
        .with(filter)
        .with(tracing_subscriber::fmt::layer().with_target(true).with_writer(std::io::stderr))
        .with(file)
        .try_init();
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    /// A writing thread of the kind `init` starts, on a queue and marks of the test's own, with a
    /// console that is whatever the test gives and a file in a folder of the test's own.
    struct Rig {
        queue: SyncSender<(To, Vec<u8>)>,
        marks: &'static Marks,
        file: std::path::PathBuf,
        _dir: tempfile::TempDir,
        writer: Option<std::thread::JoinHandle<()>>,
    }

    impl Rig {
        fn new<C: Write + Send + 'static>(console: C) -> Self {
            let dir = tempfile::tempdir().unwrap();
            let path = dir.path().join("run.log");
            let file = std::fs::OpenOptions::new().create(true).append(true).open(&path).unwrap();
            let (queue, lines) = std::sync::mpsc::sync_channel(QUEUE);
            let marks: &'static Marks = Box::leak(Box::new(Marks::new()));
            let writer = std::thread::spawn(move || write_lines(lines, console, Some(file), marks));
            Rig { queue, marks, file: path, _dir: dir, writer: Some(writer) }
        }

        fn line(&self, to: To, text: &str) {
            self.queue.try_send((to, text.as_bytes().to_vec())).unwrap();
        }

        fn drain(&self, limit: Duration) -> Drained {
            drain_through(&self.queue, self.marks, limit)
        }

        fn written(&self) -> String {
            std::fs::read_to_string(&self.file).unwrap()
        }
    }

    impl Drop for Rig {
        fn drop(&mut self) {
            // The thread ends when every sender is gone: this one, the only one.
            let (dead, _) = std::sync::mpsc::sync_channel(1);
            drop(std::mem::replace(&mut self.queue, dead));
            if let Some(writer) = self.writer.take() {
                let _ = writer.join();
            }
        }
    }

    /// A console that is slow, and keeps what it was given.
    struct Slow(Arc<Mutex<Vec<u8>>>);

    impl Write for Slow {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            std::thread::sleep(Duration::from_millis(5));
            self.0.lock().unwrap().extend_from_slice(buf);
            Ok(buf.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    /// A console that takes no byte until it is let: the pipe of a launcher nobody reads
    /// (the case the writing thread exists for). Let go by the sender's end going, and in any case
    /// after five seconds, so that a test that fails ends instead of standing.
    struct Stuck(std::sync::mpsc::Receiver<()>);

    impl Write for Stuck {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            let _ = self.0.recv_timeout(Duration::from_secs(5));
            Ok(buf.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    /// What was handed over before the call is in the file when it returns, however slow the
    /// console beside it is, and the answer says so.
    #[test]
    fn the_queued_lines_are_in_the_file_when_drain_returns() {
        let seen = Arc::new(Mutex::new(Vec::new()));
        let rig = Rig::new(Slow(seen.clone()));
        let mut want = String::new();
        for n in 0..40 {
            let text = format!("line {n}\n");
            rig.line(To::Console, &text);
            rig.line(To::File, &text);
            want.push_str(&text);
        }
        let answer = rig.drain(Duration::from_secs(20));
        assert!(answer.is_written(), "{answer:?}");
        assert_eq!(rig.written(), want);
        assert_eq!(String::from_utf8(seen.lock().unwrap().clone()).unwrap(), want);
        // nothing queued: at once; and again after more lines
        assert!(rig.drain(Duration::from_secs(20)).is_written());
        rig.line(To::File, "last\n");
        assert!(rig.drain(Duration::from_secs(20)).is_written());
        assert!(rig.written().ends_with("39\nlast\n"));
    }

    /// With a console that takes no byte, the call returns at its limit, says it did not get there,
    /// and does not hang; let go, the thread catches up and a later call is answered with the
    /// lines written.
    #[test]
    fn a_console_that_takes_no_byte_costs_the_limit_and_no_more() {
        let (free, held) = std::sync::mpsc::channel();
        let rig = Rig::new(Stuck(held));
        rig.line(To::Console, "stuck\n");
        rig.line(To::File, "behind it\n");
        let began = Instant::now();
        let answer = rig.drain(Duration::from_millis(150));
        let took = began.elapsed();
        assert!(matches!(answer, Drained::Limit { .. }), "{answer:?}");
        assert!(took >= Duration::from_millis(150) && took < Duration::from_secs(10), "{took:?}");
        assert_eq!(rig.written(), "", "the file's line is behind the console's in the one queue");
        // a limit of nothing is an answer too, not a wait
        assert!(matches!(rig.drain(Duration::ZERO), Drained::Limit { .. }));
        drop(free);
        let answer = rig.drain(Duration::from_secs(20));
        assert!(answer.is_written(), "{answer:?}");
        assert_eq!(rig.written(), "behind it\n");
    }

    /// A full queue is waited on for the limit too: the mark cannot be put in.
    #[test]
    fn a_full_queue_is_the_limit_as_well() {
        let (queue, _lines) = std::sync::mpsc::sync_channel(1);
        queue.try_send((To::File, b"x".to_vec())).unwrap();
        let marks = Marks::new();
        let began = Instant::now();
        let answer = drain_through(&queue, &marks, Duration::from_millis(50));
        assert!(matches!(answer, Drained::Limit { .. }), "{answer:?}");
        assert!(began.elapsed() < Duration::from_secs(10));
        // and one whose thread is gone is no wait at all
        let (queue, lines) = std::sync::mpsc::sync_channel(1);
        drop(lines);
        assert!(matches!(drain_through(&queue, &marks, Duration::from_secs(60)), Drained::Limit { .. }));
    }

    /// Before `init` there is no queue: nothing is waited for.
    #[test]
    fn without_a_writing_thread_there_is_nothing_to_wait_for() {
        // (Other tests of this program may have started a logger; none of them does.)
        assert!(WRITER.get().is_none());
        assert_eq!(drain(Duration::from_secs(60)), Drained::Written { waited: Duration::ZERO });
    }
}
