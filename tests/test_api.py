# SPDX-License-Identifier: FSL-1.1-MIT
"""The local API with real connections. Only the parts behind it, and with them the iPhone, are invented (api_double.py)."""

import contextlib
import http.client
import io
import json
import logging
import os
import random
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from api_double import Double

from mirrorhand import api, store

logging.getLogger("mirrorhand.api").addHandler(logging.NullHandler())  # some tests provoke mistakes


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.double = Double()
        self.server = api.serve(self.double, 0)
        self.addCleanup(self.no_thread_left)
        self.addCleanup(self.server.close)

    def change(self, name, value):
        patch = mock.patch.object(api, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def no_thread_left(self):
        end = time.monotonic() + 5
        while (left := [t for t in threading.enumerate() if t.name == "api"]) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(left, [])

    def wait_for(self, what, seconds=5.0):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, "it did not happen")
            time.sleep(0.005)

    def connect(self):
        s = socket.create_connection(("127.0.0.1", self.server.port), 10)
        self.addCleanup(s.close)
        return s

    def head(self, line, *more):
        """The head of a proper request."""
        lines = f"{line} HTTP/1.1", f"Host: 127.0.0.1:{self.server.port}", f"Authorization: Bearer {self.server.token}", *more, "", ""
        return "\r\n".join(lines).encode("latin-1")

    def raw(self, data):
        """Sends bytes as they are and returns status and JSON of the answer."""
        with self.connect() as s, s.makefile("rb") as file:
            s.sendall(data)
            head, _, body = file.read().partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(body)

    def request(self, method, path, body=None, server=None, **headers):
        """Status, headers and content of the answer."""
        server = server or self.server
        c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        given = {"Authorization": f"Bearer {server.token}", "Content-Type": "application/json"}
        given |= {k.replace("_", "-"): v for k, v in headers.items()}
        with contextlib.closing(c):
            c.request(method, path, None if body is None else json.dumps(body), {k: v for k, v in given.items() if v is not None})
            r = c.getresponse()
            return r.status, r.headers, r.read()

    def call(self, method, path, body=None, **more):
        """Status and JSON."""
        status, _, content = self.request(method, path, body, **more)
        return status, json.loads(content)

    def listen(self, path="/v1/events", *more):
        """A client that keeps listening: its connection, and the content as a file."""
        s = self.connect()
        s.sendall(self.head(f"GET {path}", *more))
        file = s.makefile("rb")
        self.addCleanup(file.close)
        self.assertEqual(file.readline(), b"HTTP/1.1 200 OK\r\n")
        while file.readline().strip():
            pass
        return s, file

    @staticmethod
    def event(file):
        """The next event as (kind, data, id); comments are skipped."""
        found = {}
        while line := file.readline().decode().rstrip("\n"):
            name, _, value = line.partition(":")
            found[name] = value.strip()
        return (found["event"], json.loads(found["data"]), found.get("id")) if "data" in found else Case.event(file)


def skill(name, **more):
    return {"name": name, "title": name.capitalize(), "description": f"Shows {name}", "inputs": {"day": "Which day"}, "steps": 3, "problem": "", "draft": False,
            "bundled": False, "does": "", "checked": "", **more}


def plan(*all_of_them):
    usual = {"id": "p0", "skill": "weather", "inputs": {}, "at": "07:30", "days": ["mon"], "every": 0, "on": True, "next": 1798180200, "last": None}
    return {"schedule": [{**usual, **more} for more in all_of_them], "history": []}


TALK = {"name": "Test", "numbers": ["117"], "can_answer": True, "unread": 0, "messages": [
    {"time": 1798180200.0, "text": "Hello", "name": "Test", "mine": False, "read": True, "whole": True, "state": ""}]}


