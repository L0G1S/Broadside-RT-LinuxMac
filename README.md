# Broadside-RT for Linux and Mac

> **A developer tool.** It runs an Xbox Series title that you built or dumped yourself, on your own PC. **No game
> files are included**: no game code, assets, keys or dumps, and none are provided or linked. It is not affiliated
> with or endorsed by Microsoft, NVIDIA or any publisher.
>
> **No titles, anywhere.** No file, commit message, issue or pull request in this project may name a copyrighted
> title, its publisher, its characters or its places. See [AGENTS.md](AGENTS.md) and
> [docs/asset-policy.md](docs/asset-policy.md).

This is a fork of [Broadside-RT](https://github.com/Kemerd/Broadside-RT), a layer that runs a console title's own
machine code natively on Windows and stands in for the console's graphics and system interfaces, tuned for NVIDIA RTX
cards. The aim of this fork is to take it to Linux under Proton first, and to Apple silicon later, each feature as a
phase that is shown to work before the next one starts ([the plan](docs/linux-macos-plan.md)).

## Where it stands on Linux

**The program runs under Proton. It is not stable there yet.** It starts, translates the title's shaders and draws
the menus and the world. The runs below show how far that goes and how they ended; the record, with dates, commits,
versions and what was not checked, is [docs/linux-proton.md](docs/linux-proton.md).

| PC and run | Frame rate | How it ended |
|---|---|---|
| RTX 4090, Arch, i9-14900KF: played for hours over two days, runs of 9 to 16 minutes measured | 25 to 28 fps headless in the prologue; about 20 in play at 1440p, with DLSS frame generation doubling what is shown | runs ended by `Xid 13` or `Xid 109` after 2 to 14 minutes until one setting was changed; a cutscene faulted (`Xid 31`) until another |
| RTX 5070 Laptop (8 GB), Nobara, Series S profile, nine starts of up to ten minutes; DLSS and frame generation loaded in runs 8 and 9 only | median 3.1, 7.7, 6.3, 7.7 and 7.7 fps (runs 1 to 4 and 6); run 9, with DLSS and frame generation 2x: 5.3 rendered and 10.6 shown (the summary tool reads 7.4 rendered for run 6) | ten minutes; `Xid 13` after 7 min 21 s; `Xid 109` after 8 min 26 s; ten minutes; no fault in runs 5 to 9 (run 6 ten minutes, run 9 closed after 5 min 14 s) |

- On the 4090 PC, with `VK_NV_raw_access_chains` off there was no `Xid 13` or `109` in two runs of 16 minutes, six of
  9 to 10 and some hours of play, and with `no_descriptor_heap` four of four runs passed the cutscene; the launcher
  sets both. Single frames in the slow scenes took 100 to 400 ms, nearly all on the submitting thread asking the
  write watch what the title wrote, and in one run of four the rate fell to 0.2 fps for minutes.
- On the laptop the card was full in each of the five ten-minute runs (7.76 of 8.15 GB); in the first four the long
  frames were pipelines made for the first time, and the kernel logged a failed mapping of the card's memory 2 min 55
  s before the first fault and 3 min 32 s before the second, in neither of the other runs. The record says that four
  runs show no cause. Runs 5 to 9 left no line of the card in the kernel's log. Run 6 (a newer build, a warm prefix,
  the laptop's own panel: a playtest, not run 4 again) ran its ten minutes, but the rate fell to 2.6 to 3.8 fps in its
  last two minutes. Run 9 had DLSS Super Resolution and 2x frame generation in the title under Proton on the laptop
  for the first time: five minutes, 853 frames upscaled and none failed, the world rendered at 5.3 a second (run 6:
  7.4) and shown at 10.6; Streamline logged an error with every present (half the log's lines), and the preload that a
  first start with frame generation runs took 9 min 46 s in run 8, with four children hung. By the layer's own counts
  the card works 72 to 82 ms of a frame of 135 to 165 ms and stands idle for half or more of the long frames, in which
  the lock on the title's memory is held three quarters of the time: neither side alone is the limit, and no cause is
  shown. The tester's eye: run 6 the best picture so far; run 9 "a bit smoother" and "just barely unplayable", with
  pop-in. Two of the five ten-minute runs ended in a card fault: one clean run does not make it stable.
- The plan's own definition of stable (ten runs of 30 minutes and one of two hours without a device loss, on two PCs,
  and more) is not met: the soak script exists and has not been run with the real launcher and the title
  ([What "stable" means](docs/linux-macos-plan.md#what-stable-means), [docs/linux-proton.md](docs/linux-proton.md)).
- Not run: HDR, ray tracing, 32:9 and 21:9, AMD and Intel cards (`--amd` has never been tried on one), a start from
  Steam, anything against Windows on the same PC. No Mac is on the test bench yet.

## Try it on Linux

You need your own dump of the title. The Windows build is cross-compiled on Linux and run by Proton.

```sh
cargo install --locked cargo-xwin     # also needs clang, lld and LLVM's llvm-ar and llvm-lib
cargo xwin build --release --locked -p victory --target x86_64-pc-windows-msvc
scripts/play-proton.sh --check        # the preflight: one line per check, starts nothing
scripts/play-proton.sh --game /path/to/your/dump --fetch
```

It needs Proton Experimental (the launcher finds Steam's) and uses `umu-run` where that is installed.
`--check` looks at the PC (memory, swap, `vm.max_map_count`, `/dev/ntsync`, kernel and driver age, sound, which card
renders) and ends with 2 where a start would be refused. `--fetch` gets the files a start needs and lacks, each from
its maker. The launcher keeps its own prefix, sets what the runs found to be needed, and never ends a run by force;
`scripts/play-proton.sh --help` and the header of the script list the options. Build steps, the manual `umu-run`
command, the Steam route and every run's record: [docs/linux-proton.md](docs/linux-proton.md).

## Done since the fork

Thirty-two pull requests, #67 to #98, by phase of [the plan](docs/linux-macos-plan.md#phases-at-a-glance).
[docs/linux-proton.md](docs/linux-proton.md) says for each change what was exercised and what was not; most of it
was tested without the title and without a card.

**The plan and its records.** The plan for Linux and then macOS, with the test bench and how each step is validated
(#67, #71, #84); the records of what the logs, the driver's source and Wine showed (#78, #89, #98).

**Phase 0, groundwork.** The pre-commit hook, the BC7 tests and the composer under Proton (#68);
placeholders under Wine, and a part let go by its own address behind `VICTORY_PLACEHOLDER_PARTS=1` (#69); a Linux job
in CI that cross-builds with `cargo-xwin` and runs the test programs under Wine (#86), keeping each program's whole
output (#93); test fixes under Wine: shader tests return early without a device (#72), stand-in images that are
mapped (#90), the XMA2 voice test returns early without a playback device (#94), and two tests that raced (#95,
#96); `scripts/play-proton.sh --check` and the preflight (#79).

**Phase 1, one command to the world.** `scripts/play-proton.sh`, the counterpart of `PLAY.cmd` (#70); fetch scripts
for DXC, AMD's FSR files and Ray Reconstruction's two files, and `--fetch` (#81, #85); an orderly end of a run, with
F1's restarts made requests for the launcher, which starts the title again (#87, #88) and clears the shader caches
when asked (#91); `--steam`, the launcher as the wrapper in Steam's launch options (#92, not yet tried from a real
Steam).

**Phase 2, shaders and pipelines.** `VICTORY_WARM_JOBS` limits the processes the warm starts (#73); six helper
passes fall back to DXC where the system's compiler refuses (#74); `VICTORY_WARM_CHILD_LOGS=1` gives each of the
warm's processes a log of its own under Wine (#97).

**Phase 3, stability and crash reports.** Crash records kept apart under Wine, where an append is two steps (#75);
the launcher reads the kernel's log while a run goes, says a stop sign at once and can ask the window to close
(#76); `scripts/soak-proton.sh`, a series of runs through the launcher (#82); `VICTORY_MEMORY_LINES=1`, a line for
the card's memory the layer holds that no line named (#83).

**Phase 4, speed under Wine.** Thread running times for `VICTORY_FRAME_BOUND` and `VICTORY_TIMELINE` where
`QueryThreadCycleTime` fails, read from `GetThreadTimes`, good to about 10 ms a second (#77).

**Phase 12, AMD and Intel cards.** `scripts/play-proton.sh --amd`, the mode `LaunchAMD.bat` is for (#80).

The rule for what changes the layer (the plan's D2, [AGENTS.md](AGENTS.md)): behind a `VICTORY_*` switch that is off
by default, and where it is Wine's alone also behind a check for Wine, so that Windows behaves as before.

## Next

From [the plan](docs/linux-macos-plan.md#phases-at-a-glance), in the order of dependence:

- Phase 3 to its exit: the soak on two NVIDIA PCs. The cause of the 8 GB laptop's two faults is not known.
- Phase 4: the write watch and the guards, which took nearly all of the slow frames; the frame rate target is set
  again once this has measured where the time goes.
- Phases 5 to 13, which can run side by side once Phase 3 is done: DLSS Super Resolution, Reflex, frame generation
  2x to 6x, ray tracing, Ray Reconstruction, 32:9 and 21:9, HDR10, AMD and Intel cards, and playing it (menus,
  input, sound, saves).
- Phase 14: distributions and packaging. This README says Linux is supported, and on what, only when the plan's
  definition of stable holds.
- macOS: the same Windows build under Apple's D3DMetal, after Linux's Phase 3. Phase M0 is a gate that decides
  whether it can exist; it needs an Apple silicon Mac, M3 or later, with 32 GB of unified memory or more.

## Windows

Windows is as upstream's README says, and that file stays the reference for everything this fork has not changed:
the launcher, ray tracing on the RTX cores, DLSS, frame generation up to 6x, HDR10, 32:9, the measurements and how
to report a crash: [docs/README-broadside-rt.md](docs/README-broadside-rt.md). The READMEs of the bases it stands on
are kept beside it: [foxhound](docs/README-foxhound.md) and [fxceless's fork](docs/README-fxceless.md).

## Building

`rust-toolchain.toml` pins Rust 1.98.1 and the `x86_64-pc-windows-msvc` target. On Windows, `cargo build --release`
(with the Visual Studio Build Tools); on Linux, `cargo xwin build` as above. The tree is held to
`cargo clippy --workspace --all-targets --locked -- -D warnings` (also with `--all-features`) and
`cargo test --workspace --locked`; the suite needs no game data and no GPU. The launcher's tests are
`python3 -m unittest discover -s tests/linux`. Install the hook with `cargo xtask install-hooks`: `cargo xtask policy`
keeps game data out of the tree. Read [AGENTS.md](AGENTS.md) and [docs/architecture.md](docs/architecture.md) before
changing anything; there is no `cargo fmt` gate and the tree is not rustfmt-clean.

## Credits

A tree of other people's work with a little on top; the history is kept.

- [Broadside-RT](https://github.com/Kemerd/Broadside-RT) is this fork's upstream. Its README says it is based on
  [VIctory-NVIDIA](https://github.com/trustno1-coder/VIctory-NVIDIA) by trustno1-coder, and that since 2026-11-26 it
  stands on [foxhound](https://github.com/readmet3xt-lab/foxhound) by readmet3xt-lab.
- [VIctory](https://github.com/Marvisak/VIctory) by Marvisak and its contributors: the loader, the runtime services,
  the Direct3D 12 back end and the shader recompiler. Through foxhound and upstream, the work of
  [fxceless](https://github.com/fxceless/victory-fork), [avatarmanz](https://github.com/avatarmanz/VIctory-7900XTX),
  [codec-d](https://github.com/codec-d/cool_fox), [DexNom](https://github.com/DexNom/VIctory),
  [Belobug](https://github.com/Belobug/VIctory-Belobug-AMD) and the others upstream's README names.
- For Linux: BrayanOfficiel's `wineserver-view-tree.patch` (VIctory-linux), and the finding in Marvisak/VIctory#542
  that led to `VK_NV_raw_access_chains` being turned off. NVIDIA Streamline, DLSS and Reflex are NVIDIA's and are
  loaded at run time from files you fetch yourself.
- Much of this fork's code was written with [Claude Code](https://claude.com/claude-code).

## Licence

GPL-3.0-or-later, as VIctory and foxhound. See [LICENSE](LICENSE). The one file that is not covered, the format's
constant tables, is named in [docs/asset-policy.md](docs/asset-policy.md).
