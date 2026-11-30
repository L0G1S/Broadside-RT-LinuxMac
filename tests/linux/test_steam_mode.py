"""scripts/play-proton.sh --steam: the launcher as the wrapper of Steam's `%command%`, with stand-ins for Steam's command.

No Steam, no Proton, no title file and no card are used. What Steam would put in the place of %command% is
a small script that stands in for its runtime's entry point (it takes the words up to `--` away and runs the
rest, as `_v2-entry-point --verb=waitforexitandrun -- <command>` does) and one for Proton's `proton` (a verb
first, then what to run). They are the same shape as the real command line that docs/linux-proton.md describes;
that shape is an assumption until someone starts the title from a real Steam. umu-run is a stand-in that fails
the test where it is called. The helpers of test_play_proton.py (its folder of stand-in tools, its card and its
/proc, /sys and /dev) are borrowed by name, not subclassed, so that its tests are not run twice.
"""
import os
from pathlib import Path
import re
import subprocess
import unittest

import test_play_proton as tpp

SCRIPT = tpp.SCRIPT

# Proton's own script as far as the launcher meets it: `proton <verb> <program> <arguments...>`. With the verb
# `run` and reg.exe it writes down the prefix it was given by the environment (that is how Steam hands it on);
# any other start is what umu-run's stand-in does with the arguments (it writes down each one, and the
# environment, and leaves the request of a restart where the program does).
PROTON = "#!/usr/bin/env bash\nverb=$1; shift\n" + r"""if [[ $verb == run && $1 == reg.exe ]]; then
    printf '%s|%s|%s\n' "$STEAM_COMPAT_DATA_PATH" "$verb" "$*" >> "$FAKE/reg"; exit 0
fi
echo "$verb" >> "$FAKE/verbs"
""" + tpp.UMU.split("\n", 1)[1]

# the entry point of Steam's runtime: `<this> --verb=<v> -- <command...>` runs the command; what it was given is
# written down, one call a line, each word ended by a NUL byte
ENTRY = r"""#!/usr/bin/env bash
printf '%s\0' "$@" >> "$FAKE/entry-calls"; printf '\n' >> "$FAKE/entry-calls"
while [[ $# -gt 0 && $1 != -- ]]; do shift; done
shift
exec "$@"
"""

# a command that only writes down its arguments (NUL after each), for words no real command takes
RECORDER = r"""#!/usr/bin/env bash
printf '%s\0' "$@" > "$FAKE/argv-1"
env > "$FAKE/env"
echo done > "$FAKE/done"
"""

# umu-run where the title is started from Steam: it must not run
NO_UMU = "#!/usr/bin/env bash\necho called >> \"$FAKE/umu-called\"\nexit 97\n"

