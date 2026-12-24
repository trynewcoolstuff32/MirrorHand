# SPDX-License-Identifier: FSL-1.1-MIT
"""The wheels for a time, a date or a text: what they show, and which one has to turn how far."""

import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import phone, wheels
from mirrorhand.model import PhoneError
from tests.clock import Clock
from tests.iphone import WHEELS, IPhone
from tests.test_phone import Case


def dial(*rows, chosen=1):
    """A wheel with these rows, None for one that cannot be read."""
    return wheels.Dial(250, 420, 37, {i - chosen: text for i, text in enumerate(rows) if text is not None})


CLOCK = [dial("06", "07", "08"), dial("29", "30", "31")]
AMERICAN = [dial("6", "7", "8"), dial("25", "30", "35"), dial("AM", "PM")]
DATE = [dial("23", "24", "25"), dial("November", "December", "January"), dial("2025", "2026", "2027")]
CITIES = dial("Bern", "Oslo", "Lima", "Rome")


class Wanted(unittest.TestCase):
    def test_times(self):
        for text, time, half in (("7:30", (7, 30), None), ("07.30 Uhr", (7, 30), None), ("7 pm", (7, 0), 1), ("7:30 a.m.", (7, 30), 0),
                                 ("0:15:00", (0, 15, 0), None)):
            want = wheels.wanted(text)
            self.assertEqual((want.time, want.half, want.number), (time, half, None), text)
        for text in "25:00", "7:75", "7", "7 Uhr 30 x":
            self.assertEqual(wheels.wanted(text).time, (), text)

    def test_dates(self):
        for text in ("24 December 2026", "24. Dezember 2026", "24 déc. 2026", "December 24, 2026", "Dec 24th 2026", "24.12.2026", "2026-12-24",
                     "24 dicembre  2026"):
            self.assertEqual(wheels.wanted(text)[3:6], (24, 12, 2026), text)
        self.assertEqual(wheels.wanted("24.12.")[3:6], (24, 12, 0))
        self.assertEqual(wheels.wanted("March 2027")[3:6], (0, 3, 2027))
        self.assertEqual(wheels.wanted("Mai")[3:6], (0, 5, 0))
        for text in "24.13.2026", "24 Friends", "Ma":
            self.assertEqual(wheels.wanted(text)[3:6], (0, 0, 0), text)

    def test_numbers_and_texts(self):
        for text, number in (("15", 15), ("15 min", 15), ("2030", 2030), ("Finland", None), ("1 day before", None), ("Thu 24 Dec", None)):
            self.assertEqual(wheels.wanted(text).number, number, text)


class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.iphone = IPhone(clock=Clock())
        cls.addClassCleanup(cls.iphone.close)

    def picture(self):
        return Image.fromarray(self.iphone._draw()[..., :3])

    def shown(self, page, *rows, dark=False):
        self.iphone.page, self.iphone.wheels[page] = page, [float(row) for row in rows]
        picture = self.picture()
        return wheels.read(ImageOps.invert(picture) if dark else picture)

    def test_what_stands_in_the_middle(self):
        """Among them single digits, which text recognition leaves out, and wheels at their first and last row."""
        for page, *rows in (("Alarm", 7, 30), ("Alarm", 0, 0), ("Alarm", 14, 14), ("Reminder", 0, 0, 0), ("Reminder", 7, 3, 1), ("Birthday", 0, 0, 0),
                            ("Birthday", 30, 11, 130), ("Country", 0), ("Country", 1), ("Country", 21), ("Countdown", 0, 15, 0), ("Countdown", 1, 0, 30)):
            for dark in False, True:
                with self.subTest(page, rows=rows, dark=dark):
                    dials = self.shown(page, *rows, dark=dark)
                    texts = [texts for texts, _ in WHEELS[page]]
                    self.assertEqual([d.shows for d in dials], [t[row] for t, row in zip(texts, rows, strict=True)])
                    for d, t, row in zip(dials, texts, rows, strict=True):
                        for off in -1, 1:
                            self.assertIn(d.rows.get(off, ""), (t[(row + off) % len(t)], ""))

    def test_an_empty_row(self):
        self.assertEqual(wheels._spans(np.zeros((60, 500), np.int16), 30, 37, 1), [])

    def test_pages_without_wheels(self):
        for page in "Home", "Settings", "Wi-Fi", "Notes", "Terms", "Story", "Contacts", "Safari":
            self.iphone.page = page
            self.assertEqual(wheels.read(self.picture()), [], page)


