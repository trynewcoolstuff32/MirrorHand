# SPDX-License-Identifier: FSL-1.1-MIT
"""The commands of the console, with the real way to the drawn iPhone and to the local API."""

import io
import os
import site
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from api_double import Double
from PIL import Image

from mirrorhand import __main__ as console
from mirrorhand import api, link, service, settings, studio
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
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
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


class Sending(unittest.TestCase):
    """«Send to > iPhone» of the Explorer: pythonw.exe -m mirrorhand send <paths>"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name, "MIRRORHAND_CONTROL": "1",
                                             "MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{os.getpid()}none"})
        patch.start()
        self.addCleanup(patch.stop)
        never = mock.patch.object(service, "start", side_effect=AssertionError)  # the real one
        never.start()
        self.addCleanup(never.stop)
        self.double = Double()

    def serve(self):
        server = api.serve(self.double, 0)
        self.addCleanup(server.close)

    def test_files_and_folders(self):
        self.serve()
        self.assertEqual(call("send", "C:\\a b.txt", "C:\\Ferien"), (0, "Saved in Files\n", ""))
        self.assertEqual(self.double.calls, [("share", ["C:\\a b.txt", "C:\\Ferien"], None, "told")])
        call("send", "here.txt")
        self.assertEqual(self.double.calls[-1][1], [str(Path("here.txt").absolute())])

    def test_without_a_console(self):
        self.serve()
        pythonw = Path(sys._base_executable).with_name("pythonw.exe")
        code = "import sys; from mirrorhand import __main__, service; service.start = lambda: False; sys.exit(__main__.main())"  # never the real one
        environ = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), *site.getsitepackages()])}
        done = subprocess.run([pythonw, "-c", code, "send", "C:\\Grüsse 🙂.txt"], cwd=ROOT, env=environ, timeout=60)
        self.assertEqual((done.returncode, self.double.calls), (0, [("share", ["C:\\Grüsse 🙂.txt"], None, "told")]))

    def test_mirrorhand_is_started_first(self):
        with mock.patch.object(service, "start", side_effect=lambda: threading.Timer(0.3, self.serve).start() or True) as start:
            self.assertEqual(call("send", "C:\\a.txt")[0], 0)
        start.assert_called_once_with()
        self.assertEqual(len(self.double.calls), 1)

    def test_it_does_not_start(self):
        with mock.patch.object(service, "start", return_value=False), mock.patch.object(console, "_box") as box:
            code, said, wrong = call("send", "C:\\a.txt")
            self.assertEqual((code, said, wrong.split()[0], box.call_count), (1, "", "NOT_RUNNING", 0))
            with mock.patch.multiple(sys, stdout=None, stderr=None), mock.patch.object(settings, "language", return_value="de"):
                self.assertEqual(console.main(["send", "C:\\a.txt"]), 1)
            self.assertIn("Startmenü", box.call_args[0][0])
        with mock.patch.object(service, "start", return_value=True) as start, mock.patch.object(console, "START", 0.3):
            self.assertEqual(call("send", "C:\\a.txt")[2].split()[0], "NOT_RUNNING")
        start.assert_called_once_with()

    def test_what_goes_wrong_there_is_told_by_the_window(self):
        self.serve()
        with mock.patch.object(Double, "share", side_effect=PhoneError("NO_BLUETOOTH", "")), mock.patch.object(service, "start") as start, \
                mock.patch.object(console, "_box") as box, mock.patch.multiple(sys, stdout=None, stderr=None):
            self.assertEqual(console.main(["send", "C:\\a.txt"]), 1)
        self.assertEqual((start.call_count, box.call_count), (0, 0))

    def test_the_box(self):
        with mock.patch.object(console.ctypes, "windll") as windll:
            console._box("Hello")
        self.assertEqual(windll.user32.MessageBoxW.call_args[0][1:3], ("Hello", "MirrorHand"))


class Without(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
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
        for command in ("status", "look", "act", "zoom", "send", "studio"):
            self.assertIn(command, done.stdout)


if __name__ == "__main__":
    unittest.main()
