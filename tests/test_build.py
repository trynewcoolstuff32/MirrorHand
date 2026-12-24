# SPDX-License-Identifier: FSL-1.1-MIT
"""What installer/build.py and uxplay/bundle.py put together. The finished installer is in test_installer.py.

Some tests need MSYS2, and what one run of installer/build.py has downloaded and built. In tests/fixtures, tone.gdp is a tone of 440 Hz in
AAC-ELD, as an iPhone sends its sound, and film.h264 is a test picture with 160 x 346 pixels, 15 times.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installer")]

import build
import bundle
import numpy
import picture
from PIL import Image

from mirrorhand import airplay, ocr
from tests.exe import program

RUNTIME = build.OUT / "downloads" / build.PYTHON.rsplit("/", 1)[1]
FIXTURES = ROOT / "tests/fixtures"
# A Windows with nothing else on it: neither MSYS2 nor another Python
WINDOWS = {name: os.environ[name] for name in ("SYSTEMROOT", "TEMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")} | {"PATH": r"C:\Windows\System32"}
EVERYTHING = r"""
import ctypes, importlib, json, pathlib, sys
from ctypes import wintypes as W
import mirrorhand
package = pathlib.Path(mirrorhand.__file__).parent
for file in package.rglob("*.py"):
    if file.stem != "__main__":
        importlib.import_module(".".join(file.relative_to(package.parent).with_suffix("").parts).removesuffix(".__init__"))
