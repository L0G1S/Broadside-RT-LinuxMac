#!/usr/bin/env bash
# The Linux counterpart of PLAY.cmd: runs `victory.exe play` under Proton with the options and
# the --set lists PLAY.cmd passes (tests/linux/test_play_proton.py holds the two against each
# other), in a prefix of its own, with what the runs under Proton were found to need.
#
#   scripts/play-proton.sh --game <folder or game_scarlett_master.exe> [options]
#
# What PLAY.cmd asks, with its defaults:
#   --res 1440|1080to1440|4k|wide|ultrawide   --width <2560..7680>   (1440 high; not with --series-s)
#   --series-s          the Series S profile        --window          not full screen
#   --dlss quality|balanced|performance|dlaa|off    --no-rr           no Ray Reconstruction
#   --fg ready|none|2..6                            --reflex boost|on|off
#   --hdr  --hdr-white <80..1000>                   --fps <1..1000>   --ui band|stretch
#   --speed 1..8        as PLAY.cmd numbers them: 1 fast (default), 3 plain, 4 the title's ray
#                       tracing emulated, 2 and 5 to 8 on the RTX cores. Ray tracing is never on
#                       unless asked for, as there
#   --set NAME=VALUE    one switch more, as often as needed; it goes over everything here
#   --precompile [all]  translate and build ahead, start nothing
#
# What Linux adds:
#   --prefix <folder>   default: ~/.local/share/victory-proton/prefix
#   --victory <file>    default: beside the title, else this checkout's release build
#   --proton <folder>   default: Proton Experimental of the Steam libraries here
#   --runner umu|proton default: umu-run where it is installed, else the Proton's own `proton run`
#   --amd               the AMD and Intel mode, LaunchAMD.bat's: see below
#   --card <name>|any   the card by (a part of) its name; default: the NVIDIA one where there is
#                       more than one card (a PRIME laptop); with --amd the AMD or Intel one
#   --vram-budget <MB>  VICTORY_VRAM_BUDGET_MB; none unless it is asked for (see below)
#   --dxc <folder>      DXC's dxcompiler.dll and dxil.dll, where they are not beside victory.exe
#   --plain             none of the vkd3d-proton work-arounds, to measure each against its absence
#   --null-sink         a sound device that goes nowhere, for a PC without one
#   --no-input-method   Wine's X11 input method set aside in the prefix (see below)
#   --proton-log        Proton's log, filtered, into the log folder
#   --fetch             get the files this start needs and lacks, and no others, through scripts/get-*.sh:
#                       NVIDIA's DLSS files (with DLSS on) and Ray Reconstruction's two (with that on) into
#                       the prefix, AMD's loader and frame generation files (--amd --fg fsr4) into the
#                       prefix, and Microsoft's DXC into this launcher's cache folder (see below)
#   --close-on-fault    at the first stop sign (below) ask the title's window to close, once
#   --minutes <N>       ask the same after N minutes (1 to 1440), whether or not a sign came
#   --minutes-from-window  count --minutes from when the title's window first opens (so a first-start
#                       preload does not use up the clock; needs --minutes)
#   --warm-jobs <N>     VICTORY_WARM_JOBS=<N> (1 to 64): cap the warm's concurrent processes for
#                       --precompile and automatic first-start preload (refused with --tool)
#   --tool <words>      run `victory.exe <words>` in the same environment, for example --tool config;
#                       takes all that follows it, so it goes last (after --dry-run too)
#   --steam             Steam starts it, and this is the wrapper in its launch options (see below)
#   --dry-run           print what would be run and set, and do nothing
#   --check             run the preflight (below) and say what each check looked at and what it makes
#                       of it, one line each; start nothing (not with --dry-run, --precompile,
#                       --fetch or --tool). --game is not needed: the checks are of this PC. With it
#                       the title's folder, victory.exe and Proton are looked at too, and a missing
#                       one is a refusal. Ends with 2 where a start would have been refused, else 0
#
# --steam, for the title added to Steam as a non-Steam game (docs/linux-proton.md, "Started from Steam"): the
# game's target in Steam is victory.exe itself, its compatibility tool is forced to Proton Experimental, and
# its launch options are
#
#   /path/to/scripts/play-proton.sh --steam --game <the title's folder> [options] -- %command%
#
# Steam replaces %command% with its own command line (its runtime's entry point, Proton's `proton
# waitforexitandrun` and victory.exe) and runs this script with it. Nothing goes after %command%.
#   - taken from Steam: the words after -- (Steam's command; this runs them as they are, each word as one
#     argument of its own, never through a shell, after the same inhibitor and with the same watcher, record
#     and kernel's log as a start without --steam); the Proton build and the runtime, which are Steam's;
#     the prefix, which is STEAM_COMPAT_DATA_PATH (its pfx folder is the prefix every place below follows:
#     the settings file, the log folder, NVIDIA's and AMD's files, --fetch's, the restart request's name, the
#     input method); victory.exe, which is the last word of Steam's command; and the rest of Steam's
#     environment (STEAM_COMPAT_*, SteamAppId, the overlay's), which is left as it is.
#   - taken from here, as in any start: --game (Steam's target is victory.exe, not the title), the options
#     and the --set list, which go after Steam's command as victory.exe's own arguments (play, the title's
#     executable, the options, the --set list); the work-arounds, the caches and the card's name, set in
#     the environment Steam's command is run in; the run's record and the kernel's log; the restarts.
#   - no umu-run and no proton of this script's own is run, and no prefix or Proton is chosen: --prefix,
#     --proton, --runner and --victory choose what Steam chooses and are refused, and so are --tool and
#     --precompile (a terminal's, not a launch from Steam's). A start without STEAM_COMPAT_DATA_PATH, or
#     without words after --, or with the prefix not made yet, is refused with a sentence. The prefix is made
#     by Steam's own first start (the title's launch options empty, or %command% alone): this script does not
#     make a prefix of Steam's, and says so. --dry-run and --check work as without --steam (--check without
#     a start of Proton's; it looks at the files and says Proton is Steam's).
#   - --no-input-method runs Proton's `run reg.exe` through Steam's command up to its `proton` word (the
#     one followed by waitforexitandrun or run); where there is none it says so and sets nothing.
#   - a restart the menu asks for starts Steam's command again with the request's arguments, as victory.exe
#     is started again without --steam. Not tried from a real Steam: see the section named above.
#
# --fetch downloads files that are not ours, under their makers' licences, each from its maker's own
# server: NVIDIA's DLSS (Streamline) files from github.com/NVIDIA-RTX/Streamline (about 260 MB, of which
# 70 MB are kept, 116 MB with Ray Reconstruction), AMD's two FidelityFX files from
# github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK (about 30 MB) and Microsoft's DirectX Shader Compiler
# from nuget.org (about 46 MB). The scripts print their own licence notes while they run and save the
# makers' licence files beside what they get; read them. What a script says reaches this terminal as it
# says it. A script that fails stops the start with its status: the scripts keep nothing that does not
# match, and nothing half fetched is used. A file that is there is not fetched again, and a script whose
# files are all there is not called at all (--fetch says what it found). Nothing is fetched without --fetch,
# for --tool or for --check, and --dry-run --fetch says which scripts would be called and calls none.
#   - DXC goes into <cache>/dxc (the cache folder is ~/.cache/victory-proton, or under XDG_CACHE_HOME), not
#     beside victory.exe: this launcher only reads the title's folder, and victory.exe may lie beside it. It
#     is a download that can be made again, as the cache's other files are, and one copy serves every
#     prefix. The start finds it as it finds a folder given with --dxc: it passes VICTORY_DXC with its
#     path, and does so on later starts too, with or without --fetch. DXC beside victory.exe is used as it
#     is and nothing is fetched; so with --dxc <folder>, or a --set VICTORY_DXC=..., which win over all.
#   - VICTORY_FETCH_MIRROR, a folder or a file:// or https:// address the scripts ask in place of the
#     makers' servers (for tests and for mirrors): the one VICTORY_ variable of your shell that is not
#     cleared. It is read here, only with --fetch, handed to the fetch scripts alone and never to the
#     title's own environment, and said before the scripts are called.
#
# F1's restarts (SAVE AND RESTART, PRELOAD, CLEAR SHADERS, the save import) start PowerShell, which is a stub
# under Proton: the game just ended. Here the launcher restarts it. At every start of the title (not --tool,
# not --precompile) it passes two switches, after its own and before yours:
#   --set VICTORY_ORDERLY_END=1                the title's every end goes through the layer's orderly end (a
#                                              closed window, --minutes and --close-on-fault too, not only a restart)
#   --set VICTORY_RESTART_FILE=Z:\...          where the menu writes its request for a restart, in place of
#                                              starting PowerShell; the Windows path of the request below
# --set goes over both as it does over the rest: --set VICTORY_ORDERLY_END=0 and --set VICTORY_RESTART_FILE=
# (empty) turn them off, for a comparison. A restart file of your own is refused: the launcher could not read it.
# The request is <cache>/restart/request-<12 hex of the prefix's path> ("restart request:" in --dry-run), a
# folder of this launcher's own, neither the title's nor this repository. Before every start the file and its
# <file>.asked are removed. The layer writes the request to <file>.asked and renames it to <file> as the last
# act of its end, so a run that died in between asked for nothing. The lines are `victory restart 1`,
# `then play|preload|clear-shaders`, one `arg <text>` for each argument (`\\`, `\n` and `\r` are escapes), `drained
# yes|no <ms>` and `end`. When the program has ended and left a whole request, it is started again: the same
# victory.exe, in the same environment and prefix, with the request's arguments, each decoded and handed over
# as one argument of its own (never through a shell, eval or word splitting: spaces, quotes, $(...), a
# backslash, a leading dash and an empty argument arrive as they were written). The request names no program,
# adds no environment and changes no prefix. It is not started again, and a sentence says which case it was,
# where the file is there but is not whole (only <file>.asked, no `end`, a version line or a `then` it does
# not know, a first argument that is not `play`, a line it does not know), where the card was not drained
# (`drained no`: until runs show how often that comes), the program's status is not 0, the kernel's log has a
# stop sign (a card that faulted is not started on again; where the log cannot be read the same, as a fault
# could not be seen), --close-on-fault or --minutes asked the window to close (that end was asked for here,
# not by the menu), or there were more than 3 restarts in a row, each of a run shorter than 300 seconds (a
# guess, against a title that asks for a restart at once every time). A run that left no request ends as
# before and is told nothing. `then preload` is answered with a plain restart and a line that says so: the
# preload starts the precompile's processes on the card, whose limit has not been tried there. `then
# clear-shaders` is a restart whose one start has VICTORY_CLEAR_SHADERS=1 in its environment, as the
# menu's restart on Windows sets it (`$env:VICTORY_CLEAR_SHADERS='1'` before the command): victory.exe
# reads it from the process' environment at the start of `play`, before it clears the VICTORY_ variables
# of the environment and applies --set (apps/victory/src/main.rs), so a --set VICTORY_CLEAR_SHADERS=1 would
# be read too late and is not used for it. It then deletes the cache's `shaders` and `pipelines` folders
# (not the translated title, settings, saves or logs) before the title runs, and says what it freed. The
# variable is exported for that start alone and unset when it has ended, so a later restart of the series
# (`then play`) clears nothing, and it is not among the arguments the request carries. One sentence says
# so when the start is made, and the run's record has a `restart environment` line.
# What belongs to one run and what to all of them: the run's record, the kernel's lines, the watcher (so
# --close-on-fault and --minutes hold for the whole series: the time counts from the first start and is
# not begun again at a restart) and --fetch (before the first start only) are one for all of them; each
# start has its own systemd-inhibit and its own log, which the program writes. The record says each restart
# and its arguments; the status is the last start's (3 where the kernel logged a stop sign in any).
# The last line, "the run's record and log", is said once, after the last start, and means as before: the
# record of everything started here and the folder of the logs. --tool and --precompile run once.
# Never tried with a real title: a real program writing a real request under Proton.
#
# Differences from PLAY.cmd: nothing is asked, choices are not remembered, and what F1 saved is
# left in its file (it goes over the options here, as it does for `victory play`; --set goes over
# it). The title's folder is only read. A run is never ended by force from here: Ctrl+C and a closed
# terminal do not reach it, and it ends from its own window. Nothing is killed: --close-on-fault and
# --minutes only ask, as a click on the window's close button does, once, and a title that does not
# answer goes on. They need wmctrl (and a window it can list: X or XWayland); without it they are
# refused at the start. The window asked is one that was not there before the start and whose
# process' command line holds victory.exe's file name, and no other.
#
# --amd, for a PC whose card is an AMD or Intel one (LaunchAMD.bat's counterpart; the test
# tests/linux/test_play_proton.py holds the two against each other as it does PLAY.cmd):
#   - the game's own upscaling: --dlss off, and no Ray Reconstruction, NVIDIA frame generation,
#     Reflex or ray tracing on the RTX cores. What asks for one is refused: --dlss other than off,
#     --fg ready, none or 2 to 6, --reflex boost or on, --speed 2 and 5 to 8. --speed 1, 3 and 4 are as without it, and the title's ray tracing is emulated only.
#   - --fg off (the default) or --fg fsr4: AMD FSR 4 frame generation, 2x, experimental, the Series X
#     profile only (not with --series-s). It needs AMD's loader and frame generation files in one
#     folder with the upscaler's: where victory.exe looks (the prefix's victory/amd-fidelityfx, then a
#     fidelityfx or amd-sdk/FidelityFX/bin folder or the files themselves beside victory.exe). Where
#     they are not there the start has none, and says so. --fetch gets the first two (scripts/get-amd-fsr.sh,
#     into the prefix's victory/amd-fidelityfx, the first folder looked in); the upscaler's file is
#     in AMD's own SDK, no script here gets it, and where it is not in that folder --fetch says so and the
#     start goes on without FSR 4 frame generation, as it does without --fetch. victory.exe's own get-fsr
#     goes through PowerShell, which is a stub under Proton.
#     A --set VICTORY_FIDELITYFX_DIR=... is not looked into: it is passed and victory.exe says.
#   - the frame generation unlocker (an NVIDIA mod) is set to nothing, over what F1 saved.
#   - the rows of F1's saved choices that are NVIDIA's (the DLSS mode, Ray Reconstruction, frame
#     generation and its type, Reflex, the RTX cores) are taken out of victory-settings.txt in the
#     prefix's victory folder, where it is there and before every start, since a DLSS row left in
#     would turn DLSS back on over --dlss off. Every other line stays byte for byte, the file is not
#     made where it is not there, and --dry-run says what would go and changes nothing. A row is
#     found as victory.exe reads one (the name before the first = without its blanks) in any case of
#     letters, as the .bat's findstr does. The rows the .bat takes over for its own choices (the picture
#     size, the cap, the console, HDR, the window, the interface, the title's ray tracing) are left in
#     the file: here nothing is remembered, and F1's saved rows go over the options anyway.
#   - nvidia-smi is not asked: no NVIDIA driver, card or Reflex is judged, and a laptop's NVIDIA card
#     is not woken for it. The card that renders, without --card, is the AMD or Intel one where there
#     is one such card beside another maker's (the plan's Phase 12: the laptop's Radeon, by name): its
#     maker's name is the filter, since /sys has no card names. Two or more such cards are not decided
#     (--card <name> says). --check judges the PC so. The work-arounds found on NVIDIA cards stay as
#     they are (--plain leaves them out); the kernel's log is still read for NVIDIA's stop signs and
#     out-of-memory kills only: an AMD or Intel card's own faults are not looked for yet.
#   Never tried on an AMD or Intel card.
#
# The preflight, before every start (the same lines with --check): a warning where memory is under 25
# GB free, swap and zram together under 8 GB, vm.max_map_count under 262144, /dev/ntsync is absent,
# the disk is under 20 GB free where the prefix goes or under 8 GB where the caches go, the kernel
# is older than 6.7 (the write watch's tracking), the NVIDIA driver is older than 615 (Reflex; not
# with --reflex off or --amd), other programs hold 512 MB or more of the NVIDIA card's memory and leave
# the title under 8192 MB of it (it says which programs, by nvidia-smi; not with --amd), the kernel's log
# cannot be read, no sound server answers, which of several
# makers' cards renders is not decided, or the card that renders has no screen on it (every frame
# crosses to the other card). A refusal where there is no display and no prefix yet, no sound
# device (--null-sink gives one), or --close-on-fault or --minutes cannot work (no kernel's log for
# the first, wmctrl cannot list windows for either). The card that renders and the screens on each
# card are read from /sys/class/drm. PLAY_PROTON_ROOT, for the tests, is a folder that /proc, /sys
# and /dev are read under; unset they are read where they are.
#
# While the run goes, every 5 seconds the kernel's log since the start is read for the stop signs
# below. The first time one is there it is said here and, where notify-send is installed, shown as
# a critical notice; the run is left alone unless --close-on-fault is given. The reading ends with
# the run and leaves no process behind.
#
# Ends with the program's own status (--check: see there; with restarts, the last start's), or with 3 where that was 0
# and the kernel logged, during the run, an Xid, a failed mapping of the card's memory or an out-of-memory kill: such
# a run has failed.
set -euo pipefail

