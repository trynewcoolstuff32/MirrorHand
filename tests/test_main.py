# SPDX-License-Identifier: FSL-1.1-MIT
"""The commands of the console, with the real way to the drawn iPhone and to the local API."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from api_double import Double
from PIL import Image

from mirrorhand import __main__ as console
from mirrorhand import api, link, service, studio
from mirrorhand.frames import Frames
from mirrorhand.model import PhoneError
from tests.stand import Stand


def call(*words):
    """(exit code, what it said, its errors) as a console with the old code page of Windows shows it"""
    out, err = (io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for _ in range(2))
    with mock.patch.multiple(sys, stdout=out, stderr=err):
        code = console.main(list(words))
        out.flush()
        err.flush()
    return code, *(s.buffer.getvalue().decode("utf-8").replace("\r\n", "\n") for s in (out, err))


class WithAnIphone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stand = Stand()
        cls.addClassCleanup(cls.stand.close)

    def test_what_an_ai_does(self):
        code, said, wrong = call("look")
        self.assertEqual((code, wrong), (0, ""))
        self.assertIn("Settings", said)
        code, said, wrong = call("act", "open Settings;", "tap Wi-Fi;", "expect «Guest network» t=5")
        self.assertEqual((code, wrong), (0, ""))
        self.assertIn("Guest network", said)
        self.assertIn("Wi-Fi", call("look", "--full")[1])

    def test_a_step_that_fails(self):
        code, said, wrong = call("act", "expect «no such text» t=0")
        self.assertEqual((code, said, wrong.split()[0]), (1, "", "TIMEOUT"))

    def test_a_picture_for_a_person(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "part.png"
            code, said, _ = call("zoom", str(file), "--region", "0", "0", "250", "200", "--grid")
            self.assertEqual(code, 0)
            self.assertIn("units 0 0 250 200, 2 pixels for each", said)
            with Image.open(file) as picture:
                self.assertEqual(picture.size, (500, 400))

    def test_status(self):
        self.assertRegex(call("status")[1], r"^Bluetooth: connected\nPicture: \d+ x \d+\nLocal API: ready\n$")
        with mock.patch.object(self.stand.control, "status", lambda: {"trouble": "Bluetooth is off", "receiver": "no UxPlay", "api": "it ended with code 3"}):
            self.assertEqual(call("status")[1], "Bluetooth: Bluetooth is off\nPicture: no UxPlay\nLocal API: it ended with code 3\n")

    def test_the_pin_as_long_as_it_is_needed(self):
        for state, said, pin in (("waiting", "waits for an iPhone; on the iPhone: Control Center", True), ("connecting", "an iPhone connects", True),
                                 ("asleep", "the iPhone is locked", False), ("off", "there is no receiver", False)):
            with self.subTest(state), mock.patch.object(Frames, "info", lambda _, state=state: {"state": state, "pin": "4711", "size": (0, 0)}):
                told = call("status")[1]
                self.assertIn(f"Picture: {said}", told)
                self.assertEqual("PIN: 4711" in told, pin)


class Without(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name, "MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{os.getpid()}none"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_mirrorhand_is_not_running(self):
        for words in (["status"], ["look"], ["act", "home"], ["studio"], ["stop"]):
            code, said, wrong = call(*words)
            self.assertEqual((code, said, wrong.split()[0]), (1, "", "NOT_RUNNING"), words)

    def test_without_a_command_it_is_the_service(self):
        with mock.patch.object(service, "main") as main:
            self.assertEqual(console.main([]), 0)
        main.assert_called_once_with()

    def test_the_studio(self):
        server = api.serve(Double(), 0)
        self.addCleanup(server.close)
        with mock.patch.object(studio, "show") as show:
            self.assertEqual(call("studio")[0], 0)
        self.assertRegex(show.call_args[0][0], rf"^http://127\.0\.0\.1:{server.port}/studio/#/\?key=\S+$")

    def test_the_api_says_what_is_wrong(self):
        server = api.serve(Double(), 0)
        self.addCleanup(server.close)
        with self.assertRaises(PhoneError) as e:
            link.api("POST /v1/studio", page="../..", show=False)
        self.assertEqual(e.exception.code, "BAD_REQUEST")
        self.assertIn("url", link.api("POST /v1/studio", page="skills", show=False))

    def test_from_a_console(self):
        done = subprocess.run([sys.executable, "-m", "mirrorhand", "--help"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        for command in ("status", "look", "act", "zoom", "studio"):
            self.assertIn(command, done.stdout)


if __name__ == "__main__":
    unittest.main()