class Requests(Case):
    CALLS = (  # request, body, answer
        ("GET /v1/look?who=My%20agent", None, {"text": "1 Wi-Fi", "height": 1082.0, "elements": [
            {"kind": "text", "x": 250, "y": 300, "w": 80, "h": 20, "text": "Wi-Fi", "state": "", "n": 1}]}),
        ("POST /v1/act", {"steps": "home; wait 0", "who": "Claude"}, {"text": "home\nwait 0", "changed": [True, None]}),
        ("POST /v1/pause", None, {}),
        ("POST /v1/resume", {}, {}),
        ("POST /v1/answer", {"id": 3, "yes": False}, {}),
        ("POST /v1/answer", {"id": "a", "yes": True}, {}),
        ("GET /v1/skills", None, {"skills": [skill("weather"), skill("endless")]}),
        ("PUT /v1/skills/new-1", {"text": "Ä\n"}, {}),
        ("GET /v1/skills/new-1", None, skill("new-1", text="Ä\n")),
        ("POST /v1/skills/new-1/run", {"inputs": {"day": "today"}}, {"done": True, "text": "new-1: today"}),
        ("POST /v1/skills/broken/run", None, {
            "done": False, "text": "broken: 3 steps", "step": 2, "of": 3, "code": "NOT_FOUND", "detail": "Wi-Fi", "sent": False}),
        ("DELETE /v1/skills/new-1", None, {}),
        ("POST /v1/record/start", None, {}),
        ("POST /v1/record/stop", {"name": "b", "description": "d"}, skill("b", text="d")),
        ("POST /v1/record/cancel", None, {}),
        ("GET /v1/schedule", None, plan()),
        ("POST /v1/schedule", {"skill": "weather", "at": "07:30", "days": ["mon"]}, plan({})),
        ("POST /v1/schedule", {"skill": "weather", "every": 30}, plan({}, {"id": "p1", "at": "", "days": [], "every": 30})),
        ("PUT /v1/schedule/p0", {"on": False}, plan({"on": False}, {"id": "p1", "at": "", "days": [], "every": 30})),
        ("DELETE /v1/schedule/p1", None, plan({"on": False})),
        ("GET /v1/site", None, {"sites": [{"url": "http://localhost:5173/", "title": "My shop", "program": "node.exe"}]}),
        ("POST /v1/site", {"url": "http://localhost:5173/", "checks": ["layout"]}, {"text": "# http://localhost:5173/\n\nNothing found.\n", "findings": []}),
        ("POST /v1/share", {"files": ["C:\\a.png"], "at": [20, 30.5]}, {"how": "saved", "text": "Saved in Files", "public": False}),
        ("POST /v1/expect", None, {}),
        ("POST /v1/connect", None, {}),
        ("POST /v1/receive", None, {"text": "Now choose on the iPhone", "public": True}),
        ("POST /v1/clipboard/to-phone", {"text": "x"}, {"how": "typed", "public": False}),
        ("POST /v1/clipboard/to-phone", {"files": ["C:\\a.png"]}, {"how": "pasted", "public": False}),
        ("POST /v1/clipboard/from-phone", None, {"text": "from the iPhone", "files": [], "read": False, "public": False}),
        ("POST /v1/clipboard/from-screen", {"region": [10, 20, 300, 400]}, {"width": 100, "height": 50}),
        ("POST /v1/clipboard/from-screen", {"region": [1, 2, 3, 4], "text": True}, {"width": 100, "height": 50, "text": "from the picture"}),
        ("GET /v1/chat", None, {"ai": ["claude"], "chosen": "claude", "messages": [], "now": None}),
        ("POST /v1/chat", {"text": "Hello"}, {}),
        ("POST /v1/chat/prepare", {"ai": "codex"}, {}),
        ("POST /v1/chat/stop", None, {}),
        ("POST /v1/chat/new", None, {}),
        ("POST /v1/messages/read", {"person": True}, {"conversations": [{"id": "c1", **TALK}]}),
        ("POST /v1/messages/read", {"id": "c2", "who": "Claude"}, {"conversations": [{"id": "c2", **TALK}], "note": "Claude"}),
        ("POST /v1/messages/send", {"to": ["n1", "117"], "text": "Hello", "person": True}, {"id": "c1", "state": "sent"}),
        ("POST /v1/messages/seen", {"id": "c1", "person": True}, {}),
        ("POST /v1/contacts", {"query": "te"}, {"contacts": [{"name": "te", "numbers": [{"id": "n1", "number": "117", "kind": "mobile"}]}]}),
        ("GET /v1/extend/sources", None, {
            "sources": [{"id": "screen:0", "kind": "screen", "name": "Entire screen", "width": 2880, "height": 1800}], "remembered": True}),
        ("POST /v1/extend/start", {"by_hand": True}, {"source": "desktop"}),
        ("POST /v1/extend/allow", {"control": True}, {"step": "connecting", "control": True}),
        ("POST /v1/extend/control", {"on": False}, {"step": "live", "control": False}),
        ("POST /v1/extend/stop", None, {}),
        ("POST /v1/extend/forget", None, {"step": "off"}),
        ("POST /v1/ask", {"question": "What?", "region": [0, 0.5, 10, 20]}, {"text": "What? [0, 0.5, 10, 20]"}),
        ("POST /v1/ask", {"question": "What?", "region": None}, {"text": "What? None"}),
        ("POST /v1/helper", {"prompt": "What?", "seconds": 5}, {"text": "What? 5"}),
        ("GET /v1/doctor", None, {"checks": [{"id": "bluetooth", "ok": False, "title": "Bluetooth", "detail": "off"}]}),
        ("POST /v1/doctor/bluetooth/fix", None, {"checks": [{"id": "bluetooth", "ok": True, "title": "Bluetooth", "detail": ""}]}),
        ("POST /v1/doctor/try", None, {"checks": [], "done": True, "causes": [], "code": "", "delay_ms": 245}),
        ("POST /v1/report", {"title": "Oops", "video": True}, {"id": "r1", "title": "Oops", "text": "# Oops\n\n1. open Settings\n", "files": ["screen.png"]}),
        ("POST /v1/report/r1/show", None, {}),
        ("GET /v1/sessions", None, {"sessions": [{"id": "2026-12-22_2210"}]}),
        ("GET /v1/devices", None, {"devices": [{"id": "a1", "name": "Test phone"}]}),
        ("PUT /v1/devices/a1", {"name": "Zoë", "id": "other"}, {"id": "a1", "name": "Zoë"}),
        ("PUT /v1/settings", {"theme": "dark", "body": 1}, {"language": "en", "theme": "dark", "body": 1}),
        ("POST /v1/share", {"files": ["C:\\b.png"], "tell": True}, {"how": "saved", "text": "Saved in Files", "public": False}),
        ("GET /v1/settings", None, {"language": "en", "theme": "dark", "body": 1}),
    )

    def test_every_request_reaches_its_service(self):
        for line, body, expected in self.CALLS:
            with self.subTest(line):
                self.assertEqual(self.call(*line.split(), body), (200, {**expected, "ok": True}))
        self.assertEqual(self.double.calls, [
            ("Claude", "home"), ("Claude", "wait 0"), ("answer", 3, False), ("answer", "a", True), ("skill", "new-1", {"day": "today"}),
            ("skill", "broken", None), "start", "cancel", ("site", "http://localhost:5173/", ["layout"]), ("share", ["C:\\a.png"], [20, 30.5]),
            "expect", "connect", "receive", ("to phone", "x"), ("to phone", ["C:\\a.png"]),
            ("from screen", [10, 20, 300, 400]), ("from screen", [1, 2, 3, 4]), ("chat", "Hello", ""), ("prepare", "codex"), "stop chat", "new chat",
            ("message", ["n1", "117"], "Hello", "API", True), ("seen", "c1", True),
            "stop extend", ("report", "", True), ("show report", "r1"), ("share", ["C:\\b.png"], None, "told")])

    def test_status_is_the_state_with_the_phone(self):
        status, answer = self.call("GET", "/v1/status")
        self.assertEqual((status, answer["state"], answer["paused"], answer["phone"]["size"], answer["recording"], answer["ok"]),
                         (200, "ready", False, [500, 1082], None, True))

    def test_answers_are_never_stored_and_never_guessed_at(self):
        headers = self.request("GET", "/v1/status")[1]
        self.assertEqual({k: headers[k] for k in ("Content-Type", "Cache-Control", "X-Content-Type-Options", "Connection", "Server")}, {
            "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Connection": "close", "Server": None})

    def test_an_error_of_the_iphone_is_status_422(self):
        self.assertEqual(self.call("POST", "/v1/act", {"steps": "home; tap Nowhere; home"}), (422, {"ok": False, "code": "NOT_FOUND", "detail": "Nowhere"}))
        self.assertEqual(self.double.calls, [("API", "home"), ("API", "tap Nowhere")])
        self.assertEqual(self.call("POST", "/v1/act", {"steps": "jump"})[1]["code"], "BAD_STEP")
        self.assertEqual(self.call("GET", "/v1/skills/none"), (422, {"ok": False, "code": "NO_SKILL", "detail": "none"}))

    def test_what_is_missing_answers_with_501(self):
        class Little(api.Services):
            look = None

        class Foreign:  # does not even know the protocol
            def pause(self):
                return None

        for services in (Little(), Foreign()):
            server = api.serve(services, 0)
            self.addCleanup(server.close)
            for method, path in (("GET", "/v1/look"), ("GET", "/v1/status"), ("GET", "/v1/events"), ("GET", "/v1/picture"), ("GET", "/v1/stream"),
                                 ("POST", "/v1/act"), ("POST", "/v1/skills/weather/run")):
                with self.subTest(services=type(services).__name__, path=path):
                    status, answer = self.call(method, path, server=server)
                    self.assertEqual((status, answer["code"]), (501, "NOT_AVAILABLE"))
        self.assertEqual(self.call("POST", "/v1/pause", server=server), (200, {"ok": True}))

    def test_wrong_requests_say_what_is_wrong(self):
        for line, body, status, detail in (
            ("GET /v1/nothing", None, 404, "no such path"),
            ("GET /v1/status/", None, 404, "no such path"),
            ("GET /", None, 404, "no such path"),
            ("GET /v1/act", None, 405, "use POST"),
            ("POST /v1/settings", {}, 405, "use GET or PUT"),
            ("HEAD /v1/status", None, 405, None),
            ("POST /v1/act", None, 400, "«steps» is missing"),
            ("POST /v1/act", {"step": "home"}, 400, "unknown field «step», possible: steps, who"),
            ("POST /v1/act", {"steps": "home", "stop": 1}, 400, "unknown field «stop»"),
            ("POST /v1/pause", {"x" * 500: 1}, 400, f"unknown field «{'x' * 40}», possible: none"),
            ("POST /v1/act", {"steps": ["home"]}, 400, "«steps» must be str"),
            ("POST /v1/answer", {"id": 1, "yes": 1}, 400, "«yes» must be bool"),
            ("POST /v1/answer", {"id": True, "yes": True}, 400, "«id» must be int | str"),
            ("POST /v1/ask", {"question": "?", "region": [1, "2"]}, 400, "«region» must be list[float] | None"),
            ("POST /v1/ask", {"question": "?", "region": 5}, 400, "«region» must be list[float] | None"),
            ("GET /v1/picture?width=big", None, 400, "«width» must be int"),
            ("GET /v1/picture?width=2.5", None, 400, "«width» must be int"),
            ("GET /v1/picture?width=0", None, 400, "«width» must be between 16 and 4000"),
            ("GET /v1/picture?width=99999999999999999999", None, 400, "«width» must be int"),
            ("GET /v1/picture?format=bmp", None, 400, "«format» must be jpeg or png"),
            ("GET /v1/picture?size=5", None, 400, "unknown field «size»"),
            ("GET /v1/stream?fps=0", None, 400, "«fps» must be between 0.1 and 60"),
            ("GET /v1/stream?fps", None, 400, "«fps» must be float"),
            ("POST /v1/pause?steps=home", None, 400, "send the fields of POST in the body"),
            ("PUT /v1/settings?theme=dark", {"theme": "light"}, 400, "send the fields of PUT in the body"),
        ):
            with self.subTest(line, body=body):
                got, _, content = self.request(*line.split(), body)
                self.assertEqual(got, status)
                if detail:
                    answer = json.loads(content)
                    self.assertEqual((answer["ok"], answer["code"]), (False, "BAD_REQUEST"))
                    self.assertIn(detail, answer["detail"])
        self.assertEqual(self.request("GET", "/v1/act")[1]["Allow"], "POST")
        self.assertEqual(self.double.calls, [])

    def test_a_mistake_in_a_service_shows_its_place_but_no_content(self):
        def careless(title=""):
            raise KeyError(f"typed by somebody: {title}")

        self.double.report = careless
        self.double.sessions = lambda: {"sessions": [object()]}
        with self.assertLogs("mirrorhand.api", logging.DEBUG) as logs:
            status, answer = self.call("POST", "/v1/report", {"title": "hunter2"})
            self.assertEqual((status, answer["code"]), (500, "INTERNAL"))
            self.assertRegex(answer["detail"], r"^KeyError in test_api\.py, line \d+$")
            self.assertEqual(self.call("GET", "/v1/sessions")[0], 500)
            self.assertEqual(self.call("GET", "/v1/status")[0], 200)
        said = "\n".join(logs.output)
        self.assertIn("ERROR:mirrorhand.api:mistake in a service: KeyError in test_api.py", said)
        self.assertNotIn("hunter2", said + str(answer))
        self.assertNotIn(self.server.token, said)

    def test_a_file_comes_as_it_is(self):
        self.double.file = self.home / "replay.html"
        self.double.file.write_bytes(b"<!doctype html>" + b"x" * 3_000_000)
        status, headers, content = self.request("GET", "/v1/sessions/2026-12-22_2210/replay")
        self.assertEqual((status, headers["Content-Type"], len(content)), (200, "text/html; charset=utf-8", 3_000_015))
        self.request("GET", "/v1/sessions/2026-12-22_2210/replay?reference=2026-12-21_0900")
        self.assertEqual(self.double.calls, [("replay", "2026-12-22_2210", ""), ("replay", "2026-12-22_2210", "2026-12-21_0900")])
        self.double.file = self.home / "gone.html"
        self.assertEqual(self.call("GET", "/v1/sessions/2026-12-22_2210/replay")[1]["detail"][:20], "FileNotFoundError in")

    def test_half_a_character_from_the_screen_does_not_break_the_answer(self):
        self.double.from_phone = lambda stop: {"text": "half \ud83d"}
        self.assertEqual(self.call("POST", "/v1/clipboard/from-phone"), (200, {"ok": True, "text": "half ?"}))