die() { echo "play-proton: $*" >&2; exit 2; }
# (a terminal that was closed, or a pipe nobody reads, takes no more output: that ends nothing here)
say() { echo "play-proton: $*" || true; }
warn() { echo "play-proton: warning: $*" >&2 || true; }

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(dirname "$here")

game= victory= prefix=${XDG_DATA_HOME:-$HOME/.local/share}/victory-proton/prefix proton= runner=
res=1440 width= series_s= window= dlss=quality rr=1 fg=ready hdr= hdr_white=203 fps=1000 ui=band
reflex=boost speed=1 card=auto budget= dxc= plain= null_sink= no_im= proton_log= fetch= dry=
precompile= every= close_on_fault= minutes= minutes_from_window= warm_jobs= check= amd= given=' ' tool=()
steam_mode= steam_cmd=() steam_dd=
cache=${XDG_CACHE_HOME:-$HOME/.cache}/victory-proton
sets=()
# VICTORY_FETCH_MIRROR is read here, once, before the start clears every VICTORY_ variable of the shell
# (where the run begins), and it is the one that is not lost with them: it does not switch anything of the
# layer, it is where get-*.sh ask for their files in place of the makers' servers, and someone who set it
# set it for those scripts. It is handed to them alone, only when --fetch calls them (never into the title's
# environment) and it is said before they are called. Not taken from a shell for a start without --fetch:
# there it is cleared and said so, as every other VICTORY_ variable is.
fetch_mirror=${VICTORY_FETCH_MIRROR:-}

need() { [[ $# -ge 2 && -n $2 ]] || die "$1 needs a value"; }
while (($#)); do
    # which options were asked for, whatever value they have: with --amd their defaults are other ones,
    # and a default is not told from the same word asked
    case $1 in --dlss|--fg|--reflex|--prefix|--proton|--runner|--victory) given+="$1 " ;; esac
    case $1 in
        --game) need "$@"; game=$2; shift ;;
        --victory) need "$@"; victory=$2; shift ;;
        --prefix) need "$@"; prefix=$2; shift ;;
        --proton) need "$@"; proton=$2; shift ;;
        --runner) need "$@"; runner=$2; shift ;;
        --res) need "$@"; res=$2; shift ;;
        --width) need "$@"; width=$2; shift ;;
        --series-s) series_s=1 ;;
        --window) window=1 ;;
        --dlss) need "$@"; dlss=$2; shift ;;
        --no-rr) rr= ;;
        --fg) need "$@"; fg=$2; shift ;;
        --hdr) hdr=1 ;;
        --hdr-white) need "$@"; hdr_white=$2; shift ;;
        --fps) need "$@"; fps=$2; shift ;;
        --ui) need "$@"; ui=$2; shift ;;
        --reflex) need "$@"; reflex=$2; shift ;;
        --speed) need "$@"; speed=$2; shift ;;
        --set) need "$@"; sets+=("$2"); shift ;;
        --amd) amd=1 ;;
        --card) need "$@"; card=$2; shift ;;
        --vram-budget) need "$@"; budget=$2; shift ;;
        --dxc) need "$@"; dxc=$2; shift ;;
        --plain) plain=1 ;;
        --null-sink) null_sink=1 ;;
        --no-input-method) no_im=1 ;;
        --proton-log) proton_log=1 ;;
        --fetch) fetch=1 ;;
        --dry-run) dry=1 ;;
        --close-on-fault) close_on_fault=1 ;;
        --minutes) need "$@"; minutes=$2; shift ;;
        --minutes-from-window) minutes_from_window=1 ;;
        --warm-jobs) need "$@"; warm_jobs=$2; shift ;;
        --check) check=1 ;;
        --steam) steam_mode=1 ;;
        # Steam's command, whole: every word after the first -- is one word of it
        --) steam_dd=1; shift; steam_cmd=("$@"); break ;;
        --precompile) precompile=1; if [[ ${2:-} == all ]]; then every=1; shift; fi ;;
        --tool) shift; (($#)) || die "--tool needs a command"; tool=("$@"); break ;;
        -h|--help) sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed -E '$d; s/^# ?//'; exit 0 ;;
        *) die "not an option: $1 (--help lists them)" ;;
    esac
    shift
done

