# SPDX-License-Identifier: FSL-1.1-MIT
"""Asks a real web server on this PC that speaks the interface of OpenAI, like the apps for the iPhone do, and the shortcut through the real API."""

import json
import os
import socket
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

from mirrorhand import api, helper, store
from mirrorhand.model import PhoneError


def says(text):
    return json.dumps({"id": "x", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]}).encode()


class App(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.server.asked.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.server.answer(self)

    def give(self, content, status=200):
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_):
        """Nothing: some tests break the connection."""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = Server(("127.0.0.1", 0), App)
        self.app.asked, self.app.answer = [], lambda request: request.give(says("Cake."))
        threading.Thread(target=self.app.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.port = self.app.server_address[1]
        self.set(url=f"http://127.0.0.1:{self.port}/v1", model="qwen3-1.7b")

    def set(self, **helper):
        store.save("settings.json", {"helper": helper})

    def fails(self, code, **more):
        with self.assertRaises(PhoneError) as e:
            helper.ask("Which one is a dessert?", **more)
        self.assertEqual(e.exception.code, code)
        return e.exception.detail


class OverAnApp(Case):
    def test_a_question(self):
        self.app.answer = lambda request: request.give(says(" Kuchen 🍰\n"))
        self.assertEqual(helper.ask("Was ist süss?"), "Kuchen 🍰")
        (path, headers, body), = self.app.asked
        self.assertEqual((path, headers["Host"], headers.get("Authorization")), ("/v1/chat/completions", f"127.0.0.1:{self.port}", None))
        self.assertEqual(body, {"model": "qwen3-1.7b", "messages": [{"role": "user", "content": "Was ist süss?"}], "stream": False})

    def test_a_name_a_key_and_no_model(self):
        self.set(url=f"http://localhost:{self.port}/", key="secret")
        self.assertEqual(helper.ask("?"), "Cake.")
        (path, headers, body), = self.app.asked
        self.assertEqual((path, headers["Host"], headers["Authorization"]), ("/chat/completions", f"localhost:{self.port}", "Bearer secret"))
        self.assertNotIn("model", body)

    def test_what_it_thinks_is_not_the_answer(self):
        self.app.answer = lambda request: request.give(says("<think>\nSoup is <b>not</b>…\n</think>\n\nCake."))
        self.assertEqual(helper.ask("?"), "Cake.")

    def test_an_answer_in_pieces(self):
        def pieces(request):
            request.send_response(200)
            request.send_header("Transfer-Encoding", "chunked")
            request.end_headers()
            for piece in (says("Cake.")[:20], says("Cake.")[20:], b""):
                request.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))

        self.app.answer = pieces
        self.assertEqual(helper.ask("?"), "Cake.")

    def test_what_goes_wrong_there(self):
        for content, status, detail in (
            (b'{"error": "model not found"}', 404, "says 404: {\"error\": \"model not found\"}"), (b"<html>", 200, "interface"), (b"[]", 200, "interface"),
            (b'{"choices": []}', 200, "interface"), (b'{"choices": [{"message": null}]}', 200, "interface"), (says(None), 200, "empty"),
            (says("<think>x</think> "), 200, "empty"), (b"x" * (helper.MAX_ANSWER + 1), 200, "far more text"),
        ):
            with self.subTest(content[:40]):
                self.app.answer = lambda request, content=content, status=status: request.give(content, status)
                self.assertIn(detail, self.fails("AI_FAILED"))

    def test_nobody_is_there(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            for url in (f"http://127.0.0.1:{s.getsockname()[1]}/v1", "http://127.0.0.1:99999/v1", "http://no-such-name.invalid/v1"):
                self.set(url=url)
                with self.subTest(url):
                    self.assertIn("in front", self.fails("AI_FAILED"))
        self.app.answer = lambda request: request.connection.shutdown(socket.SHUT_RDWR)
        self.set(url=f"http://127.0.0.1:{self.port}")
        self.assertIn("in front", self.fails("AI_FAILED"))

    def test_the_time_counts_for_all_of_it(self):
        end = threading.Event()
        self.addCleanup(end.set)

        def drips(request):
            request.send_response(200)
            request.send_header("Content-Length", "1000")
            request.end_headers()
            while not end.wait(0.1):
                request.wfile.write(b" ")

        for answer in (drips, lambda request: end.wait(30)):
            self.app.answer, start = answer, time.monotonic()
            self.fails("AI_TIMEOUT", seconds=0.1)  # 1 s is the least
            self.assertLess(time.monotonic() - start, 20)

    def test_only_in_the_own_network(self):
        self.set(url="http://8.8.8.8/v1")
        self.assertIn("own network", self.fails("NO_HELPER"))
        for url in ("https://127.0.0.1/v1", "127.0.0.1:80", "http://a b/", "http://me@127.0.0.1/", "http://127.0.0.1/ü", 5, ["x"]):
            self.set(url=url)
            with self.subTest(url):
                self.assertIn("must look like", self.fails("NO_HELPER"))

    def test_off_until_it_is_set_up(self):
        store.save("settings.json", {})
        for value in ({}, {"helper": None}, {"helper": "yes"}, {"helper": {"shortcut": "yes"}}, {"helper": {"shortcut": True}}):
            store.save("settings.json", value)
            self.fails("NO_HELPER")
        self.fails("NO_HELPER")


class OverTheShortcut(Case):
    def setUp(self):
        super().setUp()
        self.set(shortcut=True)

    def test_a_question(self):
        self.assertEqual(helper.ask("?", 5, lambda prompt, seconds: f" {prompt} {seconds:g} "), "? 5")
        self.assertEqual([helper.ask("?", wish, lambda prompt, seconds: f"{seconds:g}") for wish in (0, 9999, float("nan"))], ["1", "600", "1"])
        self.fails("AI_FAILED", shortcut=lambda prompt, seconds: None)
        self.fails("AI_FAILED", shortcut=lambda prompt, seconds: " ")

    def test_another_program_asks_the_mirrorhand_that_is_running(self):
        self.fails("NOT_RUNNING", shortcut=helper._from_service)

        class Services(api.Services):
            def helper(self, prompt, seconds=60.0, *, stop):
                return helper.ask(prompt, seconds, lambda text, seconds: f"answer to {text} 🍰" if text else None)

        server = api.serve(Services(), 0)
        self.addCleanup(server.close)
        self.assertEqual(helper.ask("süss", shortcut=helper._from_service), "answer to süss 🍰")
        with self.assertRaises(PhoneError) as e:
            helper.ask("", shortcut=helper._from_service)
        self.assertEqual(e.exception.code, "AI_FAILED")
        done = self.program("süss")
        self.assertEqual((done.stdout.decode(), done.returncode), ("answer to süss 🍰\r\n", 0), done.stderr)
        for port in 1, self.port:  # after a crash nobody listens there any more, or another program
            store.save("api.json", {"port": port, "token": "from before a crash"})
            self.app.answer = lambda request: (request.give(b"<html>"), request.connection.shutdown(socket.SHUT_RDWR))
            self.fails("NOT_RUNNING", shortcut=helper._from_service)

    def program(self, *arguments):
        return subprocess.run([sys.executable, "-m", "mirrorhand.helper", *arguments], cwd=ROOT, capture_output=True, timeout=180, check=False)

    def test_the_program_says_what_is_missing(self):
        store.save("settings.json", {})
        done = self.program("?", "--seconds", "3")
        self.assertEqual((done.stdout, done.returncode), (b"", 1))
        self.assertTrue(done.stderr.startswith(b"NO_HELPER"), done.stderr)


if __name__ == "__main__":
    unittest.main()