# systemd-inhibit that says it was called and runs what follows its options
INHIBIT = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE/inhibit-calls"
while [[ $1 == --* ]]; do shift; done
exec "$@"
"""


class SteamMode(unittest.TestCase):
    NVIDIA = tpp.PlayProton.NVIDIA
    AMD = tpp.PlayProton.AMD
    # the fixture of test_play_proton.py, by name; a rename there fails here at once
    for _name in ("tool", "card", "put", "memory", "swaps", "drm", "laptop", "kernel", "logs", "victory_folder"):
        locals()[_name] = getattr(tpp.PlayProton, _name)
    del _name

    def setUp(self):
        tpp.PlayProton.setUp(self)
        root = Path(self.tmp.name)
        # Steam's side: a library with Proton, a prefix of the game Steam has made, the runtime's entry point
        self.steam_dir = root / "steam"
        self.compat = self.steam_dir / "steamapps" / "compatdata" / "3000000001"
        self.sproton = self.steam_dir / "steamapps" / "common" / "Proton - Experimental"
        self.entry = self.steam_dir / "steamapps" / "common" / "SteamLinuxRuntime" / "_v2-entry-point"
        self.sproton.mkdir(parents=True)
        self.entry.parent.mkdir(parents=True)
        (self.compat / "pfx/drive_c/users/steamuser").mkdir(parents=True)
        self.script_file(self.sproton / "proton", PROTON)
        (self.sproton / "version").write_text("1 steams-stand-in-proton\n")
        self.script_file(self.entry, ENTRY)
        self.tool("umu-run", NO_UMU)
        self.tool("systemd-inhibit", INHIBIT)
        # Steam's %command%, as far as it is known (see the module's text): the entry point, its verb, --, Proton, its
        # verb, and the game's target, which is victory.exe
        self.words = [str(self.entry), "--verb=waitforexitandrun", "--", str(self.sproton / "proton"), "waitforexitandrun", str(self.victory)]

    def script_file(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def environment(self, **more):
        env = tpp.PlayProton.environment(self, **more)
        for name in ("GAMEID", "WINEPREFIX", "PROTONPATH", "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH"):
            env.pop(name, None)
        # what Steam has set before it runs the launch options' command
        env.update(STEAM_COMPAT_DATA_PATH=str(self.compat), STEAM_COMPAT_CLIENT_INSTALL_PATH=str(self.steam_dir),
                   SteamAppId="3000000001", SteamGameId="3000000001")
        env.update(more)
        return env

    def steam_command(self, *options, words=None, dry=False, dlss="off", steam=True):
        cmd = [str(SCRIPT)] + (["--steam"] if steam else []) + ["--game", str(self.game.parent)]
        if dlss:
            cmd += ["--dlss", dlss]
        cmd += list(options)
        if dry:
            cmd.append("--dry-run")
        return cmd + ["--"] + (self.words if words is None else list(words))

    def start(self, *options, words=None, dry=False, dlss="off", steam=True, env=None, **more):
        return subprocess.run(self.steam_command(*options, words=words, dry=dry, dlss=dlss, steam=steam),
                              env=self.environment(**more) if env is None else env, capture_output=True, text=True, timeout=60)

    def dry(self, *options, **more):
        r = self.start(*options, dry=True, **more)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def plain_dry(self, *options):
        """The same start without --steam, in the same prefix: the options' words as the launcher gives them."""
        cmd = [str(SCRIPT), "--game", str(self.game.parent), "--victory", str(self.victory), "--proton", str(self.proton),
               "--prefix", str(self.compat), "--runner", "umu", "--dlss", "off", *options, "--dry-run"]
        r = subprocess.run(cmd, env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    @staticmethod
    def lines(out, kind):
        return [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith(kind + " ")]

    def argv(self, run):
        return (self.fake / f"argv-{run}").read_bytes().split(b"\0")[:-1]

    def starts(self):
        f = self.fake / "runs"
        return int(f.read_text()) if f.exists() else 0

    def entry_calls(self):
        f = self.fake / "entry-calls"
        return [c.split(b"\0")[:-1] for c in f.read_bytes().split(b"\n")[:-1]] if f.exists() else []

    def nothing_ran(self):
        for name in ("runs", "umu-called", "entry-calls", "done", "args"):
            self.assertFalse((self.fake / name).exists(), name)

    def steam_logs(self):
        return self.compat / "pfx/drive_c/users/steamuser/AppData/Local/victory/logs"

    # ---- what is run ----

    def test_steams_words_are_run_with_the_arguments_of_a_start_and_none_of_umu_runs(self):
        r = self.start()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.fake / "umu-called").exists())
        # the entry point was given Steam's words as they were
        calls = self.entry_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:5], [w.encode() for w in self.words[1:]])
        self.assertEqual((self.fake / "verbs").read_text(), "waitforexitandrun\n")
        # Proton's program is victory.exe, then what a start without --steam gives it
        plain = self.lines(self.plain_dry(), "arg")
        self.assertEqual(self.argv(1), [a.encode() for a in [str(self.victory)] + plain[1:]])
        self.assertEqual(calls[0][5:], [a.encode() for a in plain[1:]], "Steam's words, then the arguments")
        self.assertEqual(self.argv(1)[1], b"play")
        # Steam's command is not asked of a shell: the start is one process under the launcher's own inhibitor
        self.assertIn("--what=idle:sleep", (self.fake / "inhibit-calls").read_text())
        self.assertIn(f"{self.entry} --verb=waitforexitandrun -- ", (self.fake / "inhibit-calls").read_text())
        self.assertEqual(self.starts(), 1)

    def test_the_environment_has_the_work_arounds_and_no_prefix_or_proton_of_the_launchers(self):
        r = self.start()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        env = dict(l.split("=", 1) for l in (self.fake / "env").read_text().splitlines() if "=" in l)
        for name, value in (("VKD3D_DISABLE_EXTENSIONS", "VK_NV_raw_access_chains"), ("VKD3D_CONFIG", "no_descriptor_heap"),
                            ("__GL_SHADER_DISK_CACHE", "1"), ("__GL_SHADER_DISK_CACHE_SIZE", "4294967295"),
                            ("VKD3D_FILTER_DEVICE_NAME", "A Card"), ("DXVK_FILTER_DEVICE_NAME", "A Card"),
                            ("PROTON_LOG", "0"), ("WINEDEBUG", "-all")):
            self.assertEqual(env.get(name), value, name)
        self.assertEqual(env["__GL_SHADER_DISK_CACHE_PATH"], str(Path(self.tmp.name) / ".cache/victory-proton/nvidia"))
        # what Steam set is as Steam set it; nothing the launcher chooses is there
        self.assertEqual(env["STEAM_COMPAT_DATA_PATH"], str(self.compat))
        self.assertEqual(env["STEAM_COMPAT_CLIENT_INSTALL_PATH"], str(self.steam_dir))
        self.assertEqual(env["SteamAppId"], "3000000001")
        for name in ("GAMEID", "WINEPREFIX", "PROTONPATH"):
            self.assertNotIn(name, env)
        out = self.dry()
        names = [l.split("=", 1)[0] for l in self.lines(out, "env")]
        self.assertIn("VKD3D_CONFIG", names)
        for name in ("GAMEID", "WINEPREFIX", "PROTONPATH", "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH"):
            self.assertNotIn(name, names)
        self.assertEqual(self.lines(self.plain_dry(), "env")[:3], [f"GAMEID=umu-default", f"WINEPREFIX={self.compat}", f"PROTONPATH={self.proton}"],
                         "a start without --steam sets them, so the absence above is the mode's")

    def test_a_trailing_slash_of_the_prefix_is_not_a_second_prefix(self):
        out = self.dry(STEAM_COMPAT_DATA_PATH=str(self.compat) + "/")
        self.assertEqual(self.lines(out, "restart request:")[0], self.lines(self.dry(), "restart request:")[0])

    def test_victory_exe_is_the_last_word_and_where_it_is_not_a_file_the_usual_places_are_looked_in_with_a_warning(self):
        beside = self.game.parent / "victory.exe"
        beside.write_text("placeholder")
        words = self.words[:-1] + ["Z:\\steam gives no file"]
        r = self.start(words=words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the last word of Steam's command is no file", r.stderr)
        self.assertEqual(self.entry_calls()[0][4], b"Z:\\steam gives no file", "the command is run as it was")
        record = next(self.steam_logs().glob("run-record-*.txt")).read_text()
        self.assertIn("victory.exe sha256 ", record)
        # without the file anywhere, nothing is run
        beside.unlink()
        for name in ("runs", "entry-calls", "done", "args"):
            (self.fake / name).unlink(missing_ok=True)
        r = self.start(words=words)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no victory.exe", r.stderr)
        self.nothing_ran()

    def test_each_hostile_word_of_steams_command_arrives_whole_and_runs_nothing(self):
        hostile = [w.replace("@", self.tmp.name) for w in tpp.PlayProton.HOSTILE]
        hostile += ["--steam", "--dry-run", "--game", "--prefix", "%command%", "--"]
        rec = Path(self.tmp.name) / "a recorder"
        self.script_file(rec, RECORDER)
        words = [str(rec)] + hostile + [str(self.victory)]
        r = self.start(words=words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = self.argv(1)
        self.assertEqual(got[: len(hostile) + 1], [w.encode() for w in hostile + [str(self.victory)]])
        self.assertEqual(got[len(hostile) + 1], b"play", "and the start's arguments come after them")
        self.assertEqual([p.name for p in Path(self.tmp.name).glob("pwned*")], [], "nothing was run from a word")
        self.assertFalse((self.fake / "umu-called").exists())
        # a --dry-run among them is Steam's word: the start was made
        self.assertTrue((self.fake / "done").exists())

    def test_a_leading_dash_as_the_first_word_is_the_commands_and_not_an_option(self):
        # `-rf` is a command that is not there: it is not found, and not read as an option of the launcher
        r = self.start(words=["-rf", str(self.victory)])
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.fake / "done").exists())
        self.assertFalse((self.fake / "umu-called").exists())

    # ---- the prefix is Steam's ----

    def test_the_places_that_depend_on_the_prefix_follow_steams(self):
        victory = self.compat / "pfx/drive_c/users/steamuser/AppData/Local/victory"
        victory.mkdir(parents=True)
        # the log folder, and the record in it
        r = self.start()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(list((victory / "logs").glob("run-record-*.txt"))), 1)
        self.assertEqual(len(list((victory / "logs").glob("kernel-*.txt"))), 1)
        self.assertIn(f"the run's record and log: {victory / 'logs'}", r.stdout)
        record = next((victory / "logs").glob("run-record-*.txt")).read_text()
        self.assertIn("prefix ~/steam/steamapps/compatdata/3000000001 (STEAM_COMPAT_DATA_PATH, Steam's)", record)
        self.assertIn("runner steam", record)
        self.assertIn("proton 1 steams-stand-in-proton", record, "read from Steam's own proton word")
        self.assertNotIn(self.tmp.name, record)
        self.assertFalse(self.prefix.exists(), "the launcher's own prefix is not made")
        # the settings file (--amd takes NVIDIA's rows out of it)
        f = victory / "victory-settings.txt"
        f.write_bytes(b"VICTORY_MENU_DLSS=1\nVICTORY_MENU_FPS=60\n")
        r = self.start("--amd", dlss=None)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(f.read_bytes(), b"VICTORY_MENU_FPS=60\n")
        # --fetch is asked for the prefix's pfx, and the request's name is made from Steam's prefix
        out = self.dry("--fetch", dlss="quality")
        calls = [l for l in out.splitlines() if l.startswith("fetch call: ")]
        self.assertEqual(len(calls), 1, out)
        self.assertIn("get-nvidia-dlss.sh ", calls[0])
        self.assertTrue(calls[0].endswith(f" {self.compat}/pfx"), calls[0])
        self.assertEqual(self.lines(out, "restart request:"), self.lines(self.plain_dry(), "restart request:"), "the same place as for the same prefix without --steam")
        other = self.dry(STEAM_COMPAT_DATA_PATH=str(self.compat.parent / "another"))
        self.assertNotEqual(self.lines(out, "restart request:"), self.lines(other, "restart request:"))

    def test_the_input_method_is_set_through_steams_command_in_steams_prefix(self):
        self.assertEqual(self.start().returncode, 0)
        self.assertFalse((self.fake / "reg").exists(), "only where it is asked for")
        for name in ("runs", "entry-calls", "verbs"):
            (self.fake / name).unlink()
        r = self.start("--no-input-method")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{self.compat}|run|reg.exe add HKCU\\Software\\Wine\\X11 Driver /v UseXIM /t REG_SZ /d N /f", (self.fake / "reg").read_text())
        calls = self.entry_calls()
        self.assertEqual(len(calls), 2, "the setting, then the title")
        self.assertEqual(calls[0][:4], [b"--verb=waitforexitandrun", b"--", str(self.sproton / "proton").encode(), b"run"])
        self.assertEqual(calls[1][:5], [w.encode() for w in self.words[1:]])
        self.assertFalse((self.fake / "umu-called").exists())

    def test_without_a_proton_word_the_input_method_is_said_not_to_be_set(self):
        rec = Path(self.tmp.name) / "wrapper"
        self.script_file(rec, "#!/usr/bin/env bash\nprintf '%s\\0' \"$@\" > \"$FAKE/argv-1\"\n")
        r = self.start("--no-input-method", words=[str(rec), str(self.victory)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("--no-input-method: Steam's command has no proton word", r.stderr)
        self.assertFalse((self.fake / "reg").exists())

    def test_a_prefix_steam_has_not_made_is_refused_and_nothing_is_made_in_it(self):
        import shutil
        shutil.rmtree(self.compat / "pfx")
        r = self.start()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("Steam's prefix is not made yet", r.stderr)
        self.assertIn("start the game once from Steam", r.stderr)
        self.assertEqual(sorted(p.name for p in self.compat.iterdir()), [])
        self.nothing_ran()
        # a dry run says what it would do, and makes nothing either
        out = self.dry()
        self.assertEqual(sorted(p.name for p in self.compat.iterdir()), [])
        self.assertIn(f"prefix {self.compat}, Steam's", out)

    # ---- the refusals ----

    def refused(self, r, *words):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        for w in words:
            self.assertIn(w, r.stderr)
        self.nothing_ran()
        self.assertFalse(self.prefix.exists())

    def test_what_steam_chooses_is_refused_with_a_sentence(self):
        for option, value in (("--prefix", str(self.prefix)), ("--proton", str(self.proton)), ("--runner", "umu"), ("--runner", "proton"),
                              ("--victory", str(self.victory))):
            r = self.start(option, value)
            self.refused(r, f"no {option} with --steam", "chooses what Steam chooses")
            r = self.start(option, value, dry=True)
            self.refused(r, f"no {option} with --steam")

    def test_a_terminals_modes_are_refused_with_steam(self):
        self.refused(self.start("--precompile"), "no --precompile with --steam")
        self.refused(self.start("--precompile", "all"), "no --precompile with --steam")
        r = subprocess.run([str(SCRIPT), "--steam", "--game", str(self.game.parent), "--tool", "config"], env=self.environment(),
                           capture_output=True, text=True, timeout=60)
        self.refused(r, "no --tool with --steam")

    def test_no_prefix_in_steams_environment_is_refused_and_says_how_the_launch_options_must_look(self):
        env = self.environment()
        env.pop("STEAM_COMPAT_DATA_PATH")
        self.refused(self.start(env=env), "STEAM_COMPAT_DATA_PATH is not set", "-- %command%", "--steam --game <the title's folder>")
        env["STEAM_COMPAT_DATA_PATH"] = ""
        self.refused(self.start(env=env, dry=True), "STEAM_COMPAT_DATA_PATH is not set")
        env["STEAM_COMPAT_DATA_PATH"] = "relative/compatdata"
        self.refused(self.start(env=env), "not an absolute path")

    def test_no_words_after_the_double_dash_is_refused_and_says_how_the_launch_options_must_look(self):
        self.refused(self.start(words=[]), "no command after --", "-- %command%")
        r = subprocess.run([str(SCRIPT), "--steam", "--game", str(self.game.parent)], env=self.environment(), capture_output=True, text=True, timeout=60)
        self.refused(r, "no command after --", "-- %command%")
        self.refused(self.start(words=["%command%"]), "which Steam did not replace")

    def test_the_double_dash_is_steams_alone(self):
        r = self.start(steam=False)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("is for --steam", r.stderr)
        self.nothing_ran()

    def test_the_title_is_still_asked_for(self):
        cmd = [str(SCRIPT), "--steam", "--"] + self.words
        r = subprocess.run(cmd, env=self.environment(), capture_output=True, text=True, timeout=60)
        self.refused(r, "--game is missing")

    # ---- dry run and check ----

    def test_a_dry_run_says_what_it_would_run_and_set_and_starts_nothing(self):
        before = sorted(str(p) for p in Path(self.tmp.name).rglob("*"))
        out = self.dry("--set", "VICTORY_X=1 2")
        self.assertEqual(self.lines(out, "arg")[: len(self.words)], self.words)
        self.assertEqual(self.lines(out, "arg")[len(self.words)], "play")
        self.assertEqual(self.lines(out, "arg")[-1], "VICTORY_X=1 2")
        self.assertIn("run Steam's command, the first 6 arg lines", out)
        self.assertTrue(any(l.startswith("VKD3D_CONFIG=") for l in self.lines(out, "env")))
        self.assertEqual(self.lines(out, "arg")[len(self.words):], self.lines(self.plain_dry("--set", "VICTORY_X=1 2"), "arg")[1:])
        self.nothing_ran()
        self.assertEqual(sorted(str(p) for p in Path(self.tmp.name).rglob("*")), before, "nothing is made")

    def test_check_works_with_steam_and_runs_nothing_of_steams(self):
        cmd = self.steam_command("--check", dry=False)
        r = subprocess.run(cmd, env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("Proton, its runtime and the prefix", r.stdout)
        self.assertIn("is not run", r.stdout)
        self.assertIn("0 would refuse a start", r.stdout)
        self.nothing_ran()
        # --check without --game is of the PC alone, here too
        cmd = [str(SCRIPT), "--steam", "--check", "--"] + self.words
        r = subprocess.run(cmd, env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.nothing_ran()

    # ---- the record, the kernel's log, the restart ----

    def test_a_stop_sign_in_the_kernels_log_fails_a_start_from_steam_as_well(self):
        self.kernel("host kernel: NVRM: Xid (PCI:0000:05:00): 13, pid=1, name=main, Graphics SM\n")
        r = self.start()
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("Xid 13 (1 lines)", r.stdout)
        self.assertIn("stop signs Xid 13", next(self.steam_logs().glob("run-record-*.txt")).read_text())
        self.assertEqual(self.run_status(7), 7, "a status of its own is kept")

    def run_status(self, status):
        return self.start(FAKE_STATUS=str(status)).returncode

    def test_the_watcher_looks_for_the_window_of_the_target_steam_named(self):
        (self.fake / "windows-opened").write_text("0x01 0 %OURS% host the title\n")
        r = self.start("--minutes", "1", FAKE_CLOCK_SPEED="120", FAKE_SLEEP="8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("asked the window 0x01 to close", r.stdout)
        self.assertEqual((self.fake / "closed").read_text(), "0x01\n")

    def request_path(self):
        out = self.dry()
        return Path(re.search(r"^restart request: (\S+) \(the program is given (Z:\S+)\)$", out, re.M)[1])

    def carried(self, *more):
        win = "Z:" + str(self.request_path()).replace("/", "\\")
        return ("play", "Z:\\a folder\\game.exe", "--restarted", "--res", "1440", "--set", "VICTORY_ORDERLY_END=1",
                "--set", "VICTORY_RESTART_FILE=" + win) + more

    def test_a_restart_the_menu_asks_for_runs_steams_command_again_with_the_requests_arguments(self):
        args = list(self.carried("--set", "VICTORY_X=a b", "--", "$(touch %s/pwned)" % self.tmp.name))
        (self.fake / "request-1").write_bytes(tpp.a_request(args=args))
        r = self.start(FAKE_LINGER="3")
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertFalse((self.fake / "umu-called").exists())
        # the program of the second start is victory.exe, with the request's arguments and nothing of the first start's own
        self.assertEqual(self.argv(2), [str(self.victory).encode()] + [a.encode() for a in args])
        # and Steam's command, as it was, started it
        calls = self.entry_calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][:5], [w.encode() for w in self.words[1:]])
        self.assertEqual(calls[1][:5], calls[0][:5])
        self.assertEqual(calls[1][5:], [a.encode() for a in args])
        self.assertIn("starting again (start 2; its log goes to ", r.stdout)
        self.assertEqual(r.stdout.count("ended with status 0"), 2)
        self.assertEqual([p.name for p in Path(self.tmp.name).glob("pwned*")], [])
        record = next(self.steam_logs().glob("run-record-*.txt")).read_text()
        self.assertIn("restart 1 ", record)
        self.assertIn("restart argument --restarted", record)

    def test_without_a_request_steams_command_is_run_once(self):
        r = self.start(FAKE_LINGER="1")
        self.assertEqual((r.returncode, self.starts()), (0, 1), r.stdout + r.stderr)
        self.assertEqual(len(self.entry_calls()), 1)
        self.assertNotIn("not starting again", r.stdout)

    # ---- without the option, nothing changes ----

    def test_without_the_option_a_start_is_as_it_was(self):
        for name in ("umu-run",):
            self.tool(name, tpp.UMU)
        cmd = [str(SCRIPT), "--game", str(self.game.parent), "--victory", str(self.victory), "--proton", str(self.proton),
               "--prefix", str(self.prefix), "--runner", "umu", "--dlss", "off"]
        # Steam's variables in the shell change nothing: the prefix is the one asked for
        r = subprocess.run(cmd, env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.fake / "args").read_text().splitlines()[:2], [str(self.victory), "play"])
        env = dict(l.split("=", 1) for l in (self.fake / "env").read_text().splitlines() if "=" in l)
        self.assertEqual((env["GAMEID"], env["WINEPREFIX"], env["PROTONPATH"]), ("umu-default", str(self.prefix), str(self.proton)))
        self.assertTrue((self.prefix / "pfx/drive_c").is_dir(), "its own prefix is made, as before")
        self.assertEqual(len(list(self.logs().glob("run-record-*.txt"))), 1)
        self.assertFalse((self.compat / "pfx/drive_c/users/steamuser/AppData").exists(), "Steam's is left alone")

    def test_without_the_option_what_steam_chooses_is_still_an_option(self):
        out = self.plain_dry()
        self.assertEqual(self.lines(out, "run"), ["umu-run"])
        self.assertEqual(self.lines(out, "arg")[:2], [str(self.victory), "play"])

    def test_without_the_option_a_restart_is_victory_exe_again(self):
        self.tool("umu-run", tpp.UMU)
        cmd = [str(SCRIPT), "--game", str(self.game.parent), "--victory", str(self.victory), "--proton", str(self.proton),
               "--prefix", str(self.prefix), "--runner", "umu", "--dlss", "off"]
        dry = subprocess.run(cmd + ["--dry-run"], env=self.environment(), capture_output=True, text=True, timeout=60).stdout
        path = Path(re.search(r"^restart request: (\S+) ", dry, re.M)[1])
        args = ("play", "Z:\\a folder\\game.exe", "--restarted", "--set", "VICTORY_RESTART_FILE=Z:" + str(path).replace("/", "\\"))
        (self.fake / "request-1").write_bytes(tpp.a_request(args=args))
        r = subprocess.run(cmd, env=self.environment(FAKE_LINGER="3"), capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, self.starts()), (0, 2), r.stdout + r.stderr)
        self.assertEqual(self.argv(2), [str(self.victory).encode()] + [a.encode() for a in args])
        self.assertEqual(self.argv(1)[0], str(self.victory).encode())

    def test_without_the_option_the_double_dash_and_the_options_of_the_mode_are_refused_or_unknown(self):
        r = self.start(steam=False, words=["x"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("is for --steam", r.stderr)
        r = subprocess.run([str(SCRIPT), "--no-such-option"], env=self.environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not an option", r.stderr)


if __name__ == "__main__":
    unittest.main()
