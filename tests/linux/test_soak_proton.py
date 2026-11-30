"""scripts/soak-proton.sh, run with a stand-in for the launcher.

Nothing real is started: the test copies the soak script and summarize-frame-log.py (the real one)
into a folder of its own and puts a stand-in `play-proton.sh` beside them, which is where the soak
looks for the launcher, so the script needs no switch for tests. The stand-in writes a log folder
with a run record and a log of lines made here in the layer's format, and ends with the status the
test chose for that run. The numbers in the lines are made up for these tests.
"""
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[2]
SOAK = REPO / "scripts" / "soak-proton.sh"
SUMMARIZER = REPO / "scripts" / "summarize-frame-log.py"

# Run number n takes its plan from $FAKE/run-n/: `status` (default 0), `record` (the run record's
# text), `frames` (the layer's log) and `frames-2` (a second one, of a run that restarted), `sleep` (seconds it stays in the run, with a mark in
# $FAKE/in-run-n), `no-line` (it prints no line that names a folder), `only-start` (it ends without the last
# of the two lines, as when it stops short) and `start-elsewhere` (its first line names another
# folder, an empty one: the last line is the one that is true). What it was given goes to
# $FAKE/args-n and the moments it started and ended to $FAKE/times-n. Where a plan says nothing the
# run is a clean one with no files.
LAUNCHER = r"""#!/usr/bin/env bash
n=$(( $(cat "$FAKE/count" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$FAKE/count"
plan=$FAKE/run-$n
printf '%s\n' "$@" > "$FAKE/args-$n"
env > "$FAKE/env-$n"
echo "$EPOCHREALTIME" > "$FAKE/times-$n"
logs="$FAKE/a log folder"
mkdir -p "$logs"
if [[ -f $plan/start-elsewhere ]]; then echo "play-proton: starting; its log goes to $FAKE/elsewhere"
elif [[ ! -f $plan/no-line ]]; then echo "play-proton: starting; its log goes to $logs"; fi
if [[ -f $plan/sleep ]]; then
    touch "$FAKE/in-run-$n"
    sleep "$(cat "$plan/sleep")"
    touch "$FAKE/out-of-run-$n"
fi
stamp=$(date +%Y%m%d-%H%M%S)-$n
[[ ! -f $plan/frames ]] || cp "$plan/frames" "$logs/victory-nvidia-play-$stamp-1234.log"
[[ ! -f $plan/frames-2 ]] || cp "$plan/frames-2" "$logs/victory-nvidia-play-$stamp-5678.log"
[[ ! -f $plan/record ]] || cp "$plan/record" "$logs/run-record-$stamp.txt"
status=$(cat "$plan/status" 2>/dev/null || echo 0)
echo "play-proton: ended with status $status"
[[ -f $plan/no-line || -f $plan/only-start ]] || echo "play-proton: the run's record and log: $logs"
echo "$EPOCHREALTIME" >> "$FAKE/times-$n"
exit "$status"
"""

FRAME = (
    "{stamp}  INFO victory_gpu::host: {fps} fps, {ms} ms/frame (0.1 preparing: copies 0.0 ms 0.0 MB, "
    "textures 0.0 ms 0.1 MB; 0.0 on the GPU; 0.0 copying back 0.0 MB), {draws} draws/frame, "
    "dropped 0 without a host pipeline (0 being made) and 0 indirect\n"
)


def frame_line(second, fps, ms, draws=2000):
    """One line of the layer's once-a-second sample, `second` seconds into a minute made up here."""
    stamp = f"2026-11-30T07:{second // 60:02d}:{second % 60:02d}.000000Z"
    return FRAME.format(stamp=stamp, fps=fps, ms=ms, draws=draws)


def world(fps_and_ms):
    """Lines of a world (2000 draws a frame), one a second, then a menu line that must not count."""
    text = "# console=series-x build=release switches: VICTORY_X=1\n"
    text += "2026-11-30T07:00:00.000000Z  WARN victory::play: a line of another kind\n"
    for i, (fps, ms) in enumerate(fps_and_ms):
        text += frame_line(i + 1, fps, ms)
    text += frame_line(59, "3.0", "333.3", draws=12)
    return text