class Http(Case):
    """What a program could send that does not play by the rules. The answer is always an error, and nothing happens."""

    def test_strict_reading(self):
        good = self.head("GET /v1/status")
        self.assertEqual(self.raw(good)[0], 200)
        host = f"Host: 127.0.0.1:{self.server.port}\r\n".encode()
        for name, data in {
            "no version": good.replace(b" HTTP/1.1", b""),
            "other version": good.replace(b"HTTP/1.1", b"HTTP/2.0"),
            "whole address": good.replace(b" /v1", b" http://127.0.0.1/v1"),
            "two spaces": good.replace(b"GET ", b"GET  "),
            "small letters": good.replace(b"GET", b"get"),
            "tab": good.replace(b"GET ", b"GET\t"),
            "folded line": good.replace(host, host + b" more\r\n"),
            "no colon": good.replace(host, host + b"nothing\r\n"),
            "space before the colon": good.replace(b"Host:", b"Host :"),
            "lone line feed": good.replace(host, host[:-2] + b"\nX: y\r\n"),
            "lone carriage return": good.replace(host, host[:-2] + b"\rX: y\r\n"),
            "zero byte": good.replace(host, host[:-2] + b"\0\r\n"),
            "same header twice": good.replace(host, host + host.replace(b"Host", b"HOST")),
            "escape sequence": good.replace(b"/status", b"/\x1b[31m"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.raw(data), (400, {"ok": False, "code": "BAD_REQUEST", "detail": "this is not proper HTTP"}))

    def post(self, body, *more):
        return self.head("POST /v1/act", "Content-Type: application/json", *more) + body

    def test_the_length_of_a_body_is_clear(self):
        body = b'{"steps": "home"}'
        self.assertEqual(self.raw(self.post(body, "Content-Length: 17"))[0], 200)
        self.double.calls.clear()
        for name, status, more in (
            ("chunked", 411, ["Transfer-Encoding: chunked"]),
            ("both", 411, ["Transfer-Encoding: chunked", "Content-Length: 17"]),
            ("negative", 411, ["Content-Length: -17"]),
            ("plus", 411, ["Content-Length: +17"]),
            ("list", 411, ["Content-Length: 17, 17"]),
            ("other digits", 411, ["Content-Length: \xb2"]),
            ("twice", 400, ["Content-Length: 17", "Content-Length: 5"]),
            ("too large", 413, [f"Content-Length: {api.MAX_BODY + 1}"]),
            ("no length", 400, []),
        ):
            with self.subTest(name):
                got, answer = self.raw(self.post(body, *more))
                self.assertEqual((got, answer["code"]), (status, "BAD_REQUEST"))
        self.assertEqual(self.double.calls, [])

    def test_a_second_request_behind_the_first_is_never_read(self):
        s = self.connect()
        s.sendall(self.post(b"{}", "Content-Length: 2") + self.post(b'{"steps": "home"}', "Content-Length: 17"))
        with s.makefile("rb") as file:
            self.assertEqual(file.read().count(b"HTTP/1.1"), 1)
        self.assertEqual(self.double.calls, [])

    def test_only_json_objects(self):
        for name, status, kind, body in (
            ("form", 415, "application/x-www-form-urlencoded", b"steps=home"),
            ("text", 415, "text/plain", b'{"steps": "home"}'),
            ("lookalike", 415, "application/jsonx", b'{"steps": "home"}'),
            ("no JSON", 400, "application/json", b"home"),
            ("list", 400, "application/json", b"[1]"),
            ("latin", 400, "application/json", '{"steps": "type ä"}'.encode("latin-1")),
            ("half a character", 400, "application/json", b'{"steps": "type \\ud83d"}'),
            ("not a number", 400, "application/json", b'{"steps": "home", "x": NaN}'),
            ("endless number", 400, "application/json", b'{"steps": "home", "x": 1e999}'),
            ("deep", 400, "application/json", b"[" * 200_000),
        ):
            with self.subTest(name):
                got, answer = self.raw(self.head("POST /v1/act", f"Content-Type: {kind}", f"Content-Length: {len(body)}") + body)
                self.assertEqual((got, answer["code"]), (status, "BAD_REQUEST"))
        self.assertEqual(self.double.calls, [])

    def test_other_ways_to_write_the_same_json(self):
        for kind, body in (("application/json; charset=utf-8", b'{"steps": "home"}'), ("Application/JSON", b'\xef\xbb\xbf{"steps": "home"}')):
            self.assertEqual(self.raw(self.head("POST /v1/act", f"Content-Type: {kind}", f"Content-Length: {len(body)}") + body)[0], 200)

    def test_a_client_that_asks_first_gets_its_go_ahead(self):
        s = self.connect()
        s.sendall(self.post(b"", "Expect: 100-continue", "Content-Length: 17"))
        self.assertEqual(s.recv(100), b"HTTP/1.1 100 Continue\r\n\r\n")
        s.sendall(b'{"steps": "home"}')
        self.assertTrue(s.recv(1000).startswith(b"HTTP/1.1 200 OK\r\n"))

    def test_the_answer_arrives_even_if_the_client_still_sends(self):
        head = self.post(b"", "Content-Length: 5000000")
        for data, status in ((head, 413), (head.replace(b"Bearer", b"bearer"), 401)):
            self.assertEqual(self.raw(data + b"x" * 5_000_000)[0], status)

    def test_names_in_the_path_stay_names(self):
        for name in ("..", "...", ".hidden", "a.", "a%2f..%2f..%2foutside", "..%5coutside", "a%00b", "C:", "a:b", "a\\b", "con", "NUL.txt", "Com1",
                     "x" * 256, "a*", "%2E%2E", "a%2e", "a%252eb", "a%20", "%20a", "nul%20.txt", "com%C2%B9", "a%ff", "a%", "a%zz", "a%0Ab", "a%3Ab"):
            for line in (f"GET /v1/skills/{name}", f"DELETE /v1/skills/{name}", f"POST /v1/skills/{name}/run", f"GET /v1/sessions/{name}/replay"):
                with self.subTest(line):
                    self.assertEqual(self.raw(self.head(line))[0], 400)
        for path in ("/v1/skills/../status", "/v1/skills//run", "//v1/status", "/v1/skills/a/../../status"):
            self.assertEqual(self.raw(self.head(f"GET {path}"))[0], 404)
        for name in ("a", "A-b_c.1", "x" * 255, "console", "com10", "2026-12-22_10-00-00 version 1.2", "für Zoë"):
            self.assertEqual(self.call("PUT", f"/v1/skills/{quote(name)}", {"text": name}), (200, {"ok": True}))
            self.assertEqual(self.double.texts[name], name)

    def test_the_body_cannot_replace_the_name_in_the_path(self):
        status, answer = self.call("PUT", "/v1/skills/good", {"text": "x", "name": "..\\evil"})
        self.assertEqual((status, answer["detail"]), (400, "unknown field «name», possible: text"))
        self.assertEqual(set(self.double.texts), {"weather", "endless"})

    def test_random_bytes_do_not_bring_it_down(self):
        self.change("HEAD_TIME", 0.2)
        dice, good = random.Random(4), self.post(b'{"steps": "home"}', "Content-Length: 17")
        for _ in range(150):
            data = bytearray(good)
            for _ in range(dice.randint(1, 6)):
                at = dice.randrange(len(data))
                data[at: at + dice.randint(0, 3)] = dice.randbytes(dice.randint(0, 3))
            s = self.connect()
            with contextlib.suppress(ConnectionError), s.makefile("rb") as file:
                s.sendall(data)
                s.shutdown(socket.SHUT_WR)
                self.assertRegex(file.read(), rb"^(HTTP/1\.1 \d{3} |$)")
        self.assertEqual(self.call("GET", "/v1/status")[0], 200)


class Strangers(Case):
    """Web pages and curious programs."""

    def test_nothing_without_the_token(self):
        token = self.server.token
        for given in (None, "", "Bearer", "Bearer ", "Bearer x", f"Basic {token}", f"Bearer {token}x", f"Bearer {token[:-1]}", token, "Bearer \xe4"):
            for method, path in (("GET", "/v1/status"), ("GET", "/v1/picture"), ("GET", "/v1/events"), ("GET", "/v1/nothing"), ("POST", "/v1/pause")):
                with self.subTest(given, path=path):
                    status, headers, content = self.request(method, path, Authorization=given)
                    self.assertEqual((status, headers["WWW-Authenticate"], json.loads(content)["code"]), (401, "Bearer", "UNAUTHORIZED"))
        self.assertEqual(self.request("GET", f"/v1/status?token={token}", Authorization=None)[0], 401)  # addresses end up in logs
        self.assertFalse(self.double.state["paused"])

    def test_no_web_page_gets_in_not_even_with_the_token(self):
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{self.server.port}"}, {"Origin": ""},
                        {"Origin": "vscode-webview://x"}, {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "none"}, {"Sec_Fetch_Site": "same-origin"}):
            for method, path in (("GET", "/v1/status"), ("POST", "/v1/pause"), ("OPTIONS", "/v1/pause")):
                with self.subTest(headers, method=method):
                    status, given, content = self.request(method, path, **headers)
                    self.assertEqual((status, json.loads(content)["code"]), (403, "FORBIDDEN"))
                    self.assertFalse([h for h in given if h.lower().startswith("access-control")])
        self.assertFalse(self.double.state["paused"])

    def test_no_other_name_for_this_pc(self):
        port = self.server.port
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1.evil.example:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}", f"[::1]:{port}",
                     f"0.0.0.0:{port}", f"127.1:{port}", ""):
            with self.subTest(host):
                self.assertEqual(self.call("GET", "/v1/status", Host=host), (403, {"ok": False, "code": "FORBIDDEN", "detail": "wrong Host, use 127.0.0.1"}))
        self.assertEqual(self.raw(self.head("GET /v1/status").replace(f"Host: 127.0.0.1:{port}\r\n".encode(), b""))[0], 403)
        self.assertEqual(self.call("GET", "/v1/status", Host=f"localhost:{port}")[0], 200)

    def test_only_this_pc(self):
        address = next((a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET) if not a[4][0].startswith("127.")), None)
        if not address:
            self.skipTest("this PC has no network address")
        with self.assertRaises(OSError):
            socket.create_connection((address, self.server.port), 0.5)

    def test_nobody_can_listen_on_the_same_port(self):
        with socket.socket() as thief:
            thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                thief.bind(("127.0.0.1", self.server.port))

    def test_silent_connections_do_not_keep_others_out(self):
        silent = [self.connect() for _ in range(api.STRANGERS + 20)]
        started = time.monotonic()
        self.assertEqual(self.call("GET", "/v1/status")[0], 200)
        self.assertLess(time.monotonic() - started, api.HEAD_TIME)  # so it did not wait until the silent ones had to go anyway
        silent[0].settimeout(2)
        with contextlib.suppress(ConnectionError):
            self.assertEqual(silent[0].recv(1), b"")  # the oldest had to go
        self.wait_for(lambda: len([t for t in threading.enumerate() if t.name == "api"]) <= api.STRANGERS + 1)

    def test_known_clients_are_never_pushed_out(self):
        _, events = self.listen()
        self.event(events)
        for _ in range(api.STRANGERS + 20):
            self.connect()
        self.double.set(text="still there")
        self.assertEqual(self.event(events)[1]["text"], "still there")

    def test_byte_by_byte_does_not_extend_the_time(self):
        self.change("HEAD_TIME", 0.4)
        self.change("BODY_TIME", 0.4)
        for start in (b"GET /v1/status HTTP/1.1\r\nX: ", self.head("POST /v1/act", "Content-Type: application/json", "Content-Length: 100000")):
            with self.subTest(start[:20]):
                s, started, answer = self.connect(), time.monotonic(), b""
                s.settimeout(0.02)
                s.sendall(start)
                while b"}" not in answer and time.monotonic() - started < 5:
                    with contextlib.suppress(TimeoutError):
                        answer += s.recv(4096)
                    with contextlib.suppress(OSError):
                        s.sendall(b"x")
                self.assertIn(b"408 Request Timeout", answer)
                self.assertLess(time.monotonic() - started, 2)

    def test_an_endless_head_ends(self):
        self.assertEqual(self.raw(b"GET /v1/status HTTP/1.1\r\nX: " + b"x" * 200_000)[0], 431)

    def test_too_many_known_clients(self):
        self.change("GUESTS", 2)
        for _ in range(2):
            self.event(self.listen()[1])
        self.assertEqual(self.call("GET", "/v1/status"), (503, {"ok": False, "code": "TOO_MANY", "detail": "2 connections are open already"}))

    def test_the_token_is_in_no_answer_and_no_log(self):
        with self.assertLogs("mirrorhand.api", logging.DEBUG) as logs:
            answers = [self.request("GET", path)[2] for path in ("/v1/status", "/v1/nothing", "/v1/settings?x=1")]
            answers.append(self.request("GET", "/v1/status", Authorization=f"Bearer {self.server.token}x")[2])
        said = "\n".join(logs.output)
        self.assertNotIn(self.server.token, said + str(answers))
        self.assertIn("GET /v1/status: 200", said)


