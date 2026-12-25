# SPDX-License-Identifier: FSL-1.1-MIT
"""The web server with real connections and real files. It listens on 127.0.0.1 only; 127.0.0.2 plays the other device in the Wi-Fi."""

import contextlib
import ctypes
import http.client
import io
import json
import os
import random
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from share_double import Iphone, Web

from mirrorhand import share
from mirrorhand.model import Element, PhoneError, Screen
from mirrorhand.share import Clip, Share, clean_name, finish, from_phone, receive_files, send_files, text_to_phone

HERE = "127.0.0.1"
PATIENCE = 60.0  # s for what comes at once on a PC that has nothing else to do


@contextlib.contextmanager
def locked(path):
    """Another program that lets nobody else at the file."""
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(str(path), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()
    try:
        yield
    finally:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))


def until(condition):
    end = time.monotonic() + PATIENCE
    while not condition():
        assert time.monotonic() < end, "waited in vain"
        time.sleep(0.01)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.inbox = self.folder / "received"
        self.set(LINGER=0)

    def set(self, **values):
        for name, value in values.items():
            patch = mock.patch.object(share, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def share(self, kind="files", **more):
        s = Share(kind, host=HERE, folder=self.inbox, **more)
        self.addCleanup(self.end, s)
        return s

    def end(self, s):
        with mock.patch.object(share, "LINGER", 0):
            s.close()
            until(lambda: s._server.socket.fileno() == -1)

    def file(self, name, content=b"content"):
        path = self.folder / name
        path.write_bytes(content)
        return path


class Names(unittest.TestCase):
    def test_dangerous_names_become_harmless(self):
        for name, clean in (
            ("photo.jpg", "photo.jpg"),
            ("../../Windows/System32/evil.dll", "evil.dll"),
            ("C:\\Users\\me\\Startup\\run.bat", "run.bat"),
            ("photo.jpg:hidden.exe", "photo.jpg_hidden.exe"),
            ("photo\u202egpj.exe", "photogpj.exe"),
            ("in\u200bvisible\ufeff.txt", "invisible.txt"),
            ("line\r\nbreak\x00.txt", "line break.txt"),
            ('<a>|"b"?*.txt', "_a___b___.txt"),
            ("CON", "_CON"), ("nul.txt", "_nul.txt"), ("Com1 .tar.gz", "_Com1 .tar.gz"), ("LPT².log", "_LPT².log"), ("conin$", "_conin$"),
            ("console.txt", "console.txt"), ("com10.txt", "com10.txt"),
            ("trailing. . .", "trailing"), ("  .hidden", "hidden"),
            ("", "file"), ("...", "file"), ("/", "file"), ("\ud83d", "file"),
            ("Zu\u0308rich \u00a0 \u2003 Ferien.heic", "Zürich Ferien.heic"),
            ("日本語 🙂.png", "日本語 🙂.png"),
            ("trip.URL", "trip.URL_"), ("a.lnk", "a.lnk_"), ("b" * 200 + ".library-ms", "b" * 109 + ".library-ms_"), ("my.url.txt", "my.url.txt"),
        ):
            with self.subTest(name=name):
                self.assertEqual(clean_name(name), clean)

    def test_long_names_keep_their_ending(self):
        self.assertEqual(clean_name("a" * 300 + ".jpeg"), "a" * 115 + ".jpeg")
        self.assertEqual(clean_name("a." + "b" * 300), "a." + "b" * 19)
        self.assertEqual(clean_name("a" * 114 + " " * 9 + ".jpeg"), "a" * 114 + ".jpeg")

    def test_any_name_makes_exactly_one_file_in_the_folder(self):
        some = random.Random(5)
        parts = [*"ab.  :\\/*?<>|\"$¹٣", "con", "NUL", "com1", ".txt", "\u202e", "\x07", "\n", "é", "e\u0301", "🙂", "ﬁ", "..", "aux.", "\ud800"]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            for _ in range(400):
                name = clean_name("".join(some.choices(parts, k=some.randint(0, 9))))
                (Path(tmp) / name).write_bytes(b"x")
                self.assertEqual(os.listdir(tmp), [name])
                os.remove(Path(tmp) / name)


class Security(Case):
    def setUp(self):
        super().setUp()
        self.file("private.txt", b"private")
        self.s = self.share(files=[self.file("photo.jpg", b"picture")])
        self.web = Web(self.s.url)

    def raw(self, data, address=HERE):
        """Send bytes as they are and read until the server closes."""
        with socket.create_connection((HERE, self.s._server.server_address[1]), 5, (address, 0)) as c:
            c.sendall(data)
            c.shutdown(socket.SHUT_WR)
            out = b""
            with contextlib.suppress(ConnectionError):
                while block := c.recv(65536):
                    out += block
            return out

    def test_the_page_comes_with_strict_rules_for_the_browser(self):
        status, headers, content = self.web.ask("GET", "")
        self.assertEqual(status, 200)
        nonce = re.search(r"script-src 'nonce-([\w-]{16,})'", headers["Content-Security-Policy"])[1]
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn(f'<script nonce="{nonce}">'.encode(), content)
        self.assertNotIn(b"{nonce}", content)
        self.assertNotIn(nonce.encode(), self.web.ask("GET", "")[2])
        self.assertEqual((headers["Referrer-Policy"], headers["Cache-Control"], headers["X-Content-Type-Options"]), ("no-referrer", "no-store", "nosniff"))
        self.assertIsNone(headers["Server"])

    def test_without_the_secret_there_is_nothing_and_the_place_stays_free(self):
        for path in ("/", "/state", "/favicon.ico", f"/{'0' * 24}/", f"/{self.s.secret[:-1]}/", f"/{self.s.secret.upper()}x/state", "/ü/", f"/{self.s.secret}"):
            with self.subTest(path=path):
                answer = self.raw(f"GET {path} HTTP/1.1\r\n\r\n".encode())
                self.assertTrue(answer.startswith(b"HTTP/1.1 404 "), answer)
                self.assertNotIn(b"MirrorHand", answer)
        self.assertIsNone(self.s.guest)
        self.assertEqual(self.web.ask("GET", "")[0], 200)

    def test_every_page_has_its_own_long_secret(self):
        other = self.share()
        self.assertNotEqual(other.secret, self.s.secret)
        self.assertRegex(self.s.url, r"^http://127\.0\.0\.1:\d+/[0-9a-f]{24}/$")

    def test_only_the_first_device_gets_in(self):
        other = Web(self.s.url, "127.0.0.2")
        waiting = other.connect()  # was here before the iPhone, but does not know the secret yet
        waiting.connect()
        until(lambda: self.s._server.open)
        self.assertEqual(self.web.ask("GET", "file/0")[2], b"picture")
        waiting.request("GET", other.root + "file/0")
        self.assertEqual(waiting.getresponse().status, 404)
        waiting.close()
        with self.assertRaises((ConnectionError, http.client.RemoteDisconnected)):
            other.ask("GET", "file/0")
        self.assertEqual(self.web.ask("GET", "file/0")[2], b"picture")

    def test_listens_on_one_address_only(self):
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.2", self.s._server.server_address[1]), 0.3)

    def test_no_list_of_files_and_no_path_from_outside(self):
        for path in ("file/", "file", "file/1", "file/00000", "file/-1", "file/0/", "file/0/../../private.txt", "file/private.txt", "file/%30", "private.txt",
                     "../private.txt", "..\\private.txt", "%2e%2e/private.txt", "file/0:Zone.Identifier", "up/0/0", "begin", "//"):
            with self.subTest(path=path):
                answer = self.raw(f"GET /{self.s.secret}/{path} HTTP/1.1\r\n\r\n".encode())
                self.assertRegex(answer, rb"^HTTP/1\.1 40[04] ")
                self.assertNotIn(b"private", answer)

    def test_senseless_requests_are_refused_and_do_no_harm(self):
        start = f"POST /{self.s.secret}/event HTTP/1.1\r\n".encode()
        for data in (
            b"", b"\r\n", b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03",  # the last one asks for https
            b"GET\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", start.replace(b"POST", b"BREW") + b"\r\n",
            start + b"\r\n{}", start + b"Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
            *(start + b"Content-Length: " + n + b"\r\n\r\n{}" for n in (b"-5", b"x", b"1", b"99", b"99999999")),
        ):
            with self.subTest(data=data[:60]):
                self.assertNotIn(b" 200 ", self.raw(data))
        file = {"name": "a", "size": 5, "modified": 1, "nth": 0}
        for path, body in (
            ("event", {}), ("event", {"name": "explode"}), ("event", {"name": ["done"]}), ("event", b"[]"), ("event", b"\xff"), ("event", b"[" * 10000),
            ("event", b'{"name": "alive"}' + b" " * 20000), ("paste", b"[" * 100000), ("paste", {"text": 5}),
            ("begin", {**file, "name": 5}), ("begin", {"name": "a", "size": 5}), ("begin", {**file, "size": -5}), ("begin", {**file, "size": "5"}),
        ):
            with self.subTest(path=path, body=body):
                self.assertEqual(self.web.ask("POST", path, body)[0], 400)
        self.assertEqual(self.web.ask("PUT", "up/0/0", b"")[0], 400)
        self.assertEqual(self.web.json("state")["over"], "")

    def test_strangers_do_not_learn_what_answers_here(self):
        for start in ("HEAD / HTTP/1.1", "OPTIONS * HTTP/1.1", "GET / HTTP/9.9", "GET /" + "x" * 70000 + " HTTP/1.1", "GET / HTTP/1.1\r\n" + "a: b\r\n" * 200):
            with self.subTest(start=start[:30]):
                answer = self.raw(f"{start}\r\n\r\n".encode())
                self.assertNotRegex(answer, rb"(?i)python|server|date|<html")

    def test_an_attempt_with_https_ends_at_once(self):
        """Safari tries that first for some addresses and must not have to wait before it falls back."""
        with socket.create_connection((HERE, self.s._server.server_address[1]), 5) as c:
            c.sendall(b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03")
            self.assertEqual(c.recv(1), b"")

    def test_nothing_is_printed_because_the_address_is_secret(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertNoLogs():
            self.web.ask("GET", "")
            self.web.ask("GET", "nothing")
            self.raw(b"NONSENSE\r\n\r\n")
        self.assertEqual(err.getvalue(), "")

    def test_one_device_cannot_take_all_the_places(self):
        self.set(PER_DEVICE=3)
        address = HERE, self.s._server.server_address[1]
        idle = [socket.create_connection(address, 5, ("127.0.0.2", 0)) for _ in range(5)]
        self.assertEqual([c.recv(1) for c in idle[3:]], [b"", b""])  # sent away
        self.assertEqual(self.web.ask("GET", "")[0], 200)
        for c in idle:
            c.close()
        until(lambda: not self.s._server.open)

    def slow(self, *addresses):
        """Connections that have begun to ask and say no more."""
        found = []
        for address in addresses:
            found.append(socket.create_connection((HERE, self.s._server.server_address[1]), PATIENCE, (address, 0)))
            self.addCleanup(found[-1].close)
            found[-1].sendall(b"G")
        return found

    def test_whoever_is_slow_does_not_keep_others_out(self):
        self.set(CONNECTIONS=4)
        first, *others = self.slow(*(f"127.0.0.{n}" for n in range(2, 6)))
        until(lambda: len(self.s._server.open) == 4)
        self.assertEqual(Web(self.s.url).ask("GET", "")[0], 200)
        self.assertEqual(first.recv(1), b"")  # the oldest one has made room
        others[0].settimeout(0.2)
        with self.assertRaises(TimeoutError):
            others[0].recv(1)

    def test_silent_connections_of_one_device(self):
        self.set(SILENT=2)
        *_, last = self.slow("127.0.0.2", "127.0.0.2", "127.0.0.2")
        self.assertEqual(last.recv(1), b"")
        self.assertEqual(Web(self.s.url).ask("GET", "")[0], 200)

    def test_there_is_a_limit_for_all_devices_together(self):
        """If everybody is really at work, nobody is sent away for a newcomer."""
        self.set(CONNECTIONS=2)
        go_on, state = threading.Event(), Share.state
        self.addCleanup(go_on.set)
        with mock.patch.object(Share, "state", lambda s: go_on.wait(PATIENCE) and state(s)):
            busy = [socket.create_connection((HERE, self.s._server.server_address[1]), PATIENCE) for _ in range(2)]
            for c in busy:
                self.addCleanup(c.close)
                c.sendall(f"GET /{self.s.secret}/state HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            until(lambda: len(self.s._server.open) == 2 and not self.s._server.silent)
            with self.assertRaises(OSError):
                Web(self.s.url).ask("GET", "")
            go_on.set()
            self.assertEqual([c.recv(12) for c in busy], [b"HTTP/1.1 200"] * 2)

    def test_a_head_that_comes_byte_by_byte(self):
        self.set(HEAD_TIME=0.5)
        [c], began = self.slow("127.0.0.2"), time.monotonic()
        with self.assertRaises(OSError):
            while time.monotonic() - began < PATIENCE:
                c.sendall(b"E")
                time.sleep(0.05)
        self.assertLess(time.monotonic() - began, 3)

    def test_a_silent_connection_is_closed(self):
        self.set(HEAD_TIME=0.2)
        with socket.create_connection((HERE, self.s._server.server_address[1]), PATIENCE) as c:
            self.assertEqual(c.recv(1), b"")

    def test_a_connection_that_has_asked_may_wait_and_send_slowly(self):
        """Safari keeps it for the next request, and a film takes its time."""
        self.set(HEAD_TIME=0.3)
        s = self.share("upload")
        Web(s.url).begin("a.txt", 8)
        with contextlib.closing(http.client.HTTPConnection(HERE, s._server.server_address[1], timeout=PATIENCE)) as c:
            c.request("GET", f"/{s.secret}/state")
            c.getresponse().read()
            same = c.sock
            time.sleep(0.6)
            c.putrequest("PUT", f"/{s.secret}/up/0/0")
            c.putheader("Content-Length", "8")
            c.endheaders()
            for _ in range(8):
                time.sleep(0.08)
                c.send(b"x")
            self.assertEqual((c.getresponse().status, c.sock), (200, same))

    def test_an_error_of_our_own_is_logged_and_the_server_lives_on(self):
        with mock.patch.object(Share, "state", side_effect=RuntimeError("bug")), self.assertLogs("mirrorhand.share", "ERROR") as logs:
            with self.assertRaises((ConnectionError, http.client.RemoteDisconnected)):
                self.web.ask("GET", "state")
            until(lambda: logs.output)
        self.assertNotIn(self.s.secret, logs.output[0])
        self.assertEqual(self.web.ask("GET", "state")[0], 200)


class ToThePhone(Case):
    def test_the_list_names_the_files_in_order(self):
        s = self.share(files=[self.file("Zürich 🙂.HEIC", b"1"), self.file("film.mov", b"22"), *map(self.file, ("song.mp3", "paper.pdf", "page.html"))])
        state = Web(s.url).json("state")
        self.assertEqual([(f["name"], f["kind"]) for f in state["files"]], [
            ("Zürich 🙂.HEIC", "image"), ("film.mov", "video"), ("song.mp3", "audio"), ("paper.pdf", "application"), ("page.html", "application")])
        self.assertEqual([f["size"] for f in state["files"]][:2], [1, 2])
        self.assertNotIn(str(self.folder), json.dumps(state).replace("\\\\", "\\"))

    def test_a_file_arrives_with_its_name_and_never_runs_in_the_browser(self):
        content = random.Random(1).randbytes(700_000)
        s = self.share(files=[self.file("Zürich; \"a\".jpg".replace('"', "'"), content), self.file("page.html", b"<script>")])
        web = Web(s.url)
        status, headers, body = web.ask("GET", "file/0?3")
        self.assertEqual((status, headers["Content-Type"], body == content), (200, "image/jpeg", True))
        self.assertEqual(headers["Content-Disposition"], "attachment; filename*=utf-8''Z%C3%BCrich%3B%20%27a%27.jpg")
        headers = web.ask("GET", "file/1")[1]
        self.assertEqual((headers["Content-Type"], headers["Content-Security-Policy"]), ("application/octet-stream", "default-src 'none'"))
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))

    def test_parts_of_a_file(self):
        """Safari asks for the first two bytes of a video, then for parts, and after a break for the rest."""
        web = Web(self.share(files=[self.file("film.mp4", bytes(range(100))), self.file("empty.mp4", b"")]).url)
        tag = web.ask("GET", "file/0")[1]["ETag"]
        for wanted, status, start, stop in (
            ("bytes=0-1", 206, 0, 2), ("bytes=10-19", 206, 10, 20), ("bytes=90-", 206, 90, 100), ("bytes=-5", 206, 95, 100), ("bytes=0-999", 206, 0, 100),
            ("bytes=-999", 206, 0, 100), ("bytes=0-1,5-6", 200, 0, 100), ("bytes=-", 200, 0, 100), ("lines=1-2", 200, 0, 100),
        ):
            with self.subTest(wanted=wanted):
                got, headers, body = web.ask("GET", "file/0", headers={"Range": wanted, "If-Range": tag})
                self.assertEqual((got, body), (status, bytes(range(start, stop))))
                self.assertEqual(headers["Content-Range"], f"bytes {start}-{stop - 1}/100" if status == 206 else None)
        for path, wanted, size in (("file/0", "bytes=100-", 100), ("file/0", "bytes=5-3", 100), ("file/1", "bytes=0-1", 0)):
            status, headers, body = web.ask("GET", path, headers={"Range": wanted})
            self.assertEqual((status, headers["Content-Range"], body), (416, f"bytes */{size}", b""))
        self.assertEqual(web.ask("GET", "file/1")[2], b"")

    def test_after_a_break_the_rest_of_the_same_file_or_all_of_the_new_one(self):
        path = self.file("film.mp4", b"old" * 1000)
        web = Web(self.share(files=[path]).url)
        tag = web.ask("GET", "file/0")[1]["ETag"]
        path.write_bytes(b"new!" * 1000)
        status, _, body = web.ask("GET", "file/0", headers={"Range": "bytes=1500-", "If-Range": tag})
        self.assertEqual((status, body), (200, b"new!" * 1000))

    def test_a_file_that_is_gone_or_busy_later(self):
        gone, busy = self.file("gone.jpg"), self.file("busy.jpg")
        web = Web(self.share(files=[gone, busy]).url)
        gone.unlink()
        self.assertEqual(web.ask("GET", "file/0")[0], 404)
        with locked(busy):
            self.assertEqual(web.ask("GET", "file/1")[0], 404)
        self.assertEqual(web.ask("GET", "file/1")[2], b"content")

    def test_a_file_that_gets_shorter_on_the_way_does_not_leave_the_iphone_waiting(self):
        path = self.file("film.mp4", bytes(40_000_000))
        web = Web(self.share(files=[path]).url)
        c = web.connect()
        self.addCleanup(c.close)
        c.request("GET", web.root + "file/0")
        r = c.getresponse()
        r.read(1000)
        os.truncate(path, 20_000_000)
        with self.assertRaises(http.client.IncompleteRead):
            r.read()

    def test_what_cannot_be_read_is_said_at_once(self):
        busy = self.file("busy.txt")
        with locked(busy):
            for path, word in ((busy, "busy.txt"), (self.folder / "missing.txt", "missing.txt"), (self.folder, "ZIP")):
                with self.subTest(path=path), self.assertRaises(PhoneError) as e:
                    Share("files", files=[self.file("good.txt"), path], host=HERE)
                self.assertEqual(e.exception.code, "FILE_NOT_READABLE")
                self.assertIn(word, e.exception.detail)
                self.assertNotIn(str(self.folder.parent), e.exception.detail)


class FromThePhone(Case):
    def setUp(self):
        super().setUp()
        self.s = self.share("upload")
        self.web = Web(self.s.url)

    def names(self):
        return sorted(p.name for p in self.inbox.iterdir())

    def test_several_files_arrive_as_they_are(self):
        photo, film = random.Random(2).randbytes(900_000), random.Random(3).randbytes(1_500_000)
        self.assertTrue(self.web.send("IMG_1.HEIC", photo, 0)["done"])
        self.assertTrue(self.web.send("Ferien/Film.mov", film, 1)["done"])
        self.assertTrue(self.web.send("empty.txt", b"", 2)["done"])
        self.assertEqual(self.names(), ["Film.mov", "IMG_1.HEIC", "empty.txt"])
        self.assertEqual((self.inbox / "IMG_1.HEIC").read_bytes(), photo)
        self.assertEqual(self.s.clip, Clip("", (self.inbox / "IMG_1.HEIC", self.inbox / "Film.mov", self.inbox / "empty.txt")))
        self.assertEqual((self.inbox / "Film.mov").read_bytes(), film)
        self.assertEqual([f["name"] for f in self.web.json("state")["got"]], ["IMG_1.HEIC", "Film.mov", "empty.txt"])

    def test_received_files_carry_the_mark_of_the_web(self):
        self.web.send("tool.exe", b"MZ")
        self.assertIn("ZoneId=3", Path(f"{self.inbox / 'tool.exe'}:Zone.Identifier").read_text())

    def test_nothing_is_ever_overwritten(self):
        self.inbox.mkdir()
        (self.inbox / "image.jpg").write_bytes(b"mine")
        self.web.send("image.jpg", b"first", 0)
        self.web.send("IMAGE.jpg", b"second", 1)
        self.assertEqual(self.names(), ["IMAGE (3).jpg", "image (2).jpg", "image.jpg"])
        self.assertEqual((self.inbox / "image.jpg").read_bytes(), b"mine")

    def test_the_same_file_again_is_not_sent_twice(self):
        self.web.send("a.jpg", b"12345")
        self.assertEqual(self.web.begin("a.jpg", 5), {"id": 0, "at": 5, "done": True})
        self.assertEqual(self.names(), ["a.jpg"])

    def test_goes_on_where_the_connection_broke(self):
        content = random.Random(4).randbytes(3_000_000)
        start = self.web.begin("film.mov", len(content))
        self.assertEqual(start, {"id": 0, "at": 0, "done": False})
        c = self.web.connect()
        c.putrequest("PUT", self.web.root + "up/0/0")
        c.putheader("Content-Length", str(len(content)))
        c.endheaders(content[:1_000_000])
        until(lambda: self.web.begin("film.mov", len(content))["at"] == 1_000_000)
        c.close()
        self.assertEqual(self.web.json("state")["rest"], [{"name": "film.mov", "size": len(content), "modified": 1, "nth": 0}])
        self.assertEqual(self.s.clip.files, ())
        self.assertTrue(self.web.send("film.mov", content)["done"])
        self.assertEqual((self.inbox / "film.mov").read_bytes(), content)
        self.assertEqual(self.names(), ["film.mov"])

    def test_a_new_connection_replaces_one_that_hangs(self):
        """The iPhone has changed the Wi-Fi point: the PC still waits on the old connection when the new one arrives."""
        content = random.Random(6).randbytes(1_000_000)
        self.web.begin("film.mov", len(content))
        c = self.web.connect()
        self.addCleanup(c.close)
        c.putrequest("PUT", self.web.root + "up/0/0")
        c.putheader("Content-Length", str(len(content)))
        c.endheaders(content[:400_000])
        until(lambda: self.s._uploads[0].got == 400_000)
        self.assertTrue(self.web.send("film.mov", content)["done"])
        c.send(content[400_000:])  # too late: this must not get into the file
        self.assertEqual(c.getresponse().status, 409)
        self.assertEqual((self.inbox / "film.mov").read_bytes(), content)

    def test_wrong_place_or_too_much_is_refused(self):
        self.web.begin("a.txt", 10)
        for path, body in (("up/0/5", b"12345"), ("up/0/0", b"x" * 11)):
            self.assertEqual(self.web.ask("PUT", path, body)[0], 409)
        self.assertEqual(self.web.begin("a.txt", 10)["at"], 0)
        self.assertEqual(self.web.ask("PUT", "up/7/0", b"1")[0], 400)

    def test_a_refusal_arrives_although_the_content_comes_later(self):
        """If the PC had closed the connection by then, Windows would throw away the answer that is already here."""
        self.set(REFUSED=PATIENCE)
        self.web.begin("a.txt", 10)
        c = self.web.connect()
        self.addCleanup(c.close)
        c.putrequest("PUT", self.web.root + "up/0/5")
        c.putheader("Content-Length", "5")
        c.endheaders()
        time.sleep(0.2)
        c.send(b"12345")
        time.sleep(0.2)
        self.assertEqual(c.getresponse().status, 409)

    def test_who_does_not_stop_after_a_refusal_is_cut_off(self):
        with socket.create_connection((HERE, self.s._server.server_address[1]), 5) as c, self.assertRaises(OSError):
            c.sendall(b"PUT /nothing HTTP/1.1\r\nContent-Length: 99999999\r\n\r\n")
            for _ in range(100):
                c.sendall(bytes(2**20))

    def test_limits(self):
        self.set(MAX_FILES=2, MAX_BYTES=1000)
        self.assertEqual(self.web.begin("huge", 1001), {"error": "size"})
        self.web.begin("a", 600)
        self.assertEqual(self.web.begin("b", 401), {"error": "size"})
        self.web.begin("b", 400)
        self.assertEqual(self.web.begin("c", 0), {"error": "count"})
        self.assertEqual(self.web.begin("a", 600)["at"], 0)  # what has begun may go on

    def test_the_drive_never_gets_full(self):
        with mock.patch.object(share.shutil, "disk_usage", return_value=shutil._ntuple_diskusage(9e12, 9e12, share.SPARE + 1000)):
            self.assertEqual(self.web.begin("a", 1001), {"error": "full"})
            self.assertNotIn("error", self.web.begin("a", 600))
            self.assertEqual(self.web.begin("b", 500), {"error": "full"})

    def test_a_folder_that_cannot_be_used(self):
        self.inbox.write_text("a file is in the way")
        self.assertEqual(self.web.begin("a", 5), {"error": "folder"})

    def test_a_file_that_is_still_being_scanned_gets_its_name_later(self):
        content = b"12345"
        self.web.begin("a.txt", 5)
        self.web.ask("PUT", "up/0/0", content)
        with locked(self.s._uploads[0].part):
            self.assertEqual(self.web.begin("a.txt", 5), {"id": 0, "at": 5, "done": False})
        self.assertTrue(self.web.begin("a.txt", 5)["done"])

    def test_a_part_that_was_deleted_never_becomes_a_damaged_file(self):
        self.web.begin("a.txt", 5)
        self.web.ask("PUT", "up/0/0", b"123")
        self.s._uploads[0].part.unlink()
        with self.assertRaises((ConnectionError, http.client.RemoteDisconnected)):
            self.web.ask("PUT", "up/0/3", b"45")
        self.assertEqual(self.names(), [])

    def test_unfinished_files_do_not_stay_behind(self):
        self.web.send("whole.txt", b"12345")
        self.web.begin("half.txt", 1000, nth=1)
        c = self.web.connect()
        self.addCleanup(c.close)
        c.putrequest("PUT", self.web.root + "up/1/0")
        c.putheader("Content-Length", "1000")
        c.endheaders(b"123")
        until(lambda: self.s._uploads[1].got == 3)
        self.assertEqual(len(self.names()), 2)
        self.end(self.s)
        until(lambda: self.names() == ["whole.txt"])

    def test_leftovers_of_a_crash_are_removed_after_a_day(self):
        self.inbox.mkdir()
        old, fresh, foreign = (self.inbox / name for name in ("MirrorHand-0123abcd.part", "MirrorHand-0123abce.part", "MirrorHand notes.part"))
        for path in (old, fresh, foreign):
            path.write_bytes(b"x")
        for path in (old, foreign):
            os.utime(path, (time.time() - 90000,) * 2)
        self.web.send("a.txt", b"1")
        self.assertEqual(self.names(), ["MirrorHand notes.part", "MirrorHand-0123abce.part", "a.txt"])

    def test_two_files_at_the_same_time(self):
        contents = [random.Random(n).randbytes(2_000_000) for n in range(4)]
        threads = [threading.Thread(target=self.web.send, args=("image.jpg", c, n)) for n, c in enumerate(contents)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual({p.read_bytes() for p in self.inbox.iterdir()}, set(contents))


class Life(Case):
    def setUp(self):
        super().setUp()
        self.set(LINGER=PATIENCE)

    def test_ends_by_itself_and_tells_the_page(self):
        self.set(LIFE=0.4)
        s = self.share(files=[self.file("a.jpg")])
        web = Web(s.url)
        until(lambda: s.over)
        self.assertEqual(web.json("event", {"name": "alive"})["over"], "expired")
        self.assertEqual(web.ask("GET", "file/0")[0], 404)
        self.set(LINGER=0)
        until(lambda: s._server.socket.fileno() == -1)
        with self.assertRaises(OSError):
            socket.create_connection((HERE, s._server.server_address[1]), 0.3)
        self.assertFalse(s.wait("done"))

    def test_a_running_transfer_extends_it(self):
        self.set(LIFE=1000, GRACE=3000)
        web = Web(self.share("upload").url)
        state = web.begin("film.mov", 500) and web.json("state")
        self.assertEqual((state["over"], round(state["left"], -3)), ("", 1000))
        self.assertEqual(web.ask("PUT", "up/0/0", b"x" * 100)[0], 200)
        self.assertEqual(round(web.json("state")["left"], -3), 3000)

    def test_done_ends_it_but_not_a_running_download(self):
        content = random.Random(7).randbytes(30_000_000)
        s = self.share(files=[self.file("film.mp4", content)])
        web = Web(s.url)
        c = web.connect()
        self.addCleanup(c.close)
        c.request("GET", web.root + "file/0")
        r = c.getresponse()
        start = r.read(1000)
        self.assertEqual(web.json("event", {"name": "done"})["over"], "done")
        self.assertTrue(s.wait("done"))
        self.assertEqual(web.ask("GET", "file/0")[0], 404)  # no new one
        self.set(LINGER=0)
        time.sleep(0.3)
        self.assertEqual(web.json("state")["over"], "done")
        self.assertTrue(start + r.read() == content)
        until(lambda: s._server.socket.fileno() == -1)

    def test_closing_ends_the_waiting(self):
        s = self.share("upload")
        threading.Timer(0.2, s.close).start()
        self.assertFalse(s.wait("done"))
        s.close()

    def test_an_upload_ends_with_the_page(self):
        s = self.share("upload")
        web = Web(s.url)
        web.begin("a", 10)
        c = web.connect()
        self.addCleanup(c.close)
        c.putrequest("PUT", web.root + "up/0/0")
        c.putheader("Content-Length", "10")
        c.endheaders(b"123")
        until(lambda: s._uploads[0].got == 3)
        s.close()
        c.send(b"4567890")
        self.assertEqual(c.getresponse().status, 409)

    def test_no_address_no_page(self):
        with self.assertRaises(PhoneError) as e:
            Share("upload", host="192.0.2.1")  # not one of this PC
        self.assertEqual(e.exception.code, "NO_NETWORK")

    def test_the_own_address(self):
        try:
            address = share.own_address()
        except PhoneError as e:  # this PC is offline right now
            self.assertEqual(e.code, "NO_NETWORK")
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind((address, 0))  # only possible with an address of its own
        with mock.patch.object(share.socket.socket, "connect", side_effect=OSError(10051, "unreachable")), self.assertRaises(PhoneError) as e:
            share.own_address()
        self.assertEqual(e.exception.code, "NO_NETWORK")


class Progress(Case):
    def setUp(self):
        super().setUp()
        self.told = []

    def hear(self, done, total, name):
        self.told.append((time.monotonic(), done, total, name))

    def check(self, size, name):
        until(lambda: self.told and self.told[-1][1] == size)
        times, done, sizes, names = zip(*self.told, strict=True)
        self.assertEqual((set(sizes), set(names)), ({size}, {name}))
        self.assertEqual(list(done), sorted(done))
        self.assertTrue(all(b - a >= 0.1 for a, b in zip(times, times[1:], strict=False)), times)

    def test_a_file_from_the_iphone(self):
        web = Web(self.share("upload", on_progress=self.hear).url)
        web.begin("a/film.mov", 3000)
        for part in range(30):
            self.assertEqual(web.ask("PUT", f"up/0/{part * 100}", b"x" * 100)[0], 200)
        self.check(3000, "film.mov")

    def test_a_file_to_the_iphone(self):
        web = Web(self.share(files=[self.file("film.mp4", bytes(20_000_000))], on_progress=self.hear).url)
        self.assertEqual(len(web.ask("GET", "file/0")[2]), 20_000_000)
        self.check(20_000_000, "film.mp4")
        self.told.clear()
        self.assertEqual(len(web.ask("GET", "file/0", headers={"Range": "bytes=19999000-"})[2]), 1000)  # goes on after a break
        self.check(20_000_000, "film.mp4")

    def test_a_download_that_outlives_the_page_is_told_to_its_end(self):
        self.set(LINGER=0, EVERY=0.5)
        web = Web(self.share(files=[self.file("film.mp4", bytes(30_000_000))], on_progress=self.hear).url)
        c = web.connect()
        self.addCleanup(c.close)
        c.request("GET", web.root + "file/0")
        r = c.getresponse()
        r.read(1000)
        self.assertEqual(web.json("event", {"name": "done"})["over"], "done")
        r.read()
        self.check(30_000_000, "film.mp4")

    def test_a_listener_that_fails_does_not_stop_the_file(self):
        def hear(*progress):
            raise RuntimeError(progress)

        web = Web(self.share("upload", on_progress=hear).url)
        with self.assertLogs("mirrorhand.share", "WARNING") as log:
            self.assertTrue(web.send("film.mov", b"x" * 1000)["done"])
            until(lambda: log.output)
            self.assertTrue(web.send("next.mov", b"y" * 1000)["done"])
        self.assertIn("RuntimeError", log.output[0])
        self.assertNotIn("film", "".join(log.output))


class WithThePhone(Case):
    """The whole way: open the page, press keys, return to the app from before."""

    def setUp(self):
        super().setUp()
        self.set(OPEN_TIME=0.5, KEY_TIME=0.3)
        self.phone = Iphone()

    def to_phone(self, text, **more):
        return text_to_phone(text, self.phone, host=HERE, **more)

    def from_phone(self):
        return from_phone(self.phone, self.inbox, host=HERE)

    def fails(self, code, action, *args):
        with self.assertRaises(PhoneError) as e:
            action(*args)
        self.assertEqual(e.exception.code, code)
        until(lambda: not [t for t in threading.enumerate() if t.name == "share"])  # no server stays behind

    def test_short_text_is_typed_and_never_leaves_over_the_wifi(self):
        with mock.patch.object(share, "Share", side_effect=AssertionError):
            self.assertEqual(self.to_phone("It's 5\\6; ok"), "typed")
            self.assertEqual(self.to_phone("Grüsse", can_type=lambda text: "ü" in text), "typed")
        self.assertTrue(self.phone.pages["Notes"].endswith("It's 5\\6; okGrüsse"))
        self.assertEqual(len(self.phone.steps), 2)

    def test_what_the_iphone_would_change_or_the_keyboard_cannot_type_is_pasted(self):
        for text in ("Grüsse", "smile 🙂", 'say "hi"', "print('hi')", "a -- b", "two  spaces", "line\r\nbreak", "tab\t", "x" * 401):
            with self.subTest(text=text[:20]):
                self.phone = Iphone()
                self.assertEqual(self.to_phone(text), "pasted")
                self.assertTrue(self.phone.pages["Notes"].endswith(text.replace("\r\n", "\n")))
                self.assertEqual(self.phone.apps[0], "Notes")
                self.assertEqual(self.phone.tabs, Iphone().tabs)  # the tabs of the person are as before

    def test_long_text_with_everything_in_it_arrives_unchanged(self):
        text = "".join(random.Random(8).choices("aß語🙂\n\t\"'\\<>&%", k=200_000)) + "</script>\ud83d"
        self.assertEqual(self.to_phone(text), "pasted")
        self.assertTrue(self.phone.text == text)

    def test_only_into_the_clipboard(self):
        self.assertTrue(share.copy_to_phone("smile 🙂", self.phone, host=HERE))
        self.assertEqual((self.phone.text, self.phone.apps[0], self.phone.tabs), ("smile 🙂", "Notes", Iphone().tabs))
        self.assertNotIn("key cmd+v", self.phone.steps)

    def test_too_much_text(self):
        self.set(MAX_TEXT=1000)
        self.fails("TOO_LARGE", self.to_phone, "ü" * 501)
        self.assertEqual(self.phone.steps, [])

    def test_text_and_pictures_come_back(self):
        self.phone.text, self.phone.files = "Zoë 🙂\nsecond line", [("image.png", b"one"), ("image.png", b"two")]
        clip = self.from_phone()
        self.assertEqual(clip.text, "Zoë 🙂\nsecond line")
        self.assertEqual([p.read_bytes() for p in clip.files], [b"one", b"two"])
        self.assertEqual((self.phone.apps[0], self.phone.tabs), ("Notes", Iphone().tabs))

    def test_an_empty_clipboard(self):
        self.fails("CLIPBOARD_FAILED", self.from_phone)
        self.assertEqual((self.phone.apps[0], self.phone.tabs), ("Notes", Iphone().tabs))
        self.assertFalse(self.inbox.exists())

    def test_a_tap_helps_if_the_page_has_no_focus(self):
        self.phone.focus_at_once, self.phone.text = False, "text"
        self.assertEqual(self.from_phone().text, "text")
        self.assertIn("tap 250 542", self.phone.steps)
        self.assertEqual(self.to_phone("Grüsse"), "pasted")

    def test_a_picture_that_cannot_be_saved_is_not_left_out_silently(self):
        self.inbox.write_text("a file is in the way")
        self.phone.text, self.phone.files = "text", [("image.png", b"one")]
        self.fails("CLIPBOARD_FAILED", self.from_phone)

    def test_the_connection_breaks_off_in_the_middle(self):
        self.phone.text, real = "text", Web.json

        def json_(web, path, body=None):
            if path == "paste":
                self.phone.to_front("Mail")
                raise ConnectionError
            return real(web, path, body)

        with mock.patch.object(Web, "json", json_):
            self.fails("CLIPBOARD_FAILED", self.from_phone)

    def test_the_page_does_not_open(self):
        self.phone.loads = False
        self.fails("PAGE_NOT_OPENED", self.to_phone, "Grüsse")
        self.assertEqual(sum(s == "key enter" for s in self.phone.steps), 2)  # it has tried twice
        self.assertEqual(self.phone.apps[0], "Notes")
        self.assertNotIn("key cmd+w", self.phone.steps)

    def test_the_second_attempt_helps(self):
        self.phone.loads = False
        self.phone.hooks["key enter"] = lambda: setattr(self.phone, "loads", self.phone.steps.count("key enter") == 2)
        self.assertEqual(self.to_phone("Grüsse"), "pasted")
        self.assertEqual(self.phone.tabs, Iphone().tabs)

    def test_a_person_takes_over(self):
        """From then on every step of the program fails. It must not press anything, and no server may stay behind."""
        def human():
            raise PhoneError("HUMAN_IN_CONTROL")

        for step in ("open Safari", "key cmd+l", "key enter", "key cmd+a"):
            with self.subTest(step=step):
                self.phone = Iphone()
                self.phone.hooks[step] = lambda: self.phone.hooks.update({"": human}) or human()
                self.fails("HUMAN_IN_CONTROL", self.to_phone, "Grüsse")

    def test_nothing_is_pressed_in_another_app(self):
        """The person goes to another app just before the keys are pressed."""
        real = Share.wait

        def wait(s, event, *args):
            found = real(s, event, *args)
            if event == "ready":
                self.phone.to_front("Mail")
            return found

        with mock.patch.object(Share, "wait", wait):
            self.fails("CLIPBOARD_FAILED", self.to_phone, "Grüsse")
        self.assertEqual([s for s in self.phone.steps if "cmd+a" in s or "cmd+w" in s or s.startswith("tap")], [])

    def test_files_to_the_iphone(self):
        self.set(LINGER=PATIENCE)
        told = []
        s = send_files([self.file("photo.jpg", b"picture")], self.phone, host=HERE, on_progress=lambda *progress: told.append(progress))
        self.addCleanup(self.end, s)
        self.assertEqual(self.phone.apps[0], "Safari")
        self.assertEqual(self.phone.page.web.ask("GET", "file/0")[2], b"picture")
        threading.Timer(0.2, self.phone.page.report, ["done"]).start()
        self.assertEqual(finish(s, self.phone), Clip())
        self.assertEqual((self.phone.apps[0], self.phone.tabs), ("Notes", Iphone().tabs))
        self.assertEqual(told, [(7, 7, "photo.jpg")])

    def test_files_from_the_iphone(self):
        self.set(LINGER=PATIENCE)
        told = []
        s = receive_files(self.phone, self.inbox, host=HERE, on_progress=lambda *progress: told.append(progress))
        self.addCleanup(self.end, s)
        self.phone.page.web.send("photo.heic", b"picture")
        self.phone.page.report("done")
        clip = finish(s, self.phone)
        self.assertEqual([p.read_bytes() for p in clip.files], [b"picture"])
        self.assertEqual(self.phone.apps[0], "Notes")
        self.assertEqual(told, [(7, 7, "photo.heic")])

    def test_who_has_gone_on_alone_is_not_led_back(self):
        self.set(LINGER=PATIENCE)
        s = receive_files(self.phone, self.inbox, host=HERE)
        self.addCleanup(self.end, s)
        self.phone.page.report("done")
        self.phone.to_front("Mail")
        steps = len(self.phone.steps)
        finish(s, self.phone)
        self.assertEqual((self.phone.apps[0], len(self.phone.steps)), ("Mail", steps))

    def test_a_page_that_has_ended_too_early(self):
        s = receive_files(self.phone, self.inbox, host=HERE)
        self.phone.page.web.send("photo.heic", b"picture")
        s.close()
        self.assertEqual(len(finish(s, self.phone).files), 1)

    def test_the_folder_is_downloads_unless_told_otherwise(self):
        with mock.patch.object(share.winreg, "QueryValueEx", return_value=(r"%MOVED%\Downloads", share.winreg.REG_EXPAND_SZ)) as asked, \
                mock.patch.dict(os.environ, {"MOVED": str(self.folder)}):
            s = receive_files(self.phone, host=HERE)
            self.addCleanup(self.end, s)
            self.assertEqual((s.folder, asked.call_args[0][1]), (self.folder / "Downloads", share.DOWNLOADS))
            asked.side_effect = FileNotFoundError  # a Windows without this entry
            self.assertEqual(share.downloads(), Path.home() / "Downloads")
        self.assertEqual(self.phone.page.web.json("state")["folder"], "Downloads")
        self.assertTrue(share.downloads().is_absolute())  # the real one of this PC
        drive = Share("upload", folder="C:\\", host=HERE)  # nothing is written there
        self.addCleanup(self.end, drive)
        self.assertEqual(Web(drive.url).json("state")["folder"], "C:\\")

    def test_two_at_once_do_not_get_into_each_others_way(self):
        out = []
        threads = [threading.Thread(target=lambda t=t: out.append((t, self.to_phone(t)))) for t in ("ä" * 5, "ö" * 5, "ü" * 5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual({how for _, how in out}, {"pasted"})
        self.assertEqual(sorted(self.phone.pages["Notes"][-15:]), sorted("äääääöööööüüüüü"))


class GoingBack(unittest.TestCase):
    def back(self, phone, before=None):
        before = before or phone.screen()
        phone.to_front("Safari")
        steps = len(phone.steps)
        return share.go_back(phone, before), phone.steps[steps:]

    def test_a_swipe_along_the_lower_edge(self):
        phone = Iphone()
        self.assertEqual(self.back(phone), (True, ["swipe 130 1077 430 1077 ms=150"]))
        self.assertEqual(phone.apps[0], "Notes")

    def test_the_app_switcher_if_the_swipe_has_no_effect(self):
        phone = Iphone()
        phone.gesture_works = False
        self.assertEqual(self.back(phone), (True, ["swipe 130 1077 430 1077 ms=150", "apps", "tap 65 542"]))
        self.assertEqual(phone.apps[0], "Notes")

    def test_no_touch_on_a_page_of_the_person(self):
        """If the app switcher does not open, is not known for sure or shows no other card, a tap would hit what is open in Safari."""
        def other_place(phone):
            phone.edge = 40

        def few_words(phone):
            phone.tabs = ["Weather"]

        def another_page(phone):
            phone.hooks["apps"] = lambda: phone.tabs.append("Your basket: three books, one lamp, pay now")

        def does_not_open(phone):
            phone.switcher_works = False

        for change in does_not_open, other_place, few_words, another_page:
            with self.subTest(change.__name__):
                phone = Iphone()
                phone.gesture_works = False
                change(phone)
                self.assertEqual(self.back(phone), (False, ["swipe 130 1077 430 1077 ms=150", "apps"]))
                self.assertEqual((phone.apps[0], phone.disturbed), ("Safari", 0))

    def test_what_looks_like_a_card(self):
        page = Screen(tuple(Element("text", 100 + 50 * i, 200 + 150 * i, 80, 20, f"Line {i}") for i in range(5)), 1082)

        def shown(size, left, top, **odd):
            return Screen(tuple(Element("text", left + size * e.x + odd.get(e.text[-1], 0), top + size * e.y, 0, 0, e.text) for e in page.elements), 1082)

        self.assertAlmostEqual(share._card(page, shown(0.65, 130, 190)), 130)
        self.assertAlmostEqual(share._card(page, shown(0.65, 130, 190, **{"2": 60})), 130)  # one of them is read elsewhere
        for now in page, shown(1, 0, -100), shown(0.98, 5, 5), shown(0.2, 100, 100), shown(0.65, 130, 190, **{"2": 60, "3": 90}), Screen((), 1082):
            self.assertIsNone(share._card(page, now))

    def test_nothing_to_do_if_it_was_safari(self):
        self.assertEqual(self.back(Iphone("Safari")), (True, []))

    def test_a_tab_without_words_is_no_reason_to_stay(self):
        phone = Iphone()
        phone.tabs = [""]
        self.assertTrue(self.back(phone)[0])

    def test_some_new_content_does_not_matter(self):
        phone = Iphone()
        before = phone.screen()
        phone.pages["Notes"] = "Shopping list for tomorrow: cheese"
        self.assertTrue(self.back(phone, before)[0])

    def test_does_not_wander_on_if_the_screen_is_unknown(self):
        """The right app with new content, or a wrong one: only a look at the screen could tell, so it says that it is not sure."""
        phone = Iphone()
        before = phone.screen()
        phone.pages["Notes"] = "Something entirely different"
        self.assertEqual(self.back(phone, before), (False, ["swipe 130 1077 430 1077 ms=150"]))

    def test_without_words_nothing_is_certain(self):
        phone = Iphone()
        phone.pages["Notes"] = "a b"
        self.assertFalse(self.back(phone)[0])

    def test_then_the_text_stays_in_the_clipboard(self):
        phone = Iphone()
        with mock.patch.object(share, "LINGER", 0):
            self.assertEqual(text_to_phone("Grüsse", phone, host=HERE, back=lambda phone, before: False), "copied")
        self.assertEqual(phone.text, "Grüsse")
        self.assertNotIn("Grüsse", phone.pages["Notes"])


if __name__ == "__main__":
    unittest.main()
