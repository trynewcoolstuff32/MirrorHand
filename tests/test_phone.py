# SPDX-License-Identifier: FSL-1.1-MIT
"""Every step on the drawn iPhone, the whole way there and back: link, control port, hands, pictures, text recognition.

The time is that of tests/clock.py, so a slow PC changes no result. What this PC computes takes no time on it, unless a test
says how much with takes(): then the iPhone goes on meanwhile.
"""

import contextlib
import json
import re
import sys
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import hands, phone, store
from mirrorhand.frames import LOST
from mirrorhand.model import PhoneError
from mirrorhand.ocr import Line
from mirrorhand.phone import WRITES
from mirrorhand.steps import STEPS, parse
from tests.clock import Clock
from tests.iphone import FIRST, QUESTION, ROW, STORY
from tests.stand import Stand

MOST = 60  # s in which every step has to be over; a call of an AI may take 50


class Case(unittest.TestCase):
    """All tests of a class use the same iPhone, and it begins anew for each of them."""

    settings = {}  # of the drawn iPhone

    @classmethod
    def setUpClass(cls):
        cls.clock = Clock()
        cls.stand = Stand(clock=cls.clock, **cls.settings)
        cls.addClassCleanup(cls.stand.close)
        cls.iphone = cls.stand.iphone

    def setUp(self):
        self.iphone.reset()
        for name in "apps.json", "icons.json":
            (store.home() / name).unlink(missing_ok=True)
        self.phone = self.stand.phone()
        self.addCleanup(self.phone.link.close)
        self.clock.sleep(0.5)

    def do(self, spec):
        """Does the steps and returns what the last one did."""
        with self.clock.at_most(MOST):
            return [self.phone.do(step) for step in parse(spec)][-1]

    def fails(self, code, spec):
        """All steps but the last one work. Returns what the last one says."""
        *before, last = parse(spec)
        with self.clock.at_most(MOST):
            for step in before:
                self.phone.do(step)
            with self.assertRaises(PhoneError) as e:
                self.phone.do(last)
        self.assertEqual(e.exception.code, code, e.exception.detail)
        return e.exception.detail

    def timed(self, call, *args):
        begin = self.clock.perf_counter()
        result = call(*args)
        return result, self.clock.perf_counter() - begin

    def touched(self):
        """What was touched since the last time, without what a person would not notice."""
        log = [entry for entry in self.iphone.log if entry[0] != "start"]
        self.iphone.log.clear()
        return log

    def settle(self, seconds=1.0):
        self.clock.sleep(seconds)


class Touching(Case):
    def test_a_target_is_a_text_a_number_or_a_point(self):
        self.do("tap Settings; tap Wi-Fi")
        self.assertEqual(self.iphone.page, "Wi-Fi")
        number = re.search(r"(\d+)\W+Guest network", self.do("look").text)[1]
        self.assertEqual(self.do(f"tap {number}").target.text, "Guest network")
        self.do(f"tap 250 {FIRST + 1.5 * ROW}")
        self.assertEqual([name for _, name in self.touched()], ["Settings", "Wi-Fi", "Guest network", "Home network"])
        self.assertIn("look again", self.fails("NUMBER_GONE", "tap 999"))

    def test_the_answer_says_whether_anything_has_changed(self):
        out = self.do("open Settings; tap Bluetooth")  # a row without a page of its own
        self.assertEqual((out.text, out.changed, out.target.text), ("nothing changed", False, "Bluetooth: On"))
        out = self.do("tap Wi-Fi")
        self.assertEqual((out.text, out.changed), ("", True))
        self.assertIsNone(self.do("look").changed)

    def test_of_two_equal_texts_none_is_touched_unless_the_step_says_which(self):
        self.assertIn("2", self.fails("AMBIGUOUS", "open Settings; tap General; tap Edit"))
        self.assertEqual(self.touched(), [("tap", "Settings"), ("tap", "General")])
        self.assertAlmostEqual(self.do("tap Edit nth=2").target.y, FIRST + 5.5 * ROW, delta=6)
        self.assertIn("3 times", self.fails("NOT_FOUND", "tap Edit nth=3"))

    def test_a_name_with_what_it_is_or_with_its_number(self):
        """So a small model writes it: with a word that does not stand on the screen, or as the whole line of the list."""
        self.do("open Settings")
        number = re.search(r"(\d+)\W+Wi-Fi", self.do("look").text)[1]
        for name in "the Wi-Fi button", "Wi-Fi row", f"{number} Wi-Fi", f"{number} Wi-Fi: Home network":
            self.do(f"tap {name}; back")
            self.assertEqual(self.touched()[-2:], [("tap", "Wi-Fi"), ("tap", "back")], name)
        self.do("tap Wi-Fi; set Wi-Fi enabled switch off")
        self.assertFalse(self.iphone.switches["Wi-Fi enabled"])
        self.touched()
        for name in f"{number} Bluetooth", "the button", "99 Wi-Fi", "Buy button", "the text field":
            self.fails("NOT_FOUND", f"tap {name}")
        self.assertEqual(self.touched(), [])
        for name in "the text field", "input box", "field":  # there is only one
            self.do(f"open Safari; tap {name}")
            self.assertTrue(self.iphone.typing, name)
            self.do("home")

    def test_a_text_that_is_not_there_is_no_reason_to_touch_anything(self):
        detail, seconds = self.timed(self.fails, "NOT_FOUND", "open Settings; tap Blue tooth settings")
        self.assertIn("Bluetooth", detail)
        self.assertLess(seconds, 3)
        out = self.do("tap? Not now")
        self.assertEqual((out.text, out.changed), ("not there, skipped", None))
        self.assertEqual(self.touched(), [("tap", "Settings")])

    def test_a_point_below_the_screen_is_not_touched(self):
        for spec in "tap 250 1200", "swipe 250 900 250 1200", "drag Settings to 250 1200":
            self.assertIn("outside", self.fails("BAD_STEP", spec))
        self.assertEqual(self.touched(), [])

    def test_while_an_app_sends_only_its_video_nothing_is_touched(self):
        """Reddit does that. A picture of a film says nothing about what a touch would hit."""
        for size in (1280, 720), (720, 720), (540, 960):
            self.do("open Shop")
            self.touched()
            self.iphone.video = size
            self.settle()
            for spec in ("look", "read", "find Buy", "tap Buy", "tap 250 346", "tap 1", "swipe 250 900 250 300", "flick up", "scroll down",
                         "scroll to Terms", "pinch out", "drag 1 2 to 3 4", "back", "expect Buy", "gone Buy", "type a", "key enter", "open Notes"):
                self.assertIn("home", self.fails("VIDEO_ONLY", spec), spec)
            self.assertEqual(self.touched(), [], size)
            self.do("key esc; wait 1")
            self.assertEqual((self.touched(), self.iphone.page), ([("lost", "?")], "Shop"), "the key has arrived, and the app did not want it")
            self.do("home; open Shop; tap Terms")
            self.assertEqual(self.iphone.page, "Terms")

    def test_a_long_press_a_double_tap_and_two_fingers(self):
        self.do("open Photos; hold Holiday s=0.7; double Beach")
        self.assertEqual((self.touched(), self.iphone.zoom), ([("tap", "Photos"), ("hold", ""), ("double", "")], 2))
        self.assertTrue(self.do("pinch in").changed)
        self.assertTrue(self.do("pinch out Beach").changed)
        self.assertEqual(self.do("pinch out").text, "nothing changed")
        self.assertEqual(self.touched(), [("pinch", "in"), ("pinch", "out"), ("pinch", "out")])

    def test_dragging_a_row_to_another_place(self):
        self.iphone._go("Reminders")
        self.settle()
        self.do("drag Tea to Bread")
        self.assertEqual(self.iphone.order, ["Milk", "Tea", "Bread", "Eggs"])
        self.assertEqual(self.touched(), [("drag", "Tea", "Bread")])

    def test_a_drag_goes_from_where_the_thing_is_when_its_goal_has_appeared(self):
        """While it waits for the goal the page may move."""
        self.iphone._go("Reminders")
        self.settle()
        self.iphone.order = ["Milk", "Bread", "Tea"]
        self.clock.later(0.6, lambda: setattr(self.iphone, "order", ["Eggs", "Milk", "Bread", "Tea"]))
        self.do("drag Milk to Eggs")
        self.assertEqual(self.touched(), [("drag", "Milk", "Eggs")])

    def test_a_swipe_stops_with_the_finger_and_a_flick_rolls_on(self):
        self.iphone._go("Terms")
        self.settle()
        self.do("swipe 250 800 250 400")
        self.assertAlmostEqual(self.iphone.offset["Terms"], 369, delta=8)  # without the first of its places, as on a real one
        self.do("flick up")
        self.assertGreater(self.iphone.offset["Terms"], 400 + 0.35 * self.iphone.h + 100)
        self.assertEqual(self.do("flick left").text, "nothing changed")


