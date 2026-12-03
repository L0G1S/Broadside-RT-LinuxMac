"""scripts/play-proton.sh against PLAY.cmd, and run with stand-ins for Proton and the system's tools.

No title file, no Proton and no card are used: umu-run, nvidia-smi, pactl, journalctl and
systemd-inhibit are small scripts in a folder of the test's own, first in its PATH. So are wmctrl,
notify-send and date: the real wmctrl and notify-send act on the desktop of whoever is at this PC
and must never run from a test (every test has the stand-ins in front of them, and the tests of a PC
without them use a folder that has neither). So are uname and df, for the preflight; what it reads
under /proc, /sys and /dev is a folder of the test's own (PLAY_PROTON_ROOT), with the files of a
PRIME laptop in it unless a test changes them.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import sys
import subprocess
import tempfile
import time
import unittest
import zipfile

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "play-proton.sh"
PLAY = (REPO / "PLAY.cmd").read_text(encoding="ascii").replace("\r", "")
BAT = (REPO / "LaunchAMD.bat").read_text(encoding="ascii").replace("\r", "")

# What the Linux launcher passes and PLAY.cmd does not (or only in another way).
LINUX_ONLY = {"VICTORY_DXC_HLSL_2018", "VICTORY_DXC", "VICTORY_VRAM_BUDGET_MB", "VICTORY_ORDERLY_END", "VICTORY_RESTART_FILE"}

UMU = r"""#!/usr/bin/env bash
if [[ $1 == cmd.exe ]]; then mkdir -p "$WINEPREFIX/pfx/drive_c/users/steamuser"; exit 0; fi
if [[ $1 == reg.exe ]]; then printf '%s\n' "$*" >> "$FAKE/reg"; exit 0; fi
printf '%s\n' "$@" > "$FAKE/args"
env > "$FAKE/env"
# what each start was given, one argument after another each ended by a NUL byte, which no argument can hold
n=$(( $(cat "$FAKE/runs" 2>/dev/null || echo 0) + 1 )); echo $n > "$FAKE/runs"
printf '%s\0' "$@" > "$FAKE/argv-$n"
# (and the environment of each start: `env` above is the last start's, and a restart's clearing is for one start)
env > "$FAKE/env-$n"
# a kernel line that comes with the start of one run only; and a run of its own length and status
[[ ! -f $FAKE/sign-in-$n ]] || cp "$FAKE/sign-in-$n" "$FAKE/kernel-lines"
sleep_for=${FAKE_SLEEP:-0}; [[ ! -f $FAKE/sleep-$n ]] || sleep_for=$(<"$FAKE/sleep-$n")
status=${FAKE_STATUS:-0}; [[ ! -f $FAKE/status-$n ]] || status=$(<"$FAKE/status-$n")
# the windows the title opens: lines of windows-opened, %OURS% becoming this process' own number (its
# command line holds the program's file name, as Proton's process of a Windows program does)
open_windows() { [[ ! -f $FAKE/windows-opened ]] || sed "s/%OURS%/$$/" "$FAKE/windows-opened" >> "$FAKE/windows"; }
[[ -n ${FAKE_OPEN_AFTER:-} ]] || open_windows
for ((i = 0; i < sleep_for * 10; i++)); do
    [[ -z ${FAKE_OPEN_AFTER:-} || $i -ne $((FAKE_OPEN_AFTER * 10)) ]] || open_windows
    [[ -z ${FAKE_SIGN_AFTER:-} || $i -ne $((FAKE_SIGN_AFTER * 10)) ]] || cp "$FAKE/kernel-later" "$FAKE/kernel-lines"
    sleep 0.1
done
# What the layer does at the end of a restart, as far as the launcher relies on it: it finds the request's
# name among its arguments (--set VICTORY_RESTART_FILE=<a Windows path>) and turns it into a path of this
# PC by itself, as Wine does (a Linux path would be none: Z: is the root); writes the request's bytes, which a
# test made (FAKE/request-N), to <file>.asked and, as its last act, renames it to <file> (not where the test
# left FAKE/asked-only-N); and ends with a status of its own (a TerminateProcess(.., 0)).
if [[ -f $FAKE/request-$n ]]; then
    file= prev=
    for a in "$@"; do [[ $prev == --set && $a == VICTORY_RESTART_FILE=* ]] && file=${a#*=}; prev=$a; done
    if [[ $file == Z:\\* ]]; then
        path=${file#Z:}; path=${path//\\//}
        cp "$FAKE/request-$n" "$path.asked"
        [[ -f $FAKE/asked-only-$n ]] || mv "$path.asked" "$path"
    else
        echo "$file" >> "$FAKE/no-windows-path"
    fi
fi
# (FAKE_REQUEST_AT: a request written where the test says, for a start that was given no restart switches)
[[ -z ${FAKE_REQUEST_AT:-} || ! -f $FAKE/request-$n ]] || cp "$FAKE/request-$n" "$FAKE_REQUEST_AT"
# Wine's server stays behind the program for a while, holding its output
[[ -z ${FAKE_LINGER:-} ]] || ( sleep "$FAKE_LINGER" & )
echo done > "$FAKE/done"
exit "$status"
"""


# As the real one does, it sets the handling of signals back to the default for what it starts: an
# earlier stand-in did not, and a launcher whose runs Ctrl+C ended passed its test.
INHIBIT = r"""#!/usr/bin/env python3
import os, signal, sys
words = sys.argv[1:]
while words and words[0].startswith("--"):
    words.pop(0)
for s in (signal.SIGINT, signal.SIGHUP, signal.SIGPIPE, signal.SIGTERM):
    signal.signal(s, signal.SIG_DFL)
os.execvp(words[0], words)
"""

# wmctrl 1.07 as far as the launcher uses it. `-lp` prints one line per window: its id as 0x and eight
# hexadecimal digits, the desktop number, the process number (0 where the program gives none), the
# client machine and the title with its spaces (man wmctrl, and one `wmctrl -lp` of this PC read for
# the layout). `-i -c <id>` asks the window to close and prints nothing. Without a display it prints
# the one line it prints then and ends with status 1; a window that does not go away when asked stays
# listed, as it does in the real one while the program has not answered.
WMCTRL = r"""#!/usr/bin/env bash
[[ -n ${DISPLAY:-} ]] || { echo "Cannot open display." >&2; exit 1; }
echo "$*" >> "$FAKE/wmctrl-calls"
case "$*" in
    -lp) cat "$FAKE/windows" 2>/dev/null; exit 0 ;;
    # (FAKE_WMCTRL_SLOW: a close that takes that many seconds to be sent, as it can on a busy desktop)
    "-i -c 0x"*) sleep "${FAKE_WMCTRL_SLOW:-0}"; echo "$3" >> "$FAKE/closed"; exit 0 ;;
esac
echo "Usage: wmctrl [OPTION]..." >&2
exit 1
"""

# notify-send as its man page has it: `notify-send [OPTIONS] {summary} [body]`, `-u` takes low, normal
# or critical. It ends with status 1 where it has no summary or a wrong urgency (and, in the real
# one, where no notification service answers: a test below makes it do that).
NOTIFY = r"""#!/usr/bin/env bash
urgency=normal
while (($#)); do
    case $1 in
        -u|--urgency) urgency=$2; shift ;;
        --) shift; break ;;
        -*) ;;
        *) break ;;
    esac
    shift
