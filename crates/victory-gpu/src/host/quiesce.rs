//! The orderly end's quiet card: `VICTORY_ORDERLY_END=1` ([`on`]; off by default).
//!
//! The process ends by `TerminateProcess` (victory-hle's `lifecycle::end`: a closed window, a time
//! limit, a restart from the F1 menu), and until now with whatever was on its way: lists queued for
//! the card, a present, a driver compile in flight. On this PC, processes killed in the middle of
//! work on the card were followed by GPU faults. With the switch the ending thread calls
//! [`quiesce`] first: it closes the doors through which work of ours reaches the card, waits within
//! limits for what is already out, and the process then ends exactly as before.
//!
//! What it does not give: the device is still not released and the process still leaves by
//! `TerminateProcess`, but with nothing of ours running on the card that we can see, nobody able
//! to submit and nobody of ours compiling. A real release (every reference dropped in order, every
//! thread joined) is a project of its own, and `process::exit` was given up because the unloading
//! hung with Streamline (`menu.rs`). Whether a quiet, unreleased device is harmless at the end on
//! this driver is not known: a run must show it.
//!
//! Where the bytes are: none move here. No buffer is read, copied or sent; the only things put on
//! a queue are fence signals of our own.
//!
//! # The plan
//!
//! Thread: the ending thread of ours (one of `end_title`'s two, under its lock), never the
//! presenting thread (the F1 menu runs on it under `Host.presenter`, which step 1 takes) and never
//! a title thread. From step 1 on frames stand, and the title's watchdog ends a run whose frame
//! stands 30 s: the limits together stay well under that ([`Limits`]).
//!
//! The steps, in the frame path's own order of locks and no other (`presenter`, then `submitted`,
//! then under it what was handed over, then `QUEUE_ORDER`). The ids are those of the inventory
//! this plan was made from, a note of the work and not in the tree, which lists every place of
//! the crate that puts work on a queue (S), presents (P) or makes a pipeline (C), and the holes
//! (H) no lock covers; each row says in words what it is:
//!
//! | # | step | how | limit | answers |
//! |---|------|-----|-------|---------|
//! | 1 | `Host.presenter` | taken and kept | card | P1: every present, the swap chain's work on the drawing queue |
//! | 2 | `Host.submitted` | taken and kept | card | S1, S2, S5, S9, S19: every submission through `Host::submit`; S27, the tile mappings its steps make |
//! | 3 | handed to a sender: `SENDS` sent, then the send thread idle | waited for, each | card | H4 (S4, S6) and H3 (S3): neither sender takes a lock |
//! | 4 | `LINE` empty and not settling | waited for on `LINE_LANDED` | card | H1 (S7, S8): the relay never takes `submitted` |
//! | 5 | `QUEUE_ORDER` | taken and kept | card | S8 once more: a relay whose line did not land in time |
//! | 6 | `ASIDE.state` | taken and kept | card | H6 (S25, S26): the new-memory barrier's copy queue |
//! | 7 | the two gates closed | no wait | | from here on no entry: H2, H5, H7, S20, S21 |
//! | 8 | work beside the doors out | waited for (a count) | card | H2 the counters' read, H7 the neutral texture's pass, S21 an upload ahead, S20 a send of the card-awake thread |
//! | 9 | a fence of our own on each queue | waited for, an event of its own | card | what the card still runs: the drawing queue, the relay's copy queue (S7), the card-awake queue (S20) |
//! | 10 | pipeline creations in flight out | waited for (a count) | compiles | H5: C1 to C5 and the first-use passes |
//!
//! "card" is one limit for steps 1 to 9 together, "compiles" another for step 10; the log's own
//! is the caller's. A limit that runs out is said in the log with its step and its milliseconds,
//! the result is "not drained", and the end goes on: the steps behind it are still tried with what
//! is left of the limit (nothing, so each is tried once), since every door that does close is one
//! less in flight. Nothing waits longer, nothing is tried again, and no wait here is without a
//! limit: none of the frame path's own waits is called (`relay_wait`, `settle`, `wait_host_fence`,
//! `wait_sent`, `send_thread::wait_idle` have none), and `Host.event` is not used (it is for use
//! under `submitted` by the frame path).
//!
//! Why the order cannot deadlock with the frame path: steps 1 and 2 are the present's own order.
//! The waits of 3 and 4 are made holding `presenter` and `submitted`, as the present and
//! `Host::settle` make them: the threads waited for take neither lock. `QUEUE_ORDER` comes only after the line (the relay wants it to
//! land, so taken before, the closer would wait for a landing it prevents). `ASIDE.state` is a
//! leaf: under it only the device and its copy queue are called. The gates close after the locks
//! are held: closed before, a thread that holds `presenter` or `submitted` could come to a gate and
//! stand there with the lock the closer is waiting for. The counts of 8 and 10 are held only
//! across driver calls and a wait for the card, never across a lock of ours.
//!
//! # The holes, and how each is decided
//!
//! - H1, the relay (`victory-relay`, on by default): it can only be waited for. Step 4, then step 5
//!   so that a line that did not land in time can put nothing more on the drawing queue. With
//!   `VICTORY_RELAY=0` there is no relay; flights still in the line are run by the card (step 9
//!   waits for that) and their copy back into title memory, CPU work, is dropped with the process.
//! - The submitting thread of ours (`victory-submit`: `VICTORY_THIN=1` of the launchers'
//!   settings, or `VICTORY_ASYNC_SUBMIT=1`) sends and presents through the same two locks, so
//!   steps 1 and 2 stop it as they stop a title thread. What it holds queued and has not sent is
//!   never sent: dropped, not in flight.
//! - H2, the relocation counters' read (`Host::read_defrag_counters`): moved and gated. With the
//!   switch `end_title` no longer calls it on its caller's thread (the title's window thread, or
//!   the presenting thread) but on the first of its own two threads, where the other one's
//!   deadline bounds it: a card that does not answer can no longer hold the end. It is counted
//!   through the gate of step 8 and not started once the end has begun.
//! - H5, creations: a count of creations in flight with entry refused once the closing has begun
//!   ([`creating`]), at the places every pipeline of the title passes: the library's load and the
//!   driver's create in `library::pipeline` (C1 to C3 and the twin, on a worker or inline on a
//!   title's recording thread), the retry (C4) and the root signature (C5); at the root
//!   signatures that give the static samplers their places (C6, `pipeline/samplers.rs`); and at
//!   the first-use passes that are on by default or in the launchers' settings (C7 to C10, C13,
//!   C14, C16 to C19, C21). Entered after the compile permit, so a compile that waits for memory
//!   is not counted, and when it gets its permit after the closing it stands at the gate and
//!   never starts. (C6 is on by default, `VICTORY_SAMPLER_ORDER`: the inventory had it under the
//!   sampler table's switch, which makes nothing of its own. That switch only changes the form
//!   of the title's root signatures, and every launcher sets it.)
//! - H6, the new-memory barrier: not a hole, its lock exists and is taken (step 6). Its copy
//!   queue needs no fence: whoever held the lock waited for its own work before letting go.
//! - H7, the neutral texture's one-time pass on a queue of its own: counted through the gate of
//!   step 8 from before its list goes out until its own wait is over.
//! - Uploads ahead and the card-awake thread are off in the code and on in the launcher's settings
//!   (`victory play`), so they are covered as defaults are: an upload worker's copy is counted
//!   through the gate of step 8 (it waits for its own fence inside), and the card-awake thread's
//!   sends pass the same gate without ever standing at it, its queue kept for a fence in step 9.
//! - H3, the send thread (`VICTORY_SEND_THREAD=1`, which the launchers' fast settings have): it
//!   takes no lock, so it is waited for, in step 3, until it has sent all that was handed over
//!   (`send_thread::idle`); nothing more is handed over once `submitted` is held. Its jobs'
//!   flights are in the line too, so with the relay step 4 waits for them a second time.
//! - H4, the split sender: step 3. The upload queue (`VICTORY_UPLOAD_QUEUE`) is sent to under
//!   the doors or by the split sender, and the drawing queue waits on its fence: steps 3 and 9.
//! - H8, H9 and the rest that is off by default and that no launcher of the tree sets: said in
//!   the log when the switch is on, and the result is then "not drained" rather than a claim
//!   ([`not_covered`]; a test reads the launchers' texts and fails when one of them passes a
//!   switch named there). The image's threads and queue, the in-place probe's census; the
//!   hardware ray tracing's first making (a queue and four passes of its own at the start,
//!   `rt.rs`) while it is not seen to be over: a start without a ray tracing choice never meets
//!   that, and one with it only until the first making is done, or for good where it failed. The fences of H9's CPU signallers are waited for by the drawing queue:
//!   if they stop, step 9 meets its limit and says so.
//!
//! # A thread at a gate
//!
//! A thread that comes to a closed gate stands there: a creation or a pass that must not start
//! cannot be answered with a pipeline or a texture, and failing it would end the run by another
//! door. That thread may be the title's (a recording thread making a pipeline inline). It is a
//! title thread stalled, which the rules forbid, and it is allowed here only because the process
//! ends within the limits. A gate is closed by [`quiesce`] alone and opened again if its result is
//! ever dropped, so no thread stands at one when no end is under way; with the switch unset the
//! gates are not looked at at all.
//!
//! # What "drained" means, and what it cannot see
//!
//! [`Quiesced::drained`] says that every step above was done within its limit and that no switch
//! is on whose work this file cannot see. It does not say the card is idle. Not seen from here:
//!
//! - what the libraries do by themselves: Streamline's and FidelityFX's frame generation, which
//!   put work on the drawing queue or on queues of their own after `Present` has returned, and
//!   the driver's compile and cache threads;
//! - the first-use pass of the upscaler's fallback, in a file this change left alone: it is made
//!   on a recording thread the first time DLSS takes no upscaling on a context made smaller than
//!   asked, and its caller only queues the work for that thread, so a gate there counts nothing;
//! - calls that only make or free the card's memory on a title's thread: they put nothing on a
//!   queue, and their wait for the mapping is the barrier of step 6;
//! - the library's store of a pipeline just made and its periodic save: calls into the driver
//!   that compile nothing (a save cut short leaves the old file);
//! - a tile mapping (S27) made outside a submission, if there is such a caller: the inventory
//!   has them under `submitted` from the comments, and not every caller was read;
//! - whether the card's driver completes a fence only after all that was put on the queue
//!   before it: it must by Direct3D 12's rules; for vkd3d-proton that is assumed, not read.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Condvar, Mutex, MutexGuard, OnceLock, TryLockError};
use std::time::{Duration, Instant};