class Switches(Case):
    def test_a_switch_is_only_touched_if_it_is_not_right_yet(self):
        self.do("open Settings; set Airplane Mode on")
        self.assertEqual((self.touched(), self.iphone.switches["Airplane Mode"]), ([("tap", "Settings"), ("tap", "Airplane Mode")], True))
        out = self.do("set Airplane Mode on")
        self.assertEqual((out.text, out.changed, self.touched()), ("was already on", None, []))
        self.assertEqual(self.do("set Airplane Mode off").text, "")
        self.assertFalse(self.iphone.switches["Airplane Mode"])

    def test_one_that_does_not_react(self):
        self.iphone._go("Settings")
        self.settle()
        self.iphone.numb = 1
        self.assertEqual((self.do("set Airplane Mode on").text, self.iphone.switches["Airplane Mode"]), ("", True))  # the second touch arrives
        self.iphone.numb = 9
        self.assertIn("still on", self.fails("NO_EFFECT", "set Airplane Mode off"))
        self.assertEqual([what for what, _ in self.touched()], ["lost touch", "tap", "lost touch", "lost touch"])

    def test_one_that_asks_first(self):
        self.assertIn("asks", self.do("open Settings; tap General; set Protection off").text)
        self.do("tap Keep")
        self.assertEqual(self.do("set Protection on").text, "was already on")

    def test_only_switches_are_switched(self):
        self.assertIn("no switch «Bluetooth»", self.fails("NOT_FOUND", "open Settings; set Bluetooth off"))
        self.do("tap Wi-Fi; look")
        self.touched()
        self.assertIn("no switch", self.fails("NOT_FOUND", f"set 250 {FIRST + 1.5 * ROW} on"))
        number = re.search(r"(\d+)\W+Guest network", self.phone.memory.describe(self.phone.screen(), full=True))[1]
        for name in number, f"{number} Guest network":
            self.assertIn("no switch", self.fails("NOT_FOUND", f"set {name} on"))
        self.assertEqual(self.touched(), [])
        self.assertEqual(self.do(f"set 430 {FIRST + 0.5 * ROW} off").text, "")  # a point on the switch itself
        self.assertFalse(self.iphone.switches["Wi-Fi enabled"])


class Waiting(Case):
    def test_a_step_waits_for_its_text_while_the_page_is_loading(self):
        self.iphone.loads = 3.5
        self.do("open Slow; tap Second")
        self.assertEqual(self.touched()[-1], ("tap", "Second"))

    def test_but_not_for_ever(self):
        self.iphone.loads = 100
        _, seconds = self.timed(self.fails, "NOT_FOUND", "open Slow; tap Second")
        self.assertTrue(5 < seconds < 8, seconds)

    def test_a_page_that_moves_while_it_is_being_read_is_read_again(self):
        """Between the picture and the touch lies the recognition. What it has seen may be somewhere else by then, or gone."""
        self.do("open Settings")
        with self.clock.takes(0.3):
            self.clock.later(0.1, lambda: self.iphone.offset.update(Settings=2 * ROW))
            self.assertEqual(self.do("tap General").target.text, "General")
        self.assertEqual((self.iphone.page, self.touched()[-1]), ("General", ("tap", "General")))

    def test_what_stays_in_its_place_can_be_touched_although_something_else_never_rests(self):
        """The seconds of a timer change more often than the screen can be read."""
        self.do("open Timer")
        for seconds in 0.05, 0.3, 1.0:
            with self.clock.takes(seconds):
                self.do("tap Help timer")
        self.assertEqual(len(self.touched()), 4)

    def test_a_film_does_not_hold_up_a_step_for_ever(self):
        self.do("open Cinema")
        with self.clock.takes(0.1):
            _, seconds = self.timed(self.fails, "NOT_FOUND", "tap Subtitles")
            self.assertLess(seconds, 8)
            _, seconds = self.timed(self.fails, "TIMEOUT", "expect Subtitles t=3")
            self.assertTrue(3 <= seconds < 5.5, seconds)
            self.do("open Trailers; tap Next film")
        self.assertEqual(self.touched()[-1], ("tap", "Next film"))

    def test_a_button_over_a_film(self):
        """The whole screen never rests, but the button stays in its place."""
        self.do("open Cinema")
        with self.clock.takes(0.1):
            self.assertLess(self.timed(self.do, "tap Skip intro")[1], 8)
        self.assertEqual(self.touched()[-1], ("tap", "Skip intro"))

    def goes_on(self, seconds):
        """The page scrolls by itself for so long."""
        self.iphone._go("Terms")
        self.settle()
        self.touched()
        end = self.clock.every(0.05, lambda: self.iphone.offset.update(Terms=self.iphone.offset.get("Terms", 0) + 6))
        self.addCleanup(end)
        self.clock.later(seconds, end)

    def test_what_goes_on_moving_is_touched_when_it_rests_and_not_before(self):
        """Where it was read a moment ago stands something else by now."""
        self.goes_on(4.5)
        with self.clock.takes(0.3):
            self.do("tap Paragraph 20")
        self.assertEqual(self.touched(), [("tap", "Paragraph 20")])

    def test_what_never_rests_is_not_touched(self):
        self.goes_on(20)
        with self.clock.takes(0.3):
            detail, seconds = self.timed(self.fails, "NOT_FOUND", "tap Paragraph 22")
        self.assertIn("does not hold still", detail)
        self.assertLess(seconds, 9)
        self.assertEqual(self.touched(), [])

    def test_expecting_a_text_or_one_of_several(self):
        self.iphone.loads = 2.0
        self.do("open Slow")
        self.assertEqual(self.do("expect Second").text, "")
        self.assertEqual(self.do('expect "Nothing" "Third"').text, "«Third»")
        detail, seconds = self.timed(self.fails, "TIMEOUT", 'expect "Fourth" "Fifth" t=2')
        self.assertIn("«Fourth», «Fifth» did not appear within 2 s", detail)
        self.assertTrue(2 <= seconds < 2.4, seconds)

    def test_expecting_that_a_text_goes(self):
        self.do("open Slow")
        self.clock.later(1.0, lambda: self.iphone._go("Settings"))
        self.do("gone Third")
        self.assertIn("«Wi-Fi» is still there", self.fails("TIMEOUT", "gone Wi-Fi t=1"))

    def test_waiting_for_some_seconds(self):
        self.assertAlmostEqual(self.timed(self.do, "wait 2.5")[1], 2.5, delta=0.01)

    def test_a_wait_can_be_ended_from_outside(self):
        def over():
            if self.clock.perf_counter() > end:
                raise PhoneError("STOPPED", "the call was cancelled")

        self.phone.meanwhile = over
        for spec in "wait 30", "expect Nothing t=30":
            end = self.clock.perf_counter() + 1
            self.assertLess(self.timed(self.fails, "STOPPED", spec)[1], 1.5)