class Events(Case):
    def test_the_state_at_once_and_every_change(self):
        _, file = self.listen()
        kind, data, _ = self.event(file)
        self.assertEqual((kind, data), ("state", self.double.status()))
        self.call("POST", "/v1/pause")
        kind, data, position = self.event(file)
        self.assertEqual((kind, data["state"], data["paused"]), ("state", "human", True))
        self.assertTrue(position.isdigit())
        self.double.set()  # the same state again is no news
        self.double.feed.tell("notice", {"title": "Mail", "text": "Zoë\nsecond line"})
        self.assertEqual(self.event(file)[:2], ("notice", {"title": "Mail", "text": "Zoë\nsecond line"}))

    def test_a_change_arrives_within_20_ms(self):
        """With other listeners, one of which has stopped reading, and with two streams."""
        self.listen()
        for path in ("/v1/stream?fps=30", "/v1/stream?width=500&fps=30"):
            threading.Thread(target=self.swallow, args=self.listen(path), daemon=True).start()
        files = [self.listen()[1] for _ in range(4)]
        for file in files:
            self.event(file)
        delays = []
        for i in range(60):
            self.double.show()
            started = time.perf_counter()
            self.double.set(text=str(i))
            for file in files:
                self.assertEqual(self.event(file)[1]["text"], str(i))
            delays.append((time.perf_counter() - started) * 1000)
            time.sleep(0.005)
        print(f"\n  a change at 4 listeners: median {statistics.median(delays):.1f} ms, slowest {max(delays):.1f} ms")
        self.assertLess(statistics.median(delays), 20)

    @staticmethod
    def swallow(s, _):
        with contextlib.suppress(OSError):
            while s.recv(100_000):
                pass

    def test_a_client_that_stops_reading_is_dropped_and_gets_the_newest_state_when_it_returns(self):
        self.change("SEND_TIME", 0.3)
        self.listen()  # reads nothing any more
        _, file = self.listen()
        self.event(file)
        self.assertEqual(len(self.server._guests), 2)
        end, i = time.monotonic() + 10, 0
        while len(self.server._guests) == 2:
            self.assertLess(time.monotonic(), end, "still connected")
            i += 1
            self.double.set(text=f"{i} " + "x" * 20_000)
            self.assertTrue(self.event(file)[1]["text"].startswith(f"{i} "))  # the other one hears everything all the time
        self.assertTrue(self.event(self.listen()[1])[1]["text"].startswith(f"{i} "))

    def test_after_a_break_the_missed_notices_follow(self):
        first, file = self.listen()
        self.event(file)
        self.double.feed.tell("notice", {"n": 1})
        position = self.event(file)[2]
        first.close()
        self.double.feed.tell("notice", {"n": 2})
        self.double.set(text="changed")
        self.double.feed.tell("notice", {"n": 3})
        _, file = self.listen("/v1/events", f"Last-Event-ID: {position}")
        self.assertEqual(self.event(file)[1]["text"], "changed")
        self.assertEqual([self.event(file)[1].get("n") for _ in range(3)], [2, None, 3])

    def test_a_new_client_does_not_get_old_notices(self):
        self.double.feed.tell("notice", {"n": 1})
        for last in ("", "abc", "-5", "\xb2", *["9" * 18] * 20):  # nobody waits for a position from the future, and nothing gets lost
            _, file = self.listen("/v1/events", f"Last-Event-ID: {last}")
            self.assertEqual(self.event(file)[0], "state")
            self.double.feed.tell("notice", {"last": last})
            self.assertEqual(self.event(file)[1], {"last": last})

    def test_only_the_last_100_notices_are_kept(self):
        start = self.double.feed.changes(None, 0)[0]
        for i in range(150):
            self.double.feed.tell("notice", i)
        self.assertEqual([data for _, data in self.double.feed.changes(start, 0)[1]], list(range(50, 150)))

    def test_of_what_holds_everything_only_the_newest_is_kept(self):
        """The text of a chat is always whole, and old ones must not stay in memory."""
        feed = self.double.feed
        start = feed.changes(None, 0)[0]
        for i in range(150):
            feed.tell("chat", {"text": i})
            feed.tell("notice", i)
            feed.tell("share", {"done": i})
        found = feed.changes(start, 0)[1]
        self.assertEqual([e for e in found if e[0] != "notice"], [("chat", {"text": 149}), ("share", {"done": 149})])
        self.assertEqual(found[-2:], [("notice", 149), ("share", {"done": 149})])
        now = feed.changes(None, 0)[0]
        feed.tell("chat", {"text": 149})
        self.assertEqual(feed.changes(now, 0), (now, []))

    def test_positions_go_on_after_a_restart(self):
        old = self.double.feed.changes(None, 0)[0]
        time.sleep(0.05)
        self.assertGreater(api.Feed().changes(None, 0)[0], old)

    def test_a_sign_of_life_while_nothing_happens(self):
        self.change("QUIET", 0.1)
        _, file = self.listen()
        self.event(file)
        self.assertEqual(file.readline(), b": still here\n")

    def test_who_hangs_up_frees_the_place(self):
        for path in ("/v1/events", "/v1/stream"):
            s, _ = self.listen(path)
            self.wait_for(lambda: len(self.server._guests) == 1)
            s.shutdown(socket.SHUT_RDWR)
            self.wait_for(lambda: not self.server._guests)

    def test_a_mistake_in_the_middle_ends_the_stream(self):
        self.double.changes = mock.Mock(side_effect=[(5, []), RuntimeError("private")])
        _, file = self.listen()
        self.assertEqual(self.event(file)[0], "state")
        self.assertEqual(file.read(), b"")


