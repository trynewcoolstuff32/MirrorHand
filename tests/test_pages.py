# SPDX-License-Identifier: FSL-1.1-MIT
"""Pages that are read screen by screen, and what they are like put together again."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand.model import Element, Screen
from mirrorhand.ocr import Line
from mirrorhand.pages import CHANGED, END, Page, shift, stitch

HIGH = 1000
LETTERS = ["alder", "birch", "cedar", "daisy", "elder", "fern",
           "ginger", "hazel", "iris", "jasmine", "kale", "lilac", "maple", "nettle", "olive", "poppy", "quince", "rose", "sage", "thyme"]


def rows(count, every=50, first=100):
    """A list with a row at every so many units: [(its middle, text)]."""
    return [(first + i * every, f"{LETTERS[i % 20]} {LETTERS[(i * 7 + i // 20) % 20]} {i}") for i in range(count)]


def view(page, at=0, bars=(), high=16, misread=str):
    """(screen, lines) of a page that has rolled by so many units. bars: rows that stay in their place."""
    seen = [(y - at, misread(text)) for y, text in page if 0 < y - at < HIGH] + list(bars)
    elements = [Element("icon" if text == "back" else "text", 100, y, 150, high, text) for y, text in sorted(seen)]
    lines = [Line(25, y - high / 2, 150, high, text, ()) for y, text in sorted(seen) if text != "back"]
    return Screen(tuple(elements), HIGH), lines


def whole(page, step=500, end=None, start=0, **more):
    """Reads it to its end. (Page, why it has ended)"""
    end = page[-1][0] + 100 - HIGH if end is None else end
    at, out = start, Page(*view(page, start, **more))
    for _ in range(50):
        at = min(at + step, max(end, start))
        if why := out.add(*view(page, at, **more), step):
            return out, why
    raise AssertionError("no end")


class Together(unittest.TestCase):
    def test_every_line_comes_once(self):
        for step in 300, 437, 500, 650:  # a finger does not always take a page along by the same way
            for every in 20, 50, 130:
                with self.subTest(step=step, every=every):
                    page = rows(60, every)
                    out, why = whole(page, step)
                    self.assertEqual((out.texts(), why), ([text for _, text in page], END))

    def test_from_the_middle_on(self):
        page = rows(60)
        out, _ = whole(page, start=620)
        self.assertEqual(out.texts(), [text for y, text in page if y > 620])

    def test_a_page_that_fits_the_screen(self):
        out, why = whole(rows(5))
        self.assertEqual((len(out.texts()), why), (5, END))

    def test_bars_come_once(self):
        page = rows(60, first=150)
        out, why = whole(page, bars=[(20, "9:41"), (70, "back"), (72, "Letters"), (960, "Today"), (961, "Search")])
        self.assertEqual((out.texts(), why), (["Letters", *(text for _, text in page), "Today", "Search"], END))
        self.assertEqual(out.ends(), ("Letters", page[-1][1]))
        self.assertEqual(whole(rows(60))[0].ends(), (rows(1)[0][1], rows(60)[-1][1]))  # without a bar the last row counts

    def test_a_line_that_is_read_in_two_ways_comes_once(self):
        turns = iter(range(1000))
        out, why = whole(rows(60), misread=lambda text: text.replace("l", "I") if next(turns) % 3 else text)
        self.assertEqual((len(out.texts()), why), (60, END))
        self.assertEqual([text.replace("I", "l") for text in out.texts()], [text for _, text in rows(60)])

    def test_a_paragraph_higher_than_what_two_screens_share(self):
        words = [f"{a}{b}" for a in LETTERS for b in LETTERS][:300]
        before, after = [Element("text", 250, y, 400, 16, text) for y, text in ((100, "Title"), (900, "Last row"))]

        def seen(at):
            """The paragraph has 100 lines of 3 words, 20 units each, from 150 on."""
            lines = [(150 + 20 * i - at, " ".join(words[3 * i: 3 * i + 3])) for i in range(100)]
            there = [(y, text) for y, text in lines if 10 < y < HIGH - 10]
            block = Element("text", 250, (there[0][0] + there[-1][0]) / 2, 400, there[-1][0] - there[0][0] + 16, " ".join(text for _, text in there))
            ends = [before] * (at == 0) + [block] + [after] * (at == 1300)
            return Screen(tuple(ends), HIGH), [Line(50, y - 8, 400, 16, text, ()) for y, text in there]

        out = Page(*seen(0))
        self.assertEqual([out.add(*seen(at), 500) for at in (500, 1000, 1300, 1300)], ["", "", "", END])
        self.assertEqual(" ".join(out.texts()), f"Title {' '.join(words)} Last row")

    def test_where_two_readings_overlap(self):
        self.assertEqual(stitch("one two three four five", "three four five six"), "one two three four five six")
        self.assertEqual(stitch("one two three fo", "o three four five six"), "one two three fo … o three four five six")  # rather a gap than something made up


class Changes(unittest.TestCase):
    def test_how_far_a_page_has_moved(self):
        page = rows(60)
        for at in 0, 7, 333, 800:
            self.assertAlmostEqual(shift(view(page)[1], view(page, at)[1], HIGH), at, delta=.1)
        self.assertAlmostEqual(shift(view(page, 300)[1], view(page)[1], HIGH), -300, delta=.1)
        self.assertIsNone(shift(view(page)[1], view([(300, "Something else")])[1], HIGH))
        bars = [(60, "Letters"), (980, "Today")]
        self.assertAlmostEqual(shift(view([(700, "Row")], bars=[(300, "Title")])[1], view([(700, "Row")], 400, bars=[(300, "Title")])[1], HIGH), 400, delta=.1)
        self.assertEqual(shift(*[view([(i * 100, "The same") for i in range(9)])[1]] * 2, HIGH), 0)
        self.assertAlmostEqual(shift(view(rows(4, 200, 250), bars=bars)[1], view(rows(4, 200, 250), 210, bars=bars)[1], HIGH), 210, delta=.1)

    def test_another_page_ends_it(self):
        page = rows(60)
        for other in rows(40)[::-1], [(300, "Something else")], []:
            out = Page(*view(page))
            before = out.texts()
            self.assertEqual(out.add(*view([(100 + 50 * i, text) for i, (_, text) in enumerate(other)]), 500), CHANGED)
            self.assertEqual(out.texts(), before)  # what has been read stays

    def test_something_new_at_the_top_ends_it(self):
        """A message has come in: the page has moved down."""
        page, out = rows(60), Page(*view(rows(60), 300))
        self.assertEqual(out.add(*view([(y + 200, text) for y, text in page], 300), 500), CHANGED)

    def test_too_much_that_is_new_in_the_middle_ends_it(self):
        page, out = rows(60), Page(*view(rows(60)))
        new = [(y, text if i % 2 else f"new {text[::-1]}") for i, (y, text) in enumerate(page)]
        self.assertEqual(out.add(*view(new, 500), 500), CHANGED)

    def test_between_photos_the_way_of_the_finger_counts(self):
        """Nothing on them can be read, so nothing says how far they have moved."""
        page = [(100, "Album"), (300, "May"), (1900, "June"), (2000, "End")]
        out, why = whole(page, end=1500)
        self.assertEqual((out.texts(), why), (["Album", "May", "June", "End"], END))
        self.assertIsNone(shift(view([], bars=[(60, "Album")])[1], view([], bars=[(60, "Album")])[1], HIGH))  # a bar that stays says nothing

    def test_an_empty_page(self):
        out = Page(*view([]))
        self.assertEqual((out.texts(), out.ends(), len(out)), ([], [], 0))
        self.assertEqual(Page(*view([(500, "back")])).ends(), [])


if __name__ == "__main__":
    unittest.main()