# ---- --steam: what Steam chooses is not chosen here ----
if [[ -n $steam_mode ]]; then
    for s in --prefix --proton --runner --victory; do
        [[ $given != *" $s "* ]] || die "$s chooses what Steam chooses (the prefix is STEAM_COMPAT_DATA_PATH, Proton and its runtime are Steam's, victory.exe is the game's target in Steam): no $s with --steam"
    done
    ((${#tool[@]} == 0)) || die "--tool is for a terminal, and takes everything after it, so it leaves no room for -- %command%: no --tool with --steam"
    [[ -z $precompile ]] || die "--precompile is for a terminal, and --steam starts the title from Steam: no --precompile with --steam"
    launch_options="the launch options in Steam must be: $0 --steam --game <the title's folder> [options] -- %command%"
    [[ -n ${STEAM_COMPAT_DATA_PATH:-} ]] || die "--steam, and STEAM_COMPAT_DATA_PATH is not set: Steam sets it for a game that runs under Proton, so this is not a start from Steam, or the game's compatibility tool is not set to Proton (in its properties, Compatibility). $launch_options"
    [[ $STEAM_COMPAT_DATA_PATH == /* ]] || die "STEAM_COMPAT_DATA_PATH is not an absolute path: $STEAM_COMPAT_DATA_PATH"
    ((${#steam_cmd[@]})) || die "--steam has no command after --: Steam's own command line, %command%, goes there. $launch_options"
    [[ ${steam_cmd[0]} != %command% ]] || die "the words after -- are the text %command%, which Steam did not replace: the launch options are only read by Steam, so start the game from Steam. $launch_options"
    prefix=${STEAM_COMPAT_DATA_PATH%/}
elif [[ -n $steam_dd ]]; then
    die "-- (Steam's command) is for --steam: not an option here"
fi

# ---- what was asked ----
one_of() { local what=$1 got=$2; shift 2; local v; for v; do [[ $got == "$v" ]] && return 0; done; die "$what is one of: $*"; }
# a whole number from $3 to $4 (no leading 0: the shell reads that as octal)
whole() { [[ $2 =~ ^[1-9][0-9]{0,5}$ ]] && (($2 >= $3 && $2 <= $4)) || die "$1 is a whole number from $3 to $4"; }
one_of --res "$res" 1440 1080to1440 4k wide ultrawide
one_of --dlss "$dlss" quality balanced performance dlaa off
if [[ -z $amd ]]; then
    [[ $fg != off && $fg != fsr4 ]] || die "--fg $fg is the AMD and Intel mode's: it goes with --amd"
    one_of --fg "$fg" ready none 2 3 4 5 6
else
    one_of --fg "$fg" ready none 2 3 4 5 6 off fsr4
fi
one_of --reflex "$reflex" boost on off
one_of --ui "$ui" band stretch
[[ -z $runner ]] || one_of --runner "$runner" umu proton
whole --fps "$fps" 1 1000
whole --hdr-white "$hdr_white" 80 1000
whole --speed "$speed" 1 8
if [[ -n $width ]]; then
    whole --width "$width" 2560 7680
    ((width % 8 == 0)) || die "--width goes in steps of 8"
    [[ -z $series_s ]] || die "the Series S profile has no picture size of its own: no --width with it"
    [[ $res == 1440 ]] || die "--width is a size of its own: no --res with it"
fi
if [[ -n $amd ]]; then
    # LaunchAMD.bat always passes --dlss off and gives DLSS, Ray Reconstruction, NVIDIA frame generation,
    # Reflex and the RTX cores no switch at all. What asks for the opposite is a contradiction; what asks
    # for what --amd does anyway (--dlss off, --reflex off, --no-rr) is not.
    [[ $given == *" --dlss "* ]] || dlss=off
    [[ $dlss == off ]] || die "--amd has no DLSS, the game's own upscaling runs: no --dlss $dlss with it (--dlss off is what it does)"
    [[ $given == *" --fg "* ]] || fg=off
    case $fg in off|fsr4) ;; *) die "--amd has no NVIDIA frame generation: no --fg $fg with it (--fg off or fsr4)" ;; esac
    [[ $given == *" --reflex "* ]] || reflex=off
    [[ $reflex == off ]] || die "--amd has no Reflex: no --reflex $reflex with it (--reflex off is what it does)"
    case $speed in 2|5|6|7|8) die "--amd has no ray tracing on the RTX cores: no --speed $speed with it (1, 3 and 4 are left)" ;; esac
    [[ $fg != fsr4 || -z $series_s ]] || die "AMD FSR 4 frame generation is for the Series X profile: no --fg fsr4 with --series-s"
fi
[[ -z $budget ]] || whole --vram-budget "$budget" 2048 999999
[[ -z $minutes ]] || whole --minutes "$minutes" 1 1440
[[ -z $minutes_from_window || -n $minutes ]] || die "--minutes-from-window needs --minutes <N>"
[[ -z $warm_jobs ]] || whole --warm-jobs "$warm_jobs" 1 64
[[ -z $warm_jobs || ${#tool[@]} -eq 0 ]] || die "--warm-jobs passes --set VICTORY_WARM_JOBS, which --tool drops: pass --jobs <N> to --tool warm instead, or use --precompile --warm-jobs <N>"
# the window is asked to close through wmctrl and nothing else: no signal is ever sent to the run, so
# without it the options cannot be kept, and a run that was meant to end by itself would go on
if [[ -n $close_on_fault || -n $minutes ]]; then
    command -v wmctrl >/dev/null || die "--close-on-fault and --minutes ask the title's window to close through wmctrl, which is not installed (nothing here ends a run by force)"
fi
if [[ -n $check ]]; then
    [[ -z $dry && -z $precompile && -z $fetch && ${#tool[@]} -eq 0 ]] || die "--check starts nothing and gets nothing: not with --dry-run, --precompile, --fetch or --tool"
fi
for s in "${sets[@]}"; do [[ $s =~ ^VICTORY_[A-Z0-9_]+= ]] || die "--set takes VICTORY_NAME=value, not: $s"; done
# --fetch gets files for a start; a tool starts nothing of the title's, so it gets nothing
fetching=
if [[ -n $fetch && ${#tool[@]} -eq 0 ]]; then fetching=1; fi
# what --fetch would call for this start: set where each need is looked at below, used by --dry-run and by the
# start. fetch_notes are what it found there already, said with --fetch only.
fetch_dlss= fetch_base= fetch_rr= fetch_dxc= fetch_amd= amd_by_hand= fetch_notes=()

# ---- what this PC has ----
# The preflight. In a start each check that finds a fault says it as a warning, or ends the start
# where it cannot go on. With --check the same checks run, each says what it looked at and what it
# makes of it, and nothing is started (see the end of this block).
# the root of /proc, /sys and /dev, for the tests: a folder of stand-in files where they are read here
proot=${PLAY_PROTON_ROOT:-}
check_refused=0 check_warned=0
# --amd's card: how many AMD and Intel cards are listed, the one chosen, its maker's name and PCI vendor
amd_n=0 amd_picked= amd_maker= amd_vendor=
# one check's outcome: its level (ok, note, warn or refuse), what it looked at, what it makes of it. In
# a start a warn is said as a warning and a refuse ends it with the sentence; ok and note say nothing.
# In --check every one is said, and a refuse is counted, not taken.
outcome() {
    local level=$1 seen=$2 text=$3
    if [[ -n $check ]]; then
        case $level in
            ok|note) say "$seen: $text" ;;
            warn) say "$seen: would warn: $text"; check_warned=$((check_warned + 1)) ;;
            refuse) say "$seen: would refuse: $text"; check_refused=$((check_refused + 1)) ;;
        esac
    else
        case $level in
            warn) warn "$text" ;;
            refuse) die "$text" ;;
        esac
    fi
}
# whole GB, rounded, from kB
gb() { echo $((($1 + 524288) / 1048576)); }

nvidia() { command -v nvidia-smi >/dev/null && timeout 15 nvidia-smi --query-gpu="$1" --format=csv,noheader,nounits 2>/dev/null | head -n 1; }
# The programs that hold memory of the first NVIDIA card (the one the queries above are of), the largest
# first, as nvidia-smi's process monitor lists them: "name N MB, name N MB", five at most and how many
# more. Nothing where it lists none or cannot be read. The monitor's columns are found by their names in
# its first line, since a driver can add one (620.70 has ccpm between fb and command), and a name is
# what stands from the command column to the line's end; without that line they are taken as pid second,
# fb fourth and the name the last word.
card_holders() {
    command -v nvidia-smi >/dev/null || return 0
    timeout 15 nvidia-smi pmon -i 0 -c 1 -s m 2>/dev/null | awk '
        BEGIN { pid = 2; fb = 4; name = 0 }
        /^#/ {
            if (!named) for (i = 2; i <= NF; i++) { if ($i == "pid") pid = i - 1; else if ($i == "fb") fb = i - 1; else if ($i == "command") name = i - 1 }
            named = 1
            next
        }
        $pid ~ /^[0-9]+$/ && $fb ~ /^[1-9][0-9]*$/ {
            n = $(name ? name : NF)
            if (name) for (i = name + 1; i <= NF; i++) n = n " " $i
            print $fb, n
        }' | sort -k1,1nr | awk '
        NR <= 5 { out = out (NR > 1 ? ", " : "") substr($0, index($0, " ") + 1) " " $1 " MB" }
        END { if (NR > 5) out = out " and " NR - 5 " more"; if (NR) print out }'
}
# the NVIDIA card's own words, how many makers' cards there are, and the card a start renders on
look_at_cards() {
    if [[ -n $amd ]]; then
        # --amd asks nvidia-smi nothing: no NVIDIA card is judged, and on a laptop the query would wake the
        # NVIDIA card that renders nothing
        nv_name= nv_total= nv_used= nv_driver=
    else
        nv_name=$(nvidia name || true) nv_total=$(nvidia memory.total || true) nv_used=$(nvidia memory.used || true)
        nv_driver=$(nvidia driver_version || true)
    fi
    card_count=$(cat "$proot"/sys/class/drm/card*/device/vendor 2>/dev/null | sort -u | wc -l || true)
    card_asked=$card
    if [[ $card == auto ]]; then
        card=any
        if [[ -n $amd ]]; then
            # the AMD and Intel cards listed (of both makers together), and the one to render on where there
            # is one of them beside another maker's. /sys holds no card names, so the maker's own word is the
            # name asked for: RADV's and ANV's device names begin with AMD and Intel
            local d vendor
            amd_n=0 amd_picked= amd_vendor=
            for d in "$proot"/sys/class/drm/card*; do
                [[ ${d##*/} != *-* && -f $d/device/vendor ]] || continue
                vendor=$(<"$d/device/vendor")
                case $vendor in 0x1002) amd_n=$((amd_n + 1)) amd_vendor=$vendor amd_maker=AMD ;; 0x8086) amd_n=$((amd_n + 1)) amd_vendor=$vendor amd_maker=Intel ;; esac
            done
            if ((amd_n == 1 && card_count > 1)); then card=$amd_maker amd_picked=1; fi
        elif [[ -n $nv_name && $card_count -gt 1 ]]; then card=$nv_name; fi
    fi
}

# Which card renders and which outputs are connected on which card, from /sys/class/drm (no program
# on the card). The card renders on is the NVIDIA one when $card is its name, and then it is a
# fault if the screen is on the other card: every frame goes across to it (PRIME) before it is shown.
# A card that --card names and is not the NVIDIA one cannot be told apart in /sys, which holds no
# names, only makers.
cards_and_outputs() {
    local d name maker vendor driver o connected on_nvidia=() renders= on_amd=
    if [[ $card != any && -n $nv_name && ${nv_name,,} == *"${card,,}"* ]]; then renders=1; fi
    for d in "$proot"/sys/class/drm/card*; do
        name=${d##*/}
        [[ $name != *-* && -f $d/device/vendor ]] || continue
        vendor=$(<"$d/device/vendor")
        case $vendor in 0x10de) maker=NVIDIA ;; 0x1002) maker=AMD ;; 0x8086) maker=Intel ;; *) maker="maker $vendor" ;; esac
        driver=$(basename "$(readlink "$d/device/driver" 2>/dev/null || echo unknown)")
        connected=()
        for o in "$d"-*; do
            [[ -f $o/status && $(<"$o/status") == connected ]] || continue
            o=${o##*/}; o=${o#"$name"-}
            case $o in eDP-*|LVDS-*|DSI-*) o="$o (the PC's own panel)" ;; esac
            connected+=("$o")
        done
        if [[ $vendor == 0x10de ]]; then on_nvidia+=("${connected[@]}"); fi
        if [[ -n $amd_picked && $vendor == "$amd_vendor" ]]; then on_amd+="${on_amd:+ }${connected[*]}"; fi
        [[ -z $check ]] || say "drm $name: $maker, driver $driver, connected outputs: ${connected[*]:-none}"
    done
    if ((card_count == 0)); then
        outcome note "cards: none under $proot/sys/class/drm" "not judged: which card renders and where the screen is cannot be read here"
    elif [[ -n $amd && $card_asked == auto ]] && ((amd_n == 0)); then
        outcome warn "render card: no AMD or Intel card is listed, $card_count makers' cards" "--amd is for an AMD or Intel card and none is listed here: which card renders is left to Vulkan (--card <name> says)"
    elif ((card_count <= 1)); then
        outcome ok "render card: the only maker's card here" "there is no choice to make${nv_name:+: $nv_name}"
    elif [[ -n $amd_picked ]]; then
        outcome ok "render card: $card" "taken because --amd is for a card without NVIDIA's features and this is the only AMD or Intel card, beside another maker's; VKD3D_FILTER_DEVICE_NAME and DXVK_FILTER_DEVICE_NAME are set to the maker's name, as /sys holds no card names (--card <name> names another)"
        if [[ -n $on_amd ]]; then
            outcome ok "screen: $on_amd on the $card card" "a frame is shown by the card that drew it"
        else
            outcome warn "screen: none connected on the $card card" "no screen is connected on the card that renders: every frame crosses to the other card to be shown (a monitor on its own port avoids it)"
        fi
    elif [[ -n $amd && $card_asked == auto ]]; then
        outcome warn "render card: not decided, $amd_n AMD and Intel cards" "which of them renders is left to Vulkan: --card <name> says"
    elif [[ -n $renders ]]; then
        outcome ok "render card: $card" "named by --card, or taken because it is an NVIDIA card beside another maker's; VKD3D_FILTER_DEVICE_NAME and DXVK_FILTER_DEVICE_NAME are set to its name"
        if ((${#on_nvidia[@]})); then
            outcome ok "screen: ${on_nvidia[*]} on the NVIDIA card" "a frame is shown by the card that drew it"
        else
            outcome warn "screen: none connected on the NVIDIA card" "no screen is connected on the card that renders: every frame crosses to the other card to be shown (a monitor on the NVIDIA card's own port avoids it)"
        fi
    elif [[ $card == any && $card_asked != any ]]; then
        outcome warn "render card: not decided, $card_count makers' cards and no NVIDIA one answers nvidia-smi" "which of $card_count cards renders is left to Vulkan: --card <name> says"
    elif [[ $card == any ]]; then
        outcome note "render card: --card any, $card_count makers' cards" "whichever Vulkan lists first renders, as asked"
    else
        outcome note "render card: --card $card" "its screen cannot be told from /sys, which holds no card names: not judged"
    fi
}

pc_checks() {
    local has_display= kernel_release swaps zram_kb disk_kb total_kb mem_total_mb d cache_free_kb want_kb
    [[ -z ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] || has_display=1
    if [[ -n $amd ]]; then outcome note "mode: --amd" "this PC is judged as an AMD or Intel one: no NVIDIA card, driver or Reflex is looked at"; fi
    if [[ ! -d $prefix/pfx && -z $has_display ]]; then
        outcome refuse "display: none, and the prefix is not made" "no display, and no prefix yet: the first start of a prefix does not end without one"
    elif [[ -n $has_display ]]; then
        outcome ok "display: ${DISPLAY:+DISPLAY=$DISPLAY }${WAYLAND_DISPLAY:+WAYLAND_DISPLAY=$WAYLAND_DISPLAY}" "there is one"
    else
        outcome ok "display: none, but the prefix is made" "a start does not need one now"
    fi
    mem_mb=$(awk '/^MemAvailable:/ {print int($2 / 1024)}' "$proot/proc/meminfo")
    mem_total_mb=$(awk '/^MemTotal:/ {print int($2 / 1024)}' "$proot/proc/meminfo")
    # one laptop of 32 GB, four starts from a fresh prefix: from 22 GB free it went down to 2 GB, compiles
    # were put off and it stayed at 3 fps; the three from 27 GB kept 4 to 8 GB and ran at 6 to 8 fps
    if ((mem_mb >= 25000)); then
        outcome ok "memory: $((mem_mb / 1024)) GB free of $((mem_total_mb / 1024)) GB" "enough, a start wants 25 GB free"
    else
        outcome warn "memory: $((mem_mb / 1024)) GB free of $((mem_total_mb / 1024)) GB" "only $((mem_mb / 1024)) GB of memory are free: close other programs first (a browser above all)"
    fi
    # zram counts as swap here: it is swap in memory, and the title's memory goes into it before the
    # kernel kills anything. 8 GB all together is a guess, not a measurement: the laptop that ran the
    # title had 8 GB of zram and 33 GB on disk, and no run of it was made with less.
    swaps=$(awk 'NR > 1 { if ($1 ~ /zram/) z += $3; else d += $3 } END { print z + 0, d + 0 }' "$proot/proc/swaps" 2>/dev/null || echo "0 0")
    read -r zram_kb disk_kb <<<"$swaps"
    total_kb=$((zram_kb + disk_kb))
    if (($(gb "$total_kb") >= 8)); then
        outcome ok "swap: $(gb "$zram_kb") GB of zram and $(gb "$disk_kb") GB on disk, beside $((mem_total_mb / 1024)) GB of memory" "enough, 8 GB or more are wanted"
    else
        outcome warn "swap: $(gb "$zram_kb") GB of zram and $(gb "$disk_kb") GB on disk, beside $((mem_total_mb / 1024)) GB of memory" "under 8 GB of swap and zram: where memory runs out the kernel kills the title at once (zram or a swap file makes room)"
    fi
    map_count=$(cat "$proot/proc/sys/vm/max_map_count" 2>/dev/null || echo 0)
    if ((map_count >= 262144)); then
        outcome ok "vm.max_map_count: $map_count" "enough, 262144 are wanted"
    else
        outcome warn "vm.max_map_count: $map_count" "vm.max_map_count is under 262144: the title keeps about 100,000 views of single pages and splits more off"
    fi
    if [[ -e $proot/dev/ntsync ]]; then
        outcome ok "/dev/ntsync: present" "Wine's waits use it"
    else
        outcome warn "/dev/ntsync: absent" "no /dev/ntsync (a kernel of 6.14 or later has it): Wine's waits are slower without it"
    fi
    free_kb=$(df -Pk "$(dirname "$prefix")" 2>/dev/null | awk 'NR == 2 {print $4}' || true)
    if [[ ! $free_kb =~ ^[0-9]+$ ]]; then
        outcome note "disk where the prefix goes: $(dirname "$prefix") is not made yet" "not judged, and a start does not judge it either"
    elif ((free_kb >= 20 * 1024 * 1024)); then
        outcome ok "disk where the prefix goes: $(gb "$free_kb") GB free" "enough, 20 GB are wanted"
    else
        outcome warn "disk where the prefix goes: $(gb "$free_kb") GB free" "less than 20 GB of disk are free where the prefix is"
    fi
    # the caches may not be made yet: the nearest folder that is there says. The driver's cache stops at
    # 4 GiB (its size above) and vkd3d-proton's grows beside it; 8 GB is twice that, a guess. Four
    # starts of one prefix left 1.4 GB there.
    d=$cache
    while [[ ! -d $d && $d != / ]]; do d=$(dirname "$d"); done
    cache_free_kb=$(df -Pk "$d" 2>/dev/null | awk 'NR == 2 {print $4}' || true)
    if [[ ! $cache_free_kb =~ ^[0-9]+$ ]]; then
        outcome note "disk where the caches go ($cache): not known" "not judged"
    elif ((cache_free_kb >= 8 * 1024 * 1024)); then
        outcome ok "disk where the caches go ($cache): $(gb "$cache_free_kb") GB free" "enough, 8 GB are wanted"
    else
        outcome warn "disk where the caches go ($cache): $(gb "$cache_free_kb") GB free" "less than 8 GB of disk are free where the shader caches go: the driver's alone can take 4 GB"
    fi
    # PAGEMAP_SCAN, which Wine's write watch asks the kernel to track written pages with, came with 6.7
    kernel_release=$(uname -r)
    if [[ ! $kernel_release =~ ^([0-9]+)\.([0-9]+) ]]; then
        outcome warn "kernel: $kernel_release" "the kernel's version cannot be read: the write watch needs 6.7 or later"
    elif ((BASH_REMATCH[1] > 6 || (BASH_REMATCH[1] == 6 && BASH_REMATCH[2] >= 7))); then
        outcome ok "kernel: $kernel_release" "6.7 or later, which the write watch's tracking needs"
    else
        outcome warn "kernel: $kernel_release" "the kernel is older than 6.7: its tracking of written pages (PAGEMAP_SCAN), which the write watch uses, is not there"
    fi
    # Reflex goes through dxvk-nvapi and needs the driver's 615 (docs/linux-macos-plan.md, Phase 6)
    if [[ -n $amd ]]; then
        outcome note "NVIDIA driver: not looked at" "not judged: --amd has no DLSS and no Reflex, and nvidia-smi is not asked"
    elif [[ -z $nv_driver ]]; then
        outcome note "NVIDIA driver: nvidia-smi gives none" "not judged: without an NVIDIA card and driver there is no Reflex and no DLSS"
    elif [[ ! $nv_driver =~ ^([0-9]+)\. ]]; then
        outcome warn "NVIDIA driver: $nv_driver" "the driver's version cannot be read: Reflex needs 615 or later"
    elif ((BASH_REMATCH[1] >= 615)); then
        outcome ok "NVIDIA driver: $nv_driver" "615 or later, which Reflex needs"
    elif [[ $reflex == off ]]; then
        outcome ok "NVIDIA driver: $nv_driver" "older than 615, which Reflex needs, but it is off here"
    else
        outcome warn "NVIDIA driver: $nv_driver" "the NVIDIA driver is older than 615: Reflex does not work (--reflex off leaves it out)"
    fi
    # What other programs hold of the card's memory before the start is not there for the title. On the
    # card of 8 GB the title filled it in the six runs it was read in (7.76 of 8.15 GB by nvidia-smi in
    # four of them, 6.3 GB of that the layer's own count: docs/linux-proton.md), so the warning is for a
    # start that leaves the title less than such a card whole (8192 MB), and only from 512 MB held, under
    # which there is little to close: the laptop's nineteen records have 41 to 194 MB in use at the start,
    # with its panel on the other card. Both figures are guesses: no run was made with more held, and
    # what it costs in frames is not measured. Who holds it is asked of nvidia-smi only where the warning
    # is given (one call more). The figure is of this moment, before anything of the title's runs: what
    # starts with the title is not in it, and nor is what the driver takes beside the title's own count
    # when its compute pipelines are made (about 1 GB on that card, the same document), which a run's
    # first budget line has in it or not by when they were made.
    nv_holders=
    if [[ -n $amd ]]; then
        outcome note "card memory: not asked of nvidia-smi" "not judged: --amd asks it nothing, and an AMD or Intel card's memory is not read here"
    elif [[ ! $nv_total =~ ^[0-9]+$ || ! $nv_used =~ ^[0-9]+$ ]]; then
        outcome note "card memory: ${nv_name:-no NVIDIA card}${nv_total:+, $nv_total MB, ${nv_used:-?} MB in use}" "not judged: what the title needs depends on the size it draws at"
    elif ((nv_used >= 512 && nv_total - nv_used < 8192)); then
        nv_holders=$(card_holders || true)
        outcome warn "card memory: $nv_name, $nv_total MB, $nv_used MB in use" "$nv_used MB of the card's $nv_total MB are in use before the start (${nv_holders:-nvidia-smi names no program}): the title has filled a card of 8 GB by itself, and what other programs hold is not there for it (close them first)"
    else
        outcome ok "card memory: $nv_name, $nv_total MB, $nv_used MB in use" "what other programs hold is not warned of (512 MB or more, with under 8192 MB left, would be); what the title needs is not judged: it depends on the size it draws at"
    fi
    cards_and_outputs
    kernel_log=1
    if journalctl -k -n 1 -q >/dev/null 2>&1; then
        outcome ok "kernel's log: can be read" "a stop sign in it will be seen"
    else
        kernel_log=
        outcome warn "kernel's log: cannot be read" "the kernel's log cannot be read: an Xid or an out-of-memory kill will not be seen"
    fi
    if [[ -n $amd ]]; then
        outcome note "stop signs: NVIDIA's and out-of-memory kills" "--amd: the kernel's log is read for NVIDIA's signs (Xid, failed mappings) and for out-of-memory kills; an AMD or Intel card's own faults are not looked for yet"
    fi
    if [[ -n $close_on_fault && -z $kernel_log ]]; then
        outcome refuse "--close-on-fault: no kernel's log" "--close-on-fault needs the kernel's log, which cannot be read (the systemd-journal group may)"
    fi
    if [[ -n $close_on_fault || -n $minutes ]]; then
        if wmctrl -lp >/dev/null 2>&1; then
            outcome ok "wmctrl: lists windows" "the title's window can be asked to close"
        else
            outcome refuse "wmctrl: cannot list windows" "wmctrl cannot list windows here (it needs X or XWayland): --close-on-fault and --minutes cannot find the title's window"
        fi
    fi
    # the title freezes on loading without a playback device (issue 305)
    sink_module=
    trap unload_sink EXIT
    sound=
    command -v pactl >/dev/null && sound=$(timeout 10 pactl info 2>/dev/null || true)
    if [[ -n $sound ]]; then
        if [[ -n $null_sink ]]; then
            if [[ -n $check ]]; then
                outcome ok "sound: a server answers, and --null-sink was asked" "a device that goes nowhere would be loaded for the run and taken back"
            else
                sink_module=$(pactl load-module module-null-sink sink_name=victory_null)
                put PULSE_SINK victory_null
            fi
        elif [[ $sound =~ (^|$'\n')Default\ Sink:\ ?(auto_null)?($|$'\n') ]]; then
            outcome refuse "sound: a server answers, and its default device is none" "no sound device: the title freezes on loading without one (--null-sink gives it one)"
        else
            outcome ok "sound: a server answers and has a default device" "the title will not freeze on loading"
        fi
    else
        outcome warn "sound: no server answers" "no sound server answers: the title freezes on loading without a playback device"
    fi
}
unload_sink() { [[ -z $sink_module ]] || pactl unload-module "$sink_module" >/dev/null 2>&1 || true; }

# --check: the checks above for this PC, and nothing started: no program of Proton's, no prefix or
# folder made, no record, no watcher. The only commands run are the ones that read: nvidia-smi's
# queries (and its list of the card's programs, only where the card's memory is warned of),
# journalctl -k -n 1, wmctrl -lp (only where --close-on-fault or --minutes is asked for),
# pactl info, uname and df. It exits with 2 where a start would have been refused, else with 0.
check_this_pc() {
    look_at_cards
    pc_checks
    say "$check_refused would refuse a start, $check_warned would warn"
    ((check_refused == 0)) || exit 2
    exit 0
}
if [[ -n $check && -z $game ]]; then
    say "files: no --game, so the title's folder, victory.exe and Proton are not looked at (the checks here are of this PC; --game adds them)"
    check_this_pc
fi

# ---- the files ----
exe_name=game_scarlett_master.exe
[[ -n $game ]] || die "--game is missing: the folder of your own dump, or its $exe_name"
[[ -d $game ]] && game=$game/$exe_name
[[ -f $game ]] || die "no $exe_name at the place --game names"
game=$(realpath -- "$game")
game_dir=$(dirname "$game")
case $game_dir/ in "$repo"/*) die "the title's files must not be inside this repository (docs/asset-policy.md)" ;; esac

if [[ -n $steam_mode ]]; then
    # victory.exe is the game's target in Steam, which is the last word of its command (what follows %command%
    # would come after it, and the launch options say nothing does). Where that word is no file, the usual places
    # are looked in, for what is read of victory.exe's folder and its name; the command is run as it is either way.
    if [[ -f ${steam_cmd[-1]} ]]; then victory=${steam_cmd[-1]}; else warn "the last word of Steam's command is no file ($(printf %q "${steam_cmd[-1]}")): victory.exe is looked for as without --steam, and Steam's command is run as it is"; fi
fi
if [[ -z $victory ]]; then
    for v in "$game_dir/victory.exe" "$repo/target/x86_64-pc-windows-msvc/release/victory.exe"; do
        if [[ -f $v ]]; then victory=$v; break; fi
    done
fi
[[ -n $victory && -f $victory ]] || die "no victory.exe: build it (docs/linux-proton.md), or name it with --victory"
victory=$(realpath -- "$victory")

steam=
for s in "$HOME/.local/share/Steam" "$HOME/.steam/steam" "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    if [[ -d $s/steamapps ]]; then steam=$s; break; fi
done
# Steam's own Proton, where its command names one: the word `proton` that a verb follows. It is only read, for
# the record and for --no-input-method; nothing is run from it but through Steam's own words.
steam_proton_at=-1
if [[ -n $steam_mode ]]; then
    for ((i = 0; i < ${#steam_cmd[@]} - 1; i++)); do
        if [[ ${steam_cmd[i]##*/} == proton && ${steam_cmd[i + 1]} =~ ^(waitforexitandrun|run)$ ]]; then steam_proton_at=$i; fi
    done
    ((steam_proton_at < 0)) || proton=$(dirname -- "${steam_cmd[steam_proton_at]}")
fi
if [[ -z $proton && -z $steam_mode ]]; then
    # one recorded build: the one the notes' runs were made with (docs/linux-proton.md)
    [[ -n $steam ]] && proton="$steam/steamapps/common/Proton - Experimental"
fi
if [[ -n $steam_mode ]]; then
    runner=steam
else
    [[ -n $proton && -f $proton/proton ]] || die "no Proton there: name its folder with --proton"
    if [[ -z $runner ]]; then
        if command -v umu-run >/dev/null; then runner=umu; else runner=proton; fi
    fi
    [[ $runner != umu ]] || command -v umu-run >/dev/null || die "umu-run is not installed: --runner proton"
fi
if [[ -n $check ]]; then
    if [[ -n $steam_mode ]]; then
        say "files: $exe_name and victory.exe are there; Proton, its runtime and the prefix ($prefix) are Steam's and are not looked at, and Steam's command ($(printf '%q ' "${steam_cmd[@]}")) is not run"
    else
        say "files: $exe_name and victory.exe are there, Proton is there ($(tail -n 1 "$proton/version" 2>/dev/null || echo "no version file")), the runner is $runner"
    fi
    check_this_pc
fi

winpath() { local p; p=$(realpath -m -- "$1"); printf 'Z:%s' "${p//\//\\}"; }

pfx=$prefix/pfx
user=steamuser
[[ -d $pfx/drive_c/users/$user || ! -d $pfx/drive_c/users/$(id -un) ]] || user=$(id -un)
home_v=$pfx/drive_c/users/$user/AppData/Local/victory
logs=$home_v/logs

# ---- the environment ----
# names and values, in the order they are printed
declare -a env_names=() env_values=()
put() { env_names+=("$1"); env_values+=("$2"); }

if [[ $runner == steam ]]; then
    # Steam has set the prefix and the build (STEAM_COMPAT_*, SteamAppId and the rest): nothing of it is set here
    :
elif [[ $runner == umu ]]; then
    put GAMEID umu-default
    put WINEPREFIX "$prefix"
    put PROTONPATH "$proton"
else
    put STEAM_COMPAT_DATA_PATH "$prefix"
    put STEAM_COMPAT_CLIENT_INSTALL_PATH "${steam:-$HOME/.local/share/Steam}"
fi
# a full Proton log reached 290 MB in one short run
if [[ -n $proton_log ]]; then
    put PROTON_LOG "-seh,-unwind"
    put PROTON_LOG_DIR "$logs"
else
    put PROTON_LOG 0
    put WINEDEBUG -all
fi
if [[ -z $plain ]]; then
    # NVIDIA and vkd3d-proton wrap a 32-bit buffer offset with it and read past the buffer: Xid 13
    # and 109 within 2 to 14 minutes on an RTX 4090, none since it is off. (On an RTX 5070 Laptop an
    # Xid 13 and an Xid 109 still came with it off, after seven and eight minutes, in two of four
    # runs: it is no cure there.)
    put VKD3D_DISABLE_EXTENSIONS VK_NV_raw_access_chains
    # vkd3d-proton takes the descriptor heap extension by default since 2026-10-22: Xid 31 in one
    # cutscene, 4 of 4 runs through it without (vkd3d-proton#3197)
    put VKD3D_CONFIG no_descriptor_heap
fi
# Steam sets NVIDIA's disk cache for its own games and nothing does here: every run compiled every
# pipeline again. A size of 4 GiB and over is read into 32 bits, as if it were 0.
put __GL_SHADER_DISK_CACHE 1
put __GL_SHADER_DISK_CACHE_PATH "$cache/nvidia"
put __GL_SHADER_DISK_CACHE_SIZE 4294967295
put __GL_SHADER_DISK_CACHE_SKIP_CLEANUP 1
put VKD3D_SHADER_CACHE_PATH "$cache/vkd3d"
# a frame showed only when the workspace changed until it presented through gamescope's own layer
if [[ ${XDG_CURRENT_DESKTOP:-} == gamescope || -n ${GAMESCOPE_WAYLAND_DISPLAY:-} ]]; then
    put ENABLE_GAMESCOPE_WSI 1
    put VK_LOADER_LAYERS_ENABLE VK_LAYER_FROG_gamescope_wsi_x86_64
fi

look_at_cards
if [[ $card != any ]]; then
    put VKD3D_FILTER_DEVICE_NAME "$card"
    put DXVK_FILTER_DEVICE_NAME "$card"
fi
[[ -z $amd_picked ]] || say "--amd: the card that renders is the $card one, the only AMD or Intel card beside another maker's (the filters are set to \"$card\"; --card <name> names another)"

# AMD's FidelityFX files, where victory.exe looks for them (play.rs fidelityfx_dir): the first folder that
# has the loader and the frame generation file, so the upscaler's file has to be in that one
fidelityfx_folder() {
    local d here_v
    here_v=$(dirname "$victory")
    for d in "$home_v/amd-fidelityfx" "$here_v/fidelityfx" "$here_v/amd-sdk/FidelityFX/bin" "$here_v"; do
        if [[ -f $d/amd_fidelityfx_loader_dx12.dll && -f $d/amd_fidelityfx_framegeneration_dx12.dll ]]; then echo "$d"; return 0; fi
    done
    return 1
}

# ---- victory's own arguments, in PLAY.cmd's order ----
args=(--res "$res" --dlss "$dlss" --fps "$fps")
[[ -z $series_s ]] || args+=(--series-s)
rr_missing= rr_lacking=
bin=$home_v/nvidia-sdk/Streamline/bin/x64
if [[ $dlss != off && -n $rr && ! -f $bin/nvngx_dlssd.dll ]]; then
    # Ray Reconstruction's two files are fetched by victory.exe through PowerShell, which is a stub
    # under Proton that reports success and does nothing (docs/linux-macos-plan.md)
    rr_missing=1
fi
# one alone loads nothing (play.rs has_rr), so --fetch looks for both; rr_missing, which says what a start
# without --fetch does, is left as it was
if [[ $dlss != off && -n $rr && ! ( -f $bin/nvngx_dlssd.dll && -f $bin/sl.dlss_d.dll ) ]]; then rr_lacking=1; fi
if [[ -n $fetching && $dlss != off ]]; then
    # NVIDIA's files, and Ray Reconstruction's two with them where it is on: one call, one download (the
    # script's archive holds both). The base files are judged by the file victory.exe looks for first.
    [[ -f $bin/sl.interposer.dll ]] || fetch_dlss=1 fetch_base=1
    if [[ -n $rr_lacking ]]; then fetch_dlss=1 fetch_rr=1 rr_missing=; fi
    if [[ -z $fetch_dlss ]]; then
        and_rr=; [[ -z $rr ]] || and_rr=" and Ray Reconstruction's two"
        fetch_notes+=("NVIDIA's DLSS files$and_rr are in the prefix already: $bin")
    fi
fi
if [[ $dlss != off ]]; then
    if [[ -n $rr && -z $rr_missing ]]; then args+=(--ray-reconstruction); else args+=(--no-ray-reconstruction); fi
fi
case $fg in
    none) args+=(--no-framegen-ready) ;;
    ready|off) ;;
    # the PC upscaler's frame generation, 2x: only where AMD's three files are found in one folder (as the
    # .bat's :ffxcheck has it), else this start has none and says so
    fsr4)
        ffx=
        if [[ ${#sets[@]} -gt 0 && ${sets[*]} == *VICTORY_FIDELITYFX_DIR=* ]]; then
            args+=(--fg-type fsr4 --framegen 2)
            [[ -z $fetching ]] || fetch_notes+=("--set VICTORY_FIDELITYFX_DIR names AMD's folder: it is not looked into and nothing of AMD's is fetched")
        elif ! ffx=$(fidelityfx_folder); then
            if [[ -n $fetching ]]; then
                # get-amd-fsr.sh puts the two in the first folder looked in, so the upscaler's file has to be
                # there too; no script gets it (AMD's own SDK has it), so it is judged now and said after the fetch
                fetch_amd=1 ffx=$home_v/amd-fidelityfx
                if [[ -f $ffx/amd_fidelityfx_upscaler_dx12.dll ]]; then args+=(--fg-type fsr4 --framegen 2); else amd_by_hand=$ffx; fi
            else
                warn "AMD FSR 4 frame generation was asked for and AMD's loader and frame generation files are not found (in $home_v/amd-fidelityfx, or a fidelityfx folder beside victory.exe): this start has none (--fetch gets the loader and the frame generation file, about 30 MB, AMD's licence; the upscaler's file comes from AMD's own SDK)"
            fi
        elif [[ ! -f $ffx/amd_fidelityfx_upscaler_dx12.dll ]]; then
            warn "AMD FSR 4 frame generation was asked for and amd_fidelityfx_upscaler_dx12.dll is missing from $ffx (it comes from AMD's own SDK): this start has none"
            [[ -z $fetching ]] || fetch_notes+=("AMD's loader and frame generation files are there already: $ffx")
        else
            args+=(--fg-type fsr4 --framegen 2)
            [[ -z $fetching ]] || fetch_notes+=("AMD's three files are there already: $ffx")
        fi ;;
    *) args+=(--framegen "$fg") ;;
esac
[[ -z $width ]] || args+=(--set "VICTORY_DISPLAY_WIDE=${width}x1440")
[[ -z $hdr ]] || args+=(--hdr)
[[ -z $hdr || $hdr_white == 203 ]] || args+=(--hdr-white "$hdr_white")
[[ $ui != stretch ]] || args+=(--set VICTORY_UI_LETTERBOX=0)
[[ $reflex == off ]] || args+=(--set "VICTORY_REFLEX=$reflex")
[[ -n $window ]] || args+=(--set VICTORY_FULLSCREEN=1)
rt_hw=
case $speed in
    2) rt=1 rt_hw=native-card ;;
    4) rt=1 ;;
    5) rt=1 rt_hw=1 ;;
    6) rt=1 rt_hw=bound ;;
    7) rt=1 rt_hw=native ;;
    8) rt=1 rt_hw=check-native ;;
    *) rt= ;;