use windows::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
use windows::Win32::Graphics::Direct3D12::{D3D12_FENCE_FLAG_NONE, ID3D12CommandQueue, ID3D12Device, ID3D12Fence};
use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject};

/// `VICTORY_ORDERLY_END=1` (off by default, read once; for the Linux launcher to set, with
/// `VICTORY_RESTART_FILE`): before the process ends, the ending thread closes the doors of the
/// card and waits within limits for what is out ([`quiesce`]), empties the log's queue and
/// completes a restart's request ([`complete_request`]); every end that goes through the title's
/// suspend does so (a closed window, a time limit, the F1 menu's restart by file), not only a
/// restart. Unset, every end is as it was, and nothing of this file runs but this read where a
/// gate is passed.
pub fn on() -> bool {
    crate::asked_for!("VICTORY_ORDERLY_END")
}

/// How long the orderly end may wait, at most.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Limits {
    /// Steps 1 to 9 together: the locks, what was handed over, the fences.
    pub door_and_card: Duration,
    /// Step 10: the pipeline creations in flight.
    pub compiles: Duration,
    /// The log's queue, emptied by the caller after [`quiesce`] (`victory_core::logging::drain`).
    pub log: Duration,
}

impl Limits {
    /// The first limits. Guesses, all three: no run on the card has shown yet how long a door, a
    /// fence or a compile in flight takes at an end. 14 s together, of the 30 s after which the
    /// title's watchdog ends a run whose frame stands.
    pub const GUESSED: Limits =
        Limits { door_and_card: Duration::from_secs(2), compiles: Duration::from_secs(10), log: Duration::from_secs(2) };

    /// What the three may come to at most, whatever is asked for: frames stand from step 1 on,
    /// and the watchdog's 30 s must not be reached by the end itself.
    const MOST: Duration = Duration::from_secs(25);

    /// The limits of this run: [`Limits::GUESSED`], or `VICTORY_ORDERLY_END_MS=<door and
    /// card>,<compiles>,<log>` in milliseconds (read once), for trying other guesses on the card
    /// without a new build. Not three numbers, or more than 25 s together: said, and the guesses.
    pub fn of_this_run() -> Limits {
        static LIMITS: OnceLock<Limits> = OnceLock::new();
        *LIMITS.get_or_init(|| match std::env::var("VICTORY_ORDERLY_END_MS") {
            Ok(text) => Limits::parse(&text).unwrap_or_else(|| {
                tracing::warn!(
                    value = %text,
                    "VICTORY_ORDERLY_END_MS is not three numbers of milliseconds that come to 25 s at most; the first limits are kept"
                );
                Limits::GUESSED
            }),
            Err(_) => Limits::GUESSED,
        })
    }

    fn parse(text: &str) -> Option<Limits> {
        let mut ms = text.split(',').map(|n| n.trim().parse::<u64>().ok().map(Duration::from_millis));
        let limits = Limits { door_and_card: ms.next()??, compiles: ms.next()??, log: ms.next()?? };
        (ms.next().is_none() && limits.together() <= Self::MOST).then_some(limits)
    }

    /// The longest the end can take for its waits.
    pub fn together(&self) -> Duration {
        self.door_and_card + self.compiles + self.log
    }
}

/// How often a wait that has no wake-up of its own looks again (a state told on a condition
/// variable is looked at once more in case a telling was missed; a lock is tried in bursts this
/// far apart).
const LOOK_AGAIN: Duration = Duration::from_millis(1);

/// The tries of a lock in one burst ([`lock_by`]).
const TRIES: u32 = 256;

/// How a step ended.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum How {
    /// Taken, or come, within the limit.
    Done,
    /// The limit ran out first.
    Limit,
    /// It could not be asked at all, and why (a fence the device refused, a device removed).
    Failed(String),
    /// Nothing of this kind in this run, and why: nothing to wait for.
    NotNeeded(&'static str),
}

/// A step of [`quiesce`], as it went.
#[derive(Clone, Debug)]
pub struct Step {
    pub name: &'static str,
    pub how: How,
    pub waited: Duration,
}

/// The names of the steps, as the log has them.
pub mod step {
    pub const PRESENT: &str = "the present's lock";
    pub const SUBMISSION: &str = "the submission lock";
    pub const SENDS: &str = "published submissions sent";
    pub const SEND_THREAD: &str = "the send thread idle";
    pub const LINE: &str = "the relay's line landed";
    pub const ORDER: &str = "the queue's order";
    pub const BARRIER: &str = "the new-memory barrier";
    pub const DOORS: &str = "the doors";
    pub const BESIDE: &str = "work beside the doors";
    pub const DRAWING: &str = "fence: the drawing queue";
    pub const RELAY_COPY: &str = "fence: the relay's copy queue";
    pub const AWAKE: &str = "fence: the card-awake queue";
    pub const CREATIONS: &str = "pipeline creations";
}

/// Anything kept until the end: a lock's guard, whatever it guards.
trait Kept {}
impl<T: ?Sized> Kept for T {}

/// A lock that every submission (or present, or making of card memory) takes: the closer takes
/// it within its limit and keeps it.
trait Door {
    fn take_by<'a>(&'a self, until: Instant) -> Option<Box<dyn Kept + 'a>>;
}

/// `lock` within the limit. The standard mutex has no lock with a limit, so it is tried: in
/// bursts of [`TRIES`] with a yield between two, [`LOOK_AGAIN`] apart. A try every millisecond
/// alone never got a lock whose holder takes it again at once (the first run of
/// `the_closer_takes_the_locks_in_the_frame_paths_order`: 6 s without a single free look at a
/// stand-in that presents back to back); the bursts look some hundred times in the time such a
/// holder needs to come round. A poisoned lock is taken as the frame path takes it. All of it
/// is made holding the doors already taken, which other threads need every frame: that is the
/// closing itself, at the end and never before.
fn lock_by<T>(lock: &Mutex<T>, until: Instant) -> Option<MutexGuard<'_, T>> {
    loop {
        for _ in 0..TRIES {
            match lock.try_lock() {
                Ok(held) => return Some(held),
                Err(TryLockError::Poisoned(held)) => return Some(held.into_inner()),
                Err(TryLockError::WouldBlock) => std::thread::yield_now(),
            }
        }
        if Instant::now() >= until {
            return None;
        }
        std::thread::sleep(LOOK_AGAIN);
    }
}

impl<T> Door for Mutex<T> {
    fn take_by<'a>(&'a self, until: Instant) -> Option<Box<dyn Kept + 'a>> {
        lock_by(self, until).map(|held| Box::new(held) as Box<dyn Kept + 'a>)
    }
}

/// Something already handed over that finishes by itself: waited for within the limit, never
/// pushed.
pub(super) trait Handed {
    fn done_by(&self, until: Instant) -> bool;
}

/// A state behind a lock, told on a condition variable when it moves: handed over and done when
/// `done` says so of it.
pub(super) struct Told<'a, T> {
    pub(super) state: &'a Mutex<T>,
    pub(super) moved: &'a Condvar,
    pub(super) done: fn(&T) -> bool,
}

impl<T> Handed for Told<'_, T> {
    fn done_by(&self, until: Instant) -> bool {
        let Some(mut state) = lock_by(self.state, until) else {
            return false;
        };
        loop {
            if (self.done)(&state) {
                return true;
            }
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return false;
            }
            // (Looked at again after a short while in any case: not every change of the frame
            // path's states is told on the one variable waited on here.)
            state = self.moved.wait_timeout(state, left.min(20 * LOOK_AGAIN)).unwrap_or_else(|e| e.into_inner()).0;
        }
    }
}

/// A queue of ours: a mark of our own is put behind all that was put on it before, and the card
/// is waited for until it gets there, within the limit. `Ok(false)`: the limit ran out.
trait Fenced {
    fn reached_by(&self, until: Instant) -> Result<bool, String>;
}

/// A queue of the host's device.
struct OnQueue {
    device: ID3D12Device,
    queue: ID3D12CommandQueue,
}

// SAFETY: a D3D12 device and its queues are free-threaded.
unsafe impl Send for OnQueue {}

