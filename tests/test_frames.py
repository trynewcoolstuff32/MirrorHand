# SPDX-License-Identifier: FSL-1.1-MIT
import ctypes
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

from mirrorhand import frames
from mirrorhand.frames import ASLEEP, CONNECTING, LIVE, LOST, WAITING, Frames, Publisher
from mirrorhand.model import PhoneError


def put(writer, picture, **more):
    """Write a height x width x 4 picture as the receiver does it."""
    data = np.ascontiguousarray(picture)
    ctypes.memmove(writer.begin(), data.ctypes.data, data.nbytes)
    return writer.publish(picture.shape[1], picture.shape[0], picture.shape[1] * 4, **more)


def plain(value, w=40, h=60):
    return np.full((h, w, 4), value, np.uint8)


class Memory(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{uuid.uuid4().hex}"})
        patch.start()
        self.addCleanup(patch.stop)
        self.reader = Frames()
        self.addCleanup(self.reader.close)

    def writer(self):
        w = Publisher()
        self.addCleanup(w.close)
        return w


class Reading(Memory):
    def test_without_a_writer(self):
        self.assertEqual(self.reader.info()["state"], "off")
        self.assertEqual(self.reader.count(), 0)
        with self.assertRaises(PhoneError) as e:
            self.reader.read()
        self.assertEqual(e.exception.code, "MIRROR_OFF")

    def test_waiting_for_an_iphone(self):
        self.writer().tell(pin="1234")
        info = self.reader.info()
        self.assertEqual((info["state"], info["pin"]), ("waiting", "1234"))
        with self.assertRaises(PhoneError) as e:
            self.reader.read()
        self.assertEqual(e.exception.code, "NO_PICTURE")

    def test_the_newest_picture_arrives_unchanged(self):
        w = self.writer()
        rng = np.random.default_rng(1)
        for n in range(1, 8):
            picture = rng.integers(0, 256, (108, 50, 4), np.uint8)
            self.assertEqual(put(w, picture), n)
            f = self.reader.read()
            self.assertEqual(f.count, n)
            self.assertTrue(np.array_equal(f.pixels, picture))
            self.assertLess(time.perf_counter() - f.time, 1)
        self.assertEqual(self.reader.info()["size"], (50, 108))

    def test_padding_at_the_end_of_rows_is_dropped(self):
        w, wide = self.writer(), np.zeros((30, 64, 4), np.uint8)
        wide[:, :50] = 7
        ctypes.memmove(w.begin(), wide.ctypes.data, wide.nbytes)
        w.publish(50, 30, 256)
        pixels = self.reader.read().pixels
        self.assertEqual((pixels.shape, pixels.min()), ((30, 50, 4), 7))

    def test_name_and_model(self):
        w = self.writer()
        w.tell(name="Zoë's iPhone " + "ü" * 60, model="iPhone14,8")
        info = self.reader.info()
        self.assertEqual(info["model"], "iPhone14,8")
        self.assertTrue(info["name"].startswith("Zoë's iPhone üü"))
        self.assertNotIn("\ufffd", info["name"])

    def test_an_old_picture_is_not_given_out_when_the_stream_breaks(self):
        """An agent would touch what is no longer there."""
        w = self.writer()
        put(w, plain(9))
        w.tell(state=LOST)
        self.assertEqual((self.reader.info()["state"], self.reader.count()), ("lost", 0))
        with self.assertRaises(PhoneError) as e:
            self.reader.read()
        self.assertEqual((e.exception.code, "Wi-Fi" in e.exception.detail), ("NO_PICTURE", True))
        put(w, plain(8))
        self.assertEqual(self.reader.read().pixels.min(), 8)

    def test_waiting_for_the_next_picture(self):
        w = self.writer()
        n = put(w, plain(1))
        self.assertTrue(self.reader.wait(n - 1, 0))
        t = time.perf_counter()
        self.assertFalse(self.reader.wait(n, 0.05))
        self.assertGreaterEqual(time.perf_counter() - t, 0.05)
        sent = []
        threading.Timer(0.05, lambda: (sent.append(time.perf_counter()), put(w, plain(2)))).start()
        self.assertTrue(self.reader.wait(n, 5))
        self.assertLess(time.perf_counter() - sent[0], 0.05)


    def test_equal_pictures_do_not_count_as_a_change(self):
        w = self.writer()
        put(w, plain(1))
        first = self.reader.read()
        n = put(w, plain(1))
        self.assertEqual((self.reader.read().changed, self.reader.read().count), (first.changed, n))
        self.assertFalse(self.reader.wait(first.changed, 0.03, changed=True))
        other = plain(1)
        other[30, 20, 0] = 2
        put(w, other)
        self.assertTrue(self.reader.wait(first.changed, 0, changed=True))
        put(w, plain(1, w=30))
        self.assertEqual(self.reader.read().changed, first.changed + 2)

    def test_waiting_costs_no_time_and_no_cpu(self):
        w, seen = self.writer(), []
        put(w, plain(0))
        stop = threading.Event()

        def write():
            for i in range(1, 100):
                time.sleep(0.004)
                put(w, plain(i))
            stop.set()

        t = threading.Thread(target=write)
        t.start()
        last = 1
        while not stop.is_set():
            if self.reader.wait(last, 1):
                f = self.reader.read()
                seen.append(time.perf_counter() - f.time)
                last = f.count
        t.join()
        self.assertGreater(len(seen), 80)
        self.assertLess(sorted(seen)[len(seen) // 2], 0.002)

    def test_a_change_of_state_wakes_readers_too(self):
        w = self.writer()
        put(w, plain(1))
        threading.Timer(0.05, lambda: w.tell(state=frames.WAITING)).start()
        self.assertTrue(self.reader.wait(1, 5))


class Trouble(Memory):
    def test_a_dead_writer_counts_as_off(self):
        w = self.writer()
        put(w, plain(1))
        w._memory.header.alive = time.perf_counter_ns() - int(4e9)
        self.assertEqual(self.reader.info()["state"], "off")
        w.beat()
        self.assertEqual(self.reader.info()["state"], "live")

    def test_a_reader_finds_the_restarted_writer(self):
        w = self.writer()
        put(w, plain(1))
        self.assertEqual(self.reader.read().pixels.max(), 1)
        w.close()
        self.assertEqual(self.reader.info()["state"], "off")
        w = self.writer()
        self.assertEqual(self.reader.info()["state"], "waiting")
        put(w, plain(2))
        self.assertEqual(self.reader.read().pixels.max(), 2)

    def test_a_writer_that_died_in_the_middle_of_a_change(self):
        w = self.writer()
        w._memory.header.sequence += 1  # odd: change in progress
        self.reader.info()  # must not hang
        put(self.writer(), plain(3))
        self.assertEqual(self.reader.read().pixels.max(), 3)

    def test_nonsense_in_the_header_is_not_followed(self):
        w = self.writer()
        put(w, plain(1))
        for field, value in (("slot", 77), ("stride", 4_000_000_000), ("width", 0), ("height", 0), ("state", 99)):
            good = getattr(w._memory.header, field)
            setattr(w._memory.header, field, value)
            with self.subTest(field):
                if field == "state":
                    self.assertEqual((self.reader.info()["state"], self.reader.count()), ("waiting", 0))
                else:
                    with self.assertRaises(PhoneError):
                        self.reader.read()
            setattr(w._memory.header, field, good)

    def test_there_is_only_one_writer(self):
        """Two of them would show now this iPhone and now the other, and an agent would touch the wrong one."""
        code = """if True:
            import os, sys
            sys.path.insert(0, sys.argv[1])
            from mirrorhand.frames import Publisher
            w = Publisher()
            w.tell(pin="1234")
            print(os.getpid(), flush=True)
            while sys.stdin.readline():
                w.beat()
                print("beat", flush=True)"""
        p = subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        try:
            pid = p.stdout.readline().strip()  # not p.pid: in a virtual environment python.exe starts another one
            p.stdin.write("beat\n")
            p.stdin.flush()
            p.stdout.readline()
            with self.assertRaises(OSError) as e:
                Publisher()
            self.assertIn(f"process {pid},", str(e.exception))
            self.assertEqual(self.reader.info()["pin"], "1234")  # nothing was changed
        finally:
            os.kill(int(pid), signal.SIGTERM)  # on Windows it ends at once, like after a crash
            p.wait(20)
            p.stdin.close()
        self.writer()  # and the next one can begin
        self.assertEqual(self.reader.info()["pin"], "")

    def test_foreign_memory_with_the_same_name(self):
        m = frames._Memory(write=True)
        self.addCleanup(m.close)
        self.assertEqual(self.reader.info()["state"], "off")

    def test_pictures_are_never_torn(self):
        """A second process writes 500 pictures a second, every one in one colour and with its own size."""
        code = """if True:
            import ctypes, sys, time
            import numpy as np
            sys.path.insert(0, sys.argv[1])
            from mirrorhand.frames import Publisher
            w, pics = Publisher(), [np.full((1000 + v, 500 + v, 4), v, np.uint8) for v in range(40)]
            print("ready", flush=True)
            for i in range(1500):
                p = pics[i % 40]
                ctypes.memmove(w.begin(), p.ctypes.data, p.nbytes)
                w.publish(p.shape[1], p.shape[0], p.shape[1] * 4)
                end = time.perf_counter() + 0.0015
                while time.perf_counter() < end:
                    pass
            sys.stdin.read()"""
        p = subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        try:
            p.stdout.readline()
            seen, last = 0, 0
            while last < 1500:
                try:
                    f = self.reader.read()
                except PhoneError:
                    continue
                v = int(f.pixels[0, 0, 0])
                self.assertEqual((f.pixels.min(), f.pixels.max(), f.pixels.shape[:2]), (v, v, (1000 + v, 500 + v)))
                self.assertGreaterEqual(f.count, last)
                seen, last = seen + (f.count != last), f.count
            self.assertGreater(seen, 20)
        finally:
            p.stdin.close()
            p.wait(20)

    def test_a_change_of_state_in_the_middle_of_a_picture_never_leaves_the_header_half_changed(self):
        """The pictures come in one thread, the state in another. An odd number means «being changed», and readers would wait for ever."""
        w, end = self.writer(), time.monotonic() + 1

        def tell():
            while time.monotonic() < end:
                w.tell(name="Zoe")

        others = [threading.Thread(target=tell) for _ in range(3)]
        for t in others:
            t.start()
        n = 0
        while time.monotonic() < end:
            n = put(w, plain(n % 200))
        for t in others:
            t.join()
        self.assertEqual((w._memory.header.sequence % 2, self.reader.count()), (0, n))

    def test_a_picture_and_a_state_wait_for_each_other(self):
        w = self.writer()
        put(w, plain(1))
        for work in (lambda: w.tell(state=WAITING)), (lambda: put(w, plain(2))):
            with self.subTest():
                other = threading.Thread(target=work)
                with w.lock:  # in the middle of a change
                    before = w._memory.header.sequence
                    other.start()
                    other.join(0.1)
                    self.assertEqual((other.is_alive(), w._memory.header.sequence), (True, before))
                other.join(10)
                self.assertFalse(other.is_alive())

    def ended(self, *states):
        """A writer whose mirroring is over, and when the pipe of that one was opened. states: what it has told since."""
        w, old = self.writer(), time.monotonic()
        put(w, plain(1), since=old)
        self.assertEqual(w.state, LIVE)
        for state in (WAITING, *states):
            w.tell(state=state)
        return w, old

    def test_a_late_picture_does_not_bring_a_mirroring_back(self):
        """Nor does it make one for the iPhone that has asked meanwhile: nobody has let that one in yet."""
        for states in (), (CONNECTING,):
            with self.subTest(states):
                w, old = self.ended(*states)
                state = w.state
                put(w, plain(2), since=old)
                self.assertEqual((w.state, self.reader.count(), w.began), (state, 0, 0.0))
                w.closed(old)  # as UxPlay does it after every mirroring
                with mock.patch.object(frames, "LATE", 0):
                    w.beat()
                self.assertEqual((w.state, self.reader.count()), (state, 0))
                w.close()

    def test_a_picture_from_a_new_pipe_counts_at_once(self):
        for states in (), (CONNECTING,):
            with self.subTest(states):
                w, _ = self.ended(*states)
                put(w, plain(2), since=time.monotonic())
                self.assertEqual((w.state, self.reader.count()), (LIVE, 2))
                w.close()

    def test_the_next_mirroring_through_the_same_pipe(self):
        """UxPlay goes on with it if the connection broke. The iPhone holds still, so there is only one picture."""
        w, old = self.ended(CONNECTING)
        put(w, plain(2), since=old)
        w.closed(old - 1)  # another one
        w.beat()
        self.assertEqual(w.state, CONNECTING)
        with mock.patch.object(frames, "LATE", 0):
            w.beat()
        self.assertEqual((w.state, self.reader.read().pixels.max()), (LIVE, 2))

    def test_after_a_while_every_picture_counts(self):
        w, old = self.ended()
        with mock.patch.object(frames, "LATE", 0):
            put(w, plain(2), since=old)
        self.assertEqual(w.state, LIVE)

    def test_a_late_picture_is_forgotten(self):
        for case, states in ("nobody has asked", ()), ("it has ended again", (WAITING,)), ("another one asks", (CONNECTING,)):
            with self.subTest(case):
                w, old = self.ended(*([CONNECTING] if states else []))
                put(w, plain(2), since=old)
                for state in states:
                    w.tell(state=state)
                state = w.state
                with mock.patch.object(frames, "LATE", 0):
                    w.beat()
                self.assertEqual(w.state, state)
                w.close()

    def test_a_late_picture_of_a_mirroring_that_goes_on_is_not_told_twice(self):
        """Else the next iPhone that asks would count as let in."""
        w, old = self.ended(CONNECTING)
        put(w, plain(2), since=old)
        put(w, plain(3), since=time.monotonic())
        w.update(state=CONNECTING)
        with mock.patch.object(frames, "LATE", 0):
            w.beat()
        self.assertEqual(w.state, CONNECTING)

    def test_when_a_mirroring_began(self):
        w, before = self.writer(), time.time()
        self.assertEqual(w.began, 0.0)
        put(w, plain(1))
        first = w.began
        self.assertTrue(before <= first <= time.time())
        for state in LOST, LIVE, ASLEEP, LIVE:
            w.tell(state=state)
            put(w, plain(2))
            self.assertEqual(w.began, first)
        for state in WAITING, CONNECTING:
            w.tell(state=state)
            self.assertEqual(w.began, 0.0)
            put(w, plain(3), since=time.monotonic())
            self.assertGreater(w.began, first)
            first = w.began

    def test_state_is_known_to_the_writer(self):
        w = self.writer()
        put(w, plain(1))
        self.assertEqual(w.state, LIVE)


if __name__ == "__main__":
    unittest.main()