esac
[[ -z $rt ]] || args+=(--set VICTORY_RT_NATIVE=1)
[[ -z $rt_hw ]] || args+=(--set "VICTORY_RT_HW=$rt_hw")
args+=(--set VICTORY_PIPELINE_SAMPLER_TABLE=1)
# the frame generation unlocker (an NVIDIA mod) stays off: an empty value goes over the row F1 may have saved
[[ -z $amd ]] || args+=(--set VICTORY_MFG_UNLOCKER= --set VICTORY_FORCE_MFG_RTX40=)
if [[ $speed != 3 ]]; then
    for s in \
        PIPELINE_WAIT_ONCE=1 PIPELINE_WAIT_BACKLOG=64 PIPELINE_SLOW_WORKERS=8 \
        TEXTURE_LOOK_ONCE=1 TEXTURE_READ_AHEAD=1 STAGING_NO_ZERO=1 \
        SEND_COPIED_FIND=1 FILES_BUFFERED=1 \
        MEMORY_FRESH=1 MEMORY_ARENAS_AHEAD=1 MEMORY_QUIET=1 \
        MEMORY_LAND_SENT=1 MEMORY_ASK_RUNS=1 MEMORY_LEAN=1 \
        MEMORY_DIRTY=1 MEMORY_BUFFER_FAULTS=1 MEMORY_FAULT_PAGES=40000 \
        REFRESH_PROBE_US=300 DECLARE_ACROSS_LISTS=1 REFRESH_PROBE_TEXTURES=1 \
        REFRESH_SPLIT=1 WAIT_SPLIT=1 DSTORAGE_STATS=1 \
        PIPELINE_PIECES=1 PIPELINE_PIECES_REFUSE_UNTRANSLATED=1 PIPELINE_PIECES_ONLY=graphics \
        REFRESH_SET=1 TITLE_WRITE_RANGE=1 UNDER_PARTS=1 SEND_THREAD=1; do
        args+=(--set "VICTORY_$s")
    done
