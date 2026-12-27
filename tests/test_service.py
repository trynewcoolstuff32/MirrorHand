# SPDX-License-Identifier: FSL-1.1-MIT
"""MirrorHand in the background, as a real process with a pretended Bluetooth, see service_double.py."""

import contextlib
import logging
import msvcrt
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import __version__, airplay, devices, service, store
from mirrorhand.frames import Frames
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from tests.service_double import PATIENCE, Running

LIFTED = "touch " + "00" * 13  # no finger touches, and none is counted


class Case(unittest.TestCase):
    def setUp(self):
        self.service = Running()
        self.enterContext(mock.patch.dict(os.environ, self.service.settings))
        self.addCleanup(self.service.close)

    def agent(self, name="Claude"):
        link = Link(name)
        self.addCleanup(link.close)
        return link


class Process(Case):
    def test_it_starts_without_bluetooth_finds_it_later_and_comes_back_after_it_was_turned_off(self):
        self.service.set("off")
        self.service.start()
        status = self.service.until(trouble="BLUETOOTH_OFF this PC has no Bluetooth, or it is turned off", receiver="")
        self.assertEqual((status["bluetooth"], status["state"], status["version"]), (False, "offline", __version__))
        with self.assertRaises(PhoneError) as e:
            self.agent()("touch", x=5000, y=5000)
        self.assertEqual(e.exception.code, "NO_BLUETOOTH")
        for _ in range(2):
            self.service.set("off", False)
            self.service.until(bluetooth=True, trouble="", state="ready")
            self.service.set("off")
            self.service.until(bluetooth=False, state="offline")
        self.assertEqual(self.service.radio(), ["visible", "gone"] * 2)

    def test_whether_the_iphone_knows_the_touch_screen(self):
        self.service.set("no touch")
        self.service.start()
        self.service.until(bluetooth=True, touch=False)
        self.service.set("no touch", False)
        self.service.until(bluetooth=True, touch=True)
        self.service.set("one away")
        self.service.until(bluetooth=False, touch=False)

    def test_a_bluetooth_that_starts_only_in_part_is_started_again(self):
        self.service.set("half")
        self.service.start()
        self.service.until(bluetooth=False, trouble="BLUETOOTH_REFUSED service 1812: error 1")
        self.service.set("half", False)
        self.service.until(bluetooth=True, trouble="")

    def test_what_was_meant_for_one_iphone_does_not_go_on_at_another_one(self):
        self.service.start()
        self.service.until(bluetooth=True)
        self.service.shows("one")
        self.until(lambda: devices.active()["name"] == "one")
        agent, ended = self.agent(), []

        def write():
            try:
                agent("type", text="a long text " * 5000)  # longer than a busy PC needs for the change
            except PhoneError as e:
                ended.append(e.code)

        writer = threading.Thread(target=write)
        writer.start()
        self.until(lambda: len(self.service.radio()) > 20)
        self.service.set("other away", False)
        self.until(lambda: len(devices.known()) == 2)
        self.assertEqual(self.uses()[-1], "one", "it is only there, nobody looks at it")
        self.service.shows("other")
        self.until(lambda: self.uses()[-1] == "other")
        writer.join(PATIENCE)
        self.assertEqual(ended, ["UNKNOWN_RESULT"])  # part of the text stands on the first one
        self.service.until(bluetooth=True)
        with self.assertRaisesRegex(PhoneError, "CHANGED another iPhone"):
            agent("type", text="secret")  # it has not looked at this one
        self.assertEqual(self.service.radio("other.txt"), [])
        self.service.person("touch", x=5000, y=5000)
        self.assertEqual(self.service.radio("other.txt")[-1], LIFTED)

    def test_whatever_is_seen_is_touched(self):
        """Two iPhones, and one of them drops out for a moment while its picture is there."""
        self.service.set("other away", False)
        self.service.start()
        self.service.until(bluetooth=True)
        self.service.shows("other")
        self.until(lambda: self.uses()[-1] == "None")  # which of the two is it? Bluetooth does not tell
        self.service.until(bluetooth=False, why_not="unclear", trouble="")
        self.service.set("one away")
        self.service.until(bluetooth=True, why_not="")
        self.service.set("one away", False)
        self.service.set("other away")
        self.service.until(bluetooth=False, why_not="another")
        with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH only another iPhone"):
            self.agent()("touch", x=5000, y=5000)
        self.service.set("other away", False)
        self.service.until(bluetooth=True, why_not="")
        self.assertEqual(self.uses()[-1], "other")
        self.service.shows("one")
        self.until(lambda: self.uses()[-1] == "one")

    def test_what_waits_does_not_go_to_another_one(self):
        """An AI waits a moment after a touch of the person. Meanwhile the iPhone in the picture changes, and the list of iPhones is busy."""
        self.service.set("other away", False)
        for iphone in "other", "one":
            self.service.set(f"{'one' if iphone == 'other' else 'other'} away")
            self.service.until() if self.service.processes else self.service.start()
            self.service.shows(iphone)
            self.until(lambda iphone=iphone: self.uses()[-1] == iphone)
            self.service.set(f"{'one' if iphone == 'other' else 'other'} away", False)
        self.service.until(bluetooth=True)
        agent, answers = self.agent(), []

        def touch():
            try:
                answers.append(agent("touch", x=5000, y=5000))
            except PhoneError as e:
                answers.append(e.code)

        def noticed():
            """The person goes on touching until then, so it does not matter how busy this PC is."""
            if self.uses()[-1] != "other":
                with contextlib.suppress(PhoneError):  # the change may come in the middle of it
                    self.service.person("touch", x=1000, y=1000, wait=PATIENCE)
            return self.uses()[-1] == "other"

        with (self.service.home / "devices.json.lock").open("r+b") as busy:
            self.until(lambda: self.locks(busy))
            self.service.shows("other")
            self.service.person("touch", x=1000, y=1000, wait=PATIENCE)
            waits = threading.Thread(target=touch)
            waits.start()
            time.sleep(1)
        self.until(noticed)
        waits.join(PATIENCE)
        self.assertEqual(answers, ["CHANGED"])
        self.assertFalse([line for line in self.service.radio("other.txt") if (5000).to_bytes(2, "little").hex() in line], "the touch of the AI")

    @staticmethod
    def locks(file):
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def test_whoever_the_person_chooses_is_not_the_one_in_the_picture(self):
        """So its mirroring ends, and the chosen one can show its own."""
        self.service.start()
        self.service.until(bluetooth=True)
        self.service.shows("one")
        self.until(lambda: devices.active() and devices.active()["name"] == "one")
        self.service.set("other away", False)
        self.until(lambda: len(devices.known()) == 2)
        chosen = next(d for d in devices.known() if d["name"] != "one")
        devices.change(chosen["id"], {"active": True})
        self.service.person("settings", wait=PATIENCE)
        self.until(lambda: self.uses()[-1] == "other")
        self.until(lambda: len(self.service.radio("receiver.txt")) == 2)
        self.service.until(bluetooth=True, why_not="")
        self.assertEqual(devices.active()["id"], chosen["id"])

    def test_a_bluetooth_that_never_answers_is_started_again(self):
        self.service.set("stuck")
        self.service.start()
        self.service.until(bluetooth=False, trouble="Windows does not answer")
        self.service.set("stuck", False)
        self.service.until(bluetooth=True, trouble="")

    def test_a_second_copy_ends_without_touching_anything_of_the_first(self):
        self.service.start()
        self.service.until(bluetooth=True)
        token = (self.service.home / "token").read_bytes()
        frames = Frames()
        self.addCleanup(frames.close)
        pin = frames.info()["pin"]
        self.assertRegex(pin, r"^\d{4}$")
        second = self.service.start()
        self.assertEqual(second.wait(PATIENCE), 1)
        self.assertIn("already running", self.service.said())
        self.assertEqual((self.service.home / "token").read_bytes(), token)
        self.assertEqual((frames.info()["pin"], self.service.radio()), (pin, ["visible"]))
        self.service.until(bluetooth=True)  # through the connection that was open all the time

    def test_quit_lifts_the_finger_stops_a_long_text_and_ends_the_receiver(self):
        process = self.service.start()
        self.service.until(bluetooth=True)
        self.until(lambda: self.service.radio("receiver.txt"))
        self.assertTrue(self.service.receives())
        writer = self.agent()
        writer("status")
        writer.socket.settimeout(PATIENCE)
        # An answer would only come after a minute, so nobody waits for it here
        writer.socket.sendall(f'{{"cmd": "type", "text": "{"a long letter " * 200}", "who": "Claude", "token": "{writer.token}"}}\n'.encode())
        self.until(lambda: len(self.service.radio()) > 20)
        self.service.person("quit")
        begin = time.monotonic()
        self.assertEqual(process.wait(PATIENCE), 0)
        self.assertLess(time.monotonic() - begin, 40)
        lines = self.service.radio()
        self.assertEqual(lines[-1], "gone")
        self.assertLess(len(lines), 2000)
        self.assertEqual(lines[-2], "keys " + "00" * 8, "no key stays pressed")
        self.assertFalse(self.service.receives())
        self.assertEqual(self.service.radio("api.txt"), ["started", "stopped"])

    def test_the_command_that_stops_it_in_the_background(self):
        process = self.service.start()
        self.service.until(bluetooth=True)
        done = subprocess.run([sys.executable, "-m", "mirrorhand", "stop"], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=PATIENCE)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "MirrorHand ends\n", ""))
        self.assertEqual(process.wait(PATIENCE), 0)

    def test_quit_while_the_person_holds_a_finger_and_an_ai_asks_something(self):
        process = self.service.start()
        self.service.until(bluetooth=True)
        asker = self.agent()
        asker("status")
        asker.socket.sendall(f'{{"cmd": "ask", "text": "Send it?", "seconds": 600, "who": "Claude", "token": "{asker.token}"}}\n'.encode())
        self.service.until(state="approval")
        self.service.person("finger", id=1, phase="down", x=5000, y=5000)
        self.agent(PERSON)("quit")
        self.assertEqual(process.wait(PATIENCE), 0)
        lines = self.service.radio()
        self.assertEqual((lines[-2], lines[-1]), (LIFTED, "gone"))

    def test_a_mistake_in_one_part_ends_all_of_it_in_order_and_stands_in_the_log(self):
        process = self.service.start()
        self.service.until(bluetooth=True)
        self.service.person("finger", id=1, phase="down", x=5000, y=5000)
        self.service.set("mistake")
        self.assertNotEqual(process.wait(PATIENCE), 0)
        lines = self.service.radio()
        self.assertEqual((lines[-2], lines[-1]), (LIFTED, "gone"))
        log = (self.service.home / "service.log").read_text("utf-8")
        self.assertRegex(log, r"RuntimeError in service_double\.py, line \d+")
        self.assertNotIn("already running", log + self.service.said())

    def test_whatever_windows_says_about_a_part_it_is_not_taken_for_a_second_copy(self):
        process = self.service.start()
        self.service.until(bluetooth=True)
        self.service.set("broken")
        self.assertNotEqual(process.wait(PATIENCE), 0)
        log = (self.service.home / "service.log").read_text("utf-8")
        self.assertRegex(log, r"OSError in service_double\.py, line \d+")
        self.assertNotIn("already running", log + self.service.said())

    def test_a_setting_counts_at_once(self):
        """The local API has changed the files and says so."""
        self.service.start()
        self.service.until(bluetooth=True)
        self.until(devices.active)  # noted a moment after the iPhone has connected
        for layout, key in ("de", "1c"), ("us", "1d"):  # the same place on both keyboards, and there Y and Z have changed places
            devices.change(devices.active()["id"], {"layout": layout})
            self.service.person("settings")
            n = len(self.service.radio())
            self.assertEqual(self.agent()("type", text="z")["skipped"], "")
            pressed = [line for line in self.service.radio()[n:] if line != "keys " + "00" * 8]
            self.assertEqual(pressed, [f"keys 0000{key}" + "00" * 5])

    def test_ending_the_mirroring_ends_only_the_receiver_and_it_comes_back(self):
        self.service.start()
        self.service.until(bluetooth=True)
        self.until(lambda: self.service.radio("receiver.txt"))
        self.service.person("disconnect")
        self.until(lambda: len(self.service.radio("receiver.txt")) == 2)
        self.assertTrue(self.service.receives())
        self.service.until(bluetooth=True, receiver="")

    def test_every_mirroring_is_noted(self):
        def past():
            return self.service.person("connections")["connections"]

        process = self.service.start()
        self.service.until(bluetooth=True)
        self.assertEqual(past(), [])
        self.service.shows("one")
        self.until(lambda: past() and past()[0]["device"])
        now, = past()
        self.assertEqual((now["name"], now["model_name"], now["device"], now["ended"]), ("one", "iPhone 14 Plus", devices.active()["id"], None))
        self.service.person("disconnect")
        self.until(lambda: past()[0]["ended"])
        self.until(lambda: len(self.service.radio("receiver.txt")) == 2)
        self.service.shows("other")
        self.until(lambda: len(past()) == 2)
        with self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
            self.agent()("connections")
        self.assertEqual([line["name"] for line in self.service.person("connections", forget=now["id"])["connections"]], ["other"])
        self.service.person("quit")
        self.assertEqual(process.wait(PATIENCE), 0)
        line, = store.load("connections.json")
        self.assertLess(time.time() - line["ended"], PATIENCE)
        self.service.start()
        self.service.until(version=__version__)
        self.assertEqual([(line["name"], bool(line["ended"])) for line in past()], [("other", True)])
        self.assertEqual(self.service.person("connections", forget=None)["connections"], [])

    def test_a_mirroring_that_nobody_uses_ends(self):
        """A minute lasts 0.6 s here."""
        self.service.start()
        self.service.until(bluetooth=True)
        self.service.shows("one")
        self.until(lambda: Frames().info()["state"] == "live")
        self.service.person("settings")
        time.sleep(4)
        self.assertEqual(len(self.service.radio("receiver.txt")), 1, "nobody has asked for it")
        store.save("settings.json", {"idle_end": 5})
        self.service.person("settings")
        for ai in (False, True) * 5:  # both count
            time.sleep(0.6)
            (self.agent() if ai else self.service.person)("touch", x=5000, y=5000)
            self.service.person("resume")
        self.assertEqual(len(self.service.radio("receiver.txt")), 1)
        self.until(lambda: len(self.service.radio("receiver.txt")) == 2)
        self.assertIn("nobody has used the iPhone for 5 min", self.service.said())
        self.assertEqual(len(self.service.person("connections")["connections"]), 1)

    def test_the_pin_types_itself(self):
        """Once the person has begun to connect. When it does not, is a matter of test_pin.py."""
        self.service.start()
        self.service.until(bluetooth=True)
        reader = Frames()
        self.addCleanup(reader.close)
        pin = reader.info()["pin"]
        self.service.shows("PIN")
        self.until(lambda: "left to the person" in self.service.said())
        for _ in range(2):
            self.service.person("expect")
        self.until(lambda: "PIN: typed" in self.service.said())
        self.assertEqual(self.digits(), pin)
        for shown, state in ("one", "live"), ("", "waiting"):
            self.service.shows(shown)
            self.until(lambda state=state: reader.info()["state"] == state)
            time.sleep(3 * airplay.BEAT)  # until the receiver tells whose picture it is
        self.service.person("expect")
        self.service.shows("PIN")
        self.until(lambda: self.digits() == pin * 2)
        self.assertNotIn(pin, self.service.said())
        with self.assertRaises(PhoneError):
            self.agent()("expect")

    def digits(self):
        """What stands in a field after all keys that the iPhone has got."""
        codes = [int(line.split()[1][4:6], 16) for line in self.service.radio() if line.startswith("keys")]
        return "".join(str((code - 0x1d) % 10) for code in codes if code)

    def test_ctrl_c_is_no_mistake(self):
        self.service.set("interrupt")
        process = self.service.start()
        self.assertEqual(process.wait(PATIENCE), 0)
        self.assertNotIn("Traceback", self.service.said())

    def uses(self):
        """Who gets the reports, one line for each change."""
        return self.service.radio("use.txt") or [""]

    def until(self, true):
        end = time.monotonic() + PATIENCE
        while not true():
            self.assertLess(time.monotonic(), end, self.service.radio()[-3:])
            time.sleep(0.02)


