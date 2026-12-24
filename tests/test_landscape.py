# SPDX-License-Identifier: FSL-1.1-MIT
"""An iPhone on its side: which way it lies, where a finger may touch then, and turning an app. See docs/adr/0043-landscape.md."""

import contextlib
import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import turning
from mirrorhand.model import Element, PhoneError, Screen
from mirrorhand.steps import parse
from tests.iphone import MENUS
from tests.test_phone import Case


class OnItsSide(Case):
    """The picture does not say which way it lies, and a finger that takes one side for the other touches the opposite place."""

    def setUp(self):
        super().setUp()
        self.do("open Shop; tap Terms")
        self.touched()
        self.iphone.assistive = True

    def lie(self, side, page=""):
        if page:
            self.iphone._go(page)
        self.iphone.turn(side)
        self.settle()

    @contextlib.contextmanager
    def tries(self, times, what="_side_by_dot"):
        """So often it has to find out which way it lies. what: «_takes_along» counts the fingers for that."""
        with mock.patch.object(self.phone, what, wraps=getattr(self.phone, what)) as holds:
            yield
        self.assertEqual(holds.call_count, times)

    def test_a_touch_lands_where_the_picture_shows_it(self):
        for side in "left", "right":
            self.lie(side)
            with self.tries(1):
                self.do("tap Paragraph 2; tap 250 162; hold Paragraph 6; double Paragraph 1; scroll to Paragraph 12; tap Paragraph 12")
            self.assertEqual([name for what, name in self.touched() if what != "hold"],
                             ["Paragraph 2", "Paragraph 4", "Paragraph 1", "Paragraph 1", "Paragraph 12"], side)
            self.do("scroll up 2")
            self.phone._lies.forget()

    def test_the_first_finger_presses_nothing_and_puts_the_page_back(self):
        """A sheet at its top would close if it were pulled down and let go."""
        for side, page in ("left", "Terms"), ("right", "Terms"), ("left", "Reminders"), ("right", "Reminders"):
            self.lie(side, page)
            self.phone._lies.forget()
            self.phone._lies.last = "left"
            order, dot = list(self.iphone.order), self.iphone.dot[1]
            with self.tries(1 if side == "left" else 2, "_takes_along"):
                self.phone._find_side(parse("tap Milk")[0])
            self.assertEqual((self.phone._side, self.iphone.page, self.iphone.order), (side, page, order))
            self.assertAlmostEqual(self.iphone.dot[1], dot, delta=40)
            self.assertEqual(self.touched(), [])

    @contextlib.contextmanager
    def shop(self, **places):
        """Wide buttons with these names on the page of Safari, in parts of its width and height."""
        spots, draw = self.iphone._spots, self.iphone._draw_page
        around = {name.replace("_", " "): (x * self.iphone.w - 130, y * self.iphone.h - 22, x * self.iphone.w + 130, y * self.iphone.h + 22)
                  for name, (x, y) in places.items()}

        def drawn(pen, text, box, blink):
            draw(pen, text, box, blink)
            for name, place in around.items():
                box(*place, "#0a7aff", 20)
                text(sum(place[::2]) / 2, sum(place[1::2]) / 2, name, 17, "white", True, "mm")

        def pressed():
            return [(place, name, lambda name=name: self.iphone.log.append(("pressed", name))) for name, place in around.items()] + spots()

        with mock.patch.object(self.iphone, "_draw_page", drawn), mock.patch.object(self.iphone, "_spots", pressed):
            self.settle()
            yield

    def test_the_first_finger_presses_no_button_whatever_else_changes(self):
        """What changes at the same time is no proof, and a wide button is still pressed by a finger that lifts beside the place where it began."""
        for side, height, late in itertools.product(("left", "right"), (0.45, 0.5, 0.55), (0.3, 0.5, 1.2)):
            with self.subTest(side=side, height=height, late=late):
                self.lie(side, "Safari")
                self.phone._lies.forget()
                self.phone._lies.last = turning.other(side)
                self.iphone.address = "example.com"
                with self.shop(Buy_now=(0.12, height)):
                    self.clock.later(late, lambda: setattr(self.iphone, "address", "other.example"))
                    with contextlib.suppress(PhoneError):
                        self.phone._find_side(parse("tap Milk")[0])
                    self.settle(1)
                self.assertEqual(self.touched(), [])

    def test_an_iphone_that_is_turned_while_a_step_only_looks(self):
        """The finger for the opposite point would press «Buy now» instead, and nobody would have been asked about that."""
        self.lie("left", "Safari")
        with self.shop(Buy_now=(0.25, 0.35), Details=(0.75, 0.65)):
            self.do("tap Details")
            self.assertEqual(self.touched()[-1], ("pressed", "Details"))
            self.clock.later(1.5, lambda: self.iphone.turn("right"))
            self.fails("TIMEOUT", 'expect "Nowhere" t=4')
            with contextlib.suppress(PhoneError):
                self.do("tap Details")
            self.settle(1)
            self.assertNotIn(("pressed", "Buy now"), self.touched())

    def test_an_iphone_that_is_turned_while_the_person_is_asked(self):
        self.lie("left")
        self.do("tap Paragraph 2")
        self.touched()

        def check(step, element, screen, agreed):
            self.iphone.turn("right")
            self.settle(1)

        self.phone.check = check
        self.assertIn("look", self.fails("CHANGED", "tap Paragraph 5"))
        self.assertEqual(self.touched(), [])

    def test_a_page_where_nothing_shows_the_side_is_not_touched(self):
        self.lie("right", "Safari")
        self.iphone.assistive = False
        for spec in "tap example.com", "tap 250 100", "swipe 100 100 400 100", "scroll down", "back", "flick left", "pinch out":
            self.assertIn("nothing was pressed: home", self.fails("LANDSCAPE", spec))
        self.iphone.assistive = True
        with mock.patch.object(self.phone, "_harmless", return_value=False), self.tries(0, "_takes_along"):  # a button at the opposite point
            self.fails("LANDSCAPE", "tap example.com")
        self.iphone.dot = 460, 960  # there is no room below it
        self.settle()
        with self.tries(0, "_takes_along"):
            self.fails("LANDSCAPE", "tap example.com")
        self.iphone.assistive = False
        self.do("look")
        self.assertEqual(self.touched(), [])
        self.do("home; open Settings; tap Wi-Fi")  # keys are the same however it lies
        self.assertEqual(self.iphone.page, "Wi-Fi")

    def test_what_the_first_finger_may_have_under_it(self):
        self.lie("left", "Shop")
        self.do("tap Terms")
        self.assertEqual((self.iphone.page, self.touched()), ("Terms", [("tap", "Terms")]))
        x, y = 100, 115
        for kind, height, free in (("text", 9, True), ("button", 50, False), ("button", 12, True), ("switch", 12, False), ("field", 12, False),
                                   ("icon", 9, False)):
            self.phone._raw = Screen((Element(kind, x, y, 100, height, "a"),), self.phone.eyes.height)
            self.assertEqual((self.phone._harmless(x, y), self.phone._harmless(x + 100, y)), (free, True), (kind, height))

    def test_what_moves_by_itself_shows_nothing(self):
        """A message that comes in pushes the others up, just while the finger waits for an effect."""
        self.lie("right")
        with mock.patch.object(self.iphone, "_assisted", return_value=False):  # the finger has none
            self.clock.later(0.5, lambda: self.iphone.offset.update(Terms=130))
            self.fails("LANDSCAPE", "tap Paragraph 5")
        self.assertEqual(self.touched(), [])

    def test_late_pictures_never_lead_to_the_wrong_side(self):
        for assistive, side, late in itertools.product((False, True), ("left", "right"), (0.2, 0.5, 0.9, 1.3, 1.8, 2.5, 3.5)):
            with self.subTest(assistive=assistive, side=side, late=late):
                self.iphone.assistive = assistive
                self.iphone.offset["Terms"] = 0
                self.lie(side)
                self.phone._lies.forget()
                self.phone._lies.last = "left"
                self.iphone.stall = self.clock.perf_counter() + late
                try:
                    self.phone._find_side(parse("tap Paragraph 3")[0])
                except PhoneError as e:
                    self.assertEqual(e.code, "LANDSCAPE")
                    self.assertEqual(self.phone._side, "")
                else:
                    self.assertEqual(self.phone._side, side)
                self.assertEqual(self.touched(), [])
                self.settle(4)

    def test_the_dot_of_assistivetouch_shows_the_side_on_any_page(self):
        self.iphone.assistive = True
        for side, place in itertools.product(("left", "right"), ((460, 540), (40, 300), (460, 740))):
            self.iphone.dot = place
            self.lie(side, "Safari")
            self.phone._lies.forget()
            self.do("tap example.com")
            self.assertEqual(self.touched(), [("tap", "address")], (side, place))
            self.assertAlmostEqual(self.iphone.dot[1], place[1], delta=40)

    def test_how_long_it_counts(self):
        """As long as no picture has changed while nobody looked: whoever turns the iPhone changes the picture, if only on the way."""
        self.lie("right")
        with self.tries(1):
            self.do("tap Paragraph 2; tap Paragraph 3")
            self.settle(50)
            self.do("tap Paragraph 3")
        for between in (lambda: self.settle(121),
                        lambda: self.lie("left"),
                        lambda: self.do("home") and self.lie("right", "Terms")):  # it was upright
            between()
            self.touched()
            with self.tries(1):
                self.do("tap Paragraph 2")
            self.assertEqual(self.touched(), [("tap", "Paragraph 2")])
        person = self.stand.person()
        self.addCleanup(person.close)
        person.touch()
        self.fails("HUMAN_IN_CONTROL", "tap Paragraph 2")  # and may have turned it
        person.say("resume")
        self.settle()
        with self.tries(1):
            self.do("tap Paragraph 2")

    def test_a_point_does_not_count_if_the_page_has_changed_meanwhile(self):
        self.iphone.assistive = True  # its dot shows the side whatever the page does
        for spec in "tap 250 162", "swipe 250 162 250 100":
            self.lie("left")
            self.phone._lies.forget()
            self.clock.later(0.6, lambda: self.iphone.offset.update(Terms=260))
            self.assertIn("look", self.fails("CHANGED", spec))
            self.assertEqual(self.touched(), [])
            self.do("tap Paragraph 9")  # a name is looked for again
            self.assertEqual(self.touched(), [("tap", "Paragraph 9")])
            self.iphone.offset["Terms"] = 0

    def test_an_iphone_that_is_turned_in_the_middle_of_a_step(self):
        self.iphone._go("Safari")
        self.settle()

        def turn():
            self.iphone._go("Terms")
            self.iphone.turn("left")

        self.clock.later(1, turn)  # while the step waits for its target
        self.assertIn("home", self.fails("LANDSCAPE", "tap Paragraph 3"))
        self.assertEqual(self.touched(), [])

        def upright(*way):
            self.lie("")
            self.phone.eyes.settle()
            return False, False

        with mock.patch.object(self.phone, "_takes_along", side_effect=upright) as holds:  # before the finger was down
            self.do("tap Paragraph 3")
        self.assertEqual((holds.call_count, self.touched()), (1, [("tap", "Paragraph 3")]))

    def test_scrolling(self):
        self.lie("right")
        self.do("scroll down 2")
        self.assertAlmostEqual(self.iphone.offset["Terms"], 2 * 0.6 * self.iphone.h, delta=15)
        self.assertIn("scroll up 9", self.fails("NOT_FOUND", "scroll to Paragraph 2"))  # there is no bar with the time that leads to the top
        self.assertEqual(self.touched(), [])
        with mock.patch("tests.iphone.SHEETS", set()):  # as far as we know, no sheet can be pulled down in landscape
            self.do("scroll up 9; scroll to Paragraph 2; tap Paragraph 2")
        self.assertEqual(self.touched(), [("tap", "Paragraph 2")])

    def test_the_other_gestures(self):
        for side in "left", "right":
            self.lie(side, "Reminders")
            self.phone._lies.forget()
            self.do("drag Milk to Eggs")
            self.assertEqual(self.touched(), [("drag", "Milk", "Eggs")])
            self.iphone.order = ["Milk", "Bread", "Eggs", "Tea"]
            self.lie(side, "Safari")
            self.do("look")
            self.phone._lies.learn(side, self.clock.perf_counter())
            self.do("back")  # from the left edge of the picture
            self.assertEqual((self.iphone.page, self.touched()), ("Reminders", []))
            self.lie(side, "Photos")
            self.do("look")
            self.phone._lies.learn(side, self.clock.perf_counter())
            self.do("pinch out")
            self.assertEqual(self.touched(), [("pinch", "out")])