class Scrolling(Case):
    def setUp(self):
        super().setUp()
        self.iphone._go("Terms")
        self.settle()

    def test_down_and_up_and_what_it_says_at_both_ends(self):
        page = 0.6 * self.iphone.h
        self.assertEqual(self.do("scroll down").text, "")
        self.assertAlmostEqual(self.iphone.offset["Terms"], page, delta=20)
        self.do("scroll down 0.5; scroll up")
        self.assertAlmostEqual(self.iphone.offset["Terms"], page / 2, delta=30)
        self.assertEqual(self.do("scroll down 20").text, "this is the end of the page")
        self.assertAlmostEqual(self.iphone.offset["Terms"], self.iphone._end(), delta=1)
        self.iphone._go("Settings")
        self.settle()
        self.assertEqual(self.do("scroll up 3").text, "this is the top of the page")

    def test_it_rolls_as_far_however_late_the_first_reports_come(self):
        """iOS moves the page from the first place on that it notices. On an iPhone 14 Plus the first one to seven places of a fast finger were
        lost, so a page went 320 to 518 points instead of 556, and the tap after it hit something else."""
        page = 0.6 * self.iphone.h
        for sleepy in 0, 0.02, 0.04, 0.06, 0.084, 0.1:
            with self.subTest(sleepy):
                self.iphone.offset["Terms"], self.iphone.sleepy = 0, sleepy
                self.settle()
                self.do("scroll down")
                self.assertAlmostEqual(self.iphone.offset["Terms"], page, delta=8)
                self.do("scroll up")
                self.assertAlmostEqual(self.iphone.offset["Terms"], 0, delta=8)

    def test_a_finger_that_sets_out_fast_loses_its_way(self):
        """The drawn iPhone does what the real one did, else the test above would prove nothing."""
        self.iphone.sleepy, whole = 0.06, 0.6 * self.iphone.h
        for seen, least, most in (0, 430, 460), (hands.SEEN, 590, 610):  # of 649 units: 380 points as measured, and only the first place is lost
            self.iphone.offset["Terms"] = 0
            self.settle()
            with mock.patch.object(hands, "SEEN", seen):
                self.do(f"swipe 250 865 250 {865 - whole:.0f} ms=345")
            self.assertTrue(least < self.iphone.offset["Terms"] < most, self.iphone.offset["Terms"])

    def test_a_page_that_a_finger_has_moved_for_long_is_no_film(self):
        """On a busy PC a gesture takes seconds. If it were a film, what still moves when the finger lifts would not count."""
        self.do("swipe 250 900 250 400 ms=2500")
        y = next(e.y for e in self.phone.screen().elements if e.text == "Paragraph 14")
        self.assertAlmostEqual(y, FIRST + 13.5 * ROW - self.iphone.offset["Terms"], delta=6)

    def test_to_a_text_further_down_and_then_to_one_further_up(self):
        for n in 30, 3, 40:
            y = self.do(f"scroll to Paragraph {n}").target.y
            self.assertTrue(0.1 * self.iphone.h < y < 0.95 * self.iphone.h, y)
            self.do(f"tap Paragraph {n}")
        self.assertEqual([entry for entry in self.touched() if entry[1]], [("tap", f"Paragraph {n}") for n in (30, 3, 40)])

    def test_to_a_text_that_is_nowhere(self):
        self.do("scroll down 2")
        self.assertIn("nowhere", self.fails("NOT_FOUND", "scroll to Paragraph 77"))
        self.assertEqual(self.iphone.page, "Terms")
        self.assertIn("nowhere", self.fails("NOT_FOUND", "open Settings; tap Wi-Fi; scroll to Paragraph 77"), "this page has only one screen")

    def test_a_sheet_does_not_close_while_a_text_at_its_top_is_looked_for(self):
        self.iphone._home()
        self.do("open Shop; tap Terms; scroll to Terms")
        self.assertEqual((self.iphone.page, self.iphone.below), ("Terms", ["Shop"]))
        self.do("scroll down; scroll to Paragraph 2")
        self.assertEqual(self.iphone.page, "Terms")

    def test_the_second_of_two_equal_texts(self):
        self.iphone._go("General")
        self.settle()
        self.assertAlmostEqual(self.do("scroll to Edit nth=2").target.y, FIRST + 5.5 * ROW, delta=6)

    def test_the_first_gesture_on_a_fresh_page_may_get_lost(self):
        self.iphone.stiff = 1
        self.assertEqual(self.do("scroll down").text, "")
        self.iphone.stiff = 1
        self.do("scroll to Paragraph 38")


class Closing(Case):
    """«close»: the card of one app, out of the app switcher."""

    def open(self, *apps):
        for app in apps:
            self.do(f"open {app}")
        self.settle(1)
        self.iphone.log.clear()

    def closed(self):
        return [entry for entry in self.iphone.log if entry[0] in ("closes", "puts back", "start")]

    def test_the_one_with_this_name(self):
        self.open("Settings", "Shop", "Contacts")
        out = self.do("close Shop")
        self.assertEqual((out.text, out.changed, self.closed()), ("«Shop» is closed", True, [("closes", "Shop")]))
        self.assertEqual((self.iphone.page, list(self.iphone.cards)), ("Home", ["Settings", "Contacts"]))
        self.assertEqual(self.do("close settings; close Contacts").text, "«Contacts» is closed")  # the last one leads home
        self.assertEqual((self.iphone.page, self.iphone.cards), ("Home", {}))

    def test_an_app_far_to_the_left(self):
        self.open("Settings", "Shop", "Contacts", "Books", "Notes")
        with mock.patch("mirrorhand.phone.CARDS", 1):
            self.assertTrue(self.do("close Settings").text.endswith("no app seen in the app switcher is called «Settings», only «Notes»"))
        self.assertEqual(self.do("close Settings").text, "«Settings» is closed")
        self.assertEqual(self.closed(), [("closes", "Settings")])

    def test_the_one_in_front(self):
        self.open("Settings", "Shop")
        self.assertEqual((self.do("close").text, self.closed()), ("«Shop» is closed", [("closes", "Shop")]))
        self.assertIn("no app is in front, so nothing was closed; say which one: close Notes", self.fails("BAD_STEP", "close"))
        self.assertEqual(list(self.iphone.cards), ["Settings"])

    def test_nothing_else_is_closed_if_it_is_not_open(self):
        self.open("Chess Clock", "Shop")
        text = self.do("close Chess").text
        self.assertRegex(text, "^nothing was closed, because no app seen in the app switcher is called «Chess», only «Shop», «Chess Clock»$")
        self.assertEqual((self.closed(), self.iphone.page), ([], "Home"))
        self.assertIn("nothing was closed", self.do("close Clock").text)  # all that is left of the other name at the edge
        self.assertEqual(self.closed(), [])
        self.iphone.cards.clear()
        self.assertTrue(self.do("close Chess").text.endswith("is called «Chess»"))

    def test_a_page_that_says_too_little_about_its_app(self):
        self.open("Settings", "Cinema")
        self.iphone.films["Cinema"] = ()
        with mock.patch("mirrorhand.cards.front", return_value=None):
            self.assertIn("say which one: close \"Cinema\"", self.fails("AMBIGUOUS", "close"))
            self.iphone._go("Shop", "fade")
            self.settle()
            with mock.patch("mirrorhand.cards.names", return_value=[]):
                self.assertTrue(self.fails("AMBIGUOUS", "close").endswith("nothing was closed: look"))  # no other app as an example
        self.assertEqual(self.closed(), [])

    def test_the_finger_puts_a_card_back_that_is_not_the_right_one(self):
        self.open("Settings", "Shop")
        self.iphone.mixes = True
        self.assertIn("did not take along the card «Shop» alone, so it put it back and nothing was closed: look", self.fails("NO_EFFECT", "close Shop"))
        self.assertEqual((self.closed(), self.iphone.page), ([("puts back", "Settings")], "Home"))

    def test_a_card_that_comes_back(self):
        self.open("Settings", "Shop")
        self.iphone.clings = 1
        self.assertEqual((self.do("close Shop").text, self.closed()), ("«Shop» is closed", [("puts back", "Shop"), ("closes", "Shop")]))
        self.iphone.clings = 2
        self.assertIn("came back twice, so the app is still open: look", self.fails("NO_EFFECT", "close Settings"))
        self.assertEqual((list(self.iphone.cards), self.iphone.page), (["Settings"], "Home"))

    def test_on_its_side_and_without_an_app_switcher(self):
        self.open("Shop")
        self.iphone.turn("left")
        self.settle(1)
        self.assertIn("nothing was closed: home", self.fails("LANDSCAPE", "close Shop"))
        self.iphone.turn("")
        self.settle(1)
        self.iphone.dead = True
        self.assertIn("the app switcher did not open, so nothing was closed: look", self.fails("NO_EFFECT", "close Shop"))
        self.assertEqual(self.closed(), [])

    def test_the_person_is_asked_before_and_may_say_no(self):
        self.open("Settings", "Shop")
        asked = []

        def refuse(step, element, screen, agreed):
            asked.append((step.source, element and element.text))
            raise PhoneError("REFUSED", "the person said no")

        self.phone.check = refuse
        self.fails("REFUSED", "close")
        self.assertEqual(self.iphone.page, "Shop")  # asked about the page, before the app switcher opens
        self.fails("REFUSED", "close Settings")
        self.assertEqual((asked, self.closed(), self.iphone.page), ([("close", None), ("close Settings", "Settings")], [], "Home"))

    def test_what_happens_while_the_person_is_being_asked(self):
        self.open("Settings", "Shop")
        asked = []

        def yes(step, element, screen, agreed):
            asked.append((element.text, agreed))
            return agreed or self.settle(1) or "yes"

        self.phone.check = yes
        self.assertEqual(self.do("close Settings").text, "«Settings» is closed")
        self.assertEqual(asked, [("Settings", None), ("Settings", "yes")])  # once more after the yes: it counts for what is still there
        self.phone.check = lambda *what: None  # nobody had to be asked
        self.assertEqual(self.do("close Shop").text, "«Shop» is closed")

        def gone(*what):
            self.iphone.cards.pop("Books")
            return self.settle(1) or "yes"

        for check, code, says in ((gone, "NOT_FOUND", "is no longer there, so nothing was closed: look"),
                                  (lambda step, element, screen, agreed: None if agreed else "yes", "CHANGED", "a yes does not count")):
            self.phone.check = None
            self.open("Settings", "Books")
            self.phone.check = check
            self.assertIn(says, self.fails(code, "close Books"))
            self.assertEqual(self.closed(), [])