fi

# ---- what only Linux needs, after PLAY.cmd's ----
# DXC's HLSL 2018 for the helpers Wine's compiler refuses; a victory.exe without the switch ignores it
args+=(--set VICTORY_DXC_HLSL_2018=1)
# Where DXC is looked for, first found wins: --dxc, beside victory.exe (victory.exe looks there itself), then
# this launcher's own folder (dxc_home), where --fetch puts it. Never the title's folder, which is only
# read, and victory.exe may lie in it: dxc_home is in the cache, not beside the prefix, since DXC is a
# download that can be made again like the cache's other files and one copy serves every prefix.
dxc_home=$cache/dxc
dxc_lacking=
if [[ -n $dxc ]]; then
    [[ -f $dxc/dxcompiler.dll && -f $dxc/dxil.dll ]] || die "no dxcompiler.dll and dxil.dll in the folder --dxc names"
    args+=(--set "VICTORY_DXC=$(winpath "$dxc")")
    [[ -z $fetching ]] || fetch_notes+=("--dxc names DXC's folder: nothing of Microsoft's is fetched")
elif [[ -f $(dirname "$victory")/dxcompiler.dll ]]; then
    [[ -z $fetching ]] || fetch_notes+=("DXC is beside victory.exe already, and is used as it is: nothing of Microsoft's is fetched")
elif [[ -f $dxc_home/dxcompiler.dll && -f $dxc_home/dxil.dll ]]; then
    # what an earlier --fetch left: found as a folder given with --dxc is, with or without --fetch
    args+=(--set "VICTORY_DXC=$(winpath "$dxc_home")")
    [[ -z $fetching ]] || fetch_notes+=("DXC is in $dxc_home already (fetched before)")
