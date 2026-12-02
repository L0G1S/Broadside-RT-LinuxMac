//! The process's global allocator: the system heap, or the system heap in
//! stripes when `VICTORY_HEAP=stripes` is set, or, in a build with the
//! `mimalloc` feature, mimalloc when `VICTORY_HEAP=mi` is set.
//!
//! The translator makes about 37 small allocations per console instruction,
//! all on the Windows process heap, and at 32 threads the shader phase of a
//! precompile spends a large part of its time in that heap's locks. mimalloc
//! keeps a heap per thread and takes those locks off the path. The choice is
//! made once, at the first allocation of the process, and never changes: a
//! block must be freed by the heap that made it.
//!
//! `VICTORY_HEAP=stripes` (off unless exactly that; read once, at the first
//! allocation) needs no library: 32 private heaps of the system's own, a
//! thread's blocks made in the one its id picks (`stripes`, below). It is for
//! Wine, whose process heap makes the layer's threads wait for one another.
//! The translator on 16 threads over 1,600 of a title's programs (a harness
//! outside the tree that calls `victory_shader::emit::translate` with this
//! allocator linked; Wine 11.22, a Ryzen AI 9 365, 2026-12-01, two runs
//! each): 6.2 and 6.5 s with 98 and 103 s of CPU on the process heap, 2.92
//! and 2.92 s with 46 s of CPU on the stripes, the same bytes out; the same
//! code built for Linux takes about 3 s. On one thread 16.9 s against 17.2:
//! the header's cost. What in the translator's mix of blocks Wine's heap is
//! slow at is not known: neither small blocks alone nor a block grown by
//! doubling to 1 MiB, tried as loops on 1, 4 and 16 threads, differed
//! between the two heaps. Not measured: a run of the title with it, peak
//! commit, and Windows itself (of which the lines above say the same at 32
//! threads); so it is a switch, and not the default.
//!
//! Without the `mimalloc` feature (the shipped build) the library is not
//! linked: with `VICTORY_HEAP` unset or anything but `stripes` every block
//! comes from the system heap, exactly as before, after one read of the
//! variable. The library cannot be left linked and dormant:
//! on Windows it hooks process start-up and thread exit, reserves address
//! space for its page map and reads its own `MIMALLOC_*` variables before
//! `main`, whatever the switch says. With the feature, `VICTORY_HEAP` unset
//! or anything but `mi` still allocates from the system heap, but with those
//! start-up hooks in place. Whether the title's image still gets its
//! preferred base and how peak commit moves has to be checked in a play
//! session (a build with the feature, and one without) before the default
//! changes.
//!
//! The allocator cannot allocate, so the variable is read with
//! `GetEnvironmentVariableW` into a stack buffer, not through `std::env`
//! (which allocates a `String`) and not through `switch.rs` (which caches in
//! a map).

use std::alloc::{GlobalAlloc, Layout, System};
#[cfg(any(feature = "mimalloc", windows))]
use std::sync::atomic::{AtomicU8, Ordering::Relaxed};

/// The heaps a block can live in.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Heap {
    /// The operating system's heap (`std::alloc::System`).
    System,
    /// mimalloc, linked in statically (the `mimalloc` feature).
    #[cfg(feature = "mimalloc")]
    Mimalloc,
    /// Private heaps of the operating system's, one for each group of
    /// threads (`stripes`).
    #[cfg(windows)]
    Stripes,
}

/// The choice, as a byte: 0 not made yet, 1 system heap, 2 mimalloc,
/// 3 the stripes.
#[cfg(any(feature = "mimalloc", windows))]
static CHOICE: AtomicU8 = AtomicU8::new(0);

/// A heap as [`CHOICE`] holds it.
#[cfg(any(feature = "mimalloc", windows))]
fn byte_of(heap: Heap) -> u8 {
    match heap {
        Heap::System => 1,
        #[cfg(feature = "mimalloc")]
        Heap::Mimalloc => 2,
        #[cfg(windows)]
        Heap::Stripes => 3,
    }
}