impl Fenced for OnQueue {
    /// A fence and an event of this call's own (never `Host.event`): the signal goes behind what
    /// the queue holds, and the fence's value is there when the card has run all of that.
    fn reached_by(&self, until: Instant) -> Result<bool, String> {
        // A removed device completes every fence at once with this value (`wait_host_fence`).
        let reached = |fence: &ID3D12Fence| {
            // SAFETY: a plain query of a fence of ours.
            match unsafe { fence.GetCompletedValue() } {
                u64::MAX => Err("the device is removed".to_owned()),
                value => Ok(value >= 1),
            }
        };
        // SAFETY: plain calls on the free-threaded device and queue; the fence and the event are
        // this call's, alive through the wait.
        unsafe {
            let fence: ID3D12Fence = self.device.CreateFence(0, D3D12_FENCE_FLAG_NONE).map_err(|e| format!("no fence: {e}"))?;
            self.queue.Signal(&fence, 1).map_err(|e| format!("the queue took no signal: {e}"))?;
            if reached(&fence)? {
                return Ok(true);
            }
            let event = CreateEventW(None, false, false, None).map_err(|e| format!("no event: {e}"))?;
            if let Err(e) = fence.SetEventOnCompletion(1, event) {
                let _ = CloseHandle(event);
                return Err(format!("the fence took no event: {e}"));
            }
            let left = until.saturating_duration_since(Instant::now()).as_millis().min(u128::from(u32::MAX - 1)) as u32;
            let came = WaitForSingleObject(event, left) == WAIT_OBJECT_0;
            let there = reached(&fence);
            if came {
                let _ = CloseHandle(event);
            } else {
                // The driver may still set the event when the card gets there: neither the
                // event nor the fence is let go in a process that is about to end.
                std::mem::forget(fence);
            }
            there
        }
    }
}

/// Counts what passes it in and out, and lets nothing in once it is closing.
///
/// For work of ours that reaches the card under none of the frame path's locks: the closer
/// cannot take a lock to stop it, so it closes the gate and waits for the count.
struct Gate {
    closing: AtomicBool,
    inside: AtomicUsize,
    /// For the two waits: the closer's for the count, and a refused thread's for an opening.
    told: Mutex<()>,
    moved: Condvar,
}

/// Counted inside a [`Gate`] until dropped (or nothing at all, with the switch unset).
#[must_use = "the passage ends when this is dropped"]
pub struct Inside<'a>(Option<&'a Gate>);

impl Drop for Inside<'_> {
    fn drop(&mut self) {
        if let Some(gate) = self.0 {
            gate.leave();
        }
    }
}

impl Gate {
    const fn new() -> Gate {
        Gate { closing: AtomicBool::new(false), inside: AtomicUsize::new(0), told: Mutex::new(()), moved: Condvar::new() }
    }

    /// In, unless the gate is closing. Counted first and looked at second, as the closer closes
    /// first and counts second: whichever comes first, one of the two sees the other, so nothing
    /// is inside that the closer did not count.
    fn pass(&self) -> Option<Inside<'_>> {
        self.inside.fetch_add(1, Ordering::SeqCst);
        if self.closing.load(Ordering::SeqCst) {
            self.leave();
            return None;
        }
        Some(Inside(Some(self)))
    }

    /// In; a thread that finds the gate closing stands here until it is opened again, which for
    /// the process's own gates is until the process has ended (see "A thread at a gate" above).
    /// This is the one wait of this file without a limit, and it is not the closer's.
    fn enter(&self) -> Inside<'_> {
        loop {
            if let Some(inside) = self.pass() {
                return inside;
            }
            let mut told = self.told.lock().unwrap_or_else(|e| e.into_inner());
            while self.closing.load(Ordering::SeqCst) {
                told = self.moved.wait(told).unwrap_or_else(|e| e.into_inner());
            }
        }
    }

    fn leave(&self) {
        self.inside.fetch_sub(1, Ordering::SeqCst);
        // (Only an end under way has anybody to tell.)
        if self.closing.load(Ordering::SeqCst) {
            let _told = self.told.lock().unwrap_or_else(|e| e.into_inner());
            self.moved.notify_all();
        }
    }

    fn close(&self) {
        self.closing.store(true, Ordering::SeqCst);
    }

    fn open(&self) {
        self.closing.store(false, Ordering::SeqCst);
        let _told = self.told.lock().unwrap_or_else(|e| e.into_inner());
        self.moved.notify_all();
    }
}

impl Handed for Gate {
    /// Whether everything that was inside is out within the limit.
    fn done_by(&self, until: Instant) -> bool {
        let mut told = self.told.lock().unwrap_or_else(|e| e.into_inner());
        loop {
            if self.inside.load(Ordering::SeqCst) == 0 {
                return true;
            }
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return false;
            }
            told = self.moved.wait_timeout(told, left.min(20 * LOOK_AGAIN)).unwrap_or_else(|e| e.into_inner()).0;
        }
    }
}

/// Pipeline creations in flight (step 10).
static MAKING: Gate = Gate::new();

/// Work on a queue under none of the frame path's locks (step 8).
static BESIDE: Gate = Gate::new();

/// Around a driver call that makes or loads a pipeline or a root signature: counted for the
/// orderly end, which waits for those in flight, and not begun once the end is closing the card
/// (the thread then stands here; see "A thread at a gate" in this file's head, and H5). Held
/// across the driver's call only, never across a lock or a wait of ours, with one exception that
/// is said at its place: the library's load (`library::pipeline`) enters before the library's
/// own locks and holds the passage across them, so that a thread which stands at the gate holds
/// none of them; a counted load can therefore wait for another counted load or for a save, both
/// of which end. Never entered from inside another passage: a thread counted here that came to
/// the closed gate a second time would stand while counted, and the count would never come to
/// nothing. With the switch unset: one read of it, and nothing.
pub fn creating() -> Inside<'static> {
    if on() { MAKING.enter() } else { Inside(None) }
}

/// Around work that goes to a queue under none of the frame path's locks and is waited for by
/// its own thread (the neutral texture's pass, an upload ahead): counted from before it goes out
/// until its own wait is over, and not begun once the end is closing the card (the thread then
/// stands here). With the switch unset: one read of it, and nothing.
pub(crate) fn beside() -> Inside<'static> {
    if on() { BESIDE.enter() } else { Inside(None) }
}

/// As [`beside`], for a thread that must not stand: `None` once the end is closing the card, and
/// the caller leaves its work undone (the counters' read, a send of the card-awake thread).
pub(crate) fn beside_unless_ending() -> Option<Inside<'static>> {
    if on() { BESIDE.pass() } else { Some(Inside(None)) }
}

/// The queues of ours beside the host's own that a fence can be put on: name and queue.
static QUEUES: Mutex<Vec<(&'static str, OnQueue)>> = Mutex::new(Vec::new());

/// A queue of ours was made that is not the host's own and whose thread does not wait for what
/// it sends (the card-awake thread's): kept so that [`quiesce`] can put a fence on it. Called
/// once, by the thread that made the queue. With the switch unset nothing is kept.
pub(crate) fn queue_made(name: &'static str, device: &ID3D12Device, queue: &ID3D12CommandQueue) {
    if on() {
        let kept = OnQueue { device: device.clone(), queue: queue.clone() };
        QUEUES.lock().unwrap_or_else(|e| e.into_inner()).push((name, kept));
    }
}

/// The frame path's things the closer deals with: the host's own, or a test's stand-ins.
struct Card<'a> {
    presenter: &'a dyn Door,
    submitted: &'a dyn Door,
    /// `None`: nothing was ever published.
    sends: Option<Box<dyn Handed + 'a>>,
    /// `None`: no send thread in this run.
    send_thread: Option<Box<dyn Handed + 'a>>,
    /// `None`: no relay in this run.
    line: Option<Box<dyn Handed + 'a>>,
    order: &'a dyn Door,
    barrier: &'a dyn Door,
    queues: Vec<(&'static str, Box<dyn Fenced + 'a>)>,
}

struct Parts<'a> {
    /// `None`: no device was made in this process.
    card: Option<Card<'a>>,
    beside: &'a Gate,
    making: &'a Gate,
}

/// What [`quiesce`] did and holds. The doors stay shut while this lives: the caller keeps it
/// until the process has ended. Dropped, the locks are let go and the gates opened again, so
/// that nothing stands for good where no end followed.
pub struct Quiesced<'a> {
    steps: Vec<Step>,
    not_covered: Vec<String>,
    waited: Duration,
    gates: Vec<&'a Gate>,
    kept: Vec<Box<dyn Kept + 'a>>,
}

impl Drop for Quiesced<'_> {
    fn drop(&mut self) {
        self.kept.clear();
        for gate in &self.gates {
            gate.open();
        }
    }
}

impl<'a> Quiesced<'a> {
    /// Whether nothing of ours was left in flight that this process can see: every step was done
    /// within its limit, and no switch is on whose work is not covered. Not more than that (see
    /// "What drained means" in this file's head).
    pub fn drained(&self) -> bool {
        self.not_covered.is_empty() && self.steps.iter().all(|s| matches!(s.how, How::Done | How::NotNeeded(_)))
    }

    /// The steps, in the order they were made.
    pub fn steps(&self) -> &[Step] {
        &self.steps
    }

    /// How long all of it took.
    pub fn waited(&self) -> Duration {
        self.waited
    }