class Planning(unittest.TestCase):
    def plan(self, text, dials, *more):
        return wheels.plan(wheels.wanted(text), dials, *more)

    def fails(self, code, text, dials, *more):
        with self.assertRaises(PhoneError) as e:
            self.plan(text, dials, *more)
        self.assertEqual(e.exception.code, code)
        return e.exception.detail

    def test_a_time(self):
        self.assertEqual(self.plan("7:30", CLOCK), [(0, 0), (1, 0)])
        self.assertEqual(self.plan("7:35 pm", CLOCK), [(0, 12 - 24), (1, 5)])
        self.assertEqual(self.plan("23:58", CLOCK), [(0, -8), (1, 28)])  # over midnight it is shorter
        self.assertEqual(self.plan("23:58", CLOCK, 0, {0}), [(0, 16), (1, 28)])  # unless the wheel ends there

    def test_a_time_with_am_and_pm(self):
        self.assertEqual(self.plan("7:30 pm", AMERICAN), [(2, 0), (0, 0), (1, 0)])
        self.assertEqual(self.plan("7:30", AMERICAN), [(2, -1), (0, 0), (1, 0)])
        self.assertEqual(self.plan("0:35", AMERICAN), [(2, -1), (0, 5), (1, 1)])
        self.assertEqual(self.plan("12:30 pm", AMERICAN), [(2, 0), (0, 5), (1, 0)])
        self.assertEqual(self.plan("11 pm", [dial("11", "12", "1"), AMERICAN[1], dial("AM", "PM", chosen=0)]), [(2, 1), (0, -1), (1, -6)])

    def test_a_date(self):
        self.assertEqual(self.plan("24 December 2026", DATE), [(2, 0), (1, 0), (0, 0)])
        self.assertEqual(self.plan("3 February 2030", DATE), [(2, 4), (1, 2), (0, 10)])
        self.assertEqual(self.plan("Mai", DATE), [(1, 5)])
        self.assertEqual(self.plan("May", DATE, 0, {1}), [(1, -7)])
        self.assertIn("pick December", self.fails("NOT_FOUND", "24 December 2026", DATE[:2]))
        self.assertIn("no wheel for the day: pick May", self.fails("NOT_FOUND", "1 May 2026", DATE[1:]))
        self.assertIn("months", self.fails("NOT_FOUND", "1 May 2026", CLOCK))

    def test_a_number(self):
        self.assertEqual(self.plan("45", [CLOCK[1]]), [(0, 15)])
        self.assertEqual(self.plan("45", CLOCK, 2), [(1, 15)])
        self.assertEqual(self.plan("2030", DATE), [(2, 4)])
        self.assertEqual(self.plan("15 min", [dial("9", "10 min", "11")]), [(0, 5)])
        self.assertIn("pick 45 nth=2", self.fails("AMBIGUOUS", "45", CLOCK))
        self.assertIn("pick 9 nth=1", self.fails("AMBIGUOUS", "9", CLOCK))
        self.assertIn("there is only 1 wheel: pick 45 nth=1", self.fails("NOT_FOUND", "45", CLOCK[:1], 2))

    def test_steps_that_a_wheel_does_not_have(self):
        detail = self.fails("NOT_FOUND", "7:07 pm", AMERICAN)
        self.assertIn("steps of 5, so it has no 7, the next one is 5: pick 7:05 pm", detail)

    def test_too_few_wheels(self):
        self.assertIn('tap "Blue"', self.fails("NOT_FOUND", "Blue", []))
        self.assertTrue(self.fails("NOT_FOUND", "7:30", []).endswith(": look"))
        self.assertIn("there is only 1 such wheel", self.fails("NOT_FOUND", "7:30", CLOCK[:1]))

    def test_a_misread_row_is_outvoted(self):
        for rows in ("29", "80", "31"), ("29", "30", "81"), ("oo", "Ol", "02"), ("29", None, "31"), (None, "30", "31"):
            now = wheels._numbers(dial(*rows))
            self.assertEqual(now, (1, 1) if "02" in rows else (30, 1), rows)

    def test_the_right_number_is_shown(self):
        for rows, shows in ((("29", "80", "31"), "30"), (("59", "oo", "01"), "00"), (("7", "B", "9"), "8"), (("7", "8 min", "9"), "8"),
                            (("AM", "PM"), "PM"), (("6", "7", "8"), "7")):
            self.assertEqual(wheels._right(dial(*rows)).shows, shows)

    def test_texts_that_begin_with_a_number(self):
        before = dial("1 hour before", "1 day before", "2 days before")
        self.assertIsNone(wheels._numbers(before))
        self.assertEqual(self.plan("2 days before", [before]), [(0, 1)])
        self.assertIsNone(wheels._numbers(dial("5 min", "10 min", "1 hour")))
        self.assertIsNone(wheels._numbers(dial("23. Dez", "24. Dez", "25. Dez")))

    def test_a_text(self):
        self.assertEqual(self.plan("rome", [CITIES]), [(0, 2)])
        self.assertEqual(self.plan("PM", AMERICAN), [(2, 0)])
        self.assertEqual(self.plan("Paris", [CLOCK[0], CITIES]), [(1, None)])
        self.assertIn("they only have numbers", self.fails("NOT_FOUND", "Paris", CLOCK))
        self.assertIn("pick Paris nth=1", self.fails("AMBIGUOUS", "Paris", [CITIES, CITIES]))


