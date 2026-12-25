# SPDX-License-Identifier: FSL-1.1-MIT
"""Updates from a web server on this PC that answers like GitHub, signed with a real key by the script that the owner uses."""

import base64
import contextlib
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import update
from mirrorhand.model import PhoneError
from tests.exe import program

KEY = update.KEY  # the real one, before the tests put their own in its place

# Signed once with the real key: an empty file as version 0.0.0, which is older than all.
OWNER = b"MirrorHand 0.0.0 0 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
SIGNATURE = ("RpnA9v5q4cJ63X+c+hOfEUucErhXAfEvuyYf6eudTkPLniTg00PGlJgWym42QFkpybewTc6cqVYSdflmEpV2fvb5a4TIXz3IxN8dqjhUEXKUbBon/+9tKOpRi3TgwT/X"
             "GmUT4eB+29jJ0xs9TgwBZdG8QSmdQcd8ShmlVazCFB9K72jPxZCucioVAQrvxaLhypGezUZUluKQ+R8t+1ub9kD+kKmcT0IHr9iLgcLQaNMj/ha/7mTysfYvEbGGQmWf"
             "cx/oCZbmy+YXzQVywV0zWMhW5W6o/lVb1J/jpKYeHqVoYhsjvJ8AVDDn7V6SZKmGhD9DqJJH+xvRLk2rCAuRmwJzDnH5A/UVLe7eV5ox2n03bUbXrMpdKDhonmo5b8zM"
             "4pZk3cyKai9F17rkEBxp8Yt2TkC6uzIG/5SFlW/F4pHW53CtPINsTC3dk0OHriRSDDoBjxMZ5lgis1U+U+YbF++3yrtXNcLDe6PnBlc/6dTB80h7sbf9oJkczgOmOAaz")
SIGN = [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "installer/sign.ps1")]
# Writes down how it was started, and goes on until somebody takes its folder away.
STAND_IN = "import sys, time; open(sys.argv[0] + '.txt', 'w').write(' '.join(sys.argv[1:])); time.sleep(1.5)"
# Says that it is still there once everybody else has ended.
LASTING = """
import os, sys, time
end = time.monotonic() + 60
while not os.path.exists(sys.argv[0] + ".alone") and time.monotonic() < end:
    time.sleep(0.05)
open(sys.argv[0] + ".txt", "w").write("goes on")
"""
# Window, service and backend as they start each other, each in the job that MirrorHand puts it into. The backend starts the installer.
WINDOW = """
import ctypes, subprocess, sys
from mirrorhand import airplay
service = subprocess.Popen([sys.executable, "-c", *sys.argv[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=0x08000000)
job, limits = airplay._k.CreateJobObjectW(None, None), airplay._Limits(flags=0x2800)  # as in app/src/service.rs
assert airplay._k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
assert airplay._k.AssignProcessToJobObject(job, int(service._handle))
service.stdin.write(b"go\\n"); service.stdin.flush()
print(service.stdout.readline().decode().strip(), flush=True)
sys.stdin.readline()
"""
SERVICE = """
import subprocess, sys
from mirrorhand import airplay
sys.stdin.readline()
backend = subprocess.Popen([sys.executable, "-c", *sys.argv[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=0x08000000)
airplay.tie(backend, children=False)
backend.stdin.write(b"go\\n"); backend.stdin.flush()
print(backend.stdout.readline().decode().strip(), flush=True)
sys.stdin.readline()
"""
BACKEND = """
import sys
from pathlib import Path
from mirrorhand import update
sys.stdin.readline()
version, size, sha256, file = sys.argv[1:]
try:
    update.start(Path(file), update.Release(version, int(size), sha256))
    print("started", flush=True)
except Exception as e:
    print(e, flush=True)
sys.stdin.readline()
"""