/// The heap a byte of [`CHOICE`] stands for; `None` for "not made yet".
#[cfg(any(feature = "mimalloc", windows))]
fn heap_of(byte: u8) -> Option<Heap> {
    match byte {
        1 => Some(Heap::System),
        #[cfg(feature = "mimalloc")]
        2 => Some(Heap::Mimalloc),
        #[cfg(windows)]
        3 => Some(Heap::Stripes),
        _ => None,
    }
}

/// The value that selects the stripes, as UTF-16 (`stripes`).
#[cfg(windows)]
const STRIPES: [u16; 7] = [
    b's' as u16,
    b't' as u16,
    b'r' as u16,
    b'i' as u16,
    b'p' as u16,
    b'e' as u16,
    b's' as u16,
];

/// The value that selects mimalloc, as UTF-16 (`mi`).
#[cfg(feature = "mimalloc")]
const MI: [u16; 2] = [b'm' as u16, b'i' as u16];

/// The heap for a value of `VICTORY_HEAP` (`None`: the variable is unset).
/// Only exactly `mi` selects mimalloc and only exactly `stripes` the
/// stripes, so a stray value cannot switch the whole process to a different
/// heap by accident.
#[cfg(any(feature = "mimalloc", windows))]
pub(crate) fn heap_for(value: Option<&[u16]>) -> Heap {
    match value {
        #[cfg(feature = "mimalloc")]
        Some(v) if v == MI => Heap::Mimalloc,
        #[cfg(windows)]
        Some(v) if v == STRIPES => Heap::Stripes,
        _ => Heap::System,
    }
}

/// Reads `VICTORY_HEAP` without allocating and picks the heap.
#[cfg(windows)]
fn read_choice() -> Heap {
    use windows_sys::Win32::System::Environment::GetEnvironmentVariableW;

    // "VICTORY_HEAP" and a terminating zero.
    const NAME: [u16; 13] = {
        let text = *b"VICTORY_HEAP\0";
        let mut out = [0u16; 13];
        let mut i = 0;
        while i < 13 {
            out[i] = text[i] as u16;
            i += 1;
        }
        out
    };
    // One unit more than the longest value that matters, so a longer value
    // shows up as longer instead of being cut to `stripes`.
    let mut buf = [0u16; 8];
    // SAFETY: NAME is zero-terminated and buf is a writable array of the
    // length passed; the call allocates nothing.
    let got = unsafe { GetEnvironmentVariableW(NAME.as_ptr(), buf.as_mut_ptr(), buf.len() as u32) }
        as usize;
    // 0 is unset (or empty). A result at or over the buffer length means the
    // value did not fit, so it is neither `mi` nor `stripes`.
    if got == 0 || got >= buf.len() {
        return Heap::System;
    }
    heap_for(Some(&buf[..got]))
}

#[cfg(all(feature = "mimalloc", not(windows)))]
fn read_choice() -> Heap {
    Heap::System
}

/// The heap this process uses. Off Windows and without the `mimalloc`
/// feature it is always the system heap and nothing is read.
#[cfg(not(any(feature = "mimalloc", windows)))]
#[inline]
pub(crate) fn chosen() -> Heap {
    Heap::System
}

/// The heap this process uses, decided on the first call. Two threads that
/// race on the first call read the same environment, so they agree, and the
/// compare-exchange keeps the first writer's value anyway.
#[cfg(any(feature = "mimalloc", windows))]
#[inline]
pub(crate) fn chosen() -> Heap {
    if let Some(heap) = heap_of(CHOICE.load(Relaxed)) {
        return heap;
    }
    let heap = read_choice();
    match CHOICE.compare_exchange(0, byte_of(heap), Relaxed, Relaxed) {
        Ok(_) => heap,
        Err(first) => heap_of(first).unwrap_or(heap),
    }
}