    /// Why it is not drained, for one line of the log: the steps that were not done, and what is
    /// not covered.
    pub fn left(&self) -> String {
        let steps = self.steps.iter().filter(|s| !matches!(s.how, How::Done | How::NotNeeded(_))).map(|s| match &s.how {
            How::Failed(why) => format!("{} ({why})", s.name),
            _ => format!("{} (the limit, after {} ms)", s.name, s.waited.as_millis()),
        });
        steps.chain(self.not_covered.iter().map(|what| format!("not covered: {what}"))).collect::<Vec<_>>().join("; ")
    }

    fn step(&mut self, name: &'static str, how: How, began: Instant) {
        let waited = began.elapsed();
        let ms = waited.as_millis() as u64;
        match &how {
            How::Done => tracing::info!(step = name, ms, "orderly end: done"),
            How::NotNeeded(why) => tracing::info!(step = name, "orderly end: not needed, {why}"),
            How::Limit => tracing::warn!(step = name, ms, "orderly end: the limit ran out at this step; not drained, and the end goes on"),
            How::Failed(why) => tracing::warn!(step = name, ms, "orderly end: this step could not be made ({why}); not drained, and the end goes on"),
        }
        self.steps.push(Step { name, how, waited });
    }

    fn lock(&mut self, name: &'static str, door: &'a dyn Door, until: Instant) {
        let began = Instant::now();
        let how = match door.take_by(until) {
            Some(kept) => {
                self.kept.push(kept);
                How::Done
            }
            None => How::Limit,
        };
        self.step(name, how, began);
    }

    fn wait(&mut self, name: &'static str, handed: Result<&dyn Handed, &'static str>, until: Instant) {
        let began = Instant::now();
        let how = match handed {
            Ok(handed) if handed.done_by(until) => How::Done,
            Ok(_) => How::Limit,
            Err(why) => How::NotNeeded(why),
        };
        self.step(name, how, began);
    }

    fn fence(&mut self, name: &'static str, queue: &dyn Fenced, until: Instant) {
        let began = Instant::now();
        let how = match queue.reached_by(until) {
            Ok(true) => How::Done,
            Ok(false) => How::Limit,
            Err(why) => How::Failed(why),
        };
        self.step(name, how, began);
    }
}

/// The steps of the plan, on `parts`: the one place that says their order.
fn close<'a>(parts: Parts<'a>, limits: &Limits) -> Quiesced<'a> {
    let began = Instant::now();
    let card_until = began + limits.door_and_card;
    let Parts { card, beside, making } = parts;
    let mut closed = Quiesced { steps: Vec::new(), not_covered: Vec::new(), waited: Duration::ZERO, gates: vec![beside, making], kept: Vec::new() };
    let mut queues = Vec::new();
    match card {
        Some(card) => {
            closed.lock(step::PRESENT, card.presenter, card_until);
            closed.lock(step::SUBMISSION, card.submitted, card_until);
            closed.wait(step::SENDS, card.sends.as_deref().ok_or("nothing was ever published (VICTORY_SUBMIT_SPLIT)"), card_until);
            closed.wait(step::SEND_THREAD, card.send_thread.as_deref().ok_or("there is no send thread in this run (VICTORY_SEND_THREAD)"), card_until);
            closed.wait(step::LINE, card.line.as_deref().ok_or("there is no relay in this run (VICTORY_RELAY=0)"), card_until);
            closed.lock(step::ORDER, card.order, card_until);
            closed.lock(step::BARRIER, card.barrier, card_until);
            queues = card.queues;
        }
        None => closed.step(step::DOORS, How::NotNeeded("no device was made in this process"), began),
    }
    // Only now, with the locks held (see "Why the order cannot deadlock" above).
    beside.close();
    making.close();
    closed.wait(step::BESIDE, Ok(beside), card_until);
    for (name, queue) in &queues {
        closed.fence(name, queue.as_ref(), card_until);
    }
    closed.wait(step::CREATIONS, Ok(making), Instant::now() + limits.compiles);
    closed.waited = began.elapsed();
    closed
}

/// Switches whose threads put work on a queue of their own or make pipelines where this file
/// has no gate (the inventory's H8 and the creations C12 and C20): with one of them on, the end
/// says so and is not called drained. Off by default, all of them, and set by no launcher of the
/// tree: a switch a launcher passes must not be named here, or no start through that launcher
/// could ever end drained and be started again (the sampler table's switch stood here once,
/// which every launcher sets and which makes nothing; the test
/// `no_switch_a_launcher_passes_is_left_not_covered` reads the launchers and holds this).
const NOT_COVERED: &[(&str, &str)] = &[
    ("VICTORY_IMAGE", "the image's threads, passes and copy queue"),
    ("VICTORY_IMAGE_PROBE", "the image probe's rounds on its copy queue"),
    ("VICTORY_INPLACE_PROBE", "the in-place probe's census on a queue of its own"),
];

/// What is on in this run and not covered by [`quiesce`], each with its reason.
fn not_covered() -> Vec<String> {
    let mut found: Vec<String> = NOT_COVERED.iter().filter(|(switch, _)| crate::switch::on(switch)).map(|(switch, what)| format!("{what} ({switch})")).collect();
    if crate::rt::mode() != crate::rt::Mode::Off && !crate::rt::working() {
        found.push("the hardware ray tracing's first making, not seen to be over (VICTORY_RT_HW)".to_owned());
    }
    found
}

/// Closes the doors of the card and waits, within `limits`, for what is out: the plan at the
/// head of this file. For the thread that ends the process, once, right before it does; never
/// the presenting thread, never a title thread. It blocks that thread for at most
/// `limits.door_and_card + limits.compiles`, and from its first step on no frame is submitted
/// or presented. The result holds the doors shut: keep it until the process has ended.
///
/// Without a device made in this process only the gates are closed and waited for (so too in
/// an end that comes while the device is still being made).
pub fn quiesce(limits: &Limits) -> Quiesced<'static> {
    let host = super::host_made();
    let card = host.map(|host| {
        let on_queue = |queue: &ID3D12CommandQueue| Box::new(OnQueue { device: host.device.clone(), queue: queue.clone() }) as Box<dyn Fenced>;
        let mut queues = vec![(step::DRAWING, on_queue(&host.queue))];
        if let Some((_, copying)) = host.relay_copying.get().and_then(Option::as_ref) {
            queues.push((step::RELAY_COPY, on_queue(copying)));
        }
        for (name, queue) in QUEUES.lock().unwrap_or_else(|e| e.into_inner()).drain(..) {
            queues.push((name, Box::new(queue)));
        }
        let sends = super::EVER_PUBLISHED.load(Ordering::Relaxed).then(|| {
            let done = |sends: &(std::collections::VecDeque<Box<super::Handoff>>, u64, u64)| sends.1 == sends.2;
            Box::new(Told { state: &super::SENDS, moved: &super::SENDS_MOVED, done }) as Box<dyn Handed>
        });
        let line = super::relay().then(|| {
            let done = |line: &super::Line| line.line.is_empty() && !line.settling;
            Box::new(Told { state: &super::LINE, moved: &super::LINE_LANDED, done }) as Box<dyn Handed>
        });
        let send_thread = super::send_thread::on().then(super::send_thread::idle);
        Card { presenter: &host.presenter, submitted: &host.submitted, sends, send_thread, line, order: &super::QUEUE_ORDER, barrier: &super::ASIDE.state, queues }
    });
    tracing::info!(
        door_and_card_ms = limits.door_and_card.as_millis() as u64,
        compiles_ms = limits.compiles.as_millis() as u64,
        "orderly end: closing the doors of the card (VICTORY_ORDERLY_END=1)"
    );
    let mut closed = close(Parts { card, beside: &BESIDE, making: &MAKING }, limits);
    if host.is_some() {
        closed.not_covered = not_covered();
    }
    let ms = closed.waited.as_millis() as u64;
    if closed.drained() {
        tracing::info!(ms, "orderly end: nothing of ours is left in flight that this process can see; the doors stay shut until it has ended");
    } else {
        tracing::warn!(ms, left = %closed.left(), "orderly end: not drained; the process ends as it did before");
    }
    closed
}

/// The restart's request this run's F1 menu wrote (`menu::restart_request`): the name it has
/// now (`<file>.asked`) and the valid one (`<file>`).
static REQUEST: OnceLock<(PathBuf, PathBuf)> = OnceLock::new();

/// A restart's request was written to `<file>.asked` and the end asked for: the ending thread
/// completes it ([`complete_request`]). Once a run; a second is not kept.
pub fn request_written(file: &Path) {
    let mut asked = file.as_os_str().to_owned();
    asked.push(".asked");
    let _ = REQUEST.set((PathBuf::from(asked), file.to_owned()));
}

/// The request's last two lines and its valid name: `drained yes|no <ms>` and `end` are added
/// to `<file>.asked`, which is then renamed to `<file>`. The rename is the ending thread's last
/// act before it ends the process, so a run that died before it restarts nothing (the launcher
/// reads `<file>` only). `Ok(false)`: no restart was asked for in this run (a closed window, a
/// time limit), and no file is made.
///
/// `drained no` is the launcher's to act on; nothing here decides whether a restart follows.
pub fn complete_request(drained: bool, waited: Duration) -> std::io::Result<bool> {
    match REQUEST.get() {
        Some((asked, valid)) => complete(asked, valid, drained, waited).map(|()| true),
        None => Ok(false),
    }
}