class Pictures(Case):
    def test_sizes_and_formats(self):
        self.double.show()
        for query, size, kind in (("", (500, 1082), "JPEG"), ("?width=300", (300, 649), "JPEG"), ("?width=4000&format=png", (1170, 2532), "PNG"),
                                  ("?format=png&width=16", (16, 35), "PNG")):
            status, headers, content = self.request("GET", f"/v1/picture{query}")
            image = Image.open(io.BytesIO(content))
            self.assertEqual((status, headers["Content-Type"], image.format, image.size), (200, f"image/{kind.lower()}", kind, size))
            for wanted, got in zip((10, 90, 200), image.convert("RGB").getpixel((5, 5)), strict=True):
                self.assertAlmostEqual(wanted, got, delta=3)

    def test_no_picture_yet(self):
        self.assertEqual(self.call("GET", "/v1/picture"), (422, {"ok": False, "code": "NO_PICTURE", "detail": "no iPhone is mirrored"}))

    def test_a_flat_picture_keeps_a_line(self):
        self.double.size = (4000, 1)
        self.double.show()
        self.assertEqual(Image.open(io.BytesIO(self.request("GET", "/v1/picture?width=16")[2])).size, (16, 1))

    def part(self, file):
        """The next picture of a stream."""
        self.assertEqual([file.readline().strip() for _ in range(2)], [b"--frame", b"Content-Type: image/jpeg"])
        size = int(file.readline().split(b":")[1])
        self.assertEqual(file.readline(), b"\r\n")
        data = file.read(size)
        self.assertEqual(file.readline(), b"\r\n")
        return data

    def test_each_picture_is_fetched_and_encoded_once_for_all(self):
        encode = mock.Mock(wraps=api._encode)
        self.change("_encode", encode)
        same = [self.listen("/v1/stream?width=200&fps=60")[1] for _ in range(6)]
        other = self.listen("/v1/stream?width=100&fps=60")[1]
        for i in range(1, 6):
            self.double.show()
            self.assertEqual(len({self.part(file) for file in same}), 1)
            self.part(other)
            self.assertEqual((self.double.fetched, encode.call_count), (i, 2 * i))
        self.request("GET", "/v1/picture?width=200")
        self.assertEqual((self.double.fetched, encode.call_count), (5, 10))

    def test_a_still_picture_costs_nothing(self):
        self.double.show()
        s, file = self.listen("/v1/stream?fps=60")
        self.part(file)
        self.assertEqual(file.readline(), b"--frame\r\n")  # already there: a browser shows the picture now, not with the next one
        s.settimeout(0.3)
        with self.assertRaises(TimeoutError):
            file.read(1)
        self.assertEqual(self.double.fetched, 1)

    def test_not_more_pictures_than_wanted_and_always_the_newest(self):
        _, file = self.listen("/v1/stream?width=16&fps=20")
        ended = threading.Event()

        def film():
            while not ended.wait(0.004):
                self.double.show()

        threading.Thread(target=film, daemon=True).start()
        self.addCleanup(ended.set)
        self.part(file)
        started = time.monotonic()
        for _ in range(20):
            self.part(file)
        self.assertGreater(time.monotonic() - started, 0.9)
        self.assertLess(self.double.fetched, 25)

    def test_the_numbers_may_start_again(self):
        """The receiver was restarted: no iPhone for a while, then smaller numbers."""
        self.double.show(700)
        _, file = self.listen("/v1/stream?width=16&fps=60")
        self.part(file)
        self.double.show(0)
        time.sleep(0.05)
        self.assertEqual(self.call("GET", "/v1/picture")[0], 422)
        self.double.show(1)
        self.part(file)

    def test_a_large_png_does_not_hold_up_the_others(self):
        go_on, real = threading.Event(), api._encode

        def encode(picture, width, format):
            if format == "png":
                self.assertTrue(go_on.wait(5))
            return real(picture, width, format)

        self.change("_encode", encode)
        self.double.show()
        slow = threading.Thread(target=self.request, args=("GET", "/v1/picture?format=png"))
        slow.start()
        self.wait_for(lambda: self.server.pictures._encoded)
        self.assertEqual(self.request("GET", "/v1/picture")[0], 200)
        go_on.set()
        slow.join()

    def test_everybody_who_waits_learns_of_a_failure(self):
        self.double.show()
        self.change("_encode", mock.Mock(side_effect=MemoryError))
        for _ in range(2):
            self.assertEqual(self.call("GET", "/v1/picture")[1]["detail"][:14], "MemoryError in")
        self.change("_encode", mock.Mock(return_value=b"x"))
        self.double.show()
        self.assertEqual(self.request("GET", "/v1/picture")[2], b"x")