class Reading(Case):
    """«read all»: a whole page in one call."""

    def at(self, page, offset=0):
        self.iphone._go(page)
        self.iphone.offset[page] = offset
        self.settle(1.5)

    def test_every_word_once_and_where_it_began_and_ended(self):
        self.at("Story")
        head, *texts = self.do("read all").text.split("\n")
        self.assertRegex(head, "^from «Story» to «Part 10: .+»: this is the end of the page$")
        self.assertEqual([text for text in texts if text.startswith("Part")], STORY)
        self.assertEqual(texts[-3:], ["Today", "Library", "Profile"])  # the bar at the lower edge comes once
        self.assertEqual((self.touched(), self.iphone.page), ([], "Story"))
        self.assertAlmostEqual(self.iphone.offset["Story"], self.iphone._end(), delta=1)
        self.assertIsNone(self.phone.do(parse("read all")[0]).changed)  # it has only looked

    def test_and_back_again(self):
        """Terms is a sheet: pulled down at its top it would close."""
        for offset in 0, 420:
            self.at("Terms", offset)
            head, *texts = self.do("read the whole page and back").text.split("\n")
            self.assertIn("this is the end of the page; back where it began", head)
            self.assertEqual(texts[-1], "Paragraph 40")
            self.assertEqual(len(texts), len(set(texts)))
            self.assertEqual((self.touched(), self.iphone.page), ([], "Terms"))
            self.assertAlmostEqual(self.iphone.offset["Terms"], offset, delta=5)

    def test_a_page_without_an_end_ends_after_the_time_it_may_take(self):
        self.at("Feed")
        text, seconds = self.timed(lambda: self.do("read all t=6").text)
        head, *texts = text.split("\n")
        self.assertLess(seconds, 8)
        self.assertRegex(head, "stopped after 6 s, it goes on below; write: read all$")
        more = self.do("read all t=6").text.split("\n")[1:]
        numbers = [int(re.match(r"Post (\d+)", text)[1]) for text in texts + more if text.startswith("Post")]
        self.assertEqual(sorted(set(numbers)), list(range(1, max(numbers) + 1)))  # nothing is missing between the two
        self.at("Feed")
        head = self.do("read all back t=8").text.split("\n")[0]
        self.assertRegex(head, "it goes on below; back where it began; write: scroll to .+; read all$")
        self.assertAlmostEqual(self.iphone.offset["Feed"], 0, delta=5)
        self.assertEqual([step.name for step in parse(head.partition("write: ")[2])], ["scroll", "read"])

    def test_a_long_page_ends_after_so_many_characters(self):
        self.at("Feed")
        with mock.patch("mirrorhand.phone.MOST", 400):
            head, *texts = self.do("read all").text.split("\n")
        self.assertRegex(head, r"stopped after \d+ characters, it goes on below; write: read all$")
        self.assertLess(len("\n".join(texts)), 900)

    def test_a_page_that_changes_meanwhile(self):
        self.at("Story")
        self.clock.later(1.5, lambda: self.iphone._go("Reminders"))
        head, *texts = self.do("read all back").text.split("\n")
        self.assertRegex(head, "stopped, because the page has changed meanwhile; the page does not stand where it began; write: look$")
        self.assertTrue(STORY[0] in texts and "Milk" not in texts)
        self.assertEqual(self.touched(), [])

    def test_when_it_does_not_get_back(self):
        self.at("Terms", 420)
        roll, limits = self.phone._roll, iter(range(100))

        def stuck(units):
            return roll(units) if units > 0 else next(limits) > 100

        with mock.patch.object(self.phone, "_roll", stuck):
            self.assertIn("the end of the page; the page does not stand where it began", self.do("read all back").text)
        self.at("Terms", 420)

        def too_far(units):
            return roll(units if units > 0 else 1.3 * units)

        with mock.patch.object(self.phone, "_roll", too_far):
            self.assertIn("the page does not stand where it began", self.do("read all back").text)

    def test_what_is_missing_on_the_way_back_is_made_up_for(self):
        self.at("Terms", 420)
        roll = self.phone._roll
        for share, says in (.95, "back where it began"), (.8, "the page does not stand where it began"), (.4, "the page does not stand where it began"):
            with mock.patch.object(self.phone, "_roll", lambda units, share=share: roll(units if units > 0 else share * units)):
                self.assertIn(says, self.do("read all back").text)
            self.at("Terms", 420)

    def test_what_was_read_does_not_get_lost_when_the_call_ends(self):
        self.at("Story")
        self.phone.meanwhile, end = mock.Mock(), self.clock.perf_counter() + 2.5

        def over():
            if self.clock.perf_counter() > end:
                raise PhoneError("TIME_IS_UP", "a call may take 60 s")

        self.phone.meanwhile = over
        head, *texts = self.do("read all").text.split("\n")
        self.assertRegex(head, "stopped, because the call has no more time; write: read all$")
        self.assertIn(STORY[0], texts)
        self.fails("TIME_IS_UP", "read all")  # nothing has been read yet

    def test_the_person_ends_it(self):
        self.at("Feed")
        person = self.stand.person()
        self.addCleanup(person.close)
        self.clock.later(2, person.touch)
        self.fails("HUMAN_IN_CONTROL", "read all")
        person.say("resume")

    def test_what_is_hidden_stays_hidden(self):
        self.at("Terms")
        self.phone.veil = lambda screen: replace(screen, elements=tuple(replace(e, text=e.text.replace("Paragraph 3", "[hidden]")) for e in screen.elements))
        text = self.do("read all").text
        self.assertNotIn("Paragraph 3", text)
        self.assertIn("[hidden]9", text)

    def test_an_empty_page_and_one_in_landscape(self):
        self.at("Empty")
        self.assertIn("this is the end of the page", self.do("read all").text)
        self.iphone.turn("right")
        self.iphone.assistive = True
        self.at("Terms")
        texts = self.do("read all").text.split("\n")[1:]
        self.assertGreaterEqual(len([text for text in texts if text.startswith("Paragraph")]), 38)  # its title is drawn far too low and hides one or two
        self.assertTrue(texts[-1].endswith("40"), texts[-1])
        self.assertEqual(self.touched(), [])