done
[[ $urgency =~ ^(low|normal|critical)$ ]] || { echo "Unknown urgency" >&2; exit 1; }
(($#)) || { echo "No summary specified." >&2; exit 1; }
echo "$urgency|$1|${2:-}" >> "$FAKE/notify-calls"
"""

# date, with the clock of `date +%s` run FAKE_CLOCK_SPEED times as fast from its first call on: a test
# of --minutes would else take the minutes. Everything else is the real date.
DATE = r"""#!/usr/bin/env bash
real() { PATH=${PATH#"$FAKE:"} date "$@"; }
if [[ $1 == +%s && -n ${FAKE_CLOCK_SPEED:-} ]]; then
    now=$(real +%s)
    [[ -f $FAKE/clock-base ]] || echo "$now" > "$FAKE/clock-base"
    base=$(<"$FAKE/clock-base")
    echo $((base + (now - base) * FAKE_CLOCK_SPEED))
    exit 0
fi
real "$@"
"""


# uname -r as the test says (FAKE/uname-r); anything else is the real uname
UNAME = r"""#!/usr/bin/env bash
if [[ $1 == -r ]]; then cat "$FAKE/uname-r"; else PATH=${PATH#"$FAKE:"} uname "$@"; fi
"""

# df -Pk <path> as POSIX has it: a header and one row, "Available" in the fourth column, and the
# real one's failure for a path that is not there. A path in a folder named cache has FAKE/df-cache free,
# any other FAKE/df-other (kB).
DF = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE/df-calls"
path=${@: -1}
[[ -e $path ]] || { echo "df: $path: No such file or directory" >&2; exit 1; }
case $path in */cache*) f=$FAKE/df-cache ;; *) f=$FAKE/df-other ;; esac
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/x 1000000000 1 $(cat "$f") 1% /"
"""

# The curl the --fetch tests put first in the PATH: the real one for an address in the test's own folder (as a
# file:// address), and for any other a loud failure with a status no real curl gives. Every address asked is
# written down. (test_fetch_scripts.py has the same one for the scripts alone.)
FETCH_CURL = r"""#!/usr/bin/env bash
url=${@: -1}
printf '%s\n' "$url" >> "$FAKE/curl-log"
case $url in
    "file://$FETCH_ROOT"/*) exec "$REAL_CURL" "$@" ;;
esac
echo "stand-in curl: the test reached for $url, which is not under $FETCH_ROOT" >&2
exit 99
"""

GB = 1024 * 1024  # in kB


def a_request(then="play", args=("play", "Z:\\a folder\\game.exe", "--restarted", "--res", "1440"),
              drained="yes 12", end=True, version="victory restart 1"):
    """The request's bytes as the layer writes them (host/menu.rs, `restart_request`, and the ending thread's
    two last lines): LF-ended lines, an `arg <text>` for each argument with `\\`, LF and CR escaped, then
    `drained yes|no <ms>` and `end`."""
    def escaped(a):
        return a.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
    lines = [version, f"then {then}"] + ["arg " + escaped(a) for a in args] + [f"drained {drained}"]
    return ("\n".join(lines) + "\n" + ("end\n" if end else "")).encode()


def fast_list():
    body = PLAY[PLAY.index("\n:fast\n"):]
    body = body[: body.index("exit /b 0")]
    return re.findall(r"--set (VICTORY_[A-Z0-9_]+=[^\s\"]+)", body)


def speeds():
    """PLAY.cmd's answers on its speed screen: the fast set or not, ray tracing, the cores' mode."""
    out = {n: [True, False, None] for n in "12345678"}
    for number, body in re.findall(r'^if "%A%"=="(\d)" (.*C_(?:RT|FAST).*)$', PLAY, re.M):
        if "C_FAST=0" in body:
            out[number][0] = False
        if "C_RT=1" in body:
            out[number][1] = True
        mode = re.search(r"C_RTHW=([a-z0-9-]+)", body)
        if mode:
            out[number][2] = mode[1]
    return out


def bat_fast_list():
    body = BAT[BAT.index("\n:fast\n"):]
    body = body[: body.index("exit /b 0")]
    return re.findall(r"--set (VICTORY_[A-Z0-9_]+=[^\s\"]+)", body)


# LaunchAMD.bat's defaults, the words each of its screens gives a choice, and what the script is asked for the same
# answer: (the .bat's name, a value of it, the options that give it here)
BAT_DEFAULTS = {"C_CONSOLE": "x", "C_RES": "1440", "C_WIDE": "", "C_FG": "off", "C_HDR": "0", "C_HDRW": "203", "C_FPS": "1000",
                "C_FAST": "1", "C_RT": "0", "C_UI": "band", "C_WIN": "full"}


def bat_args(answers, files_found=True):
    """The arguments LaunchAMD.bat gives victory.exe for answers (a dict over BAT_DEFAULTS), by running the
    lines of its "build the command" part: each is `set "ARGS=..."` or `call :fast`, behind `if` clauses that
    compare a choice with a word. A line of the part that is none of these and not one of the few known to
    change no argument fails the test: the part changed shape, and this has to be read again."""
    c = {**BAT_DEFAULTS, **answers}
    part = BAT[BAT.index("rem ---- build the command ----"): BAT.index("rem The F1 menu's choices")]
    ffx_note = c["C_FG"] == "fsr4" and c["C_CONSOLE"] == "x" and not files_found
    ignored = ('set "FFX_NOTE="', 'if "%C_FG%"=="fsr4" if "%C_CONSOLE%"=="x" call :ffxcheck', 'set "A=%C_HDRW%"', "call :hdrnits")
    line_form = re.compile(r'((?:if (?:not )?(?:"%C_[A-Z]+%"=="[^"]*"|defined FFX_NOTE) )*)(set "ARGS=(?:!ARGS! )?(.*)"|call :fast)$')
    args = ""
    for line in part.splitlines():
        line = line.strip()
        if not line or line.startswith("rem ") or line in ignored:
            continue
        m = line_form.match(line)
        assert m, f"LaunchAMD.bat has a line in its argument part this test does not read: {line}"
        holds = True
        for negated, name, word, defined in re.findall(r'if (not )?(?:"%(C_[A-Z]+)%"=="([^"]*)"|(defined FFX_NOTE))', m[1]):
            holds &= ((c[name] == word) if name else ffx_note) != bool(negated)
        if holds:
            if m[2] == "call :fast":
                args += "".join(f" --set {v}" for v in bat_fast_list())
            else:
                text = re.sub(r"%(C_[A-Z]+)%", lambda k: c[k[1]], m[3])
                args = args + " " + text if "!ARGS!" in line else text
    return args.split()


def bat_findstr_rows():
    """The names the .bat's findstr takes out of the settings file, and which of them its :fromf1 takes over."""
    line = next(l for l in BAT.splitlines() if "findstr.exe" in l and "/v /b /i" in l)
    taken_out = [n for n in re.findall(r'/c:"([A-Z0-9_]+)="', line)]
    over = set(re.findall(r'if /i "!F_K!"=="(VICTORY_[A-Z0-9_]+)"', BAT[BAT.index(":fromf1_one"):]))
    return taken_out, over


class PlayProton(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.fake = root / "fake"
        self.game = root / "a folder of a name" / "game_scarlett_master.exe"
        self.victory = root / "bin" / "victory.exe"
        self.proton = root / "proton"
        self.prefix = root / "prefix"
        for d in (self.fake, self.game.parent, self.victory.parent, self.proton):
            d.mkdir()
        self.game.write_text("placeholder")
        self.victory.write_text("placeholder")
        (self.victory.parent / "dxcompiler.dll").write_text("placeholder")
        (self.proton / "proton").write_text("placeholder")
        (self.proton / "version").write_text("1 stand-in-proton\n")
        self.tool("umu-run", UMU)
        self.tool("systemd-inhibit", INHIBIT)
        self.card(8151, 194)
        self.tool("uname", UNAME)
        self.tool("df", DF)
        (self.fake / "uname-r").write_text("7.3.4-202.test\n")
        (self.fake / "df-cache").write_text(f"{500 * GB}\n")
        (self.fake / "df-other").write_text(f"{500 * GB}\n")
        self.sysroot = root / "sysroot"
        self.laptop()
        self.tool("pactl", "#!/usr/bin/env bash\necho 'Server Name: s'; echo 'Default Sink: speakers'\n")
        self.tool("wmctrl", WMCTRL)
        self.tool("notify-send", NOTIFY)
        self.tool("date", DATE)
        self.kernel("")

    def tool(self, name, text):
        f = self.fake / name
        f.write_text(text)
        f.chmod(f.stat().st_mode | stat.S_IXUSR)

    def card(self, total, used, driver="620.1"):
        self.tool("nvidia-smi", "#!/usr/bin/env bash\ncase $1 in *=name) echo 'A Card';; "
                  f"*=memory.total) echo {total};; *=memory.used) echo {used};; *) echo {driver};; esac\n")

    def no_nvidia(self):
        """nvidia-smi as it is on a PC without the driver's card: there, and silent."""
        self.tool("nvidia-smi", "#!/usr/bin/env bash\nexit 9\n")

    def put(self, path, text):
        f = self.sysroot / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def memory(self, available_kb=27_000_000, total_kb=32_000_000):
        self.put("proc/meminfo", f"MemTotal:       {total_kb} kB\nMemFree:        1 kB\nMemAvailable:   {available_kb} kB\n")

    def swaps(self, zram_kb=8388604, disk_kb=35019732):
        rows = ["Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority"]
        if zram_kb:
            rows.append(f"/dev/zram0                              partition\t{zram_kb}\t0\t100")
        if disk_kb:
            rows.append(f"/dev/nvme0n1p4                          partition\t{disk_kb}\t0\t-1")
        self.put("proc/swaps", "\n".join(rows) + "\n")

    def drm(self, cards):
        """/sys/class/drm as it is laid out: cardN/device/vendor, cardN/device/driver (a link to the
        driver's folder) and one folder cardN-<output>/status for each output, 'connected' or not."""
        import shutil
        shutil.rmtree(self.sysroot / "sys/class/drm", ignore_errors=True)
        for name, (vendor, driver, outputs) in cards.items():
            d = self.sysroot / "sys/class/drm" / name / "device"
            d.mkdir(parents=True)
            (d / "vendor").write_text(vendor + "\n")
            (d / "driver").symlink_to(f"../../../../bus/pci/drivers/{driver}")
            for output, status in outputs.items():
                self.put(f"sys/class/drm/{name}-{output}/status", status + "\n")

    NVIDIA, AMD = "0x10de", "0x1002"

    def laptop(self):
        """The development laptop as it was measured on 2026-11-29, with a monitor on the NVIDIA card's
        HDMI port and the PC's own panel on the other card."""
        self.memory()
        self.swaps()
        self.put("proc/sys/vm/max_map_count", "16777216\n")
        self.put("dev/ntsync", "")
        self.drm({"card0": (self.NVIDIA, "nvidia", {"HDMI-A-1": "connected"}),
                  "card1": (self.AMD, "amdgpu", {"DP-1": "disconnected", "eDP-1": "connected", "Writeback-1": "unknown"})})

    def kernel(self, lines):
        (self.fake / "kernel-lines").write_text(lines)
        self.tool("journalctl", f'#!/usr/bin/env bash\necho "$EPOCHREALTIME $*" >> "{self.fake}/journalctl-calls"\ncat "{self.fake}/kernel-lines"\n')

    def command(self, *options, dry=True, dlss="off"):
        cmd = [str(SCRIPT), "--game", str(self.game.parent), "--victory", str(self.victory), "--proton", str(self.proton),
               "--prefix", str(self.prefix), "--runner", "umu"]
        if dlss:
            cmd += ["--dlss", dlss]
        return cmd + list(options) + (["--dry-run"] if dry else [])

    def environment(self, **more):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VICTORY_", "XDG_", "GAMESCOPE"))}
        env.update(PATH=f"{self.fake}:{env['PATH']}", HOME=self.tmp.name, FAKE=str(self.fake), DISPLAY=":9",
                   PLAY_PROTON_ROOT=str(self.sysroot))
        env.update(more)
        return env

    def run_it(self, *options, dry=False, dlss="off", **more):
        return subprocess.run(self.command(*options, dry=dry, dlss=dlss), env=self.environment(**more),
                              capture_output=True, text=True, timeout=60)

    def dry(self, *options, dlss="off", **more):
        r = self.run_it(*options, dry=True, dlss=dlss, **more)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [line.split(" ", 1) for line in r.stdout.splitlines()]
        args = [v for k, v in rows if k == "arg"]
        env = dict(v.split("=", 1) for k, v in rows if k == "env")
        sets = [args[i + 1] for i, a in enumerate(args) if a == "--set"]
        return args, env, sets

    # ---- against PLAY.cmd ----

    def test_play_cmd_is_still_read_as_it_is_written(self):
        self.assertGreaterEqual(len(fast_list()), 25)
        self.assertEqual({n for n, s in speeds().items() if s[1]}, set("245678"))
        self.assertEqual([n for n, s in speeds().items() if not s[0]], ["3"])

    def test_every_speed_passes_what_play_cmd_passes(self):
        for number, (fast, rt, mode) in speeds().items():
            want = ["VICTORY_REFLEX=boost", "VICTORY_FULLSCREEN=1"]
            want += ["VICTORY_RT_NATIVE=1"] if rt else []
            want += [f"VICTORY_RT_HW={mode}"] if mode else []
            want += ["VICTORY_PIPELINE_SAMPLER_TABLE=1"] + (fast_list() if fast else [])
            _, _, sets = self.dry("--speed", number)
            got = [s for s in sets if s.split("=")[0] not in LINUX_ONLY]
            self.assertEqual(got, want, f"speed {number}")

    def test_a_default_start_has_no_ray_tracing(self):
        _, _, sets = self.dry()
        self.assertFalse([s for s in sets if s.startswith("VICTORY_RT_")])

    def test_each_switch_play_cmd_can_set_can_be_set_here(self):
        wide = set(re.findall(r"--set (VICTORY_[A-Z0-9_]+)=", PLAY))
        seen = set()
        for options in ((), ("--speed", "2"), ("--width", "3840"), ("--ui", "stretch")):
            seen |= {s.split("=")[0] for s in self.dry(*options)[2]}
        self.assertEqual(wide - seen, set())
        self.assertEqual(seen - wide - LINUX_ONLY, set())

    def test_defaults_are_play_cmds(self):
        defaults = dict(re.findall(r'^set "(C_[A-Z]+)=([^"]*)"$', PLAY[: PLAY.index("if exist \"%LAST%\"")], re.M))
        self.assertEqual((defaults["C_RES"], defaults["C_DLSS"], defaults["C_FPS"], defaults["C_FG"], defaults["C_WIN"],
                          defaults["C_REFLEX"], defaults["C_FAST"], defaults["C_RT"], defaults["C_CONSOLE"], defaults["C_HDR"]),
                         ("1440", "quality", "1000", "ready", "full", "boost", "1", "0", "x", "0"))
        args, _, _ = self.dry(dlss=None)
        self.assertEqual(args[3:9], ["--res", "1440", "--dlss", "quality", "--fps", "1000"])
        for not_default in ("--series-s", "--hdr", "--no-framegen-ready", "--framegen"):
            self.assertNotIn(not_default, args)

    # ---- the options ----

    def test_options(self):
        args, _, sets = self.dry("--series-s", "--fg", "4", "--hdr", "--hdr-white", "400", "--fps", "60", "--window",
                                 "--reflex", "off", "--ui", "stretch", "--set", "VICTORY_X=1 2")
        self.assertIn("--series-s", args)
        self.assertEqual(args[args.index("--framegen") + 1], "4")
        self.assertEqual(args[args.index("--hdr-white") + 1], "400")
        self.assertEqual(args[args.index("--fps") + 1], "60")
        self.assertNotIn("VICTORY_FULLSCREEN=1", sets)
        self.assertFalse([s for s in sets if s.startswith("VICTORY_REFLEX")])
        self.assertIn("VICTORY_UI_LETTERBOX=0", sets)
        self.assertEqual(sets[-1], "VICTORY_X=1 2", "what is asked for goes last, so it goes over the rest")

    def test_wrong_values_are_refused(self):
        for options in (("--res", "5k"), ("--fps", "08"), ("--fps", "1001"), ("--hdr-white", "79"), ("--speed", "9"), ("--fg", "1"),
                        ("--width", "2561"), ("--width", "3440", "--series-s"), ("--set", "PATH=/"), ("--vram-budget", "10"),
                        ("--reflex", "yes"), ("--runner", "wine"), ("--no-such",), ("--fps",)):
            r = self.run_it(*options, dry=True)
            self.assertEqual(r.returncode, 2, f"{options}: {r.stdout}{r.stderr}")
            self.assertIn("play-proton:", r.stderr)

    def test_paths_are_windows_paths_to_the_program_and_a_linux_path_to_proton(self):
        args, _, _ = self.dry()
        self.assertEqual(args[0], str(self.victory))
        self.assertEqual(args[1], "play")
        self.assertEqual(args[2], "Z:" + str(self.game).replace("/", "\\"))

    def test_a_tool_takes_the_environment_and_none_of_the_start(self):
        r = subprocess.run(self.command("--dry-run", "--tool", "shader-model", dry=False), env=self.environment(),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("env WINEPREFIX=", r.stdout)
        self.assertEqual([v[4:] for v in r.stdout.splitlines() if v.startswith("arg ")], [str(self.victory), "shader-model"])

    def test_the_precompile(self):
        args, _, _ = self.dry("--precompile", "all")
        self.assertEqual(args[1], "precompile")
        self.assertEqual(args[-1], "--every-pipeline")
        self.assertNotIn("--every-pipeline", self.dry("--precompile")[0])

    def test_plain_has_no_work_around(self):
        names = ("VKD3D_DISABLE_EXTENSIONS", "VKD3D_CONFIG")
        self.assertTrue(all(n in self.dry()[1] for n in names))
        self.assertFalse(any(n in self.dry("--plain")[1] for n in names))

    def test_there_is_a_budget_only_where_it_is_asked_for(self):
        def budget(*options):
            return [s for s in self.dry(*options)[2] if s.startswith("VICTORY_VRAM_BUDGET_MB")]
        self.assertEqual(budget(), [])
        self.assertEqual(budget("--vram-budget", "4900"), ["VICTORY_VRAM_BUDGET_MB=4900"])
        for wrong in ("auto", "off", "10", "05900"):
            self.assertEqual(self.run_it("--vram-budget", wrong, dry=True).returncode, 2, wrong)

    def test_gamescope_gets_its_own_layer(self):
        self.assertNotIn("ENABLE_GAMESCOPE_WSI", self.dry()[1])
        self.assertIn("ENABLE_GAMESCOPE_WSI", self.dry(XDG_CURRENT_DESKTOP="gamescope")[1])

    def test_a_title_in_the_repository_is_refused(self):
        inside = REPO / "target-title-test"
        inside.mkdir()
        self.addCleanup(lambda: __import__("shutil").rmtree(inside))
        (inside / "game_scarlett_master.exe").write_text("placeholder")
        r = subprocess.run([str(SCRIPT), "--game", str(inside), "--dry-run"], env=self.environment(), capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("inside this repository", r.stderr)

    def test_a_dry_run_does_nothing(self):
        before = sorted(p.relative_to(self.tmp.name) for p in Path(self.tmp.name).rglob("*"))
        self.dry()
        after = sorted(p.relative_to(self.tmp.name) for p in Path(self.tmp.name).rglob("*"))
        self.assertEqual(before, after)

    # ---- a run, with stand-ins ----

    def logs(self):
        return self.prefix / "pfx/drive_c/users/steamuser/AppData/Local/victory/logs"

    def test_a_run(self):
        r = self.run_it(FAKE_STATUS="0", VICTORY_LEFT_OVER="1", VICTORY_X="2")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = dict(line.split("=", 1) for line in (self.fake / "env").read_text().splitlines() if "=" in line)
        self.assertEqual(env["VKD3D_CONFIG"], "no_descriptor_heap")
        self.assertFalse([n for n in env if n.startswith("VICTORY_")], "the shell's own switches are not handed on")
        self.assertIn("VICTORY_LEFT_OVER", r.stderr)
        self.assertEqual((self.fake / "args").read_text().splitlines()[0], str(self.victory))

    def test_the_kernels_lines_are_kept_without_the_hosts_name(self):
        self.assertEqual(self.run_it().returncode, 0)
        self.assertIn("--no-hostname", [c for c in (self.fake / "journalctl-calls").read_text().splitlines() if "--since" in c][0])

    def test_the_status_is_the_programs(self):
        self.assertEqual(self.run_it(FAKE_STATUS="7").returncode, 7)

    def test_an_xid_fails_a_run_that_ended_well(self):
        self.kernel("host kernel: NVRM: Xid (PCI:0000:05:00): 13, pid=1, name=main, Graphics SM\n")
        r = self.run_it()
        self.assertEqual(r.returncode, 3)
        self.assertIn("Xid 13 (1 lines)", r.stdout)
        self.assertIn("failed run", r.stdout)
        self.assertEqual(self.run_it(FAKE_STATUS="5").returncode, 5, "a status of its own is kept")

    def test_a_failed_mapping_fails_a_run_that_ended_well(self):
        for line in ("NVRM: intermapRegisterDmaMapping: Failed to insert new mapping node for range 0x10-0x1F!",
                     "NVRM: dmaAllocMapping_GM107: can't update VA space for mapping @vaddr=0x10"):
            self.kernel(f"kernel: {line}\n")
            r = self.run_it()
            self.assertEqual(r.returncode, 3, line)
            self.assertIn("failed mappings of the card's memory (1 lines)", r.stdout)

    def test_each_stop_sign_is_counted_and_goes_into_the_record(self):
        self.kernel("kernel: NVRM: Xid (PCI:0000:05:00): 13, pid=1\n" * 3 + "kernel: NVRM: Xid (PCI:0000:05:00): 109, pid=1\n"
                    "kernel: NVRM: intermapRegisterDmaMapping: Failed to insert new mapping node for range 0x10-0x1F!\n"
                    "kernel: Out of memory: Killed process 1 (main)\n")
        self.run_it()
        record = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertIn("stop signs Xid 13 (3 lines),Xid 109 (1 lines),failed mappings of the card's memory (1 lines),out of memory (1 lines)", record)

    def test_other_lines_of_the_driver_are_no_stop_sign(self):
        self.kernel("kernel: NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  620.70.06  Release Build\n"
                    "kernel: NVRM: memMap_IMPL: CPU mapping not supported for addressSpace: 0x1\n")
        self.assertEqual(self.run_it().returncode, 0)
        self.assertIn("stop signs none", next(self.logs().glob("run-record-*.txt")).read_text())

    def test_a_network_cards_xid_is_none(self):
        self.kernel("host kernel: r8169 0000:02:00.0 eth0: RTL8168h/8111h, XID 541, IRQ 129\n")
        self.assertEqual(self.run_it().returncode, 0)

    def test_an_out_of_memory_kill_fails_a_run(self):
        self.kernel("host kernel: Out of memory: Killed process 1 (main)\n")
        self.assertEqual(self.run_it().returncode, 3)

    def test_the_record_says_what_ran_and_not_the_folders_name(self):
        r = self.run_it("--set", "VICTORY_X=1")
        self.assertEqual(r.returncode, 0, r.stderr)
        record = next(self.logs().glob("run-record-*.txt")).read_text()
        for line in ("distribution ", "kernel ", "card A Card, 8151 MB, 194 MB", "proton 1 stand-in-proton", "victory.exe sha256 ",
                     "set VKD3D_CONFIG=no_descriptor_heap", "argument VICTORY_X=1", "ended "):
            self.assertIn(line, record)
        self.assertNotIn("a folder of a name", record)
        self.assertNotIn(self.tmp.name, record, "the home folder's name (HOME is the test's own folder here)")
        self.assertIn("set WINEPREFIX=~/prefix", record)
        self.assertTrue(list(self.logs().glob("kernel-*.txt")))

    def test_the_folders_name_is_taken_out_where_victory_lies_beside_the_title_too(self):
        beside = self.game.parent / "victory.exe"
        beside.write_text("placeholder")
        (self.game.parent / "dxcompiler.dll").write_text("placeholder")
        (self.game.parent / "dxil.dll").write_text("placeholder")
        self.victory = beside
        self.assertEqual(self.run_it("--dxc", str(self.game.parent)).returncode, 0)
        record = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertIn("argument <the title's folder>/victory.exe", record)
        self.assertIn("argument VICTORY_DXC=<the title's folder>", record)
        self.assertNotIn("a folder of a name", record)

    def test_the_titles_folder_is_only_read(self):
        before = [(p, p.stat().st_mtime_ns) for p in sorted(self.game.parent.rglob("*"))] + [self.game.parent.stat().st_mtime_ns]
        self.assertEqual(self.run_it().returncode, 0)
        after = [(p, p.stat().st_mtime_ns) for p in sorted(self.game.parent.rglob("*"))] + [self.game.parent.stat().st_mtime_ns]
        self.assertEqual(before, after)

    def signalled(self, number):
        """The launcher's whole process group is sent a signal while it runs, as a terminal does."""
        (self.fake / "done").unlink(missing_ok=True)
        (self.fake / "env").unlink(missing_ok=True)
        p = subprocess.Popen(self.command(dry=False), env=self.environment(FAKE_SLEEP="3", FAKE_STATUS="0"), start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        end = time.time() + 30
        while not (self.fake / "env").exists() and time.time() < end:
            time.sleep(0.05)
        os.killpg(p.pid, number)
        p.communicate(timeout=60)
        return p.returncode

    def test_ctrl_c_does_not_end_the_run(self):
        self.assertEqual(self.signalled(signal.SIGINT), 0)
        self.assertTrue((self.fake / "done").exists(), "the run went on to its own end")

    def test_a_closed_terminal_does_not_end_the_run(self):
        self.assertEqual(self.signalled(signal.SIGHUP), 0)
        self.assertTrue((self.fake / "done").exists(), "the run went on to its own end")
        self.assertIn("stop signs none", next(self.logs().glob("run-record-*.txt")).read_text(), "and was looked at after it")

    def test_no_display_and_no_prefix(self):
        env = self.environment()
        env.pop("DISPLAY")
        env.pop("WAYLAND_DISPLAY", None)
        r = subprocess.run(self.command(dry=False), env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no display", r.stderr)
        self.assertFalse(self.prefix.exists())

    def test_dlss_without_its_files_is_refused_and_says_how(self):
        r = self.run_it(dlss="quality")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--fetch", r.stderr)
        self.assertFalse((self.fake / "args").exists())

    def test_without_a_sound_device_it_does_not_start(self):
        for sink in ("", " auto_null"):
            self.tool("pactl", f"#!/usr/bin/env bash\necho 'Server Name: s'; echo 'Default Sink:{sink}'\n")
            r = self.run_it()
            self.assertEqual(r.returncode, 2)
            self.assertIn("--null-sink", r.stderr)

    def test_a_null_sink_is_given_and_taken_back(self):
        self.tool("pactl", '#!/usr/bin/env bash\nif [[ $1 == info ]]; then echo "Default Sink: auto_null"; '
                  'else echo "$*" >> "$FAKE/pactl-calls"; echo 42; fi\n')
        self.assertEqual(self.run_it("--null-sink").returncode, 0)
        calls = (self.fake / "pactl-calls").read_text()
        self.assertIn("load-module module-null-sink", calls)
        self.assertIn("unload-module 42", calls)
        self.assertEqual(calls.count("unload-module"), 1, "the watcher beside the run does not take it back too")
        self.assertIn("PULSE_SINK=victory_null", (self.fake / "env").read_text())

    def test_the_input_method_is_set_aside_only_when_asked(self):
        self.run_it()
        self.assertFalse((self.fake / "reg").exists())
        self.run_it("--no-input-method")
        self.assertIn("UseXIM", (self.fake / "reg").read_text())


    # ---- the preflight, in a start and with --check ----

    def check(self, *options, game=False, **more):
        """--check: without --game unless asked, so what it says is of the PC alone."""
        if game:
            cmd = self.command(*options, "--check", dry=False)
        else:
            cmd = [str(SCRIPT), "--prefix", str(self.prefix), "--check", *options]
        return subprocess.run(cmd, env=self.environment(**more), capture_output=True, text=True, timeout=60)

    def said(self, r, start):
        """The one line --check says that begins with start, and none other may."""
        lines = [l.removeprefix("play-proton: ") for l in r.stdout.splitlines() if l.removeprefix("play-proton: ").startswith(start)]
        self.assertEqual(len(lines), 1, f"{start!r} in: {r.stdout}{r.stderr}")
        return lines[0]

    def tree(self):
        return sorted((p.relative_to(self.tmp.name), p.lstat().st_mtime_ns) for p in Path(self.tmp.name).rglob("*") if self.fake not in p.parents
                      and p != self.fake)

    def test_check_says_what_it_read_on_the_laptop_of_2026_11_29(self):
        r = self.check()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual(self.said(r, "vm.max_map_count"), "vm.max_map_count: 16777216: enough, 262144 are wanted")
        self.assertIn("present", self.said(r, "/dev/ntsync"))
        self.assertTrue(self.said(r, "swap").startswith("swap: 8 GB of zram and 33 GB on disk"))
        self.assertTrue(self.said(r, "kernel:").startswith("kernel: 7.3.4-202.test: 6.7 or later"))
        self.assertTrue(self.said(r, "NVIDIA driver").startswith("NVIDIA driver: 620.1: 615 or later"))
        self.assertTrue(self.said(r, "memory").startswith("memory: 25 GB free of 30 GB: enough"))
        self.assertIn("8151 MB, 194 MB in use", self.said(r, "card memory"))
        self.assertIn("connected outputs: HDMI-A-1", self.said(r, "drm card0"))
        self.assertIn("connected outputs: eDP-1 (the PC's own panel)", self.said(r, "drm card1"))
        self.assertIn("NVIDIA, driver nvidia", self.said(r, "drm card0"))
        self.assertIn("AMD, driver amdgpu", self.said(r, "drm card1"))
        self.assertTrue(r.stdout.rstrip().endswith("0 would refuse a start, 0 would warn"), r.stdout)

    def test_check_needs_no_title_and_with_one_looks_at_its_files(self):
        r = self.check(game=False, PATH=f"{self.fake}:{os.environ['PATH']}")
        self.assertEqual(r.returncode, 0)
        self.assertIn("no --game", self.said(r, "files"))
        r = self.check(game=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("are there", self.said(r, "files"))
        self.assertNotIn("a folder of a name", r.stdout, "the title's folder is not said")
        self.game.unlink()
        r = self.check(game=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no game_scarlett_master.exe", r.stderr)

    def test_check_starts_nothing(self):
        before = self.tree()
        for options, game in (((), False), (("--null-sink", "--close-on-fault", "--minutes", "5"), False), (("--null-sink",), True)):
            r = self.check(*options, game=game)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.tree(), before, "no folder, prefix, cache, record or log is made")
        for name in ("args", "env", "reg", "done", "closed", "notify-calls", "pactl-calls", "windows"):
            self.assertFalse((self.fake / name).exists(), name)
        self.assertEqual(self.calls("wmctrl-calls"), ["-lp"], "wmctrl only lists, and only where it is asked for")
        self.assertEqual([c for c in self.calls("journalctl-calls") if "--since" in c], [], "the kernel's log is not read for a run")
        self.assertFalse(self.prefix.exists())
        self.assertFalse((Path(self.tmp.name) / ".cache").exists())
        self.assertFalse(self.leftovers())

    def test_check_is_refused_with_what_starts_something(self):
        for options in (("--dry-run",), ("--precompile",), ("--fetch",), ("--tool", "config")):
            r = subprocess.run([str(SCRIPT), "--check", *options], env=self.environment(), capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 2, options)
            self.assertIn("--check starts nothing", r.stderr)
        self.assertFalse((self.fake / "args").exists())

    def test_what_would_refuse_a_start_ends_check_with_2_and_a_warning_does_not(self):
        env = self.environment()
        env.pop("DISPLAY")
        env.pop("WAYLAND_DISPLAY", None)
        r = subprocess.run([str(SCRIPT), "--prefix", str(self.prefix), "--check"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("display: none, and the prefix is not made: would refuse: no display, and no prefix yet", r.stdout)
        self.assertIn("1 would refuse a start", r.stdout)
        self.assertTrue(r.stdout.count("\n") > 10, "the checks after the refused one are said too")
        (self.prefix / "pfx").mkdir(parents=True)
        r = subprocess.run([str(SCRIPT), "--prefix", str(self.prefix), "--check"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("display: none, but the prefix is made", r.stdout)
        for sink in ("", " auto_null"):
            self.tool("pactl", f"#!/usr/bin/env bash\necho 'Server Name: s'; echo 'Default Sink:{sink}'\n")
            r = self.check()
            self.assertEqual(r.returncode, 2, sink)
            self.assertIn("would refuse: no sound device", r.stdout)
            self.assertEqual(self.check("--null-sink").returncode, 0)
        self.tool("pactl", "#!/usr/bin/env bash\necho 'Server Name: s'; echo 'Default Sink: speakers'\n")
        self.tool("journalctl", "#!/usr/bin/env bash\nexit 1\n")
        r = self.check("--close-on-fault")
        self.assertEqual(r.returncode, 2)
        self.assertIn("would refuse: --close-on-fault needs the kernel's log", r.stdout)
        r = self.check("--minutes", "5")
        self.assertEqual((r.returncode, r.stdout.count("would warn:")), (0, 1), "the log is a warning where nothing needs it")
        self.tool("wmctrl", "#!/usr/bin/env bash\necho 'Cannot open display.' >&2\nexit 1\n")
        r = self.check("--minutes", "5")
        self.assertEqual(r.returncode, 2)
        self.assertIn("would refuse: wmctrl cannot list windows", r.stdout)

    def test_a_start_says_the_warnings_it_said_before(self):
        self.memory(available_kb=3_000_000)
        self.put("proc/sys/vm/max_map_count", "65530\n")
        (self.sysroot / "dev/ntsync").unlink()
        (self.fake / "df-other").write_text(f"{5 * GB}\n")
        self.tool("pactl", "#!/usr/bin/env bash\nexit 1\n")
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        for line in ("warning: only 2 GB of memory are free: close other programs first (a browser above all)",
                     "warning: vm.max_map_count is under 262144: the title keeps about 100,000 views of single pages and splits more off",
                     "warning: no /dev/ntsync (a kernel of 6.14 or later has it): Wine's waits are slower without it",
                     "warning: less than 20 GB of disk are free where the prefix is",
                     "warning: no sound server answers: the title freezes on loading without a playback device"):
            self.assertIn("play-proton: " + line, r.stderr)
        self.assertNotIn("would", r.stdout, "and a start says nothing else of the checks")
        self.assertNotIn("enough", r.stdout)

    def test_check_says_the_same_warnings_as_would_warn(self):
        self.memory(available_kb=3_000_000)
        self.put("proc/sys/vm/max_map_count", "65530\n")
        (self.sysroot / "dev/ntsync").unlink()
        (self.fake / "df-other").write_text(f"{5 * GB}\n")
        r = self.check()
        self.assertEqual(r.returncode, 0, "a warning refuses nothing")
        self.assertIn("memory: 2 GB free of 30 GB: would warn: only 2 GB of memory", r.stdout)
        self.assertIn("vm.max_map_count: 65530: would warn", r.stdout)
        self.assertIn("/dev/ntsync: absent: would warn", r.stdout)
        self.assertIn("disk where the prefix goes: 5 GB free: would warn: less than 20 GB", r.stdout)
        self.assertIn("5 would warn", r.stdout, "the prefix's disk and the caches', which are on one disk here")

    def test_the_prefixs_disk_is_not_judged_where_its_folder_is_not_made_as_before(self):
        r = self.check("--prefix", str(Path(self.tmp.name) / "none" / "prefix"))
        self.assertIn("is not made yet: not judged, and a start does not judge it either", r.stdout)
        self.assertEqual(r.returncode, 0)

    def test_the_kernel_must_be_6_7_or_later(self):
        for release, ok in (("6.6.9-200.fc39.x86_64", False), ("5.15.0-generic", False), ("6.7.0", True), ("6.7.1-arch1-1", True),
                            ("6.10.2-1-default", True), ("7.3.4-202.nobara.fc44.x86_64", True), ("6.14.0-rc2+", True)):
            (self.fake / "uname-r").write_text(release + "\n")
            r = self.check()
            line = self.said(r, "kernel:")
            self.assertEqual("would warn" in line, not ok, f"{release}: {line}")
            self.assertEqual(r.returncode, 0)
            warned = self.run_it().stderr
            self.assertEqual("older than 6.7" in warned, not ok, f"{release}: {warned}")
        (self.fake / "uname-r").write_text("6.6.1\n")
        self.assertIn("warning: the kernel is older than 6.7: its tracking of written pages (PAGEMAP_SCAN)", self.run_it().stderr)

    def test_a_kernel_whose_version_cannot_be_read_warns(self):
        (self.fake / "uname-r").write_text("unknown\n")
        self.assertIn("would warn: the kernel's version cannot be read", self.check().stdout)
        self.assertIn("the kernel's version cannot be read", self.run_it().stderr)

    def test_the_nvidia_driver_must_be_615_or_later_for_reflex(self):
        for driver, ok in (("614.99", False), ("550.54.14", False), ("615.0", True), ("615.12.01", True), ("620.70.06", True), ("1000.1", True)):
            self.card(8151, 194, driver=driver)
            line = self.said(self.check(), "NVIDIA driver")
            self.assertEqual("would warn" in line, not ok, f"{driver}: {line}")
            warned = self.run_it().stderr
            self.assertEqual("older than 615" in warned, not ok, f"{driver}: {warned}")
        self.card(8151, 194, driver="550.54.14")
        self.assertEqual(self.run_it("--reflex", "off").returncode, 0)
        self.assertNotIn("615", self.run_it("--reflex", "off").stderr, "with Reflex off the driver's age is no fault")
        self.assertIn("but it is off here", self.check("--reflex", "off").stdout)
        self.card(8151, 194, driver="a.b")
        self.assertIn("would warn: the driver's version cannot be read", self.check().stdout)

    def test_without_an_nvidia_driver_nothing_is_said_of_it_in_a_start_and_check_says_it_is_not_judged(self):
        self.no_nvidia()
        self.drm({"card0": (self.AMD, "amdgpu", {"eDP-1": "connected"})})
        r = self.check()
        self.assertEqual(r.returncode, 0)
        self.assertIn("NVIDIA driver: nvidia-smi gives none: not judged", r.stdout)
        self.assertIn("card memory: no NVIDIA card: not judged", r.stdout)
        self.assertEqual(self.run_it().stderr, "")

    # nvidia-smi's process monitor as driver 620.70 prints it (a line of names, a line of units, a row a
    # program), with rows that hold nothing and the row of a card nothing runs on
    MONITOR = ("# gpu         pid   type     fb   ccpm    command \n"
               "# Idx           #    C/G     MB     MB    name \n"
               "    0       3219   C+G    300      0    a compositor   \n"
               "    0       4100     G    900      0    browser        \n"
               "    0       4200     C    180      0    recorder       \n"
               "    0       4300     G      0      0    holds-nothing  \n"
               "    0          -     -      -      -    -              \n")

    def card_and_programs(self, total, used, monitor):
        """A card as card() gives it, whose nvidia-smi also answers `pmon` with monitor and notes what it was asked."""
        (self.fake / "pmon-says").write_text(monitor)
        self.tool("nvidia-smi", '#!/usr/bin/env bash\necho "$*" >> "$FAKE/nvidia-smi-calls"\ncase $1 in *=name) echo "A Card";; '
                  f'*=memory.total) echo {total};; *=memory.used) echo {used};; pmon) cat "$FAKE/pmon-says";; *) echo 620.1;; esac\n')

    def test_card_memory_other_programs_hold_warns_with_their_names_and_goes_into_the_record(self):
        self.card_and_programs(8151, 1400, self.MONITOR)
        held = "browser 900 MB, a compositor 300 MB, recorder 180 MB"
        r = self.check()
        self.assertEqual(r.returncode, 0, "a warning refuses nothing")
        self.assertEqual(self.said(r, "card memory"),
                         f"card memory: A Card, 8151 MB, 1400 MB in use: would warn: 1400 MB of the card's 8151 MB are in use before the start ({held}): "
                         "the title has filled a card of 8 GB by itself, and what other programs hold is not there for it (close them first)")
        self.assertIn("1 would warn", r.stdout)
        self.assertEqual([c for c in self.calls("nvidia-smi-calls") if c.startswith("pmon")], ["pmon -i 0 -c 1 -s m"], "asked once, of the first card")
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"play-proton: warning: 1400 MB of the card's 8151 MB are in use before the start ({held}): ", r.stderr)
        record = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertIn("card A Card, 8151 MB, 1400 MB in use at the start, driver 620.1\n", record, "the card's line is as it was")
        self.assertIn(f"card memory held at the start by {held}\n", record)

    def test_card_memory_is_warned_of_from_512_mb_held_where_under_8192_mb_are_left(self):
        for total, used, warns in ((8151, 511, False), (8151, 512, True), (8151, 7000, True), (6144, 100, False), (6144, 600, True),
                                   (12288, 4096, False), (12288, 4097, True), (24564, 3000, False), (24564, 16373, True)):
            self.card_and_programs(total, used, self.MONITOR)
            (self.fake / "nvidia-smi-calls").unlink(missing_ok=True)
            line = self.said(self.check(), "card memory")
            self.assertEqual("would warn" in line, warns, f"{total} {used}: {line}")
            self.assertEqual(any(c.startswith("pmon") for c in self.calls("nvidia-smi-calls")), warns, "who holds it is asked only for a warning")
        self.card_and_programs(8151, 194, self.MONITOR)
        r = self.check()
        self.assertEqual(self.said(r, "card memory"),
                         "card memory: A Card, 8151 MB, 194 MB in use: what other programs hold is not warned of (512 MB or more, with under 8192 MB "
                         "left, would be); what the title needs is not judged: it depends on the size it draws at")
        self.assertIn("0 would warn", r.stdout)
        r = self.run_it()
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertNotIn("card memory held", next(self.logs().glob("run-record-*.txt")).read_text())

    def test_the_cards_programs_are_read_by_the_monitors_own_column_names(self):
        older = ("# gpu        pid  type    fb    command\n# Idx          #   C/G    MB    name\n"
                 "    0       1200     G   700    one\n    0       1300     C   650    two words\n")
        wider = ("# gpu   pid   type   new   fb   ccpm   command\n    0   77   G   5   40   0   last\n    0   78   G   9   800   0   first\n")
        no_names = "    0       1200     G   700     0    one\n    0       1300     G    90     0    two\n"
        many = self.MONITOR + "".join(f"    0       5{i:03}     G     {10 + i}      0    small{i}\n" for i in range(4))
        for monitor, held in ((older, "one 700 MB, two words 650 MB"), (wider, "first 800 MB, last 40 MB"), (no_names, "one 700 MB, two 90 MB"),
                              (many, "browser 900 MB, a compositor 300 MB, recorder 180 MB, small3 13 MB, small2 12 MB and 2 more"),
                              ("", "nvidia-smi names no program"), ("# gpu pid type fb ccpm command\n    0   -   -   -   -   -\n", "nvidia-smi names no program"),
                              ("NVIDIA-SMI has failed\n", "nvidia-smi names no program")):
            self.card_and_programs(8151, 1400, monitor)
            self.assertIn(f"are in use before the start ({held}): ", self.said(self.check(), "card memory"), monitor)
        # the stand-in every other test has answers what it does not know with the driver's version: no program is read out of that
        self.card(8151, 1400)
        self.assertIn("(nvidia-smi names no program)", self.said(self.check(), "card memory"))
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("card memory held", next(self.logs().glob("run-record-*.txt")).read_text(), "no line where no program was named")

    def test_swap_and_zram_together_must_be_8_gb(self):
        for zram, disk, ok in ((8388604, 0, True), (0, 8388604, True), (4 * GB, 4 * GB, True), (2 * GB, 0, False), (0, 0, False),
                               (1 * GB, 6 * GB, False)):
            self.swaps(zram, disk)
            r = self.check()
            line = self.said(r, "swap")
            self.assertEqual("would warn" in line, not ok, f"{zram} {disk}: {line}")
            self.assertEqual(r.returncode, 0)
            self.assertEqual("of swap and zram" in self.run_it().stderr, not ok, f"{zram} {disk}")
        self.swaps(2 * GB, 3 * GB)
        self.assertIn("swap: 2 GB of zram and 3 GB on disk, beside 30 GB of memory: would warn: under 8 GB of swap and zram", self.check().stdout)
        (self.sysroot / "proc/swaps").unlink()
        self.assertIn("swap: 0 GB of zram and 0 GB on disk", self.check().stdout, "a PC that has no list has no swap")

    def test_the_disk_of_the_caches_is_looked_at_where_they_go_and_must_have_8_gb(self):
        cache = Path(self.tmp.name) / "cache"
        cache.mkdir()
        for free, ok in ((9 * GB, True), (8 * GB, True), (7 * GB, False), (0, False)):
            (self.fake / "df-cache").write_text(f"{free}\n")
            r = self.check(XDG_CACHE_HOME=str(cache))
            line = self.said(r, "disk where the caches go")
            self.assertEqual("would warn" in line, not ok, line)
            self.assertEqual(r.returncode, 0)
            self.assertEqual("less than 8 GB of disk are free where the shader caches go" in self.run_it(XDG_CACHE_HOME=str(cache)).stderr, not ok)
        self.assertIn(f"-Pk {cache}", self.calls("df-calls"), "the cache's own folder, for the nearest one there is")
        self.assertIn("disk where the caches go", self.said(self.check(XDG_CACHE_HOME=str(cache)), "disk where the caches go"))
        # the folder is not made yet (nor is its parent's folder): the nearest one that is there is asked
        fresh = Path(self.tmp.name) / "cache2"
        fresh.mkdir()
        (self.fake / "df-calls").unlink()
        (self.fake / "df-cache").write_text(f"{1 * GB}\n")
        r = self.check(XDG_CACHE_HOME=str(fresh / "not" / "yet"))
        self.assertIn("would warn", self.said(r, "disk where the caches go"))
        self.assertIn(f"-Pk {fresh}", self.calls("df-calls"))
        self.assertFalse((fresh / "not").exists(), "and nothing is made")

    def test_the_card_that_renders_is_the_nvidia_one_beside_another_makers_and_its_screen_is_looked_for(self):
        r = self.check()
        self.assertIn("render card: A Card: named by --card, or taken because it is an NVIDIA card beside another maker's", r.stdout)
        self.assertIn("screen: HDMI-A-1 on the NVIDIA card: a frame is shown by the card that drew it", r.stdout)
        self.assertEqual(self.dry()[1]["VKD3D_FILTER_DEVICE_NAME"], "A Card")
        # the monitor is off or unplugged: only the panel on the other card is connected
        self.drm({"card0": (self.NVIDIA, "nvidia", {"HDMI-A-1": "disconnected"}),
                  "card1": (self.AMD, "amdgpu", {"eDP-1": "connected"})})
        r = self.check()
        self.assertEqual(r.returncode, 0, "a warning")
        self.assertIn("screen: none connected on the NVIDIA card: would warn: no screen is connected on the card that renders", r.stdout)
        self.assertIn("connected outputs: none", self.said(r, "drm card0"))
        warned = self.run_it()
        self.assertEqual(warned.returncode, 0)
        self.assertIn("warning: no screen is connected on the card that renders", warned.stderr)

    def test_which_card_renders_is_not_decided_where_nothing_picks_it(self):
        self.no_nvidia()
        r = self.check()
        self.assertIn("render card: not decided, 2 makers' cards and no NVIDIA one answers nvidia-smi: would warn", r.stdout)
        self.assertIn("left to Vulkan: --card <name> says", r.stdout)
        self.assertIn("warning: which of 2 cards renders is left to Vulkan", self.run_it().stderr)
        r = self.check("--card", "any")
        self.assertIn("render card: --card any, 2 makers' cards: whichever Vulkan lists first renders, as asked", r.stdout)
        self.assertNotIn("left to Vulkan", self.run_it("--card", "any").stderr)
        r = self.check("--card", "Radeon")
        self.assertIn("render card: --card Radeon: its screen cannot be told from /sys", r.stdout)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.run_it("--card", "Radeon").stderr, "")

    def test_a_pc_with_one_card_has_none_to_choose_and_a_pc_without_a_list_of_them_says_so(self):
        self.drm({"card0": (self.NVIDIA, "nvidia", {"DP-1": "connected"})})
        r = self.check()
        self.assertIn("render card: the only maker's card here: there is no choice to make: A Card", r.stdout)
        self.assertNotIn("screen:", r.stdout)
        self.assertEqual(self.run_it().stderr, "")
        self.assertNotIn("VKD3D_FILTER_DEVICE_NAME", self.dry()[1])
        self.drm({})
        self.assertIn("cards: none under", self.check().stdout)

    def test_check_reads_the_screens_of_both_cards_and_says_a_panel_is_one(self):
        self.drm({"card0": (self.NVIDIA, "nvidia", {"HDMI-A-1": "connected", "DP-1": "connected", "DP-2": "disconnected"}),
                  "card1": (self.AMD, "amdgpu", {"eDP-1": "connected"}),
                  "card2": ("0x8086", "i915", {"LVDS-1": "connected", "HDMI-A-2": "disconnected"})})
        r = self.check()
        self.assertIn("connected outputs: DP-1 HDMI-A-1", self.said(r, "drm card0"))
        self.assertIn("Intel, driver i915, connected outputs: LVDS-1 (the PC's own panel)", self.said(r, "drm card2"))
        self.assertIn("screen: DP-1 HDMI-A-1 on the NVIDIA card", r.stdout)
        self.assertIn("3 makers' cards", self.check("--card", "any").stdout)

    # ---- --amd, against LaunchAMD.bat ----

    NVIDIA_ROWS = ["VICTORY_MENU_DLSS", "VICTORY_DLSS_RR", "VICTORY_MENU_FRAMEGEN", "VICTORY_MENU_FG_TYPE", "VICTORY_REFLEX", "VICTORY_RT_HW"]

    def amd_dry(self, *options, **more):
        """What a start with --amd runs: the arguments after the program, the title's path and `play`, without
        what only Linux passes (as the tests of PLAY.cmd leave out the same)."""
        args, env, sets = self.dry("--amd", *options, dlss=None, **more)
        rest = args[3:]
        out = []
        i = 0
        while i < len(rest):
            if rest[i] == "--set" and rest[i + 1].split("=")[0] in LINUX_ONLY:
                i += 2
                continue
            out.append(rest[i])
            i += 1
        return out, env

    def victory_folder(self):
        folder = self.prefix / "pfx/drive_c/users/steamuser/AppData/Local/victory"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_launch_amd_bat_is_still_read_as_it_is_written(self):
        self.assertEqual(bat_fast_list(), fast_list(), "the same fast set as PLAY.cmd's: none of it is NVIDIA specific")
        taken_out, over = bat_findstr_rows()
        self.assertEqual(set(taken_out) - over, {"VICTORY_DISPLAY_WIDE", *self.NVIDIA_ROWS})
        self.assertEqual(len(taken_out), len(set(taken_out)))
        self.assertEqual(over, {"VICTORY_MENU_RES", "VICTORY_MENU_FPS", "VICTORY_MENU_CONSOLE", "VICTORY_HDR", "VICTORY_HDR_WHITE",
                                "VICTORY_RT_NATIVE", "VICTORY_UI_LETTERBOX", "VICTORY_FULLSCREEN"})
        defaults = dict(re.findall(r'^set "(C_[A-Z]+)=([^"]*)"$', BAT[: BAT.index('if exist "%LAST%"')], re.M))
        self.assertEqual({k: defaults[k] for k in BAT_DEFAULTS}, BAT_DEFAULTS)
        self.assertEqual(bat_args({})[:6], ["--res", "1440", "--dlss", "off", "--fps", "1000"])
        # its speed screen: 1 fast, 2 plain, 3 fast with the title's ray tracing emulated; no mode of the RTX cores
        screen = BAT[BAT.index("8/8  Speed settings"):]
        screen = screen[: screen.index(":go")]
        self.assertEqual(re.findall(r'^if "%A%"=="(\d)" set "(C_[A-Z]+=\d)"$', screen, re.M), [("2", "C_FAST=0"), ("3", "C_RT=1")])
        self.assertNotIn("C_RTHW", BAT)
        # the frame generation screen: off or FSR 4
        self.assertEqual(re.findall(r'^if "%A%"=="(\d)" set "C_FG=(\w+)"$', BAT, re.M), [("2", "fsr4")])
        for word in ("ray-reconstruction", "--framegen-ready", "VICTORY_REFLEX", "VICTORY_RT_HW"):
            self.assertFalse([l for l in BAT.splitlines() if word in l and not l.lstrip().startswith("rem") and "findstr" not in l], word)

    # the answers of the .bat's screens, and the options the script is given for the same ones
    AMD_ANSWERS = [
        ({}, []),
        ({"C_RES": "4k"}, ["--res", "4k"]),
        ({"C_RES": "1080to1440", "C_FPS": "60"}, ["--res", "1080to1440", "--fps", "60"]),
        ({"C_RES": "ultrawide", "C_UI": "stretch", "C_WIN": "window"}, ["--res", "ultrawide", "--ui", "stretch", "--window"]),
        ({"C_WIDE": "3840x1440"}, ["--width", "3840"]),
        ({"C_HDR": "1"}, ["--hdr"]),
        ({"C_HDR": "1", "C_HDRW": "400", "C_FPS": "144"}, ["--hdr", "--hdr-white", "400", "--fps", "144"]),
        ({"C_CONSOLE": "s"}, ["--series-s"]),
        ({"C_CONSOLE": "s", "C_HDR": "1", "C_RT": "1"}, ["--series-s", "--hdr", "--speed", "4"]),
        ({"C_FAST": "0"}, ["--speed", "3"]),
        ({"C_RT": "1"}, ["--speed", "4"]),
        ({"C_FG": "off"}, ["--fg", "off"]),
    ]

    def test_amd_passes_what_the_bat_passes_for_the_same_answers(self):
        for answers, options in self.AMD_ANSWERS:
            got, env = self.amd_dry(*options)
            self.assertEqual(got, bat_args(answers), f"{answers} {options}")

    def test_fsr_4_frame_generation_is_passed_where_the_bat_passes_it_and_not_where_it_does_not(self):
        folder = self.victory_folder() / "amd-fidelityfx"
        for answers, options in (({"C_FG": "fsr4"}, ["--fg", "fsr4"]),
                                 ({"C_FG": "fsr4", "C_HDR": "1", "C_RT": "1", "C_RES": "4k"}, ["--fg", "fsr4", "--hdr", "--speed", "4", "--res", "4k"])):
            # no file: the start has none, and says so
            r = self.run_it("--amd", *options, dry=True, dlss=None)
            self.assertEqual(r.returncode, 0, r.stderr)
            got = [v for k, v in (l.split(" ", 1) for l in r.stdout.splitlines()) if k == "arg"][3:]
            self.assertEqual(self.without_linux_only(got), bat_args(answers, files_found=False))
            self.assertNotIn("--fg-type", got)
            self.assertIn("loader and frame generation files are not found", r.stderr)
            # the loader and the generator, not the upscaler: the same
            folder.mkdir(parents=True, exist_ok=True)
            for name in ("amd_fidelityfx_loader_dx12.dll", "amd_fidelityfx_framegeneration_dx12.dll"):
                (folder / name).write_text("placeholder")
            r = self.run_it("--amd", *options, dry=True, dlss=None)
            got = self.without_linux_only([v for k, v in (l.split(" ", 1) for l in r.stdout.splitlines()) if k == "arg"][3:])
            self.assertEqual(got, bat_args(answers, files_found=False))
            self.assertIn("amd_fidelityfx_upscaler_dx12.dll is missing", r.stderr)
            # all three
            (folder / "amd_fidelityfx_upscaler_dx12.dll").write_text("placeholder")
            r = self.run_it("--amd", *options, dry=True, dlss=None)
            got = self.without_linux_only([v for k, v in (l.split(" ", 1) for l in r.stdout.splitlines()) if k == "arg"][3:])
            self.assertEqual(got, bat_args(answers, files_found=True))
            self.assertIn("--fg-type", got)
            self.assertEqual(got[got.index("--fg-type"):got.index("--fg-type") + 4], ["--fg-type", "fsr4", "--framegen", "2"])
            self.assertEqual(r.stderr.count("warning"), 0, r.stderr)
            for name in folder.iterdir():
                name.unlink()

    def without_linux_only(self, rest):
        out, i = [], 0
        while i < len(rest):
            if rest[i] == "--set" and rest[i + 1].split("=")[0] in LINUX_ONLY:
                i += 2
                continue
            out.append(rest[i])
            i += 1
        return out

    def test_fsr_4_files_are_looked_for_where_victory_exe_looks(self):
        files = ("amd_fidelityfx_loader_dx12.dll", "amd_fidelityfx_framegeneration_dx12.dll", "amd_fidelityfx_upscaler_dx12.dll")
        for place in (self.victory.parent / "fidelityfx", self.victory.parent / "amd-sdk/FidelityFX/bin", self.victory.parent):
            place.mkdir(parents=True, exist_ok=True)
            for name in files:
                (place / name).write_text("placeholder")
            r = self.run_it("--amd", "--fg", "fsr4", dry=True, dlss=None)
            self.assertIn("--fg-type", r.stdout, place)
            self.assertEqual(r.stderr, "", place)
            for name in files:
                (place / name).unlink()
        # a folder that holds the upscaler and not the other two is none
        (self.victory.parent / files[2]).write_text("placeholder")
        self.assertNotIn("--fg-type", self.run_it("--amd", "--fg", "fsr4", dry=True, dlss=None).stdout)
        # a --set of the folder's own is passed on and not looked into (victory.exe looks, and says)
        r = self.run_it("--amd", "--fg", "fsr4", "--set", "VICTORY_FIDELITYFX_DIR=Z:\\somewhere", dry=True, dlss=None)
        self.assertIn("--fg-type", r.stdout)
        self.assertEqual(r.stderr, "")

    def test_a_start_with_amd_differs_from_one_without_it_by_reflex_and_the_unlockers_two_empty_rows_only(self):
        """With DLSS off, which is what --amd always does, the rest of a start is as it was."""
        without = self.without_linux_only(self.dry(dlss="off")[0][3:])
        amd = self.amd_dry()[0]
        pairs = lambda a: [(a[i], a[i + 1]) for i in range(len(a)) if a[i] == "--set"]
        self.assertEqual(without[:6], amd[:6])
        self.assertEqual([p for p in pairs(amd) if p[1] not in ("VICTORY_MFG_UNLOCKER=", "VICTORY_FORCE_MFG_RTX40=")],
                         [p for p in pairs(without) if p[1] != "VICTORY_REFLEX=boost"])

    # ---- the saved rows ----

    # what F1 saved, as a person's file can look: its rows, other rows, a comment, a row with blanks and lower
    # case that victory.exe reads (or ignores) and the .bat's findstr takes (or not), two lines that only begin
    # with a name of the list, a line of CRLF and one with no equals sign, and no newline after the last
    SETTINGS = (b"# kept by F1, and by hand\n"
                b"VICTORY_MENU_DLSS=quality\n"
                b"VICTORY_MENU_RES=4k\n"
                b"VICTORY_HDR=1\n"
                b"VICTORY_DLSS_RR=0\n"
                b"VICTORY_SHADOW_LIFT=3\r\n"
                b"  victory_reflex = boost\n"
                b"VICTORY_MENU_FRAMEGEN=3\n"
                b"VICTORY_MENU_DLSS_X=1\n"
                b"VICTORY_REFLEXX=1\n"
                b"VICTORY_MENU_FG_TYPE=fsr\n"
                b"just a line\n"
                b"VICTORY_RT_HW=bound\r\n"
                b"VICTORY_MFG_UNLOCKER=1\n"
                b"VICTORY_MENU_FPS=60\n"
                b"VICTORY_REFLEX=on")
    SETTINGS_KEPT = (b"# kept by F1, and by hand\n"
                     b"VICTORY_MENU_RES=4k\n"
                     b"VICTORY_HDR=1\n"
                     b"VICTORY_SHADOW_LIFT=3\r\n"
                     b"VICTORY_MENU_DLSS_X=1\n"
                     b"VICTORY_REFLEXX=1\n"
                     b"just a line\n"
                     b"VICTORY_MFG_UNLOCKER=1\n"
                     b"VICTORY_MENU_FPS=60\n")

    def settings_file(self, content=None):
        f = self.victory_folder() / "victory-settings.txt"
        if content is not None:
            f.write_bytes(content)
        return f

    def test_amd_takes_the_nvidia_rows_out_of_the_file_the_layer_reads_and_nothing_else(self):
        f = self.settings_file(self.SETTINGS)
        r = self.run_it("--amd", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(f.read_bytes(), self.SETTINGS_KEPT)
        self.assertIn("took NVIDIA's rows out of what F1 saved", r.stdout)
        for name in self.NVIDIA_ROWS:
            self.assertIn(name, r.stdout)
        self.assertEqual(sorted(p.name for p in f.parent.iterdir() if p.name != "logs"), ["victory-settings.txt"], "no temporary file is left")
        self.assertIn("settings rows taken out: " + " ".join(["VICTORY_MENU_DLSS", "VICTORY_DLSS_RR", "victory_reflex", "VICTORY_MENU_FRAMEGEN",
                                                                "VICTORY_MENU_FG_TYPE", "VICTORY_RT_HW", "VICTORY_REFLEX"]),
                      next(self.logs().glob("run-record-*.txt")).read_text())

    def test_the_rows_that_go_are_the_bats_and_a_python_reading_of_the_file_agrees(self):
        taken_out, over = bat_findstr_rows()
        nvidia = set(taken_out) - over - {"VICTORY_DISPLAY_WIDE"}
        expected = b"".join(l for l in self.SETTINGS.splitlines(keepends=True)
                            if not (b"=" in l and l.split(b"=")[0].strip().upper().decode() in nvidia))
        self.assertEqual(expected.rstrip(b"\n") + b"\n", self.SETTINGS_KEPT.rstrip(b"\n") + b"\n")
        self.assertEqual(nvidia, set(self.NVIDIA_ROWS))

    def test_the_rows_the_bat_takes_over_for_its_own_choices_stay_where_they_are(self):
        rows = b"".join(f"{n}=1\n".encode() for n in sorted(bat_findstr_rows()[1] | {"VICTORY_DISPLAY_WIDE"}))
        f = self.settings_file(rows)
        self.assertEqual(self.run_it("--amd", dlss=None).returncode, 0)
        self.assertEqual(f.read_bytes(), rows, "F1's saved rows go over the options here, as without --amd")

    def test_a_last_row_without_a_newline_goes_and_the_line_before_it_keeps_its_own(self):
        f = self.settings_file(b"VICTORY_HDR=1\nVICTORY_REFLEX=on")
        self.run_it("--amd", dlss=None)
        self.assertEqual(f.read_bytes(), b"VICTORY_HDR=1\n")
        f.write_bytes(b"VICTORY_REFLEX=on\n")
        self.run_it("--amd", dlss=None)
        self.assertEqual(f.read_bytes(), b"")
        f.write_bytes(b"VICTORY_REFLEX=on\nVICTORY_HDR=1")
        self.run_it("--amd", dlss=None)
        self.assertEqual(f.read_bytes(), b"VICTORY_HDR=1", "a kept last line has no newline added")
        f.write_bytes(b"VICTORY_HDR=1")
        os.utime(f, ns=(1_000_000_000, 1_000_000_000))
        self.run_it("--amd", dlss=None)
        self.assertEqual((f.read_bytes(), f.stat().st_mtime_ns), (b"VICTORY_HDR=1", 1_000_000_000), "a file with no row of theirs is not written")

    def test_a_file_that_is_not_there_is_not_made(self):
        r = self.run_it("--amd", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.victory_folder() / "victory-settings.txt").exists())
        self.assertFalse(list(self.victory_folder().glob("*.tmp")))
        self.assertNotIn("took NVIDIA's rows out", r.stdout)

    def test_a_dry_run_says_what_would_go_and_changes_nothing(self):
        r = self.run_it("--amd", dry=True, dlss=None)
        self.assertIn("victory-settings.txt: not there, nothing is made", r.stdout)
        self.assertFalse(self.victory_folder().joinpath("victory-settings.txt").exists())
        f = self.settings_file(self.SETTINGS)
        os.utime(f, ns=(1_000_000_000, 1_000_000_000))
        before = sorted((p.relative_to(self.tmp.name), p.lstat().st_mtime_ns) for p in Path(self.tmp.name).rglob("*") if self.fake not in p.parents)
        r = self.run_it("--amd", dry=True, dlss=None)
        after = sorted((p.relative_to(self.tmp.name), p.lstat().st_mtime_ns) for p in Path(self.tmp.name).rglob("*") if self.fake not in p.parents)
        self.assertEqual((f.read_bytes(), after), (self.SETTINGS, before))
        self.assertIn("would take out the rows VICTORY_MENU_DLSS VICTORY_DLSS_RR victory_reflex VICTORY_MENU_FRAMEGEN VICTORY_MENU_FG_TYPE "
                      "VICTORY_RT_HW VICTORY_REFLEX", r.stdout)
        f.write_bytes(b"VICTORY_HDR=1\n")
        self.assertIn("has no row of NVIDIA's features, left as it is", self.run_it("--amd", dry=True, dlss=None).stdout)

    def test_without_amd_the_file_is_left_as_it_is_and_a_tool_does_not_touch_it(self):
        f = self.settings_file(self.SETTINGS)
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual(f.read_bytes(), self.SETTINGS)
        r = subprocess.run(self.command("--amd", "--tool", "config", dry=False, dlss=None), env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(f.read_bytes(), self.SETTINGS)
        self.assertEqual(self.run_it("--amd", "--precompile", dlss=None).returncode, 0)
        self.assertEqual(f.read_bytes(), self.SETTINGS_KEPT, "a precompile reads the same file: PLAY.cmd takes the rows out before it too")

    def test_a_file_with_a_nul_byte_is_refused_and_left_alone(self):
        f = self.settings_file(b"VICTORY_REFLEX=on\n\0VICTORY_HDR=1\n")
        r = self.run_it("--amd", dlss=None)
        self.assertEqual(r.returncode, 2)
        self.assertIn("holds a NUL byte", r.stderr)
        self.assertEqual(f.read_bytes(), b"VICTORY_REFLEX=on\n\0VICTORY_HDR=1\n")
        self.assertFalse((self.fake / "args").exists())

    # ---- the card ----

    def nvidia_spy(self, driver="550.54.14"):
        """An nvidia-smi that notes it was asked, and answers with a driver older than Reflex's."""
        self.tool("nvidia-smi", f'#!/usr/bin/env bash\necho "$*" >> "$FAKE/nvidia-smi-calls"\ncase $1 in *=name) echo "A Card";; '
                  f'*=memory.total) echo 8151;; *=memory.used) echo 194;; *) echo {driver};; esac\n')

    def test_the_laptop_with_both_renders_on_the_amd_card_and_nvidia_is_not_asked(self):
        self.nvidia_spy()
        r = self.check("--amd")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("render card: AMD: taken because --amd is for a card without NVIDIA's features and this is the only AMD or Intel card",
                      self.said(r, "render card"))
        self.assertIn("screen: eDP-1 (the PC's own panel) on the AMD card: a frame is shown by the card that drew it", r.stdout)
        self.assertIn("this PC is judged as an AMD or Intel one", self.said(r, "mode"))
        self.assertIn("not looked at", self.said(r, "NVIDIA driver"))
        self.assertNotIn("A Card", r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("0 would refuse a start, 0 would warn"), r.stdout)
        _, env = self.amd_dry()
        self.assertEqual((env["VKD3D_FILTER_DEVICE_NAME"], env["DXVK_FILTER_DEVICE_NAME"]), ("AMD", "AMD"))
        r = self.run_it("--amd", dry=True, dlss=None)
        self.assertIn("--amd: the card that renders is the AMD one", r.stdout)
        r = self.run_it("--amd", dlss=None)
        self.assertEqual((r.returncode, r.stderr), (0, ""), "the driver is older than 615 and no word of it, no DLSS file asked for")
        self.assertIn("--amd: the card that renders is the AMD one", r.stdout)
        self.assertEqual(self.calls("nvidia-smi-calls"), [], "nvidia-smi is never run")
        self.assertIn("card --amd: nvidia-smi is not asked, the card asked for is AMD", next(self.logs().glob("run-record-*.txt")).read_text())
        # the same laptop without --amd: NVIDIA's, as before
        self.assertEqual(self.dry()[1]["VKD3D_FILTER_DEVICE_NAME"], "A Card")

    def test_a_pc_with_one_amd_card_and_no_nvidia_one_has_nothing_to_choose_and_nothing_to_warn_of(self):
        self.no_nvidia()
        self.drm({"card0": (self.AMD, "amdgpu", {"DP-1": "connected"})})
        r = self.check("--amd")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("render card: the only maker's card here: there is no choice to make", r.stdout)
        self.assertIn("not looked at", self.said(r, "NVIDIA driver"))
        self.assertTrue(r.stdout.rstrip().endswith("0 would refuse a start, 0 would warn"), r.stdout)
        r = self.run_it("--amd", dlss=None)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.count("play-proton: --amd"), 0)
        self.assertNotIn("VKD3D_FILTER_DEVICE_NAME", self.amd_dry()[1])
        self.assertNotIn("--ray-reconstruction", (self.fake / "args").read_text())

    def test_a_pc_with_an_intel_card_and_an_nvidia_one_renders_on_the_intel_one(self):
        self.nvidia_spy()
        self.drm({"card0": (self.NVIDIA, "nvidia", {"DP-1": "disconnected"}), "card1": ("0x8086", "xe", {"DP-2": "connected"})})
        r = self.check("--amd")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("render card: Intel: taken because", r.stdout)
        self.assertIn("screen: DP-2 on the Intel card", r.stdout)
        self.assertEqual(self.amd_dry()[1]["VKD3D_FILTER_DEVICE_NAME"], "Intel")
        self.assertEqual(self.calls("nvidia-smi-calls"), [])
        self.drm({"card0": ("0x8086", "xe", {"DP-2": "connected"})})
        r = self.check("--amd")
        self.assertIn("render card: the only maker's card here", r.stdout)
        self.assertEqual(r.returncode, 0)

    def test_the_screen_on_the_other_card_is_a_warning_with_amd_too(self):
        self.drm({"card0": (self.NVIDIA, "nvidia", {"HDMI-A-1": "connected"}), "card1": (self.AMD, "amdgpu", {"eDP-1": "disconnected"})})
        r = self.check("--amd")
        self.assertEqual(r.returncode, 0)
        self.assertIn("screen: none connected on the AMD card: would warn: no screen is connected on the card that renders", r.stdout)
        self.assertIn("warning: no screen is connected on the card that renders", self.run_it("--amd", dlss=None).stderr)

    def test_more_than_one_amd_or_intel_card_is_not_decided_and_a_card_asked_for_is_used(self):
        for cards in ({"card0": (self.AMD, "amdgpu", {"eDP-1": "connected"}), "card1": (self.AMD, "amdgpu", {"DP-1": "connected"}),
                       "card2": (self.NVIDIA, "nvidia", {})},
                      {"card0": (self.AMD, "amdgpu", {"DP-1": "connected"}), "card1": ("0x8086", "i915", {"eDP-1": "connected"})}):
            self.drm(cards)
            r = self.check("--amd")
            self.assertEqual(r.returncode, 0)
            self.assertIn("render card: not decided, 2 AMD and Intel cards: would warn: which of them renders is left to Vulkan: --card <name> says",
                          r.stdout)
            self.assertIn("warning: which of them renders is left to Vulkan", self.run_it("--amd", dlss=None).stderr)
            self.assertNotIn("VKD3D_FILTER_DEVICE_NAME", self.amd_dry()[1])
            self.assertEqual(self.amd_dry("--card", "Radeon 880M")[1]["VKD3D_FILTER_DEVICE_NAME"], "Radeon 880M")
            self.assertEqual(self.run_it("--amd", "--card", "Radeon 880M", dlss=None).stderr, "")
        self.assertIn("render card: --card any, 2 makers' cards: whichever Vulkan lists first renders, as asked", self.check("--amd", "--card", "any").stdout)

    def test_an_nvidia_only_pc_with_amd_is_warned_and_one_without_a_list_is_not_judged(self):
        self.drm({"card0": (self.NVIDIA, "nvidia", {"DP-1": "connected"})})
        r = self.check("--amd")
        self.assertIn("render card: no AMD or Intel card is listed, 1 makers' cards: would warn: --amd is for an AMD or Intel card", r.stdout)
        self.assertEqual(r.returncode, 0)
        self.drm({"card0": (self.NVIDIA, "nvidia", {}), "card1": (self.AMD, "amdgpu", {})})
        self.drm({})
        r = self.check("--amd")
        self.assertIn("cards: none under", r.stdout)
        self.assertEqual(r.returncode, 0)

    def test_check_with_amd_notes_the_stop_signs_it_cannot_see_and_without_it_says_nothing_of_it(self):
        self.assertIn("an AMD or Intel card's own faults are not looked for yet", self.check("--amd").stdout)
        self.assertNotIn("mode:", self.check().stdout)
        self.assertNotIn("stop signs:", self.check().stdout)

    # ---- what --amd refuses ----

    def test_what_asks_for_nvidia_is_refused_with_amd_and_says_why(self):
        for options, words in ((("--dlss", "quality"), "--amd has no DLSS"), (("--dlss", "dlaa"), "--amd has no DLSS"),
                               (("--fg", "ready"), "--amd has no NVIDIA frame generation"), (("--fg", "none"), "--amd has no NVIDIA frame generation"),
                               (("--fg", "2"), "--amd has no NVIDIA frame generation"), (("--fg", "6"), "--amd has no NVIDIA frame generation"),
                               (("--reflex", "boost"), "--amd has no Reflex"), (("--reflex", "on"), "--amd has no Reflex"),
                               (("--speed", "2"), "--amd has no ray tracing on the RTX cores"), (("--speed", "5"), "--amd has no ray tracing"),
                               (("--speed", "6"), "--amd has no ray tracing"), (("--speed", "7"), "--amd has no ray tracing"),
                               (("--speed", "8"), "--amd has no ray tracing"),
                               (("--fg", "fsr4", "--series-s"), "for the Series X profile"),
                               (("--fg", "7"), "--fg is one of: ready none 2 3 4 5 6 off fsr4")):
            for dry in (True, False):
                r = self.run_it("--amd", *options, dry=dry, dlss=None)
                self.assertEqual(r.returncode, 2, f"{options} {dry}: {r.stdout}{r.stderr}")
                self.assertIn(words, r.stderr)
                self.assertFalse((self.fake / "args").exists(), options)
            self.assertEqual(self.check("--amd", *options).returncode, 2, f"{options}: refused in --check too")
        self.assertFalse(self.prefix.exists())

    def test_what_asks_for_what_amd_does_is_not_refused_and_fsr_4_is_for_it_alone(self):
        for options in (("--dlss", "off"), ("--reflex", "off"), ("--no-rr",), ("--fg", "off"), ("--speed", "1"), ("--speed", "3"), ("--speed", "4"),
                        ("--fg", "fsr4")):
            r = self.run_it("--amd", *options, dry=True, dlss=None)
            self.assertEqual(r.returncode, 0, f"{options}: {r.stderr}")
        for fg in ("fsr4", "off"):
            r = self.run_it("--fg", fg, dry=True)
            self.assertEqual(r.returncode, 2)
            self.assertIn(f"--fg {fg} is the AMD and Intel mode's: it goes with --amd", r.stderr)
        self.assertEqual(self.amd_dry("--dlss", "off", "--reflex", "off", "--no-rr", "--fg", "off")[0], self.amd_dry()[0])

    # ---- --fetch: what this start needs and lacks, through the fetch scripts ----
    # These run the real scripts/get-*.sh, as copies in a folder of the test's own beside a copy of the launcher
    # (the launcher finds them by its own place), not stand-ins: a stand-in would hold the launcher to the
    # calls it was told to expect, and the real ones hold it to the arguments they take and the folders
    # they put files in, which is where a wiring goes wrong. The two scripts that pin SHA-256 values are
    # copies in which each is the hash of bytes the test makes up (as test_fetch_scripts.py does), and a
    # line at the top of every copy writes down that it was called and with what. One folder stands for
    # every maker's server (VICTORY_FETCH_MIRROR), holding the three archives' files by the names the scripts
    # ask for. A stand-in curl is first in the PATH: it runs the real one for an address in that folder and
    # fails with status 99 for any other, so a --fetch that reached for a maker's server fails the test.

    DLSS_TAG = "v2.14.16"
    BASE = ["sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "sl.dlss_g.dll", "sl.reflex.dll", "sl.pcl.dll",
            "nvngx_dlss.dll", "nvngx_dlssg.dll"]
    RR = ["sl.dlss_d.dll", "nvngx_dlssd.dll"]
    LOADER, FRAMEGEN, UPSCALER = ("amd_fidelityfx_loader_dx12.dll", "amd_fidelityfx_framegeneration_dx12.dll",
                                  "amd_fidelityfx_upscaler_dx12.dll")

    def fetch_setup(self):
        root = Path(self.tmp.name).resolve()
        scripts = root / "launcher" / "scripts"
        scripts.mkdir(parents=True)
        self.mirror = root / "mirror"
        self.mirror.mkdir()
        self.fetch_script = scripts / "play-proton.sh"
        shutil.copy(SCRIPT, self.fetch_script)

        def copy(name, swaps):
            text = (REPO / "scripts" / name).read_text()
            for old, new in swaps.items():
                self.assertEqual(text.count(old), 1, f"{old} is not pinned exactly once in {name}")
                text = text.replace(old, new)
            first, rest = text.split("\n", 1)
            (scripts / name).write_text(first + "\nprintf '%s\\n' \"$(basename \"$0\") $*\" >> \"$FAKE/fetch-calls\"\n" + rest)
            (scripts / name).chmod(0o755)

        copy("get-nvidia-dlss.sh", {})
        top = f"streamline-sdk-{self.DLSS_TAG}"
        members = [(f"{top}/license.txt", b"Streamline licence, made by the test\n")]
        members += [(f"{top}/bin/x64/{n}", f"release {n}".encode()) for n in self.BASE + self.RR]
        members.append((f"{top}/bin/x64/DLSS.license.txt", b"DLSS licence, made by the test\n"))
        with zipfile.ZipFile(self.mirror / f"streamline-sdk-{self.DLSS_TAG}.zip", "w") as z:
            for name, data in members:
                z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
        # AMD: two files by their names, flat, and the licence
        self.amd_bytes = {self.LOADER: b"loader bytes made by the test", self.FRAMEGEN: b"frame generation bytes made by the test"}
        pinned = dict(re.findall(r"\[(amd_\w+\.dll)\]=([0-9a-f]{64})", (REPO / "scripts/get-amd-fsr.sh").read_text()))
        copy("get-amd-fsr.sh", {pinned[n]: hashlib.sha256(b).hexdigest() for n, b in self.amd_bytes.items()})
        for n, b in self.amd_bytes.items():
            (self.mirror / n).write_bytes(b)
        (self.mirror / "license.md").write_bytes(b"AMD's licence, made by the test\n")
        # Microsoft: the package, with the two DLLs
        self.dxc_bytes = {"dxcompiler.dll": b"compiler bytes made by the test", "dxil.dll": b"signer bytes made by the test"}
        text = (REPO / "scripts/get-dxc.sh").read_text()
        old = dict(re.findall(r"\[(dx\w+\.dll)\]=([0-9a-f]{64})", text))
        package = re.search(r"^package=([0-9a-f]{64})", text, re.M).group(1)
        version = re.search(r"^version=(\S+)", text, re.M).group(1)
        self.nupkg = self.mirror / f"microsoft.direct3d.dxc.{version}.nupkg"
        with zipfile.ZipFile(self.nupkg, "w") as z:
            for name, data in (("build/native/bin/x64/dxcompiler.dll", self.dxc_bytes["dxcompiler.dll"]),
                               ("build/native/bin/x64/dxil.dll", self.dxc_bytes["dxil.dll"]),
                               ("LICENSE-MS.txt", b"Microsoft's licence, made by the test\n")):
                z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
        copy("get-dxc.sh", {old["dxcompiler.dll"]: hashlib.sha256(self.dxc_bytes["dxcompiler.dll"]).hexdigest(),
                            old["dxil.dll"]: hashlib.sha256(self.dxc_bytes["dxil.dll"]).hexdigest(),
                            package: hashlib.sha256(self.nupkg.read_bytes()).hexdigest()})
        self.tool("curl", FETCH_CURL)
        self.curl_log = self.fake / "curl-log"
        self.cache_dxc = Path(self.tmp.name) / ".cache/victory-proton/dxc"

    def fetch_run(self, *options, dlss="quality", dry=False, mirror=True, **more):
        """A start through the launcher's copy. `mirror`: VICTORY_FETCH_MIRROR is in the shell, as a person sets it."""
        extra = dict(FETCH_ROOT=str(self.mirror), FETCH_LOG=str(self.curl_log), REAL_CURL=shutil.which("curl"))
        if mirror:
            extra["VICTORY_FETCH_MIRROR"] = str(self.mirror)
        extra.update(more)
        cmd = self.command(*options, dry=dry, dlss=dlss)
        cmd[0] = str(self.fetch_script)
        return subprocess.run(cmd, env=self.environment(**extra), capture_output=True, text=True, timeout=120)

    def fetch_calls(self):
        return self.calls("fetch-calls")

    def asked_of_curl(self):
        return self.calls("curl-log")

    def no_address_outside(self):
        for url in self.asked_of_curl():
            self.assertTrue(url.startswith(f"file://{self.mirror}/"), f"curl was asked for {url}")

    def put_files(self, folder, names):
        folder.mkdir(parents=True, exist_ok=True)
        for n in names:
            (folder / n).write_text("placeholder")

    def dlss_folder(self):
        return self.victory_folder() / "nvidia-sdk/Streamline/bin/x64"

    def no_dxc_beside_victory(self):
        (self.victory.parent / "dxcompiler.dll").unlink()

    def started(self):
        return (self.fake / "args").exists()

    def test_fetch_with_nothing_missing_calls_no_script_and_says_what_it_found(self):
        self.fetch_setup()
        self.put_files(self.dlss_folder(), self.BASE + self.RR)
        r = self.fetch_run("--fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertEqual(self.asked_of_curl(), [])
        self.assertIn(f"--fetch: NVIDIA's DLSS files and Ray Reconstruction's two are in the prefix already: {self.dlss_folder()}", r.stdout)
        self.assertIn("--fetch: DXC is beside victory.exe already, and is used as it is", r.stdout)
        self.assertNotIn("warning", r.stderr)
        self.assertTrue(self.started())
        self.assertFalse(self.cache_dxc.exists())

    def test_fetch_gets_nvidias_files_where_dlss_is_on_and_they_are_missing(self):
        self.fetch_setup()
        pfx = self.prefix / "pfx"
        r = self.fetch_run("--fetch", "--no-rr")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [f"get-nvidia-dlss.sh {pfx}"], "no Ray Reconstruction where it is off")
        self.assertEqual(sorted(p.name for p in self.dlss_folder().glob("*.dll")), sorted(self.BASE))
        self.assertEqual(self.asked_of_curl(), [f"file://{self.mirror}/streamline-sdk-{self.DLSS_TAG}.zip"])
        self.assertIn("NVIDIA Streamline", r.stdout, "what a script says reaches the user")
        self.assertIn("Licences:", r.stdout)
        self.assertIn("--no-ray-reconstruction", (self.fake / "args").read_text())
        self.no_address_outside()

    def test_fetch_gets_ray_reconstructions_two_with_nvidias_where_it_is_on(self):
        self.fetch_setup()
        pfx = self.prefix / "pfx"
        r = self.fetch_run("--fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [f"get-nvidia-dlss.sh --ray-reconstruction {pfx}"])
        self.assertEqual(sorted(p.name for p in self.dlss_folder().glob("*.dll")), sorted(self.BASE + self.RR))
        args = (self.fake / "args").read_text().splitlines()
        self.assertIn("--ray-reconstruction", args)
        self.assertNotIn("--no-ray-reconstruction", args)
        self.assertNotIn("Super Resolution runs in its place", r.stderr)
        self.assertEqual(len(self.asked_of_curl()), 1, "one download, not two")
        self.no_address_outside()

    def test_fetch_gets_ray_reconstruction_alone_where_the_rest_is_there_and_none_of_it_where_it_is_there(self):
        self.fetch_setup()
        pfx = self.prefix / "pfx"
        self.put_files(self.dlss_folder(), self.BASE)
        r = self.fetch_run("--fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [f"get-nvidia-dlss.sh --ray-reconstruction {pfx}"])
        self.assertTrue((self.dlss_folder() / "nvngx_dlssd.dll").is_file())
        # one of the two is none: both are looked for, as victory.exe does
        (self.dlss_folder() / "sl.dlss_d.dll").unlink()
        self.assertEqual(self.fetch_run("--fetch").returncode, 0)
        self.assertEqual(len(self.fetch_calls()), 2)
        self.assertTrue((self.dlss_folder() / "sl.dlss_d.dll").is_file())
        # and with --no-rr, Ray Reconstruction's files are nobody's concern
        (self.dlss_folder() / "sl.dlss_d.dll").unlink()
        self.assertEqual(self.fetch_run("--fetch", "--no-rr").returncode, 0)
        self.assertEqual(len(self.fetch_calls()), 2)

    def test_fetch_puts_dxc_in_the_launchers_cache_and_never_in_the_titles_folder(self):
        self.fetch_setup()
        beside = self.game.parent / "victory.exe"
        beside.write_text("placeholder")
        self.victory = beside
        (self.game.parent / "data").mkdir()
        (self.game.parent / "data" / "a.bin").write_bytes(b"\0\1\2")

        def snapshot():
            return sorted((str(p.relative_to(self.game.parent)), p.read_bytes() if p.is_file() else None, p.stat().st_mtime_ns)
                          for p in self.game.parent.rglob("*"))
        before = snapshot()
        self.assertIn("victory.exe", [n for n, _, _ in before])
        r = self.fetch_run("--fetch", dlss="off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(snapshot(), before, "the title's folder is as it was, byte for byte and in every time")
        self.assertEqual(self.fetch_calls(), [f"get-dxc.sh {self.cache_dxc}"])
        for n, b in self.dxc_bytes.items():
            self.assertEqual((self.cache_dxc / n).read_bytes(), b)
        win = "Z:" + str(self.cache_dxc).replace("/", "\\")
        self.assertIn(f"VICTORY_DXC={win}", (self.fake / "args").read_text().splitlines())
        self.assertIn("Microsoft's DirectX Shader Compiler", r.stdout)
        # the next start, with no --fetch, finds it the way --dxc's folder is found, and says no warning
        (self.fake / "args").unlink()
        r = self.fetch_run(dlss="off", mirror=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.fetch_calls()), 1)
        self.assertIn(f"VICTORY_DXC={win}", (self.fake / "args").read_text().splitlines())
        self.assertNotIn("DXC is not beside victory.exe", r.stderr)
        # and with --fetch again it is found, and no script is called
        self.assertEqual(self.fetch_run("--fetch", dlss="off").returncode, 0)
        self.assertEqual(len(self.fetch_calls()), 1)
        self.no_address_outside()

    def test_fetch_leaves_dxc_alone_where_it_is_beside_victory_exe_or_named(self):
        self.fetch_setup()
        # beside victory.exe: used as it is (victory.exe finds it itself, so no VICTORY_DXC)
        r = self.fetch_run("--fetch", dlss="off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertFalse([a for a in (self.fake / "args").read_text().splitlines() if a.startswith("VICTORY_DXC=")])
        self.no_dxc_beside_victory()
        # --dxc wins: nothing is fetched, and the folder it names is the one used
        named = Path(self.tmp.name) / "named"
        self.put_files(named, ["dxcompiler.dll", "dxil.dll"])
        r = self.fetch_run("--fetch", "--dxc", str(named), dlss="off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertIn("VICTORY_DXC=Z:" + str(named).replace("/", "\\"), (self.fake / "args").read_text().splitlines())
        self.assertIn("--dxc names DXC's folder: nothing of Microsoft's is fetched", r.stdout)
        # a --dxc folder without the two is refused as it is without --fetch, and nothing is fetched to fill it
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        r = self.fetch_run("--fetch", "--dxc", str(empty), dlss="off")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no dxcompiler.dll and dxil.dll in the folder --dxc names", r.stderr)
        # a --set of the folder is passed on and not looked into
        r = self.fetch_run("--fetch", "--set", "VICTORY_DXC=Z:\\elsewhere", dlss="off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertFalse(self.cache_dxc.exists())

    def test_fetch_with_amd_gets_the_two_files_and_says_the_third_is_to_be_put_by_hand(self):
        self.fetch_setup()
        pfx = self.prefix / "pfx"
        folder = self.victory_folder() / "amd-fidelityfx"
        r = self.fetch_run("--amd", "--fg", "fsr4", "--fetch", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [f"get-amd-fsr.sh {pfx}"], "no DLSS, no DXC (beside victory.exe), only AMD's")
        for n, b in self.amd_bytes.items():
            self.assertEqual((folder / n).read_bytes(), b)
        self.assertIn(f"{self.UPSCALER} is not in {folder}", r.stderr)
        self.assertIn("put it in that folder by hand", r.stderr)
        self.assertIn("AMD's licence", r.stdout)
        self.assertNotIn("--fg-type", (self.fake / "args").read_text())
        self.assertTrue(self.started(), "the start goes on without the frame generation")
        # put by hand, the next start finds the three, calls nothing and has it
        (folder / self.UPSCALER).write_text("placeholder")
        (self.fake / "args").unlink()
        r = self.fetch_run("--amd", "--fg", "fsr4", "--fetch", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.fetch_calls()), 1)
        self.assertIn(f"AMD's three files are there already: {folder}", r.stdout)
        self.assertIn("--fg-type", (self.fake / "args").read_text())
        self.assertNotIn("warning", r.stderr)
        self.no_address_outside()

    def test_fetch_with_amd_and_the_upscaler_already_in_the_folder_ends_with_the_frame_generation_on(self):
        self.fetch_setup()
        folder = self.victory_folder() / "amd-fidelityfx"
        self.put_files(folder, [self.UPSCALER])
        r = self.fetch_run("--amd", "--fg", "fsr4", "--fetch", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.fetch_calls()), 1)
        self.assertNotIn("by hand", r.stderr)
        self.assertEqual(r.stderr.count("warning"), 0)
        self.assertIn("--fg-type", (self.fake / "args").read_text())

    def test_fetch_with_amd_and_no_fsr_4_gets_nothing_of_nvidias_or_amds(self):
        self.fetch_setup()
        r = self.fetch_run("--amd", "--fetch", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertTrue(self.started())
        self.no_dxc_beside_victory()
        r = self.fetch_run("--amd", "--fetch", dlss=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fetch_calls(), [f"get-dxc.sh {self.cache_dxc}"])

    def test_fetch_gets_all_that_a_start_lacks_in_one_start_and_nothing_twice(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        r = self.fetch_run("--fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c.split(" ")[0] for c in self.fetch_calls()], ["get-nvidia-dlss.sh", "get-dxc.sh"])
        self.assertEqual(len(self.asked_of_curl()), 2)
        (self.fake / "args").unlink()
        self.assertEqual(self.fetch_run("--fetch").returncode, 0)
        self.assertEqual(len(self.fetch_calls()), 2, "all there now: no script is called")
        self.assertEqual(len(self.asked_of_curl()), 2)
        self.no_address_outside()

    def test_a_fetch_script_that_fails_stops_the_start_with_its_status(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        self.nupkg.write_bytes(b"not the package the script was told of")
        r = self.fetch_run("--fetch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("get-dxc.sh ended with status 1", r.stderr)
        self.assertIn("the start is stopped", r.stderr)
        self.assertIn("not the one this build was tested with", r.stderr, "what the script said is there")
        self.assertFalse(self.started())
        self.assertFalse(self.cache_dxc.exists(), "nothing half fetched is left")
        self.assertTrue((self.dlss_folder() / "sl.interposer.dll").is_file(), "what an earlier script got whole stays")
        self.assertFalse(list(self.logs().glob("run-record-*")), "nothing was started")
        # a download that fails in curl: that status is the script's, and the launcher's
        self.nupkg.unlink()
        r = self.fetch_run("--fetch")
        self.assertNotIn(r.returncode, (0, 2), r.stderr)
        self.assertIn(f"get-dxc.sh ended with status {r.returncode}", r.stderr)
        self.assertFalse(self.started())

    def test_a_fetch_script_that_says_it_is_done_and_leaves_no_file_stops_the_start(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        (self.fetch_script.parent / "get-dxc.sh").write_text("#!/usr/bin/env bash\necho 'done, it says'\n")
        r = self.fetch_run("--fetch", dlss="off")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(f"DXC was fetched and dxcompiler.dll is not in {self.cache_dxc}: the start is stopped", r.stderr)
        self.assertFalse(self.started())

    def test_a_fetch_that_would_reach_a_makers_server_cannot_in_a_test(self):
        self.fetch_setup()
        for options, script, dlss in ((("--fetch",), "get-nvidia-dlss.sh", "quality"), (("--amd", "--fg", "fsr4", "--fetch"), "get-amd-fsr.sh", None)):
            r = self.fetch_run(*options, dlss=dlss, mirror=False)
            self.assertEqual(r.returncode, 99, r.stdout + r.stderr)
            self.assertIn(f"{script} ended with status 99", r.stderr)
            self.assertIn("stand-in curl: the test reached for https://", r.stderr)
            self.assertFalse(self.started())
        self.no_dxc_beside_victory()
        r = self.fetch_run("--fetch", dlss="off", mirror=False)
        self.assertEqual(r.returncode, 99, r.stdout + r.stderr)
        urls = self.asked_of_curl()
        self.assertEqual(len(urls), 3)
        self.assertTrue(all(u.startswith("https://") and not u.startswith("https://" + str(self.mirror)) for u in urls), urls)

    def test_fetch_hands_the_mirror_in_the_shell_to_the_scripts_alone(self):
        self.fetch_setup()
        r = self.fetch_run("--fetch", VICTORY_LEFT_OVER="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.asked_of_curl(), [f"file://{self.mirror}/streamline-sdk-{self.DLSS_TAG}.zip"])
        self.assertIn(f"--fetch: VICTORY_FETCH_MIRROR={self.mirror} from your shell goes to the scripts below", r.stdout)
        # said as the others are, but not for the mirror, which was used
        self.assertIn("left out of this start, set in your shell: VICTORY_LEFT_OVER", r.stderr)
        self.assertNotIn("VICTORY_FETCH_MIRROR", r.stderr)
        env = [l for l in (self.fake / "env").read_text().splitlines() if l.startswith("VICTORY_")]
        self.assertEqual(env, [], "the title's own environment holds none of the shell's VICTORY_ variables, the mirror included")

    def test_a_mirror_in_the_shell_is_cleared_and_said_so_where_nothing_is_fetched(self):
        self.fetch_setup()
        r = self.fetch_run(dlss="off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("left out of this start, set in your shell: VICTORY_FETCH_MIRROR", r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertEqual(self.asked_of_curl(), [])
        self.assertNotIn("VICTORY_FETCH_MIRROR", (self.fake / "env").read_text())
        # --fetch with nothing to get does not take it either: nothing is called with it
        r = self.fetch_run("--fetch", dlss="off")
        self.assertNotIn("goes to the scripts below", r.stdout)

    def test_dry_run_with_fetch_says_what_it_would_call_and_calls_none(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        pfx = self.prefix / "pfx"
        before = sorted(str(p) for p in Path(self.tmp.name).rglob("*"))
        r = self.fetch_run("--fetch", dry=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [l for l in r.stdout.splitlines() if l.startswith("fetch call: ")]
        self.assertEqual(len(calls), 2, r.stdout)
        self.assertTrue(calls[0].endswith(f"{self.fetch_script.parent}/get-nvidia-dlss.sh --ray-reconstruction {pfx}"), calls[0])
        self.assertTrue(calls[1].endswith(f"{self.fetch_script.parent}/get-dxc.sh {self.cache_dxc}"), calls[1])
        self.assertIn(f"fetch mirror: VICTORY_FETCH_MIRROR={self.mirror}", r.stdout)
        self.assertIn("VICTORY_DXC=Z:" + str(self.cache_dxc).replace("/", "\\"), r.stdout, "the arguments are those of a start that has fetched")
        self.assertIn("arg --ray-reconstruction", r.stdout)
        self.assertEqual(self.fetch_calls(), [])
        self.assertEqual(self.asked_of_curl(), [])
        self.assertEqual(sorted(str(p) for p in Path(self.tmp.name).rglob("*")), before, "nothing is made")
        self.assertFalse(self.prefix.exists())
        # AMD's, with the third file to come by hand
        r = self.fetch_run("--amd", "--fg", "fsr4", "--fetch", dry=True, dlss=None)
        self.assertIn(f"get-amd-fsr.sh {pfx}", r.stdout)
        self.assertIn(f"{self.UPSCALER} would still be missing from {self.victory_folder() / 'amd-fidelityfx'}", r.stdout)
        self.assertEqual(self.fetch_calls(), [])
        # what is there is found, and no call is said
        self.put_files(self.dlss_folder(), self.BASE + self.RR)
        r = self.fetch_run("--fetch", dry=True)
        self.assertEqual([l.split(": ")[1].split(" (")[0] for l in r.stdout.splitlines() if l.startswith("fetch call")], ["Microsoft's DXC, into this launcher's own folder"])
        self.assertIn("fetch note: NVIDIA's DLSS files and Ray Reconstruction's two are in the prefix already", r.stdout)

    def test_a_tool_fetches_nothing(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        cmd = self.command("--fetch", "--dry-run", dry=False)
        cmd[0] = str(self.fetch_script)
        r = subprocess.run(cmd + ["--tool", "config"], env=self.environment(FETCH_ROOT=str(self.mirror), FETCH_LOG=str(self.curl_log),
                           REAL_CURL=shutil.which("curl")), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("fetch note: --tool starts nothing of the title's: nothing is fetched", r.stdout)
        self.assertEqual(self.fetch_calls(), [])

    def test_without_fetch_nothing_is_fetched_and_the_refusal_names_all_that_fetch_would_get(self):
        self.fetch_setup()
        self.no_dxc_beside_victory()
        r = self.fetch_run(mirror=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NVIDIA's DLSS files are not in the prefix: --fetch gets them (about 260 MB, NVIDIA's licences), "
                      "with Ray Reconstruction's two files, and Microsoft's DXC, which is not found either (about 46 MB, Microsoft's licences), "
                      "or --dlss off", r.stderr)
        self.assertFalse(self.started())
        # what it would not get is not named
        (self.victory.parent / "dxcompiler.dll").write_text("placeholder")
        r = self.fetch_run("--no-rr", mirror=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("(about 260 MB, NVIDIA's licences), or --dlss off", r.stderr)
        self.assertEqual(self.fetch_calls(), [])
        self.assertEqual(self.asked_of_curl(), [])
        # the old sentences of the other starts
        self.no_dxc_beside_victory()
        r = self.fetch_run(dlss="off", mirror=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DXC is not beside victory.exe and --dxc names none: the helpers Wine's compiler refuses stay off", r.stderr)
        r = self.fetch_run("--amd", "--fg", "fsr4", dlss=None, mirror=False)
        self.assertIn("AMD's loader and frame generation files are not found", r.stderr)
        self.assertIn("this start has none (--fetch gets the loader and the frame generation file, about 30 MB, AMD's licence; "
                      "the upscaler's file comes from AMD's own SDK)", r.stderr)
        self.assertEqual(self.fetch_calls(), [])

    # ---- the stop signs, said while the run goes, and the window asked to close ----

    SIGN = "host kernel: NVRM: Xid (PCI:0000:05:00): 13, pid=1, name=main, Graphics SM\n"
    SAID = "a stop sign in the kernel's log while the run goes: Xid 13 (1 lines)"

    def window(self, number, pid, title="a window with spaces in its title"):
        return f"0x{number:08x}  0 {pid}  testhost {title}\n"

    def three_windows(self):
        """One window from before the start, one the run opens (of a process that holds victory.exe), one
        that another program opens at the same time; the old one belongs to a process that holds the name
        too, as a title started earlier would. And two that cannot be of ours: no process number, and a
        number that is no process."""
        self.old = old = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", str(self.victory)])
        self.addCleanup(lambda: (old.terminate(), old.wait()))
        (self.fake / "windows").write_text(self.window(1, old.pid, "an old window"))
        (self.fake / "windows-opened").write_text(
            self.window(2, "%OURS%", "ours") + self.window(3, os.getpid(), "another program's")
            + self.window(4, 0, "no process number") + self.window(5, 4194999, "no such process"))

    def calls(self, name):
        f = self.fake / name
        return f.read_text().splitlines() if f.exists() else []

    def closed(self):
        return self.calls("closed")

    def test_a_sign_is_said_and_shown_once_while_the_run_goes_and_nothing_is_closed(self):
        self.three_windows()
        self.kernel(self.SIGN)
        r = self.run_it(FAKE_SLEEP="12")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(r.stdout.count(self.SAID), 1, "two reads of the log found it: it is said once")
        self.assertLess(r.stdout.index(self.SAID), r.stdout.index("ended with status"), "said before the run ended")
        self.assertEqual(self.calls("notify-calls"), ["critical|play-proton: stop sign|Xid 13 (1 lines)"])
        self.assertEqual(self.closed(), [], "no window is asked to close unless it is asked for")
        self.assertEqual(self.calls("wmctrl-calls"), [])

    def test_a_clean_run_says_nothing_and_the_log_is_read_every_five_seconds_at_most(self):
        r = self.run_it(FAKE_SLEEP="12")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("while the run goes", r.stdout)
        self.assertEqual(self.calls("notify-calls"), [])
        times = [float(c.split()[0]) for c in self.calls("journalctl-calls") if "--since" in c]
        self.assertEqual(len(times), 3, "two reads while the run goes (at 5 and 10 seconds) and the last one")
        self.assertGreaterEqual(times[1] - times[0], 4.8)

    def test_a_sign_that_comes_after_the_start_is_found_at_the_next_read(self):
        self.kernel_later = self.fake / "kernel-later"
        self.kernel_later.write_text(self.SIGN)
        r = self.run_it(FAKE_SLEEP="12", FAKE_SIGN_AFTER="7")
        self.assertEqual(r.stdout.count(self.SAID), 1)
        self.assertLess(r.stdout.index(self.SAID), r.stdout.index("ended with status"))
        self.assertEqual(len(self.calls("notify-calls")), 1)

    def test_without_notify_send_or_with_one_that_fails_the_sign_is_still_said(self):
        self.kernel(self.SIGN)
        (self.fake / "notify-send").unlink()
        self.tool("notify-send", "#!/usr/bin/env bash\necho 'Could not connect' >&2\nexit 1\n")
        r = self.run_it(FAKE_SLEEP="7")
        self.assertEqual((r.returncode, r.stdout.count(self.SAID)), (3, 1), r.stderr)
        (self.fake / "notify-send").unlink()
        r = self.run_it(FAKE_SLEEP="7", PATH=self.without_the_desktop_tools())
        self.assertEqual((r.returncode, r.stdout.count(self.SAID)), (3, 1), r.stderr)

    def test_close_on_fault_asks_the_window_that_is_ours_and_new_once(self):
        self.three_windows()
        self.kernel(self.SIGN)
        r = self.run_it("--close-on-fault", FAKE_SLEEP="13")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.closed(), ["0x00000002"], "not the old window, not the other program's, not one without a process")
        self.assertEqual(len([c for c in self.calls("wmctrl-calls") if c.startswith("-i -c")]), 1, "asked once, over two reads that both saw the sign")
        self.assertIn("asked the window 0x00000002 to close", r.stdout)
        self.assertNotIn("/proc/", r.stderr, "a window of a process that is gone is passed over quietly")
        self.assertTrue((self.fake / "done").exists(), "and the run went on to its own end: nothing is ended by force")

    def test_the_windows_are_listed_before_the_start_and_again_to_ask(self):
        self.three_windows()
        self.kernel(self.SIGN)
        self.run_it("--close-on-fault", FAKE_SLEEP="7")
        calls = self.calls("wmctrl-calls")
        self.assertEqual(calls[0], "-lp", "the windows there are before anything is started: the first call")
        self.assertEqual(calls[-2:], ["-lp", "-i -c 0x00000002"])

    def test_a_window_that_is_not_there_yet_is_looked_for_again_and_asked_once_it_is(self):
        self.three_windows()
        self.kernel(self.SIGN)
        r = self.run_it("--close-on-fault", FAKE_SLEEP="13", FAKE_OPEN_AFTER="7")
        self.assertEqual(self.closed(), ["0x00000002"])
        self.assertEqual(r.stdout.count("no window of the title is there to ask yet"), 1)

    def test_no_sign_no_close(self):
        self.three_windows()
        r = self.run_it("--close-on-fault", FAKE_SLEEP="7")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.closed(), [])

    def test_minutes_asks_the_same_window_after_the_time_and_not_before(self):
        self.three_windows()
        # one second of the clock the script reads is one minute: the read at 5 seconds finds 5 minutes gone
        r = self.run_it("--minutes", "30", FAKE_SLEEP="7", FAKE_CLOCK_SPEED="60")
        self.assertEqual((r.returncode, self.closed()), (0, []), "5 minutes are not 30")
        (self.fake / "clock-base").unlink()
        (self.fake / "windows").write_text(self.window(1, self.old.pid, "an old window"))
        r = self.run_it("--minutes", "3", FAKE_SLEEP="12", FAKE_CLOCK_SPEED="60")
        self.assertEqual(r.returncode, 0, "no stop sign: an ordinary run")
        self.assertEqual(self.closed(), ["0x00000002"], "asked once, over two reads that both found the time gone")
        self.assertIn("3 minutes have gone: asked the window 0x00000002", r.stdout)

    def test_a_sign_and_the_time_together_ask_once(self):
        self.three_windows()
        self.kernel(self.SIGN)
        self.run_it("--close-on-fault", "--minutes", "3", FAKE_SLEEP="12", FAKE_CLOCK_SPEED="60")
        self.assertEqual(self.closed(), ["0x00000002"])

    def test_the_options_are_refused_without_wmctrl_and_nothing_is_started(self):
        (self.fake / "wmctrl").unlink()
        for options in (("--close-on-fault",), ("--minutes", "5"), ("--minutes", "5", "--close-on-fault")):
            for dry in (True, False):
                r = self.run_it(*options, dry=dry, PATH=self.without_the_desktop_tools())
                self.assertEqual(r.returncode, 2, f"{options} {dry}: {r.stdout}")
                self.assertIn("wmctrl, which is not installed", r.stderr)
                self.assertFalse((self.fake / "args").exists())
                self.assertFalse(self.prefix.exists())
        r = self.run_it(PATH=self.without_the_desktop_tools())
        self.assertEqual(r.returncode, 0, "a run that asks for neither does not need it")

    def test_the_options_are_refused_where_wmctrl_cannot_list_windows(self):
        self.tool("wmctrl", "#!/usr/bin/env bash\necho 'Cannot open display.' >&2\nexit 1\n")
        r = self.run_it("--minutes", "5")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot list windows", r.stderr)
        self.assertFalse((self.fake / "args").exists())

    def test_close_on_fault_is_refused_where_the_kernels_log_cannot_be_read(self):
        self.tool("journalctl", "#!/usr/bin/env bash\nexit 1\n")
        r = self.run_it("--close-on-fault")
        self.assertEqual(r.returncode, 2)
        self.assertIn("needs the kernel's log", r.stderr)
        self.assertEqual(self.run_it("--minutes", "5").returncode, 0, "the time does not need it")

    def test_wrong_minutes_are_refused(self):
        for wrong in ("0", "1441", "05", "x", "1.5"):
            r = self.run_it("--minutes", wrong, dry=True)
            self.assertEqual(r.returncode, 2, wrong)
            self.assertIn("--minutes is a whole number", r.stderr)

    def test_a_dry_run_shows_what_the_options_would_do_and_runs_no_tool(self):
        self.assertFalse([l for l in self.run_it(dry=True).stdout.splitlines() if l.startswith("close ")])
        out = self.run_it("--close-on-fault", "--minutes", "7", dry=True).stdout.splitlines()
        self.assertEqual([l.split(":")[0] for l in out if l.startswith("close ")],
                         ["close on the first stop sign", "close after 7 minutes"])
        self.assertTrue(all("victory.exe" in l for l in out if l.startswith("close ")))
        self.assertEqual(self.calls("wmctrl-calls"), [])
        args, _, _ = self.dry("--close-on-fault", "--minutes", "7")
        self.assertEqual(args[1], "play", "what is run is the same")

    def leftovers(self):
        """Processes of this test's run that are still there: they all carry its FAKE folder."""
        mark = f"FAKE={self.fake}\0".encode()
        found = []
        for d in Path("/proc").iterdir():
            if d.name.isdigit() and int(d.name) != os.getpid():
                try:
                    if mark in (d / "environ").read_bytes():
                        found.append((d.name, (d / "cmdline").read_bytes()))
                except OSError:
                    pass
        return found

    def test_the_watcher_ends_with_the_run_and_leaves_nothing(self):
        self.kernel(self.SIGN)
        began = time.time()
        r = self.run_it("--close-on-fault", "--minutes", "5", FAKE_SLEEP="1")
        self.assertEqual(r.returncode, 3)
        self.assertLess(time.time() - began, 4, "it does not wait out its five seconds")
        self.assertEqual(self.leftovers(), [])

    def test_the_run_waits_for_the_watcher_that_is_in_the_middle_of_its_work(self):
        self.three_windows()
        self.kernel(self.SIGN)
        # the read at 5 seconds finds the sign and is two seconds in wmctrl's close when the run ends at about 6
        r = self.run_it("--close-on-fault", FAKE_SLEEP="6", FAKE_WMCTRL_SLOW="2")
        self.assertEqual(self.closed(), ["0x00000002"])
        self.assertLess(r.stdout.index("asked the window 0x00000002"), r.stdout.index("ended with status"),
                        "nothing of the watcher's comes after the launcher says the run has ended")
        self.assertEqual(self.leftovers(), [])

    def test_nothing_in_the_script_ends_anything_by_force(self):
        code = [l.strip() for l in SCRIPT.read_text().splitlines() if not l.lstrip().startswith("#")]
        self.assertEqual([l for l in code if re.search(r"(^|[;&|({]\s*)(kill|pkill|killall|wineserver)\b", l)], [])

    _farm = None

    @staticmethod
    def links_to_all_but(path, left_out, into):
        """Links in `into` to every program of the folders of `path` but those named in `left_out`; the first
        folder that has a name wins, as on a PATH. Whether a name is taken is asked of the link itself, not of
        what it points to: a runner's /usr/bin holds a link that points nowhere, and /bin is the same folder,
        so the second look at it found the first one's link "not there" and made it again (the first run of
        these tests on a GitHub runner, 2026-11-30)."""
        for d in path.split(":"):
            for f in (Path(d).iterdir() if Path(d).is_dir() else ()):
                if f.name not in left_out and not os.path.lexists(Path(into) / f.name):
                    (Path(into) / f.name).symlink_to(f)

    def without_the_desktop_tools(self):
        """A PATH of this test's stand-ins and a folder of links to every other program of the real PATH,
        except wmctrl and notify-send: the PC of someone who has neither."""
        cls = type(self)
        if cls._farm is None:
            cls._farm = tempfile.TemporaryDirectory()
            self.addClassCleanup(cls._farm.cleanup)
            self.links_to_all_but(os.environ["PATH"], ("wmctrl", "notify-send"), cls._farm.name)
        return f"{self.fake}:{cls._farm.name}"

    def test_a_link_that_points_nowhere_in_a_folder_twice_on_the_path_is_linked_once(self):
        with tempfile.TemporaryDirectory() as programs, tempfile.TemporaryDirectory() as into:
            (Path(programs) / "points-nowhere").symlink_to("/nonexistent/program")
            (Path(programs) / "left-out").write_text("")
            (Path(programs) / "kept").write_text("")
            self.links_to_all_but(f"{programs}:{programs}:/nonexistent/folder", ("left-out",), into)
            self.assertEqual(sorted(os.listdir(into)), ["kept", "points-nowhere"])

    # ---- a restart the menu asked for: the launcher starts the program again ----

    NOT_AGAIN = "play-proton: not starting again: "

    def request_path(self):
        """Where the launcher says it reads the request, from its own --dry-run."""
        out = self.run_it(dry=True).stdout
        return Path(re.search(r"^restart request: (\S+) \(the program is given (Z:\S+)\)$", out, re.M)[1])

    def carried(self, *more):
        """The arguments the layer hands on to a restart: `play`, the title, what it was given (--restarted, the
        options) and each --set of the start, the launcher's two switches among them."""
        win = "Z:" + str(self.request_path()).replace("/", "\\")
        return ("play", "Z:\\a folder\\game.exe", "--restarted", "--res", "1440", "--set", "VICTORY_ORDERLY_END=1",
                "--set", "VICTORY_RESTART_FILE=" + win) + more

    def whole(self, **more):
        """A whole request, as the layer writes it, with the arguments a restart carries."""
        return a_request(**{"args": self.carried(), **more})

    def ask(self, run, text=None, asked_only=False, **more):
        """Run number `run` of the program leaves this request (a whole one where none is given)."""
        (self.fake / f"request-{run}").write_bytes(self.whole(**more) if text is None else text)
        if asked_only:
            (self.fake / f"asked-only-{run}").write_text("")

    def per_run(self, name, run, value):
        (self.fake / f"{name}-{run}").write_text(str(value))

    def starts(self):
        f = self.fake / "runs"
        return int(f.read_text()) if f.exists() else 0

    def argv(self, run):
        """What start number `run` was given, from the program's own list of its arguments."""
        return (self.fake / f"argv-{run}").read_bytes().split(b"\0")[:-1]

    def again(self, *options, **more):
        """A run with the program leaving Wine's server behind it for a second."""
        return self.run_it(*options, **{"FAKE_LINGER": "1", **more})

    def nothing_more(self, r, why, starts=1):
        self.assertEqual(self.starts(), starts, r.stdout)
        self.assertEqual(r.stdout.count(self.NOT_AGAIN), 1, r.stdout)
        self.assertIn(why, r.stdout.split(self.NOT_AGAIN)[1].splitlines()[0])
        if starts == 1:
            self.assertNotIn("starting again (start", r.stdout)
        self.assertEqual(r.stdout.count("the run's record and log: "), 1)

    def test_a_start_is_given_both_switches_and_the_requests_path_as_a_windows_path(self):
        args, _, sets = self.dry()
        path = self.request_path()
        self.assertEqual(sets[-2:], ["VICTORY_ORDERLY_END=1", "VICTORY_RESTART_FILE=Z:" + str(path).replace("/", "\\")])
        self.assertEqual(path.parent, Path(self.tmp.name) / ".cache/victory-proton/restart", "a folder of the launcher's own")
        self.assertTrue(path.name.startswith("request-"))
        for other in (self.game.parent, REPO):
            self.assertFalse(str(path).startswith(str(other)), "not the title's folder, not the repository")
        # and a start that is a run gives it to the program as that, never as a Linux path
        self.assertEqual(self.run_it().returncode, 0)
        given = [a for a in self.argv(1) if a.startswith(b"VICTORY_RESTART_FILE=")]
        self.assertEqual(given, [b"VICTORY_RESTART_FILE=Z:" + str(path).replace("/", "\\").encode()])
        self.assertTrue(path.parent.is_dir())

    def test_the_request_is_per_prefix_and_goes_after_the_options_and_before_the_callers_sets(self):
        _, _, sets = self.dry("--set", "VICTORY_X=1", "--speed", "4")
        self.assertEqual([s.split("=")[0] for s in sets[-3:]], ["VICTORY_ORDERLY_END", "VICTORY_RESTART_FILE", "VICTORY_X"])
        other = self.run_it("--prefix", str(Path(self.tmp.name) / "another"), dry=True).stdout
        self.assertNotEqual(re.search(r"^restart request: (\S+)", other, re.M)[1], str(self.request_path()))

    def test_a_restart_is_the_same_program_with_the_requests_arguments(self):
        args = list(self.carried("--set", "VICTORY_X=a b"))
        self.ask(1, a_request(args=args))
        r = self.again(FAKE_LINGER="3")
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertEqual(self.argv(2), [str(self.victory).encode()] + [a.encode() for a in args])
        self.assertEqual(self.argv(1)[0], self.argv(2)[0], "the program the launcher chose")
        self.assertIn("starting again (start 2; its log goes to ", r.stdout)
        self.assertNotIn(self.NOT_AGAIN, r.stdout)
        self.assertNotIn("no-windows-path", [p.name for p in self.fake.iterdir()])
        self.assertEqual(r.stdout.count("ended with status 0"), 2)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("play-proton: the run's record and log: "))

    HOSTILE = ["play", "-rf", "--set",
               "VICTORY_A=$(touch @/pwned) `touch @/pwned2` ; touch @/pwned3 & | > < * ? ~ %PATH% $HOME ${HOME}",
               "VICTORY_B='single' \"double\" it\u2019s", "a b  c", "two\nlines\r\nand\rmore", "back\\slash\\n and a real \\",
               "", "ends with a backslash\\", "arg fake\nthen play", "   leading and trailing   ", "--", "-", "*", "\u96ea \u00e9\u00e8"]

    def test_each_hostile_argument_arrives_whole(self):
        hostile = [a.replace("@", self.tmp.name) for a in self.HOSTILE]
        self.ask(1, a_request(args=hostile[:1] + list(self.carried()[1:]) + hostile[1:]))
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertEqual(self.argv(2)[1:], [a.encode() for a in hostile[:1] + list(self.carried()[1:]) + hostile[1:]])
        self.assertEqual([p.name for p in Path(self.tmp.name).glob("pwned*")], [], "nothing was run from an argument")

    def test_only_an_asked_file_is_no_restart(self):
        self.ask(1, asked_only=True)
        r = self.again()
        self.nothing_more(r, "only the request's .asked file is there, so the run died before its last act and asked for nothing")
        self.assertEqual(r.returncode, 0)

    def test_a_card_that_was_not_drained_is_no_restart(self):
        self.ask(1, drained="no 2041")
        r = self.again()
        self.nothing_more(r, "the run ended without the card drained (drained no, 2041 ms)")
        self.assertIn("until runs show how often that comes", r.stdout)

    def test_a_request_without_its_end_is_no_restart(self):
        self.ask(1, end=False)
        self.nothing_more(self.again(), "the request has no end line as its last line")

    def test_a_request_that_does_not_start_with_play_is_no_restart(self):
        self.ask(1, args=("precompile", "Z:\\x"))
        self.nothing_more(self.again(), "the request's first argument is not play but precompile")
        (self.fake / "runs").unlink()
        self.ask(1, args=("play\n",))  # the text `play` and a line feed, which is another word
        self.nothing_more(self.again(), "the request's first argument is not play but $'play\\n'")

    def test_a_version_line_that_is_not_known_is_no_restart(self):
        for version in ("victory restart 2", "victory restart 1 ", "Victory restart 1", ""):
            (self.fake / "runs").unlink(missing_ok=True)
            self.ask(1, version=version)
            self.nothing_more(self.again(), "the request's first line is not a version this launcher knows")

    def test_other_requests_that_are_not_whole_are_no_restart(self):
        good = self.whole()
        for what, text, why in (
                ("a then of another kind", self.whole(then="play now"), "second line is not a then this launcher knows"),
                ("a then not known", self.whole(then="reboot"), "second line is not a then this launcher knows"),
                ("an escape not known", good.replace(b"--restarted", b"--rest\\xarted"), "an escape this launcher does not know"),
                ("a backslash at the end of a line", good.replace(b"--restarted", b"--restarted\\"), "an escape this launcher does not know"),
                ("no argument", self.whole(args=()), "the request has no argument"),
                ("a line more", good.replace(b"drained", b"extra line\ndrained"), "a line this launcher does not know"),
                ("a line after the end", good + b"more\n", "no end line as its last line"),
                ("lines ended by CR LF", good.replace(b"\n", b"\r\n"), "not a version this launcher knows"),
                ("a drained line that is none", self.whole(drained="maybe 1"), "a line this launcher does not know"),
                ("drained without milliseconds", self.whole(drained="yes"), "a line this launcher does not know"),
                ("a NUL byte", good.replace(b"--res", b"--r\0es"), "holds a NUL byte"),
                ("an empty file", b"", "not a version this launcher knows"),
                ("no arg word", good.replace(b"arg --res", b"--res"), "a line this launcher does not know")):
            with self.subTest(what):
                (self.fake / "runs").unlink(missing_ok=True)
                self.ask(1, text)
                self.nothing_more(self.again(), why)

    def test_a_request_left_from_before_the_start_is_not_one_of_this_run(self):
        path = self.request_path()
        path.parent.mkdir(parents=True)
        path.write_bytes(self.whole())
        Path(f"{path}.asked").write_bytes(self.whole())
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 1), r.stdout)
        self.assertNotIn(self.NOT_AGAIN, r.stdout, "a run that asked for nothing is told nothing: the old .asked is not its")
        self.assertFalse(path.exists() or Path(f"{path}.asked").exists())
        # and one that is whole is no more a restart than a sentence
        path.write_bytes(self.whole())
        self.assertEqual(self.again().returncode, 0)
        self.assertEqual(self.starts(), 2, "one more start, and no start after it")

    def test_a_stop_sign_in_the_run_is_no_restart(self):
        self.kernel(self.SIGN)
        self.ask(1)
        r = self.again()
        self.nothing_more(r, "the kernel's log has a stop sign since the first start (Xid 13 (1 lines)): a card that faulted is not started on again")
        self.assertEqual(r.returncode, 3, "and the run has failed")

    def test_a_stop_sign_in_a_later_run_is_no_restart_either(self):
        self.ask(1)
        self.ask(2)
        (self.fake / "sign-in-2").write_text(self.SIGN)
        r = self.again()
        self.assertEqual(self.starts(), 2, r.stdout)
        self.assertEqual(r.stdout.count(self.NOT_AGAIN), 1)
        self.assertIn("Xid 13", r.stdout.split(self.NOT_AGAIN)[1])
        self.assertEqual(r.returncode, 3)

    def test_a_kernel_log_that_cannot_be_read_is_no_restart(self):
        self.tool("journalctl", "#!/usr/bin/env bash\nexit 1\n")
        self.ask(1)
        r = self.again()
        self.nothing_more(r, "the kernel's log cannot be read, so a card that faulted could not be seen")
        self.assertEqual(r.returncode, 0)

    def test_a_status_that_is_not_0_is_no_restart(self):
        self.ask(1)
        self.per_run("status", 1, 5)
        r = self.again()
        self.nothing_more(r, "the program ended with status 5, and only a status of 0 is started again")
        self.assertEqual(r.returncode, 5)

    def test_an_end_asked_for_by_the_launchers_options_is_no_restart(self):
        self.three_windows()
        self.ask(1)
        r = self.again("--minutes", "3", FAKE_SLEEP="7", FAKE_CLOCK_SPEED="60")
        self.assertEqual(self.closed(), ["0x00000002"], "the window was asked, and the title ended with a request that was whole")
        self.nothing_more(r, "--close-on-fault or --minutes asked the window to close: that end was asked for here, not by the menu")
        (self.fake / "runs").unlink()
        (self.fake / "windows").write_text(self.window(1, self.old.pid, "an old window"))
        self.kernel(self.SIGN)
        r = self.again("--close-on-fault", FAKE_SLEEP="7")
        self.nothing_more(r, "--close-on-fault or --minutes asked the window to close")

    def test_a_preload_is_a_plain_restart_and_says_so(self):
        self.ask(1, then="preload")
        r = self.again()
        self.assertEqual(self.starts(), 2, r.stdout)
        self.assertEqual(r.stdout.count("the menu asked for a preload: it is not made from here"), 1)
        self.assertIn("so this is a plain restart", r.stdout)
        self.assertEqual(self.argv(2)[1:], [a.encode() for a in self.carried()])
        env = (self.fake / "env").read_text()
        self.assertNotIn("VICTORY_PRELOAD", env)
        self.assertNotIn("VICTORY_CLEAR_SHADERS", env)
        self.assertNotIn("VICTORY_CLEAR_SHADERS", "".join(self.env_of(2)), "the second start, whole")
        self.assertNotIn("restart environment", next(self.logs().glob("run-record-*.txt")).read_text())
        self.assertEqual(r.returncode, 0)

    def env_of(self, run):
        """The environment start number `run` was given, as the stand-in program saw it."""
        return (self.fake / f"env-{run}").read_text().splitlines()

    CLEARING = "VICTORY_CLEAR_SHADERS=1"
    CLEARING_SAID = "the menu asked for the shader caches to be cleared: this start is given VICTORY_CLEAR_SHADERS=1"

    def test_clearing_the_shaders_is_the_restarts_environment_for_that_start_alone_and_says_so(self):
        self.ask(1, then="clear-shaders")
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertNotIn(self.CLEARING, self.env_of(1), "the first start is a plain one")
        self.assertIn(self.CLEARING, self.env_of(2), "the process' environment is where victory.exe reads it, before --set")
        self.assertEqual(r.stdout.count(self.CLEARING_SAID), 1, r.stdout)
        self.assertIn("so victory.exe deletes them before the title runs (this start only)", r.stdout)
        self.assertLess(r.stdout.index(self.CLEARING_SAID), r.stdout.index("starting again (start 2"))
        # not among the arguments, which are the request's own and whole
        self.assertEqual(self.argv(2)[1:], [a.encode() for a in self.carried()])
        self.assertFalse([a for a in self.argv(2) if b"CLEAR_SHADERS" in a])
        text = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertEqual(text.count("restart environment VICTORY_CLEAR_SHADERS=1 (this start only)"), 1, text)
        self.assertIn("; then clear-shaders", text)
        self.assertNotIn(self.CLEARING, (self.fake / "args").read_text(), "nor in what the program is given")

    def test_a_later_restart_of_the_series_does_not_clear_again(self):
        self.ask(1, then="clear-shaders")
        self.ask(2, then="play")
        self.ask(3, then="play")
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 4), r.stdout + r.stderr)
        self.assertEqual([self.CLEARING in self.env_of(n) for n in (1, 2, 3, 4)], [False, True, False, False])
        self.assertEqual(r.stdout.count(self.CLEARING_SAID), 1, r.stdout)
        for n in (3, 4):
            self.assertFalse([a for a in self.argv(n) if b"CLEAR_SHADERS" in a])
        text = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertEqual(text.count("restart environment VICTORY_CLEAR_SHADERS"), 1, text)
        # the request that asks again is cleared again, and the one after it is not
        self.fake.joinpath("runs").unlink()
        for n in (1, 2, 3):
            (self.fake / f"env-{n}").unlink()
        self.ask(1, then="clear-shaders")
        self.ask(2, then="clear-shaders")
        self.ask(3, then="play")
        self.ask(4, asked_only=True)
        r = self.again()
        self.assertEqual([self.CLEARING in self.env_of(n) for n in (1, 2, 3, 4)], [False, True, True, False], r.stdout)

    def test_a_plain_restart_and_a_start_with_no_request_are_given_no_clearing(self):
        self.ask(1)
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertEqual([[l for l in self.env_of(n) if "CLEAR_SHADERS" in l] for n in (1, 2)], [[], []])
        self.assertNotIn("CLEAR_SHADERS", r.stdout)
        self.assertNotIn("restart environment", next(self.logs().glob("run-record-*.txt")).read_text())
        # what the shell holds is not this start's (the launcher clears it, and says so), the first start's too
        (self.fake / "runs").unlink()
        r = self.again(VICTORY_CLEAR_SHADERS="1")
        self.assertEqual(self.starts(), 2, r.stdout)
        self.assertEqual([[l for l in self.env_of(n) if "CLEAR_SHADERS" in l] for n in (1, 2)], [[], []])
        self.assertIn("left out of this start, set in your shell: VICTORY_CLEAR_SHADERS", r.stderr)

    def test_hostile_arguments_in_a_clearing_request_arrive_whole_and_run_nothing(self):
        hostile = [a.replace("@", self.tmp.name) for a in self.HOSTILE]
        args = hostile[:1] + list(self.carried()[1:]) + hostile[1:]
        self.ask(1, a_request(then="clear-shaders", args=args))
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertEqual(self.argv(2)[1:], [a.encode() for a in args])
        self.assertIn(self.CLEARING, self.env_of(2))
        self.assertEqual([p.name for p in Path(self.tmp.name).glob("pwned*")], [], "nothing was run from an argument")

    def test_a_clearing_restart_that_is_not_made_clears_nothing(self):
        self.ask(1, then="clear-shaders", drained="no 9")
        r = self.again()
        self.nothing_more(r, "the run ended without the card drained")
        self.assertNotIn("CLEAR_SHADERS", r.stdout)
        self.assertEqual([l for l in self.env_of(1) if "CLEAR_SHADERS" in l], [])

    def test_a_dry_run_says_nothing_of_clearing_and_starts_nothing(self):
        r = self.run_it(dry=True)
        self.assertNotIn("CLEAR_SHADERS", r.stdout + r.stderr)
        self.assertEqual(self.starts(), 0)

    def test_two_restarts_in_a_row_are_one_series(self):
        for run in (1, 2):
            self.ask(run, a_request(args=self.carried("--set", f"VICTORY_N={run}")))
        self.per_run("status", 3, 6)
        r = self.again()
        self.assertEqual((r.returncode, self.starts()), (6, 3), "the status is the last start's: " + r.stdout)
        self.assertEqual([self.argv(n)[-1] for n in (2, 3)], [b"VICTORY_N=1", b"VICTORY_N=2"])
        self.assertEqual(r.stdout.count("ended with status"), 3)
        self.assertEqual(r.stdout.count("the run's record and log"), 1, "said once, after the last start")
        records = list(self.logs().glob("run-record-*.txt"))
        self.assertEqual((len(records), len(list(self.logs().glob("kernel-*.txt")))), (1, 1), "one record and one set of kernel lines for all")
        text = records[0].read_text()
        self.assertEqual([l.split(":")[0].split(" ")[:2] for l in text.splitlines() if l.startswith("restart ") and "argument" not in l],
                         [["restart", "1"], ["restart", "2"]])
        self.assertIn("restart argument VICTORY_N=2", text)
        self.assertEqual(text.splitlines()[-1].split(" status ")[-1], "6", "the last line of the record is of the last start")
        self.assertEqual(text.count("started "), 1)

    def test_a_title_that_asks_at_once_every_time_is_started_three_times_more_and_no_more(self):
        for run in range(1, 8):
            self.ask(run)
        r = self.again(FAKE_LINGER="0")
        self.assertEqual(self.starts(), 4, r.stdout)
        self.assertIn(self.NOT_AGAIN + "the title asked for a restart 3 times in a row, each of a run of under 300 seconds, and a start more is not made", r.stdout)

    def test_a_long_run_begins_the_count_again(self):
        for run in range(1, 12):
            self.ask(run)
        self.per_run("sleep", 3, 6)  # 6 seconds of the clock below, which runs 60 times as fast: 6 minutes
        r = self.again(FAKE_LINGER="0", FAKE_CLOCK_SPEED="60")
        self.assertEqual(self.starts(), 7, r.stdout)
        self.assertEqual(r.stdout.count(self.NOT_AGAIN), 1)

    def test_minutes_is_for_all_the_starts_and_is_not_begun_again_at_a_restart(self):
        self.three_windows()
        self.ask(1)
        self.per_run("sleep", 1, 3)
        self.per_run("sleep", 2, 9)
        # the watcher's first look is at 5 seconds, which is 5 minutes of the clock it reads, and its second at 10: 10
        # minutes since the first start. A limit of 7 is passed at that look, in the second run, which began at 3 seconds;
        # one begun again at the restart would have found 7 seconds only (7 minutes) at its second look, 13 s after the first.
        r = self.again("--minutes", "7", FAKE_CLOCK_SPEED="60")
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout)
        self.assertEqual(self.closed(), ["0x00000002"])
        self.assertEqual(len([c for c in self.calls("wmctrl-calls") if c.startswith("-i -c")]), 1)
        self.assertLess(r.stdout.index("starting again"), r.stdout.index("7 minutes have gone: asked the window 0x00000002"))
        self.assertNotIn("cannot", r.stderr)

    def test_a_tool_runs_once_and_is_given_no_switch(self):
        path = self.request_path()
        path.parent.mkdir(parents=True)
        self.ask(1)
        r = self.again("--tool", "shader-model", FAKE_REQUEST_AT=str(path))
        self.assertEqual((r.returncode, self.starts()), (0, 1), r.stdout)
        self.assertTrue(path.is_file(), "a request was written, and nothing read it")
        self.assertEqual(self.argv(1), [str(self.victory).encode(), b"shader-model"])
        self.assertNotIn(self.NOT_AGAIN, r.stdout)
        self.assertNotIn("starting again (start", r.stdout)
        self.assertEqual(self.run_it("--tool", "x", dry=True).stdout.count("restart request"), 0)

    def test_a_precompile_runs_once_and_is_given_no_switch(self):
        path = self.request_path()
        path.parent.mkdir(parents=True)
        self.ask(1)
        r = self.again("--precompile", FAKE_REQUEST_AT=str(path))
        self.assertEqual((r.returncode, self.starts()), (0, 1), r.stdout)
        self.assertFalse([a for a in self.argv(1) if b"VICTORY_RESTART_FILE" in a or b"ORDERLY" in a])

    def test_a_dry_run_shows_the_switches_and_the_path_and_starts_nothing(self):
        r = self.run_it(dry=True)
        path = self.request_path()
        lines = r.stdout.splitlines()
        self.assertIn("arg VICTORY_ORDERLY_END=1", lines)
        win = "Z:" + str(path).replace("/", "\\")
        self.assertIn("arg VICTORY_RESTART_FILE=" + win, lines)
        self.assertIn(f"restart request: {path} (the program is given {win})", lines)
        self.assertEqual(self.starts(), 0)
        self.assertFalse(path.parent.exists(), "not even its folder is made")

    def test_a_callers_set_turns_each_switch_off(self):
        args, _, sets = self.dry("--set", "VICTORY_ORDERLY_END=0", "--set", "VICTORY_RESTART_FILE=")
        last = {}
        for s in sets:
            last[s.split("=")[0]] = s.split("=", 1)[1]
        self.assertEqual((last["VICTORY_ORDERLY_END"], last["VICTORY_RESTART_FILE"]), ("0", ""), "the program takes the last")
        self.assertEqual(sets[-2:], ["VICTORY_ORDERLY_END=0", "VICTORY_RESTART_FILE="])
        # run: the program is told an empty file, it writes nothing, and nothing is read
        self.ask(1)
        r = self.again("--set", "VICTORY_RESTART_FILE=")
        self.assertEqual((r.returncode, self.starts()), (0, 1), r.stdout)
        self.assertEqual((self.fake / "no-windows-path").read_text(), "\n")
        self.assertNotIn(self.NOT_AGAIN, r.stdout)
        # a file of the caller's own cannot be read here
        r = self.run_it("--set", "VICTORY_RESTART_FILE=Z:\\x\\y", dry=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--set VICTORY_RESTART_FILE=<a file> is refused", r.stderr)

    # ---- F1's saved settings conflicts ----

    def test_saved_settings_conflicts_are_shown_in_dry_run_and_warned_at_start(self):
        # Run 7 and Run 8 shape: CRLF file written by F1 overriding DLSS, FG, Reflex, window and speed
        raw = (
            b"# Saved by the F1 menu\r\n"
            b"VICTORY_MENU_DLSS=off\r\n"
            b"VICTORY_MENU_FRAMEGEN=0\r\n"
            b"VICTORY_RT_HW=1\r\n"
            b"VICTORY_REFLEX=on\r\n"
            b"VICTORY_FULLSCREEN=1\r\n"
        )
        f = self.settings_file(raw)
        opts = ("--series-s", "--fg", "2", "--reflex", "off", "--window")
        r_dry = self.run_it(*opts, dlss="quality", dry=True)
        self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
        self.assertEqual(f.read_bytes(), raw, "dry run leaves victory-settings.txt untouched")
        for needle in (
            "settings override: VICTORY_MENU_DLSS=off (overrides --dlss quality)",
            "settings override: VICTORY_MENU_FRAMEGEN=0 (turns frame generation off, overriding --fg 2)",
            "settings override: VICTORY_REFLEX=on (overrides --reflex off)",
            "settings override: VICTORY_FULLSCREEN=1 (overrides --window)",
            "settings override: VICTORY_RT_HW=1 (overrides --speed 1)",
            "settings override note:",
        ):
            self.assertIn(needle, r_dry.stdout)

        # Real start needs DLSS files present when --dlss quality is asked
        self.put_files(self.dlss_folder(), self.BASE)
        r = self.run_it(*opts, dlss="quality")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(f.read_bytes(), raw, "non-AMD start leaves victory-settings.txt untouched")
        for key in ("VICTORY_MENU_DLSS=off", "VICTORY_MENU_FRAMEGEN=0", "VICTORY_REFLEX=on", "VICTORY_FULLSCREEN=1", "VICTORY_RT_HW=1"):
            self.assertIn(key, r.stderr)
        rec = next(self.logs().glob("run-record-*.txt")).read_text()
        self.assertIn("settings overrides:", rec)
        self.assertIn("VICTORY_MENU_DLSS=off", rec)

    def test_saved_settings_matching_options_or_overridden_by_set_say_nothing(self):
        raw = (
            b"VICTORY_MENU_CONSOLE=series-s\r\n"
            b"VICTORY_MENU_DLSS=off\r\n"
            b"VICTORY_MENU_DLSS=quality\r\n"
            b"VICTORY_MENU_S_RES=720\r\n"
            b"VICTORY_MENU_FRAMEGEN=0\r\n"
            b"VICTORY_MENU_FPS=1000\r\n"
            b"VICTORY_DLSS_RR=1\r\n"
            b"VICTORY_REFLEX=on\r\n"
            b"VICTORY_RT_HW=1\r\n"
        )
        self.settings_file(raw)
        # Matching options + --set overriding the non-MENU keys -> zero conflicts
        r = self.run_it(
            "--series-s", "--fg", "ready", "--reflex", "off",
            "--set", "VICTORY_REFLEX=off", "--set", "VICTORY_RT_HW=",
            dlss="quality", dry=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("settings override", r.stdout)

    def test_saved_settings_series_s_res_hdr_and_console_conflicts(self):
        raw = (
            b"VICTORY_MENU_CONSOLE=series-x\n"
            b"VICTORY_MENU_RES=4k\n"
            b"VICTORY_MENU_FPS=60\n"
            b"VICTORY_HDR=\n"
            b"VICTORY_DLSS_RR=0\n"
        )
        self.settings_file(raw)
        r = self.run_it("--series-s", "--res", "1440", "--fps", "1000", "--hdr", dlss="quality", dry=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for needle in (
            "VICTORY_MENU_CONSOLE=series-x (overrides --series-s)",
            "VICTORY_MENU_RES=4k (overrides --res 1440)",
            "VICTORY_MENU_FPS=60 (overrides --fps 1000)",
            "VICTORY_HDR= (turns HDR off, overriding --hdr)",
            "VICTORY_DLSS_RR=0 (overrides Ray Reconstruction on)",
        ):
            self.assertIn(needle, r.stdout)

        # Series S S_RES mapping overrides --dlss even when VICTORY_MENU_DLSS is absent
        self.settings_file(b"VICTORY_MENU_S_RES=360\nVICTORY_HDR=1\n")
        r2 = self.run_it("--series-s", dlss="performance", dry=True)
        self.assertIn("VICTORY_MENU_S_RES=360 (sets Series S DLSS to ultraperformance, overriding --dlss performance)", r2.stdout)
        self.assertIn("VICTORY_HDR=1 (turns HDR on, overriding no --hdr)", r2.stdout)

    def test_saved_settings_check_skips_amd_stripped_rows_and_tools_and_nul_bytes(self):
        raw = b"VICTORY_MENU_DLSS=quality\nVICTORY_RT_HW=1\nVICTORY_HDR=1\n"
        self.settings_file(raw)
        r_amd = self.run_it("--amd", dlss=None, dry=True)
        self.assertEqual(r_amd.returncode, 0, r_amd.stderr)
        self.assertNotIn("settings override: VICTORY_MENU_DLSS", r_amd.stdout)
        self.assertNotIn("settings override: VICTORY_RT_HW", r_amd.stdout)
        self.assertIn("settings override: VICTORY_HDR=1", r_amd.stdout)

        r_tool = subprocess.run(self.command("--dry-run", "--tool", "config", dry=False), env=self.environment(),
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(r_tool.returncode, 0, r_tool.stderr)
        self.assertNotIn("settings override", r_tool.stdout)

        nul = b"VICTORY_MENU_DLSS=off\n\0VICTORY_HDR=1\n"
        f = self.settings_file(nul)
        r_nul = self.run_it(dlss="off")
        self.assertEqual(r_nul.returncode, 0, r_nul.stderr)
        self.assertIn("holds a NUL byte: saved rows not checked", r_nul.stderr)
        self.assertEqual(f.read_bytes(), nul)

    # ---- preload bounds and --minutes-from-window ----

    def test_warm_jobs_option_sets_switch_and_rejects_bad_values_and_tool(self):
        _, _, sets = self.dry("--warm-jobs", "2")
        self.assertIn("VICTORY_WARM_JOBS=2", sets)
        _, _, psets = self.dry("--precompile", "--warm-jobs", "1")
        self.assertIn("VICTORY_WARM_JOBS=1", psets)
        _, _, over = self.dry("--warm-jobs", "2", "--set", "VICTORY_WARM_JOBS=1")
        self.assertEqual([s for s in over if s.startswith("VICTORY_WARM_JOBS=")], ["VICTORY_WARM_JOBS=2", "VICTORY_WARM_JOBS=1"])
        for wrong in ("0", "02", "65", "x"):
            r = self.run_it("--warm-jobs", wrong, dry=True)
            self.assertEqual(r.returncode, 2, wrong)
            self.assertIn("--warm-jobs is a whole number", r.stderr)
        r_tool = subprocess.run(self.command("--warm-jobs", "1", "--tool", "warm", "--used", dry=False),
                                env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r_tool.returncode, 2)
        self.assertIn("--warm-jobs passes --set VICTORY_WARM_JOBS, which --tool drops", r_tool.stderr)

    def test_preload_notes_warn_on_unbounded_precompile_and_first_start_framegen(self):
        r_pre = self.run_it("--precompile", dry=True)
        self.assertIn("preload note: --precompile runs warm unbounded", r_pre.stdout)
        self.assertNotIn("preload note:", self.run_it("--precompile", "--warm-jobs", "1", dry=True).stdout)
        self.assertNotIn("preload note:", self.run_it("--precompile", "--set", "VICTORY_WARM_JOBS=2", dry=True).stdout)

        r_fg = self.run_it("--fg", "2", "--minutes", "10", dlss="quality", dry=True)
        self.assertIn("preload note: first start of this victory.exe with frame generation runs an automatic preload unbounded", r_fg.stdout)
        self.assertIn("preload note: --minutes 10 counts from the start, including any first-start preload; pass --minutes-from-window", r_fg.stdout)
        self.assertIn("close after 10 minutes:", r_fg.stdout)

        r_bounded = self.run_it("--fg", "2", "--warm-jobs", "1", "--minutes", "10", "--minutes-from-window", dlss="quality", dry=True)
        self.assertNotIn("preload note:", r_bounded.stdout)
        self.assertIn("close after 10 minutes from first window:", r_bounded.stdout)

        self.assertNotIn("preload note:", self.run_it("--fg", "none", dlss="quality", dry=True).stdout)
        self.assertNotIn("preload note:", self.run_it("--fg", "2", dlss="off", dry=True).stdout)
        self.assertNotIn("preload note:", self.run_it("--fg", "2", "--set", "VICTORY_WARMUP_RESTART=60", dlss="quality", dry=True).stdout)
        # Once a warmed mark exists (and no b3sum disagrees), no first-start preload note is printed.
        warmed = self.victory_folder() / "warmed"
        warmed.mkdir(parents=True, exist_ok=True)
        (warmed / "0123456789abcdef").write_text("warmed\n")
        no_b3 = ":".join(p for p in self.environment()["PATH"].split(":") if not (Path(p) / "b3sum").exists())
        r_warmed = self.run_it("--fg", "2", dlss="quality", dry=True, PATH=no_b3)
        self.assertNotIn("preload note:", r_warmed.stdout)

    def test_minutes_from_window_waits_for_first_window_before_counting(self):
        r_bad = self.run_it("--minutes-from-window", dry=True)
        self.assertEqual(r_bad.returncode, 2)
        self.assertIn("--minutes-from-window needs --minutes", r_bad.stderr)

        # Window opens at 7 s (simulated 7 min). With --minutes 4 --minutes-from-window:
        # tick 1 at 5 s sees no window (t0 stays unset); tick 2 at 10 s sees window 0x00000002 and starts t0=10 min;
        # at 13 s (only 3 min after t0) it must NOT have asked to close yet.
        self.three_windows()
        r_early = self.run_it("--minutes", "4", "--minutes-from-window",
                              FAKE_SLEEP="13", FAKE_OPEN_AFTER="7", FAKE_CLOCK_SPEED="60")
        self.assertEqual((r_early.returncode, self.closed()), (0, []), r_early.stdout + r_early.stderr)
        self.assertIn("title window 0x00000002 seen: --minutes 4 starts counting now", r_early.stdout)

        # Running through tick 3 at 15 s (5 min after t0=10 min >= 4 min) asks the window to close once.
        (self.fake / "clock-base").unlink()
        (self.fake / "windows").write_text(self.window(1, self.old.pid, "an old window"))
        r_due = self.run_it("--minutes", "4", "--minutes-from-window",
                            FAKE_SLEEP="18", FAKE_OPEN_AFTER="7", FAKE_CLOCK_SPEED="60")
        self.assertEqual((r_due.returncode, self.closed()), (0, ["0x00000002"]), r_due.stdout + r_due.stderr)
        self.assertIn("title window 0x00000002 seen: --minutes 4 starts counting now", r_due.stdout)
        self.assertIn("4 minutes have gone: asked the window 0x00000002 to close", r_due.stdout)

if __name__ == "__main__":
    unittest.main()
