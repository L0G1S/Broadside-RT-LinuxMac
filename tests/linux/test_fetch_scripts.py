"""scripts/get-nvidia-dlss.sh, get-amd-fsr.sh and get-dxc.sh, with no network at all.

A folder of the test's own stands for each vendor's server (VICTORY_FETCH_MIRROR), holding files made
here from bytes the test makes up: nothing of any vendor's is used or needed. A stand-in `curl`, first
in the scripts' PATH, writes down every address it is asked for and fails loudly on any that is not
inside that folder, so a test that reached out would fail instead of reaching out. The two scripts that
pin SHA-256 values (FSR, DXC) are run as copies in which each pinned value is replaced by the hash of
the test's own bytes, since nobody can make bytes that match a vendor's hash; a test holds the pinned
values of each script against its .ps1 counterpart, so what is pinned is the same.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
REAL_CURL = shutil.which("curl")

# Takes the address (the last word), writes it to $FETCH_LOG, and runs the real curl only for an
# address under $FETCH_ROOT (the test's own folder, as a file:// address). Any other address is
# something a test must not reach: it fails with a status no real curl gives.
CURL = r"""#!/usr/bin/env bash
url=${@: -1}
printf '%s\n' "$url" >> "$FETCH_LOG"
case $url in
    "file://$FETCH_ROOT"/*) exec "$REAL_CURL" "$@" ;;
esac
echo "stand-in curl: the test reached for $url, which is not under $FETCH_ROOT" >&2
exit 99
"""

PREFIX_USER = "drive_c/users/steamuser"
DLSS_DEST = PREFIX_USER + "/AppData/Local/victory/nvidia-sdk/Streamline"
FSR_DEST = PREFIX_USER + "/AppData/Local/victory/amd-fidelityfx"
EIGHT = [
    "sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "sl.dlss_g.dll",
    "sl.reflex.dll", "sl.pcl.dll", "nvngx_dlss.dll", "nvngx_dlssg.dll",
]
RR = ["sl.dlss_d.dll", "nvngx_dlssd.dll"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_zip(path, members):
    """members: (name, bytes) pairs, written under exactly these names."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)


def pinned(text):
    """Every 64-digit hash in a script, lower case."""
    return sorted(h.lower() for h in re.findall(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])", text))


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fetch-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.mirror = self.tmp / "mirror"
        self.mirror.mkdir()
        self.work = self.tmp / "work"  # TMPDIR of the scripts: what they leave behind shows here
        self.work.mkdir()
        self.prefix = self.tmp / "prefix"
        (self.prefix / PREFIX_USER).mkdir(parents=True)
        stand = self.tmp / "stand-in"
        stand.mkdir()
        (stand / "curl").write_text(CURL)
        (stand / "curl").chmod(0o755)
        self.log = self.tmp / "curl.log"
        self.log.write_text("")
        self.copies = self.tmp / "copies"
        self.copies.mkdir()
        self.env = {
            "PATH": f"{stand}:{os.environ['PATH']}",
            "HOME": str(self.tmp / "home"),
            "TMPDIR": str(self.work),
            "FETCH_LOG": str(self.log),
            "FETCH_ROOT": str(self.mirror),
            "REAL_CURL": REAL_CURL,
            "LC_ALL": "C",
        }

    def run_script(self, script, *args, mirror=True, expect=0):
        env = dict(self.env)
        if mirror:
            env["VICTORY_FETCH_MIRROR"] = str(self.mirror)
        p = subprocess.run(
            ["bash", str(script), *map(str, args)], env=env, text=True, capture_output=True, timeout=120
        )
        self.assertEqual(p.returncode == 0, expect == 0, f"status {p.returncode}\n{p.stdout}\n{p.stderr}")
        if expect:
            self.assertEqual(p.returncode, expect, f"{p.stdout}\n{p.stderr}")
        return p

    def asked(self):
        return [l for l in self.log.read_text().splitlines() if l]

    def copy_with(self, name, swaps):
        """A copy of scripts/<name> with each pinned hash in `swaps` replaced (each must occur once)."""
        text = (SCRIPTS / name).read_text()
        for old, new in swaps.items():
            self.assertEqual(text.count(old), 1, f"{old} is not pinned exactly once in {name}")
            text = text.replace(old, new)
        out = self.copies / name
        out.write_text(text)
        return out

    def listing(self, root):
        return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*"))

    def nothing_left_over(self):
        self.assertEqual(list(self.work.iterdir()), [], "a script left its working folder behind")


class Pinned(Fetch):
    def test_fsr_pins_what_the_ps1_pins(self):
        ps1 = pinned((SCRIPTS / "get-amd-fsr.ps1").read_text())
        self.assertEqual(len(ps1), 2)
        self.assertEqual(pinned((SCRIPTS / "get-amd-fsr.sh").read_text()), ps1)
        self.assertIn("v2.4.0", (SCRIPTS / "get-amd-fsr.ps1").read_text())
        self.assertIn("tag=v2.4.0", (SCRIPTS / "get-amd-fsr.sh").read_text())

    def test_dxc_pins_what_the_ps1_pins(self):
        ps1 = pinned((SCRIPTS / "get-dxc.ps1").read_text())
        self.assertEqual(len(ps1), 3)
        self.assertEqual(pinned((SCRIPTS / "get-dxc.sh").read_text()), ps1)
        self.assertIn("'1.8.2505.32'", (SCRIPTS / "get-dxc.ps1").read_text())
        self.assertIn("version=1.8.2505.32", (SCRIPTS / "get-dxc.sh").read_text())

    def test_dlss_default_tag_is_the_ps1s(self):
        tag = re.search(r"StreamlineTag = '(v[\d.]+)'", (SCRIPTS / "get-nvidia-sdks.ps1").read_text()).group(1)
        self.assertIn(f"tag=${{args[1]:-{tag}}}", (SCRIPTS / "get-nvidia-dlss.sh").read_text())

    def test_dlss_ray_reconstruction_files_are_the_ps1s(self):
        ps1 = (SCRIPTS / "get-nvidia-sdks.ps1").read_text()
        self.assertIn("'sl.dlss_d.dll', 'nvngx_dlssd.dll'", ps1)
        self.assertIn("rr_dlls=(sl.dlss_d.dll nvngx_dlssd.dll)", (SCRIPTS / "get-nvidia-dlss.sh").read_text())


class Fsr(Fetch):
    LOADER = "amd_fidelityfx_loader_dx12.dll"
    FRAMEGEN = "amd_fidelityfx_framegeneration_dx12.dll"

    def setUp(self):
        super().setUp()
        self.loader = b"loader bytes made by the test"
        self.framegen = b"frame generation bytes made by the test"
        order = re.findall(r"\[(amd_\w+\.dll)\]=([0-9a-f]{64})", (SCRIPTS / "get-amd-fsr.sh").read_text())
        self.script = self.copy_with("get-amd-fsr.sh", {
            dict(order)[self.LOADER]: sha(self.loader),
            dict(order)[self.FRAMEGEN]: sha(self.framegen),
        })
        self.dest = self.prefix / FSR_DEST

    def serve(self, loader=None, framegen=None, licence=b"AMD's licence, made by the test\n"):
        (self.mirror / self.LOADER).write_bytes(self.loader if loader is None else loader)
        (self.mirror / self.FRAMEGEN).write_bytes(self.framegen if framegen is None else framegen)
        if licence is not None:
            (self.mirror / "license.md").write_bytes(licence)

    def test_the_right_files_land_where_victory_looks(self):
        self.serve()
        p = self.run_script(self.script, self.prefix)
        self.assertEqual((self.dest / self.LOADER).read_bytes(), self.loader)
        self.assertEqual((self.dest / self.FRAMEGEN).read_bytes(), self.framegen)
        self.assertEqual((self.dest / "amd-fidelityfx-license.md").read_bytes(), b"AMD's licence, made by the test\n")
        self.assertEqual(self.listing(self.dest), sorted([self.LOADER, self.FRAMEGEN, "amd-fidelityfx-license.md"]))
        self.assertIn(f"licence: {self.dest}/amd-fidelityfx-license.md", p.stdout)
        self.assertIn(self.LOADER, p.stdout)
        self.assertEqual(len(self.asked()), 3)
        self.nothing_left_over()

    def test_a_wrong_file_is_refused_and_nothing_is_left(self):
        self.serve(framegen=b"not the file")
        p = self.run_script(self.script, self.prefix, expect=1)
        self.assertIn("not the file this build was tested with", p.stderr)
        self.assertFalse(self.dest.exists(), self.listing(self.prefix))
        self.nothing_left_over()

    def test_a_bad_pair_does_not_replace_a_good_file(self):
        self.dest.mkdir(parents=True)
        (self.dest / self.LOADER).write_bytes(b"an older loader the user has")
        self.serve(framegen=b"not the file")
        self.run_script(self.script, self.prefix, expect=1)
        self.assertEqual((self.dest / self.LOADER).read_bytes(), b"an older loader the user has")
        self.assertEqual(self.listing(self.dest), [self.LOADER])
        self.nothing_left_over()

    def test_files_already_there_are_not_fetched_again(self):
        self.dest.mkdir(parents=True)
        (self.dest / self.LOADER).write_bytes(self.loader)
        (self.dest / self.FRAMEGEN).write_bytes(self.framegen)
        self.serve()
        p = self.run_script(self.script, self.prefix)
        self.assertEqual(p.stdout.count("already there"), 2)
        self.assertFalse([a for a in self.asked() if a.endswith(".dll")], self.asked())

    def test_only_the_missing_file_is_fetched(self):
        self.dest.mkdir(parents=True)
        (self.dest / self.LOADER).write_bytes(self.loader)
        self.serve()
        self.run_script(self.script, self.prefix)
        dlls = [a for a in self.asked() if a.endswith(".dll")]
        self.assertEqual([a.rsplit("/", 1)[1] for a in dlls], [self.FRAMEGEN])
        self.assertEqual((self.dest / self.FRAMEGEN).read_bytes(), self.framegen)

    def test_a_missing_licence_stops_nothing(self):
        self.serve(licence=None)
        p = self.run_script(self.script, self.prefix)
        self.assertIn("licence text could not be fetched", p.stdout)
        self.assertTrue((self.dest / self.LOADER).is_file())

    def test_without_a_mirror_it_asks_amd_and_the_test_stops_it(self):
        p = self.run_script(REPO / "scripts/get-amd-fsr.sh", self.prefix, mirror=False, expect=99)
        base = "https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/v2.4.0/Kits/FidelityFX"
        self.assertEqual(self.asked(), [f"{base}/signedbin/{self.LOADER}"])
        self.assertIn("stand-in curl", p.stderr)
        self.assertFalse(self.dest.exists())
        self.nothing_left_over()

    def test_a_prefix_without_drive_c_is_refused(self):
        self.run_script(self.script, self.tmp / "nothing", expect=2)


class Dxc(Fetch):
    def setUp(self):
        super().setUp()
        self.compiler = b"compiler bytes made by the test"
        self.signer = b"signer bytes made by the test"
        self.version = "1.8.2505.32"
        self.nupkg = self.mirror / f"microsoft.direct3d.dxc.{self.version}.nupkg"
        text = (SCRIPTS / "get-dxc.sh").read_text()
        self.old = dict(re.findall(r"\[(dx\w+\.dll)\]=([0-9a-f]{64})", text))
        self.old_package = re.search(r"^package=([0-9a-f]{64})", text, re.M).group(1)
        self.dest = self.tmp / "release"
        self.members = [
            ("[Content_Types].xml", b"<Types/>"),
            ("build/native/bin/x64/dxcompiler.dll", self.compiler),
            ("build/native/bin/x64/dxil.dll", self.signer),
            ("build/native/bin/x86/dxil.dll", b"the other architecture"),
            ("LICENSE-MS.txt", b"Microsoft's licence, made by the test\n"),
            ("LICENSE-LLVM.txt", b"the LLVM licence, made by the test\n"),
        ]

    def make(self, members=None, compiler=None, signer=None):
        """Writes the package and returns the script whose pinned hashes are the test's own."""
        members = self.members if members is None else members
        make_zip(self.nupkg, members)
        return self.copy_with("get-dxc.sh", {
            self.old["dxcompiler.dll"]: sha(self.compiler if compiler is None else compiler),
            self.old["dxil.dll"]: sha(self.signer if signer is None else signer),
            self.old_package: sha(self.nupkg.read_bytes()),
        })

    def test_the_right_files_land_beside_the_program(self):
        script = self.make()
        p = self.run_script(script, self.dest)
        self.assertEqual((self.dest / "dxcompiler.dll").read_bytes(), self.compiler)
        self.assertEqual((self.dest / "dxil.dll").read_bytes(), self.signer)
        self.assertEqual(
            self.listing(self.dest),
            ["dxcompiler.dll", "dxil.dll", "microsoft-dxc-license.txt", "microsoft-dxc-llvm-license.txt"],
        )
        self.assertIn("Microsoft's licence", (self.dest / "microsoft-dxc-license.txt").read_text())
        self.assertIn(f"in {self.dest} (licences: microsoft-dxc-license.txt", p.stdout)
        self.assertEqual(len(self.asked()), 1)
        self.nothing_left_over()

    def test_the_default_folder_is_the_cross_builds(self):
        text = (SCRIPTS / "get-dxc.sh").read_text()
        self.assertIn('target/x86_64-pc-windows-msvc/release', text)
        self.assertIn("x86_64-pc-windows-msvc/release/victory.exe", (SCRIPTS / "play-proton.sh").read_text())

    def test_a_wrong_package_is_refused(self):
        script = self.make()
        self.nupkg.write_bytes(self.nupkg.read_bytes() + b"x")  # no longer the package the script pins
        p = self.run_script(script, self.dest, expect=1)
        self.assertIn("the package is not the one this build was tested with", p.stderr)
        self.assertFalse(self.dest.exists())
        self.nothing_left_over()

    def test_a_wrong_dll_is_refused_and_the_old_pair_stays(self):
        self.dest.mkdir()
        (self.dest / "dxcompiler.dll").write_bytes(b"old compiler")
        (self.dest / "dxil.dll").write_bytes(b"old signer")
        script = self.make(signer=b"some other signer")  # the package holds self.signer
        p = self.run_script(script, self.dest, expect=1)
        self.assertIn("dxil.dll is not the file this build was tested with", p.stderr)
        self.assertEqual((self.dest / "dxcompiler.dll").read_bytes(), b"old compiler")
        self.assertEqual((self.dest / "dxil.dll").read_bytes(), b"old signer")
        self.assertEqual(self.listing(self.dest), ["dxcompiler.dll", "dxil.dll"])
        self.nothing_left_over()

    def test_files_already_there_are_not_fetched_again(self):
        script = self.make()
        self.dest.mkdir()
        (self.dest / "dxcompiler.dll").write_bytes(self.compiler)
        (self.dest / "dxil.dll").write_bytes(self.signer)
        p = self.run_script(script, self.dest)
        self.assertIn("is already in", p.stdout)
        self.assertEqual(self.asked(), [])

    def test_one_file_there_still_fetches_the_pair(self):
        script = self.make()
        self.dest.mkdir()
        (self.dest / "dxcompiler.dll").write_bytes(self.compiler)
        self.run_script(script, self.dest)
        self.assertEqual(len(self.asked()), 1)
        self.assertEqual((self.dest / "dxil.dll").read_bytes(), self.signer)

    def test_a_member_with_a_bad_path_is_refused(self):
        for bad in ("../outside.dll", "/tmp/outside.dll", "build/../../outside.dll", "build\\..\\outside.dll"):
            with self.subTest(bad=bad):
                shutil.rmtree(self.dest, ignore_errors=True)
                script = self.make(members=self.members + [(bad, b"planted")])
                p = self.run_script(script, self.dest, expect=1)
                self.assertIn("a path it must not have", p.stderr)
                self.assertFalse(self.dest.exists())
                self.assertFalse((self.tmp / "outside.dll").exists())
                self.assertFalse(Path("/tmp/outside.dll").exists())
                self.nothing_left_over()

    def test_only_the_named_members_are_unpacked(self):
        script = self.make(members=self.members + [("build/native/bin/x64/extra.dll", b"another"), ("README", b"x")])
        self.run_script(script, self.dest)
        self.assertNotIn("extra.dll", self.listing(self.dest))
        self.assertEqual(len(self.listing(self.dest)), 4)

    def test_a_package_without_a_dll_is_refused(self):
        members = [m for m in self.members if not m[0].endswith("x64/dxil.dll")]
        script = self.make(members=members)
        p = self.run_script(script, self.dest, expect=1)
        self.assertIn("has no build/native/bin/x64/dxil.dll", p.stderr)
        self.assertFalse(self.dest.exists())

    def test_without_a_mirror_it_asks_nuget_and_the_test_stops_it(self):
        p = self.run_script(SCRIPTS / "get-dxc.sh", self.dest, mirror=False, expect=99)
        self.assertEqual(
            self.asked(),
            ["https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.dxc/1.8.2505.32/microsoft.direct3d.dxc.1.8.2505.32.nupkg"],
        )
        self.assertIn("stand-in curl", p.stderr)
        self.assertFalse(self.dest.exists())
        self.nothing_left_over()

    def test_a_mirror_that_is_not_there_is_refused(self):
        env_mirror = self.tmp / "no-such-folder"
        self.mirror, keep = env_mirror, self.mirror
        self.run_script(SCRIPTS / "get-dxc.sh", self.dest, expect=2)
        self.mirror = keep
        self.assertEqual(self.asked(), [])


class Dlss(Fetch):
    TAG = "v2.14.16"

    def setUp(self):
        super().setUp()
        self.zip = self.mirror / f"streamline-sdk-{self.TAG}.zip"
        self.dest = self.prefix / DLSS_DEST
        self.bin = self.dest / "bin/x64"
        self.top = f"streamline-sdk-{self.TAG}"

    def members(self, names=EIGHT + RR, extra=()):
        out = [(f"{self.top}/license.txt", b"Streamline licence, made by the test\n")]
        for n in names:
            out.append((f"{self.top}/bin/x64/{n}", f"release {n}".encode()))
            out.append((f"{self.top}/bin/x64/development/{n}", f"development {n}".encode()))
        out.append((f"{self.top}/bin/x64/DLSS.license.txt", b"DLSS licence, made by the test\n"))
        out.append((f"{self.top}/docs/readme.md", b"not wanted"))
        return out + list(extra)

    def test_without_the_option_exactly_the_eight_files_land(self):
        make_zip(self.zip, self.members())
        p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.assertEqual(
            self.listing(self.bin),
            sorted(EIGHT + ["DLSS.license.txt", "streamline-tag.txt"]),
        )
        for n in EIGHT:
            self.assertEqual((self.bin / n).read_bytes(), f"release {n}".encode())  # not the development build
        self.assertTrue((self.dest / "license.txt").is_file())
        self.assertNotIn("dlss_d", p.stdout)
        self.assertIn("about 260 MB download, 70 MB kept", p.stdout)
        self.assertIn(f"Licences: {self.dest}/license.txt", p.stdout)
        self.assertEqual(self.asked(), [f"file://{self.zip}"])
        self.nothing_left_over()

    def test_the_option_adds_the_two_ray_reconstruction_files_and_only_it(self):
        make_zip(self.zip, self.members())
        p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", "--ray-reconstruction", self.prefix)
        self.assertEqual(
            self.listing(self.bin),
            sorted(EIGHT + RR + ["DLSS.license.txt", "streamline-tag.txt"]),
        )
        for n in RR:
            self.assertEqual((self.bin / n).read_bytes(), f"release {n}".encode())
            self.assertIn(f"sha256 {sha(f'release {n}'.encode())}  {n}", p.stdout)
        self.assertIn("116 MB kept", p.stdout)
        self.nothing_left_over()

    def test_the_option_may_come_after_the_prefix(self):
        make_zip(self.zip, self.members())
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix, self.TAG, "--ray-reconstruction")
        self.assertTrue((self.bin / "nvngx_dlssd.dll").is_file())

    def test_an_archive_without_the_two_gives_them_to_nobody(self):
        make_zip(self.zip, self.members(names=EIGHT))
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.assertFalse((self.bin / "sl.dlss_d.dll").exists())
        p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", "--ray-reconstruction", self.prefix, expect=1)
        self.assertIn("not in the archive: nvngx_dlssd.dll, sl.dlss_d.dll", p.stderr)
        self.assertIn("nothing kept", p.stderr)

    def test_a_failed_run_leaves_the_destination_as_it_was(self):
        self.bin.mkdir(parents=True)
        (self.bin / "sl.common.dll").write_bytes(b"older file")
        make_zip(self.zip, self.members(names=EIGHT[:5]))  # three of the eight are missing
        p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix, expect=1)
        self.assertIn("not in the archive", p.stderr)
        self.assertEqual(self.listing(self.bin), ["sl.common.dll"])
        self.assertEqual((self.bin / "sl.common.dll").read_bytes(), b"older file")
        self.assertFalse((self.dest / "license.txt").exists())
        self.nothing_left_over()

    def test_a_member_with_a_bad_path_is_refused(self):
        for bad in (
            f"{self.top}/bin/x64/../../../outside.dll",
            "../outside.dll",
            "/tmp/outside.dll",
            f"{self.top}\\bin\\x64\\sl.common.dll",
        ):
            with self.subTest(bad=bad):
                shutil.rmtree(self.dest, ignore_errors=True)
                make_zip(self.zip, self.members(extra=[(bad, b"planted")]))
                p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix, expect=1)
                self.assertIn("a path it must not have", p.stderr)
                self.assertFalse(self.bin.exists())
                self.assertFalse(self.dest.exists() and any(self.dest.iterdir()))
                self.assertFalse((self.tmp / "outside.dll").exists())
                self.assertFalse(Path("/tmp/outside.dll").exists())
                self.nothing_left_over()

    def test_files_already_there_are_not_fetched_again(self):
        make_zip(self.zip, self.members())
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.log.write_text("")
        p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.assertIn("is there already", p.stdout)
        self.assertEqual(self.asked(), [])

    def test_ray_reconstruction_asked_later_fetches_again_and_only_then(self):
        make_zip(self.zip, self.members())
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.log.write_text("")
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.prefix)
        self.assertEqual(self.asked(), [])
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", "--ray-reconstruction", self.prefix)
        self.assertEqual(len(self.asked()), 1)
        self.assertTrue((self.bin / "nvngx_dlssd.dll").is_file())
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", "--ray-reconstruction", self.prefix)
        self.assertEqual(len(self.asked()), 1)

    def test_without_a_mirror_it_asks_nvidias_github_and_the_test_stops_it(self):
        for args in ((), ("--ray-reconstruction",)):
            with self.subTest(args=args):
                self.log.write_text("")
                p = self.run_script(SCRIPTS / "get-nvidia-dlss.sh", *args, self.prefix, mirror=False, expect=99)
                self.assertEqual(
                    self.asked(),
                    [f"https://github.com/NVIDIA-RTX/Streamline/releases/download/{self.TAG}/streamline-sdk-{self.TAG}.zip"],
                )
                self.assertIn("stand-in curl", p.stderr)
                self.assertFalse(self.bin.exists())
                self.nothing_left_over()

    def test_a_mirror_may_be_a_file_address(self):
        make_zip(self.zip, self.members())
        env = dict(self.env, VICTORY_FETCH_MIRROR=f"file://{self.mirror}")
        p = subprocess.run(
            ["bash", str(SCRIPTS / "get-nvidia-dlss.sh"), str(self.prefix)], env=env, text=True, capture_output=True
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.bin / "sl.dlss.dll").is_file())

    def test_an_unknown_option_and_a_missing_prefix_are_refused(self):
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", "--everything", self.prefix, expect=2)
        self.run_script(SCRIPTS / "get-nvidia-dlss.sh", self.tmp / "nothing", expect=2)
        self.assertEqual(self.asked(), [])


if __name__ == "__main__":
    unittest.main()