class Keyboard(Case):
    def setUp(self):
        super().setUp()
        self.iphone._go("Notes")
        self.settle()

    def test_typing_and_reading_back(self):
        out = self.do('tap 250 300; type Grüezi, 3 "Äpfel" für 4.50 (bitte)!')
        self.assertEqual((out.text, self.iphone.notes), ("", 'Grüezi, 3 "Äpfel" für 4.50 (bitte)!'))
        self.do("clear")
        self.assertEqual(self.iphone.notes, "")
        text = "A text that is so long that it goes on in the next line and also in the one after that, up to here."
        self.assertEqual((self.do(f"type {text}").text, self.iphone.notes), ("", text))

    def test_a_touch_that_makes_a_field_active_says_so(self):
        """Nothing but the cursor shows it. A small model that heard «nothing changed» never wrote a word."""
        out = self.do("tap 250 300")
        self.assertEqual((out.text, out.changed, self.phone.writes), (WRITES, True, True))
        self.assertEqual((self.do("type Milk").text, self.phone.writes), ("", False))
        self.assertEqual([self.do("tap 250 25").changed for _ in range(6)], [False] * 6)  # the cursor goes on blinking and proves nothing now

    def test_a_new_line_is_typed_with_shift_so_that_no_chat_sends(self):
        """In a chat Enter alone sends what stands there: half of the text."""
        self.iphone.chat = True
        self.do('open Notes; tap 250 300; type "See you\\nat 8"')
        self.assertEqual(self.iphone.notes, "See you\nat 8")
        self.assertNotIn("sent", [what for what, _ in self.touched()])
        self.do("key enter")
        self.assertEqual((self.touched(), self.iphone.notes), ([("sent", "See you\nat 8")], ""))

    def test_even_the_smallest_text_that_was_typed_was_typed(self):
        """Nobody sees a single full stop. Whoever hears that it was not typed types it once more."""
        self.do("tap 250 300")
        for text in ".", " ", "i", ",", "l", "1":
            self.do(f'type "{text}"')
        self.assertEqual(self.iphone.notes, ". i,l1")

    def test_what_iphone_or_pc_have_made_of_it(self):
        self.iphone.corrects = {"Helo": "Hello", "wrld": "world"}
        self.do("tap 250 300")
        self.assertIn("«Hello world", self.do("type Helo wrld ,").text)
        self.do("clear")
        self.iphone.jam = 1.0
        said = self.do("type abcdefg").text
        self.assertNotEqual(self.iphone.notes, "abcdefg", "a key was held for too long, and iOS has repeated it")
        self.assertTrue(self.iphone.notes in said or "twice" in said, (self.iphone.notes, said))

    def test_without_an_active_field_it_says_so(self):
        self.assertIn("tap it first", self.fails("NOT_TYPED", "type Hello"))
        self.assertIn("日", self.fails("NOT_TYPED", "tap 250 300; type Hello 日本"))
        self.assertEqual(self.iphone.notes, "", "all of it or nothing")

    def test_emptying_a_field(self):
        self.assertIn("nothing to delete", self.do("clear").text)
        out = self.do("tap 250 300; type Hello; clear")
        self.assertEqual((out.text, out.changed, self.iphone.notes), ("", True, ""))
        self.iphone.notes, self.iphone._write = "stays", lambda text: setattr(self.iphone, "selected", False)
        self.addCleanup(self.iphone.__dict__.pop, "_write")
        self.settle()
        self.assertIn("does not go away", self.fails("NO_EFFECT", "clear"))

    def test_emptying_a_long_text_of_which_only_the_two_handles_are_seen(self):
        for self.iphone.pale in False, True:
            self.do("tap 250 300; type " + "A text that goes on in the next line and also in the one after that. " * 3 + "Then it ends; clear")
            self.assertEqual(self.iphone.notes, "")

    def test_a_list_whose_rows_the_same_keys_mark_is_not_emptied(self):
        self.iphone._go("Reminders")
        self.settle()
        self.assertIn("not a text", self.fails("NO_EFFECT", "clear"))
        self.assertEqual(len(self.iphone.order), 4)

    def test_without_a_field_there_is_no_keyboard_to_show(self):
        self.do("open Settings")
        self.assertEqual(self.do("key keyboard").text, "nothing changed")

    def test_pasting(self):
        self.assertIn("clipboard", self.fails("NOT_AVAILABLE", "tap 250 300; paste 日本"))
        self.phone.paste = lambda text: setattr(self.iphone, "clipboard", text)
        self.do("paste Zürich")
        self.assertEqual(self.iphone.notes, "Zürich")

    def test_pressing_a_key(self):
        self.do("tap 250 300; type ab; key backspace")
        self.assertEqual(self.iphone.notes, "a")
        self.assertEqual(self.do("key up").text, "nothing changed")
        for shown in True, False:
            self.assertEqual((self.do("key keyboard").text, self.iphone.board, self.iphone.notes), ("", shown, "a"))
        self.iphone.jam = 0.7
        self.assertIn("twice", self.do("key x").text)
        self.assertEqual(self.iphone.notes[:2], "ax")


class Around(Case):
    def test_home_from_an_app_the_search_and_the_app_switcher(self):
        for way in "open Settings", "key cmd+space", "open Settings; key cmd+space", "apps":
            self.do(way)
            self.do("home")
            self.assertEqual((self.iphone.page, self.iphone.search), ("Home", None), way)
        self.assertEqual(self.do("home").text, "")

    def test_home_that_does_not_lead_there_says_so(self):
        self.do("open Settings")
        self.iphone.dead = True
        for spec in "home", "apps":
            self.assertEqual(self.do(spec).text, "nothing changed")

    def test_the_open_apps(self):
        self.assertEqual(self.do("open Settings; apps").text, "")
        self.assertEqual(self.iphone.page, "Open apps")

    def test_back_by_the_arrow(self):
        out = self.do("open Settings; tap Wi-Fi; back")
        self.assertEqual((out.text, self.touched()[-1], self.iphone.page), ("", ("tap", "back"), "Settings"))

    def test_back_by_a_swipe_which_sometimes_slips(self):
        for slips in 0, 1:
            self.iphone.below, self.iphone.page, self.iphone.slips = ["Home", "Settings"], "Safari", slips  # which shows no arrow
            self.settle()
            self.do("back")
            self.assertEqual((self.iphone.page, self.iphone.below, self.iphone.slips), ("Settings", ["Home"], 0), f"{slips} slips")
        self.assertEqual(self.touched(), [], "nothing was tapped")

    def test_back_between_two_pages_with_next_to_nothing_on_them(self):
        """Whoever does not notice the first swipe goes back twice."""
        self.iphone.below, self.iphone.page = ["Home", "Slow"], "Empty"
        self.settle()
        self.assertEqual((self.do("back").text, self.iphone.page), ("", "Slow"))

    def test_back_by_the_only_symbol_at_the_top_left(self):
        self.do("open Music; tap Now playing; back")
        self.assertEqual(self.iphone.page, "Music")

    def test_where_no_way_leads_back(self):
        self.assertEqual(self.do("open Settings; back").text, "nothing changed")
        self.do("open Shop; tap Terms; back")
        self.assertEqual(self.iphone.page, "Terms", "a sheet does not close by itself")


