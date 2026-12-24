# SPDX-License-Identifier: FSL-1.1-MIT
"""The journal beside every step: it costs nothing, keeps typed text private, and stays readable whatever goes wrong."""

import errno
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from journal_pages import page

from mirrorhand import journal, store
from mirrorhand.journal import Journal
from mirrorhand.model import WIDTH, Element, Outcome, PhoneError, Screen
from mirrorhand.steps import parse

HOME = page([("Wi-Fi", "Home"), ("Bluetooth", "On")])
OTHER = page([("Wi-Fi", "Off"), ("Bluetooth", "On")])


def did(spec, **more):
    """What phone.do returns for this step."""
    return Outcome(parse(spec)[0], **more)


class Patient(Journal):
    """Waits longer than the 3 s that are enough for an AI: the tests also have to pass on a PC that is busy with other things."""

    def flush(self, seconds=60.0):
        return super().flush(seconds)

    def close(self, seconds=60.0):  # also called when a program ends
        super().close(seconds)


class Case(unittest.TestCase):
    """Every test gets its own empty folder instead of the one in the user profile."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # the virus scanner may still be reading a file
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "folder with ümlaut"
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def until(self, condition):
        end = time.monotonic() + 60
        while not condition() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(condition())

    def journal(self, *a):
        j = Patient(*a)
        self.addCleanup(j.close)
        return j

    def child(self, code):
        """Another program with the same folder."""
        code = f"import sys, time\nsys.path[:0] = {[str(ROOT), str(ROOT / 'tests')]!r}\nfrom test_journal import *\n{code}"
        p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        return p

    def files(self, pattern="*"):
        return sorted((self.home / "sessions").glob(f"*/{pattern}"))


class Recording(Case):
    def test_a_step_comes_back_as_it_was(self):
        j = self.journal(lambda: {"model": "iPhone14,8"})
        start = time.time()
        j.step(did("tap Wi-Fi", text="done", target=Element("text", 70, 170, 47, 15, "Wi-Fi: Home"), ms=412.345), "Claude", HOME, OTHER, 85,
               delays={"touch": 64.21, "change": 180, "still": 380})
        self.assertTrue(j.flush())
        s = journal.read()
        self.assertEqual((s.about, len(s.steps)), ({"model": "iPhone14,8"}, 1))
        self.assertAlmostEqual(s.started, start, delta=2)
        step = s.steps[0]
        self.assertAlmostEqual(step.pop("t"), start, delta=2)
        self.assertEqual(step, {
            "who": "Claude", "name": "tap", "step": "tap Wi-Fi", "what": "Wi-Fi", "at": [[70, 170]], "answer": "done", "ms": 412.3, "tokens": 85,
            "delays": {"touch": 64.2, "change": 180, "still": 380}, "before": 1, "after": 2})
        for number, was in ((1, HOME), (2, OTHER)):
            screen = s.screen(number)
            self.assertEqual((screen.texts(), screen.height, screen.picture.size), (was.texts(), was.height, was.picture.size))
            self.assertEqual([e.state for e in screen.elements], [e.state for e in was.elements])

    def test_what_a_step_touched_and_said(self):
        j = self.journal()
        icon = Element("icon", 49.04, 81, 20, 20)
        for spec, target, want in (
            ("tap 4", Element("text", 1, 2, text="Mail"), {"what": "Mail", "at": [[1, 2]]}),
            ("tap 4", icon, {"what": "49,81", "at": [[49, 81]]}),
            ("tap 4", None, {"what": "#4"}),
            ("tap 250 300.5", None, {"what": "250,300", "at": [[250, 300.5]]}),
            ("set Wi-Fi on", icon, {"what": "Wi-Fi", "more": "on", "at": [[49, 81]]}),
            ("drag 10 20 to 30 40", None, {"what": "10,20", "more": "30,40", "at": [[10, 20], [30, 40]]}),
            ("swipe 1 2 3 4", None, {"at": [[1, 2], [3, 4]]}),
            ("scroll down 3", None, {"what": "down"}),
            ("scroll to Privacy", None, {"what": "Privacy", "more": "to"}),
            ("wait 1.5", None, {"what": "1.5"}),
            ("open Mail", None, {"what": "Mail"}),
            ("home", None, {}),
        ):
            with self.subTest(spec):
                j.step(did(spec, target=target))
                self.assertTrue(j.flush())
                step = journal.read().steps[-1]
                self.assertEqual({k: v for k, v in step.items() if k in ("what", "more", "at")}, want)

    def test_a_delay_that_could_not_be_measured_is_left_out(self):
        """After a tap on nothing, the picture never changes."""
        j = self.journal()
        j.step(did("tap 1 2", ms=None), delays={"touch": 64, "change": None, "still": float("nan")})
        j.flush()
        [step] = journal.read().steps
        self.assertEqual((step["delays"], "ms" in step), ({"touch": 64}, False))

    def test_a_failed_step_keeps_the_reason(self):
        j = self.journal()
        j.step(did("tap Send"), "Codex", HOME, HOME, error=PhoneError("NOT_FOUND", "Send"))
        j.step(did("tap Send"), "Codex", error=ValueError("odd"))
        j.flush()
        self.assertEqual([s["error"] for s in journal.read().steps], [["NOT_FOUND", "Send"], ["ValueError", "odd"]])

    def test_a_screen_is_stored_once(self):
        j = self.journal()
        copy = Screen(HOME.elements, HOME.height, HOME.picture.copy())
        for before, after in ((HOME, OTHER), (OTHER, copy), (copy, None)):
            j.step(did("home"), before=before, after=after)
        j.flush()
        self.assertEqual([(s.get("before"), s.get("after")) for s in journal.read().steps], [(1, 2), (2, 1), (1, None)])
        self.assertEqual([p.name for p in self.files("*.webp")], ["0001.webp", "0002.webp"])

    def test_large_pictures_get_smaller_and_small_ones_stay(self):
        j = self.journal()
        for scale in (0.5, 2.58):
            j.step(did("home"), after=page([("Wi-Fi", "")], scale=scale))
        j.flush()
        s = journal.read()
        self.assertEqual([s.screen(n).picture.size for n in (1, 2)], [(250, 541), (journal.KEPT_WIDTH, 1623)])

    def test_the_callers_picture_stays_untouched(self):
        j, picture = self.journal(), page([("Wi-Fi", "")]).picture
        same = picture.tobytes()
        j.step(did("home"), after=Screen((), 1082, picture))
        j.flush()
        self.assertEqual((picture.tobytes(), picture.mode), (same, "RGB"))
        self.assertFalse(hasattr(picture, "encoderinfo") and picture.encoderinfo)

    def test_tokens_are_estimated_if_nobody_counted(self):
        self.assertEqual(journal.estimate("x" * 30), 10)
        self.assertEqual(journal.estimate("", (500, 1082)), 18 * 39)
        j = self.journal()
        j.step(did("look", text="y" * 296))
        j.step(did("look"), tokens=0)
        j.flush()
        self.assertEqual([s["tokens"] for s in journal.read().steps], [100, 0])

    def test_numpy_numbers_and_odd_ones_are_stored_too(self):
        import numpy as np
        j = self.journal(lambda: {"path": Path("x"), "size": np.float32(2.5)})
        j.step(did("home", ms=float("nan")), after=Screen((Element("text", np.float32(1.25), float("nan"), text="a\ud800b"),), np.float32(1082)))
        self.assertTrue(j.flush())
        s = journal.read()
        self.assertNotIn("ms", s.steps[0])
        [e], height, picture = s.screen(1).elements, s.screen(1).height, s.screen(1).picture
        self.assertEqual((e.x, e.y, e.text, height, picture), (1.2, 0, "a?b", 1082, None))


class Privacy(Case):
    SECRET = "Correct horse 7"

    def everything(self):
        return b"".join(p.read_bytes() for p in self.files("*.jsonl")).decode("utf-8")

    def record(self):
        j = self.journal()
        shown = Screen((Element("text", 1, 2, text=f"Unknown user {self.SECRET}!"), Element("field", 1, 2, text=self.SECRET.upper())), 1082)
        j.step(did(f"type {self.SECRET}"), after=shown)
        j.step(did(f'expect "{self.SECRET}"', text=f"there: {self.SECRET}"), error=PhoneError("NOT_THERE", f"«{self.SECRET}»"))
        j.step(did(f'skill login password="{self.SECRET}" name=al'))
        j.step(did("key cmd+a 4 7 1 enter"))
        self.assertTrue(j.flush())
        return journal.read()

    def test_typed_text_is_only_a_length(self):
        s = self.record()
        self.assertEqual([x["step"] for x in s.steps], [
            "type (15 characters)", 'expect "(15 characters)"', "skill login password=(15 characters) name=(2 characters)", "key cmd+a • • • enter"])
        self.assertEqual([x.get("typed") for x in s.steps], [[15], None, [15, 2], None])
        self.assertEqual(s.screen(1).texts(), ["Unknown user (15 characters)!", "(15 characters)"])
        self.assertNotIn("horse", self.everything().lower())
        self.assertNotIn("4 7 1", self.everything())

    def test_pasted_text_is_only_a_length_too(self):
        j = self.journal()
        j.step(did(f"paste {self.SECRET}", text=f"there: {self.SECRET}"))
        self.assertTrue(j.flush())
        step = journal.read().steps[0]
        self.assertEqual((step["step"], step["typed"], step["answer"]), ("paste (15 characters)", [15], "there: (15 characters)"))
        self.assertNotIn("horse", self.everything().lower())

    def test_unless_the_human_allows_it(self):
        """Then it stands in one field, where a report can leave it out."""
        hidden = self.record()
        store.save("settings.json", {"journal": {"typed": True}})
        s = self.record()
        self.assertEqual([x.get("typed") for x in s.steps], [[self.SECRET], None, [self.SECRET, "al"], None])
        self.assertEqual([{**x, "t": 0, "typed": 0} for x in s.steps], [{**x, "t": 0, "typed": 0} for x in hidden.steps])

    def test_a_short_text_is_hidden_in_what_its_own_step_says(self):
        j = self.journal()
        j.step(did("type 471", text="typed 471"), error=PhoneError("CHECK", "471 is not there"))
        j.step(did("tap 471"))
        j.flush()
        steps = journal.read().steps
        self.assertEqual((steps[0]["answer"], steps[0]["error"]), ("typed (3 characters)", ["CHECK", "(3 characters) is not there"]))
        self.assertEqual(steps[1]["step"], "tap 471")  # here it could be anything

    def test_the_lines_of_a_long_text(self):
        j = self.journal()
        lines = ("Hello, see you tonight", "at eight in the park", "Send")
        shown = Screen(tuple(Element("text", 1, y, text=t) for y, t in enumerate(lines)), 1082)
        j.step(did("type Hello, see you tonight at eight in the park. Send me a note."), after=shown)
        j.step(did('expect "in the park" t=5'))
        j.step(did(r'tap "in the \park"'))
        j.flush()
        self.assertEqual([x["step"] for x in journal.read().steps][1:], ['expect "(11 characters)" t=5', "tap (11 characters)"])
        with mock.patch.object(journal, "LONGEST", 1):  # the next session still remembers
            j.step(did("tap Send"), after=shown)
            j.flush()
        for s in journal.sessions():
            self.assertEqual(journal.read(s["id"]).screen(1).texts(), ["(22 characters)", "(20 characters)", "Send"])
        self.assertNotIn("park", self.everything())

    def test_parts_of_a_typed_text(self):
        """A list shows the beginning of a message, a paragraph joins its lines, text recognition misreads letters."""
        hide = journal.hider(["Hello, see you tonight\nat eight in the park. Send me a note."])
        for shown, want in (
            ("Hello, see you tonight at eig...", "(25 characters) eig..."),
            ("Message: hello, see you  tonight at eight in the park. Send me a note.", "Message: (60 characters)."),
            ("Hello see you tonlght at eight in the park", "(13 characters) tonlght (20 characters)"),
            ("the park", "(8 characters)"),
            ("in the car park", "in the car park"),
            ("the park is open", "the park is open"),
            ("Send", "Send"),
        ):
            with self.subTest(shown):
                self.assertEqual(hide(shown), want)

    def test_only_whole_words_from_4_characters_on(self):
        hide = journal.hider(["on", "Test ", "a+b(c"])
        self.assertEqual(hide("on Testing, test: a+b(c on"), "on Testing, (4 characters): (5 characters) on")
        self.assertEqual(journal.hider([])("on"), "on")

    def test_it_can_be_switched_off_and_on_again(self):
        j = self.journal()
        for i, on in enumerate((True, False, True)):
            store.save("settings.json", {"journal": {"on": on}})
            j.step(did(f"wait {i}"))
            j.flush()
        self.assertEqual(sorted(s["steps"] for s in journal.sessions()), [1, 1])
        self.assertNotIn("wait 1", self.everything())

    def test_unreadable_settings_do_not_switch_it_on(self):
        store.save("settings.json", {"journal": {"on": False}})
        j = self.journal()
        j.step(did("home"))
        j.flush()
        (self.home / "settings.json").write_text("{ damaged")
        j.step(did("home"))
        j.flush()
        self.assertEqual(journal.sessions(), [])

    def test_only_a_clear_yes_counts(self):
        """People write settings by hand, and «false» in quotation marks would be true for a program."""
        for odd in (False, None, "off", {"on": "false"}, {"on": 0}, {"on": None}):
            with self.subTest(odd):
                store.save("settings.json", {"journal": odd})
                j = self.journal()
                j.step(did("home"))
                self.assertTrue(j.flush())
                self.assertEqual(journal.sessions(), [])
        for odd in ("false", 1, None):
            with self.subTest(typed=odd):
                store.save("settings.json", {"journal": {"typed": odd}})
                self.assertEqual(self.record().steps[0]["typed"], [15])


class Speed(Case):
    def test_a_step_waits_less_than_2_ms(self):
        rows = [(f"Row {i}", "value") for i in range(12)]
        screens = [page([*rows, ("Number", str(i))], scale=2.58) for i in range(4)]  # as large as an iPhone's screen
        j, took = self.journal(), []
        for i in range(60):
            t = time.perf_counter()
            j.step(did("tap Row"), "Claude", screens[i % 4], screens[(i + 1) % 4])
            took.append(time.perf_counter() - t)
            time.sleep(0.005)
        took.sort()
        self.assertLess(took[54], 0.002, took)  # nine of ten; Windows may stop any program for longer than that
        self.assertTrue(j.flush(60))
        self.assertEqual(len(journal.read().steps), 60)

    def test_a_slow_disk_costs_pictures_but_neither_time_nor_steps(self):
        gate = threading.Event()
        j = self.journal(lambda: gate.wait(20) and {})
        for i in range(50):
            j.step(did(f"wait {i}"), before=HOME, after=OTHER)
        self.assertFalse(j.flush(0.05))
        gate.set()
        self.assertTrue(j.flush(20))
        s = journal.read()
        self.assertEqual([x["what"] for x in s.steps], [str(i) for i in range(50)])
        shown = [bool(s.screen(x["after"]).picture) for x in s.steps]
        self.assertTrue(1 <= sum(shown) <= journal.BACKLOG + 1, shown)
        self.assertEqual(s.screen(s.steps[-1]["after"]).texts(), OTHER.texts())

    def test_a_disk_that_stands_still_loses_steps_instead_of_memory(self):
        gate = threading.Event()
        j = self.journal(lambda: gate.wait(20) and {})
        for _ in range(1100):
            j.step(did("home"))
        gate.set()
        self.assertTrue(j.flush(20))
        j.step(did("back"))
        self.assertTrue(j.flush(20))
        steps = [step for s in reversed(journal.sessions()) for step in journal.read(s["id"]).steps]
        self.assertEqual((steps[-1]["name"], sum(s.get("lost", 0) for s in steps) + len(steps)), ("back", 1101))


class FullDisk:
    """The journal's file on a disk with little room. Like Windows, it writes what fits and refuses the rest."""

    def __init__(self, file, room):
        self.file, self.room = file, room

    def write(self, data):
        if not self.room:
            raise OSError(errno.ENOSPC, "No space left on device")
        n = self.file.write(data[: self.room])
        self.room -= n
        return n

    def __getattr__(self, name):
        return getattr(self.file, name)