class GitHub(ThreadingHTTPServer):
    """Leads from «latest» to the version, and from there to the place of the file, as GitHub does."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Answer)
        self.site = f"http://127.0.0.1:{self.server_port}/releases"
        self.version, self.files, self.asked, self.lead, self.status, self.promise, self.pause = "9.9.9", {}, [], None, 200, 0, 0


class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        s = self.server
        s.asked.append(self.path)
        latest, stored = "/releases/latest/download/", "/stored/"
        if s.status != 200:
            self.send_error(s.status)
        elif self.path.startswith("/releases/"):
            self.send_response(302)
            self.send_header("Location", s.lead or self.path.replace(latest, f"/releases/download/v{s.version}/") if latest in self.path
                             else stored + self.path.rsplit("/", 1)[1])
            self.end_headers()
        elif (data := s.files.get(self.path.removeprefix(stored))) is None:
            self.send_error(404)
        else:
            self.send_response(200)
            self.send_header("Content-Length", str(len(data) + s.promise))
            self.end_headers()
            with contextlib.suppress(OSError):
                for i in range(0, len(data), 1 << 16):
                    self.wfile.write(data[i:i + (1 << 16)])
                    time.sleep(s.pause)

    def log_message(self, *args):
        pass


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="Käse & Brot ", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.keys = Path(folder.name)
        cls.key = cls.sign("new").strip()
        cls.sign("backup", cls.keys / "key.xml")
        secret = dict(re.findall(r"<(D|Modulus)>(.*?)</", (cls.keys / "key.xml").read_text()))
        cls.secret = [int.from_bytes(base64.b64decode(secret[name])) for name in ("D", "Modulus")]

    @classmethod
    def sign(cls, *args, keys=None):
        done = subprocess.run([*SIGN, *map(str, args)], env=os.environ | {"MIRRORHAND_RELEASE": str(keys or cls.keys)}, capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="Käse & Brot ", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for patch in mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.folder / "home")}), mock.patch.object(update, "KEY", self.key):
            patch.start()
            self.addCleanup(patch.stop)
        self.github = GitHub()
        threading.Thread(target=self.github.serve_forever, daemon=True).start()
        self.addCleanup(self.github.server_close)
        self.addCleanup(self.github.shutdown)
        self.site = self.github.site

    def note(self, line):
        """Signed like sign.ps1 does it, but without starting PowerShell each time."""
        block = b"\x00\x01" + b"\xff" * 330 + b"\x00" + update.SHA256 + hashlib.sha256(line).digest()
        return line + b"\n" + base64.b64encode(pow(int.from_bytes(block), *self.secret).to_bytes(384)) + b"\n"

    def offer(self, version="9.9.9", data=b"MZ" + bytes(300_000)):
        name = f"MirrorHand-Setup-{version}.exe"
        self.github.version = version
        self.github.files = {name: data, "MirrorHand-Setup.sig": self.note(f"MirrorHand {version} {len(data)} {hashlib.sha256(data).hexdigest()}".encode())}
        return name

    def assertRefused(self, code, function, *args, **options):
        with self.assertRaises(PhoneError) as refused:
            function(*args, **options)
        self.assertEqual(refused.exception.code, code, refused.exception)
        self.assertEqual(list((self.folder / "home").rglob("*.exe")), [])


class Looking(Case):
    def test_a_new_version(self):
        self.offer()
        with tempfile.TemporaryDirectory(prefix="curl", ignore_cleanup_errors=True) as folder, mock.patch.dict(os.environ, {"CURL_HOME": folder}):
            Path(folder, ".curlrc").write_text('connect-to = "::127.0.0.1:9"')  # settings of the person, which would lead to nowhere
            release = update.look(self.site)
        self.assertEqual((release.version, release.size, release.sha256), ("9.9.9", 300_002, hashlib.sha256(b"MZ" + bytes(300_000)).hexdigest()))

    def test_the_same_and_an_older_version(self):
        for version in update.__version__, "0.0.9":
            self.offer(version)
            self.assertIsNone(update.look(self.site), version)
        with mock.patch.object(update, "__version__", "9.10.0"):  # as numbers, not as text
            self.offer("9.9.9")
            self.assertIsNone(update.look(self.site))

    def test_nothing_published_yet(self):
        self.assertIsNone(update.look(self.site))

    def test_no_answer(self):
        self.offer()
        self.github.status = 500
        self.assertRefused("UPDATE_FAILED", update.look, self.site)
        self.assertRefused("UPDATE_FAILED", update.look, "http://127.0.0.1:9")

    def test_a_wrong_signature(self):
        self.offer()
        with mock.patch.object(update, "KEY", KEY):  # signed, but not with the key of the owner
            self.assertRefused("UPDATE_REFUSED", update.look, self.site)
        self.github.files["MirrorHand-Setup.sig"] = bytes(4000)  # curl stops at 2000
        self.assertRefused("UPDATE_FAILED", update.look, self.site)

    def test_a_changed_or_missing_signature(self):
        good = self.note(b"MirrorHand 9.9.9 5 " + b"a" * 64)
        self.assertEqual(update._read(good), ("9.9.9", 5, "a" * 64))
        line, signature = good.splitlines()
        longer = base64.b64encode((int.from_bytes(base64.b64decode(signature)) + self.secret[1]).to_bytes(385))  # the same number for RSA
        for bad in (b"", b"\n", line, line + b"\n", line + b"\n!", line.replace(b"9.9.9", b"9.9.8") + b"\n" + signature, line + b" \n" + signature,
                    line + b"\n" + signature[:-8], line + b"\n" + longer, b"\xff\xfe" + good, b"<html>Sign in to this network</html>"):
            with self.subTest(bad=bad[:40]):
                self.assertRefused("UPDATE_REFUSED", update._read, bad)

    def test_the_signature_of_another_text(self):
        """The key only ever signs this one kind of line. If that changes one day, an older MirrorHand must not misread it."""
        for line in "MirrorHand 9.9.9 5", "MirrorHand 9.9 5 " + "a" * 64, "Other 9.9.9 5 " + "a" * 64, "MirrorHand 9.9.9 5 ../../x":
            self.assertRefused("UPDATE_REFUSED", update._read, self.note(line.encode()))

    def test_the_way_leads_only_to_web_servers(self):
        self.offer()
        for place in (self.folder / "MirrorHand-Setup.sig").as_uri(), "https://127.0.0.1:9/x":
            self.github.lead = place
            self.assertRefused("UPDATE_FAILED", update.look, self.site)


class Fetching(Case):
    def test_from_the_signature_of_the_owner_to_the_installer(self):
        data, parts, name = b"MZ" + os.urandom(1_000_000), [], self.offer()
        (self.folder / name).write_bytes(data)
        self.sign("sign", self.folder / name)
        self.github.files = {name: data, "MirrorHand-Setup.sig": (self.folder / "MirrorHand-Setup.sig").read_bytes()}
        self.github.pause = 0.05
        file = update.fetch(update.look(self.site), parts.append, self.site)
        self.assertEqual((file.name, file.read_bytes()), (name, data))
        self.assertEqual((parts, parts[-1]), (sorted(parts), 1.0))
        self.assertTrue(any(0 < part < 1 for part in parts), parts)
        self.assertEqual(self.github.asked[-2:], [f"/releases/download/v9.9.9/{name}", f"/stored/{name}"])

    def test_a_second_time(self):
        name, release = self.offer(), update.look(self.site)
        update.fetch(release, site=self.site)
        self.assertEqual(update.fetch(release, site=self.site).name, name)
        self.assertEqual(len(list((self.folder / "home/update").iterdir())), 1)

    def test_a_damaged_download(self):
        name, release = self.offer(), update.look(self.site)
        good = self.github.files[name]
        for bad in good[:-1] + b"x", good[:-1], good + b"x", b"":
            self.github.files[name] = bad
            self.assertRefused("UPDATE_FAILED" if len(bad) > len(good) else "UPDATE_REFUSED", update.fetch, release, site=self.site)

    def test_the_connection_breaks(self):
        self.offer()
        release = update.look(self.site)
        self.github.promise = 10
        self.assertRefused("UPDATE_FAILED", update.fetch, release, site=self.site)
        self.github.shutdown()
        self.github.server_close()
        self.assertRefused("UPDATE_FAILED", update.fetch, release, site=self.site)

    def test_a_file_without_end(self):
        name, release = self.offer(), update.look(self.site)
        self.github.files[name], self.github.promise, self.github.pause = bytes(50_000_000), -50_000_000 + release.size, 0.001
        self.assertRefused("UPDATE_REFUSED", update.fetch, release, site=self.site)  # curl stops at the promised length

    def test_the_person_cancels(self):
        class Cancel(Exception):
            pass

        def progress(part):
            if part > 0.1:
                raise Cancel
        self.offer(data=b"MZ" + bytes(3_000_000))
        self.github.pause = 0.1
        release = update.look(self.site)
        with self.assertRaises(Cancel):
            update.fetch(release, progress, self.site)
        self.assertEqual(list((self.folder / "home").rglob("*.exe")), [])


class Starting(Case):
    def setUp(self):
        super().setUp()
        try:
            subprocess.run([sys.executable, "-c", ""], creationflags=update.BREAK_AWAY)
        except PermissionError:  # these tests run inside a job that keeps its programs, as some services for tests have it
            patch = mock.patch.object(update, "BREAK_AWAY", 0)
            patch.start()
            self.addCleanup(patch.stop)

    def fetched(self, code=STAND_IN):
        file = self.folder / "stand-in.exe"
        program(file, code)
        self.offer(data=file.read_bytes())
        release = update.look(self.site)
        return update.fetch(release, site=self.site), release

    def test_the_installer_starts_and_cleans_up_after_itself(self):
        file, release = self.fetched()
        update.start(file, release)
        note, end = Path(f"{file}.txt"), time.monotonic() + 30
        while not (note.exists() and note.read_text()) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(note.read_text(), "/SILENT /NORESTART")
        self.assertTrue(file.exists())
        env = os.environ | {"PYTHONPATH": str(ROOT)}
        subprocess.run([sys.executable, "-m", "mirrorhand.update", "clean"], env=env, cwd=self.folder, check=True, timeout=60)  # waits for its end
        self.assertFalse(file.parent.exists())

    def test_the_installer_outlives_the_program_that_has_started_it(self):
        """With the real jobs around the backend, which end everything that belongs to MirrorHand together with it."""
        file, release = self.fetched(LASTING)
        env = os.environ | {"PYTHONPATH": str(ROOT)}
        for name, chain in (("window", [WINDOW, SERVICE, BACKEND]), ("console", [SERVICE, BACKEND])):
            with self.subTest(name):
                note, alone = Path(f"{file}.txt"), Path(f"{file}.alone")
                first = subprocess.Popen([sys.executable, "-c", *chain, release.version, str(release.size), release.sha256, str(file)], env=env,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
                if name == "console":  # nobody else gives the sign to begin
                    first.stdin.write("go\n")
                    first.stdin.flush()
                self.assertEqual(first.stdout.readline().strip(), "started")
                first.kill()  # Windows ends the others now
                first.communicate()
                time.sleep(0.5)
                alone.touch()
                end = time.monotonic() + 20
                while not (note.exists() and note.read_text()) and time.monotonic() < end:
                    time.sleep(0.05)
                self.assertTrue(note.exists(), "the installer has ended together with MirrorHand")
                note.unlink()
                alone.unlink()

    def test_somebody_changes_the_file_in_between(self):
        file, release = self.fetched()
        file.write_bytes(file.read_bytes() + b"x")
        self.assertRefused("UPDATE_REFUSED", update.start, file, release)

    def test_windows_does_not_start_it(self):
        self.offer(data=b"not a program")
        release = update.look(self.site)
        file = update.fetch(release, site=self.site)
        with self.assertRaises(PhoneError) as failed:
            update.start(file, release)
        self.assertEqual(failed.exception.code, "UPDATE_FAILED")
        self.assertIn(str(file), failed.exception.detail)

    def test_cleaning_gives_up_and_does_nothing_if_there_is_nothing(self):
        update.clean()
        file, _ = self.fetched()
        with file.open("rb"):
            began = time.monotonic()
            update.clean(patience=0.6)
            self.assertLess(time.monotonic() - began, 5)
        self.assertTrue(file.exists())


class TheKey(unittest.TestCase):
    def test_the_key_of_the_owner(self):
        """This shows that KEY is its public part."""
        self.assertTrue(update._signed(OWNER, base64.b64decode(SIGNATURE)))
        self.assertFalse(update._signed(OWNER + b"0", base64.b64decode(SIGNATURE)))

    def test_backup_and_restore(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            first, second = Path(folder, "first"), Path(folder, "second")
            key = Case.sign("new", keys=first)
            Case.sign("backup", Path(folder, "key.xml"), keys=first)
            self.assertEqual(Case.sign("restore", Path(folder, "key.xml"), keys=second), key)
            self.assertNotIn(b"<D>", (second / "update.key").read_bytes())
            with self.assertRaises(RuntimeError):
                Case.sign("new", keys=second)  # a second key would lock out everybody who has MirrorHand

    def test_only_an_installer_gets_a_signature(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            Case.sign("new", keys=folder)
            Path(folder, "MirrorHand-Setup-1.0.0.exe").write_bytes(b"")
            Case.sign("sign", Path(folder, "MirrorHand-Setup-1.0.0.exe"), keys=folder)
            for name in "other.exe", "MirrorHand-Try-1.0.0.exe":  # the second one is what build.py makes for a try
                Path(folder, name).write_bytes(b"")
                with self.subTest(name), self.assertRaises(RuntimeError):
                    Case.sign("sign", Path(folder, name), keys=folder)


if __name__ == "__main__":
    unittest.main()
