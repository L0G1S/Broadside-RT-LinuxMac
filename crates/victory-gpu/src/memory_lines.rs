//! The card's memory the layer holds and no line of a normal build named: one
//! line beside `memory now`, with `VICTORY_MEMORY_LINES=1`.
//!
//! A run's own total on the card ran 2.0 to 2.5 GB past what the lines
//! explained. Some of the parts were counted already, but only with the
//! `diagnostics` feature (`pool::memory()`, `copystat`), or only estimated
//! (the render targets kept in `room_terms`), or not at all (the scratch
//! buffers each host list keeps). This puts them in one line, in every build.
//!
//! The switch is off unless exactly `1` (`asked_for!`, read once). Unset, no
//! counter here is touched, no line is printed, and what each place that
//! counts does is one read of the cached switch where a thing is made or let
//! go. Set, a thing made or let go is one atomic add (a compare-and-swap
//! loop for the subtraction, so that it cannot go under zero): no lock, no
//! walk over a list. The figures, and where they come from:
//!
//! - host textures the title does not fill from its own memory (render
//!   targets and whatever the host writes): `HOST_TEXTURES` less `KINDS`, which
//!   `HostTexture::new` and its `drop` keep in every build already; the pages
//!   of aliased targets (`alias_rt::allocated_bytes`) beside them;
//! - the texture blocks (`pool.rs`, the two pools of textures, 64 MiB each): the
//!   blocks alive are [`TEXTURE_BLOCKS`], added in `Pool::add`, the one place
//!   a block is made, and taken off in `Pool::reclaim`, the one place one is
//!   let go; the bytes textures hold of them are `HELD`, kept in every build
//!   already. Their difference is the bytes no texture holds: free, or resting
//!   until the two seconds after a texture's piece came back are over. How much
//!   of it is free alone needs the pools' locks (`texture_room`), which the
//!   frames take, so it is not here;
//! - the card sides of copies of title buffers: three counters `shadow.rs` keeps in
//!   every build already ([`crate::shadow::card_side_bytes`]);
//! - the scratch buffers host lists keep on the card ([`LIST_SCRATCH`]: count
//!   and bytes): added where `uav_pool::take_uav` hands one out (from the pool
//!   or made), taken off where one is let go back to the pool or dropped
//!   (`give_uavs`, the drop in `retire_uavs_at`, the batch buffers a reset
//!   drops). Buffers waiting for the card to finish with them (`RETIRED_UAVS`)
//!   and the batch buffers kept for reuse (`BATCH_SPARES`) are still counted as
//!   taken. A buffer a caller drops without giving it back is counted for good
//!   (none is known); beside them, what the pool itself keeps
//!   (`UAV_SPARE_STATS`, kept in every build already).
//!
//! Left out: the descriptor heaps, the swap chain's buffers and the passes' own
//! buffers (`indirect`, `compose`, `ambient`): nothing counts them, and one
//! counter for each would be more places than this adds. The tiles' bytes
//! (`tiles::given_total`) are off in the runs this was made for. The PC's
//! memory (staging and upload blocks) is another line's.
//!
//! Thread: [`log`] runs where `memory now` does, on the once-a-second sweep: the
//! `victory-sweep` thread with `VICTORY_SWEEP_ASYNC=1`, else the thread that
//! submits, at a present. It reads atomics only.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};

/// Whether `VICTORY_MEMORY_LINES=1` (any other value or none: off). Read once,
/// as `asked_for!` does; under `diagnostics` or `ab` it follows `VICTORY_AB`, so
/// [`Alive`] subtracts without going under zero.
pub(crate) fn on() -> bool {
    crate::asked_for!("VICTORY_MEMORY_LINES")
}

/// A count and the bytes of things alive, kept only where `on` says so.
pub(crate) struct Alive {
    on: fn() -> bool,
    count: AtomicU64,
    bytes: AtomicU64,
}

