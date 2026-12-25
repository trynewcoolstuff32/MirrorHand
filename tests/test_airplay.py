# SPDX-License-Identifier: FSL-1.1-MIT
"""The receiver against real processes, real pipes and real shared memory. Only the iPhone is missing."""

import contextlib
import ctypes
import logging
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

from mirrorhand import airplay, frames, store
from mirrorhand.frames import LOST, NOBODY, NOW, SLOT_SIZE, SOON, Frames, Publisher
from mirrorhand.model import PhoneError

PYTHON = getattr(sys, "_base_executable", sys.executable)  # a venv would start the real Python as a child of a child


def caps(w, h, form="BGRx"):
    return f"video/x-raw, format=(string){form}, width=(int){w}, height=(int){h}, framerate=(fraction)60/1\0".encode()


def packet(kind, data):
    return struct.pack(">BBBBHI", 1, 0, 1, 0, kind, len(data)) + bytes(52) + data


def until(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def running(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


class Inside:
    """In place of the network: a group that nobody but this test hears, on a port of its own."""

    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.group = airplay.MDNS[0], self.socket.getsockname()[1]
        self.socket.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(self.group[0]) + socket.inet_aton("127.0.0.1"))

    def hears(self, seconds):
        """The next thing that somebody says, None if nobody does."""
        self.socket.settimeout(seconds)
        with contextlib.suppress(TimeoutError):
            return self.socket.recv(9000)


class Case(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        env = {"MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{uuid.uuid4().hex}", "MIRRORHAND_HOME": home.name}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.reader = Frames()
        self.addCleanup(self.reader.close)
        self.network = Inside()
        self.addCleanup(self.network.socket.close)
        self.enterContext(mock.patch.object(airplay, "MDNS", self.network.group))


class Start(Case):
    def test_pin(self):
        pins = {airplay.new_pin() for _ in range(3000)}
        self.assertTrue(all(len(p) == 4 and p.isdigit() and p[0] != "0" for p in pins))
        self.assertGreater(len(pins), 1500)

    def test_the_identity_stays_and_a_damaged_one_is_replaced(self):
        first = airplay.identity()
        self.assertRegex(first, r"^02(:[0-9a-f]{2}){5}$")
        self.assertEqual(airplay.identity(), first)
        store.save("receiver.json", {"id": "02:zz"})
        self.assertNotEqual(airplay.identity(), first)

    def test_the_ports_stay_until_another_program_takes_one(self):
        name = airplay.identity()
        first = airplay.ports()
        self.assertEqual(airplay.ports(), first)
        self.assertEqual(airplay.identity(), name)  # both are in the same file
        for kind, port in ((socket.SOCK_STREAM, first + 2), (socket.SOCK_DGRAM, first)):
            with self.subTest(kind=kind), socket.socket(socket.AF_INET, kind) as other:
                other.bind(("", port))
                self.assertNotIn(port, range(airplay.ports(), airplay.ports() + 3))
            store.save("receiver.json", {"port": first})

    def test_damaged_and_missing_ports(self):
        for known in ("7000", 80, 65_534, None, 1.5):
            with self.subTest(known):
                store.save("receiver.json", {"port": known})
                self.assertIn(airplay.ports(), range(20_000, 40_000))
        with mock.patch.object(airplay, "_free", return_value=False), self.assertRaisesRegex(OSError, "ports"):
            airplay.ports()

    def test_command(self):
        store.save("receiver.json", {"port": airplay.ports()})
        self.assertIn(str(airplay.ports()), airplay.command(Path("C:/x/uxplay.exe"), "1234", "P"))
        args = airplay.command(Path("C:/x/uxplay.exe"), "1234", "P", size="2560x1440", fps=30)
        for pair in (["-pin", "1234"], ["-s", "2560x1440@30"], ["-fps", "30"], ["-vsync", "no"], ["-vs", "fakesink"], ["-n", "MirrorHand"]):
            self.assertIn(pair, [args[i: i + 2] for i in range(len(args))])
        self.assertIn("//./pipe/P ", args[args.index("-vc") + 1])
        self.assertNotIn("-as", args)

    def test_command_without_the_fast_decoder_and_without_sound(self):
        args = airplay.command(Path("C:/x/uxplay.exe"), "1234", "P", fast=False, sound=False)
        self.assertNotIn("-vd", args)
        self.assertTrue(args[args.index("-vc") + 1].startswith("videoconvert ! "))
        self.assertEqual(args[-2:], ["-as", "0"])

    def test_uxplay_keeps_its_files_in_our_folder(self):
        with mock.patch.dict(os.environ, {"GST_PLUGIN_PATH_1_0": "C:/other", "GST_REGISTRY_1_0": "C:/other/list.bin", "GST_DEBUG": "3"}):
            env = airplay.environment(Path("C:/x/uxplay.exe"))
        self.assertEqual(env["HOME"], ".")  # Receiver starts it in our folder
        self.assertTrue(env["PATH"].startswith(str(Path("C:/x"))))
        self.assertEqual({name: value for name, value in env.items() if name.startswith("GST_")},
                         {"GST_REGISTRY_1_0": str(Path(os.environ["MIRRORHAND_HOME"], "gstreamer.bin")), "GST_DEBUG": "3"})

    def test_finding_uxplay(self):
        home = Path(os.environ["MIRRORHAND_HOME"])
        with mock.patch.dict(os.environ, {"MIRRORHAND_UXPLAY": str(home)}):
            with self.assertRaisesRegex(FileNotFoundError, "build.cmd"):
                airplay.find_uxplay()
            (home / "uxplay.exe").touch()
            self.assertEqual(airplay.find_uxplay(), home / "uxplay.exe")

    def test_the_installed_one_never_takes_a_receiver_from_msys2(self):
        """On a PC without MSYS2, every user may create its folder and put a program there, and MirrorHand of another user would start it."""
        home = Path(os.environ["MIRRORHAND_HOME"])
        for name in "msys2", "app/mirrorhand":
            (home / name).mkdir(parents=True)
        (home / "msys2/uxplay.exe").touch()
        with mock.patch.multiple(airplay, MSYS2=home / "msys2", __file__=str(home / "app/mirrorhand/airplay.py")), mock.patch.dict(os.environ):
            os.environ.pop("MIRRORHAND_UXPLAY", None)
            with self.assertRaisesRegex(FileNotFoundError, "Install MirrorHand again"):
                airplay.find_uxplay()
            (home / "app/start.cmd").touch()  # MirrorHand from its source, whose build.cmd needs MSYS2 anyway
            self.assertEqual(airplay.find_uxplay(), home / "msys2/uxplay.exe")

    def test_a_missing_decoder_check_means_no(self):
        self.assertFalse(airplay.has_fast_decoder(Path(os.environ["MIRRORHAND_HOME"]) / "uxplay.exe"))


class UserFolder(Case):
    def test_a_name_that_the_code_page_of_windows_does_not_know(self):
        """UxPlay opens its files with the old functions of C, which make «????» of such a name. Then the iPhone would need the PIN after every start."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            home = Path(folder, "Иван 山田")
            home.mkdir()
            opens = ("import ctypes; c = ctypes.CDLL('ucrtbase'); c.getenv.restype = ctypes.c_char_p; c.fopen.restype = ctypes.c_void_p; "
                     "c.fclose(ctypes.c_void_p(c.fopen(c.getenv(b'HOME') + b'/.uxplay.pem', b'w')))")
            with mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(home)}):
                r = airplay.Receiver(make_command=lambda pipe: ([PYTHON, "-c", opens], airplay.environment(Path(PYTHON))))
                self.addCleanup(r.publisher.close)
                r.start()
                try:
                    self.assertTrue(until((home / ".uxplay.pem").exists, 30))
                finally:
                    r.stop()
                    r.process.wait(10)  # it runs in the folder, which can only be deleted afterwards


class Copying(Case):
    """Everything a pipe can deliver, from a real pipe."""

    def copy(self, data, pause=()):
        name = f"MirrorHandTest{uuid.uuid4().hex}"
        pipe, publisher = airplay.Pipe(name), Publisher()
        self.addCleanup(publisher.close)
        self.addCleanup(pipe.close)

        def write():
            with open(rf"\\.\pipe\{name}", "wb", buffering=0) as f:
                begin = 0
                for cut in [*pause, len(data)]:
                    f.write(data[begin:cut])
                    begin = cut
                    time.sleep(0.02)

        t = threading.Thread(target=write)
        t.start()
        self.assertTrue(pipe.connect())
        try:
            return airplay.copy_pictures(pipe, publisher, threading.Lock())
        finally:
            t.join()

    def picture(self, w, h, seed=0):
        return np.random.default_rng(seed).integers(0, 256, (h, w, 4), np.uint8)

    def test_pictures_and_packets_in_between(self):
        a, b = self.picture(40, 80), self.picture(40, 80, 1)
        data = packet(10318, b"x" * 135) + packet(2, caps(40, 80)) + packet(1, a.tobytes()) + packet(17998, b"y" * 70000) + packet(1, b.tobytes())
        self.assertEqual(self.copy(data), 2)
        self.assertTrue(np.array_equal(self.reader.read().pixels, b))

    def test_the_picture_arrives_in_pieces(self):
        a = self.picture(300, 600)
        data = packet(2, caps(300, 600)) + packet(1, a.tobytes())
        self.assertEqual(self.copy(data, pause=(3, 61, 70, 400, 5000, 300_000)), 1)
        self.assertTrue(np.array_equal(self.reader.read().pixels, a))

    def test_turning_the_iphone_changes_the_size(self):
        a, b = self.picture(40, 80), self.picture(80, 40)
        self.copy(packet(2, caps(40, 80)) + packet(1, a.tobytes()) + packet(2, caps(80, 40)) + packet(1, b.tobytes()))
        f = self.reader.read()
        self.assertEqual(f.pixels.shape, (40, 80, 4))
        self.assertTrue(np.array_equal(f.pixels, b))

    def test_rows_with_padding(self):
        wide = self.picture(48, 80)
        self.copy(packet(2, caps(40, 80)) + packet(1, wide.tobytes()))
        self.assertTrue(np.array_equal(self.reader.read().pixels, wide[:, :40]))

    def test_no_picture_from_nonsense(self):
        for name, data in (
            ("picture before its description", packet(1, bytes(400))),
            ("wrong length", packet(2, caps(40, 80)) + packet(1, bytes(12_345))),
            ("empty", packet(2, caps(40, 80)) + packet(1, b"")),
            ("too large", packet(2, caps(4000, 3000)) + packet(1, bytes(4000 * 3000 * 4))),
            ("cut off", packet(2, caps(40, 80)) + packet(1, bytes(40 * 80 * 4))[:-1]),
            ("description cut off", packet(2, caps(40, 80))[:80]),
            ("half a header", b"\1\0\1"),
        ):
            with self.subTest(name):
                self.assertEqual(self.copy(data), 0)
                self.assertRaises(PhoneError, self.reader.read)
        self.assertGreater(4000 * 3000 * 4, SLOT_SIZE)

    def test_an_unknown_format_is_an_error(self):
        for wrong in (caps(40, 80, "NV12"), b"video/x-raw, format=(string)BGRx\0"):
            with self.assertRaisesRegex(ValueError, "unexpected picture format"):
                self.copy(packet(2, wrong))


# Behaves like UxPlay: prints lines, opens the pipe, writes pictures. Ends on request.
DOUBLE = r"""
import struct, sys, time
pipe, mode = sys.argv[1:3]
def packet(kind, data): return struct.pack(">BBBBHI", 1, 0, 1, 0, kind, len(data)) + bytes(52) + data
print("connection request from Zoe's iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01", flush=True)
with open(rf"\\.\pipe\{pipe}", "wb", buffering=0) as f:
    f.write(packet(2, b"video/x-raw, format=(string)BGRx, width=(int)20, height=(int)40\0"))
    for i in range(1, 6): f.write(packet(1, bytes([i]) * 3200)); time.sleep(.01)
    if mode == "once": sys.exit(3)
    if mode == "odd": f.write(packet(2, b"video/x-raw, format=(string)GRAY8\0"))
    time.sleep(60)
"""


class Running(Case):
    def receiver(self, mode="stay", make=None):
        r = airplay.Receiver(make_command=make or (lambda pipe: ([PYTHON, "-c", DOUBLE, pipe, mode], dict(os.environ))))
        self.addCleanup(r.publisher.close)
        self.addCleanup(r.stop)
        r.start()
        return r

    def test_from_start_to_picture(self):
        r = self.receiver()
        self.assertTrue(until(lambda: self.reader.count() == 5))
        info = self.reader.info()
        self.assertEqual((info["state"], info["name"], info["model"], info["pin"]), ("live", "Zoe's iPhone", "iPhone14,8", r.pin))
        self.assertEqual(self.reader.read().pixels.max(), 5)

    def test_stop_ends_the_receiver(self):
        r = self.receiver()
        self.assertTrue(until(lambda: self.reader.count() == 5))
        r.stop()
        self.assertFalse(running(r.process.pid))
        self.assertTrue(until(lambda: not [t for t in threading.enumerate() if t.name in ("airplay_run", "airplay_listen") and t.is_alive()]))

    def test_stop_while_the_command_is_still_being_made(self):
        """Asking for the fast decoder takes seconds on a busy PC. Nothing may start after that."""
        asked, go = threading.Event(), threading.Event()

        def make(pipe):
            asked.set()
            go.wait(20)
            return [PYTHON, "-c", DOUBLE, pipe, "stay"], dict(os.environ)

        r = self.receiver(make=make)
        self.assertTrue(asked.wait(20))
        r.stop()
        go.set()
        self.assertTrue(until(lambda: not [t for t in threading.enumerate() if t.name == "airplay_run" and t.is_alive()]))
        self.assertIsNone(r.process)

    def test_what_windows_does_not_tie_is_ended(self):
        p = self.program("import time; print(1, flush=True); time.sleep(60)")
        with mock.patch.object(airplay, "_k", mock.Mock(wraps=airplay._k, AssignProcessToJobObject=lambda *_: 0)), self.assertRaises(OSError):
            airplay.tie(p)
        self.assertTrue(until(lambda: p.poll() is not None))

    def program(self, code):
        """A program like UxPlay in an invisible console of its own. Ctrl+C counts in it only after it has said so."""
        airplay._k.SetConsoleCtrlHandler(None, False)
        p = subprocess.Popen([PYTHON, "-c", code], stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait, 10)
        self.addCleanup(p.kill)
        p.stdout.readline()
        return p

    def test_the_receiver_may_say_goodbye(self):
        p = self.program("import sys, time\ntry:\n print(1, flush=True); time.sleep(60)\nexcept KeyboardInterrupt: sys.exit(7)")
        airplay.end(p)
        self.assertEqual(p.returncode, 7)
        airplay.end(p)  # it has ended already

    def test_a_receiver_that_does_not_listen_is_ended_anyway(self):
        p = self.program("import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); print(1, flush=True); time.sleep(60)")
        began = time.monotonic()
        airplay.end(p, patience=.5)
        self.assertFalse(running(p.pid))
        self.assertLess(time.monotonic() - began, 5)

    def test_a_receiver_that_windows_cannot_end(self):
        """That must not end the service, which calls hang_up() and stop()."""
        deaf = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); print('cannot listen', flush=True); time.sleep(60)"
        r = self.receiver(make=lambda pipe: ([PYTHON, "-c", deaf], dict(os.environ)))
        with self.assertLogs("airplay", logging.WARNING) as logs:
            self.assertTrue(until(lambda: logs.output))  # from now on it ignores Ctrl+C
        first = r.process
        for wrong in {}, {"side_effect": PermissionError(13, "denied")}:
            late = subprocess.TimeoutExpired("uxplay", 10)
            with self.subTest(wrong), mock.patch.object(first, "terminate", **wrong), mock.patch.object(first, "wait", side_effect=late), \
                    self.assertLogs("airplay", logging.ERROR) as logs:
                r.hang_up()
            self.assertIn(f"process {first.pid}, does not end", logs.output[0])
            self.assertTrue(running(first.pid))
        with self.assertNoLogs("airplay", logging.ERROR):
            r.hang_up()
            self.assertFalse(running(first.pid))
            self.assertTrue(until(lambda: r.process is not first))
        second = r.process
        with mock.patch.object(second, "terminate"), mock.patch.object(second, "wait", side_effect=late), \
                mock.patch.object(airplay, "_CTRL_C", ""), mock.patch.object(airplay, "GOODBYE", .1), self.assertLogs("airplay", logging.ERROR):
            r.stop()

    def test_it_starts_again_when_the_receiver_ends(self):
        with self.assertLogs("airplay", logging.WARNING) as logs:
            r = self.receiver("once")
            self.assertTrue(until(lambda: self.reader.count() >= 5))
            first = r.process.pid
            self.assertTrue(until(lambda: r.process.pid != first and self.reader.info()["count"] >= 10))
        self.assertIn("ended with code 3", logs.output[0])

    def test_nobody_waits_for_the_pin_of_a_receiver_that_has_ended(self):
        lines = 'print("Accepted IPv4 client on socket 8, port 1\\n*** CLIENT MUST NOW ENTER PIN = 1", flush=True)'
        r, made = self.with_options(lines)
        asked = []
        r.on_pin = lambda: asked.append(r.asks_pin)
        with self.assertLogs("airplay", logging.WARNING):
            r.start()
            self.assertTrue(until(lambda: made and r.process and r.process.poll() is not None and asked and not r.asks_pin))
        self.assertTrue(asked[0])

    def test_a_missing_program_is_reported_and_tried_again(self):
        tries = []

        def make(pipe):
            tries.append(pipe)
            return [r"C:\does\not\exist.exe"], {}

        with self.assertLogs("airplay", logging.ERROR) as logs, mock.patch.object(airplay.time, "monotonic", return_value=0):
            r = self.receiver(make=make)
            end = time.perf_counter() + 6
            while len(tries) < 2 and time.perf_counter() < end:
                time.sleep(0.02)
            self.assertGreaterEqual(len(tries), 2)
            self.assertIsNone(r.process)
        self.assertIn("does not start", logs.output[0])

    def test_nobody_looks_for_it_before_it_runs(self):
        """At the first start it needs minutes. In the list of the iPhone it is missing until then, so the window must not say that it waits."""
        ready = threading.Event()
        self.addCleanup(ready.set)

        def make(pipe):
            ready.wait(60)
            return [PYTHON, "-c", "import time; time.sleep(60)"], dict(os.environ)

        r = airplay.Receiver(make_command=make)
        self.addCleanup(r.publisher.close)
        self.addCleanup(r.stop)
        r.start()
        time.sleep(3 * airplay.BEAT)
        self.assertEqual(self.reader.info()["state"], "off")
        self.assertIn("getting ready", r.problem)
        ready.set()
        self.assertTrue(until(lambda: self.reader.info()["state"] == "waiting"))
        self.assertEqual((self.reader.info()["pin"], r.problem), (r.pin, ""))
        time.sleep(3 * airplay.BEAT)
        self.assertEqual(self.reader.info()["state"], "waiting")

    def with_options(self, *command, **options):
        """A receiver that notes the options with which it was started each time."""
        made = []

        def make(pipe):
            made.append(r.options)
            return [PYTHON, "-c", *(pipe if a is None else a for a in command)], dict(os.environ)

        r = airplay.Receiver(make_command=make, **options)
        self.addCleanup(r.publisher.close)
        self.addCleanup(r.stop)
        return r, made

    def test_other_options_wait_until_the_iphone_stops_mirroring(self):
        r, made = self.with_options(DOUBLE, None, "stay", size="a")
        r.change(size="b")
        r.start()
        self.assertTrue(until(lambda: self.reader.count() == 5))
        first = r.process
        r.change(size="c")
        self.assertIsNone(first.poll())
        with self.assertLogs("airplay", logging.WARNING):
            r.heard("raop_rtp_mirror stopping")
            self.assertTrue(until(lambda: r.process is not first))
        self.assertEqual((made, r.stale), ([{"size": "b"}, {"size": "c"}], False))

    def test_other_options_count_at_once_while_nothing_is_mirrored(self):
        r, made = self.with_options("import time; time.sleep(60)", size="a")
        r.start()
        self.assertTrue(until(lambda: r.process))
        first = r.process
        r.change(size="a")
        self.assertIsNone(first.poll())
        with self.assertLogs("airplay", logging.WARNING):
            r.change(size="b")
            self.assertTrue(until(lambda: r.process is not first))
        self.assertEqual(made, [{"size": "a"}, {"size": "b"}])

    def test_in_another_network_it_announces_itself_again(self):
        """Otherwise the iPhone would not find this PC any more after a change of the Wi-Fi."""
        network = ["10.0.0.5"]
        with mock.patch.object(airplay, "way_out", lambda: network[0]), mock.patch.object(airplay, "LOOK", 0):
            r, _ = self.with_options("import time; time.sleep(60)")
            r.start()
            self.assertTrue(until(lambda: r.process))
            first = r.process
            network[0] = None  # without any network a start would help nobody
            time.sleep(3 * airplay.BEAT)
            r.publisher.tell(state=airplay.LIVE)
            network[0] = "10.0.0.9"
            time.sleep(3 * airplay.BEAT)
            self.assertIsNone(first.poll())
            with self.assertLogs("airplay", logging.INFO) as logs:
                r.publisher.tell(state=airplay.WAITING)
                self.assertTrue(until(lambda: r.process is not first))
            second = r.process
            time.sleep(3 * airplay.BEAT)
            self.assertIsNone(second.poll())
        self.assertNotIn("10.0", " ".join(logs.output))

    def test_after_standby_or_without_a_network_it_announces_itself_again(self):
        """In the same network as before: the iPhones have forgotten this PC meanwhile, but its address is still the old one."""
        network = ["10.0.0.5"]
        with mock.patch.object(airplay, "way_out", lambda: network[0]), mock.patch.object(airplay, "LOOK", 0):
            r, _ = self.with_options("import time; time.sleep(60)")
            r.start()
            self.assertTrue(until(lambda: r.process))
            for case in "network", "standby":
                with self.subTest(case), self.assertLogs("airplay", logging.INFO):
                    first = r.process
                    if case == "network":
                        network[0] = None
                        time.sleep(3 * airplay.BEAT)
                        self.assertIsNone(first.poll())
                        network[0] = "10.0.0.5"
                    with mock.patch.object(airplay, "SLEPT", 0) if case == "standby" else contextlib.nullcontext():
                        self.assertTrue(until(lambda first=first: r.process is not first))

    def test_a_network_that_was_away_during_a_mirroring(self):
        """It is the same one again before the mirroring ends, but the iPhones have forgotten this PC."""
        network = ["10.0.0.5"]
        with mock.patch.object(airplay, "way_out", lambda: network[0]), mock.patch.object(airplay, "LOOK", 0):
            r, made = self.with_options("import time; time.sleep(60)")
            r.start()
            self.assertTrue(until(lambda: r.process))
            first = r.process
            r.publisher.tell(state=airplay.LIVE)
            for network[0] in None, "10.0.0.5":  # noqa: B007
                time.sleep(3 * airplay.BEAT)
            self.assertIsNone(first.poll())
            with self.assertLogs("airplay", logging.INFO):
                r.publisher.tell(state=airplay.WAITING)
                self.assertTrue(until(lambda: r.process is not first))
            time.sleep(4 * airplay.BEAT)
            self.assertEqual(len(made), 2)

    def test_a_receiver_that_has_started_after_the_network_changed_is_left_alone(self):
        network = ["10.0.0.5"]
        with mock.patch.object(airplay, "way_out", lambda: network[0]), mock.patch.object(airplay, "LOOK", 0):
            r, made = self.with_options("import time; time.sleep(60)")
            r.start()
            self.assertTrue(until(lambda: r.process))
            first = r.process
            r.publisher.tell(state=airplay.LIVE)
            network[0] = "10.0.0.9"
            time.sleep(3 * airplay.BEAT)
            with self.assertLogs("airplay", logging.INFO):
                first.kill()
                self.assertTrue(until(lambda: r.process is not first))
                time.sleep(4 * airplay.BEAT)
            self.assertEqual((len(made), r.process.poll()), (2, None))

    def announcing(self, state=airplay.WAITING, process=True):
        """A receiver whose network is this PC alone, after two announcements would have been due."""
        self.enterContext(mock.patch.object(airplay, "way_out", lambda: "127.0.0.1"))
        self.enterContext(mock.patch.object(airplay, "ANNOUNCE", .2))
        r = airplay.Receiver(make_command=None)
        beat = threading.Thread(target=r._beat, daemon=True)
        for ends in r.publisher.close, beat.join, r.stopping.set:  # the last one first
            self.addCleanup(ends)
        r.publisher.tell(state=state)
        r.process = process and mock.Mock()
        beat.start()
        return r

    def test_it_is_announced_again_and_again(self):
        """An iPhone forgets the address of this PC after 120 s, and in a Wi-Fi an announcement can get lost."""
        self.announcing()
        for _ in range(2):
            self.assertEqual([self.network.hears(5), self.network.hears(5)], [
                b"\0\0" b"\0\0" b"\0\1" b"\0\0" b"\0\0" b"\0\0" + name + b"\x04_tcp" b"\x05local" b"\0" b"\0\x0c" b"\0\1"
                for name in (b"\x08_airplay", b"\x05_raop")])

    def test_nobody_is_told_while_an_iphone_is_mirrored(self):
        r = self.announcing(airplay.LIVE)
        self.assertIsNone(self.network.hears(4 * airplay.BEAT))
        with mock.patch.object(airplay, "ANNOUNCE", 60):
            r.publisher.tell(state=airplay.WAITING)  # the next iPhone finds this PC at once
            self.assertTrue(self.network.hears(5) and self.network.hears(5))
            self.assertIsNone(self.network.hears(4 * airplay.BEAT))

    def test_nobody_is_told_about_a_receiver_that_does_not_run(self):
        self.announcing(process=False)
        self.assertIsNone(self.network.hears(4 * airplay.BEAT))

    def test_the_question_stays_inside_this_pc(self):
        """Only the answer of UxPlay goes to everybody."""
        reach = []

        class Socket(socket.socket):
            def sendto(self, *args):
                reach.append((self.getsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL), args[-1]))
                return super().sendto(*args)

        with mock.patch.object(airplay.socket, "socket", Socket):
            airplay.announce("127.0.0.1")
        self.assertEqual(reach, [(0, self.network.group)] * 2)

    def test_a_network_that_has_just_gone(self):
        airplay.announce("192.0.2.1")  # not an address of this PC
        self.assertIsNone(self.network.hears(.1))

    def test_whose_picture_is_there(self):
        """Anyone in the network can ask to connect. Only who gets in counts."""
        told, zoe, ben = [], ("00:15:5D:00:00:01", "Zoe's iPhone", "iPhone14,8"), ("another-id", "Ben", "iPhone17,3")
        r, _ = self.with_options("import time; time.sleep(60)")
        r.on_change = lambda: told.append(r.shown)
        r.start()

        def asks(id, name, model):
            r.heard(f"connection request from {name}  ({model}) with deviceID = {id}")

        def nothing_new():
            n = len(told)
            time.sleep(3 * airplay.BEAT)
            self.assertEqual(len(told), n)

        asks(*zoe)
        nothing_new()
        for state in airplay.LIVE, airplay.LOST, airplay.ASLEEP, airplay.LIVE:
            r.publisher.tell(state=state)
            self.assertTrue(until(lambda: told))
            nothing_new()
        asks(*ben)
        self.assertTrue(until(lambda: len(told) == 2))
        r.publisher.tell(state=airplay.LIVE)
        self.assertTrue(until(lambda: len(told) == 3))
        asks("(no DeviceID)", *ben[1:])
        r.publisher.tell(state=airplay.LIVE)
        self.assertTrue(until(lambda: len(told) == 4))
        nothing_new()
        self.assertEqual(told, [zoe, None, ben, None])

    def mirrored(self):
        """A receiver, what it tells about the iPhone in the picture, and the two things that UxPlay does: a line when an iPhone asks, and a pipe."""
        told = []
        r, _ = self.with_options("import time; time.sleep(60)")
        r.on_change = lambda: told.append((r.shown and r.shown[1], r.began))
        r.start()

        def asks(name):
            r.heard(f"connection request from {name}  (iPhone14,8) with deviceID = id-of-{name}")

        def pipeline():
            files = []

            def opens():
                with contextlib.suppress(OSError):  # not there yet
                    files.append(open(rf"\\.\pipe\{r.pipe_name}", "wb", buffering=0))  # noqa: SIM115
                return files

            self.assertTrue(until(opens))
            self.addCleanup(files[0].close)
            files[0].write(packet(2, caps(20, 40)))
            return files[0]

        return r, told, asks, pipeline

    def test_the_last_picture_of_one_iphone_is_not_from_the_next_one(self):
        """Else that one would get the touches although nobody has let it in."""
        r, told, asks, pipeline = self.mirrored()
        picture = packet(1, bytes(3200))
        with mock.patch.object(frames, "LATE", 1.0):
            old = pipeline()
            asks("Anna")
            old.write(picture)
            self.assertTrue(until(lambda: told))
            r.heard("raop_rtp_mirror->running is no longer true")
            asks("Ben")
            old.write(picture)
            self.assertTrue(until(lambda: self.reader.info()["count"] == 2))
            old.close()
            time.sleep(1 + 3 * airplay.BEAT)
            self.assertEqual((self.reader.info()["state"], [name for name, _ in told]), ("connecting", ["Anna", None]))
        pipeline().write(picture)
        self.assertTrue(until(lambda: len(told) == 3))
        self.assertEqual(told[-1][0], "Ben")

    def test_the_next_one_through_the_same_pipe(self):
        """Its only picture comes so early that it could be from the one before."""
        r, told, asks, pipeline = self.mirrored()
        with mock.patch.object(frames, "LATE", 1.0):
            pipe = pipeline()
            for name in "Anna", "Ben":
                asks(name)
                pipe.write(packet(1, bytes(3200)))
                self.assertTrue(until(lambda name=name: told and told[-1][0] == name, 5))
                if name == "Anna":
                    r.heard("raop_rtp_mirror->running is no longer true")

    def test_when_the_picture_began(self):
        r, told, asks, _ = self.mirrored()
        self.assertEqual(r.began, 0.0)
        before = time.time()
        asks("Zoe")
        r.publisher.tell(state=airplay.LIVE)
        self.assertTrue(until(lambda: told))
        first = r.began
        self.assertTrue(before <= first <= time.time())
        for state in airplay.LOST, airplay.ASLEEP, airplay.LIVE:
            r.publisher.tell(state=state)
            time.sleep(2 * airplay.BEAT)
        self.assertEqual(told, [("Zoe", first)])
        with r.publisher.lock:  # between two beats
            r.heard("raop_rtp_mirror->running is no longer true")
            asks("Zoe")
            r.publisher.tell(state=airplay.LIVE)
        self.assertTrue(until(lambda: len(told) == 2))
        self.assertGreater(r.began, first)
        self.assertEqual(told[1], ("Zoe", r.began))
        r.heard("raop_rtp_mirror->running is no longer true")
        self.assertTrue(until(lambda: len(told) == 3))
        r.heard("connection request from Zoe  (iPhone14,8) with deviceID = (no DeviceID)")
        r.publisher.tell(state=airplay.LIVE)
        time.sleep(3 * airplay.BEAT)
        self.assertEqual((told[2:], r.began), ([(None, 0.0)], 0.0))

    def test_a_picture_that_begins_while_the_next_one_is_asking(self):
        """The state and the sender change together, or the picture of Ben would count as one of Anna."""
        r, told, asks, _ = self.mirrored()
        asks("Anna")
        r.publisher.tell(state=airplay.LIVE)
        self.assertTrue(until(lambda: told))
        real = r.publisher.tell

        def tell(**values):
            real(**values)
            threading.Thread(target=real, kwargs={"state": airplay.LIVE}).start()
            time.sleep(3 * airplay.BEAT)

        with mock.patch.object(r.publisher, "tell", tell):
            asks("Ben")
        self.assertTrue(until(lambda: told[-1][0] == "Ben"))
        self.assertEqual([name for name, _ in told if name], ["Anna", "Ben"])

    def test_the_way_out(self):
        self.assertRegex(airplay.way_out() or "0.0.0.0", r"^\d+(\.\d+){3}$")

        def nowhere(*_):
            raise OSError(10051, "no network")

        with mock.patch.object(airplay.socket.socket, "connect", nowhere):
            self.assertIsNone(airplay.way_out())

    def test_an_unknown_format_is_logged_and_the_rest_goes_on(self):
        with self.assertLogs("airplay", logging.ERROR) as logs:
            self.receiver("odd")
            self.assertTrue(until(lambda: logs.output))
        self.assertIn("unexpected picture format", logs.output[0])
        self.assertEqual(self.reader.info()["state"], "live")

    def test_windows_ends_the_receiver_when_this_program_is_killed(self):
        code = ("import subprocess, sys, time; sys.path.insert(0, sys.argv[1]); from mirrorhand import airplay\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); airplay.tie(p); print(p.pid, flush=True); time.sleep(60)")
        p = subprocess.Popen([PYTHON, "-c", code, str(ROOT)], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
        self.addCleanup(p.stdout.close)
        child = int(p.stdout.readline())
        self.assertTrue(running(child))
        p.kill()
        p.wait()
        self.assertTrue(until(lambda: not running(child)))


class Heard(Case):
    def setUp(self):
        super().setUp()
        self.r = airplay.Receiver(make_command=None)
        self.addCleanup(self.r.publisher.close)
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40)

    def state(self):
        return self.reader.info()["state"]

    def test_silence_counts_as_interrupted_until_the_next_picture(self):
        self.r.heard("  1 seconds since last client feedback request (expected every two seconds); client may be offline")
        self.assertEqual(self.state(), "live")
        with self.assertLogs("airplay", logging.WARNING):
            self.r.heard("  6 seconds since last client feedback request (expected every two seconds); client may be offline")
        self.assertEqual(self.state(), "lost")
        self.r.heard("  7 seconds since last client feedback request (expected every two seconds); client may be offline")
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40)
        self.assertEqual(self.state(), "live")

    def test_an_iphone_that_has_chosen_us_is_connecting(self):
        choose = "connection request from Zoe's iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01"
        self.r.heard("raop_rtp_mirror stopping")
        self.r.heard(choose)
        self.assertEqual((self.state(), self.reader.count()), ("connecting", 0))  # the old picture is not the present
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40)
        self.assertEqual((self.state(), self.reader.count()), ("live", 2))

    def test_an_iphone_that_changes_its_mind(self):
        self.addCleanup(self.r.stopping.set)
        began = time.monotonic()
        self.r.heard("connection request from an iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01")
        with mock.patch.multiple(airplay, PATIENCE=.1, BEAT=.02):
            threading.Thread(target=self.r._beat, daemon=True).start()
            self.assertEqual(self.state(), "connecting")
            self.assertTrue(self.reader._header())
            end = time.monotonic() + 5
            while self.state() != "waiting" and time.monotonic() < end:
                time.sleep(.01)
        self.assertEqual(self.state(), "waiting")
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40, since=began)  # it only took long. No mirroring has ended, so this picture is not a late one
        self.assertEqual(self.state(), "live")

    def test_the_end_of_mirroring(self):
        self.r.publisher.tell(state=LOST)
        self.r.heard("raop_rtp_mirror->running is no longer true")
        self.assertEqual(self.state(), "waiting")

    def test_a_connection_that_breaks_off_while_the_pc_sleeps(self):
        """On 25 December 2026 it still said «live» minutes after the last picture: UxPlay then says nothing but this, and no silence before it."""
        for line in "raop_rtp_mirror error  in header recv: 10054", "*** ERROR lost connection with client (network problem?)":
            self.r.heard(line)
        self.assertEqual(self.state(), "waiting")

    def test_a_locked_iphone_is_asleep_until_somebody_unlocks_it(self):
        self.r.heard("video paused by client")
        self.assertEqual((self.state(), self.reader.count()), ("asleep", 0))
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40)  # it was still on its way
        self.assertEqual((self.state(), self.reader.count()), ("asleep", 0))
        self.r.heard("video resumed by client")
        self.assertEqual((self.state(), self.reader.count()), ("live", 2))

    def test_an_iphone_that_leaves_while_it_is_locked(self):
        self.r.heard("video paused by client")
        self.r.heard("raop_rtp_mirror stopping")
        self.assertEqual(self.state(), "waiting")
        self.r.heard("connection request from Zoe's iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01")
        self.r.publisher.begin()
        self.r.publisher.publish(10, 10, 40)
        self.assertEqual(self.state(), "live")

    ASKS = '*** CLIENT MUST NOW ENTER PIN = "4071" AS AIRPLAY PASSWORD'

    def test_an_iphone_asks_for_the_pin(self):
        """Until it has an answer, gets in or hangs up."""
        told = []
        self.r.on_pin = lambda: told.append(self.r.asks_pin)
        for end in ("client requested pair-setup-pin, datalen = 85", "pair-pin-setup success", "Connection closed on socket 8",
                    "connection request from Zoe's iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01"):
            with self.subTest(end), self.assertLogs("airplay", logging.INFO) as logs:
                for line in "Accepted IPv4 client on socket 8, port 30501", "client sent PAIR-PIN-START request", self.ASKS:
                    self.assertIsNone(self.r.asks_pin)
                    self.r.heard(line)
                self.assertAlmostEqual(self.r.asks_pin, time.monotonic(), delta=5)
                self.r.heard("Remote: 192.0.2.7")
                self.assertTrue(self.r.asks_pin)
                self.r.heard(end)
                self.assertIsNone(self.r.asks_pin)
                self.assertNotIn("4071", " ".join(logs.output))
        self.assertTrue(len(told) == 4 and all(told))

    def test_the_window_hears_whether_an_iphone_wants_the_pin(self):
        """It asks before it connects, so until one has been let in the window has to show the PIN without being asked."""

        def wants():
            return self.reader._header().wants_pin

        register = store.home() / ".uxplay.register"
        self.r.heard("raop_rtp_mirror stopping")
        self.assertEqual(wants(), SOON)
        for line in "Accepted IPv4 client on socket 8, port 30501", self.ASKS:
            self.r.heard(line)
        self.assertEqual(wants(), NOW)
        register.write_text("a key, an id, a name\n")
        self.r.heard("connection request from Zoe's iPhone  (iPhone14,8) with deviceID = 00:15:5D:00:00:01")
        self.assertEqual(wants(), NOBODY)
        self.r.heard(self.ASKS)
        self.assertEqual(wants(), NOW)
        self.r.heard("Connection closed on socket 8")
        self.assertEqual(wants(), NOBODY)
        register.write_text("")
        self.r.heard("raop_rtp_mirror stopping")
        self.assertEqual(wants(), SOON)

    def test_an_iphone_with_two_connections_asks_for_the_pin(self):
        for line in "Accepted IPv4 client on socket 8, port 30501", "Accepted IPv6 client on socket 12, port 30501", self.ASKS, "Connection closed on socket 8":
            self.r.heard(line)
        self.assertTrue(self.r.asks_pin)
        self.r.heard("Connection closed on socket 12")
        self.assertIsNone(self.r.asks_pin)

    def test_warnings_are_logged_without_addresses(self):
        with self.assertLogs("airplay", logging.WARNING) as logs:
            self.r.heard("socket error: 192.0.2.7 and 00:15:5D:00:00:01 and 2001:db8:1:2:3:4:5:6")
        self.assertNotRegex(logs.output[0], r"192|00:11|db8")

    def test_ordinary_lines_are_not_logged(self):
        with self.assertNoLogs("airplay"):
            self.r.heard("Accepted IPv4 client on socket 2340, port 11505")


class RealGStreamer(Case):
    """The pipeline for UxPlay with test pictures instead of an iPhone. Needs the build of UxPlay."""
    known = None  # what GStreamer has found out about its parts. The first look at all of them takes up to a minute

    def pictures(self, fast):
        try:
            exe = airplay.find_uxplay()
        except FileNotFoundError as e:
            self.skipTest(str(e))
        parts = store.home() / "gstreamer.bin"
        if self.known:
            parts.parent.mkdir(parents=True, exist_ok=True)
            parts.write_bytes(self.known)
        else:  # on battery, making this list has taken 73 s, longer than has_fast_decoder() waits
            subprocess.run([exe.with_name("gst-inspect-1.0.exe"), "--exists", "fakesink"], env=airplay.environment(exe), stdin=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        if not airplay.has_fast_decoder(exe) and fast:
            self.skipTest("no graphics card with a decoder")
        type(self).known = parts.read_bytes()

        def make(pipe):
            args = airplay.command(exe, "1234", pipe, fast=fast)
            source = "videotestsrc is-live=true pattern=red ! video/x-raw,format=NV12,width=500,height=1080,framerate=60/1"
            line = f"{source} {'! d3d11upload ' if fast else ''}! {args[args.index('-vc') + 1]} ! videoscale ! fakesink name=fakesink_h264 sync=false"
            return [str(exe.with_name("gst-launch-1.0.exe")), "-q", *line.split()], airplay.environment(exe)

        r = airplay.Receiver(make_command=make)
        self.addCleanup(r.publisher.close)
        self.addCleanup(r.stop)
        r.start()
        self.assertTrue(until(lambda: self.reader.count() > 30, 30))
        f = self.reader.read()
        self.assertEqual(f.pixels.shape, (1080, 500, 4))
        b, g, red = f.pixels[540, 250, :3]
        self.assertTrue(red > 200 > 60 > max(b, g), (red, g, b))

    def test_fast(self):
        self.pictures(True)

    def test_without_the_fast_decoder(self):
        self.pictures(False)


if __name__ == "__main__":
    unittest.main()
