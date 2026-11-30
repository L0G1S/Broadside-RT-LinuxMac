"""scripts/play-proton.sh against PLAY.cmd, and run with stand-ins for Proton and the system's tools.

No title file, no Proton and no card are used: umu-run, nvidia-smi, pactl, journalctl and
systemd-inhibit are small scripts in a folder of the test's own, first in its PATH. So are wmctrl,
notify-send and date: the real wmctrl and notify-send act on the desktop of whoever is at this PC
and must never run from a test (every test has the stand-ins in front of them, and the tests of a PC
without them use a folder that has neither).
"""
import os
from pathlib import Path
import re
import signal
import stat
import sys
import subprocess
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "play-proton.sh"
PLAY = (REPO / "PLAY.cmd").read_text(encoding="ascii").replace("\r", "")

# What the Linux launcher passes and PLAY.cmd does not (or only in another way).
LINUX_ONLY = {"VICTORY_DXC_HLSL_2018", "VICTORY_DXC", "VICTORY_VRAM_BUDGET_MB"}

UMU = r"""#!/usr/bin/env bash
if [[ $1 == cmd.exe ]]; then mkdir -p "$WINEPREFIX/pfx/drive_c/users/steamuser"; exit 0; fi
if [[ $1 == reg.exe ]]; then printf '%s\n' "$*" >> "$FAKE/reg"; exit 0; fi
printf '%s\n' "$@" > "$FAKE/args"
env > "$FAKE/env"
# the windows the title opens: lines of windows-opened, %OURS% becoming this process' own number (its
# command line holds the program's file name, as Proton's process of a Windows program does)
open_windows() { [[ ! -f $FAKE/windows-opened ]] || sed "s/%OURS%/$$/" "$FAKE/windows-opened" >> "$FAKE/windows"; }
[[ -n ${FAKE_OPEN_AFTER:-} ]] || open_windows
for ((i = 0; i < ${FAKE_SLEEP:-0} * 10; i++)); do
    [[ -z ${FAKE_OPEN_AFTER:-} || $i -ne $((FAKE_OPEN_AFTER * 10)) ]] || open_windows
    [[ -z ${FAKE_SIGN_AFTER:-} || $i -ne $((FAKE_SIGN_AFTER * 10)) ]] || cp "$FAKE/kernel-later" "$FAKE/kernel-lines"
    sleep 0.1
done
echo done > "$FAKE/done"
exit "${FAKE_STATUS:-0}"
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
        self.tool("pactl", "#!/usr/bin/env bash\necho 'Server Name: s'; echo 'Default Sink: speakers'\n")
        self.tool("wmctrl", WMCTRL)
        self.tool("notify-send", NOTIFY)
        self.tool("date", DATE)
        self.kernel("")

    def tool(self, name, text):
        f = self.fake / name
        f.write_text(text)
        f.chmod(f.stat().st_mode | stat.S_IXUSR)

    def card(self, total, used):
        self.tool("nvidia-smi", "#!/usr/bin/env bash\ncase $1 in *=name) echo 'A Card';; "
                  f"*=memory.total) echo {total};; *=memory.used) echo {used};; *) echo 620.1;; esac\n")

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
        env.update(PATH=f"{self.fake}:{env['PATH']}", HOME=self.tmp.name, FAKE=str(self.fake), DISPLAY=":9")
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

    def without_the_desktop_tools(self):
        """A PATH of this test's stand-ins and a folder of links to every other program of the real PATH,
        except wmctrl and notify-send: the PC of someone who has neither."""
        cls = type(self)
        if cls._farm is None:
            cls._farm = tempfile.TemporaryDirectory()
            self.addClassCleanup(cls._farm.cleanup)
            for d in os.environ["PATH"].split(":"):
                for f in (Path(d).iterdir() if Path(d).is_dir() else ()):
                    if f.name not in ("wmctrl", "notify-send") and not (Path(cls._farm.name) / f.name).exists():
                        (Path(cls._farm.name) / f.name).symlink_to(f)
        return f"{self.fake}:{cls._farm.name}"

if __name__ == "__main__":
    unittest.main()
