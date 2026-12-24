# SPDX-License-Identifier: FSL-1.1-MIT
"""A person uses the drawn iPhone over the real control port, and a lesson listens."""

import contextlib
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand import keymap, teach
from mirrorhand.link import PERSON, Link
from mirrorhand.model import WIDTH, PhoneError
from tests.iphone import H
from tests.stand import Stand

SETTINGS, WIFI, SHOP, BUY = (77, 147), (120, 234), (307, 147), (120, 346)  # units: where they are on the drawn iPhone


class Person:
    """Hands of a person in front of the window, which sends every movement at once."""

    def __init__(self, stand):
        self.iphone, self.link = stand.iphone, Link(PERSON)

    def finger(self, phase, x=0.0, y=0.0):
        self.link("finger", phase=phase, x=x / WIDTH * 10_000, y=y / H * 10_000)

    def tap(self, place, page=None):
        self.finger("down", *place)
        time.sleep(0.05)
        self.finger("up")
        end = time.monotonic() + 30
        while page and (self.iphone.page != page or self.iphone.move) and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.2)  # the picture of it is on its way

    def write(self, text, pause):
        """Key by key, each one goes down and up."""
        for char in text:
            code, mods = keymap.LAYOUTS["ch"][0][char]
            self.link("keys", mods=mods, down=[code])
            time.sleep(pause / 2)
            self.link("keys", mods=0, down=[])
            time.sleep(pause / 2)


class Lessons(unittest.TestCase):
    def setUp(self):
        self.stand = Stand()
        self.addCleanup(self.stand.close)
        self.person = Person(self.stand)
        self.addCleanup(self.person.link.close)
        until = time.monotonic() + 30
        while not self.stand.iphone.publisher._memory.header.count and time.monotonic() < until:
            time.sleep(0.01)

    def lesson(self, page="Home"):
        """What happens on a page of the iPhone from now on."""
        lesson = teach.Lesson("ch")
        self.addCleanup(self.over, lesson)
        until = time.monotonic() + 30
        while (not lesson._recorder.acts or self.stand.iphone.move) and time.monotonic() < until:
            time.sleep(0.02)
        self.stand.iphone._go(page)
        time.sleep(1.2)  # until the page is there
        return lesson

    @staticmethod
    def over(lesson):
        """What it has seen after the first Home, which is its own."""
        lesson.close()
        for reader in lesson._readers:
            reader.join(30)
        return lesson._recorder.acts[1:]

    def test_touches_become_steps(self):
        lesson = self.lesson()
        self.person.tap(SETTINGS, "Settings")
        self.person.tap(WIFI, "Wi-Fi")
        skill = lesson.end("Show the Wi-Fi", "Says which one it is")
        self.assertEqual([str(line.step) for line in skill.steps], ['open "Settings"', 'tap "Wi-Fi"'], skill.text)
        self.assertEqual((skill.name, skill.description, skill.draft), ("show-the-wi-fi", "Says which one it is", True))
        self.assertAlmostEqual(lesson.started, time.time(), delta=60)
        self.person.tap(WIFI)  # too late, this no longer belongs to it
        self.assertEqual(lesson.end("Another name").steps, skill.steps)

    def test_nothing_gets_lost_while_a_finger_moves_120_times_a_second(self):
        lesson = self.lesson("Settings")
        self.person.finger("down", 250, 800)
        began = time.perf_counter()
        for i in range(1, 241):
            time.sleep(max(0.0, began + i / 120 - time.perf_counter()))
            self.person.finger("move", 250, 800 - i)
        seconds = time.perf_counter() - began
        self.person.finger("up")
        act, = self.over(lesson)
        self.assertEqual((act.kind, len(act.path)), ("scroll", 242))
        self.assertEqual([round(y) for _, _, y in act.path[:241]], list(range(800, 559, -1)))
        print(f"\n  240 places of a finger in {seconds:.1f} s, none lost")

    def test_fast_typing(self):
        """Ten letters a second, faster than their screens could be read."""
        lesson = self.lesson("Notes")
        self.person.tap((250, 400))
        text, looks = "Milk, bread and a pound of Apples", []
        see = teach.Eyes.screen
        teach.Eyes.screen = lambda *a, **more: looks.append(1) or see(*a, **more)
        self.addCleanup(setattr, teach.Eyes, "screen", see)
        self.person.write(text, 0.1)
        self.person.link("key", combo="enter")
        acts = self.over(lesson)
        self.assertEqual([(a.kind, a.text) for a in acts], [("tap", ""), ("type", text), ("key", "enter")])
        self.assertLess(len(looks), 6)
        written = acts[2].before
        self.assertIn("Milk", " ".join(e.text for e in written.elements))  # the screen when Enter was pressed

    def test_forgotten(self):
        lesson = self.lesson()
        self.person.tap(SETTINGS, "Settings")
        lesson.close()
        lesson.close()
        for reader in lesson._readers:
            reader.join(30)
            self.assertFalse(reader.is_alive())

    def test_nothing_was_done(self):
        lesson = self.lesson()
        with self.assertRaises(PhoneError) as refused:
            lesson.end("Nothing")
        self.assertEqual(refused.exception.code, "BAD_SKILL")

    def test_the_iphone_is_locked_for_a_moment(self):
        """The last picture before that is still the best one."""
        lesson = self.lesson()
        with contextlib.closing(Link("Claude")) as ai:
            self.stand.iphone.publisher.tell(state=4)  # asleep
            ai("key", combo="cmd+h")
        self.stand.iphone.publisher.tell(state=1)
        act, = self.over(lesson)
        self.assertEqual((act.kind, act.before.height), ("home", H))

    def test_without_bluetooth(self):
        self.stand.control.connected = False
        with self.assertRaises(PhoneError) as refused:
            teach.Lesson("ch")
        self.assertEqual(refused.exception.code, "NO_BLUETOOTH")
        for thread in [t for t in threading.enumerate() if t.name == "backend lesson"]:
            thread.join(30)
            self.assertFalse(thread.is_alive())

    def test_without_an_iphone(self):
        self.stand.iphone.publisher.tell(state=0)
        with self.assertRaises(PhoneError) as refused:
            teach.Lesson("ch")
        self.assertEqual(refused.exception.code, "NO_PICTURE")
        self.assertFalse([t for t in threading.enumerate() if t.name == "backend lesson"])


if __name__ == "__main__":
    unittest.main()
