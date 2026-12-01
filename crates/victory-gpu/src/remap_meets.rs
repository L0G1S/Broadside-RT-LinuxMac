//! How often a title thread could have met the moment in which memory it still uses shows zeros:
//! two counts and one line, with `VICTORY_REMAP_MEETS=1`.
//!
//! Under Wine (and so under Proton) a view of a section that is committed whole is put over a
//! placeholder in two system calls, and between them the address is private zero-filled memory
//! that can be read and written without a fault; a write made then is thrown away. The layer
//! gives that moment to the title's threads in two ways, and a run's log could not say how
//! often. Nothing here changes what either does.
//!
//! - **Views cut.** The runtime cannot give back part of a view, so `xmem.rs` `unmap` unmaps
//!   the whole view and maps what stays again; pages the title never gave up are away for that
//!   long. [`title_memory_cut`] is called there, once for each view the host really unmapped
//!   (a view only in our books, `VICTORY_LAZY_VIEWS`, has no host view and no window), with
//!   the pages that stay. Two figures: views cut, and the 64 KiB pages that were away for it,
//!   summed (a page away in two cuts is counted twice).
//! - **Writes sent back unasked.** The fault handler (`watch.rs`) makes a title thread's
//!   faulted write again without asking Windows whether the address is writable
//!   ([`crate::watch`]'s `again`). Counted when that is done while a change of mapping is under
//!   way (`watch::changes` odd): the write that falls into the open moment is one of these.
//!   One that is sent back with no change under way is not counted, and neither is the write
//!   of a run with `VICTORY_FAULT_ASK=1`, which asks first.
//!
//! The counts say how often a title could have met the moment, not that it did: a meeting
//! leaves nothing behind.
//!
//! The switch is off unless exactly `1` (`asked_for!`, read once). Unset, no counter is
//! touched and no line is printed: the fault handler pays one read of the cached switch, and
//! only on the path that sends a write back; `unmap` pays one read where it cuts a view. Set,
//! the fault handler adds one relaxed atomic (after one relaxed load of the count of changes)
//! and `unmap` adds two; no lock anywhere.
//!
//! Thread: the adds run on the title's threads (the handler) and on the runtime's (`unmap`);
//! [`log`] runs where `memory now` does, on the once-a-second sweep: the `victory-sweep`
//! thread with `VICTORY_SWEEP_ASYNC=1`, else the thread that submits, at a present. It reads
//! atomics only, and says a line only when a figure has changed since the last one.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};

/// Whether `VICTORY_REMAP_MEETS=1` (any other value or none: off). Read once, as `asked_for!`
/// does; under `diagnostics` or `ab` it follows `VICTORY_AB`.
pub(crate) fn on() -> bool {
    crate::asked_for!("VICTORY_REMAP_MEETS")
}

/// The counts, kept only where `on` says so.
pub(crate) struct Meets {
    on: fn() -> bool,
    cut: AtomicU64,
    kept: AtomicU64,
    unasked: AtomicU64,
}

impl Meets {
    pub(crate) const fn new(on: fn() -> bool) -> Meets {
        Meets { on, cut: AtomicU64::new(0), kept: AtomicU64::new(0), unasked: AtomicU64::new(0) }
    }

    /// A view was unmapped whole so that `kept` pages of it, which the title had not given up,
    /// could be mapped again.
    pub(crate) fn cut(&self, kept: u64) {
        if (self.on)() {
            self.cut.fetch_add(1, Relaxed);
            self.kept.fetch_add(kept, Relaxed);
        }
    }

    /// A faulted write was made again with no question asked; `changes` is
    /// [`crate::watch::changes`], looked at only if the switch is on. Odd: a change of mapping
    /// is under way.
    pub(crate) fn unasked(&self, changes: fn() -> u64) {
        if (self.on)() && changes() & 1 == 1 {
            self.unasked.fetch_add(1, Relaxed);
        }
    }

    /// The figures now.
    pub(crate) fn figures(&self) -> Figures {
        Figures { cut: self.cut.load(Relaxed), kept: self.kept.load(Relaxed), unasked: self.unasked.load(Relaxed) }
    }
}

/// The layer's counts.
pub(crate) static MEETS: Meets = Meets::new(on);

/// What one line says, each in the units of its counter.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct Figures {
    /// Views the runtime unmapped whole so that part of them could stay.
    pub cut: u64,
    /// The 64 KiB pages of those views that stayed, summed over the cuts.
    pub kept: u64,
    /// Faulted writes sent back unasked while a change of mapping was under way.
    pub unasked: u64,
}

/// [`Figures`] now, for the runtime's own tests.
pub fn title_memory_meets() -> Figures {
    MEETS.figures()
}