class LongWork(Case):
    def start(self, line, body):
        s = self.connect()
        body = json.dumps(body).encode()
        s.sendall(self.head(line, "Content-Type: application/json", f"Content-Length: {len(body)}") + body)
        return s

    def test_others_go_on_and_hanging_up_stops_it(self):
        _, events = self.listen()
        self.event(events)
        for line, body, what in (("POST /v1/skills/endless/run", {}, "endless"), ("POST /v1/site", {"url": "http://localhost/endless"}, "http://localhost/endless"),
                                 ("POST /v1/act", {"steps": "wait 30"}, "wait 30")):
            with self.subTest(line):
                n = len(self.double.calls)
                s = self.start(line, body)
                self.wait_for(lambda n=n: len(self.double.calls) > n)
                self.assertEqual(self.call("GET", "/v1/look")[0], 200)
                started = time.monotonic()
                s.close()
                self.assertEqual(self.event(events)[1], {"title": "stopped", "text": what})
                self.assertLess(time.monotonic() - started, 1)

    def test_more_bytes_are_no_reason_to_stop(self):
        s = self.start("POST /v1/act", {"steps": "wait 0.4"})
        s.sendall(b"GET /v1/status HTTP/1.1\r\n\r\n")
        with s.makefile("rb") as file:
            self.assertIn(b'"text": "wait 0.4"', file.read())

    def test_the_end_of_the_api_stops_it(self):
        self.start("POST /v1/skills/endless/run", {})
        self.wait_for(lambda: self.double.calls)
        position = self.double.feed.changes(None, 0)[0]
        self.server.close()
        self.assertEqual(self.double.feed.changes(position, 3)[1], [("notice", {"title": "stopped", "text": "endless"})])