/// The system's heap in stripes: private heaps (`HeapCreate`), a block made
/// in the one its thread's id picks and given back to the one that made it.
///
/// Where the bytes are: nowhere new. A block is the system heap's block with
/// 16 bytes in front that name its heap; nothing is copied that the system
/// heap would not copy (a block that grows may move, as there).
///
/// Wine's heap is one critical section a heap, and its process heap is the
/// one every thread of the layer allocates from: at 16 translating threads
/// they spent more time spinning for it than translating. A thread here
/// meets on its heap's lock only the threads whose ids fall on the same
/// stripe, and a thread that frees another's block.
#[cfg(windows)]
mod stripes {
    use std::alloc::Layout;
    use std::ffi::c_void;
    use std::sync::atomic::{AtomicPtr, Ordering::{AcqRel, Acquire}};

    use windows_sys::Win32::System::Memory::{
        GetProcessHeap, HEAP_ZERO_MEMORY, HeapAlloc, HeapCreate, HeapDestroy, HeapFree, HeapReAlloc,
    };
    use windows_sys::Win32::System::Threading::GetCurrentThreadId;

    /// How many heaps. Thread ids are multiples of four that follow one
    /// another closely, so 32 threads started together get a heap each.
    const COUNT: usize = 32;
    /// Bytes in front of a block: its heap's number. As large as the
    /// alignment the system heap gives, so the block keeps that alignment.
    const HEADER: usize = 16;
    /// The alignment the system heap gives every block (`MEMORY_ALLOCATION_ALIGNMENT`).
    #[cfg(target_pointer_width = "64")]
    pub(super) const ALIGN: usize = 16;
    #[cfg(not(target_pointer_width = "64"))]
    pub(super) const ALIGN: usize = 8;

    static HEAPS: [AtomicPtr<c_void>; COUNT] = [const { AtomicPtr::new(std::ptr::null_mut()) }; COUNT];

    /// The heap of stripe `i`, made at its first use. Where the system
    /// refuses a new heap the stripe is the process heap: blocks are found
    /// by the stripe's number, so that is a heap like any other.
    #[inline]
    fn heap(i: usize) -> *mut c_void {
        let there = HEAPS[i].load(Acquire);
        if !there.is_null() {
            return there;
        }
        // SAFETY: plain calls with no pointers of ours; a growable heap with
        // the system's own locking.
        let (made, process) = unsafe { (HeapCreate(0, 0, 0), GetProcessHeap()) };
        let mine = if made.is_null() { process } else { made };
        match HEAPS[i].compare_exchange(std::ptr::null_mut(), mine, AcqRel, Acquire) {
            Ok(_) => mine,
            Err(first) => {
                if !made.is_null() {
                    // SAFETY: a heap made above that no block was taken from
                    // and no other thread has seen.
                    unsafe { HeapDestroy(made) };
                }
                first
            }
        }
    }

    /// The stripe of the calling thread.
    #[inline]
    fn mine() -> usize {
        // SAFETY: reads the thread's id; no arguments.
        (unsafe { GetCurrentThreadId() } as usize / 4) % COUNT
    }

    /// A block of `layout` from the calling thread's stripe, zeroed if
    /// `zeroed`; null when the system has none.
    ///
    /// # Safety
    /// `layout.align()` is at most [`ALIGN`] and its size is not zero.
    #[inline]
    pub(super) unsafe fn alloc(layout: Layout, zeroed: bool) -> *mut u8 {
        let i = mine();
        let flags = if zeroed { HEAP_ZERO_MEMORY } else { 0 };
        // SAFETY: a live heap; a layout's size is at most `isize::MAX`, so
        // the sum does not wrap.
        let at = unsafe { HeapAlloc(heap(i), flags, layout.size() + HEADER) }.cast::<u8>();
        if at.is_null() {
            return at;
        }
        // SAFETY: `at` is a fresh block of at least HEADER bytes, aligned
        // for a usize; the block handed out begins after the header.
        unsafe {
            at.cast::<usize>().write(i);
            at.add(HEADER)
        }
    }