class Opening(Case):
    def test_an_app_on_the_home_screen_in_front(self):
        out = self.do("open Settings")
        self.assertEqual((out.text, out.target.text, self.iphone.page), ("", "Settings", "Settings"))
        self.assertEqual(self.touched(), [("tap", "Settings")])

    def test_any_other_app_over_the_search(self):
        for name in "Chess", "Chess Clock", "Notes":
            self.do(f"open {name}")
            self.assertEqual((self.iphone.page, self.iphone.search), (name, None))
        self.assertEqual(self.iphone.notes, "")

    @unittest.expectedFailure
    def test_an_app_whose_name_is_a_single_letter(self):
        """The recognition of Windows does not see it below its icon."""
        self.do("open X")
        self.assertEqual(self.iphone.page, "X")

    def test_a_row_of_apps_to_share_with_is_no_home_screen(self):
        self.iphone._go("Share")
        self.settle()
        self.do("open Notes")
        self.assertEqual((self.iphone.page, self.touched()), ("Notes", [("tap", "Notes")]))

    def test_an_app_that_another_name_contains(self):
        self.assertEqual((self.do("open Maps").text, self.iphone.page), ("opened «Google Maps»", "Google Maps"))

    def test_an_app_in_the_list_behind_an_hourglass(self):
        """Its time is up, so the first hit is a page of the settings."""
        self.do("open Calculator")
        self.assertEqual(self.iphone.page, "Calculator")

    def test_the_first_hit_with_an_hourglass(self):
        """At night, during the downtime of Screen Time, almost every app has one."""
        self.iphone.closed = "Chess",
        self.do("open Chess")
        self.assertEqual((self.iphone.page, self.touched()), ("Chess", [("tap", "Chess")]))

    def test_the_name_of_an_app_that_begins_with_one_sign(self):
        for text, name in (("X Notes", "Notes"), ("× Notes", "Notes"), ("8 Notes", "8 Notes"), ("A Notes", "A Notes"), ("Notes", "Notes"), ("X", "X")):
            self.assertEqual(phone._on_time(text), name)

    def test_the_exact_name_comes_first(self):
        lines = [Line(100.0 * n, 0.0, 80.0, 10.0, text, ()) for n, text in enumerate(("X Chess", "Chess"))]
        there = types.SimpleNamespace(names=(0, 0, 1, 1), icon=30.0, side=60.0)
        with mock.patch.object(self.phone, "_query", lambda: there), mock.patch.object(phone.ocr, "read", lambda *_: lines), \
                mock.patch.object(phone.spotlight, "is_tile", lambda *_: True):
            self.assertEqual(self.phone._first(["Chess"]).x, 140.0)
            del lines[1]
            self.assertEqual(self.phone._first(["Chess"]).x, 40.0)

    def test_an_english_name_is_learned_once_for_all(self):
        self.do("open Weather")
        self.assertEqual((self.iphone.page, json.loads((store.home() / "apps.json").read_text("utf-8"))), ("Wetter", {"weather": "Wetter"}))
        self.iphone.reset()
        self.settle()
        other = self.stand.phone()
        self.addCleanup(other.link.close)
        _, seconds = self.timed(lambda: other.do(parse("open Weather")[0]))
        self.assertEqual(self.iphone.page, "Wetter")
        self.assertLess(seconds, 2.5)

    def test_an_english_name_that_has_changed_since_is_learned_anew(self):
        """After the iPhone has got another language."""
        store.save("apps.json", {"weather": "Météo", "chess": "Échecs"})
        self.do("open Weather")
        self.assertEqual(self.iphone.page, "Wetter")
        self.do("open Chess")
        self.assertEqual(self.iphone.page, "Chess")

    def test_an_app_that_is_not_installed(self):
        self.assertIn("no app «Threema»", self.fails("NOT_FOUND", "open Threema"))
        self.settle()
        self.assertEqual((self.iphone.page, self.iphone.search), ("Home", None))
        self.assertIn("cinema online", self.fails("NOT_FOUND", "open Cinma"), "what the web offers is no app")
        self.assertEqual(self.touched(), [], "above all it does not open the App Store")

    def test_while_the_search_is_open_already(self):
        for before in "key cmd+space", "open Settings":  # that app has a field of its own at the same place
            self.do(before)
            self.do("open Chess")
            self.assertEqual(self.iphone.page, "Chess")

    def test_a_search_that_opens_later_than_expected_is_not_closed_again(self):
        """The keys that open it close it as well."""
        def late():
            if self.iphone.search is not None:
                end()
                self.iphone.stall = self.clock.perf_counter() + 1.1

        end = self.clock.every(0.01, late)
        self.do("open Chess")
        self.assertEqual(self.iphone.page, "Chess")

    def test_the_same_app_again_while_its_icon_still_shines_through_the_search(self):
        """The search opens with the last text, and iOS has the hits at once. A touch where the icon stood before would open another hit."""
        for _ in range(2):
            self.do("open Settings; open Shop")  # the search field of Settings looks like that of the search, so the way leads over the home screen
            self.assertEqual((self.iphone.page, self.touched()[-1]), ("Shop", ("tap", "Shop")))
            self.do("home")

    def test_while_the_search_still_has_the_last_text(self):
        self.iphone.sought = "calendar"
        self.do("open Chess")
        self.assertEqual(self.iphone.page, "Chess")

    def test_when_letters_get_lost_it_types_again_and_opens_no_suggestion_for_the_web(self):
        for lost, app in (1, "Chess"), (2, "Cinema"):  # in the first try, and in the second one too
            self.iphone.loses = lost
            self.do(f"open {app}")
            self.assertEqual((self.iphone.page, self.iphone.loses, self.touched()), (app, 0, [("tap", app)]))
            self.do("home")
        self.iphone.loses = 3  # nor does it give in after the last one
        self.assertIn("online", self.fails("NOT_FOUND", "open Wetter"))
        self.assertEqual((self.iphone.page, self.touched()), ("Home", []))

    def test_while_a_question_swallows_the_keys(self):
        self.iphone.ask(*QUESTION)
        self.settle()
        self.assertIn("answer", self.fails("NO_SEARCH", "open Chess"))
        self.assertEqual((self.iphone.log, self.iphone.asks), ([], QUESTION))

    def test_an_app_that_begins_with_its_video_is_open(self):
        self.addCleanup(self.iphone.films.clear)
        self.iphone.films["Shop"] = self.iphone.films["Chess"] = 1280, 720
        for app in "Shop", "Chess":  # on the home screen, and only in the search
            self.do(f"home; open {app}")
            self.assertEqual(self.iphone.page, app)
            self.fails("VIDEO_ONLY", "look")

    def test_when_a_touch_gets_lost(self):
        for name in "Settings", "Chess", "Calculator":
            self.iphone.numb = 1
            self.do(f"open {name}")
            self.assertEqual(self.iphone.page, name)
            self.do("home")

    def test_when_nothing_opens_it_says_so_and_closes_the_search(self):
        for name in "Settings", "Chess":
            self.iphone.numb = 9
            self.assertIn(name, self.fails("NOT_OPENED", f"open {name}"))
            self.settle()
            self.assertEqual((self.iphone.page, self.iphone.search), ("Home", None))

    def test_when_a_busy_pc_makes_a_long_press_out_of_the_touch(self):
        self.iphone.jam = 0.6
        self.do("open Settings")
        self.assertEqual((self.iphone.page, self.touched()), ("Settings", [("hold", "Settings"), ("tap", "Settings")]))

    def test_the_name_never_lands_anywhere_but_in_the_search(self):
        """Not in the chat behind it, not even if the search closes before the second try."""
        def closes():
            if self.iphone.search:
                end()
                self.clock.later(0.2, lambda: setattr(self.iphone, "search", None))

        self.iphone._go("Notes")
        self.settle()
        self.iphone.focus, self.iphone.loses = True, 1
        end = self.clock.every(0.02, closes)
        self.fails("NO_SEARCH", "open Chess Clock")
        self.assertEqual((self.iphone.page, self.iphone.notes), ("Notes", ""))

    def test_a_web_address(self):
        self.do("open www.example.org/a")
        self.assertEqual((self.iphone.page, self.touched()[-1]), ("Safari", ("load", "www.example.org/a")))
        self.assertEqual(self.do("open example.net").text, "")
        self.assertEqual(self.touched()[-1], ("load", "example.net"))

    def test_a_web_address_that_the_page_before_has_in_it(self):
        self.do("open example.net/a; open example.net")
        self.assertEqual([name for what, name in self.iphone.log if what == "load"], ["example.net/a", "example.net"])

    def test_web_addresses_of_every_length(self):
        for more in "", "/", "/a-long-way", "/a-long-way/to", "/a-long-way/to.", "/library/of/many/pages/and/even/more/of/them.html":
            self.do(f"open www.example.org{more}")
            self.assertEqual(self.touched()[-1], ("load", f"www.example.org{more}"))

    def test_an_address_is_never_opened_with_a_mistake_in_it(self):
        self.do("open Safari")
        self.iphone.corrects = {}
        self.iphone.jam = 1.0
        self.do("open example.net")
        self.assertEqual([name for what, name in self.iphone.log if what == "load"], ["example.net"])

    def test_an_address_that_never_arrives_whole_is_not_opened(self):
        def loses():
            if self.iphone.typing and self.iphone.search is None:  # only in the field of Safari
                self.iphone.loses = 1

        end = self.clock.every(0.002, loses)
        self.addCleanup(end)
        self.assertRegex(self.fails("NOT_OPENED", "open example.net"), "«exmple.net».+ press enter")  # the recognition may be wrong
        said = self.fails("NOT_OPENED", "open exa.example.net/library/of/pages/a.html")
        self.assertIn("«ex.example.net", said, "only its end is right")
        self.assertNotIn("enter", said, "only the first part stands there")
        self.assertNotIn("load", [what for what, _ in self.iphone.log])
        end()
        self.iphone.loses = 0
        self.do("open example.org")  # what is left in the field from before does not become a part of it
        self.assertEqual(self.touched()[-1], ("load", "example.org"))

    def test_an_address_that_nobody_has_typed_is_not_reported_as_read(self):
        with mock.patch.object(self.iphone, "_take_address"):  # the page says «Welcome to example.com»
            self.assertIn("does not take", self.fails("NOT_OPENED", "open example.com"))

    def test_safari_that_does_not_take_an_address(self):
        self.iphone.started = {}
        self.do("open Safari")
        self.iphone.ask(*QUESTION)
        self.settle()
        self.fails("NO_SEARCH", "open example.net")
        self.assertNotIn("load", [what for what, _ in self.iphone.log])