class Life(Case):
    def test_port_and_token_are_in_a_file_until_the_end(self):
        entry = store.load("api.json")
        self.assertEqual(entry, {"port": self.server.port, "token": self.server.token})
        self.assertGreaterEqual(len(entry["token"]), 43)
        self.server.close()
        self.assertFalse((self.home / "api.json").exists())
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", entry["port"]), 0.3)

    def test_a_taken_port_is_no_problem_and_the_newer_one_keeps_its_file(self):
        second = api.serve(self.double, self.server.port)
        self.addCleanup(second.close)
        self.assertNotEqual((second.port, second.token), (self.server.port, self.server.token))
        self.server.close()
        self.assertEqual(store.load("api.json"), {"port": second.port, "token": second.token})
        self.assertEqual(self.call("GET", "/v1/status", server=second)[0], 200)

    def test_a_port_that_no_browser_opens_is_left_alone(self):
        """Seen on December 24: Windows gave 1720, and Edge showed ERR_UNSAFE_PORT instead of the pages."""
        given = []
        with mock.patch.object(api, "REFUSED", mock.MagicMock(__contains__=lambda _, port: len(given.append(port) or given) < 3)):
            third = api.serve(self.double, 0)
            self.addCleanup(third.close)
        self.assertEqual((third.port, len(set(given))), (given[2], 3))
        self.assertEqual(self.call("GET", "/v1/status", server=third)[0], 200)

    def test_no_port_at_all(self):
        with mock.patch.object(socket.socket, "bind", side_effect=OSError), self.assertRaises(OSError):
            api.serve(self.double, 0)

    def test_a_shortage_of_threads_passes(self):
        start, short = threading.Thread.start, []

        def tired(thread):
            if thread.name == "api" and len(short) < 3:
                short.append(1)
                raise RuntimeError("can't start new thread")
            start(thread)

        with mock.patch.object(threading.Thread, "start", tired):
            for _ in range(3):
                self.connect()
            self.wait_for(lambda: len(short) == 3)
        self.assertEqual(self.call("GET", "/v1/status")[0], 200)


