# SPDX-License-Identifier: FSL-1.1-MIT
"""The way into the studio, attacked with real connections: keys, visits, files, and the window that shows it. The pages: test_studio_page.py."""

import contextlib
import ctypes
import hashlib
import hmac
import http.client
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from test_api import Case

from mirrorhand import api, store, studio

SAME = {"Sec-Fetch-Site": "same-origin"}


class Browser(Case):
    """Speaks as a browser would, header by header."""

    @property
    def own(self):
        return f"http://127.0.0.1:{self.server.port}"

    def ask(self, method, path, body=None, headers=SAME, server=None):
        """Status, headers and content."""
        c = http.client.HTTPConnection("127.0.0.1", (server or self.server).port, timeout=60)
        with contextlib.closing(c):
            c.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json", **headers})
            r = c.getresponse()
            return r.status, r.headers, r.read()

    def key(self, **body):
        status, answer = self.call("POST", "/v1/studio", {"show": False, **body})
        self.assertEqual(status, 200)
        return re.fullmatch(rf"{self.own}/studio/#/[\w/-]*\?key=([\w-]{{43}})", answer["url"])[1]

    def enter(self, key=None):
        """A new visit: its path, its cookie, and its id."""
        status, headers, content = self.ask("POST", "/studio/enter", {"key": key or self.key()})
        self.assertEqual(status, 200, content)
        answer = json.loads(content)
        cookie = re.fullmatch(r"(mirrorhand=[\w-]{43}); Path=(\S+); HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertEqual(cookie[2], answer["path"])
        return answer["path"], cookie[1], answer["id"]

    def inside(self, visit, path="/v1/status", method="GET", body=None, **more):
        path_, cookie, _ = visit
        return self.ask(method, path_ + path, body, {**SAME, "Cookie": cookie, **more})[0]


class Keys(Browser):
    def test_a_key_opens_once(self):
        key = self.key()
        self.enter(key)
        status, headers, content = self.ask("POST", "/studio/enter", {"key": key})
        self.assertEqual((status, json.loads(content)["code"], headers["Set-Cookie"]), (401, "UNAUTHORIZED", None))

    def test_two_at_the_same_moment_do_not_both_get_in(self):
        for _ in range(5):
            key, start, found = self.key(), threading.Barrier(12), []

            def use(key=key, start=start, found=found):
                start.wait()
                found.append(self.ask("POST", "/studio/enter", {"key": key})[0])

            threads = [threading.Thread(target=use) for _ in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(found), [200] + [401] * 11)

    def test_a_key_is_good_for_two_minutes(self):
        self.assertEqual(studio.KEY_TIME, 120)
        early, late = self.key(), self.key()
        with mock.patch.object(studio.time, "monotonic", return_value=time.monotonic() + 119):
            self.enter(early)
        with mock.patch.object(studio.time, "monotonic", return_value=time.monotonic() + 120.1):
            self.assertEqual(self.ask("POST", "/studio/enter", {"key": late})[0], 401)
            self.key()
        self.assertEqual(len(self.server.door._keys), 1)  # the old ones do not pile up

    def test_guesses_change_nothing(self):
        key = self.key()
        for guess in ("", "x", key[:-1], key + "x", key.swapcase(), "ä"):
            self.assertEqual(self.ask("POST", "/studio/enter", {"key": guess})[0], 401)
        for body, status in (({}, 400), ({"key": 5}, 400), ({"key": [key]}, 400), ({"key": None}, 400), ({"key": key, "more": 1}, 400)):
            self.assertEqual(self.ask("POST", "/studio/enter", body)[0], status, body)
        self.assertEqual(self.inside(self.enter(key)), 200)

    def test_only_who_has_the_token_gets_a_key(self):
        for headers in ({}, SAME, {"Origin": self.own}):
            self.assertIn(self.ask("POST", "/v1/studio", {"show": False}, headers)[0], (401, 403))

    def test_a_page_in_the_address(self):
        url = self.call("POST", "/v1/studio", {"show": False, "page": "sessions/2026-12-22_10-00-00"})[1]["url"]
        self.assertTrue(url.startswith(f"{self.own}/studio/#/sessions/2026-12-22_10-00-00?key="))
        for page in ("a b", "a?b", '" --x', "ä", "a#b", "http://evil.example"):
            self.assertEqual(self.call("POST", "/v1/studio", {"show": False, "page": page})[0], 400, page)


class Visits(Browser):
    def test_inside_everything_works_as_with_the_token(self):
        visit = self.enter()
        self.double.show()
        for line, body in (("GET /v1/status", None), ("GET /v1/picture", None), ("PUT /v1/settings", {"theme": "dark"}), ("POST /v1/pause", {})):
            method, path = line.split()
            self.assertEqual(self.inside(visit, path, method, body, Origin=self.own), 200, line)
        self.assertTrue(self.double.state["paused"])
        self.assertEqual(self.double.values["theme"], "dark")

    def test_events_and_the_live_picture(self):
        path, cookie, _ = self.enter()
        self.double.show()
        for what, first in (("/v1/events", b"retry: 1000\n"), ("/v1/stream", b"--frame\r\n")):
            s = self.connect()
            s.sendall(f"GET {path}{what} HTTP/1.1\r\nHost: 127.0.0.1:{self.server.port}\r\nCookie: {cookie}\r\nSec-Fetch-Site: same-origin\r\n\r\n".encode())
            with s.makefile("rb") as file:
                self.assertEqual(file.readline(), b"HTTP/1.1 200 OK\r\n")
                while file.readline().strip():
                    pass
                self.assertEqual(file.readline(), first)
            s.close()

    def test_path_and_cookie_only_work_together(self):
        one, other = self.enter(), self.enter()
        self.assertEqual(self.inside(one), 200)
        path, cookie, _ = one
        for name, status in (
            ("no cookie", self.ask("GET", f"{path}/v1/status")[0]),
            ("cookie of another visit", self.inside((path, other[1], ""))),
            ("path of another visit", self.inside((other[0], cookie, ""))),
            ("guessed path", self.inside(("/studio/" + "A" * 43, cookie, ""))),
            ("other name", self.ask("GET", f"{path}/v1/status", None, {**SAME, "Cookie": "x" + cookie})[0]),
            ("cut", self.inside((path, cookie[:-1], ""))),
            ("not ASCII", self.inside((path, "mirrorhand=\xe4", ""))),
        ):
            self.assertEqual(status, 401, name)

    def test_cookies_that_other_pages_have_added_do_not_matter(self):
        """Every page on this PC, whatever its port, can set a cookie of the same name. It gets nobody in and locks nobody out."""
        path, cookie, _ = self.enter()
        for header in (f"mirrorhand=evil; {cookie}", f"{cookie}; mirrorhand=evil", f"a=b; {cookie}; c=d"):
            self.assertEqual(self.ask("GET", f"{path}/v1/status", None, {**SAME, "Cookie": header})[0], 200, header)

    def test_other_pages_stay_out_even_with_path_and_cookie(self):
        visit = self.enter()
        port = self.server.port
        for headers, status in (
            ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Sec-Fetch-Site": "same-site"}, 403), ({"Sec-Fetch-Site": "none"}, 401),
            ({"Origin": "https://evil.example"}, 403), ({"Origin": "null"}, 403), ({"Origin": f"http://127.0.0.1:{port + 1}"}, 403),
            ({"Origin": f"https://127.0.0.1:{port}"}, 403), ({"Origin": f"http://localhost:{port}"}, 403), ({"Origin": ""}, 403),
            ({"Host": f"localhost:{port}"}, 403), ({"Host": f"evil.example:{port}"}, 403),
        ):
            with self.subTest(headers):
                self.assertEqual(self.inside(visit, "/v1/pause", "POST", {}, **headers), status)
        path, cookie, _ = visit
        # no browser, or one that is too old to say where a request comes from
        self.assertEqual(self.ask("POST", f"{path}/v1/pause", {}, {"Cookie": cookie})[0], 401)
        self.assertFalse(self.double.state["paused"])

    def test_the_token_still_does_not_work_for_a_page(self):
        for headers in (SAME, {"Origin": self.own}):
            self.assertEqual(self.ask("GET", "/v1/status", None, {**headers, "Authorization": f"Bearer {self.server.token}"})[0], 403)

    def test_a_visit_survives_a_restart(self):
        visit = self.enter()
        self.server.close()
        self.server = api.serve(self.double, 0)
        self.addCleanup(self.server.close)
        self.assertEqual(self.inside(visit), 200)

    def test_only_the_newest_16_visits_stay(self):
        visits = [self.enter() for _ in range(18)]
        self.assertEqual([self.inside(v) for v in visits], [401] * 2 + [200] * 16)
        self.assertEqual(len(store.load("studio.json")), 16)

    def test_a_visit_that_nobody_uses_ends(self):
        old, used = self.enter(), self.enter()
        later = time.time() + 20 * 86400
        with mock.patch.object(studio.time, "time", return_value=later):
            self.assertEqual(self.hello(used)[0], 200)
        with mock.patch.object(studio.time, "time", return_value=later + 11 * 86400):
            self.assertEqual((self.inside(old), self.inside(used)), (401, 200))
            self.assertEqual((self.hello(old)[0], self.hello(used)[0]), (401, 200))
        self.assertEqual(len(store.load("studio.json")), 1)

    def test_a_damaged_file_means_only_that_nobody_is_known(self):
        for content in ("", "[", "5", '"x"', "[5]", '[{"id": "a"}]', '[{"id": 1, "path": "/studio/x", "cookie": 2, "used": 3}]', '{"a": 1}'):
            (self.home / "studio.json").write_text(content, "utf-8")
            door = studio.Door()
            self.assertFalse(door.admits("/studio/x", "mirrorhand=2"), content)
            self.assertTrue(door.enter(door.key()), content)

    def test_a_full_drive_keeps_nobody_out(self):
        with mock.patch.object(store, "save", side_effect=OSError(28, "full")), self.assertLogs("mirrorhand.studio", logging.WARNING):
            visit = self.enter()
        self.assertEqual(self.inside(visit), 200)

    # Is it still the real one?

    def hello(self, visit, nonce="n", server=None):
        status, _, content = self.ask("POST", "/studio/hello", {"id": visit[2], "nonce": nonce}, server=server)
        return status, json.loads(content).get("proof")

    def test_mirrorhand_proves_that_it_knows_the_visit(self):
        visit = self.enter()
        for nonce in ("n", "another", ""):
            expected = hmac.new(visit[0].encode(), f"127.0.0.1:{self.server.port} {nonce}".encode(), hashlib.sha256).hexdigest()
            self.assertEqual(self.hello(visit, nonce), (200, expected))
        self.assertEqual(self.hello(("", "", "unknown")), (401, None))

    def test_a_proof_cannot_be_passed_on_from_another_port(self):
        """A program that has taken the old port could ask the real MirrorHand, which had to move to another port."""
        visit = self.enter()
        second = api.serve(self.double, 0)
        self.addCleanup(second.close)
        self.assertNotEqual(self.hello(visit), self.hello(visit, server=second))

    def test_no_secret_is_logged(self):
        with self.assertLogs("mirrorhand", logging.DEBUG) as logs:
            key = self.key()
            visit = self.enter(key)
            self.inside(visit)
            self.inside(visit, "/v1/nothing")
            self.hello(visit)
        said = "\n".join(logs.output)
        self.assertIn("GET /v1/status: 200", said)
        for secret in (key, visit[0].removeprefix("/studio/"), visit[1].removeprefix("mirrorhand=")):
            self.assertNotIn(secret, said)


class Files(Browser):
    def test_every_file_arrives_with_its_type_and_protection(self):
        names = [p.relative_to(studio.FILES).as_posix() for p in studio.FILES.rglob("*") if p.is_file()]
        self.assertIn("index.html", names)
        kinds = {"html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8", "svg": "image/svg+xml"}
        for name in names:
            status, headers, content = self.ask("GET", f"/studio/{name}")
            self.assertEqual((status, headers["Content-Type"]), (200, kinds[name.rpartition(".")[2]]), name)
            policy = dict(part.split(" ", 1) for part in headers["Content-Security-Policy"].split("; "))
            self.assertEqual((policy["default-src"], policy["script-src"], policy["style-src"], policy["connect-src"], policy["frame-ancestors"]),
                             ("'none'", "'self'", "'self'", "'self'", "'none'"))
            self.assertEqual({k: headers[k] for k in ("X-Frame-Options", "Cross-Origin-Resource-Policy", "Cross-Origin-Opener-Policy", "Referrer-Policy",
                                                      "X-Content-Type-Options", "Cache-Control")},
                             {"X-Frame-Options": "DENY", "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
                              "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
            if name != "index.html":
                self.assertEqual(content, (studio.FILES / name).read_bytes())

    def test_nothing_else_is_a_file(self):
        for path in ("/studio/nothing.js", "/studio/../api.py", "/studio/..%2fapi.py", "/studio/%2e%2e/api.py", "/studio/pages", "/studio/pages/", "/studio//",
                     "/studio/con.js", "/studio/index.html%00", "/studio/INDEX.HTML", "/studio/main.js:stream", "/studio", "/studio/C:/Windows/win.ini"):
            self.assertIn(self.ask("GET", path)[0], (401, 403, 404), path)  # /studio is no studio but a request without the token
        for method, path, status in (("POST", "/studio/index.html", 404), ("PUT", "/studio/enter", 405), ("GET", "/studio/enter", 404),
                                     ("DELETE", "/studio/", 404)):
            self.assertEqual(self.ask(method, path)[0], status, (method, path))

    def test_the_door_leads_nowhere_but_to_the_api(self):
        visit = self.enter()
        for path in ("", "/", "/v1", "/v1/", "/index.html", "/../api.json", "/v1/../../x", "/v2/status", "//v1/status"):
            self.assertIn(self.inside(visit, path), (401, 404), path)

    def test_other_pages_cannot_even_see_that_it_is_there(self):
        for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://evil.example"}, {"Host": "evil.example"}):
            for path in ("/studio/", "/studio/index.html", "/studio/enter"):
                self.assertEqual(self.ask("GET", path, None, headers)[0], 403, (headers, path))

    def test_the_language_of_windows_and_of_the_setting(self):
        for setting, windows, region, expected in (
            ("auto", 0x0807, "de-CH", "de-CH"), ("", 0x0407, "de-CH", "de-CH"), (None, 0x100C, "fr-CH", "en-CH"), ("en", 0x0407, "de-DE", "en-DE"),
            ("de", 0x0409, "en-US", "de-US"), ("xx", 0x0C07, "de-AT", "de-AT"), ("auto", 0x0409, "en-001", "en-001"), ("auto", 0x0409, "", "en"),
            ("auto", 0x0407, "de-DE_phoneb", "de"), (5, 0x0407, "sr-Latn-RS", "de-RS"),
        ):
            with self.subTest(setting=setting, windows=hex(windows), region=region), mock.patch.object(studio, "_windows", lambda w=windows, r=region: (w, r)):
                self.double.values["language"] = setting
                content = self.ask("GET", "/studio/")[2].decode()
                self.assertIn(f'<html lang="{expected}"', content)
        self.assertNotIn("{language}", content)

    def test_windows_says_its_language(self):
        language, region = studio._windows()
        self.assertGreater(language, 0)
        self.assertRegex(region, r"^[a-z]{2,3}(-\w+)+$")

    def test_the_studio_opens_even_if_the_settings_do_not(self):
        for settings in (None, mock.Mock(side_effect=OSError("locked")), mock.Mock(return_value=None)):
            self.double.settings = settings
            self.assertEqual(self.ask("GET", "/studio/")[0], 200)

    def test_a_replay_runs_apart_from_the_studio(self):
        """It holds texts from the iPhone. Whatever one of them does, it cannot act for the person."""
        path, cookie, _ = self.enter()
        self.double.file = self.home / "replay.html"
        self.double.file.write_text("<!doctype html>", "utf-8")
        headers = self.ask("GET", f"{path}/v1/sessions/a/replay", None, {**SAME, "Cookie": cookie})[1]
        self.assertEqual(headers["Content-Security-Policy"], "sandbox allow-scripts")


class Window(Browser):
    """Real windows of this process stand for those of Edge. Nobody sees them: they are off the screen, without focus and taskbar."""

    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = wintypes.HWND

    @classmethod
    def setUpClass(cls):
        class Kind(ctypes.Structure):  # WNDCLASSW
            _fields_ = (("style", wintypes.UINT), ("procedure", ctypes.c_void_p), ("extra", ctypes.c_int * 2), ("handles", ctypes.c_void_p * 4),
                        ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR))

        cls.user32.RegisterClassW(ctypes.byref(Kind(procedure=ctypes.cast(cls.user32.DefWindowProcW, ctypes.c_void_p).value, name="Chrome_MessageWindow")))

    def setUp(self):
        super().setUp()
        self.profile, self.stays, self.asked = str(self.home / "browser"), False, []  # windows that were asked to close, and whether they stay for now
        self.wanted, self.made = queue.Queue(), queue.Queue()
        thread = threading.Thread(target=self.windows)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.wanted.put, None)

    def windows(self):
        """A window lives in the thread that has made it, which answers for it. At the end, Windows takes away what is left."""
        message = wintypes.MSG()
        while True:
            with contextlib.suppress(queue.Empty):
                if not (wish := self.wanted.get(timeout=0.01)):
                    return
                self.made.put(self.user32.CreateWindowExW(*wish))
            while self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                if message.message == 0x10:  # WM_CLOSE
                    self.asked.append(message.hWnd)
                    if self.stays:
                        continue
                self.user32.DispatchMessageW(ctypes.byref(message))

    def window(self, title, name="Static", visible=True, parent=None):
        look = 0x08000080, 0x10000000 if visible else 0  # WS_EX_NOACTIVATE and WS_EX_TOOLWINDOW, WS_VISIBLE
        self.wanted.put((look[0], name, title, look[1], -32000, -32000, 1, 1, wintypes.HWND(parent), None, None, None))
        return self.made.get(timeout=30)

    def open_windows(self):
        return studio._open_windows(self.profile)

    def start(self, page="", **patches):
        """What would have been started for a page."""
        with mock.patch.object(studio.subprocess, "Popen", **patches) as popen, mock.patch.object(studio.webbrowser, "open") as browser:
            return *self.call("POST", "/v1/studio", {"page": page}), popen, browser

    @unittest.skipUnless(studio.edge(), "needs Microsoft Edge")
    def test_edge_without_an_address_bar(self):
        status, answer, popen, browser = self.start("doctor")
        self.assertEqual(status, 200)
        program, *arguments = popen.call_args[0][0]
        self.assertEqual(Path(program).name, "msedge.exe")
        self.assertIn(f"--app={answer['url']}", arguments)
        self.assertIn(f"--user-data-dir={self.profile}", arguments)  # not the person's own: no extensions, no other pages
        self.assertRegex(answer["url"], r"/studio/#/doctor\?key=")
        self.assertIn(studio.SIZE, arguments)
        browser.assert_not_called()
        Path(self.profile).mkdir()  # not the first time: now Edge knows how large the person wants it
        self.assertNotIn(studio.SIZE, self.start()[2].call_args[0][0])

    def test_a_window_from_before_makes_room(self):
        first = self.window("Settings \u00b7 MirrorHand")
        self.assertEqual(self.open_windows(), [])  # they belong to another program
        self.window(self.profile, "Chrome_MessageWindow", visible=False, parent=-3)
        self.window("Restore pages?")  # a small window of Edge itself
        self.assertEqual(self.open_windows(), [first])
        self.start("doctor")
        second = self.window("127.0.0.1/studio/")  # does not show its page yet
        time.sleep(0.3)
        self.assertTrue(self.user32.IsWindow(first))
        self.user32.SetWindowTextW(second, "Diagnosis \u00b7 MirrorHand")
        self.wait_for(lambda: not self.user32.IsWindow(first))
        self.assertEqual(self.open_windows(), [second])

    def test_one_window_for_an_impatient_person(self):
        """Three requests before the first window is there: then come three, and each request has somebody who looks at all of them."""
        self.window(self.profile, "Chrome_MessageWindow", visible=False, parent=-3)
        self.stays = True  # Edge needs a moment to close a window
        windows = {self.window("Settings \u00b7 MirrorHand") for _ in range(3)}
        with mock.patch.object(studio, "KEY_TIME", 0.5):
            for _ in windows:
                studio._make_room(self.profile)
        self.wait_for(lambda: len(set(self.asked)) > 1)
        time.sleep(0.2)
        self.assertEqual(len(windows - set(self.asked)), 1)

    def test_the_usual_browser_if_edge_is_missing_or_does_not_start(self):
        with mock.patch.object(studio, "edge", return_value=None):
            _, answer, popen, browser = self.start()
        popen.assert_not_called()
        browser.assert_called_once_with(answer["url"])
        with mock.patch.object(studio, "edge", return_value=Path("msedge.exe")):
            _, answer, popen, browser = self.start(side_effect=OSError("blocked"))
        browser.assert_called_once_with(answer["url"])

    def test_edge_is_looked_for_where_it_can_be(self):
        with mock.patch.dict(os.environ, {"ProgramFiles(x86)": "", "ProgramFiles": str(self.home), "LocalAppData": str(self.home / "local")}):
            self.assertIsNone(studio.edge())
            program = self.home / "local/Microsoft/Edge/Application/msedge.exe"
            program.parent.mkdir(parents=True)
            program.touch()
            self.assertEqual(studio.edge(), program)

    def test_the_arguments_reach_the_program_as_they_are(self):
        """The address has «#», «?» and «=» in it, and folders can have spaces and accents."""
        home = self.home / "Zoë & more"
        with mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(home)}):
            command = studio.command(Path(sys.executable), "http://127.0.0.1:1/studio/#/?key=a-_b")
        printed = subprocess.run([command[0], "-c", "import sys; sys.stdout.reconfigure(encoding='utf-8'); print(*sys.argv[1:], sep='\\n')", *command[1:]],
                                 capture_output=True, encoding="utf-8", check=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout.splitlines()
        self.assertEqual(printed, command[1:])
        self.assertIn(f"--user-data-dir={home / 'browser'}", printed)


if __name__ == "__main__":
    unittest.main()
