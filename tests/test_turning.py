# SPDX-License-Identifier: FSL-1.1-MIT
"""Places on an iPhone that lies on its side, the dot of AssistiveTouch on drawn screens, and its menu as Windows reads it."""

import sys
import unittest
from itertools import product
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import ocr, turning
from mirrorhand.ocr import Line, Word
from mirrorhand.turning import LEFT, RIGHT, UPRIGHT, Side
from tests.drawn import Page

SIDEWAYS = 428 / 926  # so much smaller is everything in units if the iPhone lies on its side


def lines(*texts):
    """(text, middle of its first word, upper edge) as ocr.read() returns them, each letter 8 units wide."""
    out = []
    for text, x, y in texts:
        words, at = [], x - 4 * len(text.split()[0])
        for word in text.split(" "):
            words.append(Word(at, y, 8 * len(word), 16, word))
            at += 8 * len(word) + 6
        out.append(Line(words[0].x, y, at - words[0].x, 16, text, tuple(words)))
    return out


def with_dot(picture, x, y, unit, covers=.95):
    """unit: pixels for each unit of an upright iPhone. covers: how much of the page behind it."""
    side, r = 8 * round(70 * unit), 4 * round(70 * unit)
    dot = Image.new("L", (side, side))
    pen = ImageDraw.Draw(dot)
    for far, grey in (1, 121), (.75, 160), (.6, 190), (.47, 255):
        pen.ellipse([r - far * r, r - far * r, r + far * r, r + far * r], grey)
    small = (side // 8, side // 8)
    cover = dot.point(lambda v: v and round(255 * covers)).resize(small)
    picture = picture.copy()
    picture.paste(Image.merge("RGB", (dot.resize(small),) * 3), (round(x - small[0] / 2), round(y - small[1] / 2)), cover)
    return picture


class Places(unittest.TestCase):
    def test_after_left_x_of_the_finger_is_y_of_the_picture(self):
        """Measured on an iPhone 14 Plus on 23 December 2026, at six places."""
        self.assertEqual(turning.finger(.2, .7, LEFT), (.7, .8))
        self.assertEqual(turning.finger(.2, .7), (.2, .7))

    def test_right_is_left_turned_by_half_a_turn(self):
        x, y = turning.finger(.2, .7, RIGHT)
        self.assertAlmostEqual(x, .3)
        self.assertAlmostEqual(y, .2)
        a, b = turning.finger(1 - .2, 1 - .7, LEFT)
        self.assertAlmostEqual(x, a)
        self.assertAlmostEqual(y, b)
        self.assertEqual([turning.other(side) for side in (LEFT, RIGHT)], [RIGHT, LEFT])


class Sides(unittest.TestCase):
    def test_what_was_found_out_ends_when_the_iphone_may_have_been_turned(self):
        side = Side()
        self.assertEqual(side.known(1000, 0), "")
        side.mine(1000)
        self.assertEqual(side.known(1000, 0), "")
        side.learn(RIGHT, 1000)
        self.assertEqual((side.known(1001, 999), side.known(1001, 1000.5), side.known(1000 + turning.LASTS, 999)), (RIGHT, "", ""))
        self.assertEqual(side.last, RIGHT)  # still the best guess
        side.mine(1002)
        self.assertEqual((side.known(1003, 1001), side.known(1003, 1002.5), side.known(1001 + turning.LASTS, 999)), (RIGHT, "", ""))
        side.forget()
        self.assertEqual((side.known(1001, 0), side.last), ("", RIGHT))


class Staying(unittest.TestCase):
    def test_whether_a_page_stands_where_it_stood(self):
        before = lines(("Bread", 100, 100), ("Milk", 100, 150))
        self.assertTrue(turning.stays(before, lines(("Bread", 100, 103), ("Milk", 100, 147), ("Eggs", 100, 200))))
        self.assertFalse(turning.stays(before, lines(("Bread", 100, 160), ("Milk", 100, 210))))
        self.assertFalse(turning.stays([], before))


class Dot(unittest.TestCase):
    def pages(self):
        """(picture, pixels for each unit of the upright iPhone, larger) of screens with much and little on them."""
        for size, larger in ((666, 1440), 1.0), ((1440, 666), SIDEWAYS), ((1184, 2560), 1.0), ((2560, 1184), SIDEWAYS), ((832, 1800), 428 / 390):
            for dark in False, True:
                page = Page(size[:2], dark)
                for i in range(12):
                    page.text(30, 60 + 70 * i, f"Row {i} with some words", 24)
                yield page.picture, size[0] / 500 * larger, larger
            noise = np.random.default_rng(1).integers(0, 255, (size[1] // 40, size[0] // 40, 3), np.uint8)
            yield Image.fromarray(noise).resize(size, Image.Resampling.BICUBIC), size[0] / 500 * larger, larger

    def test_it_is_found_at_both_edges_on_any_page(self):
        for picture, unit, larger in self.pages():
            w, h = picture.size
            for x, y in (40 * unit, h * .3), (w - 40 * unit, h * .6), (w - 79 * unit, h * .4):
                there = turning.dot(with_dot(picture, x, y, unit), (larger,))
                self.assertIsNotNone(there, picture.size)
                self.assertAlmostEqual(there.x, x / w * 500, delta=5)
                self.assertAlmostEqual(there.y, y / w * 500, delta=5)

    def test_it_is_found_when_it_has_faded(self):
        """After some seconds iOS lets it fade, by default to 40 percent."""
        for picture, unit, larger in list(self.pages())[:2]:
            there = turning.dot(with_dot(picture, 600, 700, unit, covers=.4), (larger,))
            self.assertAlmostEqual(there.x, 450, delta=5)

    def test_without_a_model_the_size_that_fits_counts(self):
        picture = next(self.pages())[0]
        there = turning.dot(with_dot(picture, 60, 700, 666 / 500 * 428 / 390), (1.0, 428 / 390, 428 / 375))
        self.assertAlmostEqual(there.x, 60 / 666 * 500, delta=5)

    def test_what_is_no_dot(self):
        for picture, unit, larger in self.pages():
            self.assertIsNone(turning.dot(picture, (larger,)), picture.size)
            h = picture.height
            self.assertIsNone(turning.dot(with_dot(picture, picture.width / 2, h / 2, unit), (larger,)))  # it always clings to an edge
        page = Page((666, 1440))
        for i, (outer, inner) in enumerate([("#ffffff", "#000000"), ("#888888", "#ffffff"), ("#007aff", "#ffffff"), ("#000000", "#ffffff")]):
            k, y = page.k, 200 + 200 * i
            page.pen.ellipse([10 * k, y * k, 80 * k, (y + 70) * k], outer)
            page.pen.ellipse([26 * k, (y + 16) * k, 64 * k, (y + 54) * k], inner)
        self.assertIsNone(turning.dot(page.picture))
        self.assertIsNone(turning.dot(Image.new("RGB", (300, 20))))  # hardly a screen at all


class Menu(unittest.TestCase):
    """The places are those of a real iPhone 14 Plus."""

    rotate = ("Hochformat", 251, 603), ("Links", 148, 713), ("Rechts", 356, 713), ("Umgedreht", 252, 818)
    device = ("Bildschirm", 200, 597), ("Bildschirm", 302, 597), ("sperren", 200, 614), ("drehen", 302, 614), ("Lauter", 352, 717), ("Leiser", 148, 717)

    def test_the_symbol_above_a_name(self):
        for side, x, y in (LEFT, 148, 685), (RIGHT, 356, 685), (UPRIGHT, 251, 575):
            place = turning.item(side, lines(*self.rotate))
            self.assertAlmostEqual(place.x, x, delta=2)
            self.assertAlmostEqual(place.y, y, delta=2)
        self.assertAlmostEqual(turning.item("rotate", lines(*self.device)).x, 302, delta=2)
        self.assertAlmostEqual(turning.item("rotate", lines(("Lock Screen", 190, 597), ("Rotate Screen", 290, 597))).x, 316, delta=3)
        self.assertEqual(turning.item("device", lines(("Gerät", 352, 717), ("Home", 200, 837), ("Siri", 148, 717))).y, 717 + 8 - turning.ICON)

    def test_words_that_were_torn_apart(self):
        (first, *_), (second, *_) = (line.words for line in lines(("Rota", 300, 597), ("te", 324, 597)))
        torn = Line(first.x, first.y, 48, 16, "Rota te", (first, second))
        self.assertAlmostEqual(turning.item("rotate", [torn, *lines(("Screen", 308, 614), ("Lock", 200, 597), ("Screen", 200, 614))]).x, 308, delta=2)

    def test_lock_screen_is_never_taken_for_rotate_screen(self):
        for wrong in (("Bildschirm sperren", 200, 597), ("Lauter", 352, 717)), (("Bildschirm", 200, 597), ("sperren", 200, 614), ("drehen", 302, 614)), \
                     (("Bildschirm", 302, 597), ("drehon", 302, 614), ("sperren", 200, 614)), (("Lock Screen", 200, 597), ("Rotate", 302, 700)):
            self.assertIsNone(turning.item("rotate", lines(*wrong)), wrong)

    def test_a_name_counts_only_once_and_among_others_of_the_menu(self):
        self.assertIsNone(turning.item(LEFT, lines(("Links", 148, 713))))  # a text of the page
        self.assertIsNone(turning.item(LEFT, lines(("Links", 148, 200), ("Rechts", 356, 713), ("Hochformat", 251, 603))))  # further away than the menu is wide
        self.assertIsNone(turning.item(LEFT, lines(*self.rotate, ("Links", 40, 900))))  # which one is it?

    def test_whether_it_is_open(self):
        self.assertTrue(turning.is_menu(lines(*self.rotate)))
        self.assertFalse(turning.is_menu(lines(("Links", 148, 713), ("Rechts", 356, 713), ("Mail", 100, 100))))

    def test_as_windows_reads_it(self):
        for names, dark in product((self.rotate, self.device), (False, True)):
            page = Page((666, 1440), dark)
            page.box(78, 510, 422, 860, "#1c1c1e", 34)
            for name, x, y in names:
                page.text(x, y + 8, name, 17, "white", True, "mm")
            read = ocr.read(page.picture)
            wanted, x = ("rotate", 302) if names is self.device else (LEFT, 148)
            self.assertAlmostEqual(turning.item(wanted, read).x, x, delta=5)


if __name__ == "__main__":
    unittest.main()