class Rotating(Case):
    def setUp(self):
        super().setUp()
        self.iphone.assistive = True

    def lie(self, page):
        self.iphone._go(page)
        self.settle()

    def menu(self):
        return [name for what, name in self.touched() if what == "menu"]

    def test_the_whole_way_through_the_menu(self):
        """Right beside «Rotate Screen» is «Lock Screen», and then there would be no picture any more."""
        for german, wraps in itertools.product((False, True), (False, True)):
            self.iphone.german, self.iphone.wraps = german, wraps
            self.lie("Terms")
            for way in "left", "right", "upright", "right", "left", "upright":
                out = self.do(f"rotate {way}")
                self.assertEqual((self.iphone.lies, self.iphone.opened), (way.replace("upright", ""), ""))
                self.assertEqual(self.menu(), ["device", "rotate", way])
                self.assertIn("as long as AssistiveTouch is on", out.text)
                self.do("tap Paragraph 5")
                self.assertEqual(self.touched(), [("tap", "Paragraph 5")])

    def test_an_app_that_lies_so_already(self):
        self.lie("Terms")
        self.do("rotate left")
        self.touched()
        self.assertEqual((self.do("rotate left").text, self.menu()), ("was already so", []))

    def test_an_app_that_stays_upright(self):
        self.lie("Settings")
        self.assertIn("this app stays upright", self.do("rotate right").text)
        self.lie("Safari")
        self.touched()
        with mock.patch.object(self.phone, "_takes_along", wraps=self.phone._takes_along) as holds:
            self.do("tap example.com")
        self.assertEqual((self.touched(), holds.call_count), ([("tap", "address")], 1))  # it was the first guess

    def test_without_the_dot_nothing_is_touched(self):
        self.iphone.assistive = False
        self.lie("Terms")
        self.assertIn("ask the person", self.fails("NOT_AVAILABLE", "rotate left"))
        self.assertEqual(self.touched(), [])

    def test_a_menu_without_the_entry_is_closed_again(self):
        """The person can put other things into it."""
        self.lie("Terms")
        for page, rest, seen in ("main", MENUS["main"][2:] + MENUS["main"][:1], []), ("device", MENUS["device"][:1] + MENUS["device"][2:], ["device"]):
            with self.subTest(page), mock.patch.dict(MENUS, {page: rest}):
                self.assertIn("does not show", self.fails("NOT_FOUND", "rotate left"))
            self.assertEqual((self.menu(), self.iphone.opened, self.iphone.lies), ([*seen, "closed"], "", ""))

    def test_a_menu_that_stays_open_is_closed(self):
        self.iphone.stays = True
        self.lie("Terms")
        for way in "left", "upright":
            self.do(f"rotate {way}")
            self.assertEqual((self.menu(), self.iphone.opened), (["device", "rotate", way, "closed"], ""))

    def test_an_iphone_that_does_not_turn(self):
        self.lie("Terms")
        self.do("rotate left")
        with mock.patch.object(self.iphone, "turn"):
            self.assertIn("home", self.fails("NO_EFFECT", "rotate upright"))
            self.touched()
            self.assertIn("rotate upright", self.fails("NO_EFFECT", "rotate right"))
        self.do("tap Paragraph 5")
        self.assertEqual(self.touched()[-1], ("tap", "Paragraph 5"))


if __name__ == "__main__":
    unittest.main()