class OtherIPhones(unittest.TestCase):
    """The narrower a screen, the larger everything is in units of its width. And since iOS 27 the search has stood at the top as well."""

    def test_the_whole_way_on_every_width(self):
        for model, told, top in [("iPhone17,3", True, 0), ("iPhone17,1", False, 0), ("iPhone17,2", True, 78), ("iPhone14,6", True, 0)]:
            clock = Clock()
            with self.subTest(model), contextlib.closing(Stand(clock=clock, model=model, told=told)) as stand:
                iphone, phone = stand.iphone, stand.phone()
                self.addCleanup(phone.link.close)
                iphone.top = top
                clock.sleep(0.5)
                if model == "iPhone14,6":  # its screen has the shape of a video
                    iphone._go("Safari")
                    iphone.turn("left")
                    clock.sleep(1)
                    phone.do(parse("look")[0])
                    iphone.turn("")
                    clock.sleep(1)
                    phone.do(parse("home")[0])
                for spec, page in [("open Settings", "Settings"), ("tap Wi-Fi", "Wi-Fi"), ("set \"Wi-Fi enabled\" off", "Wi-Fi"), ("back", "Settings"),
                                   ("open Chess", "Chess"), ("open Calculator", "Calculator"), ("home", "Home")]:
                    with clock.at_most(MOST):
                        phone.do(parse(spec)[0])
                    self.assertEqual((iphone.page, iphone.search), (page, None), spec)
                self.assertFalse(iphone.switches["Wi-Fi enabled"])


class Looking(Case):
    def test_a_list_only_the_texts_and_where_something_is(self):
        self.do("open Settings; tap Wi-Fi")
        seen = self.do("look").text
        for name in "Home network", "Guest network", "Coffee House":
            self.assertRegex(seen, rf"\d+\W+{name}")
        self.assertNotIn("Guest network", self.do("look").text, "the second time only what is new")
        self.assertEqual(self.do(f"look 0 {FIRST + 2 * ROW} 500 {FIRST + 3 * ROW}").text.count("\n"), 0)
        self.assertEqual(self.do(f"read 0 {FIRST + 2 * ROW} 500 {FIRST + 4 * ROW}").text, "Guest network\nCoffee House")
        self.assertRegex(self.do("find Coffee House").text, r"^«Coffee House» at \d+ 34\d$")
        self.assertEqual(self.do("find Tea room").text, "«Tea room» is not on the screen")

    def test_an_icon_gets_its_name_for_good(self):
        self.do("open Shop")
        number = re.search(r"(\d+)\W+icon", self.do("look").text)[1]
        self.do(f"name {number} Sales; tap Sales")
        self.assertEqual(self.touched()[-1], ("tap", "chart"))
        other = self.stand.phone()
        self.addCleanup(other.link.close)
        self.assertIn("Sales", other.do(parse("look")[0]).text)
        self.fails("NO_ICON", "name 999 Nothing")

    def test_steps_that_belong_to_somebody_else(self):
        for spec in "skill Something", "help":
            self.fails("BAD_STEP", spec)

    def test_every_step_is_known(self):
        self.assertEqual([name for name in STEPS if not hasattr(self.phone, f"_do_{name}")], ["skill", "status", "connect", "pause", "help"])