    /// The header's address and the heap of a block [`alloc`] gave.
    ///
    /// # Safety
    /// `at` came from [`alloc`] or [`realloc`] and was not freed since.
    #[inline]
    unsafe fn owner(at: *mut u8) -> (*mut u8, *mut c_void) {
        // SAFETY: by the contract the header lies in front of `at` and holds
        // the number `alloc` wrote, of a heap that was made then.
        unsafe {
            let head = at.sub(HEADER);
            let i = head.cast::<usize>().read();
            debug_assert!(i < COUNT);
            (head, HEAPS[i % COUNT].load(Acquire))
        }
    }

    /// Gives a block back to the heap that made it, whatever thread calls.
    ///
    /// # Safety
    /// As [`owner`].
    #[inline]
    pub(super) unsafe fn dealloc(at: *mut u8) {
        // SAFETY: by the contract; the block is not used again.
        unsafe {
            let (head, heap) = owner(at);
            HeapFree(heap, 0, head.cast());
        }
    }

    /// Makes a block `size` bytes in the heap that made it; null, and the
    /// block as it was, when the system has no room.
    ///
    /// # Safety
    /// As [`owner`], and `size` is not zero and at most `isize::MAX`.
    #[inline]
    pub(super) unsafe fn realloc(at: *mut u8, size: usize) -> *mut u8 {
        // SAFETY: by the contract; the header moves with the block's bytes.
        unsafe {
            let (head, heap) = owner(at);
            let moved = HeapReAlloc(heap, 0, head.cast(), size + HEADER).cast::<u8>();
            if moved.is_null() { moved } else { moved.add(HEADER) }
        }
    }
}

/// The global allocator: forwards every call to the heap [`chosen`] picked.
#[cfg(not(feature = "diagnostics"))]
pub(crate) struct Switched;

/// `alloc` on a given heap.
///
/// # Safety
/// The caller's contract for `GlobalAlloc::alloc`.
#[inline]
pub(crate) unsafe fn alloc_in(heap: Heap, layout: Layout) -> *mut u8 {
    match heap {
        // SAFETY: the caller's contract, passed on.
        Heap::System => unsafe { System.alloc(layout) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(feature = "mimalloc")]
        Heap::Mimalloc => unsafe { mimalloc::MiMalloc.alloc(layout) },
        // (a stricter alignment than the system heap gives is the system
        // allocator's work, here as for the other three calls: a layout's
        // alignment is the same at each of them, so a block's maker is known)
        // SAFETY: the caller's contract, passed on.
        #[cfg(windows)]
        Heap::Stripes if layout.align() > stripes::ALIGN => unsafe { System.alloc(layout) },
        // SAFETY: the caller's contract, and the alignment checked above.
        #[cfg(windows)]
        Heap::Stripes => unsafe { stripes::alloc(layout, false) },
    }
}

/// `alloc_zeroed` on a given heap.
///
/// # Safety
/// The caller's contract for `GlobalAlloc::alloc_zeroed`.
#[inline]
pub(crate) unsafe fn alloc_zeroed_in(heap: Heap, layout: Layout) -> *mut u8 {
    match heap {
        // SAFETY: the caller's contract, passed on.
        Heap::System => unsafe { System.alloc_zeroed(layout) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(feature = "mimalloc")]
        Heap::Mimalloc => unsafe { mimalloc::MiMalloc.alloc_zeroed(layout) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(windows)]
        Heap::Stripes if layout.align() > stripes::ALIGN => unsafe { System.alloc_zeroed(layout) },
        // SAFETY: the caller's contract, and the alignment checked above.
        #[cfg(windows)]
        Heap::Stripes => unsafe { stripes::alloc(layout, true) },
    }
}