class Documentation(unittest.TestCase):
    """docs/API.md: its examples run as they stand, and its tables say what the program does."""

    TEXT = (ROOT / "docs/API.md").read_text("utf-8")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name)  # stands for %USERPROFILE%
        self.environment = {**{k: v for k, v in os.environ.items() if k != "MIRRORHAND_HOME"}, "USERPROFILE": str(self.user), "PYTHONUTF8": "1"}

    def run_example(self, language, command, ending, replace=("", "")):
        """What the example prints, and what has reached the iPhone meanwhile."""
        example = self.user / f"example{ending}"
        # Windows PowerShell takes a file without this mark for another encoding. Typed into its window, the example does not need it.
        example.write_text(re.search(rf"```{language}\n(.+?)```", self.TEXT, re.S)[1].replace(*replace), "utf-8-sig" if ending == ".ps1" else "utf-8")
        options = {"cwd": self.user, "env": self.environment, "encoding": "utf-8", "creationflags": subprocess.CREATE_NO_WINDOW}
        with subprocess.Popen([sys.executable, str(ROOT / "tests/api_double.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **options) as phone:
            self.assertEqual(phone.stdout.readline(), "ready\n")
            done = subprocess.run([*command, str(example)], capture_output=True, timeout=60, **options)
            calls = [json.loads(line) for line in phone.communicate(timeout=30)[0].splitlines()]
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertFalse((self.user / ".mirrorhand/api.json").exists())
        return done.stdout, calls

    def test_curl(self):
        # «Grüezi» instead of «Wi-Fi»: Windows PowerShell breaks such letters without the line about them
        command = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
        printed, calls = self.run_example("powershell", command, ".ps1", ("Wi-Fi", "Gr\u00fcezi"))
        self.assertIn('"name": "Test phone"', printed)
        self.assertEqual(calls, [["API", "open Settings"], ["API", "tap Gr\u00fcezi"]])
        with Image.open(self.user / "iphone.jpg") as picture:
            self.assertEqual((picture.format, picture.width), ("JPEG", 300))

    def test_python(self):
        printed, calls = self.run_example("python", [sys.executable], ".py")
        self.assertEqual(printed.splitlines(), ["Test phone", "{'text': 'open Settings\\ntap Wi-Fi', 'changed': [True, True], 'ok': True}", "ready"])
        self.assertEqual(calls, [["API", "open Settings"], ["API", "tap Wi-Fi"]])
        with Image.open(self.user / "iphone.png") as picture:
            self.assertEqual((picture.format, picture.width), ("PNG", 500))

    @unittest.skipUnless(shutil.which("node"), "Node is not installed, so its example has not been tried")
    def test_node(self):
        printed, calls = self.run_example("js", [shutil.which("node") or ""], ".mjs")
        self.assertEqual(printed.splitlines(), ["Test phone", "{ text: 'open Settings\\ntap Wi-Fi', changed: [ true, true ], ok: true }", "TimeoutError"])
        self.assertEqual(calls[-1], ["API", "wait 60"])
        with Image.open(self.user / "iphone.jpg") as picture:
            self.assertEqual((picture.format, picture.width), ("JPEG", 500))

    def test_every_request_with_all_of_its_fields(self):
        functions = [f for owner in (api._Client, api.Services) for f in vars(owner).values() if hasattr(f, "request")]
        requests = {f.request: api.inspect.signature(f).parameters for f in functions if "/v1/" in f.request}  # the others are the door of the studio
        documented = {}
        for lines, fields in re.findall(r"^\| ((?:`[A-Z]+ /v1/[^`]+`(?:, )?)+) \| ([^|]*)\|", self.TEXT, re.M):
            for line in re.findall(r"`([^`]+)`", lines):
                documented[line] = fields
        self.assertEqual(documented.keys(), requests.keys())
        for line, parameters in requests.items():
            expected = {k for k in parameters if k not in ("self", "stop", "body") and f"<{k}>" not in line}
            self.assertEqual(set(re.findall(r"`(\w+)`", documented[line])) - set(api.FORMATS), expected, line)
            for name, value in re.findall(r"`(\w+)` \([^)]*default (\d+)\)", documented[line]):
                self.assertEqual(parameters[name].default, int(value), line)

    def test_every_status_with_its_code(self):
        program = Path(api.__file__).read_text("utf-8")
        used = {*re.findall(r'_Refused\((\d+), "(\w+)"', program)}
        table = {(status, code) for line, code in re.findall(r"^\| ([\d, ]+) \| `(\w+)` \|", self.TEXT, re.M) for status in line.split(", ")}
        self.assertEqual(table, used)


if __name__ == "__main__":
    unittest.main()