class Searching(unittest.TestCase):
    def way(self, text, rows, at=0, most=40):
        """Turns a wheel with these rows as the search says. The places where it stood."""
        search, seen = wheels.Search(text), [at]
        while len(seen) < most:
            there = {off: rows[at + off] for off in (-1, 0, 1) if 0 <= at + off < len(rows)}
            if text in there.values() or not (by := search.next(dial(*there.values(), chosen=0))):
                break
            at = min(max(at + by, 0), len(rows) - 1)
            seen.append(at)
        return seen

    def test_in_the_order_of_the_alphabet(self):
        rows = [f"{a}{b}" for a in "ABCDE" for b in "abcdefgh"]
        self.assertEqual(self.way("Eh", rows), [0, 8, 16, 24, 32, 39])
        self.assertEqual(self.way("Aa", rows, 20), [20, 12, 4, 0])
        self.assertEqual(self.way("Bd", rows), [0, 8, 16, 13, 10])

    def test_without_an_order(self):
        rows = [f"{(i * 7) % 20:02}x" for i in range(20)]
        for i, text in enumerate(rows):
            self.assertLessEqual(abs(self.way(text, rows, 10)[-1] - i), 1, text)

    def test_a_text_that_is_nowhere(self):
        """It stops once both ends have been seen."""
        for rows in ["Bern", "Oslo", "Lima", "Rome", "Cork", "Bonn"], ["Aa", "Ab", "Ac", "Ad", "Ae", "Af", "Ag"]:
            seen = self.way("Ab c", rows, 2)
            self.assertLess(len(seen), 12)
            self.assertEqual({0, len(rows) - 1} - set(seen), set())