class Asking(Case):
    """Whoever uses the phone can hide things and refuse steps."""

    def setUp(self):
        super().setUp()
        self.asked = []

    def allow(self, step, element, screen, agreed=None):
        self.asked.append((step.source, element and element.text))

    def agree(self, meanwhile=lambda: None):
        """A person who says yes to what the screen says. meanwhile() happens while they think about it."""
        def check(step, element, screen, agreed=None):
            if agreed:
                return agreed if screen.texts()[1:] == agreed else None  # the first is the clock
            self.allow(step, element, screen)
            meanwhile()
            return screen.texts()[1:]

        return check

    def refuse(self, step, element, screen, agreed=None):
        self.allow(step, element, screen)
        raise PhoneError("REFUSED", "the person does not want it")

    def test_nothing_is_touched_or_typed_against_a_no(self):
        self.iphone._go("Shop")
        self.settle()
        self.phone.check = self.refuse
        for spec in ("tap Buy", "hold Buy", "double Buy", "tap 250 346", "drag Buy to Terms", "pinch out Buy", "swipe 1 500 400 500", "flick up", "type a",
                     "clear", "key enter"):
            self.fails("REFUSED", spec)
        self.assertEqual(self.touched(), [])
        self.assertEqual([seen for _, seen in self.asked], ["Buy"] * 6 + [None] * 5)

    def test_the_way_back_is_a_touch_as_well(self):
        for page, seen in ("Wi-Fi", "back"), ("Now playing", ""):
            self.iphone.below, self.iphone.page = ["Home", "Settings"], page
            self.settle()
            self.phone.check, self.asked = self.refuse, []
            self.fails("REFUSED", "back")
            self.assertEqual((self.asked, self.touched()), ([("back", seen)], []))
            self.phone.check = lambda step, *what: self.assertEqual((step.name, step.target.at is None), ("tap", False))
            self.do("back")
            self.assertEqual(self.iphone.page, "Settings")
            self.touched()

    def test_the_answer_may_take_a_while(self):
        """Meanwhile the page goes on moving: then the step is sent to where its target is now, and not at all if it is gone."""
        self.do("open Settings")

        def scrolls(*what):
            self.allow(*what)
            self.iphone.offset["Settings"] = 3 * ROW
            self.settle()

        self.phone.check = scrolls
        self.do("tap General")
        self.assertEqual(self.iphone.page, "General")

        def leaves(*what):
            self.iphone._go("Shop")
            self.settle()

        self.phone.check = leaves
        self.touched()
        self.fails("NOT_FOUND", "tap About")
        self.phone.check = self.agree(lambda: (self.iphone._go("Settings", "fade"), self.settle()))
        self.assertIn("changed", self.fails("CHANGED", f"tap 250 {FIRST + 0.5 * ROW}"))
        self.assertEqual(self.touched(), [])

    def test_a_yes_without_a_target_counts_only_for_the_page_it_was_given_for(self):
        """The enter key sends what stands in the field now, not what the person has read."""
        self.iphone._go("Notes")
        self.settle()
        self.do("tap 250 300; type See you at six")
        self.phone.paste = lambda text: setattr(self.iphone, "clipboard", text)
        for spec in "key enter", "type a", "paste a", "clear":
            self.iphone.notes = "See you at six"
            self.settle()
            self.phone.check = self.agree(lambda: (setattr(self.iphone, "notes", "See you at nine"), self.settle(3)))
            self.fails("CHANGED", spec)
            self.assertEqual(self.iphone.notes, "See you at nine", spec)
            self.phone.check = self.agree(lambda: self.settle(3))  # meanwhile only the cursor blinks
            self.do(spec)
            self.assertNotEqual(self.iphone.notes, "See you at nine", spec)
        self.assertEqual({seen for _, seen in self.asked}, {None})

    def test_after_a_yes_the_screen_is_read_anew(self):
        """What moves all the time does not count as a movement, and the text beside it may have changed all the same."""
        self.iphone._go("Shop", "fade")
        self.settle()

        def changes():
            before = self.phone.eyes.moved
            self.iphone.time = "9:42"
            self.settle(0.5)
            self.phone.eyes.look()
            self.assertEqual(self.phone.eyes.moved, before, "for the eyes nothing has moved")

        self.phone.check = lambda step, element, screen, agreed=None: None if agreed and "9:42" in screen.texts() else agreed or changes() or "yes"
        self.fails("CHANGED", "tap Buy")
        self.assertEqual(self.touched(), [])

    def test_if_a_film_begins_while_the_person_thinks_nothing_is_touched(self):
        self.do("open Settings")
        self.touched()
        self.phone.check = self.agree(lambda: (setattr(self.iphone, "video", (1280, 720)), self.settle()))
        self.fails("VIDEO_ONLY", "tap Wi-Fi")
        self.assertEqual(self.touched(), [])

    def test_what_hides_the_button_after_a_yes_may_go_away_again(self):
        """A notification in front of the arrow that sends a letter."""
        for seconds, code in (4, None), (60, "NOT_FOUND"):
            with self.subTest(seconds):
                self.iphone.reset()
                self.iphone.below, self.iphone.page = ["Home", "Settings"], "Wi-Fi"
                self.settle()

                def comes(seconds=seconds):
                    self.iphone.banner = "Ben Sample", "Lunch at noon?"
                    self.clock.later(seconds, lambda: setattr(self.iphone, "banner", ()))
                    self.settle()

                self.phone.check = self.agree(comes)
                if code:
                    self.fails(code, "tap back")
                    self.assertEqual(self.iphone.page, "Wi-Fi")
                else:
                    self.do("tap back")
                    self.assertEqual(self.iphone.page, "Settings")

    def test_what_is_dragged_is_looked_for_again_if_its_goal_comes_later(self):
        """While the person is being asked the list has become shorter, and with the rest of it other rows come to the top."""
        self.iphone._go("Reminders")
        self.settle()

        def shorter(*what):
            self.allow(*what)
            if len(self.asked) == 1:
                self.iphone.order = ["Milk", "Bread"]
                self.settle(0.7)
                self.clock.later(0.2, lambda: setattr(self.iphone, "order", ["Eggs", "Tea", "Milk", "Bread"]))

        self.do("tap Tea")  # a moment ago, so the page may still be loading
        self.touched()
        self.phone.check = shorter
        self.do("drag Milk to Eggs")
        self.assertEqual(self.touched(), [("drag", "Milk", "Eggs")])

    def test_over_a_film_it_looks_again_too(self):
        """There something moves all the time, so that alone does not say that the page is still the same."""
        self.do("open Cinema")
        self.touched()
        self.phone.check = lambda *what: (self.iphone._go("Shop"), self.settle())
        self.fails("NOT_FOUND", "tap Skip intro")
        self.assertEqual(self.touched(), [])

    def test_what_is_hidden_never_leaves(self):
        self.phone.veil = lambda screen: replace(screen, elements=tuple(replace(e, text=e.text.replace("Home network", "[hidden]")) for e in screen.elements))
        self.do("open Settings; tap Wi-Fi")
        said = [self.do(spec).text for spec in ("look", "read", "find hidden", "find Home network")]
        self.assertNotIn("Home network\n", "\n".join(said[:3]))
        self.assertIn("[hidden]", said[1])
        self.assertNotIn("Home network", self.fails("NOT_FOUND", "tap Home net"))
        self.assertIn("Home network", " ".join(self.phone.bare.texts()))


class Blind(Case):
    def test_nothing_is_ever_touched_without_a_live_picture(self):
        self.iphone.locked = True
        self.settle(0.5)
        self.iphone.publisher.tell(state=LOST)
        for spec in "tap 250 300", "tap Settings", "type a", "key enter", "home", "back", "scroll down", "open Settings", "swipe 1 2 3 4", "look":
            self.fails("NO_PICTURE", spec)
        with self.assertRaises(PhoneError) as e:
            self.phone.at_home()  # neither yes nor no
        self.assertEqual(e.exception.code, "NO_PICTURE")
        self.assertEqual((self.iphone.log, self.iphone.page), ([], "Home"))

    def test_pictures_that_come_late(self):
        """The effect is waited for a little longer as long as not even an unchanged picture has come."""
        self.do("look")
        self.iphone.stall = self.clock.perf_counter() + 0.9
        self.assertTrue(self.do("tap Settings").changed)

    def test_the_delays_are_those_of_an_iphone(self):
        self.do("look; tap Settings")
        delays = self.phone.delays
        self.assertTrue(15 <= delays["touch"] < 100, delays)
        self.assertTrue(80 <= delays["change"] - delays["touch"] < 300, delays)
        self.assertTrue(200 <= delays["still"] - delays["change"] < 700, delays)
        self.do("look")
        self.assertEqual(self.phone.delays, {})


if __name__ == "__main__":
    unittest.main()