impl Alive {
    pub(crate) const fn new(on: fn() -> bool) -> Alive {
        Alive { on, count: AtomicU64::new(0), bytes: AtomicU64::new(0) }
    }

    /// One thing of `bytes` was made.
    pub(crate) fn made(&self, bytes: u64) {
        if (self.on)() {
            self.count.fetch_add(1, Relaxed);
            self.bytes.fetch_add(bytes, Relaxed);
        }
    }

    /// One thing of `bytes` was let go.
    pub(crate) fn gone(&self, bytes: u64) {
        self.gone_many(std::iter::once(bytes));
    }

    /// Things of these sizes were let go: the switch is looked at once, and
    /// the sizes only if it is on.
    pub(crate) fn gone_many(&self, sizes: impl Iterator<Item = u64>) {
        if !(self.on)() {
            return;
        }
        let (count, bytes) = sizes.fold((0, 0u64), |(n, sum), size| (n + 1, sum.saturating_add(size)));
        let _ = self.count.fetch_update(Relaxed, Relaxed, |v| Some(v.saturating_sub(count)));
        let _ = self.bytes.fetch_update(Relaxed, Relaxed, |v| Some(v.saturating_sub(bytes)));
    }

    /// How many are alive, and their bytes.
    pub(crate) fn now(&self) -> [u64; 2] {
        [self.count.load(Relaxed), self.bytes.load(Relaxed)]
    }
}

/// The blocks of the two texture pools (`pool.rs`: `TEXTURES` and `SMALL`).
pub(crate) static TEXTURE_BLOCKS: Alive = Alive::new(on);

/// The scratch buffers host lists have taken from `uav_pool` and not given back.
pub(crate) static LIST_SCRATCH: Alive = Alive::new(on);

/// What one line says, each in the units of its counter.
#[derive(Debug, Default, PartialEq, Eq)]
pub(crate) struct Figures {
    /// Host textures not filled from title memory: alive, bytes.
    pub(crate) targets: [u64; 2],
    /// Bytes of the physical pages aliased targets hold.
    pub(crate) aliased: u64,
    /// Texture blocks alive, their bytes, and the bytes textures hold of them.
    pub(crate) blocks: [u64; 3],
    /// The bytes of the card sides of copies of title buffers, and of the hashes kept for them.
    pub(crate) copies: [u64; 2],
    /// Scratch buffers taken by host lists: alive, bytes.
    pub(crate) lists: [u64; 2],
    /// Scratch buffers the pool keeps: alive, bytes.
    pub(crate) kept: [u64; 2],
}

/// The figures now. Atomic loads only.
pub(crate) fn figures() -> Figures {
    let [textures, texture_bytes] = [0, 1].map(|i| crate::resource::HOST_TEXTURES[i].load(Relaxed));
    let [filled, filled_bytes] = [0, 1].map(|i| crate::resource::KINDS[i].load(Relaxed));
    Figures {
        targets: [textures.saturating_sub(filled), texture_bytes.saturating_sub(filled_bytes)],
        aliased: crate::alias_rt::allocated_bytes(),
        blocks: crate::pool::texture_blocks(),
        copies: crate::shadow::card_side_bytes(),
        lists: LIST_SCRATCH.now(),
        kept: [
            crate::host::uav_pool::UAV_SPARE_STATS[2].load(Relaxed),
            crate::host::uav_pool::UAV_SPARE_STATS[3].load(Relaxed),
        ],
    }
}

