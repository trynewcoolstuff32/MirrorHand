# SPDX-License-Identifier: FSL-1.1-MIT
"""The search of the iPhone, on drawn screens in four sizes and both designs, read by the real recognition of Windows."""

import sys
import unittest
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import devices, find, ocr, spotlight
from mirrorhand.spotlight import UNREAD
from tests import drawn
from tests.drawn import Page, search, search_field

SIZES = (500, 1080), (666, 1440), (832, 1800), (998, 2160)
SCREENS = list(product(SIZES, (False, True)))  # with and without the dark design
PLACES = 0, 64  # the field at the lower edge, and with its middle here


def look(page, *sizes):
    return spotlight.find(page.picture, page.picture.height * 500 / page.picture.width, sizes or (1.0,))


def ask(page, *sizes):
    there = look(page, *sizes)
    return there.text if there else None


class Case(unittest.TestCase):
    def everywhere(self, true, **field):
        """true(answer) must hold on every screen, at both edges, whether the cursor is just to be seen or not."""
        for (size, dark), y, cursor in product(SCREENS, PLACES, (False, True)):
            with self.subTest(size=size, dark=dark, y=y, cursor=cursor, **field):
                answer = ask(search(size, dark, y=y, cursor=cursor, **field))
                self.assertTrue(true(answer), answer)


class Open(Case):
    def test_an_empty_search_is_open_and_its_hint_is_no_text(self):
        self.everywhere(lambda answer: answer == "")
        self.everywhere(lambda answer: answer == "", hint="Suchen", found=("Notizen", "Karten"))

    def test_it_says_what_was_typed_without_what_ios_offers_behind_it(self):
        for word, offer in ("google maps", " \u2014 Open"), ("weather", " \u2014 Wetter"):
            self.everywhere(lambda answer, word=word: find.fold(answer).startswith(word[:-1]) and len(answer) < len(word) + 3, typed=word, offer=offer)

    def test_a_single_letter_cannot_be_read_but_is_not_overlooked(self):
        for letter in "wil":
            self.everywhere(lambda answer, letter=letter: answer in (letter, UNREAD), typed=letter)

    def test_a_marked_text_is_a_text(self):
        """The round handles hang close to the magnifier, the blue ground takes contrast away, and the bar of a handle looks like one more letter."""
        self.everywhere(lambda answer: answer == UNREAD or find.fold(answer).startswith("weathe"), typed="weather", marked=True)

    def test_it_says_where_the_words_and_its_first_hits_are(self):
        """A touch goes to the icon above the name that was read. With iOS 27 the field was seen 48 to 63 points below the upper edge, measured by nobody."""
        for (size, dark), y in product([((666, 1440), False), ((666, 1440), True), ((666, 1440, 393), False)], (0, 56, 62, 68, 74)):
            page = search(size, dark, ("Weather", "Maps", "Notes"), y=y, typed="weather", offer=" \u2014 Wetter")
            larger = page.k * 500 / 666
            there = look(page, larger)
            with self.subTest(size=size, dark=dark, y=y):
                names = {line.text: line for line in ocr.read(page.picture, there.names)}
                name, icon = names["Weather"], (212 if y else 160) * larger
                self.assertAlmostEqual(name.x + name.w / 2, 87 * larger, delta=6)
                self.assertAlmostEqual(name.y + name.h / 2 - there.icon, icon, delta=0.1 * there.side)
                left, top, right, bottom = (v / larger for v in there.field)
                self.assertTrue(67 < left < 76.5 and top < (y or page.height - 71) < bottom, there.field)
                self.assertTrue(page.width - 100 < right < page.width - 66, "it ends before the cross")
                self.assertEqual((there.larger, there.side), (larger, 84 * larger))


    def test_a_name_belongs_to_an_app_only_with_an_icon_above_it(self):
        """Suggestions for the web stand at the same height, and whoever touches one has opened a search in Safari."""
        for (size, dark), y in product(SCREENS, PLACES):
            down = 52 if y else 0
            page = search(size, dark, ("Weather", "Maps", "Notes"), y=y, typed="weather")
            web = search(size, dark, y=y, typed="wether")
            for i, line in enumerate(("wether", "weather today", "weather", "weather online")):
                web.text(60, 101 + 56 * i + down, line)
            with self.subTest(size=size, dark=dark, y=y):
                self.assertTrue(spotlight.is_tile(page.picture, 87, 160 + down, 84))
                self.assertFalse(spotlight.is_tile(web.picture, 87, 160 + down, 84))