class Trouble(Case):
    def waits(self, j):
        return [s["what"] for s in journal.read().steps]

    def test_a_full_disk(self):
        j = self.journal()
        j.step(did("wait 0"))
        self.assertTrue(j.flush())
        disk = j._file = FullDisk(j._file, 70)
        for i in range(1, 4):
            j.step(did(f"wait {i}"))
        self.assertFalse(j.flush(0.2))
        self.until(lambda: "No space left" in j.problem)
        self.assertEqual(self.waits(j), ["0"])  # the torn line does no harm
        disk.room = 10**9
        j.step(did("wait 4"))
        self.assertTrue(j.flush())
        self.assertEqual((self.waits(j), j.problem), (["0", "1", "2", "3", "4"], ""))

    def test_a_disk_too_full_for_a_picture(self):
        def half(path, data):
            with open(path, "wb") as f:
                f.write(data[: len(data) // 2])
            raise OSError(errno.ENOSPC, "No space left on device")

        j = self.journal()
        with mock.patch.object(Path, "write_bytes", half):
            j.step(did("home"), after=HOME)
            j.flush()
        s = journal.read()
        self.assertEqual((self.files("*.webp"), s.screen(1).picture, s.screen(1).texts()), ([], None, HOME.texts()))
        self.assertIn("No space left", j.problem)

    def test_a_locked_file(self):
        j = self.journal()
        j.step(did("wait 0"))
        self.assertTrue(j.flush())
        other = self.child(f"""
import msvcrt
f = open({str(self.files("steps.jsonl")[0])!r}, "r+b")
for mode in (msvcrt.LK_NBLCK, msvcrt.LK_UNLCK):
    f.seek(0)
    msvcrt.locking(f.fileno(), mode, 1 << 20)
    print(mode, flush=True)
    sys.stdin.readline()""")
        other.stdout.readline()
        for i in (1, 2):
            j.step(did(f"wait {i}"))
        self.assertFalse(j.flush(0.2))
        self.until(lambda: j.problem)
        with self.assertRaises(PhoneError):
            journal.read()
        self.assertEqual(journal.sessions(), [])
        other.stdin.write("\n")
        other.stdin.flush()
        other.stdout.readline()
        self.until(lambda: self.waits(j) == ["0", "1", "2"])  # without another step
        self.assertEqual(j.problem, "")

    def test_a_folder_that_cannot_be_made(self):
        self.home.mkdir()
        (self.home / "sessions").write_text("a file is in the way")
        j = self.journal()
        for i in range(3):
            j.step(did(f"wait {i}"))
        j.flush()
        self.assertTrue(j.problem)
        self.assertEqual(journal.sessions(), [])
        (self.home / "sessions").unlink()
        j.step(did("wait 3"))
        j.flush()
        self.assertEqual([(s["what"], s["lost"]) for s in journal.read().steps], [("3", 3)])

    def test_a_file_that_cannot_be_closed(self):
        """A network drive says only then that it lost something."""
        j = self.journal()
        j.step(did("wait 0"))
        self.assertTrue(j.flush())
        real = j._file
        self.addCleanup(real.close)
        j._file = mock.Mock(wraps=real, close=mock.Mock(side_effect=OSError(errno.EIO, "Input/output error")))
        j.begin("next")
        j.step(did("wait 1"))
        self.assertTrue(j.flush())
        self.assertEqual([s["title"] for s in journal.sessions()], ["next", ""])

    def test_a_killed_program(self):
        for _ in range(3):
            p = self.child("""
screens = [page([("Row", str(i))]) for i in range(6)]
j = Patient()
j.step(did("home"), "Claude")
print(j.flush(), flush=True)
for i in range(100000):
    j.step(did(f"wait {i % 60}"), "Claude", screens[i % 6], screens[(i + 1) % 6])
    time.sleep(0.001)""")
            self.assertEqual(p.stdout.readline().strip(), "True")
            time.sleep(random.uniform(0.1, 0.7))
            p.kill()
            p.wait()
            s = journal.read()
            self.assertEqual([x["what"] for x in s.steps[1:]], [str(i % 60) for i in range(len(s.steps) - 1)])
            for step in s.steps[1:]:
                self.assertEqual(len(s.screen(step["after"]).elements), 5)
            time.sleep(1.1)  # the next session gets a later name

    def test_a_torn_line_and_foreign_ones_are_skipped(self):
        j = self.journal(lambda: {"model": "iPhone14,8"})
        for i in range(3):
            j.step(did(f"wait {i}"))
        j.close()
        path = self.files("steps.jsonl")[0]
        lines = path.read_bytes().split(b"\n")
        odd = [b"\0" * 50, b"\xff\xfe{", b"[1]", b'{"name":"home"}', b'{"screen":1}', b"{}"]
        path.write_bytes(b"\n".join([lines[0], *odd, lines[1], *odd, lines[2], lines[3][:-9]]))
        self.assertEqual(self.waits(j), ["0", "1"])
        s = journal.read()
        self.assertEqual((s.screens, s.about, len(journal.sessions())), ({}, {"model": "iPhone14,8"}, 1))

    def test_a_damaged_picture(self):
        j = self.journal()
        j.step(did("home"), after=HOME)
        j.close()
        path = self.files("0001.webp")[0]
        good = path.read_bytes()
        for name, data in (("empty", b""), ("torn", good[: len(good) // 2]), ("huge", good[:26] + b"\xff\x3f\xff\x3f" + good[30:])):
            with self.subTest(name):
                path.write_bytes(data)
                screen = journal.read().screen(1)
                self.assertEqual((screen.picture, screen.texts()), (None, HOME.texts()))

    def test_nothing_the_caller_passes_raises(self):
        j = self.journal()
        j.step(None)
        j.step(did("home"), object(), "before", 7, "many", "error", 5)
        j.step(did("home"), before=Screen((), 1082, "no picture"))
        j.step(did("back"), "Claude", HOME)
        self.assertTrue(j.flush())
        self.assertEqual(journal.read().steps[-1]["name"], "back")
        broken = self.journal(lambda: 1 / 0)
        broken.step(did("home"))
        self.assertTrue(broken.flush())
        self.assertEqual(journal.read().about, {})

    def test_after_closing_nothing_is_written_and_nothing_raises(self):
        j = self.journal()
        j.close()
        j.step(did("home"))
        self.assertFalse(j.flush(0.1))
        j.close()
        self.assertEqual(journal.sessions(), [])

    def test_the_last_step_of_a_program_is_not_lost(self):
        p = self.child("Patient().step(did('back'), after=HOME)")
        self.assertEqual(p.wait(60), 0)
        s = journal.read()
        self.assertEqual((s.steps[0]["name"], s.screen(1).picture.size), ("back", (WIDTH, 1082)))


class Sessions(Case):
    def test_two_programs_at_the_same_time_do_not_mix(self):
        code = "j = Patient()\nprint(1, flush=True)\nsys.stdin.readline()\nfor i in range(30): j.step(did(f'wait {i}'), %r, HOME, OTHER)"
        programs = [self.child(code % who) for who in ("Claude", "Codex")]
        for p in programs:
            p.stdout.readline()
        for p in programs:
            p.stdin.write("\n")
            p.stdin.flush()
        self.assertEqual([p.wait(60) for p in programs], [0, 0])
        self.assertEqual(sorted((s["who"], s["steps"]) for s in journal.sessions()), [(["Claude"], 30), (["Codex"], 30)])

    def test_two_sessions_in_the_same_second(self):
        with mock.patch.object(journal.time, "strftime", return_value="2026-01-02_03-04-05"):
            for i in range(3):
                j = self.journal()
                j.step(did(f"wait {i}"))
                j.flush()
        self.assertEqual([s["id"] for s in journal.sessions()], ["2026-01-02_03-04-05-3", "2026-01-02_03-04-05-2", "2026-01-02_03-04-05"])
        self.assertEqual(journal.read("2026-01-02_03-04-05-2").steps[0]["what"], "1")

    def test_the_newest_is_the_one_with_the_last_step(self):
        """Claude began before Codex and goes on: a bug report now is about Claude."""
        claude, codex = self.journal(), self.journal()
        for j, spec in ((claude, "wait 1"), (codex, "wait 2"), (claude, "wait 3")):
            j.step(did(spec))
            self.assertTrue(j.flush())
            time.sleep(1.1)
        self.assertEqual([s["steps"] for s in journal.sessions()], [1, 2])
        self.assertEqual([s["what"] for s in journal.read().steps], ["1", "3"])

    def test_the_list_says_what_happened(self):
        self.assertEqual(journal.sessions(), [])
        j, start = self.journal(), time.time()
        j.step(did("home", ms=700), "Claude", after=HOME, tokens=10)
        time.sleep(0.3)
        j.step(did("tap Send"), "Codex", tokens=20, error=PhoneError("NOT_FOUND"))
        took = time.time() - start
        j.flush()
        [found] = journal.sessions()
        self.assertRegex(found["id"], r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$")
        self.assertAlmostEqual(found.pop("started"), start, delta=2)
        self.assertAlmostEqual(found.pop("seconds"), took, delta=0.25)
        self.assertEqual({k: v for k, v in found.items() if k != "id"}, {"title": "", "who": ["Claude", "Codex"], "steps": 2, "failed": 1, "tokens": 30})

    def test_a_long_silence_or_many_steps_begin_a_new_session(self):
        j = self.journal()
        with mock.patch.object(journal, "LONGEST", 3):
            for i in range(4):
                j.step(did(f"wait {i}"), after=HOME)
            j.flush()
        with mock.patch.object(journal, "PAUSE", 0.1):
            time.sleep(0.2)
            j.step(did("home"), after=HOME)
            j.flush()
        self.assertEqual([s["steps"] for s in journal.sessions()], [1, 1, 3])
        self.assertEqual(len(self.files("0001.webp")), 3)

    def test_a_new_session_on_request(self):
        """For a run of a test that is compared with another one."""
        j = self.journal()
        for title in ("Shop 1.2", "Shop 1.3"):
            j.begin(title)
            j.step(did("open Shop"))
        j.begin()
        j.step(did("home"))
        j.flush()
        self.assertEqual([(s["title"], s["steps"]) for s in journal.sessions()], [("", 1), ("Shop 1.3", 1), ("Shop 1.2", 1)])
        self.assertEqual([journal.read(s["id"]).title for s in journal.sessions()], ["", "Shop 1.3", "Shop 1.2"])
        j.close()
        j.begin("too late")

    def test_after_a_long_silence_the_folder_is_free(self):
        """A person can rename or delete it, and old sessions go even if nobody uses the iPhone."""
        j = self.journal()
        j.step(did("home"))
        j.flush()
        folder = self.files("")[0]
        with self.assertRaises(PermissionError):
            folder.rename(folder.with_name(folder.name + " kept"))
        os.utime(folder / "steps.jsonl", (1, 1))
        with mock.patch.object(journal, "PAUSE", 0.1):
            j.flush()  # wakes the thread, which now waits for a shorter time
            self.until(lambda: not self.files(""))

    def test_only_a_session_can_be_read(self):
        with self.assertRaises(PhoneError):
            journal.read()
        j = self.journal()
        j.step(did("home"))
        j.flush()
        (self.home / "steps.jsonl").write_bytes(self.files("steps.jsonl")[0].read_bytes())
        for name in ("..", ".", "..\\sessions", "2026-01-01_00-00-00", str(self.files("")[0]), "x", "\0", "2026-01-01_00-00-00 ../.."):
            with self.subTest(name), self.assertRaises(PhoneError) as e:
                journal.read(name)
            self.assertEqual(e.exception.code, "NO_SESSION")


class Cleaning(Case):
    def session(self, name, days, size=10):
        folder = self.home / "sessions" / name
        folder.mkdir(parents=True)
        (folder / "0001.webp").write_bytes(b"x" * size)
        (folder / "steps.jsonl").write_text('{"format": 1, "started": 1, "about": {}}\n{"t": 2, "name": "home", "step": "home"}\n')
        os.utime(folder / "steps.jsonl", (time.time() - days * 86400,) * 2)
        return folder

    def names(self):
        return sorted(p.name for p in (self.home / "sessions").iterdir())

    def test_old_sessions_go_by_themselves(self):
        self.session("2026-01-01_00-00-00", 8)
        self.session("2026-01-02_00-00-00", 6)
        self.session("2026-01-01_00-00-00 version 1.2", 400)  # a name added by hand keeps a session
        self.session("2026-01-01_00-00-09.old", 0)  # a program died while it was cleaning
        self.session("notes", 400)
        self.journal().flush()
        left = ["2026-01-01_00-00-00 version 1.2", "2026-01-02_00-00-00", "notes"]
        self.assertEqual(self.names(), left)
        self.assertEqual([s["id"] for s in journal.sessions()], [left[1], left[0]])
        self.assertEqual(journal.read(left[0]).steps[0]["name"], "home")

    def test_a_folder_that_cannot_be_examined_does_not_protect_the_others(self):
        import _winapi
        nowhere = self.home / "nowhere"
        nowhere.mkdir(parents=True)
        (self.home / "sessions").mkdir()
        _winapi.CreateJunction(str(nowhere), str(self.home / "sessions" / "2026-01-01_00-00-00"))
        nowhere.rmdir()
        self.session("2026-01-02_00-00-00", 8)
        self.journal().flush()
        self.assertEqual(self.names(), ["2026-01-01_00-00-00"])

    def test_the_oldest_go_when_it_is_too_much(self):
        for day in range(1, 5):
            self.session(f"2026-01-0{day}_00-00-00", 5 - day, 1000)
        with mock.patch.object(journal, "KEEP_BYTES", 2500):
            j = self.journal()
            j.flush()
            self.assertEqual(self.names(), ["2026-01-03_00-00-00", "2026-01-04_00-00-00"])
            j.step(did("home"), after=HOME)  # every new session looks again
            j.flush()
            self.assertEqual(len(self.names()), 3)
            self.journal().flush()
        self.assertEqual(len(self.names()), 1)

    def test_a_session_in_use_stays_complete(self):
        p = self.child("j = Patient()\nj.step(did('home'), after=HOME)\nprint(j.flush(), flush=True)\nsys.stdin.readline()\nj.step(did('back'), after=OTHER)")
        self.assertEqual(p.stdout.readline().strip(), "True")
        os.utime(self.files("steps.jsonl")[0], (1, 1))
        self.journal().flush()
        self.assertEqual(len(self.files("0001.webp")), 1)
        p.stdin.write("\n")
        p.stdin.flush()
        self.assertEqual(p.wait(60), 0)
        self.assertEqual([s["name"] for s in journal.read().steps], ["home", "back"])


class Format(Case):
    def test_every_line_is_plain_json(self):
        """For everything that reads the file without this module."""
        j = self.journal()
        j.step(did("tap Wi-Fi", ms=float("inf")), "Zoë", HOME)
        j.close()
        lines = self.files("steps.jsonl")[0].read_text("utf-8").splitlines()

        def refuse(word):
            raise AssertionError(word)

        first, screen, step = (json.loads(line, parse_constant=refuse) for line in lines)
        self.assertEqual((first["format"], set(first)), (1, {"format", "started", "title", "version", "about"}))
        self.assertEqual((screen["screen"], screen["picture"], len(screen["elements"][0])), (1, True, 7))
        self.assertEqual((step["who"], step["before"]), ("Zoë", 1))
        self.assertTrue(re.search("Zoë", lines[2]))
        self.assertEqual(self.files("0001.webp")[0].read_bytes()[8:12], b"WEBP")


if __name__ == "__main__":
    unittest.main()