handles, used, path, libraries = (W.HMODULE * 2000)(), W.DWORD(), ctypes.create_unicode_buffer(600), []
ctypes.windll.kernel32.K32EnumProcessModules(W.HANDLE(-1), handles, ctypes.sizeof(handles), ctypes.byref(used))
for handle in handles[:used.value // 8]:
    ctypes.windll.kernel32.GetModuleFileNameW(W.HMODULE(handle), path, 600)
    libraries.append(path.value)
from mirrorhand import doctor
assert not doctor.FROM_SOURCE, "it would name start.cmd, which is not there"
print(json.dumps(sys.path + libraries))
"""
CARGO = """
import json, os, sys
from pathlib import Path
if sys.argv[1] == "build":
    folder = Path(sys.argv[sys.argv.index("--target-dir") + 1], "release")
    folder.mkdir(parents=True)
    (folder / "mirrorhand.exe").write_text(os.environ["CARGO_ENCODED_RUSTFLAGS"], "utf-8")
else:
    app = Path(sys.argv[sys.argv.index("--manifest-path") + 1])
    print(json.dumps({"packages": [{"manifest_path": str(app), "source": None},
                                   {"manifest_path": str(app.parents[1] / "crates/windows-1.0.0/Cargo.toml"), "source": "registry"}]}))
"""
BASH = """
import sys
from pathlib import Path
folder = Path(sys.argv[-1]).parent / "out"
folder.mkdir(exist_ok=True)
(folder / "uxplay.exe").write_text("built")
"""


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="Käse & Brot ", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def patch(self, target, **values):
        patch = mock.patch.multiple(target, **values)
        patch.start()
        self.addCleanup(patch.stop)

    def assertComplete(self, tree):
        """Every file of our package is there, also pages, scripts and whatever comes later. A new one has to be known to git."""
        for file in (ROOT / "mirrorhand").rglob("*"):
            if file.is_file() and "__pycache__" not in file.parts:
                copy = tree / file.relative_to(ROOT)
                self.assertTrue(copy.exists() and copy.read_bytes() == file.read_bytes(), f"{file} is missing in the installer or different")


class Steps(Case):
    def test_a_download_counts_only_with_the_known_hash(self):
        file, nobody = self.folder / "x.zip", "https://127.0.0.1:9/x.zip"
        file.write_bytes(b"content")
        self.assertEqual(build.download(nobody, hashlib.sha256(b"content").hexdigest(), self.folder), file)  # it is there already
        with self.assertRaisesRegex(SystemExit, "x.zip"):
            build.download(nobody, "0" * 64, self.folder)
        self.assertFalse(file.exists())
        with self.assertRaises(subprocess.CalledProcessError):
            build.download(nobody, "0" * 64, self.folder / "new")

    def test_the_repository(self):
        build.copy_repository(self.folder)
        self.assertComplete(self.folder)
        self.assertTrue((self.folder / "vscode/package.json").exists())
        self.assertFalse((self.folder / "vscode/test").exists())
        self.assertEqual({p.name for p in (self.folder / "licenses").iterdir()}, {"LICENSE", "THIRD_PARTY.md"})
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"mirrorhand", "vscode", "licenses"})  # by start.cmd, doctor.py knows the source

    def test_a_new_lock_file(self):
        """It takes the hash of the file for this Python and this Windows. PyPI is not asked here."""
        def answer(*command, **_):
            name, version = re.search(r"https://pypi.org/pypi/(.+)/(.+)/json$", command[-1]).groups()
            files = [{"filename": f"{name}-{version}-{tag}.whl", "digests": {"sha256": f"{tag}!"}}
                     for tag in ("cp313-cp313-win_arm64", "cp313-cp313-win_amd64", "py3-none-any")]
            return subprocess.CompletedProcess(command, 0, json.dumps({"urls": files}))

        self.patch(build, ROOT=self.folder, run=answer)
        (self.folder / "requirements.txt").write_text("numpy\nwinrt-Windows.Foundation\n")
        build.main("--lock")
        lock = (self.folder / "requirements.lock").read_text("utf-8")
        self.assertRegex(lock, r"(?m)^numpy==\S+ --hash=sha256:cp313-cp313-win_amd64!$")
        self.assertRegex(lock, r"(?m)^winrt-Windows.Foundation==\S+ --hash=sha256:py3-none-any!$")
        build.check_packages()

    def test_the_home_folder_must_not_be_in_it(self):
        home = str(Path.home())
        for name, content in enumerate((home.encode(), home.replace("\\", "/").encode(), json.dumps(home).encode(), home.encode("utf-16-le"), b"~")):
            (self.folder / str(name)).write_bytes(b"x" + content)
        for name, content in ("msys2", str(bundle.UCRT.parent / "home/somebody")), ("in C", (bundle.UCRT.parent / "home/somebody").as_posix()):
            (self.folder / name).write_text(content)  # the folder where MSYS2 builds is named after the person as well
        self.assertEqual(build.private_paths(self.folder), ["0", "1", "2", "3", "in C", "msys2"])

    def test_only_the_packages_that_were_tested(self):
        """requirements.lock has their exact versions, with the hashes that PyPI publishes for the files."""
        lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^\S+==\S+ --hash=sha256:[0-9a-f]{64}$", lock, re.M)), len(build.requirements()))
        self.patch(build, ROOT=self.folder)
        for name in "requirements.txt", "requirements.lock":
            (self.folder / name).write_text(lock if name.endswith("lock") else (ROOT / name).read_text())
        build.check_packages()
        for wrong in re.sub(r"(?m)^numpy==\S+", "numpy==1.0.0", lock), re.sub(r"(?m)^numpy.*\n", "", lock), lock + "requests==2.0.0 --hash=sha256:00\n":
            (self.folder / "requirements.lock").write_text(wrong)
            with self.assertRaisesRegex(SystemExit, "(numpy|requests).*requirements.lock"):
                build.check_packages()

    def test_the_window(self):
        tree = self.folder / "MirrorHand"
        program(self.folder / "ucrt64/bin/cargo.exe", CARGO, console=True)
        for file in ("doc/rustc/COPYRIGHT-library.html", "doc/rustc/licenses/MIT.txt", "doc/rustc/licenses/GPL-3.0-or-later.txt",
                     "licenses/crt/COPYING.MinGW-w64-runtime.txt", "../../crates/windows-1.0.0/license-mit", "../../crates/windows-1.0.0/Cargo.toml"):
            (self.folder / "ucrt64/share" / file).resolve().parent.mkdir(parents=True, exist_ok=True)
            (self.folder / "ucrt64/share" / file).resolve().write_text("License: Apache-2.0 OR MIT")
        self.patch(bundle, UCRT=self.folder / "ucrt64")
        self.patch(build, OUT=self.folder / "out")
        tree.mkdir()
        self.assertEqual(build.build_window(self.folder / "app").read_text("utf-8"), f"--remap-path-prefix={Path.home()}=~")
        build.copy_licenses(self.folder / "app", tree)
        self.assertEqual({p.relative_to(tree / "licenses/MirrorHand").as_posix() for p in tree.rglob("licenses/*/*/*")},
                         {"rust/COPYRIGHT-library.html", "rust/MIT.txt", "mingw-w64/COPYING.MinGW-w64-runtime.txt", "windows-1.0.0/license-mit"})
        (self.folder / "crates/windows-1.0.0/license-mit").unlink()
        with self.assertRaisesRegex(SystemExit, "No license text for windows-1.0.0"):
            build.compiled_in([{"manifest_path": str(self.folder / "crates/windows-1.0.0/Cargo.toml")}])

    @unittest.skipUnless((bundle.UCRT / "bin/cargo.exe").exists(), "needs Rust from MSYS2")
    def test_the_licenses_of_rust_are_where_we_look_for_them(self):
        found = {p.name for p in build.compiled_in([])["rust"]}
        self.assertLessEqual({"Apache-2.0.txt", "MIT.txt", "Unicode-3.0.txt"}, found)
        self.assertNotIn("GPL-3.0-or-later.txt", found)  # only for parts of the compiler

    def test_every_part_of_the_window_is_named(self):
        names = set(re.findall(r'(?m)^name = "(.+)"$', (ROOT / "app/Cargo.lock").read_text(encoding="utf-8")))
        named = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
        parts_of = {"mirrorhand", "serde_core", "serde_derive"}  # ourselves, and what belongs to Serde
        self.assertEqual({n for n in names - parts_of if not n.startswith("windows-") and not re.search(rf"\b{n}\b", named)}, set())

    def test_a_window_that_is_built_already(self):
        """Its licenses come along as well."""
        licensed = []
        for name in "other.exe", "new.exe":
            (self.folder / name).write_text(name)
        self.patch(build, copy_licenses=lambda *given: licensed.append(given), build_window=lambda app: self.folder / "new.exe")
        build.copy_window(self.folder, self.folder / "other.exe")
        self.assertEqual((self.folder / "MirrorHand.exe").read_text(), "other.exe")
        self.assertEqual((self.folder / "MirrorHand.ico").read_bytes(), (ROOT / "brand/mirrorhand.ico").read_bytes())
        build.copy_window(self.folder, None)
        self.assertEqual((self.folder / "MirrorHand.exe").read_text(), "new.exe")
        self.assertEqual(licensed, [(ROOT / "app", self.folder)] * 2)

    def test_each_patch_says_who_has_changed_uxplay_and_when(self):
        """The GPL asks for that (section 5a). «git apply» skips what comes before the first change."""
        patches = list((ROOT / "uxplay").glob("*.patch"))
        self.assertTrue(patches)
        for patch in patches:
            notice, _, change = patch.read_text(encoding="utf-8").partition("\n\n")
            self.assertRegex(notice, r"\AChanged by the MirrorHand project on 20\d\d-\d\d-\d\d: .+\n.*GPL-3\.0-or-later", patch.name)
            self.assertTrue(change.startswith("diff --git "), patch.name)

    def test_the_receiver_is_built_again_if_a_patch_is_newer(self):
        source, collected = self.folder / "repository/uxplay", []
        program(self.folder / "msys64/usr/bin/bash.exe", BASH, console=True)
        source.mkdir(parents=True)
        for name in "build.sh", "some.patch":
            (source / name).touch()
        self.patch(bundle, UCRT=self.folder / "msys64/ucrt64", collect=collected.append)
        self.patch(build, ROOT=self.folder / "repository")
        build.copy_receiver(self.folder)
        exe = source / "out/uxplay.exe"
        self.assertEqual(exe.read_text(), "built")
        exe.write_text("as it was")
        build.copy_receiver(self.folder)
        self.assertEqual(exe.read_text(), "as it was")
        os.utime(source / "some.patch", (exe.stat().st_mtime + 5,) * 2)
        build.copy_receiver(self.folder)
        self.assertEqual(exe.read_text(), "built")
        self.assertEqual(collected, [self.folder / "uxplay"] * 3)

    def test_inno_setup_is_missing_or_there(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder), "ProgramFiles": str(self.folder), "ProgramFiles(x86)": str(self.folder)}):
            self.assertIsNone(build.compiler())
            with self.assertRaisesRegex(SystemExit, "Inno Setup"):
                build.compile_setup(self.folder, self.folder, "1.0.0")
            for place in self.folder / "Inno Setup 7", self.folder / "Programs/Inno Setup 7":  # for everybody, and for this user alone, which wins
                place.mkdir(parents=True)
                (place / "ISCC.exe").touch()
                self.assertEqual(build.compiler(), place / "ISCC.exe")

    def test_from_the_parts_to_the_installer(self):
        """The order and the message at the end. The parts are only small files here."""
        content, options, windows, out = [Path.home()], [], [], self.folder / "out"
        setup = out / f"MirrorHand-Setup-{build.mirrorhand.__version__}.exe"
        out.mkdir()
        setup.touch()  # from an earlier run

        def part(name, *text):
            def copy(tree, *exe):
                windows.extend(exe)
                (tree / name).parent.mkdir(exist_ok=True)
                (tree / name).write_text(" ".join(map(str, text or content)))
            return copy

        def compile_setup(tree, out, version, **values):
            options.append(values)
            (out / f"{values.get('SetupName', setup.stem)}.exe").write_bytes(bytes(1_500_000))
            return out / f"{values.get('SetupName', setup.stem)}.exe"

        self.patch(build, OUT=out, copy_python=part("python/a", "x"), copy_repository=part("mirrorhand/b", "x"), compile_python=lambda _: None,
                   copy_window=part("MirrorHand.exe"), copy_receiver=part("uxplay/c", "x"), missing_libraries=lambda _: [], compile_setup=compile_setup)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.assertRaisesRegex(SystemExit, "Not packed:\nMirrorHand.exe contains the home folder"):
            build.main("window.exe")
        self.assertEqual((options, list(out.glob("*.exe"))), ([], []))  # neither a new one nor the old one, which somebody could sign by mistake
        with contextlib.redirect_stdout(said):
            build.main("--try", "window.exe")
            self.assertIn("Only for this PC:\nMirrorHand.exe contains the home folder", said.getvalue())
            self.assertEqual([p.name for p in out.glob("*.exe")], [f"MirrorHand-Try-{build.mirrorhand.__version__}.exe"])  # sign.ps1 refuses this name
            content[0] = "~"
            build.main("window.exe")
            build.main()  # also takes away what the last run has left
        self.assertTrue(setup.exists())
        self.assertEqual(options, [build.QUICK | {"SetupName": f"MirrorHand-Try-{build.mirrorhand.__version__}"}, {}, {}])
        self.assertEqual(windows, ["window.exe"] * 3 + [None])
        self.assertIn("1.5 MB", said.getvalue())
        self.assertIn("1 files  uxplay", said.getvalue())


class Questions(unittest.TestCase):
    def test_the_picture_says_what_to_press(self):
        """Read back with the text recognition of Windows."""
        for language, words in ("de", ("Benutzerkontensteuerung", "Ja", "Nein", "Zulassen", "Abbrechen")), ("en", ("Security", "Yes", "Allow", "Cancel")):
            drawn = picture.draw(language)
            page = Image.new("RGB", drawn.size, "white")
            page.paste(drawn, mask=drawn)
            text = " ".join(line.text for line in ocr.read(page))
            for word in words:
                self.assertIn(word, text)


@unittest.skipUnless(RUNTIME.exists() and bundle.UCRT.exists(), "needs MSYS2 and one run of installer/build.py")
class Python(Case):
    def test_it_runs_everything_without_another_python(self):
        tree = self.folder / "MirrorHand"
        tree.mkdir()
        build.copy_python(tree)
        build.copy_repository(tree)
        build.compile_python(tree)
        done = subprocess.run([tree / "python/python.exe", "-c", EVERYTHING], env=WINDOWS, cwd=self.folder, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        foreign = [p for p in json.loads(done.stdout) if not Path(p).resolve().is_relative_to(tree.resolve()) and not p.lower().startswith("c:\\windows\\")]
        self.assertEqual(foreign, [])
        self.assertComplete(tree)
        self.assertLessEqual({"Python.txt", "numpy", "pillow", "winrt-runtime"}, {p.name for p in (tree / "licenses").iterdir()})
        self.assertEqual(build.private_paths(tree), [])
        self.assertEqual(build.missing_libraries(tree), [])
        (tree / "python/vcruntime140.dll").unlink()  # Windows does not have it, although this PC probably does
        self.assertIn("python313.dll needs vcruntime140.dll", build.missing_libraries(tree))


class Replacing(Case):
    def test_an_older_bundle_goes_and_one_that_runs_stays(self):
        parts, old = ("bin", "lib", "licenses", "source"), self.folder / "bin/uxplay.exe"

        def collect(target):
            for part in parts:
                (target / part).mkdir(parents=True)
                (target / part / "new.txt").touch()

        self.patch(bundle, collect=collect)
        old.parent.mkdir()
        old.touch()
        with old.open(), self.assertRaisesRegex(SystemExit, "running"):
            bundle.main(self.folder)
        self.assertEqual(list(old.parent.iterdir()), [old])
        for _ in range(2):
            bundle.main(self.folder)
            self.assertEqual({p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*.*")}, {f"{part}/new.txt" for part in parts})
            self.assertFalse((self.folder / "new").exists())

    def test_without_uxplay_there_is_nothing_to_put_together(self):
        self.patch(bundle, HERE=self.folder)
        with self.assertRaisesRegex(SystemExit, "build.cmd"):
            bundle.collect(self.folder / "uxplay")

    @unittest.skipUnless(bundle.UCRT.exists(), "needs MSYS2")
    def test_a_library_from_nowhere(self):
        with self.assertRaisesRegex(SystemExit, "strange.dll"):
            bundle.packages({bundle.UCRT / "bin/strange.dll"})


@unittest.skipUnless((bundle.HERE / "out/uxplay.exe").exists(), "needs one run of build.cmd")
class Receiver(Case):
    def test_it_decodes_sound_and_picture_without_msys2(self):
        tree = self.folder / "uxplay"
        bundle.collect(tree)
        env = WINDOWS | {"GST_REGISTRY_1_0": str(self.folder / "plugins.bin")}

        def run(tool, *args):
            done = subprocess.run([tree / "bin" / tool, *args], env=env, cwd=self.folder, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return done.stdout

        def decode(name, line):
            """Relative names, because GStreamer splits at spaces."""
            (self.folder / name).write_bytes((FIXTURES / name).read_bytes())
            run("gst-launch-1.0.exe", "-q", *f"filesrc location={name} ! {line} ! filesink location=decoded".split())
            return numpy.fromfile(self.folder / "decoded", "<i2" if name.startswith("tone") else "u1")

        self.assertIn("UxPlay", run("uxplay.exe", "-v"))
        self.assertIn(" 0 ", run("gst-inspect-1.0.exe", "--print-blacklist"))  # plugins that do not load
        elements = {"appsrc", "audioconvert", "audioresample", "autoaudiosink", "avdec_alac", "fakesink", "level", "videoscale", "volume", "wasapi2sink"}
        with mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.folder)}):
            for fast in True, False:  # UxPlay itself asks for those above, airplay.py for these
                words = airplay.command(tree / "bin/uxplay.exe", "1234", "pipe", fast=fast)
                parts = [part.split()[0] for option, line in zip(words, words[1:], strict=False) if option in ("-vd", "-vc") for part in line.split("!")]
                elements |= {part for part in parts if part.isalnum()}
        self.assertLessEqual({"d3d11h264dec", "videoconvert", "gdppay", "tee"}, elements)
        for element in elements:
            run("gst-inspect-1.0.exe", "--exists", element)
        tone = decode("tone.gdp", "gdpdepay ! avdec_aac ! audioconvert ! audio/x-raw,format=S16LE,channels=1")
        self.assertAlmostEqual(numpy.argmax(numpy.abs(numpy.fft.rfft(tone))) * 44100 / len(tone), 440, delta=2)
        film = decode("film.h264", "h264parse ! avdec_h264 ! videoconvert ! video/x-raw,format=BGRx").reshape(-1, 346, 160, 4)
        self.assertEqual(len(film), 15)
        self.assertGreater(film[-1].std(), 40)  # colours, not one grey area
        self.assertEqual(build.missing_libraries(tree), [])

        papers = (tree / "source/LIBRARIES.md").read_text(encoding="utf-8")
        for name in "crt", "ffmpeg", "gstreamer", "openssl", "libplist":
            self.assertRegex(papers, rf"\| \[{name}\]\(https?://\S+\) \| \S+ \| [^|]+ \| https://repo\.msys2\.org/mingw/sources/\S+\.src\.tar\.zst \|")
            self.assertTrue(list((tree / "licenses").glob(f"{name}*")), name)
        ours = {p.name for p in (ROOT / "uxplay").glob("*.patch")} | {"build.sh", "bundle.py", "uxplay.tar.gz"}
        self.assertLessEqual(ours, {p.name for p in (tree / "source").iterdir()})
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (tree / "licenses/uxplay.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