class OtherIPhones(Case):
    """iOS lays out in points: with fewer of them across, the field and its magnifier take more of the picture. How it is measured on none but the 14 Plus."""

    WIDTHS = 440, 430, 420, 414, 402, 393, 390, 375

    def test_the_field_is_found_with_the_width_of_the_model(self):
        for points, y in product(self.WIDTHS, PLACES):
            for dark, field, wanted in (False, {}, ""), (True, {"typed": "google maps", "offer": " \u2014 Open"}, "google maps"):
                page = search((666, 1440, points), dark, y=y, cursor=True, **field)
                with self.subTest(points=points, y=y, **field):
                    self.assertEqual(ask(page, devices.MEASURED / points), wanted)

    def test_without_the_model_the_first_width_that_fits_reads_as_well(self):
        sizes = devices.larger("", 666, 1440)
        for points, y in product(self.WIDTHS, PLACES):
            there = look(search((666, 1440, points), y=y, typed="google maps", offer=" \u2014 Open"), *sizes)
            with self.subTest(points=points, y=y):
                self.assertEqual(there.text, "google maps")
                self.assertAlmostEqual(there.larger, devices.MEASURED / points, delta=0.2 if y else 0.035)

    def test_a_chat_is_no_search_with_any_width(self):
        for points in self.WIDTHS:
            self.assertIsNone(look(drawn.chat((666, 1440, points)), *devices.larger("", 666, 1440)))


class Closed(Case):
    def test_pages_without_it(self):
        """Among them a chat with its own field, a list with a magnifier in its tab bar, a keyboard, a page that asks for a password."""
        for (size, dark), page in product(SCREENS, (drawn.chat, Page)):
            with self.subTest(page.__name__, size=size, dark=dark):
                self.assertIsNone(ask(page(size, dark)))
        for page in drawn.start, drawn.note, drawn.settings, drawn.home, drawn.todo, drawn.weather, drawn.dialog, drawn.privacy, drawn.calculator:
            with self.subTest(page.__name__):
                self.assertIsNone(ask(page()))

    def test_a_field_with_another_sign_is_not_the_search(self):
        """Text would land in a chat otherwise. A ring with something in it is what comes closest to a magnifier."""
        def ring(page, y, inside):
            page.smooth(44, y - 13, 70, y + 13, lambda pen, k: pen.ellipse((3 * k, 3 * k, 23 * k, 23 * k), outline=page.ink, width=round(2.2 * k)))
            page.text(57, y, inside, 20 if inside == "+" else 12, anchor="mm")

        for (size, dark), y in product(SCREENS, PLACES):
            for sign in ("add", "camera", "person", "bell", "microphone", "chat", "refresh", "info", "star", "send"):
                page = search(size, dark, y=y, sign=sign, typed="", hint="Message")
                with self.subTest(sign, size=size, dark=dark, y=y):
                    self.assertIsNone(ask(page))
            for inside in ("+", ":)", ""):
                page = search(size, dark, y=y, sign="none", hint="Message")
                ring(page, y or page.height - 71, inside)
                with self.subTest(ring=inside, size=size, dark=dark, y=y):
                    self.assertIsNone(ask(page))

    def test_the_search_field_of_an_app_at_this_place_looks_the_same(self):
        """Nothing on the picture tells them apart, as in the settings of iOS 26: whoever wants to type has to leave the app first."""
        for size, dark in SCREENS:
            page = drawn.settings(size, dark)
            search_field(page)
            self.assertEqual(ask(page), "")
        self.assertTrue(ask(drawn.browser()).startswith("Search in al"))  # the grey words in it, as well as they can be read


if __name__ == "__main__":
    unittest.main()