class Start(Case):
    """How the AI's side starts it. The program that it starts is the pretended one."""

    def setUp(self):
        super().setUp()
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.place = Path(place.name)
        package = self.place / "mirrorhand"
        package.mkdir()
        (package / "__init__.py").touch()  # else Python would prefer any other package of this name, such as the real one
        (package / "__main__.py").write_text(f"import runpy, sys\nsys.path[0] = {str(ROOT)!r}\ndel sys.modules['mirrorhand']\n"
                                             f"runpy.run_path({str(ROOT / 'tests' / 'service_double.py')!r}, run_name='__main__')\n", "utf-8")
        self.enterContext(mock.patch.object(service, "HERE", self.place))
        self.enterContext(mock.patch.object(service.subprocess, "Popen", self.popen))  # so that whatever start() starts is ended by close()
        self.enterContext(mock.patch.object(service, "PATIENCE", PATIENCE))

    def popen(self, *args, popen=subprocess.Popen, **options):
        process = popen(*args, **options)
        self.service.processes.append(process)
        return process

    def test_it_starts_and_connects_and_a_second_start_changes_nothing(self):
        self.assertTrue(service.start())
        self.assertEqual(self.service.until(bluetooth=True)["state"], "ready")
        self.assertTrue(service.start())
        self.assertEqual(self.service.processes[-1].wait(PATIENCE), 1)
        self.assertEqual((len(self.service.processes), self.service.radio()), (2, ["visible"]))

    def test_without_an_iphone_it_waits_a_moment_and_then_says_that_it_runs(self):
        self.service.set("one away")
        with mock.patch.object(service, "NEAR", 0.5):
            self.assertTrue(service.start())
        self.service.until(bluetooth=False, trouble="")

    def test_a_program_that_does_not_answer_is_given_up(self):
        """Also the way with the window: its program lies beside the package."""
        shutil.copy(Path(os.environ["SYSTEMROOT"], "System32", "where.exe"), self.place / "MirrorHand.exe")
        with mock.patch.object(service, "PATIENCE", 0.5):
            self.assertFalse(service.start())
        self.assertEqual(self.service.radio(), [])

    def test_without_a_console_it_writes_only_into_its_file(self):
        """In the background there is no sys.stderr, and a line for it would be a mistake of its own."""
        for console, places in (None, ["RotatingFileHandler"]), (sys.stderr, ["RotatingFileHandler", "StreamHandler"]):
            ran = mock.AsyncMock()
            with (mock.patch.object(service, "Service", return_value=mock.Mock(run=ran)), mock.patch("mirrorhand.bluetooth.full_speed"),
                  mock.patch.object(sys, "stderr", console), mock.patch.object(logging, "basicConfig") as begins):
                service.main()
            ran.assert_awaited_once()
            handlers = begins.call_args.kwargs["handlers"]
            handlers[0].close()
            self.assertEqual([type(h).__name__ for h in handlers], places)

    def test_a_program_that_windows_does_not_start_is_given_up(self):
        (self.place / "MirrorHand.exe").write_bytes(b"no program")
        begin = time.monotonic()
        self.assertFalse(service.start())
        self.assertLess(time.monotonic() - begin, PATIENCE, "nothing was started, so there is nothing to wait for")


if __name__ == "__main__":
    unittest.main()