/// The line for `f`.
pub(crate) fn text(f: &Figures) -> String {
    let mb = |bytes: u64| bytes >> 20;
    format!(
        "memory lines (VICTORY_MEMORY_LINES=1), the card's memory the layer holds: host textures the title does not fill \
         (render targets and what the host writes) {} alive, {} MB, and {} MB of aliased pages beside them; texture blocks {} of \
         {} MB, {} MB held by textures and {} MB not held (free, or resting after a texture let go); card sides of copies of \
         title buffers {} MB, and {} MB of hashes kept for them; scratch buffers host lists hold {} ({} MB), kept in the pool \
         {} ({} MB)",
        f.targets[0],
        mb(f.targets[1]),
        mb(f.aliased),
        f.blocks[0],
        mb(f.blocks[1]),
        mb(f.blocks[2]),
        mb(f.blocks[1].saturating_sub(f.blocks[2])),
        mb(f.copies[0]),
        mb(f.copies[1]),
        f.lists[0],
        mb(f.lists[1]),
        f.kept[0],
        mb(f.kept[1]),
    )
}

/// Said once a second beside `memory now` ([`crate::host`]'s sweep), if asked for.
pub(crate) fn log() {
    if on() {
        tracing::info!("{}", text(&figures()));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Things made and let go give their figures, and then none.
    #[test]
    fn made_then_let_go_gives_the_figure_and_then_zero() {
        let alive = Alive::new(|| true);
        assert_eq!(alive.now(), [0, 0]);
        alive.made(64 << 20);
        alive.made(64 << 10);
        assert_eq!(alive.now(), [2, (64 << 20) + (64 << 10)]);
        alive.gone(64 << 10);
        assert_eq!(alive.now(), [1, 64 << 20]);
        alive.gone_many([64u64 << 20].into_iter());
        assert_eq!(alive.now(), [0, 0]);
    }

    /// A subtraction without an addition (the switch turned on while things
    /// were alive, under `VICTORY_AB`) stops at zero.
    #[test]
    fn letting_go_of_what_was_not_counted_stops_at_zero() {
        let alive = Alive::new(|| true);
        alive.made(100);
        alive.gone_many([60u64, 60, 60].into_iter());
        assert_eq!(alive.now(), [0, 0]);
    }

    /// With the switch off nothing is counted.
    #[test]
    fn with_the_switch_off_nothing_is_counted() {
        let alive = Alive::new(|| false);
        alive.made(64 << 20);
        alive.gone(1);
        alive.gone_many([1u64, 2].into_iter());
        assert_eq!(alive.now(), [0, 0]);
    }

    /// The statics read the switch the layer reads: unset (as a test run
    /// has it), nothing is kept.
    #[test]
    fn the_counters_of_the_layer_stay_at_zero_while_the_switch_is_unset() {
        if on() {
            return; // `VICTORY_MEMORY_LINES=1` is in this run's environment
        }
        let alive = Alive::new(on);
        alive.made(64 << 20);
        assert_eq!(alive.now(), [0, 0]);
    }

    /// The line for figures made up here.
    #[test]
    fn the_line_says_each_figure_with_what_it_is() {
        let f = Figures {
            targets: [12, 1610 << 20],
            aliased: 300 << 20,
            blocks: [57, 57 * (64 << 20), 2500 << 20],
            copies: [881 << 20, 3 << 20],
            lists: [1533, 96 << 20],
            kept: [20, 5 << 20],
        };
        assert_eq!(
            text(&f),
            "memory lines (VICTORY_MEMORY_LINES=1), the card's memory the layer holds: host textures the title does not fill \
             (render targets and what the host writes) 12 alive, 1610 MB, and 300 MB of aliased pages beside them; texture \
             blocks 57 of 3648 MB, 2500 MB held by textures and 1148 MB not held (free, or resting after a texture let go); \
             card sides of copies of title buffers 881 MB, and 3 MB of hashes kept for them; scratch buffers host lists hold \
             1533 (96 MB), kept in the pool 20 (5 MB)"
        );
        // Blocks no texture holds of: nothing under zero.
        let f = Figures { blocks: [1, 64 << 20, 100 << 20], ..Figures::default() };
        assert!(text(&f).contains("1 of 64 MB, 100 MB held by textures and 0 MB not held"));
    }
}
