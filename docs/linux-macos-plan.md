# Linux and macOS: the plan

This fork's aim is a layer that runs the title stably on Linux, and later on
macOS on Apple silicon. This file is the plan: what is decided, in which order
the work goes, and how each step is shown to work before the next one starts.
What runs have found so far is in [linux-proton.md](linux-proton.md); this file
points there rather than repeating it, and results go there as they come.

Written 2026-11-29. Every version, date and number below says where it came
from. Where something is not known, it says so.

## Where it stands

From [linux-proton.md](linux-proton.md), runs on several Linux PCs (RTX 3080,
3080 Ti, 4060 Laptop, 4090 and 5080) between 2026-11-27 and 2026-11-28:

- The Windows build is cross-compiled on Linux with `cargo-xwin` and runs under
  Proton (`umu-run` or `proton runinprefix`). One RTX 4090 PC played for hours
  over two days at DLSS Quality with DLSS frame generation 2x. DLSS Super
  Resolution also passed `victory upscaler-check --device` on an RTX 3080.
- It took, by hand: a vkd3d-proton newer than the one Proton bundled then;
  `VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains` against GPU hangs (Xid 13
  and 109); `VKD3D_CONFIG=no_descriptor_heap` against an MMU fault in one
  cutscene (Xid 31); NVIDIA's shader disk cache set by hand, at a size under
  4 GiB; `VICTORY_FULLSCREEN=1`; and, for speed, a Wine server rebuilt with a
  tree of memory views.
- Open: the slow scenes have single frames of 100 to 400 ms, nearly all of it
  on the submitting thread asking the write watch and the guards what the title
  wrote; one run in four fell to 0.2 fps. HDR, frame generation above 2x, Ray
  Reconstruction, ray tracing, ultrawide, AMD and Intel cards and long
  sessions were not tried. A 16 GiB laptop paged hard.

Found on the development laptop (below) while writing this plan:

- Both Proton 11 builds installed there (Experimental 11.0-20261123b and
  11.0-2e) already keep write watches with the kernel's own tracking: their
  `ntdll.so` has the `kernel_writewatch_*` functions and the `PAGEMAP_SCAN`
  and `UFFDIO_WRITEPROTECT` error strings. A newer Proton is therefore
  unlikely to remove the write watch's cost by itself.
- Proton Experimental 11.0-20261123b bundles vkd3d-proton at a master commit of
  2026-11-23 (`30b0eb9bc`, after the v3.1 release of 2026-10-28 and after
  `VK_EXT_descriptor_heap` became its default on 2026-10-22), DXVK
  v3.1.1-240 and dxvk-nvapi v0.9.3-13. Proton 11.0-2e bundles vkd3d-proton of
  2026-07-29 and dxvk-nvapi v0.9.2. (Each Proton's
  `files/lib/wine/*/version`; commit dates from the vkd3d-proton repository.)
- That Proton turns dxvk-nvapi on by itself when it finds an NVIDIA driver;
  its switches are `PROTON_DISABLE_NVAPI` and `PROTON_FORCE_NVAPI`, so
  `PROTON_ENABLE_NVAPI=1` no longer does anything there. It has no switch for
  HDR or for Wine's Wayland driver (those are in Proton-GE and proton-cachyos).
- NVIDIA's Linux gaming page for the 620 driver lists DLSS Super Resolution,
  Ray Reconstruction, Frame Generation and DLAA for games under Proton, and
  Reflex through dxvk-nvapi "out of the box for DirectX games". It does not
  mention multi frame generation.

Found in the code while writing this plan (read, not run):

1. There is one hard stop at the start: a Direct3D 12 device of feature level
   12_0 with shader model 6.6 and a root signature with directly indexed
   heaps, or the process ends with status 3 (`require_direct_heaps`,
   `crates/victory-gpu/src/host.rs`). Nearly everything else is refused per
   pipeline with a logged reason, or falls back.
2. Every download (`get-dlss`, `get-fsr`, `get-d3d12`, `get-mfg`, the
   first-start offers, the Ray Reconstruction files) and every F1 restart (save
   and restart, preload shaders, clear shader cache, import save) runs Windows
   PowerShell (`apps/victory/src/play.rs`, `crates/victory-gpu/src/host/menu.rs`).
   Proton has a `powershell.exe`, but it is Wine's stub: told to `exit 7` it
   does nothing and answers 0 (tried on 2026-11-29 with Experimental
   11.0-20261123b; `cmd.exe /c "exit 7"` answered 7). The layer finds the file,
   so under Proton a download looks done, and a restart looks started and the
   running game then ends itself. No exit status can tell. A restart without a shell already exists: `relaunch()` and
   `wait_for_previous()` in `crates/victory-hle/src/modules/lifecycle.rs`. It
   is not the way under the Linux launcher (Phase 1, work item 2).
3. The helper shaders the layer compiles at run time try the system's
   `D3DCompile` and then DXC (`crates/victory-gpu/src/hlsl.rs`; the fallback
   linux-proton.md calls "in a pull request of its own" has landed). Only
   `scripts/get-dxc.ps1` fetches DXC, and the four passes of the RTX-cores
   mode and the upscale fallback call `D3DCompile` alone (`rt_records.rs`,
   `rt_leaves.rs`, `rt_decode.rs`, `rt_seal.rs`, `upscale_fallback.rs`). So does
   the in-place probe (`inplace.rs`), which is opt-in.
4. The pipeline library now passes an empty blob as null, which vkd3d-proton
   needs; whether that ends `no host pipeline library` under Proton is not
   yet known, and the error is still dropped when it fails
   (`make(device, &[]).ok()?`, `crates/victory-gpu/src/pipeline/library.rs`).
5. Without a playback device the title freezes on loading
   (`crates/victory-hle/src/modules/audio/output.rs`). Under Wine that is any
   run where no sound server answers.
6. Under Wine the memory budget's "used" figure (`PagefileUsage`) is Wine's
   reading of `/proc`, and the commit-limit handling never fires under
   Linux's overcommit: running out is a kill by the kernel, with no line in
   `crashes.log` (`crates/victory-hle/src/modules/xmem.rs`).
7. `scripts/get-nvidia-dlss.sh` fetches the eight files of DLSS, frame
   generation and Reflex, not Ray Reconstruction's two.
8. `victory upscaler-check` already checks DLSS, Ray Reconstruction, frame
   generation, Reflex, HDR and wide output sizes with stand-in textures, and
   the hidden `victory shader-model` prints the card, the runtime and its
   shader model. Neither needs game files, so most phases below get a check
   of level L1 from them.

## What "stable" means

Linux is stable when all of these hold on two PCs with different
distributions, one of them with an NVIDIA card, versions written down:

1. One command takes a new user from their dump on disk to the title's world,
   from an empty prefix, without typing an environment variable.
2. Ten runs of 30 minutes and one of two hours, from the saves and scenes that
   faulted before, end without a device loss (no `Xid` line in the kernel log),
   without the title's watchdog stop and without a crash.
3. The frame rate on matched scenes is within 15 % of Windows on the same PC
   (dual boot), or of the documented Windows numbers at matched settings. This
   target is set again once Phase 4 has measured where the time goes.
4. Every feature of the Windows build either passes its check below or is
   refused at the start with a plain sentence. Nothing half works.

macOS gets the same definition in Phase M5, once Phase M0 has shown which of
the features can exist there at all.

## Decisions

**D1. Linux runs the Windows build under Proton. No native port.** The layer
stands in for the console's own system and its Direct3D 12 underneath the
title, and it is written against Win32 and D3D12 through and through:
`victory-gpu` is about 250,000 lines with 757 `cfg(windows)` gates and the
`windows` crate in 134 of its 198 files; `victory-hle` has 1,061
`extern "system"` functions and passes the title on to the host's own
kernel32, ntdll, C runtimes, winsock, bcrypt, winhttp, ole32, advapi32,
dbghelp, XAudio2 and Media Foundation (`crates/victory-hle/src/host.rs`). The
title itself is a PE image that calls Win32 through us. A native port would
mean our own PE loader and exception handling, a calling convention changed
on every one of those functions, and then those DLLs written again: Wine. Proton
is also what brings DLSS, Reflex and frame generation to Linux (dxvk-nvapi).
The crates that do not touch the host (`victory-core`, `victory-formats`,
`victory-pe`, `victory-pipeline`, `victory-shader` without its host feature,
`xtask`) are what a native build would get: they build on Linux today, and
their tests pass there but for four in `victory-pe` that read their own
binary as a PE image (tried on 2026-11-29). This is revisited only if Phase 4 finds a cost that
cannot be fixed inside Wine or in how the layer uses it.