fn complete(asked: &Path, valid: &Path, drained: bool, waited: Duration) -> std::io::Result<()> {
    use std::io::Write;
    let mut file = std::fs::OpenOptions::new().append(true).open(asked)?;
    file.write_all(format!("drained {} {}\nend\n", if drained { "yes" } else { "no" }, waited.as_millis()).as_bytes())?;
    drop(file);
    std::fs::rename(asked, valid)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicU64;
    use std::sync::mpsc;

    /// For what never comes: short limits, so that the suite does not wait for long.
    const SHORT: Limits = Limits { door_and_card: Duration::from_millis(200), compiles: Duration::from_millis(300), log: Duration::ZERO };
    /// For what is there, or comes: limits so long that a wait which ran into one is told from
    /// one that returned when the thing came, on a loaded machine too.
    const LONG: Limits = Limits { door_and_card: Duration::from_secs(6), compiles: Duration::from_secs(6), log: Duration::ZERO };
    /// How much later than its limit a wait may be seen to return (a loaded machine, Wine's
    /// timers).
    const LATE: Duration = Duration::from_millis(1500);

    /// What the closer looks at of the relay's line: the flights in the air, and whether a
    /// landing is under way.
    #[derive(Default)]
    struct Line {
        flights: Vec<u64>,
        settling: bool,
    }

    /// A queue of the card's as the closer uses one. `OnQueue` relies on three things, which are
    /// Direct3D 12's documented behaviour (and assumed, not read, for vkd3d-proton): `Signal`
    /// returns at once and its value is there when the card has run what the queue held; the
    /// wait for the event returns at its limit when the value is not there; a removed device
    /// shows every fence as completed with `u64::MAX`. The stand-in does those three, with `ran`
    /// told when "the card got there".
    struct Queue {
        ran: Mutex<bool>,
        told: Condvar,
        removed: AtomicBool,
    }

    impl Fenced for &Queue {
        fn reached_by(&self, until: Instant) -> Result<bool, String> {
            let mut ran = self.ran.lock().unwrap();
            loop {
                if self.removed.load(Ordering::SeqCst) {
                    return Err("the device is removed".to_owned());
                }
                let left = until.saturating_duration_since(Instant::now());
                if *ran || left.is_zero() {
                    return Ok(*ran);
                }
                ran = self.told.wait_timeout(ran, left).unwrap().0;
            }
        }
    }

    /// The frame path's locks, lines and gates, as stand-ins: every one is what the real one is
    /// to the closer (a mutex, a state told on a condition variable, a gate of the same type).
    struct Rig {
        presenter: Mutex<u64>,
        submitted: Mutex<u64>,
        /// Published, sent.
        sends: Mutex<(u64, u64)>,
        sends_moved: Condvar,
        /// Handed to the send thread, done by it.
        jobs: Mutex<(u64, u64)>,
        jobs_moved: Condvar,
        line: Mutex<Line>,
        flown: Condvar,
        landed: Condvar,
        order: Mutex<u64>,
        barrier: Mutex<u64>,
        queue: Queue,
        beside: Gate,
        making: Gate,
        /// Frames the stand-in presenting thread has shown.
        frames: AtomicU64,
        stop: AtomicBool,
        relay_stop: AtomicBool,
    }

    impl Rig {
        /// Everything at rest: the locks free, nothing handed over, the queue's work run.
        fn new() -> &'static Rig {
            Box::leak(Box::new(Rig {
                presenter: Mutex::new(0),
                submitted: Mutex::new(0),
                sends: Mutex::new((0, 0)),
                sends_moved: Condvar::new(),
                jobs: Mutex::new((0, 0)),
                jobs_moved: Condvar::new(),
                line: Mutex::new(Line::default()),
                flown: Condvar::new(),
                landed: Condvar::new(),
                order: Mutex::new(0),
                barrier: Mutex::new(0),
                queue: Queue { ran: Mutex::new(true), told: Condvar::new(), removed: AtomicBool::new(false) },
                beside: Gate::new(),
                making: Gate::new(),
                frames: AtomicU64::new(0),
                stop: AtomicBool::new(false),
                relay_stop: AtomicBool::new(false),
            }))
        }

        /// The parts as [`quiesce`] hands over the host's.
        fn parts(&'static self) -> Parts<'static> {
            Parts {
                card: Some(Card {
                    presenter: &self.presenter,
                    submitted: &self.submitted,
                    sends: Some(Box::new(Told { state: &self.sends, moved: &self.sends_moved, done: |sends: &(u64, u64)| sends.0 == sends.1 })),
                    send_thread: Some(Box::new(Told { state: &self.jobs, moved: &self.jobs_moved, done: |jobs: &(u64, u64)| jobs.0 == jobs.1 })),
                    line: Some(Box::new(Told { state: &self.line, moved: &self.landed, done: |line: &Line| line.flights.is_empty() && !line.settling })),
                    order: &self.order,
                    barrier: &self.barrier,
                    queues: vec![(step::DRAWING, Box::new(&self.queue))],
                }),
                beside: &self.beside,
                making: &self.making,
            }
        }

        /// A flight joins the line (the caller holds `submitted`, as a submission does).
        fn fly(&self, flight: u64) {
            self.line.lock().unwrap().flights.push(flight);
            self.flown.notify_all();
        }
    }

    /// Holds `lock` on a thread of its own until the sender it returns is used or dropped.
    fn hold<T: Send>(lock: &'static Mutex<T>) -> mpsc::Sender<()> {
        let (free, wait) = mpsc::channel::<()>();
        let (has, had) = mpsc::channel();
        std::thread::spawn(move || {
            let _held = lock.lock().unwrap();
            has.send(()).unwrap();
            let _ = wait.recv();
        });
        had.recv().unwrap();
        free
    }

    /// Stays inside `gate` on a thread of its own until the sender it returns is used or dropped.
    fn stay(gate: &'static Gate) -> mpsc::Sender<()> {
        let (out, wait) = mpsc::channel::<()>();
        let (is, was) = mpsc::channel();
        std::thread::spawn(move || {
            let _inside = gate.enter();
            is.send(()).unwrap();
            let _ = wait.recv();
        });
        was.recv().unwrap();
        out
    }

    /// What a closing came to, for looking at when its result is no longer held.
    struct Went {
        steps: Vec<Step>,
        drained: bool,
        left: String,
        waited: Duration,
    }

    impl Went {
        fn of(closed: &Quiesced<'_>) -> Went {
            Went { steps: closed.steps().to_vec(), drained: closed.drained(), left: closed.left(), waited: closed.waited() }
        }

        fn steps(&self) -> &[Step] {
            &self.steps
        }

        fn drained(&self) -> bool {
            self.drained
        }

        fn left(&self) -> &str {
            &self.left
        }

        fn waited(&self) -> Duration {
            self.waited
        }
    }

    /// Closes `rig` on a thread of its own and lets it go again. A closer that is not back when
    /// its limits and ten seconds more have passed fails the test here, by the test's own time,
    /// and does not hold the suite: a wait that has lost its limit shows as this.
    fn went(rig: &'static Rig, limits: Limits) -> Went {
        let (said, heard) = mpsc::channel();
        std::thread::spawn(move || {
            let _ = said.send(Went::of(&close(rig.parts(), &limits)));
        });
        heard.recv_timeout(limits.together() + Duration::from_secs(10)).expect("the closer never came back: a wait of its has no limit")
    }

    fn step_of<'q>(closed: &'q Went, name: &str) -> &'q Step {
        closed.steps().iter().find(|s| s.name == name).unwrap_or_else(|| panic!("no step {name}: {:?}", closed.steps()))
    }

    /// `name` was given up at `limit`, and no later: it is the step named, the whole is not
    /// drained, and the closer was back when the limit had passed.
    fn given_up(closed: &Went, name: &str, limit: Duration) {
        assert_eq!(step_of(closed, name).how, How::Limit, "{:?}", closed.steps());
        assert!(!closed.drained());
        assert!(closed.left().contains(name), "{}", closed.left());
        assert!(closed.waited() >= limit, "back before the limit: {:?}", closed.waited());
        assert!(closed.waited() < limit + LATE, "waited past the limit: {:?}", closed.waited());
    }

    /// `closed` did not run into a limit of [`LONG`].
    fn in_time(closed: &Went) {
        assert!(closed.drained(), "{}", closed.left());
        assert!(closed.waited() < LONG.door_and_card / 2, "{:?}", closed.steps());
    }

    /// With nothing in flight every step is done at once, in the plan's order.
    #[test]
    fn everything_there_is_drained_at_once() {
        let closed = went(Rig::new(), LONG);
        in_time(&closed);
        let names: Vec<&str> = closed.steps().iter().map(|s| s.name).collect();
        use step::*;
        assert_eq!(names, [PRESENT, SUBMISSION, SENDS, SEND_THREAD, LINE, ORDER, BARRIER, BESIDE, DRAWING, CREATIONS]);
        assert!(closed.steps().iter().all(|s| s.how == How::Done), "{:?}", closed.steps());
    }

    /// A lock somebody never lets go costs the card's limit, once, and is named; the steps
    /// behind it are still made.
    #[test]
    fn a_lock_never_let_go_is_given_up_at_the_limit_and_named() {
        for name in [step::PRESENT, step::SUBMISSION, step::ORDER, step::BARRIER] {
            let rig = Rig::new();
            let free = hold(match name {
                step::PRESENT => &rig.presenter,
                step::SUBMISSION => &rig.submitted,
                step::ORDER => &rig.order,
                _ => &rig.barrier,
            });
            let closed = went(rig, SHORT);
            given_up(&closed, name, SHORT.door_and_card);
            assert_eq!(closed.steps().len(), 10);
            assert_eq!(step_of(&closed, step::CREATIONS).how, How::Done);
            drop(free);
        }
        // let go in time, it is waited for
        let rig = Rig::new();
        let free = hold(&rig.submitted);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            drop(free);
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::SUBMISSION).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// The relay's line: flights that never land, and a landing that never ends, cost the limit
    /// and are named; the queue's order is taken behind them all the same. A line that lands is
    /// waited for.
    #[test]
    fn a_line_that_never_lands_is_given_up_and_one_that_lands_is_waited_for() {
        for settling in [false, true] {
            let rig = Rig::new();
            *rig.line.lock().unwrap() = Line { flights: if settling { Vec::new() } else { vec![1] }, settling };
            let closed = went(rig, SHORT);
            given_up(&closed, step::LINE, SHORT.door_and_card);
            assert_eq!(step_of(&closed, step::ORDER).how, How::Done);
        }
        let rig = Rig::new();
        rig.fly(1);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            rig.line.lock().unwrap().flights.clear();
            rig.landed.notify_all();
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::LINE).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// Published submissions the sender never sends cost the limit and are named; sent, they
    /// are waited for.
    #[test]
    fn published_submissions_never_sent_are_given_up_and_sent_ones_waited_for() {
        let rig = Rig::new();
        *rig.sends.lock().unwrap() = (3, 2);
        let closed = went(rig, SHORT);
        given_up(&closed, step::SENDS, SHORT.door_and_card);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            rig.sends.lock().unwrap().1 = 3;
            rig.sends_moved.notify_all();
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::SENDS).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// Jobs the send thread never sends cost the limit and are named; sent, they are waited
    /// for, with the present's and the submission lock held as their callers hold them.
    #[test]
    fn a_send_thread_that_never_gets_idle_is_given_up_and_an_idle_one_waited_for() {
        let rig = Rig::new();
        *rig.jobs.lock().unwrap() = (5, 4);
        let closed = went(rig, SHORT);
        given_up(&closed, step::SEND_THREAD, SHORT.door_and_card);
        assert_eq!(step_of(&closed, step::SUBMISSION).how, How::Done);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            rig.jobs.lock().unwrap().1 = 5;
            rig.jobs_moved.notify_all();
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::SEND_THREAD).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// Work beside the doors (a pass on a queue of its own that waits for its own fence): one
    /// that never ends costs the card's limit and is named; one that ends is waited for.
    #[test]
    fn work_beside_the_doors_that_never_ends_is_given_up_and_one_that_ends_is_waited_for() {
        let rig = Rig::new();
        let out = stay(&rig.beside);
        let closed = went(rig, SHORT);
        given_up(&closed, step::BESIDE, SHORT.door_and_card);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            drop(out);
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::BESIDE).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// A fence the card never gets to costs the limit and is named; a removed device is not
    /// drained and says why; a fence that comes is waited for.
    #[test]
    fn a_fence_the_card_never_reaches_is_given_up_and_one_it_reaches_is_waited_for() {
        let rig = Rig::new();
        *rig.queue.ran.lock().unwrap() = false;
        let closed = went(rig, SHORT);
        given_up(&closed, step::DRAWING, SHORT.door_and_card);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            *rig.queue.ran.lock().unwrap() = true;
            rig.queue.told.notify_all();
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::DRAWING).waited >= Duration::from_millis(40), "{:?}", closed.steps());
        rig.queue.removed.store(true, Ordering::SeqCst);
        let closed = went(rig, LONG);
        assert_eq!(step_of(&closed, step::DRAWING).how, How::Failed("the device is removed".to_owned()));
        assert!(!closed.drained() && closed.left().contains("the device is removed"), "{}", closed.left());
    }

    /// A creation that never ends costs the compiles' limit, which is its own: the card's steps
    /// before it took none of it, and it is the step named. One that ends is waited for.
    #[test]
    fn a_creation_that_never_ends_is_given_up_at_its_own_limit_and_one_that_ends_is_waited_for() {
        let rig = Rig::new();
        let out = stay(&rig.making);
        let closed = went(rig, SHORT);
        given_up(&closed, step::CREATIONS, SHORT.compiles);
        let creations = step_of(&closed, step::CREATIONS);
        assert!(creations.waited >= SHORT.compiles, "{creations:?}");
        assert!(closed.steps().iter().filter(|s| s.name != step::CREATIONS).all(|s| s.how == How::Done), "{:?}", closed.steps());
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(60));
            drop(out);
        });
        let closed = went(rig, LONG);
        in_time(&closed);
        assert!(step_of(&closed, step::CREATIONS).waited >= Duration::from_millis(40), "{:?}", closed.steps());
    }

    /// Several things that never come cost the card's limit once, not once each: after the first
    /// limit the steps behind it are tried and not waited for.
    #[test]
    fn after_a_limit_the_steps_behind_it_do_not_wait_again() {
        let limits = Limits { door_and_card: Duration::from_millis(500), compiles: Duration::from_millis(500), log: Duration::ZERO };
        let rig = Rig::new();
        let _held = hold(&rig.presenter);
        rig.fly(1);
        *rig.queue.ran.lock().unwrap() = false;
        let _beside = stay(&rig.beside);
        let closed = went(rig, limits);
        for name in [step::PRESENT, step::LINE, step::BESIDE, step::DRAWING] {
            assert_eq!(step_of(&closed, name).how, How::Limit, "{:?}", closed.steps());
        }
        // four waits of 500 ms each would be 2 s
        assert!(closed.waited() >= limits.door_and_card && closed.waited() < Duration::from_millis(1500), "{:?}", closed.waited());
        assert!(!closed.drained());
    }

    /// Without a device there are no doors: the gates alone are closed and waited for.
    #[test]
    fn without_a_device_only_the_gates_are_closed() {
        let rig = Rig::new();
        let closed = close(Parts { card: None, beside: &rig.beside, making: &rig.making }, &LONG);
        in_time(&Went::of(&closed));
        let names: Vec<&str> = closed.steps().iter().map(|s| s.name).collect();
        assert_eq!(names, [step::DOORS, step::BESIDE, step::CREATIONS]);
        assert!(matches!(closed.steps()[0].how, How::NotNeeded(_)));
        assert!(rig.making.pass().is_none() && rig.beside.pass().is_none(), "the gates are closed while the result lives");
    }

    /// An open gate counts in and out and stops nobody.
    #[test]
    fn an_open_gate_counts_in_and_out_and_stops_nobody() {
        let gate: &'static Gate = Box::leak(Box::new(Gate::new()));
        let first = gate.enter();
        let second = gate.pass().expect("an open gate lets in");
        assert_eq!(gate.inside.load(Ordering::SeqCst), 2);
        drop(first);
        assert_eq!(gate.inside.load(Ordering::SeqCst), 1);
        drop(second);
        assert_eq!(gate.inside.load(Ordering::SeqCst), 0);
        // many threads through it at once: all are back, and nothing is left counted
        let (done, all) = mpsc::channel();
        for _ in 0..8 {
            let done = done.clone();
            std::thread::spawn(move || {
                for _ in 0..1000 {
                    let _inside = gate.enter();
                }
                done.send(()).unwrap();
            });
        }
        for _ in 0..8 {
            all.recv_timeout(Duration::from_secs(20)).expect("a thread stood at an open gate");
        }
        assert_eq!(gate.inside.load(Ordering::SeqCst), 0);
        assert!(gate.done_by(Instant::now()));
    }

    /// A closing gate lets nothing in and counts nothing that it refused: a thread that must not
    /// stand is told so, one that may stands there, and goes on when the gate is opened again.
    #[test]
    fn a_closing_gate_refuses_and_a_thread_at_it_stands_until_it_is_opened() {
        let gate: &'static Gate = Box::leak(Box::new(Gate::new()));
        gate.close();
        assert!(gate.pass().is_none());
        assert_eq!(gate.inside.load(Ordering::SeqCst), 0);
        let (through, came) = mpsc::channel();
        std::thread::spawn(move || {
            let _inside = gate.enter();
            through.send(()).unwrap();
        });
        assert!(came.recv_timeout(Duration::from_millis(150)).is_err(), "a thread passed a closing gate");
        // it stands outside: the closer's count is not held up by it
        assert!(gate.done_by(Instant::now() + Duration::from_millis(100)));
        gate.open();
        came.recv_timeout(Duration::from_secs(20)).expect("the thread did not go on when the gate was opened");
        // dropping the closer's result opens its gates
        let rig = Rig::new();
        let closed = close(Parts { card: None, beside: &rig.beside, making: &rig.making }, &LONG);
        assert!(rig.making.pass().is_none());
        drop(closed);
        assert!(rig.making.pass().is_some() && rig.beside.pass().is_some());
    }

    /// With the switch unset the process's own gates are not looked at: a passage is nothing,
    /// whatever the gate's state, and nothing is counted.
    #[test]
    fn with_the_switch_unset_a_passage_is_nothing() {
        if on() {
            eprintln!("VICTORY_ORDERLY_END is set for this test program: the unset path is not tried");
            return;
        }
        let passages = (creating(), beside(), beside_unless_ending().expect("never refused with the switch unset"));
        assert!(passages.0.0.is_none() && passages.1.0.is_none() && passages.2.0.is_none());
        assert_eq!(MAKING.inside.load(Ordering::SeqCst) + BESIDE.inside.load(Ordering::SeqCst), 0);
    }

    /// The closer against a frame path that runs: stand-in threads that take the locks as the
    /// inventory's section 6 has them (the present: `presenter` then `submitted`; a submission:
    /// `submitted`, then the queue's order, its lists handed to the send thread, and at times a
    /// settle that waits for the line with `submitted` held; the send thread: no lock but its
    /// own; the relay: the line, then the queue's order alone to send its fetch, never
    /// `submitted`; a thread making card memory: the barrier). Closed in any other order
    /// the closer and one of them wait for each other, a wait of the closer's meets its limit
    /// and this fails: by its own limits, and by this test's own time if a wait had none.
    #[test]
    fn the_closer_takes_the_locks_in_the_frame_paths_order() {
        let rig = Rig::new();
        let mut frame_path = Vec::new();
        // the presenting thread
        frame_path.push(std::thread::spawn(move || {
            while !rig.stop.load(Ordering::SeqCst) {
                let _presenting = rig.presenter.lock().unwrap();
                {
                    let mut submitted = rig.submitted.lock().unwrap();
                    *submitted += 1;
                    rig.fly(*submitted);
                }
                std::thread::sleep(Duration::from_micros(300));
                rig.frames.fetch_add(1, Ordering::SeqCst);
            }
        }));
        // a submitting thread
        frame_path.push(std::thread::spawn(move || {
            while !rig.stop.load(Ordering::SeqCst) {
                let mut submitted = rig.submitted.lock().unwrap();
                *submitted += 1;
                *rig.order.lock().unwrap() += 1;
                rig.jobs.lock().unwrap().0 += 1;
                rig.jobs_moved.notify_all();
                rig.fly(*submitted);
                if submitted.is_multiple_of(4) {
                    let mut line = rig.line.lock().unwrap();
                    while !line.flights.is_empty() || line.settling {
                        line = rig.landed.wait(line).unwrap();
                    }
                }
                drop(submitted);
                std::thread::sleep(Duration::from_micros(200));
            }
        }));
        // the send thread: sends what was handed over, under no lock but its own
        frame_path.push(std::thread::spawn(move || {
            while !rig.stop.load(Ordering::SeqCst) {
                let mut jobs = rig.jobs.lock().unwrap();
                if jobs.0 == jobs.1 {
                    jobs = rig.jobs_moved.wait_timeout(jobs, Duration::from_millis(5)).unwrap().0;
                }
                if jobs.0 != jobs.1 {
                    drop(jobs);
                    std::thread::sleep(Duration::from_micros(100));
                    rig.jobs.lock().unwrap().1 += 1;
                    rig.jobs_moved.notify_all();
                }
            }
        }));
        // a thread making card memory
        frame_path.push(std::thread::spawn(move || {
            while !rig.stop.load(Ordering::SeqCst) {
                *rig.barrier.lock().unwrap() += 1;
                std::thread::sleep(Duration::from_micros(100));
            }
        }));
        // the relay: it needs the queue's order to land what it took
        let relay = std::thread::spawn(move || {
            loop {
                {
                    let mut line = rig.line.lock().unwrap();
                    while line.flights.is_empty() {
                        if rig.relay_stop.load(Ordering::SeqCst) {
                            return;
                        }
                        line = rig.flown.wait_timeout(line, Duration::from_millis(5)).unwrap().0;
                    }
                    line.flights.clear();
                    line.settling = true;
                }
                std::thread::sleep(Duration::from_millis(2));
                *rig.order.lock().unwrap() += 1;
                rig.line.lock().unwrap().settling = false;
                rig.landed.notify_all();
            }
        });
        std::thread::sleep(Duration::from_millis(50));
        assert!(rig.frames.load(Ordering::SeqCst) > 0, "the stand-in frame path does not run");
        // on a thread of its own, so that a closer that never came back would fail this test and not hold the suite
        let (said, heard) = mpsc::channel();
        let (go_on, wait) = mpsc::channel::<()>();
        std::thread::spawn(move || {
            let closed = close(rig.parts(), &LONG);
            let frames = rig.frames.load(Ordering::SeqCst);
            std::thread::sleep(Duration::from_millis(60));
            let stood = rig.frames.load(Ordering::SeqCst) == frames;
            said.send((closed.drained(), closed.left(), closed.steps().to_vec(), closed.waited(), stood)).unwrap();
            let _ = wait.recv();
        });
        let (drained, left, steps, waited, stood) = heard.recv_timeout(LONG.together() + Duration::from_secs(10)).expect("the closer never came back");
        assert!(drained, "{left}: {steps:?}");
        assert!(waited < LONG.door_and_card / 2, "{steps:?}");
        assert!(stood, "frames went on behind closed doors");
        // let go, the frame path goes on (nothing was broken, only held)
        let frames = rig.frames.load(Ordering::SeqCst);
        drop(go_on);
        let went_on = Instant::now();
        while rig.frames.load(Ordering::SeqCst) == frames {
            assert!(went_on.elapsed() < Duration::from_secs(20), "the frame path did not go on when the doors were let go");
            std::thread::sleep(Duration::from_millis(1));
        }
        rig.stop.store(true, Ordering::SeqCst);
        for thread in frame_path {
            thread.join().unwrap();
        }
        rig.relay_stop.store(true, Ordering::SeqCst);
        relay.join().unwrap();
    }

    /// The limits: the first guesses stay well under the watchdog's 30 s; the variable is three
    /// numbers of milliseconds, and nothing that would reach the watchdog.
    #[test]
    fn limits_are_three_numbers_that_stay_under_the_watchdog() {
        assert_eq!(Limits::GUESSED.together(), Duration::from_secs(14));
        let ms = Duration::from_millis;
        assert_eq!(Limits::parse("300, 400,250"), Some(Limits { door_and_card: ms(300), compiles: ms(400), log: ms(250) }));
        assert_eq!(Limits::parse("2000,21000,2000"), Some(Limits { door_and_card: ms(2000), compiles: ms(21000), log: ms(2000) }));
        for refused in ["", "300", "300,400", "300,400,250,1", "a,b,c", "300,,250", "-1,2,3", "2000,21001,2000", "18446744073709551615,1,1"] {
            assert_eq!(Limits::parse(refused), None, "{refused:?}");
        }
    }

    /// The request's last lines, then its valid name: the bytes the menu wrote are kept, the two
    /// lines follow them, and the name that is not valid is gone.
    #[test]
    fn a_request_gets_its_last_lines_and_then_its_name() {
        let dir = tempfile::tempdir().unwrap();
        for (drained, word) in [(true, "yes"), (false, "no")] {
            let valid = dir.path().join(format!("restart request {word}"));
            let asked = dir.path().join(format!("restart request {word}.asked"));
            let written = "victory restart 1\nthen play\narg play\narg C:\\\\Game directory\\\\game.exe\n";
            std::fs::write(&asked, written).unwrap();
            complete(&asked, &valid, drained, Duration::from_millis(1234)).unwrap();
            assert_eq!(std::fs::read_to_string(&valid).unwrap(), format!("{written}drained {word} 1234\nend\n"));
            assert!(!asked.exists());
        }
        // a request that is not there (removed by somebody) is an error, and no valid one is made
        let valid = dir.path().join("none");
        assert!(complete(&dir.path().join("none.asked"), &valid, true, Duration::ZERO).is_err());
        assert!(!valid.exists());
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 2);
    }

    /// The switches a launcher's text passes on with `--set`, as (name, value): `--set
    /// VICTORY_X=1` and `--set "VICTORY_X=$y"` where they stand, and for a shell loop that
    /// passes `--set "VICTORY_$s"` the `NAME=VALUE` words of its list (`for s in A=1 B=2; do`).
    /// A value may be empty, or a variable of the launcher's.
    fn passed(text: &str) -> Vec<(String, String)> {
        let word = |from: &str, more: fn(char) -> bool| -> String { from.chars().take_while(|&c| more(c)).collect() };
        let name_char: fn(char) -> bool = |c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == '_';
        let value_char: fn(char) -> bool = |c| !c.is_whitespace() && c != '"' && c != ')';
        let mut found = Vec::new();
        for (at, _) in text.match_indices("--set ") {
            let after = text[at + "--set ".len()..].trim_start_matches('"');
            let Some(rest) = after.strip_prefix("VICTORY_") else { continue };
            let name = word(rest, name_char);
            let behind = &rest[name.len()..];
            if let Some(value) = behind.strip_prefix('=') {
                found.push((format!("VICTORY_{name}"), word(value, value_char)));
            } else if name.is_empty() && behind.starts_with('$') {
                // a loop's variable: the words of the list the loop goes through
                let variable = word(&behind[1..], |c| c.is_ascii_alphanumeric() || c == '_');
                let list = format!("for {variable} in");
                let Some(from) = text[..at].rfind(&list) else { continue };
                let words = &text[from + list.len()..at];
                let words = words.split("; do").next().unwrap_or(words);
                for item in words.split_whitespace().filter(|w| *w != "\\") {
                    if let Some((name, value)) = item.split_once('=') {
                        found.push((format!("VICTORY_{name}"), value.to_owned()));
                    }
                }
            }
        }
        found
    }

    /// The settings a table of `victory play`'s source holds, as (name, value): its
    /// `("VICTORY_X", "value")` pairs.
    fn settings(source: &str) -> Vec<(String, String)> {
        let mut found = Vec::new();
        for (at, _) in source.match_indices("(\"VICTORY_") {
            let Some((name, rest)) = source[at + 2..].split_once("\", \"") else { continue };
            let Some((value, _)) = rest.split_once('"') else { continue };
            if name.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == '_') && !value.contains('\n') {
                found.push((name.to_owned(), value.to_owned()));
            }
        }
        found
    }

    /// Whether a switch passed with this value is on, as `crate::switch::on` reads it (set, and
    /// not `0`); a launcher's empty value is how it takes a row away.
    fn turns_on(value: &str) -> bool {
        !value.is_empty() && value != "0"
    }

    /// The forms the launchers write their switches in, on text made here: one alone, one
    /// behind a condition, one with a value of the launcher's own, an empty one and a `0`, the
    /// loop over a list that goes over several lines, the batch file's line of several, and
    /// what is no switch at all.
    #[test]
    fn the_switches_of_a_launchers_text_are_found() {
        let shell = "#   --set NAME=VALUE    one switch more\n\
                     [[ -z $rt ]] || args+=(--set VICTORY_RT_NATIVE=1)\n\
                     [[ -z $rt_hw ]] || args+=(--set \"VICTORY_RT_HW=$rt_hw\")\n\
                     args+=(--set VICTORY_PIPELINE_SAMPLER_TABLE=1)\n\
                     [[ -z $amd ]] || args+=(--set VICTORY_MFG_UNLOCKER= --set VICTORY_UI_LETTERBOX=0)\n\
                     if [[ $speed != 3 ]]; then\n    for s in \\\n        PIPELINE_WAIT_BACKLOG=64 TEXTURE_READ_AHEAD=1 \\\n        \
                     PIPELINE_PIECES_ONLY=graphics SEND_THREAD=1; do\n        args+=(--set \"VICTORY_$s\")\n    done\nfi\n\
                     for s in \"${sets[@]}\"; do args+=(--set \"$s\"); done\n\
                     die \"--set takes VICTORY_NAME=value, not: $s\"\n";
        let pair = |name: &str, value: &str| (name.to_owned(), value.to_owned());
        assert_eq!(
            passed(shell),
            [
                pair("VICTORY_RT_NATIVE", "1"),
                pair("VICTORY_RT_HW", "$rt_hw"),
                pair("VICTORY_PIPELINE_SAMPLER_TABLE", "1"),
                pair("VICTORY_MFG_UNLOCKER", ""),
                pair("VICTORY_UI_LETTERBOX", "0"),
                pair("VICTORY_PIPELINE_WAIT_BACKLOG", "64"),
                pair("VICTORY_TEXTURE_READ_AHEAD", "1"),
                pair("VICTORY_PIPELINE_PIECES_ONLY", "graphics"),
                pair("VICTORY_SEND_THREAD", "1"),
            ]
        );
        let batch = "if \"%C_RT%\"==\"1\" if defined C_RTHW set \"ARGS=!ARGS! --set VICTORY_RT_HW=!C_RTHW!\"\r\n\
                     set \"ARGS=!ARGS! --set VICTORY_REFRESH_SET=1 --set VICTORY_SEND_THREAD=1\"\r\n";
        assert_eq!(passed(batch), [pair("VICTORY_RT_HW", "!C_RTHW!"), pair("VICTORY_REFRESH_SET", "1"), pair("VICTORY_SEND_THREAD", "1")]);
        let table = "const SETTINGS: &[(&str, &str)] = &[\n    (\"VICTORY_RELAY\", \"2\"),\n    // a note\n    (\"VICTORY_LEVELS_ON_DEMAND\", \"0\"),\n];";
        assert_eq!(settings(table), [pair("VICTORY_RELAY", "2"), pair("VICTORY_LEVELS_ON_DEMAND", "0")]);
        assert!(turns_on("1") && turns_on("graphics") && turns_on("$rt_hw") && !turns_on("") && !turns_on("0"));
    }

    /// No switch that a launcher of the tree passes on is named in [`NOT_COVERED`]: one that
    /// was would make every start through that launcher end "not drained", and a start that is
    /// not drained is not made again. The launchers are read as they are in the tree: the shell
    /// script for Proton, the batch file it mirrors, the settings `victory play` adds to both,
    /// and the rows of the F1 menu, which a player saves and the launchers hand on at the next
    /// start. Every switch they can pass counts, behind a condition or not: a choice of the
    /// launcher that could never restart is as wrong as a default that could not.
    ///
    /// (It held `VICTORY_PIPELINE_SAMPLER_TABLE` once, which the shell script and the batch file
    /// pass at every start.)
    #[test]
    fn no_switch_a_launcher_passes_is_left_not_covered() {
        let shell = passed(include_str!("../../../../scripts/play-proton.sh"));
        let batch = passed(include_str!("../../../../PLAY.cmd"));
        let play = settings(include_str!("../../../../apps/victory/src/play.rs"));
        let menu: Vec<(String, String)> = include_str!("menu.rs")
            .split("var: \"")
            .skip(1)
            .filter_map(|rest| rest.split_once('"'))
            .filter(|(name, _)| name.starts_with("VICTORY_"))
            .map(|(name, _)| (name.to_owned(), "1".to_owned()))
            .collect();
        let has = |passed: &[(String, String)], name: &str| passed.iter().any(|(n, v)| n == name && turns_on(v));
        // the texts are the launchers', and their switches are found in them: the one alone, the
        // loop's and the batch file's lines, the table
        assert!(has(&shell, "VICTORY_PIPELINE_SAMPLER_TABLE") && has(&shell, "VICTORY_SEND_THREAD") && has(&shell, "VICTORY_RT_HW"), "{shell:?}");
        assert!(has(&batch, "VICTORY_PIPELINE_SAMPLER_TABLE") && has(&batch, "VICTORY_SEND_THREAD"), "{batch:?}");
        assert!(has(&play, "VICTORY_CARD_AWAKE") && has(&play, "VICTORY_UPLOAD_AHEAD") && has(&play, "VICTORY_RELAY_COPY"), "{play:?}");
        assert!(has(&menu, "VICTORY_THIN") && has(&menu, "VICTORY_RT_HW") && menu.len() > 20, "{menu:?}");
        for (launcher, passed) in [("scripts/play-proton.sh", &shell), ("PLAY.cmd", &batch), ("victory play", &play), ("the F1 menu", &menu)] {
            for (switch, what) in NOT_COVERED {
                assert!(
                    !has(passed, switch),
                    "{launcher} passes {switch}, which is named as not covered ({what}): every start through it would end not drained. \
                     Cover what the switch turns on by a step or a gate, and take it out of NOT_COVERED"
                );
            }
        }
    }

    /// The places that pass a gate or keep a queue for a fence, by file, as they are in the
    /// tree: a passage taken out fails here (nothing with a device runs in this suite to miss
    /// it). It does not find a new place that makes a pipeline and passes no gate.
    #[test]
    fn the_gates_are_passed_where_the_plan_says() {
        let places: [(&str, &str, [usize; 4]); 16] = [
            ("pipeline/library.rs", include_str!("../pipeline/library.rs"), [3, 0, 0, 0]),
            ("pipeline/host.rs", include_str!("../pipeline/host.rs"), [1, 0, 0, 0]),
            ("pipeline/refused.rs", include_str!("../pipeline/refused.rs"), [1, 0, 0, 0]),
            ("pipeline/samplers.rs", include_str!("../pipeline/samplers.rs"), [1, 0, 0, 0]),
            ("host.rs", include_str!("../host.rs"), [2, 0, 1, 0]),
            ("host/send.rs", include_str!("send.rs"), [1, 0, 0, 0]),
            ("host/awake.rs", include_str!("awake.rs"), [1, 0, 1, 1]),
            ("ambient.rs", include_str!("../ambient.rs"), [2, 0, 0, 0]),
            ("compose.rs", include_str!("../compose.rs"), [1, 0, 0, 0]),
            ("gpudetile.rs", include_str!("../gpudetile.rs"), [1, 0, 0, 0]),
            ("indirect.rs", include_str!("../indirect.rs"), [1, 0, 0, 0]),
            ("mesh_rest.rs", include_str!("../mesh_rest.rs"), [1, 0, 0, 0]),
            ("mirror.rs", include_str!("../mirror.rs"), [2, 0, 0, 0]),
            ("streamline/guides.rs", include_str!("../streamline/guides.rs"), [1, 0, 0, 0]),
            ("texture/ahead.rs", include_str!("../texture/ahead.rs"), [0, 1, 0, 0]),
            ("descriptor/host.rs", include_str!("../descriptor/host.rs"), [0, 1, 0, 0]),
        ];
        for (file, text, wanted) in places {
            let found = ["quiesce::creating()", "quiesce::beside()", "quiesce::beside_unless_ending()", "quiesce::queue_made("].map(|call| text.matches(call).count());
            assert_eq!(found, wanted, "{file}: passages of the creations' gate, of the gate beside the doors (standing, not standing), queues kept");
        }
    }

    /// The fence on a real queue needs a device: without one this says so and tries nothing.
    #[test]
    fn a_fence_on_the_hosts_own_queue_is_reached() {
        let Some(host) = crate::host::host() else {
            eprintln!("no D3D12 device: the fence on a queue of the card's is not tried");
            return;
        };
        let queue = OnQueue { device: host.device.clone(), queue: host.queue.clone() };
        assert_eq!(queue.reached_by(Instant::now() + Duration::from_secs(20)), Ok(true));
    }
}
