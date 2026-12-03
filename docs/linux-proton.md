# Linux and Proton (experimental)

Notes from first runs on one Linux PC on 2026-11-27. Windows remains what the
project is written for. These runs were short and do **not** show that the
title is stable or playable under Proton.

## Tested on

| | |
|---|---|
| System | CachyOS, kernel 7.3.6 |
| Card and driver | GeForce RTX 5080, NVIDIA 620.73.04 |
| Build | commit `29d8dbf`, cross-compiled on Linux with `cargo-xwin` |
| Launcher | `umu-launcher` |
| Settings | Series X profile, DLSS off, frame generation not made ready |

## Building on Linux

The pinned toolchain targets MSVC. With `clang`, `lld` and
[cargo-xwin](https://github.com/rust-cross/cargo-xwin) installed, and LLVM's
own tools (`llvm-ar`, `llvm-lib`: the `llvm` package, or rustup's `llvm-tools`
component under those names):

```sh
cargo install --locked cargo-xwin
cargo xwin build --release --locked -p victory --target x86_64-pc-windows-msvc
```

`cargo-xwin` downloads Microsoft's C runtime and Windows SDK, which come under
Microsoft's licence terms.

The program is then at
`target/x86_64-pc-windows-msvc/release/victory.exe`.

## Running

Use your own dump. Change the three paths to yours:

```sh
env GAMEID=umu-default \
    WINEPREFIX="$HOME/Games/victory-prefix" \
    PROTONPATH="$HOME/.local/share/Steam/steamapps/common/Proton - Experimental" \
    umu-run /path/to/victory.exe \
    play /path/to/dump/game_scarlett_master.exe --dlss off --no-framegen-ready
```

Logs are in the prefix, under
`drive_c/users/steamuser/AppData/Local/victory/logs`.

### Recording memory during a systemd user service

While the service is active, run the sampler from a separate terminal outside
its cgroup. Substitute the unit name used for the trial.

```sh
unit=example-trial.service
group=$(systemctl --user show --property=ControlGroup --value "$unit")
test -n "$group" && python3 scripts/linux_cgroup_sample.py "/sys/fs/cgroup$group" --seconds 90 > host.csv
```

The sampler flushes a CSV row each second with host available memory, host and
service memory pressure, service memory, swap, task counts and controller
events. It reads procfs and cgroup v2 independently of Wine and GPU tools.
Missing controller values have an empty field and a reason in `errors`. A
directory descriptor pins the original service instance through removal. UTC
and monotonic timestamps support comparison with the journal on the same boot.

## Shader compiler crash with proton-cachyos

| Proton | vkd3d-proton | What happened |
|---|---|---|
| `proton-cachyos` 11.0-20261015 (slr) | 3.1.0 | crashed after about a minute or less, in both runs |
| Proton Experimental 11.0-20261123b | 3.2.0 | built both shaders below and went on |

With `proton-cachyos`, the Proton log (`PROTON_LOG=1`) showed an illegal
instruction inside NVIDIA's shader compiler (`libnvidia-gpucomp`):

```text
err:vulkan:vkCreateComputePipelines Exception 0xc000001d in Unix call.
```

In each run, one translated compute shader had no `host pipeline` line after it
in the layer's log, so it is the likely trigger (the driver does not name it):

1. first run: `4e296b1885c37b29`;
2. second run, with that one added to `VICTORY_LEAVE_OUT`: `8bb272e763f76148`.

Switching to Proton Experimental avoided this without leaving either shader
out. The two setups differ in more than the vkd3d-proton version, so which
difference matters is not known.

The Experimental run lasted a little over two minutes, with about 670 host
pipelines logged. The Proton log had no such error when checked about 90
seconds in. The run ended with `title suspended; ending the title`.

If you have to stay on the other Proton, a shader can be skipped, at the cost
of whatever it draws or computes. Keep the two the launcher already leaves out:

```sh
--set VICTORY_LEAVE_OUT=02384a60fda6f2d0,731a39171b568298,<hash>
```

This got past the first shader only to stop at the second.

## Also seen

- `no host pipeline library: pipelines are not kept` appears in the layer's
  log, with Proton Experimental too.
- `--preload` was started once. The Proton log showed `vkd3d-proton` failing to
  open its cache's write file (`Failed to open stream archive write file
  exclusively`), probably because several processes compile at once. How much
  of a preload is kept under Proton has not been measured.
- A full `PROTON_LOG=1` log reached about 290 MB in one short run.
  `PROTON_LOG='-seh,-unwind'` kept it far smaller.
- Code that reads Linux's books from inside Wine: `Z:\proc\self` is the
  wineserver's, not the reading process's (a file opened through drive Z: is
  looked up by it). A process's own entry is `/proc/<its Linux pid>`.
- The sampling profiler (`VICTORY_PROFILE`) stopped the title within minutes
  under Wine: it suspends the title's threads to read their stacks. `perf
  record -p <pid>` samples from the kernel and pauses nothing.

## Compiled pipelines between runs

Under `umu-run` nothing sets NVIDIA's shader disk cache (Steam does, for its
own games), and vkd3d-proton's cache keeps only SPIR-V, so every run compiles
every pipeline again: three minutes into play, NVIDIA's compiler
(`libnvidia-gpucomp`) was 46 % of the CPU samples (`perf`), 17 % of them on
the title's own threads. Give the driver a folder of its own and a size it
takes:

```sh
export __GL_SHADER_DISK_CACHE=1
export __GL_SHADER_DISK_CACHE_PATH="$HOME/.cache/victory/nvidia"
export __GL_SHADER_DISK_CACHE_SIZE=4294967295   # under 4 GiB
export __GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1
export VKD3D_SHADER_CACHE_PATH="$HOME/.cache/victory/vkd3d"   # a writable folder
```

A size of 16 GiB (`17179869184`, 2^34) left the cache unwritten, as if read
into 32 bits as 0. With the cache, the second run had 237 pipelines still
being made at 90 seconds where the first had 508 at two minutes, and none left
a minute sooner (RTX 3080 Ti, driver 620.73.04).

## The picture is soft unless the window is borderless

Without `VICTORY_FULLSCREEN=1` the title's window is fitted to the work area
(the screen less the taskbar: 2488x1400 for a 2560x1440 picture on a 1440p
screen) and the swap chain is stretched into it, so every frame is resampled.
`VICTORY_FULLSCREEN=1` makes it borderless at the screen's size and the
picture is shown pixel for pixel.

## Wine's own HLSL compiler

Wine's builtin `d3dcompiler_47` refuses several of the helper shaders victory
compiles at run time, and accepts `[RootSignature(...)]` but leaves it out of
the code, so vkd3d-proton fails `CreateRootSignature` with `E_FAIL` (no `RTS0`
part). The helpers that read their root signature from their code are then
off: the depth planes' pass, keeping the card awake, the scatter, the upload
check, the tiles' look. They fall back to DXC where it is found (`hlsl.rs`:
`VICTORY_DXC` names `dxcompiler.dll` or its folder, else it is looked for
beside `victory.exe`), and `VICTORY_DXC_HLSL_2018=1` goes with it. Don't
install `d3dcompiler_47` with winetricks either: it is too old for these
shaders.

The launcher's `--fetch` and `scripts/get-dxc.sh` get DXC (Microsoft's package,
1.8.2505.32) without PowerShell; the launcher keeps it in its own cache folder
and passes `VICTORY_DXC` (the section on downloads below has the rest).

The four passes of the RTX-cores mode (records, leaves, decode, seal), the
upscale fallback and the in-place probe called the system's compiler alone,
and Wine's has no `Load2`, `Load3`, `Load4` or interlocked methods on a raw
buffer. Since 2026-11-30 they go through the same fallback. Under Wine 11.22
without a display their five compile tests fail without DXC and pass with DXC
1.8.2505.32 beside the test program. As DXIL under vkd3d-proton these passes
have not run on a card yet.

## DLSS Super Resolution (checked without the title)

`Get-NVIDIA-DLSS.cmd` and the built-in download run Windows PowerShell, of which
Proton has only Wine's stub: it does nothing and reports success. `scripts/get-nvidia-dlss.sh` does the same on
Linux (curl and python3): it fetches NVIDIA's Streamline release from NVIDIA's
GitHub and puts the eight files and NVIDIA's licences where `victory.exe`
looks, `%LOCALAPPDATA%\victory\nvidia-sdk\Streamline\bin\x64` in the prefix.
With the files there the launcher does not try to download them.

```sh
scripts/get-nvidia-dlss.sh "$HOME/Games/victory-prefix"
```

Checked on 2026-11-28 with `victory upscaler-check --device`, which runs DLSS
on stand-in textures and needs no game files:

| | |
|---|---|
| System | CachyOS, kernel 7.3.5 |
| Card and driver | GeForce RTX 3080, NVIDIA 620.73.04 |
| Build | commit `63b902f`, cross-compiled on Linux with `cargo-xwin` |
| Proton | Proton Experimental 11.0-20261123b, `umu-launcher`, `PROTON_ENABLE_NVAPI=1` |

- `sl.interposer.dll` passed the signature check (`WinVerifyTrust` under
  Wine), and Streamline verified its plugins' signatures.
- `DLSS Super Resolution loaded streamline=2.14.16 ngx=310.9.16`, then `DLSS
  ran three times on stand-in textures; the device is fine` and `Streamline
  shut down: ok (0)`.
- Frame generation was reported as not supported, as it is on an RTX 30 card.
- Streamline's log showed a memory budget of 0.00 GB under Proton.
- Streamline still starts the driver's `nvngx_update.exe` (NVIDIA's model
  updater), though no downloaded plugins are loaded.

Run under `umu-run`, the check's own lines did not reach the terminal;
`umu-run cmd /c "C:\victory.exe upscaler-check --device > C:\check.txt 2>&1"`
writes them to a file. `VICTORY_STREAMLINE_DIR` takes the Windows path, for
example `C:\users\steamuser\AppData\Local\victory\nvidia-sdk\Streamline\bin\x64`.

### MFG Unlocker on an RTX 30 card

`scripts/get-mfg-unlocker.sh` fetches [MFG Unlocker](https://github.com/dashdogy/MFG-Unlocker)
v1.7.2 into the prefix's `%LOCALAPPDATA%\victory\mfg-unlocker`, checked against
the same SHA-256 values as `get-mfg-unlocker.ps1`. `upscaler-check` does not
load the mod as `play` does, so for the check it was put beside `victory.exe`
as `winmm.dll` with `WINEDLLOVERRIDES='winmm=n,b'` (same setup as above,
2026-11-28):

- Streamline then reported frame generation as supported, loaded it, switched
  it on and turned Reflex low latency on.
- No frame was generated: `upscaler-check --device --present` reported
  `180 presents, 180 with it on, 180 frames shown by it`, and Streamline logged
  `[sl.dlss_g] NGX create feature failed 0xbad00002` at every present. The
  mod's own state stayed `route=pending`. The same with `Rtx30FlipMetering=0`.

So on this setup MFG Unlocker does not give frame generation; FSR 3 frame
generation is the way on RTX 20 and 30 cards. Why NGX refuses the feature
under Proton was not found.

## Checks on a dump's files, nothing of it started (2026-11-29)

The checks of Phase 2 that read the title's files and run none of its code
(docs/linux-macos-plan.md). Before and after, the dump's file names, sizes and
times were the same.

| | |
|---|---|
| System | Nobara 44, kernel 7.3.4, Ryzen AI 9 365, 32 GB |
| Card and driver | GeForce RTX 5070 Laptop (8 GB), NVIDIA 620.70.06 |
| Build | commit `50654c6`, cross-compiled on Linux with `cargo-xwin` 0.24.2 |
| Proton | Proton Experimental 11.0-20261123b, `umu-launcher` 1.4.4, a new prefix |
| Switches | none but those each line names |

- The executable is the known build, unchanged (`victory run` without
  `--execute`, which stops after binding): all its imports resolved, 98 by the
  runtime, 417 by the host, 72 by the title's own DLLs, none missing. Both code
  patches found their bytes.
- `victory translate` (in the console's 64-lane form): 26,180 programs decoded and 25,789 of 25,790 emitted
  (14,262 of vertex and pixel, 2,762 of 2,763 compute, 8,765 mesh) in 86 s on
  20 threads. The one refused, a compute program, reads a lane mask that holds
  lanes elsewhere (docs/wave64-folded.md). This is the Linux baseline: there is
  no Windows run of the commit to set beside it.
- Two whole runs of the translator into new cache folders (`victory bench
  shaders`) gave the same bytes for every one of the 25,789. Its thread cycles
  were all 0: `QueryThreadCycleTime` fails under Proton.
- `translate --validate` with DXC's `dxil.dll`: 25,718 pass. The other 71 are
  mesh programs whose outputs are over the 32 KiB limit, which
  `emit/mesh_link.rs` takes down to what the pixel program reads when the
  pipeline is made.
- `victory precompile --shaders-only`: 25,789 translated and 196 not (195 are
  no vertex, pixel, compute or mesh program, the other is the one above) in
  62 s; a second one found all 25,789 cached, in 2 s. Both counted 25,985
  shaders in 18 files, the total docs/findings.md has for `victory shaders`;
  the README's 28,121 may count the pieces that earlier runs left as well (not
  checked).
- A pipeline made by the driver from every program, with `VICTORY_HOST_WAVE=32`
  (the form a start uses on this card), one device, one thread:
  `victory translate --pipelines --jobs 1`, with
  `VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains`,
  `VKD3D_CONFIG=no_descriptor_heap` and NVIDIA's disk cache on. All 25,789 were
  made: 14,262 of vertex and pixel (a stub pixel program where one is needed),
  2,762 of compute and 8,765 of mesh. It took 11 minutes with the cache
  from an earlier run, and that earlier run 49 minutes. That one, which lacked
  the variable, refused 405 compute programs: `Required WaveSize range [64, 64],
  but supported range is [32, 32]`; they are the console's 64-lane form, which
  a start does not use here. `victory precompile` takes the card's width by
  itself (`host wave lanes min=32 max=32` in its log) and all its entries were
  found again. These are not the title's own pipelines: its root signatures,
  states and pairs of programs come only from a run. No `Xid`. The seven compute
  programs that overflowed dxil-spirv's stack on another PC (below) are among
  them and were made, with the vkd3d-proton this Proton brings (`30b0eb9bc`).

Also seen:

- Wine's `XOpenIM` in several threads at once corrupted the heap (`double free
  or corruption (!prev)`, exit by SIGABRT). It came when several devices were
  made at once, each on a thread of its own: 5 of 25 starts. With `UseXIM` set
  to `N` in the prefix, none of 28. One core was read, and it has
  `_XimOpenIM` on its stack in two threads; the others are taken for the same
  and were not read.
- Making a new prefix with no display did not end in five minutes.
- The same evening a stress loop of ours (8 to 48 devices at once, each run
  force-killed after 10 to 45 s, some fifty times) ended with `Xid 32` and
  then `Xid 154` (`GPU recovery action changed from 0x0 (None) to 0x2 (OS
  Reboot)`), and the PC had to be started again. There was no Xid in the four
  hours before. Killing so many devices in the middle of compiling is the
  likely cause and was not shown to be. The title was not part of it. Do not
  force-kill runs that hold the card.

## Started from Steam

Steam Input and the overlay reach a game only when Steam starts it. `scripts/play-proton.sh --steam` is the
launcher for that: the title is added to Steam as a non-Steam game whose target is `victory.exe` itself, Steam
runs it under Proton Experimental, and the launcher is the wrapper in the launch options. (The Steam stub
`scripts/play-steam.rs` starts PowerShell, which is a stub under Proton, and is not for this.)

**This has never been started from a real Steam.** It was written against what Steam is known to do and tested
with stand-ins for its command (below). The first start from Steam is the user's to try, and what follows is
the way to try it, not a record of one.

Steps, in Steam's own windows (the names of the menus and buttons are from memory of the desktop client and were
not checked against a running one):

1. In the library, the Games menu (or the plus at the bottom left), then "Add a Non-Steam Game to My
   Library". The list shows installed programs only: press "Browse", set the file type to all files, pick the
   Windows build of `victory.exe` (`target/x86_64-pc-windows-msvc/release/victory.exe`, or the one beside the
   title's files), then "Add Selected Programs".
2. Right-click the new entry, "Properties". On the first page, the name can be changed; "Target" is the path of
   `victory.exe` (Steam puts it in quotes), "Start In" its folder.
3. Page "Compatibility": tick "Force the use of a specific Steam Play compatibility tool" and choose "Proton
   Experimental". Steam runs a Windows program only through a compatibility tool.
4. Start it once from "Play" with the launch options empty. That start is for Steam to make the game's prefix
   (a folder `steamapps/compatdata/<a number>/pfx`): the launcher does not make a prefix of Steam's, and
   refuses to start while there is none. `victory.exe` with no arguments may start the title with its own
   defaults; close it from its own window.
5. Back in "Properties", "Launch Options":

   ```
   /path/to/scripts/play-proton.sh --steam --game /path/to/the/title's/folder -- %command%
   ```

   with the launcher's options before the `--` (`--res`, `--dlss`, `--fg`, `--set NAME=VALUE`, `--fetch`,
   `--card`, `--close-on-fault`, and the others `scripts/play-proton.sh --help` lists). A path with a space
   needs quotes, as in a shell. Nothing goes after `%command%`: Steam puts its own command line there, which
   ends with `victory.exe`, and the launcher gives that program its arguments (`play`, the title, the
   options) behind it. To see what the launcher would run, give it `--dry-run` before the `--` in a terminal,
   with `STEAM_COMPAT_DATA_PATH` set to the folder from step 4 and any command after the `--`.

What is Steam's and what is the launcher's:

- Steam's: the Proton build and its runtime, the prefix (`STEAM_COMPAT_DATA_PATH`, and the `pfx` folder in
  it), `victory.exe` (the last word of Steam's command), and everything else in the environment (`STEAM_COMPAT_*`,
  `SteamAppId`, the overlay's preloads). Because of that `--prefix`, `--proton`, `--runner` and `--victory` are
  refused with `--steam`, and so are `--tool` and `--precompile`, which are for a terminal.
- The launcher's: `--game` (Steam's target is `victory.exe`, not the title), the options and `--set` list as
  arguments of `victory.exe`, the work-arounds, the shader caches and the card's name in the environment, the
  inhibitor, the kernel's log and the run's record, the restart the F1 menu asks for. Each place that depends on
  the prefix follows Steam's: the settings file, the log folder (`pfx/drive_c/users/steamuser/AppData/Local/victory/logs`),
  NVIDIA's and AMD's files, what `--fetch` gets, the name of the restart request and `--no-input-method`.
- A start without `STEAM_COMPAT_DATA_PATH` (not from Steam, or Proton not forced), without words after `--`,
  or with a prefix Steam has not made is refused with a sentence that says how the launch options must look.
- `--check` and `--dry-run` work: `--check` looks at this PC and the files and says Proton is Steam's; it runs
  none of Steam's command.
- A restart the F1 menu asks for runs Steam's command again, the same words, with the request's arguments
  behind them.

What was tested (`tests/linux/test_steam_mode.py`, no Steam, no Proton, no card): with stand-ins for Steam's
runtime entry point and for `proton`, shaped as the lines below say, the launcher runs the words after `--`
as they are (spaces, quotes, `$(...)`, a leading dash and an empty word arrive whole and run nothing), puts the
arguments of a start behind them, runs no `umu-run`, sets the work-arounds and no prefix or Proton, follows
`STEAM_COMPAT_DATA_PATH` in each place named above, refuses what it should, restarts Steam's command on a
request, and does not change a start without `--steam`.

What was not tested, and is assumed (each is a place a real Steam can differ):

- The shape of `%command%`: Steam's reaper (`reaper SteamLaunch AppId=... --`), the runtime's entry point
  (`--verb=waitforexitandrun --`), then `proton waitforexitandrun <victory.exe>`. The launcher only needs the
  last word to be the path of `victory.exe` (else it warns and looks for victory.exe as without `--steam`) and,
  for `--no-input-method`, a word named `proton` followed by `waitforexitandrun` or `run` (else it says nothing
  was set). It does not need the rest.
- That the environment the launcher sets reaches the game through Steam's runtime container
  (`VKD3D_CONFIG`, `__GL_SHADER_DISK_CACHE_PATH` and the rest) and that the cache folders under the user's
  home are visible in it. This is the same way a launch option such as `VAR=1 %command%` works.
- That Steam keeps counting the game as running, and the overlay and Steam Input stay on it, while the
  launcher is the process Steam started and the game its child in a session of its own (`setsid`) under
  `systemd-inhibit`. Other wrappers (`gamemoderun`, `mangohud`) are used in the same place.
- That Proton makes the prefix at the first start of a game that has none.
- Whether Proton Experimental, as Steam has it now, is the build the notes' runs were made with: the launcher
  does not choose a build, and writes the one it finds (from Steam's `proton` word) into the run's record.

The aim of this step is the plan's: started from Steam, the overlay opens and `VICTORY_GAMEPAD_LOG=1`
(`--set VICTORY_GAMEPAD_LOG=1`) names the pad path that answered. Neither has been seen.

## Not tested

FSR 3 frame generation, HDR, other cards and drivers, MFG Unlocker on RTX 20
cards or in the title, and long play sessions. (DLSS in the title and DLSS
frame generation were first run on the laptop on 2026-12-01: "Runs 6 to 9 on
the 8 GB laptop".) Whether DLSS needs `PROTON_ENABLE_NVAPI=1` was not tried.

## Longer runs on an RTX 4090 (2026-11-28)

A second PC, played for hours over two days, with runs of 9 to 16 minutes
measured headless. What helped, what did not, and what is still open.

| | |
|---|---|
| System | Arch, kernel 7.3.6-zen, i9-14900KF, 62 GB |
| Card and driver | GeForce RTX 4090, NVIDIA 620.73.04 |
| Proton | Proton Experimental 11 (`proton runinprefix`, no Steam), inside `gamescope` 3.17 |
| Settings | Series X profile, DLSS quality (1706x960 to 2560x1440), DLSS frame generation 2X |

### Heads, textures and light missing: vkd3d-proton 3.2.0

With the vkd3d-proton of Proton Experimental (3.2.0), seven compute shaders
never became pipelines. stderr had
`thread 'victory-pipelines-N' has overflowed its stack` (in dxil-spirv), the
thread then sat without using the CPU, and the layer's log stayed at
`(7 being made)`. In the game, people had no heads, many surfaces no texture,
and the light was wrong. The shaders:

`17829ac71aab4e8d`, `32ed072b9f845048`, `559d9f0184e15fe3`, `a1b20bc47e3c9597`,
`afeea48bbb9913ad`, `e8c962358d862e3f`, `fdd56d97a806bcca`

A 64 MB thread stack did not help. vkd3d-proton master (`71cae091b`, the
`d3d12.dll` and `d3d12core.dll` of its CI build) made all of them, about 1930
pipelines, and the picture was right. The two files go beside `victory.exe`:
with Proton's `d3d12=n` override, the program's own folder is searched first.

### GPU hangs: Xid 13, Xid 109, then the game's watchdog

Runs ended after 2 to 14 minutes: the kernel log had `Xid 13` (MMU fault) or
`Xid 109` (CTX SWITCH TIMEOUT), and 30 s later the title crashed itself at
`+0x23cf683` (its watchdog for a card that stopped answering, #628).
`VKD3D_CONFIG=breadcrumbs` and `descriptor_heap_robustness` each held in some
runs and not in others.

```sh
VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains
```

stopped them here. Marvisak/VIctory#542 found that with this extension NVIDIA
and vkd3d-proton wrap a 32-bit buffer offset and read 4 GiB past a buffer
(9 of 9 runs there). Since setting it: two runs of 16 minutes, six of
9 to 10 minutes and some hours of play, without one Xid 13 or 109. The cost
in frame rate was not measurable here; the title's CPU side limits it.

Still open: in a chase cutscene after the prologue, nearly
every run from one save hit `Xid 31` (`MMU Fault: ENGINE GRAPHICS ...
GPCCLIENT_GCC faulted @ 0x5_8d249000`, almost always that address) about
25 to 30 seconds in; the frames stop and 30 s later the title's watchdog
ends it at `+0x23cf683`. It came with frame generation on and off, with
and without a VRAM budget, and with `VK_NV_raw_access_chains` on or off.
(An earlier version of this note took `Xid 31` at the end of runs for the
process being torn down; those were this fault.)

`VKD3D_CONFIG=no_descriptor_heap` stopped it: 4 of 4 runs from that save
through the cutscene with it, against nearly every run faulting without.
vkd3d-proton master uses `VK_EXT_descriptor_heap` by default since
2026-10-22; vkd3d-proton#3197 has the same `GPCCLIENT_GCC` fault (one of the
same addresses, `0x6_01492000`) on an RTX 4090 with it. The frame rate did
not drop measurably here.

### Wine server: memory views in a tree

The stock Wine server finds a memory view by walking a list of all of the
process's views, on every map and unmap (Wine bug 60868, fixed upstream in
`3217449b1f`, not in Proton Experimental 11.0-20261112). The title keeps
tens of thousands. A server built from Proton's own Wine commit with
BrayanOfficiel/VIctory-linux's `wineserver-view-tree.patch` (2 runs each, same
save, chase cutscene): 19.1 and 19.3 fps against 13.7 and 15.3, preparing
30 ms a frame against 54 to 88, no frame under 8 fps against 5 and 12 lines.

It is not in Proton Experimental 11.0-20261123b either, the newest tag on
2026-11-30: `find_mapped_view` in its Wine's `server/mapping.c` still walks the
list, and upstream's change is dated 2026-11-25, two days after that tag.

Before that was known, `VICTORY_VRAM_BUDGET_MB=12000` made runs last
longer. NVIDIA's Linux driver does not move memory out to system RAM the
way Windows does, so a budget above what is free on the card is worse here
than on Windows. With the extension off, 19000 on the 24 GB card held.

### Frames only when the window changes (nested gamescope)

In a nested `gamescope` (SDL backend, on Hyprland) a new frame showed only
when the workspace changed. Presenting through gamescope's WSI layer fixed it:

```sh
ENABLE_GAMESCOPE_WSI=1 VK_LOADER_LAYERS_ENABLE=VK_LAYER_FROG_gamescope_wsi_x86_64
```

### Things not to change

- `VICTORY_SCREEN_WAIT_MS=0`: full-screen passes then go out without their
  pipelines; the picture was dark brown and the light gone.
- `VICTORY_FAULT_UNLOCKED=1` with `VICTORY_GUARD_HOT=50`: tried because
  slow frames are mostly the write watch and the guards (below); in play the
  title died twice within a minute, writing to a guarded page.
- The textures switches of #168 (`VICTORY_TEXTURE_CATCHUP` and the three
  `*_MS`): a crash after one minute in the run they were tried in.

### Restart after warm-up

After the first start of a new build the layer restarts the game once. The
restart is a PowerShell command (`Start-Sleep 3; & victory.exe play ...`); here
it never started the game again (Wine's `powershell.exe` is likely the reason,
not checked), so to the player the game just ended. `--set
VICTORY_WARMUP_RESTART=0` starts it without the restart; the frame rate after
that was the same as after one.

### Frame rate

25 to 28 fps headless (1080p window, 1440p output) in the prologue, the 10
minutes after loading a save; about 20 in play at 1440p, with DLSS frame
generation doubling what is shown. The card is
idle most of the time. In the slow scenes (outdoors, the chase) single
frames take 100 to 400 ms: per the layer's own breakdown, nearly all of it on
the submitting thread asking the write watch and the guards what the title
wrote (`GetWriteWatch`, `VirtualQuery`, `VirtualProtect` and faults all go
through Wine's emulation and one lock). In one of four runs from the same save
this did not recover and fell to 0.2 fps for minutes, which looks like a hang.
`VICTORY_CARD_AWAKE=0` and `VICTORY_WIDE_THREADS=4` were on in a session that
did not do that; one session, so not shown to help.

Also: #207's placeholder fix took the frame rate from 18.6 to 20.5 here;
DLSS super resolution and frame generation work under Proton (Streamline's
`setDynamicMFGParams failed` errors in the log changed nothing visible); and
the PlayStation prompts of #937 built and applied under Wine (2.5 s).

## Wine on a 16 GiB RTX 4060 Laptop host

The Wine changes keep physical-page file backing opt-in. With a recent Wine,
enable it with `VICTORY_FILE_BACKED_PAGES=1`. This uses the configured cache
directory's `physical-pages` child. To choose another location, set
`[paths].physical_pages_dir` in `victory.toml` to an absolute directory outside
the checkout. Choose a real disk filesystem, not tmpfs; leave enough disk
headroom for several GiB of touched pages. A file creation or section-mapping
failure is reported as an allocation failure, not silently retried in RAM.
Windows and ordinary Wine pagefile backing remain unchanged when disabled.

File-backed sections are never eligible for native GPU import. Their views
use host copies, including when `VICTORY_PORT_CONSTANTS` is enabled. Successful
native heap creation alone is not a coherence guarantee on Wine/NVIDIA.
The last page token, alias or retained DirectStorage window owns the backing
file; ordinary final release removes it. Killing the whole Wine process tree
can leave delete-on-close files behind. Do not delete backing files belonging
to a live process.

Two compiler corrections avoid increasing worker stacks: iterative ordered
decision-diagram evaluation from [#1103](https://github.com/trustno1-coder/VIctory-NVIDIA/pull/1103),
and single-latch DXIL loop normalization from
[canonical #2309](https://github.com/Marvisak/VIctory/pull/2309).
The backing policy follows [canonical #2519](https://github.com/Marvisak/VIctory/pull/2519),
adapted to this fork's section windows and native-import paths.
These changes do not alter wave semantics, add shader exclusions, or disable
the title watchdog.

Focused checks on Wine 11 / NVIDIA 590.48.1 / RTX 4060 Laptop:

- Configuration and file-section alias/token/window lifetime regressions pass.
- The loop shader checks all 384 output words on the physical adapter.
- Original compute shader `fdd56d97a806bcca` validates and creates its native
  pipeline at the normal worker-stack size, including on stock vkd3d. The
  baseline emitted and SDK-validated it but overflowed during native pipeline
  creation. No original-program GPU dispatch is claimed by this replay.
- Production scatter updates and a 128 KiB file-backed alias fixture pass on
  stock vkd3d-proton `2576c0b4adfae4a`. The latter checks three rounds of
  submission-time CPU-to-GPU refresh, GPU copy/writeback, and later CPU alias
  writes; it does not exercise title shader dispatches or automatic reclaim.
- The file-import gate rejects ineligible and stale section generations.

To run the opt-in hardware file-copy regression, set `VICTORY_TEST_PAGE_DIR`
to a writable disk directory visible to the Windows test process, then run
`cargo test -p victory-gpu --lib file_backed_aliases_preserve_gpu_copies_and_later_cpu_writes -- --ignored --nocapture --test-threads=1`.
The test requires a real D3D12 device rather than silently skipping it.
These focused results alone do not establish completed world loading,
correct lighting, controllable gameplay, or sustained frame rate.

A guarded stock-vkd3d title check displayed the account picker, and one live
confirmation advanced to loading artwork. The first loading trial stopped at
the lab's 10 GiB free-disk floor after 87 seconds, not at a RAM limit.

After reclaiming obsolete generated artifacts, loading trials stopped when
`nvidia-smi` exceeded the guard's two-second deadline. The last successful
samples still had about 6.6 GiB available RAM and 4.0 GiB global GPU use.
Telemetry recovered after the Wine scope stopped; the queried kernel intervals
contained no GPU fault or reset. This does not establish a GPU execution hang,
nor does it certify gameplay. The external resource guards must remain enabled.

The `VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains` workaround described in
[fork #1199](https://github.com/trustno1-coder/VIctory-NVIDIA/pull/1199) and
[canonical #542](https://github.com/Marvisak/VIctory/pull/542) passed the focused
stock-vkd3d GPU copy/scatter checks here, but did not prevent the loading-time
telemetry stop. It is not a demonstrated fix for this laptop's remaining stall.

### Rendering observation and remaining performance limit

On 2026-11-28, the user observed correctly-looking rendered imagery on the
RTX 4060 Laptop / 16 GiB Wine host using these changes, the fork's existing
play defaults, file-backed pages, native imports disabled, stock vkd3d
`2576c0b4adfae4a`, and the raw-access-chain workaround. The fork's disabled
BVH builder, ambient-lighting estimates and two existing shader exclusions
remain: visually convincing imagery is not full rendering-correctness proof.
This was not a controlled comparison identifying one decisive patch.

The same run's cgroup reached its 9,216 MiB memory ceiling, with 114 `max`
events and no OOM or OOM kill. At about 200 seconds, I/O pressure reported
`full avg10=39.27`; title and DirectStorage threads were sampled waiting in
`folio_wait_bit_common` and `balance_dirty_pages`. These observations identify
substantial paging/writeback stalls, not exclusively GPU execution time or
inode-specific attribution. Peak sampled GPU use was 5,903 MiB and minimum
available RAM was 2,349.6 MiB. Do not raise memory limits to mask this pressure.

The diagnostic supervisor stopped the run after its kernel-journal query
exceeded three seconds; the title did not report a crash in that observation.
The exact kernel interval contained no GPU fault/reset or OOM signature.
A diagnostic `/proc/PID/syscall` read was denied and produced audit messages;
it has been removed from the local observer. Scheduled screenshots missed
the scene the user saw. Controllable gameplay, sustained FPS, long-run
stability and a matched performance improvement remain unverified.

## Runs on an 8 GB laptop (2026-11-29 and 30)

Four starts of the title, each from a new prefix with its shaders translated
ahead (`victory precompile --shaders-only`), each up to ten minutes and ended
from its own window, never by force. Series S profile, DLSS and frame generation
off, in a window, on a monitor at the NVIDIA card's port. The dump's file names,
sizes and times were the same after each.

| | |
|---|---|
| System | Nobara 44, kernel 7.3.4, Ryzen AI 9 365, 32 GB |
| Card and driver | GeForce RTX 5070 Laptop (8 GB), NVIDIA 620.70.06 |
| Build | commit `50654c6`, cross-compiled on Linux with `cargo-xwin` 0.24.2 |
| Proton | Proton Experimental 11.0-20261123b (vkd3d-proton `30b0eb9bc`), `umu-launcher` 1.4.4 |
| Set in all four | `VKD3D_DISABLE_EXTENSIONS=VK_NV_raw_access_chains`, `VKD3D_CONFIG=no_descriptor_heap`, NVIDIA's disk cache, `VICTORY_DXC_HLSL_2018=1` with DXC 1.8.2505.32 beside `victory.exe` |

| Run | What was its own | Frames a second | Slowest line | RAM free, at the start and at least | Pipelines being made, at most | Ended |
|---|---|---|---|---|---|---|
| 1 | `victory play` alone, a browser open | 3.1 (0.0 to 5.3) | 21.5 s a frame | 22 and 2.1 GB | 960 | ten minutes |
| 2 | the same, no browser, the driver's cache warm from run 1 | 7.7 (2.0 to 14.4) | 0.5 s | 26 and 7.7 GB | 1 | `Xid 13` after 7 min 21 s |
| 3 | `scripts/play-proton.sh` (`PLAY.cmd`'s fast list), a budget of 5,900 MB | 6.3 (0.1 to 13.6) | 19.0 s | 27 and 4.2 GB | 912 | `Xid 109` after 8 min 26 s |
| 4 | as run 3, a budget of 4,900 MB, the driver's cache warm from run 3 | 7.7 (1.3 to 15.7) | 0.9 s | 27 and 5.9 GB | 363 | ten minutes |

(Frames a second: the median, the least and the most of the layer's own lines,
from 60 s after the first of them with 500 draws or more. Each run differs from
the others in more than one thing and was not at the same place as they were, so
none of these is a measured effect of one change.)

**A fifth start (2026-11-30), the first of the orderly end on a card.** A release
build of the tree with `VICTORY_ORDERLY_END` and the launcher's restart in it,
through `scripts/play-proton.sh` with run 4's settings, `--close-on-fault` and
`--minutes 10`, in run 4's prefix with the driver's cache warm; on the laptop's
own panel, which hangs on the AMD card (nothing was connected to the NVIDIA
card's port), as no run before it. The user closed its window after 2 min 50 s.
The end went through the closing (`host/quiesce.rs`): every step was done, 14 ms
in all. Each lock and each wait took under a millisecond, the fences on the
drawing queue and on the relay's copy queue under a millisecond, the fence on
the card-awake queue 14 ms; no pipeline creation was in flight. The result was
"drained", the process ended, and the launcher ended with status 0 and started
nothing again, since no restart had been asked for. No line of the card in the
kernel's log, no error in the layer's, the card back at 66 MB, the dump's files
as before.

What that one end does not show: a restart from the F1 menu (the menu was not
opened), an end by the launcher's time limit, an end with compiles in flight,
and whether the limits (2 s, 10 s and 2 s, guesses) are right, since nothing
waited. Seen besides: the first frame 11 s after the start; the menus at 1 to
9 ms a frame; the world at 190 to 400 ms a frame at first and at 51 ms a minute
and a half later; the card's own memory at 5.7 GB against the budget of 4,900 MB
when it ended, as in run 4. This build translated the title's shaders again as
it ran: an edit inside the test module of one translator file had changed the
cache's build key, though no translation differs. The user: it ran well for the
work done so far.

- **The long frames were pipelines made for the first time.** Runs 1 and 3 had
  them, 960 and 912 at once, run 3 with 4 GB and more of RAM free throughout.
  Runs 2 and 4, whose pipelines the driver had kept from the run before, had no
  line over a second. The translation ahead does not make them.
- **The card was full in all four**: 7.76 of 8.15 GB by `nvidia-smi`. The layer's
  own use settled at 7.28 GB in run 1 and at 6.28 GB in the others, with the
  system's budget, 5,900 MB and 4,900 MB alike: `VICTORY_VRAM_BUDGET_MB` moves the
  line from which new textures wait and the room for copies of buffers, and
  does not keep the card from filling. What was in use beside the layer's own
  count was 0.5 GB in run 1 and 1.5 GB in the others; what it is was not found
  then (the next section has what it comes with).
  `no room, new textures wait` stood in 71 of 92, 63 of 81, 66 of 79 and 95 of
  109 of the layer's lines about it.
- **Where the frame went**, in runs 2, 3 and 4 (medians): 130 ms a frame in runs
  2 and 4; the submitting thread 84, 90 and 87 ms in its submissions, 21 to 22 of
  them asking the write watch and 32 to 34 in refreshes; the card 75, 51 and 54 ms
  for the title's lists.
- **The faults.** Both came with the two work-arounds set. In both runs, and in
  neither of the other two, the kernel logged `intermapRegisterDmaMapping: Failed
  to insert new mapping node` and an assertion in `gpu_vaspace.c` first: 2 min 55 s
  before the `Xid 13` (there with `dmaAllocMapping_GM107: can't update VA space
  for mapping` as well) and 3 min 32 s before the `Xid 109`. In run 3 the title was
  changing scenes then, in a frame of 1.2 s. Reserved resources were not in use
  (`VICTORY_LEVELS_ON_DEMAND=0`, no `VICTORY_ALIAS_TARGETS`). Four runs show no
  cause. The card recovered by itself both times.
- **What was left out.** From 97 to 99.8 % of the dropped draws and dispatches are
  ray tracing's resolves without the structure builder, as in a default start on
  Windows.
- **What was seen.** Run 1: the menus right, the world drawn, slow, much of it
  missing. Run 2: much better in picture and in speed, "still not fully playable".
  Run 3 was not watched. What was seen in run 4 is not written down yet.

Not checked: anything against Windows, a save, sound for longer than a start, the
Series X profile, DLSS, ray tracing, another card or distribution.

### What the logs and the driver's source say (2026-11-30)

Read afterwards from the four logs, the kernel's journal and NVIDIA's open
module at the tag that ran (620.70.06), with no further run. The scripts and
notes are kept outside the repository.

- **The kernel lines are the module's two records of the card's address space
  disagreeing.** It keeps what is mapped twice: a tree for each block of
  addresses (`gpu_vaspace.c`) and a list for each memory object
  (`mapping_list.c`). `Failed to insert new mapping node` is the list already
  holding an entry over a range the tree had just taken. `can't update VA space
  for mapping` (run 2 only) is a map whose first byte lies inside a node the
  tree still holds. The assertions at `gpu_vaspace.c:4155` and `:1846` are
  unmaps of ranges the tree has no node for. A failed map is answered with a
  status; a failed unmap is not answered at all. The files on these paths are
  the same, byte for byte, in 620.73.04.
  A third record, the resource server's own set of each object's mappings
  (`rs_server.c`), is asked first by every unmap. For an unmap to reach those
  two assertions that set and the list had to hold a mapping the tree had lost
  (read in the source of 620.70.06 on 2026-11-30, not seen in a run).
- **Both failed mappings came at one scene change.** Of the shaders translated
  from 7 s before to 2 s after each, 216 are the same in runs 2 and 3. Run 4
  translated 225 of them 242 to 250 s after its start and run 1 135 of them at
  330 to 334 s, with no kernel line. In the second of the failed mapping 123
  and 109 lines of the log are pipelines made; run 4 has seconds of 88 and 151
  such lines at the same scene change (244 and 249 s) without one.
- **What differed there was room on the card.** Across that scene change the
  card's own use rose by 344 MB in run 1 and by about 170 MB in run 4. In runs
  2 and 3 it stood at its ceiling already (6,277 of a budget of 6,287 MB in
  run 2) and rose by 3 and 30 MB. That is four runs and a rule found after
  looking: two and two fall this way by chance once in six. A full card is not
  enough by itself, since runs 1 and 4 were full afterwards, to their end,
  without a line.
- **About 1 GB beside the layer's own count comes with two compute pipelines.**
  The system changed its budget for the card five times in the four runs, each
  time 9 to 16 ms after the host pipeline of one of the same two compute
  shaders was made: down by 866 to 958 MB, 99 to 124 s after the start, while
  the layer's own count stood still and `nvidia-smi`'s total rose by about
  1.0 GB (runs 2, 3 and 4). In run 1 it fell after one of the two and came back
  0.4 s later, after the other. What the driver takes there is not known.
- **2.0 to 2.5 GB of the layer's own count is in no line of a normal build.**
  Textures, the free room inside texture blocks and the card's copies of
  buffers are 3.9 to 4.8 GB of 6.3 to 7.2. By the code, not measured: the
  render targets held are about 1.6 GB of the rest, and about 0.8 GB is there
  from the menus on. Texture blocks are a high-water mark: textures let go
  freed room inside blocks, and textures and free room together stayed within
  100 MB of their highest.
- **`VICTORY_VRAM_BUDGET_MB`** replaces the budget figure that the texture
  queue's line and the cap on buffer copies are worked out from. It holds back
  no render target and nothing that is already made, which is why own use sat
  above it for most of runs 3 and 4.

Not known: whether any of this is the faults' cause, and what vkd3d-proton said
(its output was off in all four runs).

What the driver offers on this card (`vulkaninfo` outside Proton, 2026-11-30,
driver 620.70.06): `VK_EXT_pageable_device_local_memory` and
`VK_EXT_memory_priority`, both with their feature on. The first lets a driver
move the card's memory out under pressure, by priority, and with it
vkd3d-proton does not try a card-only allocation that failed again in the PC's
memory (`libs/vkd3d/memory.c`). What the driver moved in the runs is not known.
It also offers `VK_EXT_device_fault`, `VK_KHR_device_fault` and
`VK_EXT_device_address_binding_report`, which vkd3d-proton's `fault` word reads
when a device is lost. A new process on the idle desktop is given a budget of
7.51 GiB of the card's 7.96.

### Under Wine, without a card (2026-11-30)

Wine 11.22 and Proton Experimental 11.0-20261123b. Test programs run without a
display, so no device is made.

- **An append is two steps.** Wine's `NtWriteFile` asks the file's size and
  then writes at that offset (`dlls/ntdll/unix/file.c`), where Windows moves to
  the end and writes as one. Eight threads appending crash records of 8 KiB
  wrote over each other, and `concurrent_crash_records_stay_together` failed 9
  runs in 10 under both. The crash reporter now holds a byte lock around each
  of its appends, under Wine only: 10 runs of 10 pass, and none of 10 with
  every thread locking a byte of its own. The run log's own writer is not
  covered.
- **`QueryThreadCycleTime` fails** with error 120 (not implemented), for the
  calling thread and for another. `GetThreadTimes` works and counts in ticks of
  10 ms, charged to whichever thread runs when the tick falls: a spinning
  thread read every millisecond moved 99 times in a second, by exactly 10 ms
  each. `VICTORY_FRAME_BOUND` and `VICTORY_TIMELINE` read it where the first
  call fails and say so in their lines: a thread's running time is then good
  to about 10 ms a second, not finer.
- **`perf` sees user space only** with `kernel.perf_event_paranoid` at 2, the
  setting here: time inside the kernel (`mprotect`, faults, the write watch's
  own call) is in no sample. Wine's Unix libraries resolve to names; the
  Windows side, the layer and the title among it, shows as module and offset.
- **The launcher reads the kernel's log while a run goes**, every 5 s, and says
  a stop sign at once. `--close-on-fault` and `--minutes N` ask the title's
  window to close through `wmctrl`, once, and end nothing by force. Tried
  without the title: Proton's Notepad under the name `victory.exe` with
  `--minutes 1` had its window asked after the minute and closed, and a window
  another program opened meanwhile was not asked. No stop sign has come in
  such a run yet.
- **Tests.** Every test program of the workspace under plain Wine without a
  display: 86 tests failed on `main` and 30 with this day's changes, none of
  them new. The 54 of `victory-shader` that panicked for want of a device now
  return early (617 pass), and the crash records' test passes. Left, and the
  same on `main`: 14 in `victory-gpu` (9 of them pass with DXC beside the test
  program), 8 in `victory-hle`, 3 in `xtask`, 2 in the `victory` program, and
  one each in `victory-game` and in the `pinned_mod` and `load_probe` programs.
  One more of `victory-hle`,
  `a_read_by_range_waits_only_for_a_remapping_that_meets_it`, failed in the run
  of `main` and not in the other. Clippy's 104 findings are the same before and
  after.

## Launcher checks, downloads and soak (2026-11-30)

Each of these was written and tested without the title and without a card;
what was and was not exercised is said with each. The options are listed in
the header of `scripts/play-proton.sh`, which is not repeated here.

**`--check`** runs the preflight a start runs, prints one line for each check
(what it looked at and what it makes of it) and then how many would warn and
how many would refuse a start. It starts nothing: no log folder, run record or
prefix is made, no sound device is loaded, no watcher is started, and Proton is
not run. It needs no `--game`, since the checks are of the PC; given one it
also looks at the title's folder, `victory.exe` and Proton, and a missing one
is a refusal. It ends with 2 where a start would have been refused. A start and
`--check` call the same function, so what a start warns of or refuses is said
in the same words and order. The checks are free memory, swap and zram
together, `vm.max_map_count`, `/dev/ntsync`, free disk where the prefix and
where the caches go, the kernel's age (the script ties 6.7 to the write
watch's tracking), the NVIDIA driver's age (before 615,
for Reflex), what other programs hold of the NVIDIA card's memory (below),
whether the kernel's log can be read, whether a sound server
answers, which of several makers' cards renders, and whether the card that
renders has a screen on it. The last two read `/sys/class/drm` and run no
program on the card. The new ones only warn, and the 8 GB figures in them are
guesses, as the script's comments say. The tests give `/proc`, `/sys` and
`/dev` as constructed folders (`PLAY_PROTON_ROOT`, for tests only). One run on
the development laptop, 2026-11-30 at 09:40, read the NVIDIA card's `HDMI-A-1` as
disconnected.

**The card's memory before a start (2026-12-02).** The preflight warns where
`nvidia-smi` gives 512 MB or more of the card in use and under 8,192 MB left,
and names the programs that hold it (`nvidia-smi pmon`, asked only then); the
run's record gets a line `card memory held at the start by ...` beside its
`card` line. Both figures are guesses from one card: the title filled the 8 GB
card in the six runs it was read in, the laptop's nineteen records have 41 to
194 MB in use at the start, and no run was made with more held. Not with
`--amd`. Tested with a stand-in `nvidia-smi`; on the laptop `--check` read the
real list (one program, 7 MB). No start has warned yet.

What that reading cannot see is what the driver takes for the title itself, and
a run's first budget line is not a measure of other programs either. Read from
the logs of fifteen starts on the laptop (2026-11-29 to 12-02, no further run):
`video memory as the system counts it, right before the swap chain is made`
gave a budget of 6,476 to 6,625 MB with 186 MB in use in six starts (runs 6, 7
and 11, both starts of run 10, the third start from Steam) and 7,447 to 7,588
MB with 58 to 122 MB in use in the nine others. The six had made 691 to 739
host compute pipelines before that line, the nine 0 to 332; no log of the six
has a later `the system changed the budget` line, and eight of the nine have
one to five, down to 4,703 to 6,561 MB at the least (the ninth is run 8, asked
to close 14 s after the title came up). In the second start from Steam the
system changed the budget 19 s after the swap chain was made (7,509 to 6,589
MB, then twice more down and twice up), each time within 7 ms of a host compute
pipeline; all 17 programs whose pipelines were made in the 60 ms before those
changes had theirs made before the swap chain in the third start, whose log has
no such change. That is the step of about 1 GB of "What the logs and the
driver's source say" above, taken before the first line or after it. The
launcher's own reading before the six starts was 41 to 193 MB in use, and
before seven of the nine 45 to 194 MB (the first two have no record). So two
starts' first lines can differ by 0.9 GB with nothing else on the card: another
program's share is in the record's `card` line, and the driver's step in the
log's `the system changed the budget` lines.

**`--amd`** is the counterpart of `LaunchAMD.bat`, for a PC whose card is an
AMD or Intel one: `--dlss off`, and no Ray Reconstruction, NVIDIA frame
generation, Reflex or ray tracing on the RTX cores. What asks for one of those
is refused at the start with a sentence. AMD FSR 4 frame generation (2x,
Series X profile only) is on where AMD's loader, generator and upscaler files
are found in one folder where `victory.exe` looks; without them the start goes
on without it and says so. The NVIDIA rows of F1's saved choices (DLSS mode,
Ray Reconstruction, frame generation and its type, Reflex, the RTX cores) are
taken out of the settings file before a start, because a DLSS row left in
would turn DLSS back on over `--dlss off`; every other line is left byte for
byte, and `--dry-run` says what would go. `nvidia-smi` is not asked, and the
card that renders without `--card` is the one AMD or Intel card beside another
maker's. The kernel's log is still read for NVIDIA's stop signs and
out-of-memory kills only. The
tests read `LaunchAMD.bat` as they read `PLAY.cmd` and hold the two argument
lists against each other for twelve sets of answers. It has never been tried on
an AMD or Intel card.

**Downloads without PowerShell.** `scripts/get-dxc.sh` and
`scripts/get-amd-fsr.sh` are written after their `.ps1` files: the same
versions and the same SHA-256 of the package and of each file, with Microsoft's
and AMD's signatures not checked on Linux, only the hashes of the signed files.
`scripts/get-nvidia-dlss.sh --ray-reconstruction` takes Ray Reconstruction's
two files (`sl.dlss_d.dll`, `nvngx_dlssd.dll`) from the same archive as the
eight; without the option the eight files and the output are as before. NVIDIA's
`get-nvidia-sdks.ps1` pins no hash (on Windows it checks NVIDIA's signature), so
none is invented: the script prints the hashes of the two files it took. Each
script keeps a file only if it matches, puts the files in place after all were
checked, refuses an archive with a member path that is absolute or has `..`,
and leaves the destination as it was on a failure. `VICTORY_FETCH_MIRROR` names
a folder or a `file://` or `https://` address to ask in place of the makers, for
the tests and for mirrors.

`play-proton.sh --fetch` plans each need where the start looks at it and calls
a script only for a need whose files are missing (all of one need's files there:
not called, and it says what it found). Where Ray Reconstruction is on and
either of its files is missing, one call gets both. AMD's upscaler file is in
no script: the launcher says which folder it belongs in, and the start goes on
without FSR 4 frame generation. DXC goes into the launcher's cache folder,
`dxc` under `$XDG_CACHE_HOME/victory-proton` (`~/.cache/victory-proton` where
that is unset), not beside `victory.exe`: the launcher only reads the title's
folder, `victory.exe` may lie in it, the download can be made again, and one copy
serves every prefix. The start passes `VICTORY_DXC` with that folder, on later
starts without `--fetch` too. DXC beside `victory.exe`, `--dxc` and a `--set
VICTORY_DXC=...` win, and nothing is fetched then. `VICTORY_FETCH_MIRROR` is
the one `VICTORY_` variable of the shell that is not cleared: it is read only
with `--fetch`, handed to the scripts alone and never to the title. `--dry-run
--fetch` says which scripts would be called and calls none, and `--check` with
`--fetch` is refused.

What was exercised: the tests run the real scripts as copies, with a local
folder as every maker's server and a stand-in `curl` that fails on any other
address, over bytes the tests make up, so no network and no vendor bytes. Only
`get-dxc.sh` was run for real, against Microsoft's package on 2026-11-30: the
two files were byte for byte the ones the runs above used. NVIDIA's and AMD's
addresses were only asked for their headers. The sizes in the launcher's header
(about 260 MB of NVIDIA's archive, 70 MB kept and 116 MB with Ray
Reconstruction, 30 MB of AMD's, 46 MB of DXC) are the scripts' own statements,
not measured here. No run of `--fetch` through the launcher against a maker's
server is on record.

**The soak.** `scripts/soak-proton.sh [--pause S] [--table FILE] <runs> <minutes>
[launcher options]` is the series the plan's Phase 3 asks for, made a script. Each
run is the launcher with the caller's options as typed, `--close-on-fault`,
`--minutes <minutes>` and `VICTORY_AUTOPILOT=1`, so a run ends from its own
window, at the first stop sign or after the minutes. A rest of 120 s separates
the runs by default, a guess said to be one. The series stops at the first stop
sign (the launcher's status 3, or signs in the run's record) and at any other
non-zero status, says which, and never starts a run after a failed one; a run
that ends 0 and leaves no record to read stops it too. It never ends a run: no
kill, no signal, no timeout; the launcher starts in the script's background,
where Ctrl+C does not reach it, and Ctrl+C or a closed terminal on the script
ends the series after the run that is going. After each run it reads the files of
the launcher's log folder newer than a mark made before the run and prints one
row: minutes, lines that count, median and least frames a second (by
`summarize-frame-log.py`'s own code), the slowest line, the least RAM free the
record has (today the one figure of the start; the launcher does not sample it
during a run) and the stop signs. The rows are printed at the end and appended,
with the date, the commit and the options (the title's folder and the home
folder taken out), to a table file, so series can be laid side by side. Two
series in one prefix would share the log folder and are not supported. Its 28
tests start nothing real: a stand-in launcher writes a log folder from lines the
tests make and ends with the status the test chooses. It has not been run with
the real launcher and the title.

**`VICTORY_MEMORY_LINES=1`** (off unless exactly 1, read once) adds one line
beside `memory now`, once a second at most, on the thread that prints that line
(the `victory-sweep` thread with `VICTORY_SWEEP_ASYNC=1`, else the thread that
submits, at a present). It exists because 2.0 to 2.5 GB of the layer's own use
of the card was in no line of a normal build (see the section above). The line
says, each figure with what it is: host textures the title does not fill
(render targets and what the host writes) alive, with their MB and the MB of
aliased pages beside them; the texture blocks, their MB, the MB textures hold of
them and the MB no texture holds (free, or resting after a texture was let go);
the card sides of copies of title buffers and the hashes kept for them; and the
scratch buffers host lists hold and the pool keeps, as counts and MB. Four of
the figures read counters every build keeps already. Two are new and kept only
with the switch on, each by one atomic add where a thing is made and one where it
is let go: the texture blocks and the scratch buffers. Nothing takes a lock or
walks a list, and with the switch unset no counter is touched and no line is
printed. Left out, and said in the module's comment: how much of the blocks is
free by itself (it needs the pools' locks, which the frames take), the
descriptor heaps, the swap chain's buffers and the passes' own buffers. There is
no entry for it in the F1 menu. It has not run in the title: the tests use
constructed figures, run under Wine without a display, and the places
that count the scratch buffers were checked by reading. No figure from it is in this document.

## Probing the NVIDIA module's mappings (2026-11-30)

The plan for a recording run of the title is to record, with nothing else
changed, the map and unmap requests the user-space driver sends to the kernel
module, to see what comes before the two faults above. The recording tools and
their notes stay outside the repository. **A recording run of the title has not
been made.** What was learned from the tooling and a trial without the title:

- **The kernel refuses kprobe events on the module's core functions.** The first
  design put probes on the functions that map and unmap ranges (those named in
  the kernel lines above). The kernel answered `Could not probe notrace
  function`: with `CONFIG_KPROBE_EVENTS_ON_NOTRACE` unset (the config of kernel
  7.3.4 here says so) a kprobe event is taken only on a function with a place
  for ftrace, and the module's core, everything built from NVIDIA's `src/nvidia`,
  has none (read in the module's machine code on disk: those functions start
  without the `__fentry__` call). The module's entry function, `nvidia_unlocked_ioctl`,
  built by the kernel's own build, has one. perf's and BPF's kprobes were said to go
  through the same check; that was not tried.
- **The probes therefore sit at `nvidia_unlocked_ioctl`**, filtered in the kernel
  to the two commands (0x57, map memory in the card's address space, and 0x58, the
  unmap) and to the form that carries them in a transfer block (211). The
  parameter block is fetched from user memory at entry and the status read at
  return; only these two commands are kept. The cost of being hit by every ioctl of the driver was
  estimated at a few microseconds a call and not measured; a run with it can
  move the scene change against the card's ceiling, and a clean run says little.
  What is lost against probing the inner functions: ranges the module widens by
  page size are no longer seen, only worked out.
- **A trial with one `vulkaninfo`, no title, on 2026-11-30 at 09:36:** the kernel
  took the user-memory fetches, the return events and the filters (the probe's
  full mode); 543 records, none lost, 142 maps and 128 unmaps, all in the plain
  form (the transfer form was not used by it, and whether the title uses it is
  open); the analysis's own sanity check clean; no line of the card in the
  kernel's log.
- **The driver unmaps a range with a size where nothing is mapped, and then maps
  into the same object at that address.** 3 of the 142 maps, the ones with the
  flag that takes the page kind from the memory, were each preceded, 7 us
  earlier and on the same thread, by an unmap of the 64 KiB range at the address
  the map then returned. Every other unmap, 125, has size 0 (the whole mapping)
  and finds its mapping. The kernel answers the sized unmap with success and
  prints nothing: the resource server's loop over the mappings that overlap the
  range does not run, and the status stays OK (`rs_server.c`, read at 620.70.06).
  It never reaches the tree and cannot be the cause of an assertion there. The
  analysis counts it apart, so that an unmap which fits no map (one of the
  explanations for the faults) is not read into it. That it is the driver
  clearing a range it reserved when the object was made is an inference from a
  comment in the source, not seen. If two threads ever did the pair for one
  range, the second map would meet the first's mapping; in this trace each
  object is used by one thread, and whether the title's load does otherwise is
  what a recording is for.
- **The memory handle of an unmap is not read.** All 128 unmaps carry handle 0;
  the kernel takes the handle stored with the mapping, so the unmap record cannot
  say which memory is let go and only its map's record can.

What a recording must show before it is claimed to show anything: whether the
user-space driver's calls before the first kernel line include an unmap that
overlaps a mapping in part, or two threads working on one range. It needs the
user's word, the monitor on the NVIDIA card's port, and a card with no kernel
line of its own since the boot.

## Test programs under Wine, a copy of the runner, the warm's logs (2026-11-30, evening)

The fourth wave of the Linux work. Nothing in it started the title or touched a
graphics card, and none of it ran on Windows. Each change was made on its own
branch and checked by itself, then the five branches were merged into one test
tree (which was not pushed) and the checks were run again on that. What was
shown, and what was not, is said with each. The test programs here are the
Windows build's own, cross-compiled and run under Wine 11.22 on the
development laptop without a display, as in the sections above.

**The Linux job keeps every program's output.** In `.github/workflows/ci.yml`,
the job that runs the test programs under Wine showed a program that ended
without a result line only by the last 300 lines of its output. Wine's debugger
writes the fault line first and its lists of modules and threads after it, so on
the long output of the job's sixth run the fault line was above what was shown,
and the outputs were not kept. Three things changed, all in that job:

- Each program's whole output is kept as a workflow artifact
  (`linux-test-programs-output`, 30 days), together with the result list, the
  failed names, the list of programs and the build's output. The files are named
  `run-<n>-<program>.txt`. The upload runs after a failed or timed-out step too,
  continues on error (an upload that fails must not turn a job red whose checks
  passed) and takes no new permission. The action is `upload-artifact@v7`.
- For a program with no result line of its own, the step now also prints every
  line with `page fault`, `panicked at` or `Unhandled exception`, each with its
  number and the 20 lines after it, before the end of the output, which stays as
  the fallback. A program that finished gets nothing extra.
- The two gstreamer packages below.

What showed it: `actionlint` 1.7.12 reports the same six findings in the file as
before the change. The step's shell was run here on constructed outputs, not on
a runner: a fault line 2,100 lines above the end is shown; with the search out,
or with its words broken, it is not; and an output with NUL bytes in it still
shows its fault line, where the same step with `grep`'s `-a` taken out says "no
line". **No runner has run any of these changes**: the artifact, the search's
output in the log and the installed packages are untried there, and the
action's major is the one its own documentation names, not one tried.

**A copy of the runner, in a container.** What a runner's Wine does with a test
could not be seen from the laptop, whose Wine is newer and has a sound card and
a display. A `Containerfile` and a script `runner.sh <program> [filter]`, kept
outside the repository, make a copy; the lines that matter are these:

```
FROM docker.io/library/ubuntu:26.04
RUN apt-get update && apt-get install -y --no-install-recommends wine wine64 libasound2t64 ca-certificates
ENV WINEARCH=win64 WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml="
```

and the script runs, with rootless `podman`, `podman run --rm
--network=none --read-only`, the worktree and the target folder mounted
read-only at their own host paths (so the program's built-in source paths
exist, as on the runner), no `--device`, no display variables, a Wine prefix
made inside the container and thrown away with it, then
`wine <program> < /dev/null` as the workflow's step does it. It copies the
runner's Ubuntu release (26.04), its archive's Wine 10.0 and the packages the
workflow installs, without recommends, without the 32-bit architecture.
`libasound2t64` is not in the workflow's list: the runner's image already has it
(its log showed Wine's ALSA driver loaded). **It does not copy** the runner's
image beyond that, the runner's kernel or processor (a container runs on the
host's), the build (the programs are built outside and only run in it), or
anything about a display or a card, which the runner has none of either. That
the container behaves like the runner is shown only by one program and one test
below that died there as they did on the runner; nothing else was compared.

It showed two things the laptop could not:

- **Wine 10.0 without a sound card faults in `CreateSourceVoice` on an XMA2
  format.** The test `xma2_voices_play_through_the_host` in `victory-hle` made
  the host's mastering voice, which succeeds with no sound device (Wine opens
  the device later), so the test's own check for a device never fired. Wine then
  read address `0xdc` inside `xaudio2_9` and the whole program ended there, with
  no result line, as it did on the runner. In the container a build without the
  fix died the same way every time it was tried (the whole program once, the
  test alone six times). The test now asks the layer's own
  `has_playback_device()` first and returns early on `Some(false)`; every
  assertion stays for a PC with a device. In the container that test alone says
  "skipping" and passes, and the whole fixed program reaches its result line
  (462 passed, 9 failed, no page fault). On the laptop the test still runs and
  still fails at the assertion that the host takes the XMA2 format (Wine 11.22
  takes it); that was not looked into, and under `--nocapture` the process then
  hangs in Wine's debugger at its end, also not looked into.
- **The media test needs gstreamer's plugins.** `readers_open_files_on_virtual_drives`
  failed on the runner alone, with `0xc00d36bb`: the runner's Wine has no
  gstreamer "base" and "good" plugins (installed without recommends), so there
  is no reader for a WAV file. In the container the
  test fails without `gstreamer1.0-plugins-base` and `gstreamer1.0-plugins-good`
  and passes with them. Both packages are now in the workflow's install line,
  and the comment above it, which said Ubuntu 24.04 and Wine 9.0 and that it had
  never been run, says 26.04 and 10.0. Not run on a runner.

Seen besides, under plain Wine with no display: Mesa prints `MESA-EGL: pci id`
lines for the cards' DRM nodes, which Wine 11.22 probes at its start. There was
no line of the card in the kernel's log from any of these runs.

**Three faults of `victory-hle`'s test program, and their causes.** Each fix is
in a test, and none changes the layer's own code.

1. *The XMA2 voice test* (above): a missing check for a device, and a crash in
   Wine's own library.
2. *`xasync`'s test of a callback that terminates its queue.* The callback
   signals completion and then, on its own thread, pushes its second event
   ("returned"); the test's thread could read the list in between and see one.
   The test now waits until there are two events (two lines in the test's body).
   Shown: with a 50 ms sleep put before the second push, the unchanged test fails
   and the waiting one passes; the committed test passed 40 runs of 40 and then
   10 of 10 again; the whole program twice with this test `ok`. The control:
   with the second push taken out, the new line fails after 5.6 s with "the
   callback never returned" and does not hang. **Not shown:** the old failure
   by chance. It had been seen only under load, these runs were on an idle PC,
   and how often it failed is not known from them.
3. *`audio::tests::heap_reuses_freed_addresses`, once in about 15.* The test
   `heap_state_counts_each_heap` was the one test that takes from the global
   audio heap without holding `CONTEXT_TESTS` (`heap_alloc` has two callers, and
   no other unlocked test reaches either: read in the file by the review). Its
   100 bytes could land in the range the other test had just freed; the third
   allocation was then aligned past them and the freed range was no longer free
   whole. The fix is one line, the test taking the lock. Shown: the
   order forced by a patch fails every time before the fix and cannot happen
   after; a stress of 20,000 rounds had 894 bad rounds before and 0 after; 60
   whole-program runs of the unchanged program showed none by chance. The three
   heap tests together, in two series of 200 and of 150 runs for each program:
   the unchanged program failed once in 350 (an assertion in `audio.rs`), the
   fixed one never in 350. One failure in 350 is a thin count and is said to be
   one; the forced order is the evidence.

How many tests of this program fail under Wine here is not fixed: 7 to 10 in a
run on the laptop, seven in every run, and
`xmem::tests::a_read_by_range_waits_only_for_a_remapping_that_meets_it` in 18 of
30 runs. The 8 that "Under Wine, without a card" gives for `victory-hle` is one
run's count.

**Under Wine, with `VICTORY_WARM_CHILD_LOGS=1`, the processes of the warm have a
log file each.** The warm (`victory warm`, and the precompile that calls it)
starts child processes, and each inherits `VICTORY_LOG_FILE` and appends to the
parent's log. Wine's append is two steps (see "Under Wine, without a card"), so
children appending at once write over each other. That is still so by default:
the change is behind a switch that is off unless it is exactly `1`, and without
it nothing differs from before, under Wine too. The launcher does not set it.
With the switch, and only under Wine (`on_wine()`; on Windows an append is one
step and the switch does nothing), each child is given
`warm-<the parent log's name>-<slot>.log` beside the parent's log. A slot is the
lowest free number and is held until the child's process has ended (both places
that start one wait for it before they return), so a file has one writer at a
time and there are as many files as children at once; a later child appends to
the file of an earlier one. The parent's log says where, in one line, the first
time. Files whose parent log `play` has since pruned are removed then (only
names of exactly that shape). The names do not begin with the logs' own prefix,
so `play`'s keeping of the newest thirty logs and the soak's search by that
prefix pass them by. Nothing in the log's writer changed. The switch reaches a
precompile as `--set VICTORY_WARM_CHILD_LOGS=1`; `docs/architecture.md` has it
beside the warm's other switches.

Shown: eight processes writing 150 long lines each through the layer's own
writer, in a new test (`children_with_a_log_each_write_whole_lines`): every line
whole with a file each; with one file for all, 143 to 147 of 150 lines a child
survived in 20 of 20 runs. The control: with every child handed slot 0, three
tests fail (8,296 torn lines or short files). The switch, each case in a process
of its own because it is read once: with `1` under Wine the files, the slots and
the one line; unset, and set to `0`, no file, no slot, the parent's log
untouched and a file left in the folder still there. Two controls: with the
switch's check taken out the unset case fails, and with any value taken for on
the `0` case fails. The warm's tests passed in three runs of the committed
program. Other tests cover the name, the slots, a run without a log file, and
the one line and the tidying. **Not covered by a test:** the two lines that pass
the file to a real child (no test starts one), and Windows, whose branch of the
tests was not run there. **No real warm was run**, so the files have not been
seen beside a run's log. Not this: `warm-giants-begun.txt`, where up to four
threads of one process append, is another race and is left.

**Making the pipelines ahead: what reading the code found.** Nothing was
started; the launcher's `--dry-run` was run for each of the two steps of the
recipe and each run again, with the same output byte for byte, and the helper
scripts that watch a run and read its result were run with none going.
Everything below is read from the code or computed from it, not seen in a run. A
recipe (outside the repository) is ready for a session on the card, which needs
the user's word and runs one program at a time.

- **One child is `--tool warm --used --jobs 1 --limit 1`.** The chunks of a
  process are `ceil(left / (2 x jobs))` pipelines at most 40, so a limit of 40,
  as an earlier note had it, makes six children in turn (20, 10, 5, 3, 1, 1),
  not one. With one child there are two processes and two devices at most, and
  each ends by itself.
- **`--tool` drops every `--set`.** The launcher builds the program's line from
  the words after `--tool` alone, so a `VICTORY_WARM_JOBS=1` given with it never
  arrives. Its marks also differ from a start's (a switch that the marks
  hash is unset), so a full precompile does not count what it made as done.
- **A shell's `export VICTORY_WARM_JOBS=1` does not work either.** The launcher
  clears every `VICTORY_*` variable of the shell at a real start. A dry run ends
  before that point, so it would look as if the export had taken. Only
  `--set` does, with `--precompile`.
- **The count of children at one job.** A precompile cannot be bounded to one
  chunk and cannot be stopped from the launcher. By the lists in the prefix of
  the laptop's runs, it asks for about 2,540 to 5,300 pipelines, which at one job is 68 to
  137 children in turn, each making a device and ending by `exit(0)`.
- **Not settled:** the card's memory per parent and child, the children's
  process name under Wine, how long it takes, and how many processes the
  default makes under Wine.

**The merged tree's check** (the five branches, a test tree, not pushed; each
branch touched files none of the others touched, no conflict). Nineteen test
programs build. Under Wine without a display 31 tests fail, the same 31 by name
as in the last tree merged before the wave (the 30 of "Under Wine, without a
card" are an earlier count): 14 in `victory-gpu`, 9 in `victory-hle`, 3 in
`xtask`, 2 in the `victory` program, and one each in `victory-game` and in the
`pinned_mod` and `load_probe` programs. The launcher's Python suite ran 232
tests, all passing; the asset policy passed (507 files); clippy has 104
findings on `main` and 104 in the merged tree, the same list; no new line of the
card in the kernel's log. The names being the same means the wave fixed none of
the failures that remain on the laptop: its test fixes are of a fault that shows
on a runner and of tests that failed by chance.

**Not run:** the workflow's changes on any runner; a real warm or precompile,
and so the child's log files beside a real log; anything on a graphics card;
anything on Windows, where the warm's new code answers none by its own check
(a test of that is written for Windows and was not run there); the warm's
switch in a real run.

## Wave 5: a hazard in Wine's placeholders, a first runner's run (2026-11-30, night)

The fifth wave of the Linux work. Nothing in it started the title, touched a
graphics card or ran on Windows. Its aim was to end or
explain the 31 tests that fail under Wine, so that the Linux job's test step
could one day be a check that is held to. Each item was made on its own branch
and checked by itself, then seven of the branches were merged into one
test tree and the job's step was run again on that. This section is written as
of that merged tree. The test programs are the Windows build's own,
cross-compiled and run under Wine 11.22 on the development laptop without a
display, as in the sections above; where Proton is named, it is Proton
Experimental 11.0-20261123b. What was shown, and what was not, is said with
each.

### A hazard in Wine and Proton: a placeholder replaced by a committed view

Where a placeholder is replaced by a view of a section that is committed whole
(`MapViewOfFile3` with `MEM_REPLACE_PLACEHOLDER`), Wine's ntdll does it in two
system calls. First `mprotect` gives the placeholder's own anonymous memory the
view's protection (read-write); then `mmap` puts the file over it. Between the
two the address is neither a placeholder nor the view: it is private,
zero-filled memory that can be read and written **without a fault**. A thread
that touches it reads zeros, and what it writes is thrown away when the file
arrives. On Windows the address is a placeholder, where every access faults,
until it is the view: there is no third state. Wine's own questions
(`VirtualQuery`) never see the state in between, since both calls are made
under its `virtual_mutex`; another thread's plain access does. This is Wine's
fault, not a fault of the layer's books and not of the test that found it. It
is real for the layer under Proton, because the same lines are in Wine 10.0 and
11.22, in master, and in the trees of Valve's `experimental_11.0` and
`proton_11.0` (all read in source: `virtual.c`, `map_view`, `set_vprot` and
`map_file_into_view`; the last two are the same text in 11.22 and Valve's tree,
diffed).

**Why the layer meets it.** `unmap` in `xmem.rs` (about line 2934) cannot give
back part of a view. It unmaps the whole view and maps what stays again, and it
counts on the pages the title never gave up being away for that moment, which
to a title thread is a fault that the layer's handler waits out (the check is
`came_back` in `watch.rs`, about 3860). Under Wine the moment ends with the
open window. The layer makes its sections `SEC_COMMIT` only under Wine
(`xmem.rs`, about 895); on Windows it makes them `SEC_RESERVE`. With
`SEC_RESERVE` the view is not committed, its first step gives no access, and
the window does not open (by the source, and shown below). The test
`a_title_thread_goes_on_using_the_rest_of_a_view` fails every time and not one
run in ten because the fault handler makes a title thread's write again once,
unasked (`again`, `watch.rs` about 1814 and 4417), and under Wine that retry
lands in the window often.

**What a title would see under Proton**, from the source and the small
programs and not from a run of a title: a page that it keeps, in a view the
layer unmaps to give back or exchange another part of, faults for about 20 us
and is waited out as on Windows. Then, for 1 to 4 us (spans of 0.07 to 0.44 ms
were seen in a small program on a loaded laptop), the whole rest of the view
reads as zeros and takes writes that vanish. Then it shows the section again,
with what was written before the unmap and nothing written in the window. No
error and no line. A thread gets into the window by a write that faulted and
was sent back unasked, by an access that simply falls there (one for every six
or seven that fall into the fault, in a small program), or by coming back from
the handler's wait just as the next change's window is open. The layer's own
reads under the mapping lock (`title_memory_reading`, the default for
refreshes) are kept out for the whole change. Its copies that go without the
lock and count on a fault are not: `host.rs` (about 14733 and 14961),
`land.rs`, `shadow.rs` and `texture.rs` (about 2712) can copy zeros in, or
write nowhere, where the range is one being mapped again. Whether the
kernel-call forms among them are safe under Wine was not looked at.

**How it was shown**, in order:

- *A small program of our own bytes, without the layer* (a C program of 79
  lines, plain Windows calls, outside the repository). It unmaps a view to a
  placeholder and maps it again 20,000 times while a second thread reads a
  constant in it; a vectored handler makes a faulted read again, so every read
  that returns must be the constant. Under Wine 11.22, three runs: 10.9, 11.3
  and 12.9 million reads of 238 to 269 million were not the constant, and every
  one of them was zero. A longer program, with a thread that counts and writes:
  in 3 runs of 20,000 rounds a zero was read in 5,999 to 7,053 spans, the
  counter read zero 2,687 to 3,062 times and lost 1,233 to 1,373 writes; with
  the section reserved and a commit after each map, none in 3 x 20,000. A
  handler that asks `VirtualQuery` before it retries cuts it to 1 or 2 spans
  and 0 or 1 lost writes in 20,000 rounds, and not to nothing.
- *A shim under Wine's unix side as a causal control* (`LD_PRELOAD`, a
  measuring tool and not for a run of the title). It sees the three calls of a
  replacement and times them. In the test, six runs: the address is away for
  20 to 24 us on average (8 to 64), then open, from the `mprotect` called to
  the `mmap` returned, for 2.1 to 2.7 us on average (1 to 4 mostly). The same
  shim leaving out that one `mprotect` and nothing else: the unchanged test
  passes 100 of 100 (about 1,200 replacements a run, none made late) and the
  small programs have no wrong read and no lost write. With the shim only
  logging, the test fails 6 of 6.
- *The test under Proton Experimental*, this one test by its exact name, 12
  starts: failed 6 of 6, the same assertion, 90 to 264 writes back; passed 6 of
  6 with `VICTORY_FAULT_ASK=1` set in the command line (no unasked retry). There
  was no line of the card in the kernel's log after it.
- *The runner's copy* (Wine 10.0): the test failed 3 of 3 as it is and passed 3
  of 3 with the switch; the longer small program failed 3 of 3 and, with the
  section reserved, passed 3 of 3.
- *The main session's own run of the small program*, in a prefix of its own,
  twice: 14.3 and 13.7 million of about 300 million reads not the constant, all
  zero. The longer program with writes failed (writes lost); the same with
  `SEC_RESERVE` was ok (61.9 million writes, none lost, a zero never read). The
  program was read: a read that faults is made again, so every read that
  returns must be the constant.

**The window measured.** 2.1 to 2.7 us open after 20 to 24 us away, in the test
under Wine 11.22 on the laptop, which was building other things at the time
(load 4 to 10). The copy's Wine 10.0 fails the test and the small program the
same way; its window was not timed.

**What is not shown.** No connection to the graphics card's faults is shown,
and none is claimed. The counts that exist in the four runs' logs are an
access of a title thread that waited for a change of mapping (in none of the
four runs) and a read in place retried after a change (12, 0, 0, 0), against
385,566 to 549,128 changes of mapping in a run (from the long-frame lines,
summed, which cover long frames only). They are zero in the two runs that
faulted, so they give no support to a connection. They cannot rule one out
either: a meeting with the window leaves no count, and nothing says how many
changes cut a view. One silent meeting for every six or seven faults, the small
program's rate, applied to the 12 retried reads of the first run would be about
two meetings there and none in the other three; that is computed and not
seen. Also not shown: anything on Windows (that the test passes there is
upstream's CI, not seen here); anything
under Proton but that one test (the small programs and the shim were not run
there); vanilla Wine (11.22 here is Staging) and master (read only); the
`SEC_RESERVE` form in the layer; why two of the first ten runs with
`VICTORY_FAULT_ASK=1` took 1.6 and 2.5 s; and how the 22 failures of 200 with
the switch got in (reasoned, not traced in the kernel: it is not a cure).

**What could be done, none of it done.** Each needs the user's word.

1. A report for Wine's people with the small program. The direction, tried
   from outside by the shim on 132,000 replacements in the test and 140,000 in
   the small programs: for a file mapping, set the page protections in Wine's
   table without the `mprotect` and let the `mmap` give the access. Two web
   searches found Wine bugs on the same call about commit charge and about
   alignment and nothing on this; Bugzilla was not searched by hand.
2. In the layer, behind a switch that is off: sections under Wine as on
   Windows (reserved, each view committed). The window is gone in the small
   program on 10.0 and 11.22, and by the source in Valve's tree. Not tried in
   the layer or under Proton. Its cost is to be measured first, since Wine asks
   its server at every commit and every `VirtualQuery` of such a view. Also no
   unasked retry of a write while a change of mapping is under way, which ends
   the every-time case of the test on any host and not the window.
3. Two counts in the layer to see meetings in a run: views cut (`unmap` where
   parts stay, beside its call of `title_memory_splitting`) and write faults
   sent back unasked while a change is under way. Today one can tell only by the
   neighbours above.

The test stays as it is, on the list of known failures, with this cause: it is
the one check that shows the hazard and it will pass when the window is gone. It
was given no early return. `VICTORY_FAULT_ASK=1` and the shim are not cures.

### A finding about the layer: two network calls the host lacks

`WSAConnectByList` and `GetAddrInfoExA` are in no `ws2_32.dll` of Wine or
Proton. The layer exports both (`net.rs`, about 882 and 891) and binds the
host's function through the macro `host!` (`files.rs`, lines 27 to 38), which
panics where the host lacks the function, inside a function that cannot unwind:
the process aborts. A probe in a test printed the panic for `WSAConnectByList`
(the host lacks that function, exit code 9); `GetAddrInfoExA` is read from the
code and was not run. Both are reached only with a loopback or null list, or a
name that is `localhost`, a literal or null; anything else the layer refuses
first, honestly. **The sweep:** of the 100 host functions bound through that
macro, in 8 libraries, a Proton prefix's own files lack exactly these two. That
sweep is by the names in the files and not by a run. Not known: whether the
title calls either. **It is not changed**: the project's rule asks for an
honest failure and a log line there, which is a change to the layer and waits
for the user, with or without a switch.

Understood besides, while the five network tests were looked at: the -9 after
`WSAConnectByNameW` is glibc's `EAI_ADDRFAMILY` handed through by Wine (an IPv4
literal looked up for an IPv6 socket; on an IPv4 socket it connects); and
`CreateWindowExW` returns null because Wine has no display driver here (last
error 0 on 11.22, 1400 on 10.0), not because of a window station or anything of
ours. Lesser, also not changed: `WerRegisterFile`'s "not implemented" is passed
on honestly with no log line, and where the host makes no window the title
reads a stale last error (203 was seen), not the host's.

### The Linux job's first real run, and where the container copy differs

Run 46590004754 of the job, on `main` after the fourth wave, is the first run of
that wave's changes on a real runner, and it holds what the copy could only
suggest. The job is green; the artifact step works; `victory-hle`'s program
reaches its result line (463 passed, 8 failed) where before it ended without
one; the media test passes with the two gstreamer packages; the XMA2 test
skips. The runner's own list of failing tests is 31 names. The artifact was
read only. The container copy differs from the runner in two names, and the
laptop differs from the runner in two:

- The font test fails on the runner and passes in the copy. In the copy the
  only font has the signs the test asks for (see the font below).
- `cache_paths` fails in the copy alone: its folder has letters outside ASCII
  and the copy has no UTF-8 locale (on the laptop the test fails the same way
  with `LC_ALL=C` and passes with a UTF-8 locale).
- `clzero` fails on the runner alone; it skips in the copy and passes on the
  laptop (see below).
- The XMA2 voice test fails on the laptop alone; it skips on the runner.

So the copy is a close picture of the runner and not the same: it differs in
two names of 31, and it has one font and no UTF-8 locale. A result in the copy
is a reason to expect the runner's, not a substitute.

### Tests: what the wave did to the 31

Every change below is in a test; none is in the layer's code. The rule they
follow: **a test that cannot run says so and returns.** It prints one line that
begins exactly `skipping: ` and then what is missing, once, and keeps every
assertion for where it can run. It decides by what is missing (the device, the
tool, the call's answer) and asks whether it is Wine only where the test is
about a fact of Windows itself. **A skip proves nothing**: a skipped test passes
and checked nothing, or less than it is for. On Windows the same tests fail as
before where the review kept that, which is said below for each.

- *A device (four tests in `victory-gpu`).* Three now print `skipping: no D3D12
  device` and pass; the program went from 1,709 passed and 14 failed to 1,712
  and 11. The fourth (`raw_view_clamp_bounds_srv_and_uav_on_hardware_and_warp`)
  still fails at its shader compile until DXC is beside the program (below):
  with it, that test compiles, prints the line and passes. The review took out
  a `return` at the end of the ambient test, which clippy calls needless.
- *A tool (five tests: `victory-loader`'s `load_probe`, the policy and
  PowerShell tests of `xtask`, a menu test of `victory-gpu`).* Each asks its
  tool first and skips by the answer: `git --version` must say "git version";
  PowerShell must answer a question of its own; the cargo baked into
  `load_probe` must start and name a Windows host. All five skip here and in the
  copy; the menu test takes a moment where it took 30 s. With stand-in tools
  that answer, no test skips and every assertion runs; a stray file fails the
  policy test; a PowerShell that answers the probe and parses wrongly fails the
  checker test. A sixth test, `ps1_checker_accepts_distinct_hash_keys`, passed
  on the stub without checking anything and now skips too. The review made the
  probe take any count from the parser as an answer, so that three tests do not
  skip in silence on a Windows that counts otherwise. Not run: a real `git.exe`,
  a real PowerShell, and `load_probe`'s own run, which needs a cargo of Windows
  (it would need its fixture built ahead for the Windows target and handed to
  the test).
- *A fact of Windows (five tests, in four files).*
  `windows_is_not_wine` is now `on_wine_agrees_with_the_systems_own_ntdll`:
  `on_wine()` must equal whether System32's `ntdll.dll` carries Wine's mark in
  its first bytes, a sign that does not ask `wine_get_version`. It runs on both
  hosts. The mark is in `ntdll.dll` of a plain Wine prefix and of two Proton
  prefixes (looked at), so it should hold under Proton. The d3d12 version test
  skips one assertion where System32's `d3d12.dll` is Wine's own (it has no
  resource section: looked at) and runs the rest; **under Proton that file is
  not Wine's**, so the assertion runs there against Proton's file, which nobody
  has run. The link-limit test skips where one more link succeeds, asked of the
  volume itself; any other error fails. Neither Wine here has a volume with the
  limit, so its later assertions have never run in this environment. `clzero`
  skips where its two pages are within reach (the copy); it runs and passes on
  the laptop. A hint address for the second page would make it run on the runner
  too. The XMA2 test is under the lesser findings below. `victory`'s program is
  now 158 passed and 0 failed here, `victory-loader`'s 79 and 0.
- *A call the host lacks (five tests in `victory-hle`: `files.rs`, `net.rs`,
  `lifecycle.rs`).* Each asks the host first and skips by its answer; all five
  skip here and in the copy; the program is 468 passed and 3 failed in the
  tree of that item alone. With each skip turned back, all five fail as before.
  The review: the check that every override names a real export passes a
  missing name over under Wine only; on Windows a missing name is a mistake in
  ours and fails as before. Not run: a host that has the calls (a display,
  Windows).
- *The font and the junction (two tests: `prompts/font.rs` in `victory-game`
  and `pinned_mod`).* Neither Wine has "Segoe UI" or "Segoe UI Symbol"; the face
  given instead lacks the signs of Enter and Backspace on the laptop (Liberation
  Sans as "Arial") and has them in the copy (DejaVu Sans, its only font), which
  is why the copy passed. The test now checks every character the host has and
  names the ones it lacks; two glyphs are skipped here and the test passes. On
  Windows a missing glyph still fails (the review). **Under Proton** (from its
  files and registry; nothing run): "Segoe UI" is mapped to Times New Roman and
  none of Proton's fonts has those two signs; the layer then keeps the title's
  own pad picture for those two icons (`prompts.rs`, about 377 to 410, and a
  test covers that path). A player would see key caps in a serif face and pad
  pictures for two of them: no blank, no box, no crash. A font carried by the
  layer would make it right, which is a choice for a later phase. The junction:
  the brief and an earlier note were wrong. The loaded module has a path under
  Wine and the layer resolves a junction correctly (Wine 11.22 makes one; the
  load went through it to the real folder). The test failed for two reasons of
  its own. Wine answers a second load of an identical copy, or of a file that
  got a deleted file's index, with the earlier module, so each test now loads a
  different library from a folder that stays. And the test trimmed `\?\` where
  `canonicalize` gives `\\?\`: **a fault in the test that should fail on
  Windows too**, and has never been seen there since the Windows job's tests do
  not run. `pinned_mod` passed 4 of 4 three times and with one thread. In the
  copy `mklink /J` fails (Wine 10.0) and the test skips by that. For a player
  under Proton a pinned file behind a junction should be found; not run there.

**Lesser findings.** *The XMA2 call is unsafe under both Wines.* Wine 10.0
faults inside the host's `CreateSourceVoice` with the format; Wine 11.22 takes
it and then faults in a thread of its own while the program ends (also with the
voice destroyed at once), which is the hang seen before under `--nocapture`.
The test now asks the host only where the host is Windows'; ours is still made,
fed and destroyed under Wine. A report for Wine's people is possible and was
not drafted. The layer never hands the host that format in a run, because it
decodes it first, so a run does not meet it. *Two key signs under Proton* are
the font finding above. *The junction test's `\?\`* is above.

### The Linux job: DXC, a count of skips, the locale

All in the Linux job of `.github/workflows/ci.yml`. **No runner has run these
changes.**

- A cache step and an information step put DXC's two files beside the test
  programs, fetched by `scripts/get-dxc.sh`, hash-checked, and kept in the
  cache under the script's own hash.
- The run step sets `VICTORY_DXC_HLSL_2018=1` (`hlsl.rs` then passes `-HV 2018`
  to DXC).
- The step starts each program with `--show-output`, the harness's flag that
  prints what passing tests printed, and counts per program the passing tests
  that printed a skip line, read from the output's `successes:` part only (a
  failing test's skip lines are not skips). The counts go into `results.txt`, a
  new `skipped.txt` and the summary. It also prints the runner's `locale`.
  A stale comment that named a count names none now.
- What the agent showed in the copy: of the nine tests that need DXC, 0 pass
  without the two files, 6 with them and 9 with the switch too; the whole
  `victory-gpu` program went from 14 failed to 5, exactly those nine. Its
  controls: with the flag out every count is 0; with the section check out, a
  failing test's line is counted.
- The main session ran the changed step for real on the laptop, with Wine and
  all 19 programs of `main`'s tree: the locale line (the laptop's is en_US.utf8,
  where the copy has no UTF-8 locale), 18 programs with their result line and
  count (`victory-gpu` 6, `victory-shader` 98, the others 0), and with the
  switch set for every program no result differs from the tree's known ones.
  **The count's first finding: 98 of `victory-shader`'s 617 passing tests skip
  for lack of a device**: about one in six (computed) is counted as a pass and
  ran nothing on a card. (In the merged tree below the count is 95: with DXC
  beside the programs three shader tests that validate with it run, two of
  `cube_lod_tests` and `constant_color_validates`.) In that run
  `victory-hle`'s program did not end and was stopped by the step's 15 minutes:
  the XMA2 call's hang on a PC with a sound device, which the test change above
  ends.

### The merged tree's check

Seven branches of the wave were merged into one local test tree (B5, C5, D5,
E5, Q5, A5 and the README; no file in common, no conflict). 19 test programs
build, including the review's four edits that had not been built before. The
Linux job's own run step, run on the laptop with Wine and DXC beside the
programs: 17 of 19 programs pass whole and **2 tests fail where 31 did**:

- `a_title_thread_goes_on_using_the_rest_of_a_view`, which stays failing with
  the cause above.
- `a_read_by_range_waits_only_for_a_remapping_that_meets_it`, the other `xmem`
  test, which an eighth branch ends (below).

`victory-gpu` is 1,723 passed and none failed; `victory-hle` now ends with the
flag (469 passed, 2 failed, no hang). **119 passing tests say they skipped**:
`victory-shader` 95, `victory-gpu` 11, `victory-hle` 6, `xtask` 4, and
`victory`, `victory-game` and `load_probe` 1 each. The launcher's Python suite
ran 232 tests, all passing; the asset policy passed (508 files); clippy has 104
findings as on `main`, the same list. The 119 are counted as passes and
checked less than the tests are for. It is a run on the laptop without a
display, not on a runner.

**The other `xmem` test** (an eighth branch, tests only). It passed alone and
failed every time beside the module's other tests (20 of 20), and passes now (0
of 40 failed; 12 of 12 here and 5 of 5 in the copy when run again). It had
three causes, none of them the placeholder window. The batched copies take the
whole of title memory for their first look, and a change of the whole is a wait
for a read of any range: shown by forcing it; the tests that reach that path
take one lock now. The switch the test sets is process-wide, and the layer's
first read of it is a load, the environment and a store, so a thread that had
loaded "not asked" before the test's set stores "off" over it: shown by forcing
it (off in 32 of 40 processes). And changes that had read "off" and were queued
behind another test's read ran during the test's count: seen, not forced. For
the last two the test reads the switch first, sets it twice 5 ms apart and lets
queued changes through, which is a mitigation by time and not a proof. Only
this test sets that switch, so a run does not meet the race; one line in the
layer would end it and the test's waits with it, and was not made here. With
the eighth branch merged, one test fails where 31 did.

### The README

Upstream's README is now `docs/README-broadside-rt.md`, its text unchanged
except for 26 link targets (the agent's check: the old file, put under `docs/`
unchanged, has 26 broken links; the moved one has none) and a note at its head
saying what it is. The fork has its own `README.md` in the root: what the fork
is, where Linux stands with the two PCs' runs, how to try it, the pull
requests by phase, what is next, Windows by pointer, building, credits and the
licence. Three links elsewhere follow the move and so do two figures in the
plan and one pointer in the memory audit. Upstream's launch scripts and one doc
comment in `run.rs` still say "README" for text now one link further; they are
upstream's files and are left. The move means later edits of upstream to its
README meet the moved file at a merge.

### Not run

- Anything on Windows: the tests' behaviour there, the d3d12 and link-limit
  assertions, a real `git.exe` and PowerShell.
- Anything on a graphics card, and anything with the title. No line of the
  card was in the kernel's log from these runs.
- The workflow's changes of this wave on any runner (the DXC steps, the skip
  counts, the locale line). The previous wave's changes were run, once, in run
  46590004754.
- The layer changes the findings suggest: nothing in this section changes the
  layer's code. The sections under Wine as on Windows, the counts of meetings
  and the honest failure of the two network calls are not made.
- The small programs and the shim under Proton; the hazard in a run of the
  title.

## Wave 5, the second set: what the findings led to (2026-11-30 to 12-01)

The section above ends with layer changes "not made". Three of them were made
after it was written, each on the owner's word, and a draft report was
written. As before, nothing here started the title, touched a graphics card or
ran on Windows.

**The two network calls fail and the process goes on.** For
`WSAConnectByList` and `GetAddrInfoExA` only, the layer now asks the host once
whether it has the function. Where it has it the call goes on as before; where
it lacks it (Wine, Proton) the first returns FALSE with `WSAEOPNOTSUPP`, the
second clears its result and returns `WSANO_RECOVERY`, and each logs once what
it was given. No switch: the condition is that the host has no such function,
which is never so on Windows, and what it replaces is an abort. Shown: with
either check taken out the test's process dies with the old panic and exit 9
(for `GetAddrInfoExA` the first time it was run and not read); with them in,
the test passes under Wine and in the runner's copy. Not asserted by a test:
the log lines. Compiled and not run: the test's branch for a host that has the
functions. For the title this fork is tested with the question was moot: a
read of its program files (nothing started) found neither name, as an import
or as bytes; its main program imports the classic socket calls by ordinal and
`getaddrinfo` and `freeaddrinfo` by name.

**`VICTORY_REMAP_MEETS=1`: two counts.** Off by default. With it, one line
beside `memory now`, once a second at most and only when a figure changed,
says how often a view was unmapped whole so that part of it could stay (and
how many pages the title had not given up were away for it), and how many
faulted writes were sent back unasked while a change of mapping was under way.
The counts say how often a title could have met the window, not that it did.
Shown by tests with constructed state and in processes of their own. Runs 6, 7
and 9 of the title printed the line ("Runs 6 to 9 on the 8 GB laptop").

**`VICTORY_WINE_RESERVED_SECTIONS=1`: the window closed, at a cost.** Off by
default; the launcher does not set it. The layer made Wine's sections
committed for a reason of cost and not of correctness: Wine answers questions
about a committed section's views in the process and asks its server about a
reserved one's. With the switch a pagefile section is made reserved and
committed whole once at its making. The test of the hazard,
`a_title_thread_goes_on_using_the_rest_of_a_view`: under Wine 11.22 failed 50
of 50 without the switch and passed 250 of 250 with it; under Proton
Experimental 11.0 failed 6 of 6 without and passed 30 of 30 with it; run again
on the merged tree, 0 of 6 without and 20 of 20 with it, and `victory-hle`'s
whole program under Wine then has no failing test (477 passed) where it has
that one without the switch. **The cost, measured under Wine 11.22** through
the layer's own calls with a view for each page: a `VirtualQuery` or
`VirtualProtect` takes 0.4 to 1.9 us without the switch and 3.6 to 8 us with
it at 2,000 views, 18 to 19 us at 30,000; mapping, a page's first touch and
the allocation cost the same. **What that does to a frame of the title has
not been run**; a forecast from two lines of an earlier run's log is 10 to 50
ms on frames of about 130 ms. Not served, and said in the log: a host that
does not keep a reserved section's commits for its other views, which is Wine
10.0 (its server refuses a commit that ends where its view ends; 11.22 and
Proton's 11.0 do not have that), and sections backed by sparse files.
`docs/architecture.md` has the switch under "Physical pages".

**A draft for Wine's people**, `docs/wine-report-placeholder-window.md`, not
sent. No earlier report of the fault was found in the list archives that
carry Wine's bug and merge request traffic, in the mirrors or by web search.
Wine's GitLab and Bugzilla themselves answer a script with a bot check and
were not searched directly: whoever sends the draft searches them in a browser
first.

**The Linux job's new steps on a real runner.** The run of that change's own
pull request showed them working: DXC fetched and put beside the programs
(`victory-gpu` had 5 failing tests there where it had 14, the nine that need
the compiler passing), and the counts of skips in the results (95 in
`victory-shader`, 6 in `victory-gpu`, 1 in `victory-hle`).

**The runner's own result for the wave** (run 46603829764, on `main` with the
first set, the counts and the network change in; the switch for reserved
sections was merged after it). All 19 programs have their result line, and
**2 tests fail where 31 did**. Neither is one of the 31:
`clzero_on_a_guarded_line_goes_through_the_guard` in `victory-loader`, which
is known to fail now and then, and
`ask_rest_falls_back_per_piece_when_touching_unwatched_neighbour` in
`victory-gpu`'s `watch` tests, which failed there for the first time (its
assertion that a neighbouring address is not watched). The second is in the
file the counts touched, so it was run in the runner's copy on a build with
the counts and on one without, the module's tests together, six times each: it
passed every time on both. One failure in one run, not reproduced and not
explained. `victory-hle`'s program passed whole on the runner (474 passed),
the title-thread test among them, which fails every time on the laptop and in
the copy: also one run, and also not explained. 122 passing tests said they
skipped, 95 of them in `victory-shader`.

**Still not run:** a title with `VICTORY_WINE_RESERVED_SECTIONS=1` (the count's
switch was run in runs 6, 7 and 9); Windows; the cost of reserved sections
under Proton (by the source the server's functions are the same).
The run that would say whether the window has anything to do with the card's
faults is one of the title with `VICTORY_WINE_RESERVED_SECTIONS=1` and
`VICTORY_REMAP_MEETS=1`, through the launcher's `--set`, with its forecast
written down first.

## Runs 6 to 9 on the 8 GB laptop (2026-12-01)

Four starts of the title on the laptop of the section "Runs on an 8 GB
laptop", all of the same program (a release build of `main` at `630bbe8`, which
has the fifth wave's changes, where runs 1 to 4 were `50654c6`), through
`scripts/play-proton.sh`, Series S profile, a window, Reflex as each says, a
budget of 4,900 MB, `--set VICTORY_REMAP_MEETS=1` (which only counts), and the
laptop's own panel on the AMD card, so that every frame is copied across to be
shown (the launcher said so each time; runs 1 to 4 had a monitor on the NVIDIA
card's port). Proton Experimental as before, NVIDIA 620.70.06, the driver's
cache as it was. The dump's files were the same after run 9 (the main session's
check: 109 files, each with the same size and time as before run 6). No line of
the card in the kernel's log in any of the four, and each launcher ended with
status 0. `VICTORY_WINE_RESERVED_SECTIONS` was not set in any.

They are playtests of where `main` stands, not experiments: run 6 differs from
run 4 in the build, the prefix (a copy of the one runs 4 and 5 had used, so its
shader translations and its pipeline library were there, where run 4's was new),
the screen, the count and a PC restarted seven minutes before; run 9 differs
from run 6 in more things still (below). What they show is what the changes
together do, not what any one of them does.

### Run 6: ten minutes, no DLSS

`--minutes 10`, DLSS and frame generation off, Reflex off. The launcher asked the
window to close at ten minutes and ended with status 0; the orderly end ran
through every step at 0 ms and said that nothing of ours was left in flight.

| Run | What was its own | Frames a second | Slowest line | RAM free, at the start and at least | Pipelines being made, at most | Ended |
|---|---|---|---|---|---|---|
| 6 | the build, the warm prefix, the panel on the AMD card, a count | 7.7 (0.6 to 62.6) | 1.6 s | 27 and 4.6 GB | 2 | ten minutes, by the time limit |

(Counted as for the table above: the median, the least and the most of the
layer's own lines from 60 s after the first of them with 500 draws or more, 86
lines; the same way applied to runs 1 to 4 gives that table's numbers. The most,
62.6, is one line of 247 draws a frame; the next is 12.7; with only the lines of
500 draws or more it is 7.6 (0.6 to 12.7). The tool
`scripts/summarize-frame-log.py` reads 7.4 (95 samples of 1,000 draws or more)
and 7.7 for run 4 with the same arguments. The slowest line is taken over the
whole run, as the table's was.)

- **No fault.** No error and no panic in the layer's log (268 warnings), the
  card's memory at most 7,763 MB. That is one more clean ten minutes and nothing
  about why the others were not. Of the five ten-minute runs, runs 1 to 4 and
  this one, two ended in a card fault (`Xid 13`, `Xid 109`) and three did not.
  **One clean run does not change the record's statement that the title is not
  stable on this laptop**; the five are three clean and two faulted.
- **The rate by minute** (median of the lines with 500 draws or more): 5.0 and
  4.8 while loading, then 10.5, 8.2, 8.0, 8.7 and 8.9 for five minutes, then 3.8
  and 2.6 in the last two. Those are lower than any minute of run 4 (its lowest
  was 4.0, and it went back to 8). Beside them in the log: available RAM fell
  from 7.2 GB to 5.8 and then 4.6 GB, the layer's own committed memory only from
  6.0 to 6.4 GB, and the long frames' lines show the lock for the title's memory
  waited on for 20 s in each of those two minutes (0.6 to 5.7 s in the five
  before). The layer's once-a-minute memory lines show where the RAM went: its
  host copies of the title's memory were 6.5 GB, then 7.6 and 9.3 GB in the last
  three lines, while the process's private bytes rose only from 6,029 to 6,444
  MB. They coincide with the fall of the rate; the log does not say that one
  causes the other, and the run ended at ten minutes.
- **The long frames were not pipelines.** 30 of the layer's lines were over
  200 ms (run 4, by the same arguments: 26), 6 over 500 ms (run 4: 4), one over
  a second (1.6 s; runs 2 and 4 had none). Of those over 200 ms, 29 had no
  pipeline being made and all had the texture queue's "no room, new textures
  wait" (101 of its 109 lines said it, run 4: 95). Pipelines being made were at
  most 2 where run 4 had 363, so the warm prefix did what it was kept for, and
  the frames were slow all the same. 738 per-frame `long frame` lines (a frame
  of 1.5 times its usual or more): 375 over 200 ms, 88 over 500, 15 over a
  second, the worst 2.9 s.
- **Warnings.** The most frequent of 268: 200 of "a texture picked by index
  changed after its upload" (95 % of them in minutes 4 to 7), 24 of the layer's
  own reasons for leaving a pipeline to the title, 20 of "a pipeline made from
  loose parts", 5 of "prelude upload left out".

**The count's result, and what it means.** The line appeared (370 times, from a
minute in). Its first figure, how often a title's view was unmapped whole so
that part of it could stay, was **0 in every line**, with 0 pages away for it.
Its second, faulted writes of the title's threads sent back without asking
Windows while a change of mapping was under way, rose steadily to **41,497** at
the end (about 4,000 to 6,500 a minute, fewer in the last) and did not follow the
slow minutes. The lines on views kept in the books alone
(`VICTORY_SOFT_VIEWS`, one every 10 s, 59) say that 323,679 views were noted
with none made on the host in the run and 2 were made, both by a fault of code
that is not the title's. It means: in this run the title did not give back part
of a view by the way the count watches, so the window found in "A hazard in Wine
and Proton" was not met by that way. That does not show the title never does.
And it means that the title's threads do write while the layer is changing a
mapping, 41,497 times in ten minutes, and are sent back. It does not show that
any of them found zero-filled memory, since the count says only that they were
sent back; and nothing here connects the count, or the window, to the card's
faults, since no run had one. Whether `VICTORY_WINE_RESERVED_SECTIONS=1` would
change anything in the frame time is not shown: it was not set. Runs 7 and 9
printed the same line with the same 0 (below).

**What the person at the keyboard saw in run 6** (their impression, not a
measurement): "best run yet, looks great, like 90% there, but the slowdown is
still problematic", and far fewer graphical errors than in the earlier runs. By
that, the best of the six runs to look at, about nine tenths right by their eye,
with the slowdowns still a problem for playing. Whether the picture is better
because of the build, the warm prefix or the panel is not known, as they changed
together.

### Run 7: DLSS asked for, none loaded (2 min 45 s)

Asked for `--dlss quality --framegen 2` and `VICTORY_REFLEX=on`, and had none of
it. The prefix's saved F1 rows were DLSS off and frame generation 0, and the
title's start applies them over the launcher's options: the log's switch list has
no `VICTORY_DLSS` and no `VICTORY_FRAMEGEN`, the environment says
`VICTORY_MENU_DLSS=off` and `VICTORY_MENU_FRAMEGEN=0` beside the quality and 2 of
the options, the fifth line says "Streamline is not loaded (neither VICTORY_DLSS=1
nor VICTORY_FRAMEGEN=1); Reflex stays off", and no line of Streamline or of DLSS
per frame follows. The launcher's output says nothing of it. The person ended
the run from its window after 2 min 45 s (they had used F1 at 1 min 40 s, which
saved other rows); the orderly end drained, no line of the card in the kernel's
log. It is too short for the table: its kept lines (from 60 s after the first
with 500 draws) are the last four or five of 27.

### Run 8: the preload, then 18 s of the title with DLSS loaded

`--dlss performance --no-rr --fg 2 --reflex on`, the three saved rows taken out
of the prefix's copy, NVIDIA's Streamline 2.14.16 files fetched into the prefix
by `scripts/get-nvidia-dlss.sh` (which checks no signature on Linux). `victory
play` then ran a preload by itself before the title, for 9 min 46 s. The code
does it at the first start of a victory.exe (by its bytes, marked in the prefix's
`warmed` folder) with frame generation on or ready (`play.rs`); runs 6 and 7 had it off,
so none had been marked. The launcher's ten minutes, counted from its start,
ran out 14 s after the title came up; the window was asked to close then.

- **What the preload made.** 3,697 pipelines (the prefix's `warm-done.txt`, 3,697
  names), the last written 6 min 13 s after the start. `warm-times.txt` holds
  only the pipelines that took a second or more: 668, of which 251 took 2 s or
  more, 83 took 5 s, 32 took over 10 s, 2 over 60 s (the slowest 74.6 s); the
  median of the 668 is 1.7 s. The card's memory in use went from 45 MB to 5.7 GB
  (a 5 s sample at 3 min) and back to 1.3 to 1.9 GB; RAM available at least 16.7
  GB. The code makes 13 children at once on this PC (20 threads), and the main
  session counted 13 by `ps`; no file of the run counts them.
- **Four hung.** `warm-bad.txt` has four lines, each "hung for 180 s": a child
  that printed nothing for 180 s was killed by the parent (`warm.rs`). None of the
  four ever finished (not in `warm-done.txt`, not in `warm-times.txt`); two are
  in the title's list of pipelines asked for early. The `fp=` they carry is a
  fingerprint of the translator, the driver, the program's path and the card, the
  same for all four, not of the pipelines. No log names what kind of pipeline they
  are; the pipeline book (`known-pipelines.bin`) has their stages, hashes and
  state. Killing four children that held a device left no line of the card in the
  kernel's log. The owner has asked for these hangs to be investigated next.
- **What happened after the last child's file** (01:01:12) and before the
  title (01:03:58), 2 min 46 s, is not in a file of the run: the preload's own lines
  go to its window, not to a log. The card held 1.1 to 1.4 GB through most of it.
- **The title came up at 01:03:58 (09:03:58 by the log's clock, which is UTC)
  and Streamline loaded.** Lines: DLSS Super
  Resolution, Frame Generation, Reflex and the latency markers supported; `Streamline
  loaded ... sdk="2.14.16" ... dlss=true framegen=true mode="performance"`; Super
  Resolution and Frame Generation loaded (NGX 310.9.16); Reflex options set,
  `code=0`; the direct queue made through Streamline's device proxy; the swap
  chain Streamline's proxy at 1920x1080; the title's upscaler made at 1280x720,
  DLSS asked for 960x540. FSR 3 frame generation said its DLL is missing (AMD's
  file, not asked for). Before the window closed no frame was upscaled or
  generated (`0 by DLSS so far`, `0 presents with it on`): run 8 shows that both
  load and nothing else.
- **The orderly end did not drain.** With the limit of 10 s, every step was done
  at 0 ms but "pipeline creations", which ran into the limit ("not drained; the
  process ends as it did before"); the title's lines say up to 2,603 pipelines
  being made in its 18 s. The process ended, status 0, no line of the card in the
  kernel's log.
- 5,937 lines of ERROR in 15 s, 5,936 of Streamline's `setDynamicMFGParams failed`
  and one `NvAPI_D3D_SetReflexSync ... failed error -3`: 68 % of the title's 8,707
  lines.

### Run 9: DLSS and frame generation in play (5 min 14 s)

As run 8 with `--set VICTORY_WARM_JOBS=1` and `--minutes 12`, in a copy of run 8's
prefix. No preload ran (the mark was in the copy; the title's log begins 7 s
after the start): whether `VICTORY_WARM_JOBS=1` reaches a preload's children is
therefore not shown. Pipelines being made: 0 in every line. The person closed the
window at 5 min 14 s (the limit was twelve minutes); the orderly end drained with
every step at 0 ms, status 0.

| Run | What was its own | Frames a second | Slowest line | RAM free, at the start and at least | Pipelines being made, at most | Ended |
|---|---|---|---|---|---|---|
| 9 | DLSS performance (960x540 to 1920x1080), frame generation 2x, Reflex on, the prefix's pipelines made, five minutes | 6.9 (3.3 to 21.6) rendered; 10.6 shown while frame generation was on | 0.4 s | 28 and 8.2 GB | 0 | closed by the person, 5 min 14 s |

(Five minutes, not ten, and about half of it was the world. The record's method
taken literally, 34 lines from 60 s after the first with 500 draws or more, gives
9.6 (3.3 to 806.2): 15 of those 34 lines are menus and loads of under 500 draws
that read 45 to 806 a second, so the row gives the 19 lines of 500 draws or more. The
tool reads 5.3 (26 samples, 190.7 ms a frame, 13 over 200 ms, none with a
pipeline being made). The rate is that of the title's own frames; frame
generation shows two frames for each. Run 6's figure for the same measure is
7.4 by the tool.)

By minute of the launcher (rendered, median of the world's lines): 4.3, 4.7, 6.8,
6.7 and 14.3 (two lines) from the second minute, against run 6's 10.5, 8.2 and 8.0
in its minutes 3 to 6. The card in use at most 7,548 MB (run 6 in its first five
minutes: 7,197; at ten: 7,763); the layer's own count 6,126 MB at the end (run 6:
6,322); RAM available at least 8.2 GB (run 6 in its first five minutes: 7.2 GB).
The line of the texture queue's room stood at 80 % of the budget in every line, 90 % in
run 6's (the switch list has `VICTORY_FRAMEGEN_ROOM_RESERVE=1`; the line does not
give it as the reason); "no room, new textures wait" in 50 of 57 lines (run 6: 101
of 109).

**What DLSS and frame generation showed, for the first time in the title on this
laptop** (the record has them played for hours on an RTX 4090):

- **Super Resolution worked.** From the first frame of the world, `DLSS per frame:
  1.00 upscalings by DLSS, 0.00 failed, 0.00 left to the title's FidelityFX`
  (283 lines; 0.75 to 1.33 in the world, 0.00 in menus), 853 upscalings by the last
  line, none failed, none left to the title's own upscaler. The size asked and
  made: render 960x540, output 1920x1080 (performance mode's optimal size),
  throughout; the log shows no other size.
- **Frame generation worked, 2x.** Six stretches with it on, 161 s in all: 853
  presents with it on and 1,706 frames shown by it, status `0x0` in every one of
  283 lines; the layer switched it on and off 11 times, off where a present had
  no new upscaling (menus and loads). While on, the title rendered **5.3 frames
  a second and frame generation showed 10.6**. The layer's own time for it: the
  presenting thread 0.06 ms before and 0.14 ms in the present call, an upscaling
  recorded in 0.32 ms, at the median. Those are the layer's recording of calls;
  the log has no line for the card's time of an upscaling or of a generated frame.
- **Reflex** was set (`code=0`, mode on, 30 state lines "low latency available");
  `NvAPI_D3D_SetReflexSync` failed once with -3, as the plan said it would
  (dxvk-nvapi does not implement it); what it does to pacing is not shown.
- **Streamline's own warnings:** 381 of "Frame rate over 100.00ms, reseting frame
  timer", 5 of "Couldn't lock the mutex on sync present - will skip the present",
  2 of "Out of order frame - will skip the present".
- **The errors.** 38,953 lines of ERROR, 38,952 of them `setDynamicMFGParams
  failed with status 1`, from 10 s to the last second, 10 a second at the median
  and up to 904, in the menus' and loads' hundreds of presents. **One for each
  present, exactly**: in all 283 windows of about 1.2 s the count of the error
  divided by the presents is 1.00, with frame generation off (37,626) and on
  (1,326). While they were written with it on, the layer's lines say frame
  generation was working in the same windows (frames shown, status 0x0, none
  failed). That is 52 % of the log's lines and 43 % of its bytes (7.2 of 16.8 MB)
  in five minutes. The record has said for the 4090 that it changed nothing
  visible; the log of run 9 does not contradict it and does not prove it.

**Run 9 against run 6, where the same thing was measured.** Rendered 5.3 against
7.4 a second (tool; by the record's window 6.9 against 7.7 or 7.6); shown
10.6 with frame generation. The card's time per frame (the layer's meter, in
the title's lists) is 72.3 ms at the median against 82.5 ms, the memory is a
little lower, and the long frames were 1.16 a second against 1.23 (353 in
five minutes against 738 in ten). The runs also differ in the length (5 and 10
minutes), the render size (960x540 by DLSS; run 6's saved row says 720 but with
DLSS off the log names no size), Reflex (on, off), the budget line (80 %, 90 %),
the prefix (run 9's has the preload's pipelines), the hour and the PC's state
(run 6 seven minutes after a restart; run 9 an hour on), and the scene is not
known. So it is not a measure of what DLSS and frame generation cost.

**What the person at the keyboard saw in run 9** (their impression, not a
measurement; they ended the run themselves, which matches the log's 5 min 14 s):
"i ended it a bit early. its a bit smoother, but still just barely unplayable and
there are some graphical pop in issues as well". That is: a little smoother to the
eye than run 6, still not playable, some graphical pop-in. "Smoother" is not a
frame rate: set beside the figures, the rendered rate was lower than in run 6
(5.3 against 7.4) and the shown rate with frame generation higher (10.6, and 11.7
to 12.5 in minutes 3 to 5), each shown frame after a rendered one being made up by
frame generation.

### Where the time of a frame goes (runs 6 and 9)

These are the layer's own counts, not a profiler. Several threads work at once,
so the shares overlap and do not add to 100 %. They say where time is spent in a
frame, not which change would help most.

First, the periodic frame line, the median over the lines with 500 draws a frame
or more (run 6: 96 lines; run 9: 28):

| Part | Run 6 | Run 9 |
|---|---|---|
| the frame, ms | 135.1 | 164.8 |
| preparing, ms (of it copies, ms; textures, ms) | 98.5 (37.3; 7.7) | 87.9 (38.0; 8.9) |
| waiting for the card in submissions (the line's "on the GPU"), ms | 2.8 | 3.6 |
| copying back, ms | 20.2 | 15.1 |
| what is left of the frame after those three, ms | 9.6 (7 %) | 32.5 (20 %) |
| textures waiting | 16,785 | 14,402 |

Preparing and copying back are smaller in run 9 and the wait is 0.8 ms longer,
and the frame is 30 ms longer: **what the line does not attribute is 32.5 ms of
run 9's frame against 9.6 ms of run 6's, 23 ms more, and the log does not name
it.** The line's "on the GPU" is not the card's work: by the code it is the time
submissions stood waiting for the card after they were prepared (`SUBMISSION_US`
in `host.rs`). The card's own time is the card meter's, below, and it is much
larger.

Second, the `long frame` lines summed over all of them (run 6: 738 lines, 205.9 s
of those frames' own time; run 9: 353 lines, 84.0 s), each part as seconds and as
a share of that time:

| Part of the long frames | Run 6 | Run 9 |
|---|---|---|
| the submitting thread worked | 124.3 s (60 %) | 43.5 s (52 %) |
| of it the lists' steps; the heaps' records and sweep; asking the write watch | 23 %; 15 %; 13 % | 22 %; 11 %; 11 % |
| it stood waiting for the card | 14.2 s (7 %) | 7.2 s (9 %) |
| the card had nothing of ours queued | 106.6 s (52 %) | 54.2 s (65 %) |
| the line's thread worked | 127.7 s (62 %) | 45.5 s (54 %) |
| the title waited at presents | 3.7 s (2 %) | 4.8 s (6 %) |
| lists translated, by workers (may pass 100 %) | 296.5 s (144 %) | 103.3 s (123 %) |
| storage workers (may pass 100 %) | 159.0 s (77 %) | 91.4 s (109 %) |
| title memory lock, waited for; held | 91.9 s (45 %); 152.2 s (74 %) | 45.0 s (54 %); 68.4 s (81 %) |
| title memory changed (times) | 359,344 | 232,582 |
| reads under the lock that met a change: waited; times | 1.6 s (0.8 %); 42 | **30.6 s (36 %); 1,581** |

- In both runs the submitting thread's own work is half to three fifths of the long
  frames' time, mostly the lists' steps, the heaps' records and the write watch,
  and the lock for the title's memory is waited for in a half or more of it and
  held in three quarters or more (threads add up). The new figure is the reads that
  met a change under the lock: 1,581 of them waited 30.6 s in run 9, where run 6's
  42 waited 1.6 s. The log does not say whether that has to do with DLSS and
  frame generation (Streamline's proxy chain), the length, the scene or the prefix.
- **The card's share.** The card meter (two timestamps a list, summed per frame
  over the title's lists and our present copies; its lines of 100 lists or more,
  450 in run 6 and 132 in run 9) gives the card's own work as **82.5 ms a frame
  at the median in run 6 and 72.3 ms in run 9**, against frames of 135 and 165
  ms: about three fifths and two fifths of a frame (medians of different sets of
  lines, so no finer than that). In the long frames the card had nothing of ours
  queued for 52 % (run 6) and 65 % (run 9) of their time, and the submitting
  thread waited for it 7 % and 9 %. What follows, and no more: the card is not
  busy all the time, so it is not the frame's only limit; and it is not a small
  part either, since 72 to 82 ms of card work a frame would by itself allow no
  more than 12 to 14 frames a second, whatever the threads do. In run 9 the
  card's time per frame was 10 ms shorter and the frame 30 ms longer, so less
  card work did not bring the frame down. DLSS's upscaling and frame generation
  add card work whose size the log does not give. Frame generation shows twice
  the frames and does not raise the rate of the rendered ones. What the card's
  72 to 82 ms go to is not in these logs: the meter gives the title's lists as
  one sum, and the run that names the title's commands (`VICTORY_GPU_TIMING`)
  changes the frame and was not made. The card's memory was full in both runs.

### Issues

Each with where the files show it and what it would take next; no code is
proposed here.

1. **A saved F1 row overrides the launcher's option, and nothing says so.** Run 7:
   the options said DLSS quality and frame generation 2, the title's environment
   carried the saved `off` and `0`, Streamline did not load, the launcher said
   nothing and the title said it only about Reflex. `--amd` already takes these
   rows out of the settings file (see "Launcher checks, downloads and soak").
   Next: one decision, say it or take the rows out, and a dry run that prints
   the conflict. (F1 saves a row in a running title, as in runs 7 and 9; it
   takes effect at the next start.)
2. **A play start with frame generation on starts a preload at full width,
   unbounded**, at the first start of each victory.exe by its bytes in each
   prefix. Run 8: 9 min 46 s, 13 children, the card at 5.7 GB. Whether
   `--set VICTORY_WARM_JOBS=1` reaches the preload's children is not shown (run 9
   had no preload). Next: a start from a fresh prefix with it set and the card's
   samples, on the owner's word.
3. **Four preload children hung for 180 s and were ended by the parent**; the
   owner asked for this to be investigated. To start from: the four names in
   `warm-bad.txt`; none finished; two are in the early list; no log names their
   kind and the pipeline book would; 668 other pipelines took a second or more, 32
   over 10 s, 2 over 60 s, so slow and hung are different, and 180 s without
   output is the parent's rule; ending the children left no line of the card in the
   kernel's log. Next: the four alone with one child and the child's own log
   (`VICTORY_WARM_CHILD_LOGS=1`; the recipe for one child is in "Test programs
   under Wine, a copy of the runner, the warm's logs", where `--tool` drops
   `--set`), with the card's samples, on the owner's word.
4. **The launcher's time limit counts from the start, preload included.** Run 8's
   ten minutes ran out 14 s after the title came up. Next: say whether `--minutes`
   is for the title; run 9 used 12 and had no preload, so it does not test it.
5. **The orderly end did not drain with pipeline creations in flight** (run 8: the
   10 s limit ran out at that step with up to 2,603 pipelines being made). The end
   went on as before, status 0, no card line. Runs 6, 7 and 9 drained. Whether a
   longer limit would drain was not tried; the limit is a guess.
6. **Streamline's `setDynamicMFGParams failed` once per present**, with frame
   generation off as well: 38,952 in run 9, 52 % of the log's lines and 43 % of
   its bytes in five minutes. Next: why the call fails (the message names
   `rsync.cpp:660`), whether anything is lost, and what the log's size does in a
   long run.
7. **The Reflex call that fails**: `NvAPI_D3D_SetReflexSync ... failed error -3`,
   once at the start of runs 8 and 9. Options are set and the state lines say low
   latency is available; what the failure does to pacing is not shown at 190 ms
   frames.
8. **The rendered rate with DLSS and frame generation against without**: 5.3
   rendered and 10.6 shown (run 9) against 7.4 rendered (run 6), under the
   differences listed above; not a measure of their cost. Next: two runs of
   one length and route that differ in one thing.
9. **The fall of the rate at the end of run 6** and its lock waits: the layer's
   host copies of the title's memory grew by 2.8 GB in the last two minutes, the
   PC's free RAM fell to 4.6 GB and the rate to 2.6 to 3.8 a second. They coincide;
   the cause of the growth is not shown, and run 9 was too short (its copies
   stayed at 4.8 to 6.0 GB). Next: a ten-minute run read minute by minute.
10. **NVIDIA's files' signatures are not checked on Linux** by the script that
    fetches them; the layer's own check of the interposer leaves no line in the
    log of what it found. Next: hashes published with the release, or a line.
11. **The count says no view was cut, in any run**: 0 times and 0 pages in every
    line of runs 6 (370), 7 (80) and 9 (174); writes sent back unasked 41,497,
    10,204 and 23,076. Not shown: whether the title ever gives back part of a view,
    or what a sent-back write met.
12. **Graphical pop-in in run 9, as the tester saw it.** The log can say: the
    texture queue was blocked (50 of 57 lines at a line of 3,920 MB, with 14,402
    textures waiting at the median), 33 warnings of a texture changed after its upload
    and uploaded again, 3 preludes left out, 269 draws dropped without a host
    pipeline at the median (run 6: 388) with 0 pipelines being made. Pop-in
    could be textures arriving late, pipelines made late, or frame generation's
    own artefacts at a 190 ms gap (381 Streamline timer warnings): **the log does
    not settle which**, and no line says a draw was shown with a stand-in. By the
    counts textures are likelier than pipelines.

13. **The card's own time is 72 to 82 ms a frame at the median**, at the Series
    S profile on a full 8 GB card (the card meter, above), and it was 10 ms less
    with DLSS at 960x540, under the differences listed above. By itself that
    allows 12 to 14 frames a second. Not shown: what on the card takes it. Next:
    one timing run in a slow scene (`VICTORY_GPU_TIMING`, which names the title's
    commands and changes the frame), and the same scene with less in the card's
    memory.

### Not shown

Why run 9's rendered rate is below run 6's; whether frame generation's pictures
are good (no picture is in the files; the person's words are an impression);
what the preload did in its last 2 min 46 s and what kind of pipeline the four
hung ones are; whether the signature check passed; whether the F1 saves of
run 9 changed the running title (the log shows only 960x540); the cost of DLSS
and frame generation on the card; any comparison with Windows; the Series X
profile, ray tracing, FSR 3 frame generation, another card or distribution; a
longer run with DLSS on. The one clean ten-minute run and the one clean
five-minute run do not make the title stable here.

## The translator's time and the heap under Wine, without a card (2026-12-01)

A session on the branch `perf/top-5-fixes` (from `main` at `8474415`): the
development laptop (Ryzen AI 9 365, four Zen 5 and six Zen 5c cores, Linux
7.3.4), Wine 11.22, no card, no title, no Proton. `perf` is refused on this PC
(`perf_event_paranoid`, issue #122), so the profiles are samples taken with
gdb. The plan and what came of each item are in `WORKPLAN.md`.

**How it was measured.** A harness kept outside the tree calls
`victory_shader::emit::translate` on every n-th container of a pipeline book a
run wrote (19,738 containers), with `VICTORY_EARLY_DEPTH=1`, and prints a digest
of all outputs. The digest was the same before and after every change below.
One thread is pinned to a Zen 5 core: the 5c cores are a third slower and the
scheduler picks either.

| What | Before | After |
|---|---|---|
| 3,000 containers, one thread, native Linux | 28.8 s | 26.2 s |
| allocations and reallocations a container | 51,884 and 10,687 | 45,692 and 9,912 |
| 1,600 containers, 16 threads, Windows build under Wine, switch unset | 7.33 and 6.94 s (117 and 110 s of CPU) | 6.18 and 6.47 s (98 and 103 s) |
| the same with `VICTORY_HEAP=stripes` | (no such switch) | 2.92 and 2.92 s (46 s) |
| 1,600 containers, 16 threads, native Linux | 3.03 s (48 s of CPU) | not run again |

- **Where a translation's time is.** 53 % of the samples are in the structure
  pass. The slowest 5 % of the containers take 71 % of the time, and compute
  programs 73 %. Over the 3,000 containers `Bools::ite` is called 8.35 million
  times and makes 115 million nodes.
- **The process heap under Wine makes translating threads wait.** The same
  code on 16 threads took 2.6 times the CPU under Wine that it took built for
  Linux. `VICTORY_HEAP=stripes` (`crates/victory-gpu/src/heap.rs`, off by
  default) gives each group of threads a private heap of the system's own and
  takes the Windows build to the Linux build's time. On one thread it costs
  2 % (16.9 s to 17.2 s).
- **Not shown.** Any of this in the title or under Proton: a precompile needs a
  device, so none was run, and no play was started. Peak commit with the
  switch. Windows itself, and macOS. What in the translator's mix of blocks
  Wine's heap is slow at: small blocks alone and a block grown by doubling to
  1 MiB, tried as loops on 1, 4 and 16 threads, took the same time on both
  heaps (issue #123).
- **Beside it, for #23 and #26.** A probe of `GetWriteWatch`, `VirtualProtect`
  and `VirtualQuery` under Wine by size of range and by busy threads, and run
  6's figures for the askings, are in those issues' comments of this date.