**D2. What changes for Wine changes behind switches, and Windows does not
change.** As AGENTS.md asks: new behaviour behind a `VICTORY_*` switch, off by
default, and where it is Wine's alone, also behind `on_wine()` (which asks
ntdll for `wine_get_version`, so it is true under CrossOver too). The Linux
launcher turns on what Linux needs. With the switches unset the layer behaves
on Windows exactly as before.

**D3. The runtime is pinned and every run names it.** Proton Experimental
changes every few days, and three of the faults so far came and went with the
vkd3d-proton version. The launcher uses one recorded Proton build until a new
one has passed the soak of Phase 3, and every run's log folder says which
Proton, vkd3d-proton, DXVK, dxvk-nvapi, driver, Mesa and kernel it ran on.

**D4. macOS comes after Linux Phase 3, as the same Windows build under
Apple's D3DMetal.** On a Mac the title's x86-64 code needs Rosetta 2 whatever
we do, and Wine under Rosetta 2 is how Windows games run there (CrossOver,
Apple's Game Porting Toolkit). D3DMetal turns D3D12 into Metal and DXIL into
Metal's own code, which is the layer's output already. The fixes Linux needs
inside Wine are mostly the ones macOS needs too, so Linux goes first. A
native macOS port is not planned: without Wine, the thread block the title
reads through GS cannot be given to it on macOS by any public means. Phase M0
is a gate: if neither D3DMetal nor the second route (vkd3d-proton on
KosmicKrisp) can run the layer, the macOS track stops there, with the reason
written down.

**D5. Nothing of the title in the tree, here either.** Results are written in
our own words and numbers. Logs, screenshots, captures, traces and the shader
hashes a run prints stay outside the repository (`docs/asset-policy.md`,
AGENTS.md); a run record names a shader by what it does, not by its hash. A
path, log line or crash file can carry a name; take it out before any of it is
quoted.

## How each step is validated

Every phase below ends in checks at one or more of these levels:

| Level | What | Needs |
|---|---|---|
| L0 | builds; clippy and tests pass; the policy check passes | nothing of the game, no GPU |
| L1 | a tool check: `victory upscaler-check`, `shader-model`, `pads`, `config`, or the GPU tests, run under the platform's runtime | the runtime and a GPU; no game files, but for Phase 2's `translate` and precompile and M0's converter, which read the user's dump and start nothing of it |
| L2 | the title reaches its menu, then its world | the user's dump |
| L3 | the feature does what it does on Windows, shown by its own log lines, counters or the F3 panel | the title |
| L4 | soak: ten runs of 30 minutes and one of two hours without a fault | the title, hours |
| L5 | the same on a second PC with another distribution or card | a tester |

A check passes only with its evidence written down. Each run gets a record in
`linux-proton.md` (or its macOS counterpart):

- date, commit, PC (CPU, RAM, card, driver), distribution and kernel;
- Proton build and the vkd3d-proton, DXVK and dxvk-nvapi versions (or the
  CrossOver and D3DMetal versions);
- the launcher command and every switch it set;
- the save or scene, by a name of our own, and how long the run was;
- what was measured, from the layer's line each second (`N fps, N ms/frame
  (N preparing: ...), N draws/frame, dropped N without a host pipeline (N being
  made)`, which `scripts/summarize-frame-log.py` reads): frames a second
  (median and the slowest 1 %), the stage times, pipelines still being made
  at 90 s, memory;
- the kernel's `Xid` and out-of-memory lines from the run's time, if any;
- what was not checked.

Stop signs in any run: an `Xid` line in `journalctl -k`; NVIDIA's `Failed to
insert new mapping node` there (about three minutes before the `Xid` in both
runs of the laptop that had one, in neither that had none); the title's watchdog
stop (`docs/crash-addresses.md`); `DXGI_ERROR_DEVICE_REMOVED` or `HUNG` in the
layer's log; `has overflowed its stack` on stderr; pipelines that stay "being
made". A run that shows one is a failed run, whatever else it showed.

Comparisons are made on the same save and the same settings, with the layer's
own frame count and stage times (F1, STAGE TIMES), not by eye. "Should be
faster" is not a result here either.

## The test bench

| PC | What it can check | What it cannot |
|---|---|---|
| The development laptop: Ryzen AI 9 365 (4 Zen 5 and 6 Zen 5c cores), 32 GB, GeForce RTX 5070 Laptop GPU with 8 GB (driver 620.70.06) and Radeon 880M (RADV, Mesa 27.0-devel, 10.45 GiB of device memory), Nobara 44, kernel 7.3.4, KDE Plasma on Wayland, gamescope 3.16, umu 1.4.4, Proton 10, 11, Hotfix and Experimental | the NVIDIA path including frame generation up to 6x (an RTX 50 card); 8 GB of card memory as the hard case; a laptop's PRIME offload (the panel hangs off the AMD part, so every frame crosses the bus to reach it); the AMD path on RADV, on a card that shares system memory; a 21:9 monitor, 3440x1440 at 100 Hz on HDMI-A-1 of the NVIDIA card (HDR reported by KDE as supported, not yet tried) | HDR on its panel (2560x1440 240 Hz reports HDR incapable); a 32:9 monitor; a desktop card; the cost of the console-only instructions (its Zen 5 has `clzero`, `rdpru`, `mwaitx` and SSE4a, so nothing is emulated) |
| The PCs in linux-proton.md: RTX 4090 on Arch with an i9-14900KF; RTX 3080 and 5080 on CachyOS; an RTX 3080 Ti; RTX 4060 Laptop with 16 GiB | second-PC checks (L5); RTX 30 and 40 behaviour; 16 GiB hosts; an Intel processor | |
| Still needed | a 32:9 monitor; a discrete AMD card; an Apple silicon Mac (M3 or later, 32 GB or more of unified memory to start) | |

The laptop has had the Rust toolchain, `cargo-xwin` and the hook since
2026-11-29 (Phase 0).

## Phases at a glance

| Phase | What | After | Done when |
|---|---|---|---|
| 0 | groundwork: build, CI, the run record | | a clean clone builds on Linux; CI runs the tests under Wine |
| 1 | one command to the world (the launcher) | 0 | three runs in a row from an empty prefix reach the world |
| 2 | shaders, pipelines and the precompile | 1 | a precompile under Proton is kept and used by the next run; no helper is off |
| 3 | stability and crash reports | 2 | the soak (L4) passes on two NVIDIA PCs |
| 4 | speed under Wine | 3 | the frame rate target, or the remaining gap named with its cause |
| 5 | DLSS Super Resolution | 3 | every mode for 15 minutes |
| 6 | NVIDIA Reflex | 5 | off, on and boost behave as on Windows |
| 7 | frame generation, 2x to 6x | 6 | Streamline's counts are exact at every multiple |
| 8 | ray tracing | 2, 3 | both modes run, and the check modes agree with Windows |
| 9 | DLSS Ray Reconstruction | 5, 8 | stable on, and Super Resolution takes over without its files |
| 10 | 32:9 and 21:9 | 3 | docs/dlss.md's 32:9 checklist passes |
| 11 | HDR10 | 3 | HDR10 through gamescope and on the desktop; the SDR notice where there is none |
| 12 | AMD and Intel cards | 3 | the world on RADV and on one discrete AMD card |
| 13 | playing it: menus, input, sound, saves | 1 | the checklist passes |
| 14 | stable: distributions, packaging, reports | all | the definition above holds |
| M0 | macOS feasibility gate | (any time) | one route reaches the world, or the track stops with the reason |
| M1 to M5 | macOS: launcher, shaders, memory on one pool, features, stable | 3, M0 | the definition above holds on a Mac |

Phases 5 to 13 can run side by side once Phase 3 is done; the order in the
table is the order of dependence, not of importance. Their L1 checks need
neither the title nor Phase 3 and can be run as soon as Phase 0 is done.

### First steps

1. Phase 0 on the development laptop: rustup and `cargo-xwin`, a release
   build, `victory.exe config` under `umu-run`, the hooks.
2. The checks that need no game files, early, because they answer open
   questions cheaply: `victory upscaler-check --device` and
   `--validate-framegen --combined` on the laptop's RTX 50 card, for DLSS and for frame
   generation above 2x under Proton.
3. Before writing anything for Linux, read what other forks already did
   (`docs/upstream-pull-requests.md`, the Linux fork that made the Wine server
   patch), as AGENTS.md asks.
4. A first launcher script (Phase 1) and a first run of the title on the
   laptop with the recorded defaults, written into linux-proton.md.

## Linux

### Phase 0: groundwork

**Goal.** Anyone can build, test and run the Windows build from Linux, and
every run says what it ran on.

**Today.** On 2026-11-29 the development laptop built `victory.exe` with
`cargo-xwin` in 66 s, and `config` and `shader-model` ran under Proton (shader
model 6.9 on the RTX 5070, 6.8 on the Radeon 880M; the start asks for 6.6). It
needs LLVM's `llvm-ar` and `llvm-lib` beside clang and lld. Upstream's CI was
red on each of the last 14 pushes to its `main`: clippy fails, and the tests
after it are skipped, so "the Windows job is the gate" does not hold yet.
Behind that, three BC7 tests failed on every system, because the tests' own
reading of the tables was not changed with the decoder's. The hook was
committed without its executable bit, so on Linux and macOS git ignored it
while `install-hooks` reported success. CI runs on `windows-latest` only. `.env` was not ignored
until 2026-11-29; it is now, and the token in it was never committed.

**Work.**

1. Install rustup. `rust-toolchain.toml` brings 1.98.1 and the
   `x86_64-pc-windows-msvc` target; then `cargo install --locked cargo-xwin`.
2. `cargo xtask install-hooks` in every clone that commits.
3. A Linux job in `.github/workflows/ci.yml` beside the Windows one:
   `cargo xwin clippy` with both feature sets, and `cargo xwin test`, which
   runs the test binaries under Wine. The Windows job becomes the gate once it
   is green. The Wine job starts as information; every test that fails only
   under Wine is fixed or named with its reason. On 2026-11-29, 90 failed under
   Wine 11.22 without a display: about 50 in `victory-shader` panic without a
   shader model 6.6 device where they should return early; the RTX-cores
   passes do not compile; four in `watch.rs`; two need a window.
   The four in `watch.rs` failed under Proton too. Looked into the same day,
   they are the tests' own: Wine answers `STATUS_INVALID_INFO_CLASS` to
   `MemoryRegionInformationEx`, so there the layer goes by the runtime's record
   of what it reserved, and these tests make placeholders that nobody records.
   Told of them as the runtime tells, they pass (Wine and Proton, ten runs
   each; broken on purpose, the same four fail). Found on the way, and real: a
   placeholder part released by its own address stays in that record, so it is
   still taken for a hole. `VICTORY_PLACEHOLDER_PARTS=1` corrects it, off by
   default; whether the title releases parts that way needs a run of it. Both
   changes wait on a branch of their own.
4. The run record, made by the launcher (Phase 1) into the log folder before
   the start: distribution, kernel, driver, Mesa, the Proton build and its
   bundled versions (`files/lib/wine/*/version`), the card it will render on,
   every variable it set.
5. A preflight, the Linux counterpart of `Play-MyRig.cmd`'s checks: RAM and
   swap; the card's memory; `vm.max_map_count` (the title keeps about 100,000
   single-page views plus the guards' protection splits, more than the old
   default of 65,530); `/dev/ntsync`; a kernel of 6.7 or later (the write
   watch's tracking); an NVIDIA driver of 615 or later (Reflex); free disk for
   the caches; a sound server that answers; which card renders on a PRIME
   laptop; whether `journalctl -k` can be read.

**Validation.** L0: a clean clone on the laptop builds `victory.exe` with
`cargo xwin build --release --locked -p victory --target
x86_64-pc-windows-msvc`, and `victory.exe config` under `umu-run` names the
prefix's folders. `cargo xtask policy --staged` refuses a staged `.bin`. Both
CI jobs run on a pull request. The preflight's output on the laptop agrees with
what was measured by hand on 2026-11-29 (`vm.max_map_count` 16,777,216,
`/dev/ntsync` present, 8 GB zram and 33 GB swap).

**Exit.** The three L0 checks pass and the run record exists.

### Phase 1: one command to the world

**Feature.** `PLAY.cmd`, the one-click launcher, and `victory.exe`'s own
launcher.

**Today.** `PLAY.cmd`, `LaunchAMD.bat` and `PRECOMPILE.cmd` are cmd scripts.
`victory.exe` started with no arguments runs `play` on the title's executable
beside it or in the current folder, with its own defaults
(`apps/victory/src/play.rs`). Those defaults are not `PLAY.cmd`'s: the cmd
scripts add switches of their own, among them `VICTORY_PIPELINE_SAMPLER_TABLE=1`
and the pipelines-from-pieces set. The first start of a new build with
frame generation on or ready runs `victory preload` before the title (on the laptop,
runs 6 and 7 had it off and none ran; run 8 had it on, and the preload took
9 min 46 s); the warm-up restart is opt-in now
(`VICTORY_WARMUP_RESTART`). Every download and every F1 restart runs Windows
PowerShell, which under Proton is a stub that does nothing and reports
success (item 2 above), and the Steam stub
(`scripts/play-steam.rs`) starts it too. Without a terminal the download offers
are skipped. Runs so far were started by hand, with a dozen variables.

**Work.**

1. `scripts/play-proton.sh` (the name is to be settled): the Linux
   counterpart of `PLAY.cmd`. It does not copy `PLAY.cmd`'s questions; it runs
   `victory.exe play` with the options and the `--set` lists `PLAY.cmd` passes
   for each speed choice, in a prefix of its own, with:
   - the recorded Proton build (`PROTONPATH`), through `umu-run` where it is
     installed and `proton run` otherwise;
   - the variables the runs found necessary, each with its reason in a
     comment: `VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains`,
     `VKD3D_CONFIG=no_descriptor_heap` while the bundled vkd3d-proton uses
     the descriptor heap extension by default, NVIDIA's disk cache
     (`__GL_SHADER_DISK_CACHE*`, a size under 4 GiB), a writable
     `VKD3D_SHADER_CACHE_PATH`, `VICTORY_FULLSCREEN=1`,
     `VICTORY_DXC_HLSL_2018=1` (Phase 2); the gamescope WSI
     layer when it runs inside gamescope; the card by name on a PRIME laptop;
   - Proton's log off unless asked for, and filtered when on (a full one
     reached 290 MB in one short run);
   - a prefix made with the display there: without one Proton's first start
     of a prefix did not end in five minutes (2026-11-29);
   - Wine's X11 input method set aside in the launcher's own prefix
     (`HKCU\Software\Wine\X11 Driver`, `UseXIM` = `N`) if the soak finds it
     is needed: several threads that open it at once corrupted the heap here
     (`double free or corruption`, the one core has `XOpenIM` on its stack),
     and the title has many threads. Not seen in the title, which has not run
     here;
   - `systemd-inhibit` around the run: Wine's power requests do not reach the
     desktop, and the screen blanks with a pad in hand;
   - a check that a sound server answers, and a null sink for runs without a
     desktop, since the title freezes on loading without a playback device;
   - after the run, the kernel's lines since the start (`journalctl -k
     --since`) into the log folder, and the folder's path printed.
   `--plain` sets none of the vkd3d-proton work-arounds, so each can be
   measured against its absence. Three launchers carrying the same lists will
   drift; moving the lists into `victory play` as named sets would end that,
   but it changes Windows too and is agreed first.
2. F1's restarts under Wine: the Linux launcher does the restart (decided
   2026-11-30). The menu writes a request and asks for an orderly end, in
   which the layer waits, within limits well under the title's watchdog, for
   what it has put on the card's queues before the process leaves; the
   launcher then starts `victory.exe` again with the request's arguments.
   Behind two switches the launcher sets, and with them unset every end is
   today's, on Windows and under Wine. Under the launcher every end goes
   that way, not only a restart. `relaunch()` and `wait_for_previous()` were
   set aside for it: the launcher's own program would end while the title
   lives on in a process it does not wait for, and its watching, its
   record and its `--minutes` would end in the middle of the run.
3. The downloads without PowerShell: `scripts/get-nvidia-dlss.sh` and
   `scripts/get-mfg-unlocker.sh` exist. Add Ray Reconstruction's two files to
   the first, and scripts for AMD's FidelityFX files and for DXC, with the
   SHA-256 checks of their `.ps1` counterparts. The launcher runs them when
   the prefix lacks the files, so nothing depends on an offer. (Written on
   2026-11-30: `--ray-reconstruction`, `scripts/get-amd-fsr.sh`,
   `scripts/get-dxc.sh`, and the launcher's `--fetch`, which is asked for and
   not automatic; DXC goes to the launcher's cache, not the prefix. None has
   fetched through the launcher from a maker's server yet:
   `docs/linux-proton.md`.) The Direct3D 12
   Agility SDK is not needed under Proton (vkd3d-proton is the D3D12 there),
   and `on_wine()` already keeps `victory play` from offering it.
4. Steam on Linux: `victory.exe` itself as a non-Steam game with Proton
   Experimental forced and the launcher as the wrapper of `%command%`, so
   Steam Input and the overlay reach the title.
   `scripts/play-proton.sh --steam` is that wrapper (docs/linux-proton.md, "Started
   from Steam"): it runs Steam's command with the arguments of a start behind it
   in Steam's prefix, and is tested with stand-ins for Steam's command, never
   started from a real Steam.

**Validation.** L2, three times in a row from an empty prefix, on the laptop:
one command, no variable typed, the title's world reached; the log folder has
the run record and the kernel's lines; the start's `Log:` line names the run's
log. The first start of a new build with frame generation on or ready runs its preload
under Proton and then the title. F1's SAVE AND RESTART NOW starts the title again. The DLSS files
fetched by the script are found by `victory.exe` (no download is tried in its
log). Started from Steam, the overlay opens and `VICTORY_GAMEPAD_LOG=1` names
the pad path that answered.

**Exit.** The three runs on the laptop, and one run on a second PC (L5).

### Phase 2: shaders, pipelines and the precompile

**Features.** The console's shaders translated to DXIL, pipelines from pieces,
`PRECOMPILE.cmd` and the pipeline library.

**Today.** The translator is the layer's own Rust and runs as it does on
Windows. It writes its DXIL itself (DXIL 1.6, shader model 6.6, its own
digest, no signature, a loop shape made for dxil-spirv); under Proton that
goes through vkd3d-proton's dxil-spirv to SPIR-V and then to the driver. Seen
so far: an illegal instruction in NVIDIA's compiler with an older
vkd3d-proton; a stack overflow in dxil-spirv on seven compute shaders, which
vkd3d-proton master did not have and which two corrections in the translator
have since been shown to avoid for one of the seven at the normal stack size
(on 2026-11-29 all seven became pipelines on the laptop, linux-proton.md); `no host pipeline library: pipelines
are not kept` (item 4 above); vkd3d-proton's cache refusing a second writer
during `--preload`, which the first start of a new build with frame generation
on or ready now runs; Wine's
own `d3dcompiler_47` refusing several helpers or dropping their root
signatures, which turned off the depth planes' pass, keeping the card awake,
the scatter, the upload check and the tiles' look (DXC was not in the prefix);
and every run compiling every pipeline again until NVIDIA's disk cache was
set.

**Work.**

1. The precompile under Proton, in the same prefix and with the same variables
   as play (a `precompile` word of the launcher), so the driver's cache it
   fills is the one the run reads.
2. The pipeline library: try the current tree first (the null blob). If the
   line stays, log the error that is dropped today, then fix it in the layer
   or report it to vkd3d-proton.
3. The preload's and `victory warm`'s processes and vkd3d-proton's cache:
   one cache path for each process, or vkd3d-proton's cache off in those
   processes (what is kept is the driver's). Measure which keeps more.
4. DXC in the prefix (the script of Phase 1, found through `VICTORY_DXC` or
   beside `victory.exe`), with `VICTORY_DXC_HLSL_2018=1`: DXC alone is not
   enough, since its HLSL 2021 refuses the two-plane composer that Wine's
   compiler also refuses. Then the same fallback for the four RTX-cores
   passes, the upscale fallback and the in-place probe, which call
   `D3DCompile` alone today; Wine's lacks `RWByteAddressBuffer`'s `Load` and
   interlocked methods, so those four do not compile under it at all.

**Validation.**

- L1: the GPU tests of `victory-shader` and `victory-gpu` (wave64 and folded
  waves, waterfall loops, mesh shaders, inline ray tracing, the compose pass)
  run under Proton on the laptop, on each of its cards. Many panic without
  a device where they should return early; here they push the translator's output through
  dxil-spirv and the drivers without any game file.
- L1: `victory translate` over the dump under Proton translates and refuses the
  same numbers as a Windows run of the same commit; the translator does not
  depend on the host. With DXC's `dxil.dll`, `translate --validate` validates
  what it writes. Without a Windows run, the numbers become the Linux baseline.
- L1: the precompile's choice 1 under Proton, timed and counted from its own
  lines (`Shaders: N translated, N already cached, N could not translate`,
  `Pipelines: N made, N made before, N have no host pipeline`). The README's
  Windows numbers are 28,121 shaders in 34 s and 9,384 pipelines in 25 s on an
  i9-14900K and an RTX 5090; the laptop's are recorded, not compared. A second
  precompile finds everything cached but what cannot be translated.
- L2: the first run after a precompile has fewer pipelines being made at 90 s
  than one without (linux-proton.md: 508 at two minutes on a first run, 237 at
  90 s on a second with NVIDIA's cache), and NVIDIA's compiler takes a smaller
  share of the CPU three minutes in (46 % before, by `perf`).
- L2: `host pipeline library loaded` where `no host pipeline library` was, and
  a second start takes its pipelines from the library.
- L3: no helper is off (the log names each one that is), and no shader is in
  `VICTORY_LEAVE_OUT` but the two the launcher leaves out on Windows too.

**Exit.** The checks pass on the laptop, and the L2 checks on a second NVIDIA
PC.

### Phase 3: stability and crash reports

**Feature.** Real crash reports, and not needing them.

**Today.** The GPU hangs (Xid 13 and 109) stopped with
`VK_NV_raw_access_chains` off: two runs of 16 minutes, six of 9 to 10 and some
hours of play. The fault in one cutscene (Xid 31) stopped with
`no_descriptor_heap`: 4 of 4 runs. When the card stops answering, the title's
watchdog ends the run 30 s later. NVIDIA's Linux driver does not move memory
out to system RAM the way Windows does, so a memory budget above what is free
on the card is worse here than on Windows. Running out of memory under Wine
is a kill by the kernel with no crash report (item 6 above). The 16 GiB laptop
paged hard; file backing for the physical pages is opt-in
(`VICTORY_FILE_BACKED_PAGES=1`). The crash reporter writes `crash-<run>.log`
and `.dmp` beside `victory.exe` and appends to `crashes.log`, through a
vectored handler, `RtlVirtualUnwind` and `MiniDumpWriteDump`; how well Wine's
`dbghelp` writes a minidump is not known.

On 2026-11-29, under Proton, 78 of `victory-loader`'s 79 tests passed;
`concurrent_crash_records_stay_together` failed, so records of threads that
crash together are mixed there. Upstream's `VICTORY_AUTOPILOT` presses through
the waiting screens, so the soak can run with nobody at the PC.

**Work.**

1. The crash reporter under Wine: the files written, `module+rva` named right
   through Wine's unwinder, and a minidump that Windows' own tools open.
2. Out-of-memory ends: the launcher finds the kernel's line after the run and
   writes it into the record and beside the log, since the layer cannot.
3. For each vkd3d-proton work-around, a small case made of our own bytes (the
   replay tests, `docs/replay.md`) and a report upstream where none exists
   (vkd3d-proton#3197 has the descriptor heap fault; Marvisak/VIctory#542 found
   the 4 GiB wrap). The launcher keeps the work-around until a Proton with the
   fix has passed this phase's soak without it.
4. Memory budgets for NVIDIA under Linux by card size
   (`VICTORY_VRAM_BUDGET_MB`, which can only lower the budget: 19,000 held on
   the 24 GB card; the number for 8 GB is found by runs on the laptop).
5. Memory on 32 GB and 16 GB hosts with `scripts/linux_cgroup_sample.py`:
   which swap and zram settings held, where file-backed pages help.
6. When a hang comes: `VKD3D_CONFIG=breadcrumbs` for that run. It is a way to
   find where the card stopped, not a fix (it held in some runs and not in
   others).

**Validation.** L0 under Wine: the crash reporter's own tests pass
(`unwinds_like_the_system_walk` in `crates/victory-loader/src/crash.rs`
compares its unwinder with the system's walk, which under Wine is Wine's;
`concurrent_crash_records_stay_together`; `a_trapped_import_is_in_the_crash_log`
in `thunks.rs`). L1: a fault made on purpose in the stand-in title
(`tests/fixtures/hle-probe`, our own code; it has no such mode yet, so one is
added) gives a report under Wine that names the module and the offset, and a
minidump that opens. L4 on the laptop and on a second NVIDIA PC, from the saves
and scenes that faulted before, with the launcher's defaults: no `Xid`, no
watchdog stop, no crash, no out-of-memory kill. On the laptop, also: the least
available RAM and the most swap in use over a 30-minute run.

**Exit.** L4 on both PCs.

### Phase 4: speed under Wine

**Feature.** The rebuilt frame pipeline: lists written down and turned into
D3D12 on threads of ours, one move per byte, the submitting thread in
parallel. It is what makes this fork the fast one on Windows (21.9 fps median
against 11.8 with the official settings on an RTX 5090, upstream's README).

**Today.** In the slow scenes single frames take 100 to 400 ms, nearly all on
the submitting thread asking the write watch and the guards what the title
wrote; `GetWriteWatch`, `VirtualQuery`, `VirtualProtect` and the faults all go
through Wine and one lock. A Wine server with a tree of memory views (Wine bug
60868, fixed upstream, not in Proton Experimental 11.0-20261112) took one scene
from 13.7 and 15.3 fps to 19.1 and 19.3. `VICTORY_PROFILE` stops the title
under Wine (it suspends the title's threads); `perf record -p` does not. The
Proton 11 builds here already use the kernel's write watch (above). Memory
the layer reserves as placeholders cannot be write-watched and always takes
the guards. Every host view of the title's memory is a map and an unmap; on
Windows, in 143 s of one run, 445,503 maps and 349,175 unmaps took 20.1 s and
32.6 s, and under Wine each is a request to the Wine server.
`VICTORY_SOFT_VIEWS` keeps such views in the layer's own books until the
title's processor touches them: `victory play` sets it to `copies` (the GPU's
page-mapping copies), and `pool` or `1` adds the title's own mapping calls.

**Work.**

1. Measure first. `VICTORY_FRAME_BOUND` will not show how long a thread
   ran: `QueryThreadCycleTime` fails under Proton (measured with a small
   program), and the column stays empty. `perf record -g` on the slow scenes, with the time split by
   call: `NtGetWriteWatch`, `NtProtectVirtualMemory`, `NtQueryVirtualMemory`,
   fault dispatch, the Wine server. Per frame, the layer's own stage times in
   full. The numbers go into linux-proton.md before anything is changed.
2. Find whether the Proton in use has the tree of views. If not, report it to
   Proton with the measured gain; the launcher can take a Proton build that has
   it as an option, not as its default.
3. Then change what the numbers point at, under Wine only and behind
   switches, one at a time, each with its before and after on the same save:
   - `VICTORY_SOFT_VIEWS=1` and `VICTORY_LAZY_VIEWS=1`, which exist and were
     never measured under Wine;
   - fewer and larger `VirtualProtect` calls; `VirtualQuery` answered from the
     layer's own records for memory it reserved itself; the guards replaced by
     the write watch where the kernel's tracking is enough.
   `VICTORY_SAFE_COPY=0` is not a candidate: it reads through
   `ReadProcessMemory`, a server request under Wine.
4. Intel processors: the console's processor has instructions an Intel one
   lacks, and the title zeroes memory with `clzero` loops all through a frame;
   each one faults into the layer's emulator (`crates/victory-loader/src/console_insn.rs`),
   and under Wine each fault is a signal through Wine. The waits are already
   replaced in the title's code after their first fault
   (`VICTORY_PATCH_WAITS`); measure the loops on an Intel PC and replace
   them the same way if they cost. The laptop cannot show this cost.
5. NTSync: the laptop's kernel has `/dev/ntsync`. Check that the run uses it,
   and measure with and without.
6. Cores and priorities: the layer raises its process's priority, remaps the
   title's thread priorities and places threads by core class
   (`GetSystemCpuSetInformation`). Check what Wine makes of each (Linux nice
   values within the user's limit; core classes on the laptop's Zen 5 and
   Zen 5c and on a desktop's P and E cores).
7. PRIME: what the copy to the panel on the other card costs (internal panel
   against an external display on a port of the NVIDIA card, where the laptop
   has one). The comparison can be made between the laptop's panel and its
   3440x1440 monitor, which hangs off the NVIDIA card's own port.

**Validation.** L3 on matched scenes: the same save, the same settings, ten
minutes, the layer's own counters. The target is the definition of stable
(within 15 % of Windows); for the slow scenes, no frame above 250 ms and no
fall below 1 fps in ten runs (both to be set again after step 1).

**Exit.** The targets met, or the gap that remains named with its measured
cause and the Wine change it would take.

### Phase 5: DLSS Super Resolution

**Today.** `--dlss quality|balanced|performance|ultraperformance|dlaa|off`;
Streamline is loaded from `VICTORY_STREAMLINE_DIR` after `WinVerifyTrust`
passes on `sl.interposer.dll`, and any failure keeps the title's own upscaling.
Under Proton: passed without the title on an RTX 3080 (`upscaler-check
--device`: Streamline 2.14.16, NGX 310.9.16, the signature check passed under
Wine), and played in the title for hours on an RTX 4090 at Quality. It also ran in the
title on the laptop's RTX 5070 at Performance (960x540 to 1920x1080) for five
minutes on 2026-12-01: 853 upscalings, none failed, none left to the title's own
upscaler (linux-proton.md, "Runs 6 to 9"). Streamline's log showed a memory
budget of 0.00 GB under Proton. On Windows, the validation
passed 15 of 15 on an RTX 5090, 0.48 to 1.11 ms a call at the median
(docs/upscaler-validation.md).

**Work.** The launcher fetches NVIDIA's files with the script when the prefix
lacks them. For the checks only, NVIDIA's on-screen indicator
(`DXVK_NVAPI_SET_NGX_DEBUG_OPTIONS=DLSSIndicator=1024`; it stays in the prefix
until set back to 0). Find what the 0.00 GB budget changes, if anything.

**Validation.** L1 on the laptop (an RTX 50 card): `upscaler-check --device`,
then `--validate --output 2560x1440`, which ends with `Readback PASS` and
`Streamline shut down: ok (0)`; with `VICTORY_CHECK_SKIP_EVALUATE=1`, the
negative control, it must fail. L3: `DLSS Super Resolution loaded
streamline=... ngx=...`, and each second `DLSS per frame: ... by DLSS, ...
failed` with none failed; each of Quality, Balanced, Performance and DLAA gives
the render size the log names, and the indicator agrees; DLSS off gives the
title's own upscaling; the frame rate of each is recorded.

**Exit.** Every mode for 15 minutes without a fault, on the laptop and one
other PC.

### Phase 6: NVIDIA Reflex

**Today.** `VICTORY_REFLEX=on|boost` (F1, REFLEX; the launcher's default is
boost), through Streamline's `sl.reflex.dll` and `sl.pcl.dll`; frame generation
turns low latency on whatever the choice. Under Proton, dxvk-nvapi turns
Streamline's calls into `VK_NV_low_latency2` through vkd3d-proton (NVIDIA:
driver 615 or later and dxvk-nvapi 0.9.3 or later for the Vulkan path; the
D3D12 path works "out of the box"). In the MFG Unlocker check on an RTX 3080,
Streamline turned low latency on under Proton. In the title on the laptop
(2026-12-01, with frame generation) the options were set (`code=0`), the ten-second
state lines said low latency was available, and `NvAPI_D3D_SetReflexSync` failed
once with -3; Reflex by itself was not tried in the title. There are no Windows
numbers for it (docs/dlss.md).

**Validation.** L1: `VICTORY_REFLEX=on upscaler-check --device --present` ends with a
`Reflex state:` line in which every frame begun had an input sample
(docs/dlss.md). L3, with `DXVK_NVAPI_LOG_LEVEL=info` for the check: `Reflex
options set ... code=0` and the ten-second `Reflex state: low latency
available ...` line in the layer's log, and the sleep and latency markers in
dxvk-nvapi's every frame; the checklist in docs/dlss.md; on a scene limited
by the card, the latency Streamline reports is lower with on than off, and
with boost than on.

**Exit.** Off, on and boost behave as on Windows; 15 minutes each without a
fault.

### Phase 7: frame generation, 2x to 6x

**Today.** `--framegen 2..6`, or ready but off and switched live in F1;
`--fg-type auto|dlss|fsr|fsr4`. DLSS frame generation is 2x on an RTX 40 and up
to 6x on an RTX 50; FSR 3 (2x) needs DLSS upscaling on and AMD's two DLLs, for
which there is no Linux script yet. On Windows, Streamline's own count shows
exactly 2, 4 and 6 frames for each one rendered (upstream's README). Under Proton: 2x
worked in the title on an RTX 4090 (`setDynamicMFGParams failed` in
Streamline's log changed nothing visible), and on the laptop's RTX 5070 in a run of
five minutes (on for 161 s of it: 853 presents with it on, 1,706 frames shown by it, status 0x0; the same
error once per present, 52 % of that log's lines); on an RTX 3080 with MFG Unlocker no
frame was generated (`NGX create feature failed 0xbad00002`); FSR 3 and more
than 2x were not tried. NVIDIA's Linux page lists frame generation and does not
mention multi frame generation. On Windows frame generation needs the
card's hardware scheduling on, and Streamline checks it.

**Work.** On the laptop's RTX 50 card: 2x, 3x, 4x, 5x and 6x. Its 8 GB is the
hard case: frame generation needs room on the card, and the launcher holds a
fifth of the budget back. FSR 3 2x on an RTX 20 or 30 card, with AMD's files
from the new fetch script. MFG Unlocker stays documented as not working under
Proton unless a newer Proton changes that. On the laptop, the pacing of
generated frames on the internal panel (through the other card) against an
external display.

**Measured on the laptop, 2026-11-29** (Proton Experimental 11.0-20261123b, no
title, no `Xid`). `--validate-framegen` passed at 2x steady, after off and on,
a resize and a new swap chain. With `--combined`, DLSS feeding frame
generation as in the title, it showed no generated frame until the two-plane
composer compiled (DXC beside `victory.exe` and `VICTORY_DXC_HLSL_2018=1`);
then it passed at 2x and 4x. At 6x the SDK counts every frame and DXGI does not
(406 of the 660 the SDK claims), so `--device --present`, which asks the SDK
alone, passes at 6x and proves nothing there. Whether the panel's 240 Hz is
what stops it is not known. `NvAPI_D3D_SetReflexSync` fails in dxvk-nvapi
(-3, not implemented), and Streamline logs `setReflexTiming failed`; what that
does to pacing is not known.

**Validation.** L1: `--validate-framegen --combined` at each multiple, with
DXGI's own count agreeing (`--device --present` alone is not enough); for
FSR 3, `VICTORY_FSR_FRAMEGEN=1` with `VICTORY_FIDELITYFX_DIR` and `--device
--present`. L3: each second `N presents with it on, 0 off, kN frames shown by
it (status 0x0)` for the multiple k chosen, and the top-left `FPS: ... FG: ...`
agreeing; NVIDIA's frame generation indicator for the check
(`DLSSGIndicator=2`); the frame times by MangoHud, after checking that it sees
the generated frames; F1 switches between 2x and 6x while playing.

**Exit.** 2x to 6x on the RTX 50 and 2x on an RTX 40 for 15 minutes each with
exact counts; FSR 3 2x on an RTX 20 or 30, or the reason it fails.

### Phase 8: ray tracing

**Today.** On Windows: the title's own ray tracing emulated on the card
(`VICTORY_RT_NATIVE=1`; on an RTX 5090 at 2560x1440, 59.4 to 70.9 ms a frame
against 39.0 without it, of which 18.4 ms the title's traces and 2.5 the
builds, docs/fork-ray-tracing.md) and the RTX cores in front of its walks
(`VICTORY_RT_HW=1`, and `bound`, `check`, `check-guided`; slower than emulated
in the world so far). The RTX-cores mode needs DirectX Raytracing tier 1.1;
it builds acceleration structures from the title's builder calls and traces
inline (RayQuery), with no ray tracing pipelines, so what vkd3d-proton needs is
Vulkan's acceleration structures and ray query. Its four helper passes call
`D3DCompile` alone (item 3 above). On Linux: not tried; the 16 GiB laptop's
runs had the structure builder off.

On 2026-11-29 the GPU tests of `victory-shader` ran under Proton on the
laptop's RTX 5070: 235 of 627 passed and 7 failed (5 of them hardware or
driven walks), then four ray query tests stood with the card at 100 % until
they were stopped after more than five minutes. No `Xid`. Whether one of them
hangs alone, or only beside others, is not known. Since test 14 the README's
modes are native (7) and native with the card's triangle (2); its numbers
replace those above when this phase starts.

**Work.** The tests that hang, one at a time, with a time limit, before any ray
tracing in the title. Phase 2's DXC fallback for the four passes. The emulated mode
(compute only), then the RTX cores. Whether this vkd3d-proton needs a
`VKD3D_CONFIG` word for them is checked and written down. The ray tracing
structures' memory on 8 GB.

**Validation.** L1: the inline ray tracing GPU tests
(`crates/victory-shader`'s hardware-walk tests, on a card that traces
inline) run under Proton on the laptop's NVIDIA card. L3:
`all seven of the title's builder calls go through ours` and the ten-second
`ray tracing (VICTORY_RT_NATIVE), over N frames` line; with the RTX cores,
`host ray tracing: tier T, hardware walks B`; `VICTORY_BVH_STATS=1` gives the
card's trace and build times a frame (the laptop's are recorded; Windows'
are on the RTX 5090); `check` and `check-guided` give the same agreement as a
Windows run of the same commit on the same scene. 15 minutes in each mode, no
`Xid`.

**Exit.** Both modes for 15 minutes; the check modes agree.

### Phase 9: DLSS Ray Reconstruction

**Today.** On with DLSS by default (off with `--no-ray-reconstruction`, F1, or
`VICTORY_DLSS_RR=0`); it draws only once the layer has confirmed how it reads
the title's normals, and needs two more NVIDIA files (`sl.dlss_d.dll` and
`nvngx_dlssd.dll`, 46 MB) which `scripts/get-nvidia-dlss.sh` does not fetch, so
under Proton Super Resolution draws instead. On Windows, on an RTX 5090: 16.9
fps at 1440p and 14.1 at 32:9 (docs/dlss.md; those runs do not isolate its
cost). Reflections and shadows still need a person's eyes for ghosting and
smearing. NVIDIA lists it for Linux. Not tried.

**Work.** The two files into the prefix by the fetch script (Phase 1). Ray
Reconstruction on and off on the same save.

**Validation.** L1: `VICTORY_DLSS_RR=1 upscaler-check --device` says it ran
three times on stand-in guides and the device is fine. L3: `the normals layout
... is confirmed; Ray Reconstruction draws from here`, then each second `x by
Ray Reconstruction, y by Super Resolution`; without its files, Super
Resolution draws, as on Windows; its cost in frame time is recorded; a person
looks at reflections and shadows on and off and writes down what they saw, in
their own words.

**Exit.** 15 minutes on without a fault; the fallback works.

### Phase 10: 32:9 and 21:9

**Today.** `--res wide|ultrawide`, or `VICTORY_DISPLAY_WIDE=WxH` from 2560 to
7680 wide at 1440 high, Series X only: the display mode is patched wider, so
the title's camera, culling and motion vectors are made for the wide picture,
and the interface stays 16:9 in the middle (`VICTORY_UI_LETTERBOX=0` stretches
it). docs/dlss.md records 32:9 runs on Windows (RTX 5090: 14.1 fps with Ray
Reconstruction, 11.9 with Super Resolution), though older lines in the README
and in docs/dlss.md say it never ran. Under Wine the window is fitted to the
work area unless `VICTORY_FULLSCREEN=1`.

**Work.** Without a 32:9 monitor: gamescope as the display at the wide
size (for example `gamescope -w 5120 -h 1440 -W 2560 -H 720`, letterboxed on
the laptop's panel), which also tests Wine's full screen at a size the desktop
does not have. The laptop's external monitor, 3440x1440 on the NVIDIA card's
port, can now serve for the 21:9 check; not yet tried. Then a real 32:9
monitor, with a tester.

**Validation.** L1: `VICTORY_DLSS_RR=1 upscaler-check --device --output
5120x1440`. L3: `render sizes for [5120, 1440]` in the log (Quality at
3413x960), and the items of docs/dlss.md's 32:9 notes: the world not
stretched, the interface in the middle (or stretched, as chosen), DLSS and
frame generation at the wide sizes. 15 minutes each at 5120x1440 and
3440x1440, frame rate recorded.

**Exit.** The checklist passes in gamescope and on one real ultrawide.

### Phase 11: HDR10

**Today.** `--hdr`, `--hdr-white 80..1000` (203 by default), the HDR picture
choices in F1. The layer looks for an output in HDR10 (PQ, BT.2020) through
`IDXGIOutput6::GetDesc1`; a refused colour space keeps the run SDR with a
notice, and HDR10 needs a 10-bit swap chain (`crates/victory-gpu/src/hdr.rs`).
On Windows the HDR10 swap chain was logged in runs with Ray Reconstruction and
6x frame generation on an RTX 5090 (docs/dlss.md). On Linux: not tried. Under
Proton the DXGI is DXVK's, which reports HDR only with `DXVK_HDR=1` and a
Vulkan surface that offers HDR10. There are two routes. Through gamescope with
HDR on (Valve's Proton has no HDR switch of its own). Or on the desktop, on KDE
Plasma's Wayland session, through Wine's Wayland driver in Proton-GE or
proton-cachyos (`PROTON_ENABLE_WAYLAND=1`, `PROTON_ENABLE_HDR=1`); NVIDIA
drivers before 595.58.03 also need the Vulkan HDR layer (`ENABLE_HDR_WSI=1`)
by the Arch wiki. The laptop's panel cannot show HDR, so this needs an HDR
monitor; the laptop's external one may be one (see Work).

**Work.** Both routes on one HDR monitor. The laptop's external monitor can
now serve for HDR10 on the desktop route: KDE reports it as HDR capable, not
yet tried. Frame generation with HDR on.

**Validation.** L1: `VICTORY_HDR=1 upscaler-check --device --present` ends with
`(HDR10 back buffer)` on the HDR monitor, and with `(HDR10 was asked but the
output is SDR)` on the laptop's panel. L3: `HDR10 on` and `swap chain set to
HDR10 (G2084, P2020)` in the log, `hdr10=true` in frame generation's lines;
gamescope's HDR views show a PQ signal; paper white at 80, 203 and 400 changes
the menus' brightness. Without HDR, the notice and an SDR picture that is
neither washed out nor dark. Frame generation and HDR together for 15
minutes.

**Exit.** Both routes on one HDR monitor; the notice right on the laptop.

### Phase 12: AMD and Intel cards

**Feature.** `LaunchAMD.bat`: `--dlss off`, F1's NVIDIA rows taken out, the
title's own upscaling, FSR 4 frame generation 2x (experimental, Series X only;
`--fg-type fsr4` sets `VICTORY_PC_FSR=1` and `VICTORY_FSR_FRAMEGEN=4`, which
need AMD's 4.0.2 generator and 4.0.0 swap-chain provider), ray tracing
emulated only. AMD's files are checked with `WinVerifyTrust`; the upscaler's
DLL is copied by hand.

**Today.** Not tried on Linux; the fork has been tested on NVIDIA only.
Upstream has forks tuned for AMD cards (README, credits). The layer takes
different paths by vendor: an AMD card with 32 to 64-lane waves gets the RDNA
forms of some float operations, AMD and NVIDIA may dispatch up to 2^20 groups
indirectly where others are held to 65,535, and Intel gets the mesh "rest"
pipeline. The title is told it runs on a console's shared memory whatever the
host is; on the host side, room for textures follows the budget of the card's
own memory, which RADV gives the 880M as 10.45 GiB.

**Work.** The Linux launcher's AMD and Intel mode, doing what `LaunchAMD.bat`
does to the options and to F1's saved rows. RADV first, on the laptop's
Radeon 880M (chosen by name with `VKD3D_FILTER_DEVICE_NAME`); then a discrete
AMD card with a tester; Intel Arc on ANV if one turns up. FSR 4 frame
generation under Proton.

**Validation.** L1: `victory shader-model` on the 880M names the card and
shader model 6.6 or later; the GPU tests of Phase 2 on the 880M (64-lane
waves natively, where NVIDIA has 32). L2 on the 880M with the Series S profile
(slow, as a test of function), no NVIDIA file named in the log. L3 on the
discrete card: 15 minutes with the Series X profile; the emulated ray tracing
runs; FSR 4 frame generation runs (`upscaling PC FidelityFX; experimental FSR
4 frame generation requested`, then `FidelityFX confirmed swap-chain provider
4.0.0` and `generator provider 4.0.2`), or the start says why not (`using
ordinary presents`).

**Exit.** The world on RADV on both, the AMD launcher's rows right.

### Phase 13: playing it

The rest of what the Windows build does, each checked under Proton on Wayland
KDE (through XWayland) and on one other desktop:

- F1 (keyboard, and pads with `VICTORY_MENU_PAD`), F2, F3, stage times;
- native mouse aiming (raw movement, capture, the cursor let go in menus); its
  recentring with `SetCursorPos` is the part most likely to differ under
  XWayland or Wine's Wayland driver;
- keyboard, XInput pads, generic pads (`victory pads`), Steam Input;
- DualSense over USB and Bluetooth: the layer reads Sony's own reports, which
  needs Wine's hidraw path (Proton has `PROTON_DISABLE_HIDRAW`); through SDL
  the pad comes as XInput instead;
- sound through Wine to PipeWire for 30 minutes without a drop;
- saves under `VICTORY_DATA_DIR` in the prefix, kept over a restart, and
  export and import;
- the screen awake for 30 minutes with a pad in hand (the launcher's
  `systemd-inhibit`);
- Alt+Enter, and F1's restarts (Phase 1);
- the DLLs the title gets through to the host where Wine's are thinnest
  (ncrypt, cabinet, Media Foundation's codecs): `victory census` lists what
  the title imports, and a run shows whether Wine answers.

**Validation.** L1: `victory pads` under Proton for each pad. L3, item by item;
`VICTORY_GAMEPAD_LOG=1` names the path each pad answered on; the start's
`mouse/keyboard on: ...` line says which input is live.

**Exit.** Every item, on both desktops.

### Phase 14: stable

**Work.** The distributions: Fedora and Nobara, Arch and CachyOS, the current
Ubuntu LTS; two NVIDIA driver branches; a current and an older Mesa. SteamOS
handhelds are not a target (16 GB shared between system and card, under what
the title asks for). The release: the same `victory.exe`, the Linux scripts,
a Linux section in the README, linux-proton.md as the Linux guide, and the
lines in docs/troubleshooting.md that say Linux is not supported changed.
Issue forms that ask for the distribution, Proton and its versions, and the
run record with the kernel's lines (today they ask for the Windows version).
The CI's Wine job made a gate if it has been steady.

**Validation.** The definition of stable, on two PCs with different
distributions. Someone new follows the README on a fresh install and reaches
the world without help; what they got stuck on is fixed.

**Exit.** The README says Linux is supported, and on what.

## macOS

### Phase M0: the feasibility gate

Can start at any time; it is days of tests, not weeks.

**What it needs.** An Apple silicon Mac, M3 or later (hardware ray tracing
and mesh shading), 32 GB of unified memory or more to start: on a PC the title
wants 32 GB of RAM and the card's memory beside it, and on a Mac both come
from one pool, so how much is enough is measured here. macOS 26 or later.
CrossOver 26 (Wine 11, D3DMetal 3.0) or Apple's Game Porting Toolkit (version 4
on Apple's page).

**What the layer asks of D3DMetal** (from the code; what D3DMetal answers is
not documented and is read from the device):

- at the start, or the layer ends with status 3: feature level 12_0, shader
  model 6.6 and directly indexed heaps;
- or much of the picture is lost: the layer's own DXIL accepted (written
  without DXC, with its own digest and wave size); a right `WaveLaneCountMax`
  (32 on Apple's GPUs), without which the title's 64-lane programs that talk
  across lanes keep their 64-lane form and are refused; a view heap of the
  size `OPTIONS19` reports or of 1,000,000; buffers in custom heaps of the
  processor's memory with unordered access (the layer has nothing else for
  its copies of title memory); `ExecuteIndirect` with count buffers, without
  which indirect draws and dispatches are dropped;
- per pipeline (refused with a reason when missing): mesh shaders, 64-bit
  atomics, doubles (which Metal does not have), rasterizer ordered views,
  barycentrics;
- with a fallback: the pipeline library, residency, enhanced barriers, the
  budget of the card's memory (`VICTORY_TEXTURE_BUDGET_MB` stands in when it
  reads 0).

Apple's Metal shader converter lists dynamic resources (6.6), mesh and
amplification shaders (6.5) and ray tracing (6.3). Whether D3DMetal exposes
each of them to a D3D12 program is not documented.

**What Wine on Rosetta 2 asks of the Mac** (from the code, and from what is
published about the Mac):

- the instruction set: the title is built for the console's Zen 2. Rosetta 2
  runs AVX2 since macOS 15, and the layer's own safe copy uses it; BMI1 and 2,
  FMA and F16C are not confirmed, and nothing in the layer stands in for
  them. Whether `ROSETTA_ADVERTISE_AVX=1` is needed for AVX to be reported is
  checked;
- the address space: the title's 64-bit memory must lie between 4 GiB and
  2^37 (the reach of the layer's directory of title memory on the card), and
  its 32-bit memory below 4 GiB, which macOS keeps unmapped in a process
  unless Wine's loader reserves it;
- the thread block: the title reads its TLS through GS, and the loader turns
  each of those loads into a call; Wine on macOS has had more than one way of
  giving PE code its thread block, and what CrossOver does decides whether the
  title's other reads through GS hold;
- pages: the layer assumes 4 KiB pages for anything it hands to the card in
  place; Apple silicon's own pages are 16 KiB, and what a translated process
  and Metal each see is checked;
- the write watch: macOS has no userfaultfd, so Wine's write watch there is
  protections and faults (a Wine change proposes Mach copy-on-write), each
  fault also passing through Rosetta 2; the layer's code changes in the title
  (the waits) make Rosetta 2 translate those pages again;
- thread affinity does nothing on Apple silicon.

**Steps.**

1. Before a Mac is at hand: Apple's Metal shader converter also exists for
   Windows. Run it over the layer's translated shaders (the cache, outside the
   repository) and count what it refuses. It is the converter D3DMetal's
   conversion is closest to that can be run alone, so its answer is a first
   reading, not proof.
2. `victory.exe config` and `victory census` in a CrossOver bottle: the
   loader's side, processor only.
3. `victory.exe shader-model` in the bottle: the card, the runtime and the
   shader model D3DMetal reports. Then `upscaler-check --device`, which makes
   a device and the layer's first pipelines.
4. The title to its menu, then its world.
5. If D3DMetal fails something the layer needs: the second route,
   vkd3d-proton on KosmicKrisp (Mesa's Vulkan on Metal 4, conformant to Vulkan
   1.4 on Apple silicon since 2026, macOS 26 or later), checked against the
   Vulkan extensions vkd3d-proton requires.

**The gate.** On to M1 if one route reaches the world. Otherwise the track
stops and the reason is written here. Rosetta's future is weighed at the
same time: Apple has said macOS 27 is the last release with all of Rosetta 2,
and that after it a subset stays "aimed at supporting older unmaintained
gaming titles". Whether that subset covers Wine was not confirmed when this
was written. Every route on a Mac depends on it, because the title's own code
is x86-64.

### Phase M1: one command to the world

A `play-crossover.sh` (the name is to be settled) that runs `victory.exe` in a
bottle through CrossOver's command-line Wine, with the run record and the
log folder's path. No NVIDIA file is fetched on a Mac. Validated as Phase 1:
three runs in a row from an empty bottle.

### Phase M2: shaders and pipelines on D3DMetal

The precompile in the bottle; D3DMetal turns the DXIL into Metal's code and
keeps its own cache. The counts of `victory translate` agree with the other
platforms (the translator does not depend on the host). The helper shaders
compile there. The pipelines still being made at 90 s and the time to the
world are recorded for a first and a second run.

### Phase M3: memory on one pool

On Apple silicon the processor and the GPU share one memory, as on the
console. The layer was rebuilt to move each byte across a bus at most once;
on a Mac there is no bus, and every copy it makes towards "the card" is a
copy for nothing. Today no code takes another path on a host with shared
memory (the idea is in docs/unified-memory-audit.md, from another tree).
Measure the copies a frame (F3 counts them), then try, behind a switch, a
path where the card reads the title's memory where it lies, with whatever
D3DMetal offers for it (custom heaps in the processor's memory, heaps opened
on existing memory; the layer's own in-place import is opt-in today,
`VICTORY_INPLACE`). The Radeon 880M under Linux shares memory the same way
and is a test bench for the same path before a Mac is at hand.

### Phase M4: features

- Upscaling: the title's own, as `LaunchAMD.bat` does; AMD's FSR upscaler
  (`VICTORY_PC_FSR=1`) where its DX12 DLL runs on D3DMetal. Streamline needs
  an NVIDIA card. CrossOver maps a game's own DLSS calls to MetalFX on macOS
  26 (D3DMetal), but whether that can serve the layer is not known: tested, not
  assumed.
- Frame generation and Reflex: none, unless D3DMetal is found to map them.
- Ray tracing: the emulated mode needs only compute and is tried first; the
  RTX-cores mode depends on D3DMetal's DirectX Raytracing, which is
  unconfirmed.
- HDR: whether D3DMetal shows an HDR10 swap chain as extended dynamic range on
  the Mac's display.
- Ultrawide: macOS displays and CrossOver's full screen.

Each is validated as its Linux phase, or refused at the start with a sentence.

### Phase M5: stable

The definition of stable, on two Macs (different chips or memory sizes) and
two macOS releases, with Rosetta's state on each written down.

## Risks

| Risk | What is done about it |
|---|---|
| A vkd3d-proton or NVIDIA change brings a fault back or a new one (three so far came and went with the version) | D3: one recorded Proton build; a new one passes Phase 3's soak before the launcher takes it; small cases and reports upstream |
| Wine's memory calls and faults keep the frame rate under Windows' on scenes limited by the processor | Phase 4 measures first; the existing view switches, then changes in the layer under Wine; the remaining gap named with its Wine change |
| Everything that fetches or restarts goes through PowerShell, and Proton's stub of it reports success | Phase 1: scripts for every fetch, with the files themselves checked and never the exit status; the Linux launcher does the restarts, after an orderly end of the layer's work on the card |
| A helper shader that does not compile under Wine turns a part of the picture off without stopping anything | Phase 2: DXC in the prefix, the fallback for every helper, and the check that none is off |
| 8 GB cards: NVIDIA's Linux driver does not spill to system RAM | budgets by card size (Phase 3); the Series S profile as the fallback; frame generation's room checked (Phase 7) |
| Out of memory under Wine ends the run without a report | the launcher reads the kernel's line (Phase 3) |
| The title's watchdog turns any stall of 30 s into the end of the run | compilation kept off the title's threads; NVIDIA's disk cache always set; the precompile under Proton (Phase 2) |
| Third-party files under their own licences (Streamline, FidelityFX, DXC) | fetched from their makers at run time, checked by SHA-256, never in the tree |
| Proton Experimental moves weekly | the recorded build stays until its successor passes |
| Rosetta is cut back after macOS 27; the games subset may not cover Wine | M0 weighs it; the README says it plainly; nothing on a Mac can avoid it |
| D3DMetal lacks something the layer needs, or refuses DXIL that DXC did not write | M0 reads it from the device and tries the converter early; KosmicKrisp as the second route; otherwise the track stops |
| Logs and crash files carry names | taken out before anything is quoted (D5) |

## Open questions

- Whether the null blob ends `no host pipeline library` under vkd3d-proton,
  and if not, which error it is (Phase 2).
- Which of the four Wine memory calls the slow frames spend their time in, now
  that the write watch uses the kernel's tracking, and what the view switches
  change (Phase 4).
- What the `clzero` loops cost under Wine on an Intel processor (Phase 4).
- Why DXGI counts fewer frames than the SDK at 6x on the laptop, and whether
  its 240 Hz panel is the cause (Phase 7; 2x and 4x passed).
- What the layer's HDR test sees under DXVK's DXGI on each route (Phase 11).
- Whether D3DMetal takes the layer's own DXIL, reports shader model 6.6 with
  directly indexed heaps, 32-lane waves and mesh shaders, and whether its DLSS
  mapping can serve the layer (M0, M4).
- Whether Rosetta 2 covers the title's BMI, FMA and F16C instructions, and
  whether Apple's subset after macOS 27 covers Wine (M0).

## Sources for the outside facts

Read on 2026-11-29.

- NVIDIA, Linux driver 620, DLSS, Smooth Motion and Reflex:
  <https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/620/gaming.html>
- vkd3d-proton releases and commits:
  <https://github.com/HansKristian-Work/vkd3d-proton>; dxvk-nvapi releases:
  <https://github.com/jp7677/dxvk-nvapi>
- The kernel's `PAGEMAP_SCAN`, made to emulate `GetWriteWatch`:
  <https://lwn.net/Articles/940704>
- `cargo xwin test` and Wine as the runner:
  <https://docs.rs/crate/cargo-xwin/latest/source/README.md>
- HDR on Linux desktops and with Proton: <https://wiki.archlinux.org/title/HDR>
- Apple, Metal shader converter (macOS and Windows):
  <https://developer.apple.com/metal/shader-converter/>,
  <https://developer.apple.com/metal/tools/>; Game Porting Toolkit:
  <https://developer.apple.com/games/game-porting-toolkit/>
- Apple's statement on Rosetta after macOS 27:
  <https://developer.apple.com/forums/thread/830692>,
  <https://www.macrumors.com/2025/06/10/apple-to-phase-out-rosetta-2/>
- Rosetta 2 and AVX2 from macOS 15:
  <https://wccftech.com/apple-game-porting-toolkit-2-supports-avx2-instruction-set/>
- CrossOver 26 (Wine 11, D3DMetal 3.0, DLSS through MetalFX on macOS 26):
  <https://www.codeweavers.com/blog/mjohnson/2026/02/10/crossover-26-cures-artificial-incompatibility-with-windows-games-on-mac>,
  <https://codeweavers.helpjuice.com/en_US/advanced-settings-in-crossover-mac-26>
- KosmicKrisp: <https://docs.mesa3d.org/drivers/kosmickrisp.html>,
  <https://www.khronos.org/news/permalink/kosmickrisp-achieves-vulkan-1.4-conformance-on-apple-silicon>