/// The runtime unmapped a view whole so that `kept` pages (64 KiB each) of it, which the title
/// had not given up, could be mapped again (`xmem.rs` `unmap`). One read of a cached switch
/// when `VICTORY_REMAP_MEETS` is not set.
pub fn title_memory_cut(kept: u64) {
    MEETS.cut(kept);
}

/// The line for `f`.
pub(crate) fn text(f: &Figures) -> String {
    format!(
        "remap meetings (VICTORY_REMAP_MEETS=1), since the start: title views unmapped whole so that part could stay and \
         be mapped again {} times, with {} pages of 64 KiB that the title had not given up away for it (summed over the \
         cuts); {} writes of title threads that faulted were sent back without asking Windows while a change of mapping \
         was under way",
        f.cut, f.kept, f.unasked,
    )
}

/// Said once a second beside `memory now` ([`crate::host`]'s sweep), if asked for and a figure
/// has changed since the last time.
pub(crate) fn log() {
    if on() && due(&MEETS, &SAID) {
        tracing::info!("{}", text(&MEETS.figures()));
    }
}

/// The figures last said, as [`Figures`] in three places.
static SAID: [AtomicU64; 3] = [const { AtomicU64::new(0) }; 3];

/// Whether a figure differs from the one in `said`, which is then brought up to date.
fn due(meets: &Meets, said: &[AtomicU64; 3]) -> bool {
    let f = meets.figures();
    [f.cut, f.kept, f.unasked].iter().zip(said).fold(false, |changed, (n, s)| s.swap(*n, Relaxed) != *n || changed)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A view cut three times counts three, and the pages that stayed add up.
    #[test]
    fn a_view_cut_three_times_counts_three() {
        let m = Meets::new(|| true);
        m.cut(3);
        m.cut(1);
        m.cut(2);
        assert_eq!(m.figures(), Figures { cut: 3, kept: 6, unasked: 0 });
    }

    /// An unasked retry during a change counts one; one outside a change, none.
    #[test]
    fn an_unasked_retry_counts_only_while_a_change_is_under_way() {
        let m = Meets::new(|| true);
        m.unasked(|| 7); // odd: under way
        assert_eq!(m.figures().unasked, 1);
        m.unasked(|| 8); // even: none
        m.unasked(|| 0);
        assert_eq!(m.figures().unasked, 1);
        m.unasked(|| 1);
        assert_eq!(m.figures().unasked, 2);
    }

    /// With the switch off nothing is kept, and the count of changes is not even looked at.
    #[test]
    fn with_the_switch_off_nothing_is_kept() {
        let m = Meets::new(|| false);
        m.cut(5);
        m.unasked(|| panic!("looked at the count of changes with the switch off"));
        assert_eq!(m.figures(), Figures::default());
    }

    /// The statics read the switch the layer reads: unset (as a test run has it), nothing is
    /// kept.
    #[test]
    fn the_counts_of_the_layer_stay_at_zero_while_the_switch_is_unset() {
        if on() {
            return; // `VICTORY_REMAP_MEETS=1` is in this run's environment
        }
        let before = title_memory_meets();
        title_memory_cut(4);
        MEETS.unasked(|| 1);
        assert_eq!(title_memory_meets(), before);
    }

    /// The count of changes the line's second figure is judged by is odd while the runtime
    /// holds a change, which no other thread's change can end meanwhile.
    #[test]
    fn the_layers_count_of_changes_is_odd_while_one_is_held() {
        let held = crate::watch::title_memory_remapping();
        assert_eq!(crate::watch::changes() & 1, 1);
        let m = Meets::new(|| true);
        m.unasked(crate::watch::changes);
        assert_eq!(m.figures().unasked, 1);
        drop(held);
    }

    /// The line for figures made up here.
    #[test]
    fn the_line_says_each_figure_with_what_it_is() {
        let f = Figures { cut: 12, kept: 345, unasked: 6 };
        assert_eq!(
            text(&f),
            "remap meetings (VICTORY_REMAP_MEETS=1), since the start: title views unmapped whole so that part could stay and \
             be mapped again 12 times, with 345 pages of 64 KiB that the title had not given up away for it (summed over the \
             cuts); 6 writes of title threads that faulted were sent back without asking Windows while a change of mapping \
             was under way"
        );
    }

    /// The line is due only when a figure has changed since the last one.
    #[test]
    fn a_line_is_due_only_when_a_figure_changed() {
        let m = Meets::new(|| true);
        let said = [const { AtomicU64::new(0) }; 3];
        assert!(!due(&m, &said));
        m.cut(2);
        assert!(due(&m, &said));
        assert!(!due(&m, &said));
        m.unasked(|| 1);
        assert!(due(&m, &said));
        assert!(!due(&m, &said));
    }
}