elif [[ -n $fetching && ${#sets[@]} -gt 0 && ${sets[*]} == *VICTORY_DXC=* ]]; then
    # --set goes over everything here; it is passed, and a folder it names is not looked into
    fetch_notes+=("--set VICTORY_DXC names DXC's folder: it is not looked into and nothing of Microsoft's is fetched")
else
    dxc_lacking=1
    if [[ -n $fetching ]]; then
        fetch_dxc=1
        args+=(--set "VICTORY_DXC=$(winpath "$dxc_home")")
    else
        warn "DXC is not beside victory.exe and --dxc names none: the helpers Wine's compiler refuses stay off (scripts/get-dxc.ps1 says which version)"
    fi
fi
# Only where it is asked for. It moves the line from which new textures wait and the room for copies
# of buffers on the card; it does not keep the card from filling. In three runs on an 8 GB card the
# layer's own use settled at 6.3 GB with no budget of ours, with 5900 MB and with 4900 MB, the card
# was full each time, and with the smaller ones more textures waited.
[[ -z $budget ]] || args+=(--set "VICTORY_VRAM_BUDGET_MB=$budget")
[[ -z $warm_jobs ]] || args+=(--set "VICTORY_WARM_JOBS=$warm_jobs")
# The restart switches (see the header), for the title's own start only: after everything here and before the
# caller's --set, which goes over them. The request's folder is this launcher's own, in the cache, and its name
# holds the prefix's path so that two launchers on two prefixes do not read one file.
request= restart_dir=$cache/restart asked_mark=
if ((${#tool[@]} == 0)) && [[ -z $precompile ]]; then
    for s in "${sets[@]}"; do
        [[ $s != VICTORY_RESTART_FILE=?* ]] || die "--set VICTORY_RESTART_FILE=<a file> is refused: the launcher could only read the request where it puts it itself (an empty value turns restarts off)"
    done
    request=$restart_dir/request-$(printf %s "$(realpath -m -- "$prefix")" | sha256sum | cut -c1-12)
    asked_mark=$restart_dir/closed-$$
    args+=(--set VICTORY_ORDERLY_END=1 --set "VICTORY_RESTART_FILE=$(winpath "$request")")
fi
for s in "${sets[@]}"; do args+=(--set "$s"); done

if ((${#tool[@]})); then
    program=("$victory" "${tool[@]}")
elif [[ -n $precompile ]]; then
    program=("$victory" precompile "$(winpath "$game")" "${args[@]}")
    [[ -z $every ]] || program+=(--every-pipeline)
else
    program=("$victory" play "$(winpath "$game")" "${args[@]}")
fi
# what starts the program, in front of its arguments: its file, or Steam's whole command (a restart takes the
# same words, in front of the request's arguments)
program_head=("${program[0]}")
reg_run=()
if [[ $runner == steam ]]; then
    # Steam's command is the program's file and what starts it; victory.exe's arguments follow it as they follow it
    # without --steam. This script runs no Proton of its own: run is empty.
    program_head=("${steam_cmd[@]}")
    program=("${steam_cmd[@]}" "${program[@]:1}")
    run=()
    # a registry change goes through Steam's command as far as its Proton word, with `run` in place of the verb
    ((steam_proton_at < 0)) || reg_run=("${steam_cmd[@]:0:steam_proton_at + 1}" run)
else
    if [[ $runner == umu ]]; then run=(umu-run); else run=("$proton/proton" run); fi
    reg_run=("${run[@]}")
fi

# ---- F1's saved rows that are NVIDIA's (--amd) ----
# LaunchAMD.bat's findstr takes these out of victory-settings.txt before a start, and this does the same to
# the file victory.exe reads (the prefix's victory folder, %LOCALAPPDATA%\victory there): victory.exe puts
# what F1 saved over the options, so a DLSS row saved on another card would turn DLSS back on over
# --dlss off and ask for NVIDIA's files. The .bat's list is these six and the rows it takes over for
# its own choices; those stay here (see the header). Where the file is read: the bytes go through here
# once, in this process, and nothing is made where the file is not there.
settings_file=$home_v/victory-settings.txt
nvidia_rows=(VICTORY_MENU_DLSS VICTORY_DLSS_RR VICTORY_MENU_FRAMEGEN VICTORY_MENU_FG_TYPE VICTORY_REFLEX VICTORY_RT_HW)
rows_gone=
# is $1 a line of one of them? victory.exe reads a line as the name before its first = without blanks
# (play.rs parse_menu) and findstr /i takes any case: a line either would take is one. Sets row_name.
nvidia_row() {
    local n
    [[ $1 == *=* ]] || return 1
    row_name=${1%%=*}
    row_name=${row_name#"${row_name%%[![:space:]]*}"}
    row_name=${row_name%"${row_name##*[![:space:]]}"}
    for n in "${nvidia_rows[@]}"; do
        if [[ ${row_name^^} == "$n" ]]; then return 0; fi
    done
    return 1
}
# take_out_rows do|dry: the file without the lines of those rows, every other byte as it was (a last line
# without its newline stays so). dry only says what would go. Names go to rows_gone, once each.
take_out_rows() {
    local f=$settings_file line nl out=/dev/null row_name names=() n found
    [[ -f $f ]] || { [[ $1 != dry ]] || printf 'settings %s: not there, nothing is made\n' "$f"; return 0; }
    # a line cannot hold a NUL byte here: a file that has one is not touched
    tr -d '\0' < "$f" | cmp -s - "$f" || die "$f holds a NUL byte, which is no text F1 wrote: --amd leaves it alone and so does the start"
    if [[ $1 != dry ]]; then out=$f.tmp; cp -p -- "$f" "$out" || die "cannot make $out beside $f"; fi
    {
        while :; do
            nl=1
            IFS= read -r line || { [[ -n $line ]] || break; nl=; }
            if nvidia_row "$line"; then
                found=
                for n in "${names[@]}"; do [[ $n != "$row_name" ]] || found=1; done
                [[ -n $found ]] || names+=("$row_name")
                continue
            fi
            printf '%s' "$line"
            [[ -z $nl ]] || printf '\n'
        done < "$f"
    } > "$out"
    if ((${#names[@]} == 0)); then
        [[ $1 == dry ]] || rm -f -- "$out"
        [[ $1 != dry ]] || printf 'settings %s: has no row of NVIDIA'"'"'s features, left as it is\n' "$f"
        return 0
    fi
    rows_gone=${names[*]}
    if [[ $1 == dry ]]; then printf 'settings %s: would take out the rows %s\n' "$f" "$rows_gone"; return 0; fi
    mv -f -- "$out" "$f" || die "cannot put $out in the place of $f"
}

# ---- F1's saved rows that contradict this start's options ----
# victory.exe lays victory-settings.txt over the launcher's options (play.rs settings), so a saved
# row can silently turn DLSS, frame generation, resolution, console profile, Reflex, HDR or ray
# tracing to something other than the options passed here. For --amd the six NVIDIA rows above are
# taken out before the start, so they are skipped here; every other conflict is reported without
# touching the file (non-AMD starts never modify victory-settings.txt).
# Where the bytes go: read once in this process from $settings_file; nothing is written.
settings_overrides=()
check_saved_settings() {
    local mode=$1 f=$settings_file line k v
    settings_overrides=()
    [[ -f $f ]] || return 0
    if ! tr -d '\0' < "$f" | cmp -s - "$f"; then
        if [[ -z $amd ]]; then
            if [[ $mode == dry ]]; then
                printf 'settings %s: holds a NUL byte, saved rows not checked\n' "$f"
            else
                warn "$f holds a NUL byte: saved rows not checked"
            fi
        fi
        return 0
    fi
    local -A saved_map=() user_set=()
    local s
    for s in "${sets[@]}"; do
        user_set[${s%%=*}]=1
    done
    # Matches play.rs parse_menu: split on first '=', trim blanks and trailing CR, keep only
    # uppercase VICTORY_[A-Z0-9_]* names; last occurrence of a key wins.
    while IFS= read -r line || [[ -n $line ]]; do
        line=${line%$'\r'}
        [[ $line == *=* ]] || continue
        k=${line%%=*}
        v=${line#*=}
        k=${k#"${k%%[![:space:]]*}"}
        k=${k%"${k##*[![:space:]]}"}
        v=${v#"${v%%[![:space:]]*}"}
        v=${v%"${v##*[![:space:]]}"}
        [[ $k =~ ^VICTORY_[A-Z0-9_]*$ ]] || continue
        saved_map[$k]=$v
    done < "$f"
    # With --amd, take_out_rows strips the six NVIDIA rows before victory.exe runs.
    if [[ -n $amd ]]; then
        for k in "${nvidia_rows[@]}"; do unset 'saved_map[$k]'; done
    fi

    local eff_ss=$series_s eff_dlss=$dlss val saved_ss s_mode
    if [[ -v saved_map[VICTORY_MENU_CONSOLE] ]]; then
        val=${saved_map[VICTORY_MENU_CONSOLE]}
        saved_ss=; [[ $val != series-s ]] || saved_ss=1
        if [[ $saved_ss != "$eff_ss" ]]; then
            if [[ -n $eff_ss ]]; then
                settings_overrides+=("VICTORY_MENU_CONSOLE=$val (overrides --series-s)")
            else
                settings_overrides+=("VICTORY_MENU_CONSOLE=$val (overrides the Series X profile)")
            fi
            eff_ss=$saved_ss
        fi
    fi
    if [[ -z $eff_ss && -v saved_map[VICTORY_MENU_RES] ]]; then
        val=${saved_map[VICTORY_MENU_RES]}
        case $val in
            1440|1080to1440|4k|wide|ultrawide)
                [[ $val == "$res" ]] || settings_overrides+=("VICTORY_MENU_RES=$val (overrides --res $res)") ;;
        esac
    fi
    if [[ -v saved_map[VICTORY_MENU_DLSS] ]]; then
        val=${saved_map[VICTORY_MENU_DLSS]}
        case $val in
            off|dlaa|quality|balanced|performance|ultraperformance)
                [[ $val == "$dlss" ]] || settings_overrides+=("VICTORY_MENU_DLSS=$val (overrides --dlss $dlss)")
                eff_dlss=$val ;;
        esac
    fi
    if [[ -n $eff_ss && $eff_dlss != off && -v saved_map[VICTORY_MENU_S_RES] ]]; then
        val=${saved_map[VICTORY_MENU_S_RES]}
        s_mode=
        case $val in
            720) s_mode=quality ;;
            626) s_mode=balanced ;;
            540) s_mode=performance ;;
            360) s_mode=ultraperformance ;;
        esac
        if [[ -n $s_mode && $s_mode != "$dlss" && $s_mode != "$eff_dlss" ]]; then
            settings_overrides+=("VICTORY_MENU_S_RES=$val (sets Series S DLSS to $s_mode, overriding --dlss $dlss)")
            eff_dlss=$s_mode
        elif [[ -n $s_mode && $s_mode != "$dlss" && ! -v saved_map[VICTORY_MENU_DLSS] ]]; then
            settings_overrides+=("VICTORY_MENU_S_RES=$val (sets Series S DLSS to $s_mode, overriding --dlss $dlss)")
            eff_dlss=$s_mode
        fi
    fi
    if [[ -v saved_map[VICTORY_MENU_FRAMEGEN] ]]; then
        val=${saved_map[VICTORY_MENU_FRAMEGEN]}
        local l_on=0 l_x=0 s_on=0 s_x=0
        case $fg in
            none|ready|off) l_on=0 ;;
            fsr4) l_on=1 l_x=2 ;;
            *) l_on=1 l_x=$fg ;;
        esac
        if [[ $val =~ ^[1-6]$ ]]; then
            s_on=1 s_x=$val
            [[ $s_x != 1 ]] || s_x=2
        fi
        if ((s_on == 0 && l_on == 1)); then
            settings_overrides+=("VICTORY_MENU_FRAMEGEN=$val (turns frame generation off, overriding --fg $fg)")
        elif ((s_on == 1 && l_on == 0)); then
            settings_overrides+=("VICTORY_MENU_FRAMEGEN=$val (turns frame generation on at ${s_x}x, overriding --fg $fg)")
        elif ((s_on == 1 && l_on == 1 && s_x != l_x)); then
            settings_overrides+=("VICTORY_MENU_FRAMEGEN=$val (sets frame generation to ${s_x}x, overriding --fg $fg)")
        fi
    fi
    if [[ -v saved_map[VICTORY_MENU_FG_TYPE] ]]; then
        val=${saved_map[VICTORY_MENU_FG_TYPE]}
        local l_type=auto
        [[ $fg != fsr4 ]] || l_type=fsr4
        case $val in
            auto|dlss|fsr|fsr4)
                [[ $val == "$l_type" ]] || settings_overrides+=("VICTORY_MENU_FG_TYPE=$val (overrides --fg $fg)") ;;
        esac
    fi
    if [[ -v saved_map[VICTORY_MENU_FPS] ]]; then
        val=${saved_map[VICTORY_MENU_FPS]}
        if [[ $val =~ ^[1-9][0-9]{0,3}$ ]] && ((val >= 1 && val <= 1000 && val != fps)); then
            settings_overrides+=("VICTORY_MENU_FPS=$val (overrides --fps $fps)")
        fi
    fi
    # Non-VICTORY_MENU_* keys: applied over CLI options, but --set wins over the file on a fresh start.
    if [[ $eff_dlss != off && -v saved_map[VICTORY_DLSS_RR] && ! -v user_set[VICTORY_DLSS_RR] ]]; then
        val=${saved_map[VICTORY_DLSS_RR]}
        local l_rr=1; [[ -n $rr ]] || l_rr=0
        if [[ -n $val && $val != "$l_rr" ]]; then
            if [[ -n $rr ]]; then
                settings_overrides+=("VICTORY_DLSS_RR=$val (overrides Ray Reconstruction on)")
            else
                settings_overrides+=("VICTORY_DLSS_RR=$val (overrides --no-rr)")
            fi
        fi
    fi
    if [[ $reflex == off && -v saved_map[VICTORY_REFLEX] && ! -v user_set[VICTORY_REFLEX] ]]; then
        val=${saved_map[VICTORY_REFLEX]}
        [[ -z $val ]] || settings_overrides+=("VICTORY_REFLEX=$val (overrides --reflex off)")
    fi
    if [[ -n $window && -v saved_map[VICTORY_FULLSCREEN] && ! -v user_set[VICTORY_FULLSCREEN] ]]; then
        val=${saved_map[VICTORY_FULLSCREEN]}
        [[ -z $val || $val == 0 ]] || settings_overrides+=("VICTORY_FULLSCREEN=$val (overrides --window)")
    fi
    if [[ -v saved_map[VICTORY_HDR] && ! -v user_set[VICTORY_HDR] ]]; then
        val=${saved_map[VICTORY_HDR]}
        if [[ -n $hdr && ( -z $val || $val == 0 ) ]]; then
            settings_overrides+=("VICTORY_HDR=$val (turns HDR off, overriding --hdr)")
        elif [[ -z $hdr && $val == 1 ]]; then
            settings_overrides+=("VICTORY_HDR=1 (turns HDR on, overriding no --hdr)")
        fi
    fi
    if [[ -n $hdr && -v saved_map[VICTORY_HDR_WHITE] && ! -v user_set[VICTORY_HDR_WHITE] ]]; then
        val=${saved_map[VICTORY_HDR_WHITE]}
        [[ -z $val || $val == "$hdr_white" ]] || settings_overrides+=("VICTORY_HDR_WHITE=$val (overrides --hdr-white $hdr_white)")
    fi
    if [[ -z $rt_hw && -v saved_map[VICTORY_RT_HW] && ! -v user_set[VICTORY_RT_HW] ]]; then
        val=${saved_map[VICTORY_RT_HW]}
        [[ -z $val ]] || settings_overrides+=("VICTORY_RT_HW=$val (overrides --speed $speed)")
    fi
    if [[ -z $rt && -v saved_map[VICTORY_RT_NATIVE] && ! -v user_set[VICTORY_RT_NATIVE] ]]; then
        val=${saved_map[VICTORY_RT_NATIVE]}
        [[ -z $val || $val == 0 ]] || settings_overrides+=("VICTORY_RT_NATIVE=$val (overrides --speed $speed)")
    fi

    ((${#settings_overrides[@]} > 0)) || return 0
    local o
    if [[ $mode == dry ]]; then
        for o in "${settings_overrides[@]}"; do
            printf 'settings override: %s\n' "$o"
        done
        printf 'settings override note: F1'"'"'s saved file (%s) goes over these options; change them in F1 or remove the rows from that file\n' "$f"
    else
        for o in "${settings_overrides[@]}"; do
            warn "F1's saved file ($f) goes over this start's options: $o (change it in F1 or remove that row from the file)"
        done
    fi
}

# ---- preload bounds and --minutes scope ----
# Both --precompile and a first-start automatic preload (play.rs: VICTORY_FRAMEGEN=1, no
# VICTORY_WARMUP_RESTART, and no warmed/<blake3-16> mark yet) spawn cores * 2 / 3 warm children
# concurrently unless VICTORY_WARM_JOBS is set, each holding a device on the card. Inform the
# caller on stdout (and in --dry-run) without changing default switches or stderr warnings.
check_preload_bounds() {
    local mode=$1 warm_bound=$warm_jobs warmup_restart= s v mark preload_pending=
    for s in "${sets[@]}"; do
        case $s in
            VICTORY_WARM_JOBS=*)
                v=${s#*=}
                if [[ $v =~ ^[1-9][0-9]*$ ]]; then warm_bound=$v; else warm_bound=; fi ;;
            VICTORY_WARMUP_RESTART=*)
                v=${s#*=}
                if [[ $v =~ ^[1-9][0-9]*$ ]]; then warmup_restart=$v; else warmup_restart=; fi ;;
        esac
    done
    preload_say() {
        if [[ $mode == dry ]]; then printf 'preload note: %s\n' "$1"; else say "note: $1"; fi
    }
    if [[ -n $precompile ]]; then
        if [[ -z $warm_bound ]]; then
            preload_say "--precompile runs warm unbounded (up to two thirds of the cores at once, each holding a card device); pass --warm-jobs <N> or --set VICTORY_WARM_JOBS=<N> to cap it"
        fi
        return 0
    fi
    # Automatic first-start preload runs when NVIDIA frame generation is ready or on (not --amd,
    # not --dlss off, not --fg none) and VICTORY_WARMUP_RESTART is unset and the mark is missing.
    if [[ -z $amd && $dlss != off && $fg != none && -z $warmup_restart ]]; then
        if command -v b3sum >/dev/null && [[ -f $victory ]]; then
            mark=$(b3sum --no-names "$victory" 2>/dev/null | cut -c1-16 || true)
            [[ -z $mark || -f $home_v/warmed/$mark ]] || preload_pending=1
        elif [[ ! -d $home_v/warmed ]] || ! compgen -G "$home_v/warmed/*" >/dev/null; then
            preload_pending=1
        fi
    fi
    [[ -n $preload_pending ]] || return 0
    if [[ -z $warm_bound ]]; then
        preload_say "first start of this victory.exe with frame generation runs an automatic preload unbounded (up to two thirds of the cores at once, each holding a card device); pass --warm-jobs <N> or --set VICTORY_WARM_JOBS=<N> to cap it"
    fi
    if [[ -n $minutes && -z $minutes_from_window ]]; then
        preload_say "--minutes $minutes counts from the start, including any first-start preload; pass --minutes-from-window to count from when the title's window opens"
    fi
}

# ---- --fetch ----
# What --fetch calls for this start, planned above where each need is looked at (fetch_dlss, fetch_rr,
# fetch_dxc, fetch_amd, fetch_notes), in this order: NVIDIA's, Microsoft's, AMD's. A script is called only
# for files that are missing, and says its own licence notes; what it prints reaches the terminal as it is.
# fetch_plan dry says what would be called and calls nothing; fetch_plan do calls the scripts, in the
# launcher's own process before the title is started, so nothing of the title's is waiting on a download.
fetch_say() { if [[ $1 == dry ]]; then printf 'fetch note: %s\n' "$2"; else say "--fetch: $2"; fi; }
# fetch_step <mode> <what it gets> <script> <arguments...>. A script that fails stops the start with its own
# status: the scripts keep nothing that does not match, so nothing half fetched is there to be used.
fetch_step() {
    local mode=$1 what=$2 st=0
    shift 2
    if [[ $mode == dry ]]; then printf 'fetch call: %s: %s\n' "$what" "$*"; return 0; fi
    say "--fetch: getting $what: $*"
    if [[ -n $fetch_mirror ]]; then env VICTORY_FETCH_MIRROR="$fetch_mirror" "$@" || st=$?; else "$@" || st=$?; fi
    if ((st != 0)); then
        echo "play-proton: ${1##*/} ended with status $st, so $what is not there and the start is stopped (it keeps nothing that does not match; what it said is above)" >&2
        exit "$st"
    fi
}
# a script that said it was done: the files it is for are there, or the start is stopped
fetched_files() {
    local what=$1 d=$2 f
    shift 2
    for f; do [[ -f $d/$f ]] || die "$what was fetched and $f is not in $d: the start is stopped"; done
}
fetch_plan() {
    local mode=$1 n
    if [[ -z $fetching ]]; then fetch_say "$mode" "--tool starts nothing of the title's: nothing is fetched"; return 0; fi
    for n in "${fetch_notes[@]}"; do fetch_say "$mode" "$n"; done
    if [[ -n $fetch_mirror && -n $fetch_dlss$fetch_dxc$fetch_amd ]]; then
        if [[ $mode == dry ]]; then printf 'fetch mirror: VICTORY_FETCH_MIRROR=%s (from your shell, handed to the scripts alone)\n' "$fetch_mirror"
        else say "--fetch: VICTORY_FETCH_MIRROR=$fetch_mirror from your shell goes to the scripts below, which ask it in place of the makers' servers"; fi
    fi
    if [[ -n $fetch_dlss ]]; then
        if [[ -n $fetch_rr && -n $fetch_base ]]; then
            fetch_step "$mode" "NVIDIA's DLSS files and Ray Reconstruction's two (about 260 MB, NVIDIA's licences)" "$here/get-nvidia-dlss.sh" --ray-reconstruction "$pfx"
            [[ $mode == dry ]] || fetched_files "NVIDIA's DLSS files with Ray Reconstruction's" "$bin" sl.interposer.dll sl.dlss_d.dll nvngx_dlssd.dll
        elif [[ -n $fetch_rr ]]; then
            # the script has one archive: it is downloaded whole again for the two files, and what is there stays
            fetch_step "$mode" "Ray Reconstruction's two files (the whole archive again, about 260 MB, NVIDIA's licences)" "$here/get-nvidia-dlss.sh" --ray-reconstruction "$pfx"
            [[ $mode == dry ]] || fetched_files "NVIDIA's DLSS files with Ray Reconstruction's" "$bin" sl.interposer.dll sl.dlss_d.dll nvngx_dlssd.dll
        else
            fetch_step "$mode" "NVIDIA's DLSS files (about 260 MB, NVIDIA's licences)" "$here/get-nvidia-dlss.sh" "$pfx"
            [[ $mode == dry ]] || fetched_files "NVIDIA's DLSS files" "$bin" sl.interposer.dll
        fi
    fi
    if [[ -n $fetch_dxc ]]; then
        fetch_step "$mode" "Microsoft's DXC, into this launcher's own folder (about 46 MB, Microsoft's licences)" "$here/get-dxc.sh" "$dxc_home"
        [[ $mode == dry ]] || fetched_files "DXC" "$dxc_home" dxcompiler.dll dxil.dll
    fi
    if [[ -n $fetch_amd ]]; then
        fetch_step "$mode" "AMD's loader and frame generation files (about 30 MB, AMD's licence)" "$here/get-amd-fsr.sh" "$pfx"
        [[ $mode == dry ]] || fetched_files "AMD's loader and frame generation files" "$ffx" amd_fidelityfx_loader_dx12.dll amd_fidelityfx_framegeneration_dx12.dll
    fi
    if [[ -n $amd_by_hand ]]; then
        # the third file is in AMD's own SDK and no script here gets it
        if [[ $mode == dry ]]; then
            printf "fetch note: amd_fidelityfx_upscaler_dx12.dll would still be missing from %s: it comes from AMD's own SDK and no script here gets it; this start would go on without FSR 4 frame generation\n" "$amd_by_hand"
        else
            warn "AMD's loader and frame generation files are fetched, and amd_fidelityfx_upscaler_dx12.dll is not in $amd_by_hand: it comes from AMD's own SDK and no script here gets it; put it in that folder by hand. This start has no FSR 4 frame generation"
        fi
    fi
}

if [[ -n $dry ]]; then
    for i in "${!env_names[@]}"; do printf 'env %s=%s\n' "${env_names[$i]}" "${env_values[$i]}"; done
    if [[ $runner == steam ]]; then
        printf "run Steam's command, the first %s arg lines (prefix %s, Steam's)\n" "${#steam_cmd[@]}" "$prefix"
    else
        printf 'run %s\n' "${run[*]}"
    fi
    for a in "${program[@]}"; do printf 'arg %s\n' "$a"; done
    [[ -z $request ]] || printf 'restart request: %s (the program is given %s)\n' "$request" "$(winpath "$request")"
    [[ -z $close_on_fault ]] || printf 'close on the first stop sign: asks once the window of a process that holds %s, new since the start\n' "${victory##*/}"
    [[ -z $minutes ]] || printf 'close after %s minutes%s: asks once the window of a process that holds %s, new since the start\n' "$minutes" "${minutes_from_window:+ from first window}" "${victory##*/}"
    [[ -z $amd || ${#tool[@]} -gt 0 ]] || take_out_rows dry
    [[ ${#tool[@]} -gt 0 ]] || check_saved_settings dry
    [[ ${#tool[@]} -gt 0 ]] || check_preload_bounds dry
    [[ -z $fetch ]] || fetch_plan dry
    exit 0
fi

if [[ $runner == steam && ! -d $pfx/drive_c ]]; then
    # Proton makes a prefix at its first start of the game, and the log folder and the record are made inside it here
    # before that: what Proton does with a prefix that is half there is not known, so nothing is made
    die "Steam's prefix is not made yet ($pfx has no drive_c): start the game once from Steam with the launch options empty (or %command% alone), close it, then put the launch options back"
fi
pc_checks

for i in "${!env_names[@]}"; do export "${env_names[$i]}=${env_values[$i]}"; done
# what the shell holds of the layer's own switches is not this start's
cleared=()
# (VICTORY_FETCH_MIRROR is cleared too, and said so unless --fetch takes it: see where fetch_mirror is read)
while IFS= read -r n; do
    unset "$n"
    [[ $n == VICTORY_FETCH_MIRROR && -n $fetching ]] || cleared+=("$n")
done < <(compgen -v VICTORY_ || true)
((!${#cleared[@]})) || warn "left out of this start, set in your shell: ${cleared[*]} (--set passes one on)"
mkdir -p "$prefix" "$cache/nvidia" "$cache/vkd3d"
[[ -z $request ]] || mkdir -p "$restart_dir"

if [[ ! -d $pfx/drive_c ]]; then
    say "making the prefix (once)"
    "${run[@]}" cmd.exe /c ver >/dev/null 2>&1 || true
    [[ -d $pfx/drive_c ]] || die "Proton made no prefix in $prefix"
fi
if [[ -z $fetch && $dlss != off && ${#tool[@]} -eq 0 && ! -f $bin/sl.interposer.dll ]]; then
    # what --fetch would get is all of this start's lacks, so it is said whole
    more=
    [[ -z $rr_lacking ]] || more+=", with Ray Reconstruction's two files"
    [[ -z $dxc_lacking ]] || more+=", and Microsoft's DXC, which is not found either (about 46 MB, Microsoft's licences)"
    die "NVIDIA's DLSS files are not in the prefix: --fetch gets them (about 260 MB, NVIDIA's licences)$more, or --dlss off"
fi
[[ -z $fetch ]] || fetch_plan do
if [[ -n $rr_missing && ${#tool[@]} -eq 0 ]]; then
    warn "Ray Reconstruction's two files are not in the prefix: Super Resolution runs in its place"
fi
# (not for a tool: it starts nothing of the title's)
if [[ -n $amd && ${#tool[@]} -eq 0 ]]; then
    take_out_rows do
    [[ -z $rows_gone ]] || say "--amd: took NVIDIA's rows out of what F1 saved ($settings_file): $rows_gone"
fi
if [[ ${#tool[@]} -eq 0 ]]; then
    check_saved_settings do
    check_preload_bounds do
fi
if [[ -n $no_im ]]; then
    # several threads that open Wine's X11 input method at once corrupted the heap here (docs/linux-proton.md)
    if ((${#reg_run[@]})); then
        "${reg_run[@]}" reg.exe add 'HKCU\Software\Wine\X11 Driver' /v UseXIM /t REG_SZ /d N /f >/dev/null 2>&1 || true
    else
        warn "--no-input-method: Steam's command has no proton word followed by waitforexitandrun or run, so the input method is not set aside (nothing was run for it)"
    fi
fi

# ---- the run record ----
stamp=$(date +%Y%m%d-%H%M%S)
started=$(date '+%F %T')
mkdir -p "$logs"
record=$logs/run-record-$stamp.txt
# the folder's name can be the title's, and a home folder's is a person's: both are taken out of what
# is written down, since a record is made to be passed on
masked() { local s=$1; s=${s//"$game_dir"/<the title\'s folder>}; s=${s//"$(winpath "$game_dir")"/<the title\'s folder>}; s=${s//"$HOME"/\~}; s=${s//"$(winpath "$HOME")"/\~}; printf '%s' "$s"; }
{
    echo "started $started"
    ( . /etc/os-release 2>/dev/null; echo "distribution ${PRETTY_NAME:-unknown}" )
    echo "kernel $(uname -r)"
    echo "processor $(grep -m 1 'model name' /proc/cpuinfo | cut -d: -f2 | sed 's/^ //'), $(nproc) threads"
    echo "memory $(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo) MB, $mem_mb MB free at the start"
    if [[ -n $amd ]]; then
        echo "card --amd: nvidia-smi is not asked, the card asked for is $card${amd_picked:+ (the only AMD or Intel card here)}"
        echo "settings rows taken out: ${rows_gone:-none}"
    else
        echo "card ${nv_name:-no NVIDIA card}, ${nv_total:-?} MB, ${nv_used:-?} MB in use at the start, driver ${nv_driver:-?}"
        # (only where the preflight warned of it: nvidia-smi is not asked who holds it otherwise)
        [[ -z $nv_holders ]] || echo "card memory held at the start by $(masked "$nv_holders")"
    fi
    if command -v vulkaninfo >/dev/null; then
        timeout 15 vulkaninfo --summary 2>/dev/null | grep -E '^\s*(deviceName|driverInfo)\s' | sed 's/^\s*/vulkan /' || true
    fi
    [[ $runner != steam ]] || echo "prefix $(masked "$prefix") (STEAM_COMPAT_DATA_PATH, Steam's)"
    echo "proton $(tail -n 1 "$proton/version" 2>/dev/null || echo unknown), runner $runner"
    for c in vkd3d-proton dxvk nvapi; do echo "$c $(cat "$proton/files/lib/wine/$c/version" 2>/dev/null || echo unknown)"; done
    echo "victory.exe sha256 $(sha256sum "$victory" | cut -d' ' -f1)"
    echo "commit $(git -C "$repo" rev-parse --short HEAD 2>/dev/null || echo unknown) (of this script's checkout)"
    if ((${#settings_overrides[@]} > 0)); then
        printf 'settings overrides: %s\n' "$(IFS='; '; echo "${settings_overrides[*]}")"
    fi
    for i in "${!env_names[@]}"; do echo "set $(masked "${env_names[$i]}=${env_values[$i]}")"; done
    for a in "${program[@]}"; do echo "argument $(masked "$a")"; done
} > "$record"

# ---- the run ----
# what of the kernel's lines on its input means a failed run, on one line; nothing where nothing does.
# A failed mapping of the card's memory is among them: it came about three minutes before the Xid in
# both of two runs that had one, and in neither of two that had none.
signs() {
    local text found=() number count
    text=$(cat)
    while read -r count number; do
        [[ -z $number ]] || found+=("Xid $number ($count lines)")
    done < <(grep -oE 'NVRM: Xid \([^)]*\): [0-9]+' <<<"$text" | grep -oE '[0-9]+$' | sort -n | uniq -c || true)
    count=$(grep -cE "NVRM: .*(Failed to insert new mapping node|can't update VA space for mapping)" <<<"$text" || true)
    ((count == 0)) || found+=("failed mappings of the card's memory ($count lines)")
    count=$(grep -ciE 'out of memory|oom-kill' <<<"$text" || true)
    ((count == 0)) || found+=("out of memory ($count lines)")
    local IFS=,
    echo "${found[*]}"
}

# Beside the run, in a process of its own, every 5 seconds: the kernel's log since the start through
# `signs`, and the clock. It reads from a pipe that only this script holds the writing end of, and
# waits on it for the 5 seconds: when this script closes its end after the run (or dies), the read
# ends at once and so does the loop, with no signal sent to anybody and no sleep left over. The
# run does not get that end (see where it is started). Nothing it calls can stop the run: the most
# it does is ask a window to close, through wmctrl, once.
# Every 5 seconds is the most often the log is read; each read is of one `journalctl` call that is
# given 20 seconds to answer.
tick=5
told= asked=
window_before=
watch() {
    local t0 now found got why id pid cmd seen name=${victory##*/} noted= first_win=
    if [[ -z $minutes_from_window ]]; then
        t0=$(date +%s)
    else
        t0=
    fi
    while :; do
        # 0: a line came (none is ever sent), 1: the end of the pipe, over 128: the 5 seconds went by
        got=0
        read -r -t "$tick" _ || got=$?
        ((got > 128)) || exit 0
        why=
        if [[ -n $kernel_log ]]; then
            found=$(timeout 20 journalctl -k --since "$started" --no-pager --no-hostname -q 2>/dev/null | signs || true)
            if [[ -n $found ]]; then
                if [[ -z $told ]]; then
                    told=1
                    say "a stop sign in the kernel's log while the run goes: $found"
                    ! command -v notify-send >/dev/null || timeout 10 notify-send -u critical "play-proton: stop sign" "$found" >/dev/null 2>&1 || true
                fi
                [[ -z $close_on_fault ]] || why="a stop sign came"
            fi
        fi
        if [[ -n $minutes && -n $minutes_from_window && -z $t0 ]]; then
            first_win=
            while read -r id _ pid _; do
                [[ -n $id ]] || continue
                [[ $'\n'$window_before$'\n' != *$'\n'$id$'\n'* ]] || continue
                [[ $pid =~ ^[1-9][0-9]*$ ]] || continue
                cmd=$({ tr '\0' ' ' < "/proc/$pid/cmdline"; } 2>/dev/null || true)
                [[ $cmd == *"$name"* ]] || continue
                first_win=$id
                break
            done < <(timeout 10 wmctrl -lp 2>/dev/null || true)
            if [[ -n $first_win ]]; then
                t0=$(date +%s)
                say "title window $first_win seen: --minutes $minutes starts counting now"
            fi
        fi
        now=$(date +%s)
        if [[ -n $minutes && -n $t0 ]] && ((now - t0 >= minutes * 60)); then why=${why:-"$minutes minutes have gone"}; fi
        [[ -n $why && -z $asked ]] || continue
        # only a window that was not there before the start and belongs to a process that holds the
        # program's file name: another program's window, or an old one of the same, is not asked.
        # Asked once: when it has been asked of one window, whether wmctrl took it or not, that is all.
        # While there is no such window (the title is still loading) it is looked for again.
        seen=
        while read -r id _ pid _; do
            [[ -n $id ]] || continue
            [[ $'\n'$window_before$'\n' != *$'\n'$id$'\n'* ]] || continue
            [[ $pid =~ ^[1-9][0-9]*$ ]] || continue
            cmd=$({ tr '\0' ' ' < "/proc/$pid/cmdline"; } 2>/dev/null || true)
            [[ $cmd == *"$name"* ]] || continue
            seen=1
            if timeout 10 wmctrl -i -c "$id" >/dev/null 2>&1; then
                say "$why: asked the window $id to close (nothing is ended by force)"
            else
                warn "$why: wmctrl could not ask the window $id to close"
            fi
        done < <(timeout 10 wmctrl -lp 2>/dev/null || true)
        if [[ -n $seen ]]; then
            asked=1
            # the launcher reads this after a run: an end that was asked for here is no restart of the menu's
            [[ -z $asked_mark ]] || : > "$asked_mark" 2>/dev/null || true
        elif [[ -z $noted ]]; then
            noted=1
            say "$why: no window of the title is there to ask yet; it is looked for again every $tick seconds"
        fi
    done
}

say "starting; its log goes to $logs"
say "end it from its own window: Ctrl+C and closing this terminal do not end it"
inhibit=()
# Wine's power requests do not reach the desktop: the screen blanked with a pad in hand
if command -v systemd-inhibit >/dev/null; then
    inhibit=(systemd-inhibit --what=idle:sleep --who=play-proton --why="a run" --mode=block)
fi
# In a session of its own, where what is typed in this terminal does not reach it. To ignore the
# signals here is not enough: systemd-inhibit sets their handling back to the default for what it
# starts, so Ctrl+C ended Proton in the middle of its work on the card. Runs ended like that were
# followed by an Xid that took a restart of the PC.
trap '' INT HUP PIPE
watcher=
if [[ -n $kernel_log || -n $minutes ]]; then
    [[ -z $close_on_fault && -z $minutes ]] || window_before=$(wmctrl -lp | awk '{print $1}')
    exec {gate}> >(watch)
    watcher=$!
else
    exec {gate}>/dev/null
fi

# ---- a restart the menu asked for ----
# What the run left is judged here, once it has ended (see the header for each case). `again <seconds the run
# took>` returns 0 with argv set to the next start's program and arguments, or 1; where a request was there to
# be judged and it is no restart, one sentence says why. A run that left none is told nothing.
# (the sentence is kept in why_not and said after "ended with status", which waits for the watcher: what the
# watcher says comes before it)
why_not= restart_note=
no_restart() { why_not="not starting again: $*"; return 1; }
quick_restarts=0 quick_seconds=300 quick_limit=3 # guesses: restarts in a row of runs shorter than that, and how many are made
# the text of one `arg` line as it was: \\ is a backslash, \n a line feed, \r a carriage return (REPLY)
unescape() {
    local rest=$1 out=
    while [[ $rest == *\\* ]]; do
        out+=${rest%%\\*}
        rest=${rest#*\\}
        case ${rest:0:1} in
            n) out+=$'\n' ;;
            r) out+=$'\r' ;;
            \\) out+='\' ;;
            *) return 1 ;;
        esac
        rest=${rest:1}
    done
    REPLY=$out$rest
}
again() {
    local ran_for=$1 lines=() n i bad_now
    req_args=() req_then= why_not= restart_note=
    if [[ ! -f $request ]]; then
        [[ ! -f $request.asked ]] || no_restart "only the request's .asked file is there, so the run died before its last act and asked for nothing"
        return 1
    fi
    # a line cannot hold a NUL byte here: a file that has one is not a request
    tr -d '\0' < "$request" | cmp -s - "$request" || no_restart "the request holds a NUL byte, which no request has" || return 1
    mapfile -t lines < "$request"
    n=${#lines[@]}
    [[ ${lines[0]:-} == "victory restart 1" ]] || no_restart "the request's first line is not a version this launcher knows (it knows \"victory restart 1\")" || return 1
    [[ ${lines[n - 1]} == end ]] || no_restart "the request has no end line as its last line" || return 1
    [[ ${lines[1]:-} =~ ^then\ (play|preload|clear-shaders)$ ]] || no_restart "the request's second line is not a then this launcher knows (play, preload or clear-shaders)" || return 1
    req_then=${BASH_REMATCH[1]}
    i=2
    while ((i < n)) && [[ ${lines[i]:0:4} == "arg " ]]; do
        unescape "${lines[i]:4}" || no_restart "an argument line of the request holds an escape this launcher does not know" || return 1
        req_args+=("$REPLY")
        i=$((i + 1))
    done
    ((${#req_args[@]} > 0)) || no_restart "the request has no argument" || return 1
    [[ ${req_args[0]} == play ]] || no_restart "the request's first argument is not play but $(printf %q "${req_args[0]}")" || return 1
    [[ $i -eq $((n - 2)) && ${lines[i]} =~ ^drained\ (yes|no)\ ([0-9]+)$ ]] || no_restart "the request has a line this launcher does not know where its drained line should be" || return 1
    if [[ ${BASH_REMATCH[1]} == no ]]; then
        no_restart "the run ended without the card drained (drained no, ${BASH_REMATCH[2]} ms), and a start on a card that was not drained is not made until runs show how often that comes" || return 1
    fi
    ((status == 0)) || no_restart "the program ended with status $status, and only a status of 0 is started again" || return 1
    [[ ! -e $asked_mark ]] || no_restart "--close-on-fault or --minutes asked the window to close: that end was asked for here, not by the menu" || return 1
    if [[ -z $kernel_log ]]; then
        no_restart "the kernel's log cannot be read, so a card that faulted could not be seen" || return 1
    fi
    bad_now=$(journalctl -k --since "$started" --no-pager --no-hostname -q 2>/dev/null | signs || true)
    [[ -z $bad_now ]] || no_restart "the kernel's log has a stop sign since the first start ($bad_now): a card that faulted is not started on again" || return 1
    if ((ran_for < quick_seconds)); then quick_restarts=$((quick_restarts + 1)); else quick_restarts=0; fi
    ((quick_restarts <= quick_limit)) || no_restart "the title asked for a restart $quick_limit times in a row, each of a run of under $quick_seconds seconds, and a start more is not made (a limit that is a guess)" || return 1
    case $req_then in
        preload) restart_note="the menu asked for a preload: it is not made from here (its precompile's limit on the card has not been tried), so this is a plain restart" ;;
        clear-shaders) restart_note="the menu asked for the shader caches to be cleared: this start is given VICTORY_CLEAR_SHADERS=1, so victory.exe deletes them before the title runs (this start only)" ;;
    esac
    argv=("${program_head[@]}" "${req_args[@]}")
}

# {gate}>&- : the run must not hold the end of the pipe the watcher waits on, or it would not end
# with the run where something of Wine's outlives it
starts=1
argv=("${program[@]}")
# clearing: the start about to be made is the one a `then clear-shaders` request asked for. victory.exe reads
# VICTORY_CLEAR_SHADERS from the process' environment before it applies --set (see the header), so it is
# exported here for that one start and unset as soon as it has ended: the next start's own request decides.
clearing=
[[ -z $asked_mark ]] || rm -f -- "$asked_mark"
while :; do
    status=0
    if [[ -n $request ]]; then rm -f -- "$request" "$request.asked"; fi
    run_began=$(date +%s)
    if [[ -n $clearing ]]; then export VICTORY_CLEAR_SHADERS=1; fi
    setsid --wait "${inhibit[@]}" "${run[@]}" "${argv[@]}" {gate}>&- || status=$?
    unset VICTORY_CLEAR_SHADERS
    [[ -n $request ]] || break
    clearing=
    if again $(($(date +%s) - run_began)); then
        say "ended with status $status"
        [[ -z $restart_note ]] || say "$restart_note"
        [[ $req_then != clear-shaders ]] || clearing=1
        starts=$((starts + 1))
        say "starting again (start $starts; its log goes to $logs)"
        {
            echo "restart $((starts - 1)) $(date '+%F %T'): the start before it ended with status $status; then $req_then"
            [[ -z $clearing ]] || echo "restart environment VICTORY_CLEAR_SHADERS=1 (this start only)"
            for a in "${argv[@]}"; do echo "restart argument $(masked "$a")"; done
        } >> "$record"
    else
        break
    fi
done
trap - INT
exec {gate}>&-
[[ -z $watcher ]] || wait "$watcher" 2>/dev/null || true
say "ended with status $status"
[[ -z $why_not ]] || say "$why_not"
[[ -z $asked_mark ]] || rm -f -- "$asked_mark"

# ---- what the kernel said meanwhile ----
# (signs, which reads it, is above: the run's own watcher uses it too)
bad=
if [[ -n $kernel_log ]]; then
    kernel=$logs/kernel-$stamp.txt
    journalctl -k --since "$started" --no-pager --no-hostname -q > "$kernel" 2>/dev/null || true
    bad=$(signs < "$kernel")
    [[ -z $bad ]] || say "the kernel's log of the run has: $bad ($kernel)"
    echo "kernel lines $(masked "$kernel")" >> "$record"
    echo "stop signs ${bad:-none}" >> "$record"
else
    echo "stop signs not known: the kernel's log cannot be read" >> "$record"
fi
echo "ended $(date '+%F %T') status $status" >> "$record"
say "the run's record and log: $logs"
if [[ -n $bad ]]; then
    say "that is a failed run, whatever else it showed"
    [[ $status -ne 0 ]] || status=3
fi
exit "$status"