def record(started="2026-11-30 07:00:00", ended="2026-11-30 07:30:30", status=0, signs="none", free=27000, later=None):
    # (`later`: a second memory line with a lower figure, in the form of the first: the record of today has
    # the one, and the script is to take the least of those a record has)
    more = f"memory 32000 MB, {later} MB free later\n" if later else ""
    return (f"started {started}\nkernel 6.0.0\nmemory 32000 MB, {free} MB free at the start\n{more}"
            f"card A Card, 8151 MB, 194 MB in use at the start, driver 620.1\nstop signs {signs}\n"
            f"ended {ended} status {status}\n")


class Soak(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.scripts = root / "checkout" / "scripts"
        self.fake = root / "fake"
        self.home = root / "home"
        self.scratch = root / "scratch"
        for d in (self.scripts, self.fake, self.home, self.scratch):
            d.mkdir(parents=True)
        self.soak = self.scripts / "soak-proton.sh"
        shutil.copy2(SOAK, self.soak)
        shutil.copy2(SUMMARIZER, self.scripts / "summarize-frame-log.py")
        self.launcher = self.scripts / "play-proton.sh"
        self.launcher.write_text(LAUNCHER)
        self.launcher.chmod(0o755)
        self.logs = self.fake / "a log folder"

    def plan(self, n, status=0, frames=None, rec="", sleep=None, no_line=False, flags=()):
        d = self.fake / f"run-{n}"
        d.mkdir()
        (d / "status").write_text(f"{status}\n")
        if frames is not None:
            (d / "frames").write_text(frames)
        if rec is not None:
            (d / "record").write_text(rec)
        if sleep is not None:
            (d / "sleep").write_text(str(sleep))
        if no_line:
            (d / "no-line").write_text("")
        for flag in flags:
            (d / flag).write_text("")

    def clean(self, n, fps=(60, 30, 90), signs="none", **more):
        self.plan(n, frames=world([(f, f"{1000 / f:.1f}") for f in fps]), rec=record(signs=signs), **more)

    def env(self, **more):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VICTORY_", "SOAK_"))}
        env.update(FAKE=str(self.fake), HOME=str(self.home), TMPDIR=str(self.scratch))
        env.update(more)
        return env

    def run_soak(self, *words, timeout=120, **more):
        return subprocess.run([str(self.soak), *words], env=self.env(**more), capture_output=True, text=True,
                              timeout=timeout)

    def calls(self):
        f = self.fake / "count"
        return int(f.read_text()) if f.exists() else 0

    def args_of(self, n):
        return (self.fake / f"args-{n}").read_text().splitlines()

    def table_rows(self, text):
        """The rows of the table in the output: lines that start with a run's number."""
        return [line.split() for line in text.splitlines() if re.match(r"^\d+ +\d+ ", line)]

    GAME = ("--game", "/some/folder")

    # ---- a series ----

    def test_three_clean_runs_give_three_rows_and_status_0(self):
        for n in (1, 2, 3):
            self.clean(n)
        r = self.run_soak("--pause", "1", "3", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 3)
        rows = self.table_rows(r.stdout)
        self.assertEqual([row[0] for row in rows], ["1", "2", "3"])
        self.assertIn("result: all 3 runs made, none failed", r.stdout)

    def test_the_numbers_are_the_ones_the_lines_give(self):
        # fps 60, 30, 90, 20, 100 a second: median 60, least 20; ms/frame made to be the slowest at
        # the fourth line, which is 3 seconds after the first (0.05 minutes) and well before any other
        # line. The menu line (12 draws, 3 fps, 333.3 ms) must not count in any figure.
        frames = world([(60, "16.7"), (30, "33.3"), (90, "11.1"), (20, "50.0"), (100, "10.0")])
        self.plan(1, frames=frames, rec=record(free=26500))
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        row = next(line for line in r.stdout.splitlines() if re.match(r"^1 +0 ", line))
        self.assertRegex(row, r"^1 +0 +30\.5 +5 +60 +20 +50 ms at 0\.1 min +26500 +none$")

    def test_two_logs_of_one_run_are_read_as_one(self):
        # a run that restarted leaves two logs: 40 and 80 fps in the first, 20 and 100 in the second
        self.plan(1, frames=world([(40, "25.0"), (80, "12.5")]), rec=record())
        (self.fake / "run-1" / "frames-2").write_text(world([(20, "50.0"), (100, "10.0")]))
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        row = next(line for line in r.stdout.splitlines() if re.match(r"^1 +0 ", line))
        self.assertRegex(row, r"^1 +0 +30\.5 +4 +60 +20 +")

    def test_a_stop_sign_in_run_2_of_5_ends_the_series_after_2(self):
        self.clean(1)
        self.plan(2, status=3, frames=world([(40, "25.0")]), rec=record(signs="Xid 13 (3 lines)", status=3))
        for n in (3, 4, 5):
            self.clean(n)
        r = self.run_soak("--pause", "1", "5", "30", *self.GAME)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 2, "no run starts after the one with the stop sign")
        self.assertEqual(len(self.table_rows(r.stdout)), 2)
        self.assertIn("result: stopped after run 2 of 5: a stop sign", r.stdout)
        self.assertIn("Xid 13 (3 lines)", r.stdout)

    def test_signs_in_the_record_stop_the_series_whatever_the_status(self):
        self.plan(1, status=0, frames=world([(40, "25.0")]), rec=record(signs="out of memory (1 lines)"))
        self.clean(2)
        r = self.run_soak("--pause", "1", "2", "30", *self.GAME)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 1)

    def test_another_failure_of_the_launcher_ends_the_series_too_and_says_the_status(self):
        self.clean(1)
        self.plan(2, status=7, frames=world([(40, "25.0")]), rec=record(status=7))
        self.clean(3)
        r = self.run_soak("--pause", "1", "3", "30", *self.GAME)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 2)
        self.assertIn("stopped after run 2 of 3: the launcher ended it with status 7", r.stdout)

    def test_a_launcher_that_leaves_no_folder_ends_it_with_its_status(self):
        self.plan(1, status=2, frames=None, rec=None, no_line=True)
        r = self.run_soak("--pause", "1", "3", "30", *self.GAME)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 1)
        self.assertIn("the launcher ended it with status 2", r.stdout)
        self.assertIn("named no log folder", r.stderr)

    def test_a_clean_run_without_a_record_stops_the_series(self):
        self.plan(1, frames=world([(40, "25.0")]), rec=None)
        r = self.run_soak("--pause", "1", "2", "30", *self.GAME)
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertEqual(self.calls(), 1)

    # ---- what the launcher is given ----

    def test_the_options_are_passed_on_untouched_and_the_soaks_are_added(self):
        self.clean(1)
        options = ["--game", "/some folder/with spaces", "--res", "4k", "--set", "VICTORY_X=1 2", "--no-rr", "--speed", "3"]
        r = self.run_soak("--pause", "1", "1", "45", *options)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = self.args_of(1)
        self.assertEqual(got[:len(options)], options)
        self.assertEqual(got[len(options):], ["--close-on-fault", "--minutes", "45", "--set", "VICTORY_AUTOPILOT=1"])

    def test_the_layers_switches_of_the_shell_are_not_the_soaks_to_hand_on(self):
        # (the launcher clears them itself; the soak must not add its own beside --set)
        self.clean(1)
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME, VICTORY_LEFT_OVER="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("VICTORY_AUTOPILOT", (self.fake / "env-1").read_text().replace("VICTORY_LEFT_OVER", ""))

    def test_what_it_sets_itself_is_refused_where_the_caller_gives_it(self):
        for extra in (("--close-on-fault",), ("--minutes", "5"), ("--set", "VICTORY_AUTOPILOT=0"),
                      ("--set", "VICTORY_Y=1", "--set", "VICTORY_AUTOPILOT=1"), ("--tool", "config"), ("--dry-run",),
                      ("--precompile",), ("--help",)):
            r = self.run_soak("2", "30", *self.GAME, *extra)
            self.assertEqual(r.returncode, 2, f"{extra}: {r.stdout}{r.stderr}")
            self.assertIn("soak-proton:", r.stderr)
        self.assertEqual(self.calls(), 0, "nothing was started")

    def test_a_set_of_another_switch_is_fine(self):
        self.clean(1)
        self.assertEqual(self.run_soak("--pause", "1", "1", "30", *self.GAME, "--set", "VICTORY_Y=1").returncode, 0)

    def test_what_cannot_work_is_refused_at_the_start(self):
        cases = {
            "no runs": (["0", "30", *self.GAME], 2),
            "no minutes": (["2", "0", *self.GAME], 2),
            "too many minutes": (["2", "1441", *self.GAME], 2),
            "not a number": (["two", "30", *self.GAME], 2),
            "leading zero": (["2", "030", *self.GAME], 2),
            "one number": (["2"], 2),
            "no game": (["2", "30", "--res", "4k"], 2),
            "a pause that is not": (["--pause", "soon", "2", "30", *self.GAME], 2),
            "a pause too long": (["--pause", "3601", "2", "30", *self.GAME], 2),
            "an option of the launcher in front": (["--res", "4k", "2", "30", *self.GAME], 2),
            "a table in a folder that is not there": (["--table", str(self.fake / "no" / "such" / "file"), "2", "30", *self.GAME], 2),
        }
        for name, (words, want) in cases.items():
            r = self.run_soak(*words)
            self.assertEqual(r.returncode, want, f"{name}: {r.stdout}{r.stderr}")
            self.assertIn("soak-proton:", r.stderr, name)
        self.assertEqual(self.calls(), 0)

    def test_no_launcher_beside_it_is_refused(self):
        self.launcher.unlink()
        r = self.run_soak("1", "30", *self.GAME)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no play-proton.sh beside", r.stderr)

    def test_no_summarizer_beside_it_is_refused(self):
        (self.scripts / "summarize-frame-log.py").unlink()
        r = self.run_soak("1", "30", *self.GAME)
        self.assertEqual(r.returncode, 2)
        self.assertIn("summarize-frame-log.py", r.stderr)

    # ---- the pause, the file, the log folder ----

    def test_the_pause_is_kept_between_runs_and_not_before_the_first(self):
        self.clean(1)
        self.clean(2)
        began = time.time()
        r = self.run_soak("--pause", "3", "2", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = [float(x) for x in (self.fake / "times-1").read_text().split()]
        second = [float(x) for x in (self.fake / "times-2").read_text().split()]
        self.assertGreaterEqual(second[0] - first[1], 2.9, "the second run starts only after the pause")
        self.assertLess(first[0] - began, 2.0, "and the first does not wait for one")

    def test_the_default_pause_is_two_minutes_and_ctrl_c_cuts_it_short(self):
        # not waited for: the series is interrupted in its pause by a signal to the whole group
        self.clean(1)
        self.clean(2)
        p = subprocess.Popen([str(self.soak), "2", "30", *self.GAME], env=self.env(), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        deadline = time.time() + 20
        while time.time() < deadline and self.calls() < 1:
            time.sleep(0.1)
        time.sleep(1.5)
        os.killpg(p.pid, signal.SIGINT)
        out, err = p.communicate(timeout=30)
        self.assertIn("resting 120 seconds before run 2", out)
        self.assertEqual(p.returncode, 130, out + err)
        self.assertEqual(self.calls(), 1)

    def test_the_table_is_appended_one_block_a_series(self):
        for n in (1, 2, 3, 4):
            self.clean(n)
        target = self.scratch / "table.txt"
        words = ["--pause", "1", "--table", str(target)]
        self.assertEqual(self.run_soak(*words, "2", "30", *self.GAME).returncode, 0)
        first = target.read_text()
        self.assertEqual(len(re.findall(r"^series ", first, re.M)), 1)
        # the second series takes the third and fourth plans
        (self.fake / "count").write_text("2")
        self.assertEqual(self.run_soak(*words, "2", "30", *self.GAME).returncode, 0)
        both = target.read_text()
        self.assertTrue(both.startswith(first), "what was there is kept as it was")
        self.assertEqual(len(re.findall(r"^series ", both, re.M)), 2)
        self.assertEqual(len(re.findall(r"^result: ", both, re.M)), 2)

    def test_without_a_name_the_table_goes_beside_the_logs(self):
        self.clean(1)
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("series ", (self.logs / "soak-table.txt").read_text())

    def test_the_table_says_the_date_the_commit_and_the_options_without_the_titles_folder(self):
        subprocess.run(["git", "init", "-q"], cwd=self.scripts.parent, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                       cwd=self.scripts.parent, check=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=self.scripts.parent, capture_output=True,
                              text=True, check=True).stdout.strip()
        self.clean(1)
        game = str(self.home / "a title's own folder")
        r = self.run_soak("--pause", "1", "1", "30", "--game", game, "--prefix", str(self.home / "prefix"), "--res", "4k")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.logs / "soak-table.txt").read_text()
        self.assertRegex(text, r"^series \d{4}-\d\d-\d\d \d\d:\d\d:\d\d, commit " + head)
        self.assertIn("options --game <the title's folder> --prefix ~/prefix --res 4k", text)
        self.assertNotIn("title's own", text)
        self.assertNotIn(str(self.home), text)
        self.assertIn("set by the soak: --close-on-fault --minutes 30 --set VICTORY_AUTOPILOT=1", text)

    def test_files_of_an_earlier_run_are_not_this_runs(self):
        self.logs.mkdir()
        old = self.logs / "run-record-29990101-000000.txt"
        old.write_text(record(signs="Xid 13 (9 lines)", free=1))
        older = self.logs / "victory-nvidia-play-29990101-000000-1.log"
        older.write_text(world([(1, "1000.0")]))
        for f in (old, older):
            os.utime(f, (1_600_000_000, 1_600_000_000))
        self.clean(1)
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Xid 13", r.stdout)
        row = next(line for line in r.stdout.splitlines() if re.match(r"^1 +0 ", line))
        self.assertRegex(row, r"^1 +0 +30\.5 +3 +60 +30 +33\.3 ms at .* 27000 +none$")

    def test_the_folder_is_the_one_the_launcher_names(self):
        # the stand-in's folder has spaces in its name and is nowhere the soak could guess
        self.clean(1)
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.table_rows(r.stdout)[0][2], "30.5")
        self.assertTrue((self.logs / "soak-table.txt").exists())

    def test_the_folder_is_the_last_line_the_launcher_printed_and_else_its_first(self):
        self.clean(1, flags=("start-elsewhere",))
        self.clean(2, flags=("only-start",))
        r = self.run_soak("--pause", "1", "2", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([row[0:3] for row in self.table_rows(r.stdout)], [["1", "0", "30.5"], ["2", "0", "30.5"]])

    def test_the_least_ram_free_is_the_least_the_record_has(self):
        self.plan(1, frames=world([(40, "25.0")]), rec=record(free=27000, later=1500))
        r = self.run_soak("--pause", "1", "1", "30", *self.GAME)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.table_rows(r.stdout)[0][-2], "1500")

    # ---- never ends a run ----

    def test_ctrl_c_on_the_soak_does_not_reach_the_run_and_ends_the_series_after_it(self):
        self.clean(1, sleep=3)
        self.clean(2)
        p = subprocess.Popen([str(self.soak), "--pause", "1", "2", "30", *self.GAME], env=self.env(), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        deadline = time.time() + 20
        while time.time() < deadline and not (self.fake / "in-run-1").exists():
            time.sleep(0.05)
        self.assertTrue((self.fake / "in-run-1").exists(), "the run did not start")
        # what a terminal does: the signal goes to every process of the group
        os.killpg(p.pid, signal.SIGINT)
        out, err = p.communicate(timeout=60)
        self.assertTrue((self.fake / "out-of-run-1").exists(), "the run was ended by the signal")
        self.assertEqual(p.returncode, 130, out + err)
        self.assertEqual(self.calls(), 1, "no run starts after Ctrl+C")
        self.assertEqual(len(self.table_rows(out)), 1)
        self.assertIn("interrupted", out)
        self.assertIn("series ", (self.logs / "soak-table.txt").read_text(), "the table is written")

    def test_the_script_has_no_way_to_end_a_run(self):
        code = [line.split("#")[0] for line in SOAK.read_text().splitlines() if not line.lstrip().startswith("#")]
        text = "\n".join(code)
        self.assertNotRegex(text, r"\bpkill\b|\bkillall\b|\btimeout\b|\bwineserver\b|\bwmctrl\b")
        self.assertEqual(re.findall(r"\bkill\b[^\n]*", text), ['kill -0 "$runner" 2>/dev/null; then'],
                         "the one kill is the test that a process is there: it sends nothing")

    def test_help_is_the_header_and_starts_nothing(self):
        r = self.run_soak("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Ends with:", r.stdout)
        self.assertIn("What it never does: end a run.", r.stdout)
        self.assertEqual(self.calls(), 0)

    def test_the_file_is_lf_and_executable(self):
        self.assertNotIn(b"\r", SOAK.read_bytes())
        self.assertTrue(SOAK.stat().st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