class Picking(Case):
    def lie(self, page, *rows):
        """Opens a page with wheels that stand at these rows."""
        self.iphone.wheels[page] = [float(row) for row in rows]
        self.iphone._go(page)
        self.settle()
        self.touched()

    def picked(self, page, spec):
        """What the step says, what the wheels show then, and how often a finger has turned them."""
        said = self.do(spec).text
        log = self.touched()
        self.assertEqual({what for what, _ in log} - {"wheel"}, set())
        return said, self.iphone.shows(page), len(log)

    def test_a_time(self):
        self.lie("Alarm", 7, 30)
        for spec, says, shows in (("pick 7:45", "now", ["07", "45"]), ("pick 7:45 am", "already", ["07", "45"]), ("pick 11:59 pm", "now", ["23", "59"]),
                                  ("pick 0:00", "now", ["00", "00"])):
            said, there, _ = self.picked("Alarm", spec)
            self.assertEqual((said, there), (f"the wheels {says} show «{'», «'.join(shows)}»", shows))
        self.lie("Reminder", 7, 3, 1)
        self.assertEqual(self.picked("Reminder", "pick 9:20 am")[:2], ("the wheels now show «AM», «9», «20»", ["9", "20", "AM"]))
        self.assertEqual(self.picked("Reminder", "pick 45 nth=2")[:2], ("the wheel now shows «45»", ["9", "45", "AM"]))

    def test_a_date(self):
        self.lie("Birthday", 23, 11, 126)
        self.assertEqual(self.picked("Birthday", "pick 1 March 2030")[:2], ("the wheels now show «2030», «March», «1»", ["1", "March", "2030"]))
        self.assertEqual(self.picked("Birthday", "pick 3.5.1984")[1], ["3", "May", "1984"])

    def test_the_short_way_and_the_long_one(self):
        """A wheel that ends does not go on from its other end. Then it has to go all the way back."""
        self.lie("Alarm", 1, 0)
        self.assertEqual(self.picked("Alarm", "pick 23:00")[2], 1)
        texts = [text for text, _ in WHEELS["Alarm"]]
        with mock.patch.dict(WHEELS, {"Alarm": [(texts[0], False), (texts[1], True)]}):
            self.lie("Alarm", 1, 0)
            _, shows, turns = self.picked("Alarm", "pick 23:00")
        self.assertEqual((shows, turns > 2), (["23", "00"], True))

    def test_a_text(self):
        self.lie("Country", 5)
        for name in "Switzerland", "Austria", "Iceland":
            said, shows, _ = self.picked("Country", f"pick {name}")
            self.assertEqual((said, shows), (f"the wheel now shows «{name}»", [name]))
        self.assertIn("no row of the wheel is called «Japan»", self.fails("NOT_FOUND", "pick Japan"))

    def test_near_the_edge_of_the_screen(self):
        """There a finger has less room, so it turns the wheel more often."""
        for y in 190, 940:
            with mock.patch("tests.iphone.AXIS", y):
                self.lie("Birthday", 23, 11, 126)
                self.assertEqual(self.picked("Birthday", "pick 2 July 2010")[1], ["2", "July", "2010"])

    def test_what_cannot_be_picked_is_not_touched(self):
        self.lie("Reminder", 7, 3, 1)
        for code, spec, better in (("NOT_FOUND", "pick 7:32 pm", "pick 7:30 pm"), ("AMBIGUOUS", "pick 45", "pick 45 nth=2"),
                                   ("NOT_FOUND", "pick 24.12.2026", "look")):
            self.assertTrue(self.fails(code, spec).endswith(f": {better}"), spec)
        self.iphone._go("Terms")
        self.settle()
        self.assertTrue(self.fails("NOT_FOUND", "pick Blue").endswith(': tap "Blue"'))
        self.assertEqual(self.touched(), [])

    def test_a_wheel_that_does_not_turn(self):
        self.iphone.rusty = True
        self.lie("Country", 5)
        self.assertIn("does not turn further than «Finland»: look", self.fails("NO_EFFECT", "pick Spain"))
        self.iphone.rusty = False
        self.lie("Birthday", 23, 11, 126)
        self.assertIn("further than «2030»", self.fails("NO_EFFECT", "pick 2099"))

    def test_it_ends_in_time(self):
        self.lie("Birthday", 23, 11, 126)
        with mock.patch.object(phone, "PICKING", 2.0):
            detail, seconds = self.timed(self.fails, "NO_EFFECT", "pick 1900")
        self.assertTrue(detail.endswith("not yet «1900»: pick 1900"), detail)
        self.assertLess(seconds, 5)

    def test_it_stops_when_the_person_takes_over(self):
        self.lie("Birthday", 23, 11, 126)
        real = self.phone.link

        def link(cmd, **fields):
            if cmd == "activity" and self.iphone.log:
                raise PhoneError("HUMAN_IN_CONTROL")
            return real(cmd, **fields)

        with mock.patch.object(self.phone, "link", link):
            self.fails("HUMAN_IN_CONTROL", "pick 1900")
        self.assertNotEqual(self.iphone.shows("Birthday")[2], "1900")


if __name__ == "__main__":
    unittest.main()