/// `dealloc` on a given heap: it must be the heap that made `at`.
///
/// # Safety
/// The caller's contract for `GlobalAlloc::dealloc`, with `at` made by `heap`.
#[inline]
pub(crate) unsafe fn dealloc_in(heap: Heap, at: *mut u8, layout: Layout) {
    match heap {
        // SAFETY: the caller's contract, passed on.
        Heap::System => unsafe { System.dealloc(at, layout) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(feature = "mimalloc")]
        Heap::Mimalloc => unsafe { mimalloc::MiMalloc.dealloc(at, layout) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(windows)]
        Heap::Stripes if layout.align() > stripes::ALIGN => unsafe { System.dealloc(at, layout) },
        // SAFETY: a block of this alignment was made by the stripes.
        #[cfg(windows)]
        Heap::Stripes => unsafe { stripes::dealloc(at) },
    }
}

/// `realloc` on a given heap: it must be the heap that made `at`.
///
/// # Safety
/// The caller's contract for `GlobalAlloc::realloc`, with `at` made by `heap`.
#[inline]
pub(crate) unsafe fn realloc_in(heap: Heap, at: *mut u8, layout: Layout, size: usize) -> *mut u8 {
    match heap {
        // SAFETY: the caller's contract, passed on.
        Heap::System => unsafe { System.realloc(at, layout, size) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(feature = "mimalloc")]
        Heap::Mimalloc => unsafe { mimalloc::MiMalloc.realloc(at, layout, size) },
        // SAFETY: the caller's contract, passed on.
        #[cfg(windows)]
        Heap::Stripes if layout.align() > stripes::ALIGN => unsafe { System.realloc(at, layout, size) },
        // SAFETY: a block of this alignment was made by the stripes.
        #[cfg(windows)]
        Heap::Stripes => unsafe { stripes::realloc(at, size) },
    }
}

#[cfg(not(feature = "diagnostics"))]
// SAFETY: every call goes to one of the allocators above, which satisfy the
// contract, and the choice between them is fixed for the life of the
// process, so a block is always freed by the heap that made it.
unsafe impl GlobalAlloc for Switched {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        // SAFETY: the caller's contract, passed on.
        unsafe { alloc_in(chosen(), layout) }
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        // SAFETY: the caller's contract, passed on.
        unsafe { alloc_zeroed_in(chosen(), layout) }
    }

    unsafe fn dealloc(&self, at: *mut u8, layout: Layout) {
        // SAFETY: the caller's contract, passed on.
        unsafe { dealloc_in(chosen(), at, layout) }
    }

    unsafe fn realloc(&self, at: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        // SAFETY: the caller's contract, passed on.
        unsafe { realloc_in(chosen(), at, layout, size) }
    }
}

// The diagnostics build installs its counting allocator (copystat.rs),
// which calls through to the same two heaps; two global allocators do not
// compile.
#[cfg(not(feature = "diagnostics"))]
#[global_allocator]
static HEAP: Switched = Switched;

#[cfg(test)]
mod tests {
    use super::*;

