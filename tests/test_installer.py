# SPDX-License-Identifier: FSL-1.1-MIT
"""Installs, updates and removes MirrorHand for real, with the installer script, Inno Setup and the registry of this PC.

The programs in it are small stand-ins, Python and our modules are real. It has a name, a folder and registry keys of its own, so an installed
MirrorHand stays as it is. Needs Inno Setup and the Python package that installer/build.py has downloaded.
"""

import contextlib
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import winreg
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installer")]

import build

from tests.exe import program

RUNTIME = build.OUT / "downloads" / build.PYTHON.rsplit("/", 1)[1]
SILENT = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
WINDOW = """
import ctypes, subprocess, sys, time
from pathlib import Path
app = Path(sys.argv[0]).parent
with open(Path.home() / "starts.txt", "a") as file:
    print(VERSION, *sys.argv[1:], file=file)
ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)  # like airplay.py
subprocess.Popen([app / "uxplay/bin/uxplay.exe"], creationflags=subprocess.CREATE_NO_WINDOW)
time.sleep(600)
"""
RECEIVER = """
import time
from pathlib import Path
with open(Path.home() / "receiver.txt", "w") as file:
    try:
        file.write("runs")
        file.flush()
        time.sleep(600)
    except KeyboardInterrupt:
        file.write(", goodbye")
"""
# A program that nobody without administrator rights can end, such as one that was started as administrator
UNTOUCHABLE = """
import ctypes, sys, time
from ctypes import wintypes as W
a, sd = ctypes.windll.advapi32, ctypes.c_void_p()
a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = W.LPCWSTR, W.DWORD, ctypes.c_void_p, ctypes.c_void_p
a.SetKernelObjectSecurity.argtypes = W.HANDLE, W.DWORD, ctypes.c_void_p
a.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(D;;1;;;WD)(A;;GA;;;WD)", 1, ctypes.byref(sd), None)  # everybody may do everything but end it
print(a.SetKernelObjectSecurity(-1, 4, sd), flush=True)
sys.stdin.read()
"""