    /// UTF-16 of a test string.
    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().collect()
    }

    #[cfg(feature = "mimalloc")]
    #[test]
    fn only_exactly_mi_selects_mimalloc() {
        assert_eq!(heap_for(None), Heap::System);
        assert_eq!(heap_for(Some(&wide(""))), Heap::System);
        assert_eq!(heap_for(Some(&wide("mi"))), Heap::Mimalloc);
        assert_eq!(heap_for(Some(&wide("MI"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("mim"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("1"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("m"))), Heap::System);
    }

    /// Allocates, fills, grows, shrinks, checks and frees at one alignment.
    fn exercise(heap: Heap, align: usize) {
        let layout = Layout::from_size_align(100, align).expect("layout");
        // SAFETY: the layout is non-zero, the block is used only inside its
        // size and freed once by the heap that made it.
        unsafe {
            let at = alloc_in(heap, layout);
            assert!(!at.is_null(), "{heap:?} alloc at align {align}");
            assert_eq!(at as usize % align, 0, "{heap:?} alignment {align}");
            for i in 0..100 {
                at.add(i).write(i as u8 ^ 0x5a);
            }
            // Grow: the first 100 bytes must survive, and the alignment too.
            let grown = realloc_in(heap, at, layout, 5000);
            assert!(!grown.is_null(), "{heap:?} grow at align {align}");
            assert_eq!(
                grown as usize % align,
                0,
                "{heap:?} grown alignment {align}"
            );
            for i in 0..100 {
                assert_eq!(
                    grown.add(i).read(),
                    i as u8 ^ 0x5a,
                    "{heap:?} grown byte {i}"
                );
            }
            // Shrink below the first size.
            let grown_layout = Layout::from_size_align(5000, align).expect("layout");
            let shrunk = realloc_in(heap, grown, grown_layout, 40);
            assert!(!shrunk.is_null(), "{heap:?} shrink at align {align}");
            for i in 0..40 {
                assert_eq!(
                    shrunk.add(i).read(),
                    i as u8 ^ 0x5a,
                    "{heap:?} shrunk byte {i}"
                );
            }
            dealloc_in(
                heap,
                shrunk,
                Layout::from_size_align(40, align).expect("layout"),
            );
        }
    }

    /// Allocates zeroed over bytes that were dirtied and freed before.
    fn exercise_zeroed(heap: Heap, align: usize) {
        let layout = Layout::from_size_align(8192, align).expect("layout");
        // SAFETY: as in `exercise`.
        unsafe {
            // Dirty a block of the same size class and give it back, so a
            // recycled block is the likely answer to the zeroed request.
            let dirty = alloc_in(heap, layout);
            assert!(!dirty.is_null());
            std::ptr::write_bytes(dirty, 0xcd, 8192);
            dealloc_in(heap, dirty, layout);

            let at = alloc_zeroed_in(heap, layout);
            assert!(!at.is_null(), "{heap:?} zeroed at align {align}");
            assert_eq!(at as usize % align, 0, "{heap:?} zeroed alignment {align}");
            for i in 0..8192 {
                assert_eq!(
                    at.add(i).read(),
                    0,
                    "{heap:?} zeroed byte {i} at align {align}"
                );
            }
            dealloc_in(heap, at, layout);
        }
    }

    /// The heaps this build has.
    fn heaps() -> Vec<Heap> {
        let mut all = vec![Heap::System];
        #[cfg(feature = "mimalloc")]
        all.push(Heap::Mimalloc);
        #[cfg(windows)]
        all.push(Heap::Stripes);
        all
    }

    #[cfg(windows)]
    #[test]
    fn only_exactly_stripes_selects_the_stripes() {
        assert_eq!(heap_for(Some(&wide("stripes"))), Heap::Stripes);
        assert_eq!(heap_for(Some(&wide("STRIPES"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("stripe"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("stripes1"))), Heap::System);
        assert_eq!(heap_for(Some(&wide("1"))), Heap::System);
        assert_eq!(heap_for(Some(&wide(""))), Heap::System);
        assert_eq!(heap_for(None), Heap::System);
    }

    /// Blocks of the stripes made on many threads and grown, checked and
    /// freed on another: each goes back to the heap that made it, with its
    /// bytes.
    #[cfg(windows)]
    #[test]
    fn a_stripes_block_is_grown_and_freed_on_another_thread() {
        const EACH: usize = 400;
        let made: Vec<Vec<(usize, usize)>> = std::thread::scope(|s| {
            let makers: Vec<_> = (0..12usize)
                .map(|t| {
                    s.spawn(move || {
                        (0..EACH)
                            .map(|k| {
                                let size = 1 + (k * 37 + t * 11) % 900;
                                let layout = Layout::from_size_align(size, 8).expect("layout");
                                // SAFETY: a layout that is not empty; the block is
                                // written inside its size.
                                let at = unsafe { alloc_in(Heap::Stripes, layout) };
                                assert!(!at.is_null());
                                assert_eq!(at as usize % 16, 0, "the system heap's alignment is kept");
                                // SAFETY: as above.
                                unsafe { std::ptr::write_bytes(at, (t * 16 + k % 16) as u8, size) };
                                (at as usize, size)
                            })
                            .collect::<Vec<_>>()
                    })
                })
                .collect();
            makers.into_iter().map(|m| m.join().expect("maker")).collect()
        });
        std::thread::scope(|s| {
            for (t, blocks) in made.into_iter().enumerate() {
                s.spawn(move || {
                    for (k, (at, size)) in blocks.into_iter().enumerate() {
                        let fill = (t * 16 + k % 16) as u8;
                        let layout = Layout::from_size_align(size, 8).expect("layout");
                        // SAFETY: a block the stripes made with this layout, on a
                        // thread that has ended; grown, read inside its sizes and
                        // freed once, with the layout it then has.
                        unsafe {
                            let grown = realloc_in(Heap::Stripes, at as *mut u8, layout, size + 5000);
                            assert!(!grown.is_null());
                            for i in [0, size / 2, size - 1] {
                                assert_eq!(grown.add(i).read(), fill, "thread {t} block {k} byte {i}");
                            }
                            dealloc_in(Heap::Stripes, grown, Layout::from_size_align(size + 5000, 8).expect("layout"));
                        }
                    }
                });
            }
        });
    }

    #[test]
    fn every_heap_alloc_realloc_and_free_at_every_alignment() {
        for heap in heaps() {
            for shift in 0..=12 {
                let align = 1usize << shift;
                exercise(heap, align);
                exercise_zeroed(heap, align);
            }
        }
    }

    /// `read_choice` itself, against the real environment: the buffer length
    /// and the return handling of `GetEnvironmentVariableW`. Nothing else in
    /// the crate reads `VICTORY_HEAP`, so this does not race other tests.
    #[cfg(windows)]
    #[test]
    fn read_choice_reads_the_environment() {
        // SAFETY: the variable is read only by `read_choice`, which only this
        // test calls directly; `chosen` has fixed its value long before any
        // test body runs (the global allocator uses it from the first block).
        unsafe {
            #[cfg(feature = "mimalloc")]
            {
                std::env::set_var("VICTORY_HEAP", "mi");
                assert_eq!(read_choice(), Heap::Mimalloc, "VICTORY_HEAP=mi");
            }
            for (value, want) in [
                ("stripes", Heap::Stripes),
                ("m", Heap::System),
                ("mim", Heap::System),
                ("mi12", Heap::System),
                ("stripe", Heap::System),
                // Eight units: the call returns 9 for the buffer of 8.
                ("stripes1", Heap::System),
                ("a value far longer than the buffer", Heap::System),
                ("MI", Heap::System),
                ("", Heap::System),
            ] {
                std::env::set_var("VICTORY_HEAP", value);
                assert_eq!(read_choice(), want, "VICTORY_HEAP={value:?}");
            }
            std::env::remove_var("VICTORY_HEAP");
            assert_eq!(read_choice(), Heap::System, "VICTORY_HEAP unset");
        }
    }

    #[test]
    fn the_choice_is_fixed_once_made() {
        let first = chosen();
        for _ in 0..8 {
            assert_eq!(chosen(), first);
        }
    }

    #[test]
    fn the_global_allocator_serves_the_process() {
        // Whatever heap this process chose, ordinary collections work and
        // grow through it.
        let mut v: Vec<u64> = Vec::new();
        for i in 0..100_000u64 {
            v.push(i * 3);
        }
        assert_eq!(v[99_999], 299_997);
        let boxed: Box<[u8]> = vec![7u8; 1 << 20].into_boxed_slice();
        assert!(boxed.iter().all(|&b| b == 7));
    }
}