def registry(path, name):
    with contextlib.suppress(FileNotFoundError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        return winreg.QueryValueEx(key, name)[0]


def wait(condition, seconds=180):  # the virus scanner of a busy PC takes its time with a new exe
    end = time.monotonic() + seconds
    while not (found := condition()) and time.monotonic() < end:
        time.sleep(0.1)
    return found


@unittest.skipUnless(build.compiler() and RUNTIME.exists(), "needs Inno Setup 7 and one run of installer/build.py")
class Installer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="Käse & Brot ", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.folder, cls.mark = Path(folder.name), f"MirrorHandTest{uuid.uuid4().hex}"
        cls.name = f"MirrorHand Test {cls.mark[-6:]}"
        cls.autostart, cls.messages = rf"Software\{cls.name}\Run", rf"Software\Classes\AppUserModelId\{cls.mark}"  # the program makes the second one
        cls.setups = {version: cls.make(version) for version in ("1.0.0", "1.1.0")}

    @classmethod
    def make(cls, version, **values):
        tree = cls.folder / f"tree {version}"
        with zipfile.ZipFile(RUNTIME) as archive:
            archive.extractall(tree / "python")
        packages = next(p for p in map(Path, sys.path) if p.name == "site-packages")
        (tree / "python/python313._pth").write_text(f"python313.zip\n.\n..\n{packages}\n", encoding="utf-8")
        build.copy_repository(tree)
        (tree / "mirrorhand" / f"only in {version}.txt").touch()
        program(tree / "MirrorHand.exe", f"VERSION = {version!r}\n{WINDOW}", r"<launcher_dir>\python\pythonw.exe")  # the other one would open a terminal
        program(tree / "uxplay/bin/uxplay.exe", RECEIVER, r"<launcher_dir>\..\..\python\python.exe", console=True)
        shutil.copy2(ROOT / "brand/mirrorhand.ico", tree / "MirrorHand.ico")
        return build.compile_setup(tree, cls.folder, version, Name=cls.name, Id=cls.mark, Run=cls.autostart, **build.QUICK, **values)

    def setUp(self):
        self.home, self.app = Path(tempfile.mkdtemp(prefix="Jörg ", dir=self.folder)), self.folder / "Programme für mich"
        # Neither the settings of this person nor those of their AI programs. Windows finds the start menu through USERPROFILE.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("MIRRORHAND", "CLAUDE", "CODEX", "COPILOT"))}
        self.env |= {"USERPROFILE": str(self.home), "APPDATA": str(self.home / "AppData/Roaming"), "LOCALAPPDATA": str(self.home / "AppData/Local")}
        self.link = self.home / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs" / f"{self.name}.lnk"
        self.addCleanup(self.remove)

    def remove(self):
        """Whatever a failed test leaves behind."""
        if self.uninstall_entry("UninstallString"):
            self.uninstall("/settings=delete")
        for key in self.autostart, self.autostart.removesuffix(r"\Run"):
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)

    def install(self, version, *options):
        return subprocess.run([self.setups[version], *SILENT, f"/DIR={self.app}", *options], env=self.env, timeout=900).returncode

    def uninstall(self, *options):
        subprocess.run([self.uninstaller(), *SILENT, *options], env=self.env, timeout=900, check=True)
        self.assertTrue(wait(lambda: not self.app.exists()), sorted(map(str, self.app.rglob("*"))))  # a copy in the temporary folder finishes the work

    def start_server(self):
        """As AI programs do it"""
        return subprocess.Popen([self.app / "python/python.exe", "-c", "input()"], stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)

    def hold_window(self):
        """Keeps MirrorHand.exe for 9 s after all programs have been ended. On a busy PC the real window took up to 13 s to let go of its file."""
        k = ctypes.WinDLL("kernel32")
        k.LoadLibraryExW.argtypes, k.LoadLibraryExW.restype = (ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32), ctypes.c_void_p
        held, server = k.LoadLibraryExW(str(self.app / "MirrorHand.exe"), None, 0x20), self.start_server()  # LOAD_LIBRARY_AS_IMAGE_RESOURCE
        with self.assertRaises(PermissionError):
            (self.app / "MirrorHand.exe").unlink()

        def let_go():
            server.wait()
            server.stdin.close()
            time.sleep(9)
            k.FreeLibrary(ctypes.c_void_p(held))

        thread = threading.Thread(target=let_go)
        thread.start()
        self.addCleanup(thread.join)

    def files(self):
        return {str(p.relative_to(self.app)): p.stat().st_size for p in self.app.rglob("*") if p.is_file() and p.suffix != ".pyc"}

    def note(self, name):
        with contextlib.suppress(OSError):
            return (self.home / name).read_text()

    def uninstall_entry(self, name):
        return registry(rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{self.mark}_is1", name)

    def uninstaller(self):
        """As Windows starts it"""
        return self.uninstall_entry("UninstallString").strip('"')

    def test_from_the_first_installation_to_the_last_trace(self):
        waiting = self.home / ".mirrorhand/update/MirrorHand-Setup-1.0.0.exe"
        waiting.parent.mkdir(parents=True)
        waiting.touch()
        self.assertEqual(self.install("1.0.0", f"/LOG={self.home / 'setup.txt'}"), 0)
        self.assertTrue(wait(lambda: self.note("starts.txt")))
        self.assertEqual(self.note("starts.txt"), "1.0.0\n")
        # Nobody is there to answer Windows. And the first start of the receiver takes minutes: the person sees the window meanwhile, not the installer.
        self.assertNotIn("mirrorhand.setup", (self.home / "setup.txt").read_text(encoding="utf-8-sig", errors="replace"))
        self.assertIn(self.mark.encode("utf-16-le"), self.link.read_bytes())  # without this ID, Windows shows no messages of MirrorHand
        self.assertEqual(registry(self.autostart, self.name), f'"{self.app}\\MirrorHand.exe" --background')
        self.assertEqual(self.uninstall_entry("DisplayVersion"), "1.0.0")
        self.assertTrue(wait(lambda: not waiting.parent.exists()), "the installer of an update stays behind")
        for file in (ROOT / "mirrorhand").rglob("*"):  # also pages, scripts and whatever comes later; git has to know it
            if file.is_file() and "__pycache__" not in file.parts:
                installed = self.app / file.relative_to(ROOT)
                self.assertTrue(installed.exists() and installed.read_bytes() == file.read_bytes(), f"{file} is missing in the installer or different")

        with self.subTest("update while everything runs"):
            skill = self.home / ".mirrorhand/skills/morning.json"
            skill.parent.mkdir(parents=True)
            skill.write_text("{}")
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.autostart, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, self.name)  # the person does not want it to start with Windows
            server = self.start_server()
            self.assertTrue(wait(lambda: self.note("receiver.txt") == "runs"))
            self.assertEqual(self.install("1.1.0"), 0)
            server.wait(10)
            server.stdin.close()
            self.assertTrue(wait(lambda: self.note("starts.txt") == "1.0.0\n1.1.0\n"), self.note("starts.txt"))
            self.assertEqual([p.name for p in (self.app / "mirrorhand").glob("only in *")], ["only in 1.1.0.txt"])
            self.assertEqual(skill.read_text(), "{}")
            self.assertIsNone(registry(self.autostart, self.name))
            self.assertEqual(self.uninstall_entry("DisplayVersion"), "1.1.0")

        with self.subTest("uninstall while everything runs"):
            self.assertTrue(wait(lambda: self.note("receiver.txt") == "runs"))
            winreg.CloseKey(winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{self.messages}\Settings"))
            self.uninstall()
            self.assertEqual(self.note("receiver.txt"), "runs, goodbye")
            self.assertFalse(self.link.exists())
            self.assertIsNone(self.uninstall_entry("DisplayVersion"))
            with self.assertRaises(FileNotFoundError):
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.messages)
            self.assertEqual(skill.read_text(), "{}")

    def test_settings_go_on_request_and_what_belongs_to_others_stays(self):
        (self.home / ".mirrorhand").mkdir()
        theirs = self.app / "licenses/letter.txt"
        theirs.parent.mkdir(parents=True)
        theirs.touch()
        (self.app / "unins000.dat").touch()  # of another program that has died in the middle of its installation
        (self.app / "unins000.exe").write_bytes(b"of somebody else")
        self.assertEqual(self.install("1.0.0", "/TASKS="), 0)
        self.assertTrue(theirs.exists())
        self.assertEqual((self.app / "unins000.exe").read_bytes(), b"of somebody else")
        self.assertEqual(self.uninstaller(), str(self.app / "unins001.exe"))
        self.assertIsNone(registry(self.autostart, self.name))
        log = self.home / "removal.txt"
        (self.app / "mirrorhand/setup.py").write_text("raise SystemExit(3)")  # says that rules are left: real ones need an administrator
        subprocess.run([self.uninstaller(), *SILENT, "/settings=delete", f"/LOG={log}"], env=self.env, timeout=900, check=True)
        self.assertTrue(wait(lambda: self.uninstall_entry("DisplayVersion") is None and not (self.home / ".mirrorhand").exists()))
        theirs_all = ["letter.txt", "licenses", "unins000.dat", "unins000.exe"]
        self.assertTrue(wait(lambda: sorted(p.name for p in self.app.rglob("*")) == theirs_all), list(self.app.rglob("*")))
        self.assertRegex(log.read_text(encoding="utf-8-sig", errors="replace"), "(?i)firewall.+MirrorHand")
        self.assertNotIn("Claude", log.read_text(encoding="utf-8-sig", errors="replace"))
        for name in theirs, self.app / "unins000.dat", self.app / "unins000.exe":
            name.unlink()
        theirs.parent.rmdir()
        self.app.rmdir()

    def test_after_an_installation_that_was_killed(self):
        """For example by an empty battery. Until its last second, the list for the uninstaller is empty."""
        half = self.app / "licenses/a part that is gone/LICENSE"
        half.parent.mkdir(parents=True)
        half.touch()
        (self.app / "MirrorHand.exe").write_bytes(b"half")
        (self.app / "unins000.dat").touch()
        (self.app / "unins000.exe").write_bytes(b"of the killed one")
        with self.subTest("and the next one fails as well"), open(half, "rb"):
            self.assertEqual(self.install("1.0.0"), 7)
            self.assertEqual((self.app / "unins000.dat").stat().st_size, 0)  # the mark is back for the one after it
        self.assertEqual(self.install("1.0.0"), 0)
        self.assertEqual(self.uninstaller(), str(self.app / "unins000.exe"))
        self.assertEqual(sorted(p.name for p in self.app.glob("unins*")), ["unins000.dat", "unins000.exe"])
        self.assertFalse(half.parent.exists())
        self.uninstall()  # nothing is left

    def test_what_was_ended_lets_go_late(self):
        self.assertEqual(self.install("1.0.0"), 0)
        self.hold_window()
        self.assertEqual(self.install("1.1.0"), 0)
        self.assertEqual([p.name for p in (self.app / "mirrorhand").glob("only in *")], ["only in 1.1.0.txt"])
        self.assertEqual([p.name for p in self.app.glob("*.old")], [])
        self.hold_window()
        self.uninstall()

    def test_an_update_that_fails_brings_the_version_before_back(self):
        self.assertEqual(self.install("1.0.0"), 0)
        self.assertTrue(wait(lambda: self.note("starts.txt") == "1.0.0\n"))
        before = self.files()
        with self.subTest("in the middle, like «Cancel»"), open(self.app / "unins000.exe", "rb"):
            self.assertEqual(self.install("1.1.0"), 5)
            self.assertEqual(self.files(), before)
            self.assertTrue(wait(lambda: self.note("starts.txt") == "1.0.0\n" * 2), self.note("starts.txt"))  # it was running, so it runs again
        with self.subTest("before it begins, because somebody else has a part of it open"), open(self.app / "mirrorhand/__init__.py", "rb"):
            self.assertEqual(self.install("1.1.0"), 7)
            self.assertEqual(self.files(), before)
            self.assertTrue(wait(lambda: self.note("starts.txt") == "1.0.0\n" * 3), self.note("starts.txt"))
        self.assertEqual(self.uninstall_entry("DisplayVersion"), "1.0.0")
        self.assertTrue(self.link.exists())
        self.assertEqual(self.install("1.1.0"), 0)
        self.assertEqual([p.name for p in (self.app / "mirrorhand").glob("only in *")], ["only in 1.1.0.txt"])

    def test_something_that_cannot_be_ended(self):
        self.assertEqual(self.install("1.0.0"), 0)
        stubborn = subprocess.Popen([self.app / "python/python.exe", "-c", UNTOUCHABLE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(stubborn.communicate)
        self.assertEqual(stubborn.stdout.readline().strip(), b"1")
        self.assertEqual(self.install("1.1.0"), 7)  # «the Preparing to Install stage determined that Setup cannot proceed»
        self.assertEqual([p.name for p in (self.app / "mirrorhand").glob("only in *")], ["only in 1.0.0.txt"])
        subprocess.run([self.app / "unins000.exe", *SILENT], env=self.env, timeout=900)
        time.sleep(1)
        self.assertEqual(self.uninstall_entry("DisplayVersion"), "1.0.0")
        stubborn.communicate()
        log = self.home / "removal.txt"
        (self.app / "python/python.exe").unlink()  # taken by a virus scanner: then nobody can clean up what lies outside of this folder
        self.uninstall(f"/LOG={log}")
        self.assertRegex(log.read_text(encoding="utf-8-sig", errors="replace"), "Claude.+Firewall.+MirrorHand|Claude.+firewall.+MirrorHand")

    def test_started_as_administrator(self):
        """Windows would ask a person first. So this installer takes the rights that this test has for the ones it must refuse."""
        kind, size, log = ctypes.c_uint32(), ctypes.c_uint32(), self.home / "setup.txt"
        ctypes.windll.advapi32.GetTokenInformation(ctypes.c_void_p(-4), 18, ctypes.byref(kind), 4, ctypes.byref(size))
        self.assertIn(kind.value, (1, 2, 3))
        self.setups["1.2.0"] = self.make("1.2.0", Elevated=kind.value)
        self.assertEqual(self.install("1.2.0", f"/LOG={log}"), 1)
        self.assertRegex(log.read_text(encoding="utf-8-sig", errors="replace"), "Run as administrator|Als Administrator")
        self.assertFalse(self.app.exists())
        self.assertIsNone(self.uninstall_entry("DisplayVersion"))

    def test_a_damaged_installer_does_nothing(self):
        good = self.setups["1.0.0"].read_bytes()
        broken = self.folder / "broken.exe"
        middle = len(good) // 2
        for name, bad in ("cut off", good[:middle]), ("one wrong byte", good[:middle] + bytes([good[middle] ^ 1]) + good[middle + 1:]):
            with self.subTest(name):
                broken.write_bytes(bad)
                done = subprocess.run([broken, *SILENT, f"/DIR={self.app}"], env=self.env, timeout=900)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse((self.app / "MirrorHand.exe").exists())
                self.assertIsNone(self.uninstall_entry("DisplayVersion"))


if __name__ == "__main__":
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    unittest.main()
