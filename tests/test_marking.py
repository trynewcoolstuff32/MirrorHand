# SPDX-License-Identifier: FSL-1.1-MIT
"""Marked texts on drawn pages, read by the real recognition of Windows. What a marking really looks like, only a device can tell."""

import random
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from drawn import SIZES, TINTS, Page, marked_page, over_the_air

from mirrorhand import ocr
from mirrorhand.marking import BRITTLE, DATE, marked

GERMAN = ("Der Zug fährt um acht Uhr am Bahnhof ab und kommt kurz nach neun in der Stadt an. Bitte bring die Unterlagen und einen warmen Pullover mit, "
          "weil es am Abend auf dem Schiff ziemlich kühl werden kann.")
ENGLISH = "The meeting has been moved to Thursday because the room was already taken. Please read the first two chapters before you come."
NOTE = "Wir treffen uns beim grossen Baum neben der Kirche, dort hat es genug Platz für alle Velos."


def words(text):
    return text.split()


class Reading(unittest.TestCase):
    def read(self, *what, **how):
        page, text = marked_page(*what, **how)
        return marked(over_the_air(page.picture)), text

    def doubt(self, *what, **how):
        found, _ = self.read(*what, **how)
        self.assertIsNotNone(found)
        return found.doubt

    def test_a_marked_part_without_what_stands_around_it(self):
        found, text = self.read([GERMAN], 6, 27)
        self.assertEqual((found.text, found.doubt), (text, ""))
        self.assertTrue(text.startswith("am Bahnhof ab") and text.endswith("Pullover mit, weil"), text)

    def test_in_both_designs_every_size_and_every_colour(self):
        n = right = 0
        for size in SIZES:
            for dark in False, True:
                for tint in TINTS:
                    found, text = self.read([ENGLISH], 3, 17, size=size, dark=dark, tint=tint, tight=dark)
                    with self.subTest(size=size, dark=dark, tint=tint):
                        self.assertIsNotNone(found)
                        self.assertTrue(found.doubt or found.text == text, found)
                    n, right = n + 1, right + (found.text == text and not found.doubt)
        self.assertGreaterEqual(right, n - 3)

    def test_what_passes_for_certain_is_right(self):
        """120 markings. A doubt costs a second, a wrong word that nobody has doubts about costs trust."""
        chance, wrong, total, sure = random.Random(5), 0, 0, 0
        for i in range(120):
            source = chance.choice((GERMAN, ENGLISH)).split()
            start = chance.randrange(len(source) - 6)
            paragraphs = [" ".join(source), NOTE]
            page, text = marked_page(paragraphs, start, start + chance.randint(2, 25), size=SIZES[i % 3], dark=bool(i % 2), tint=[*TINTS][i % 3],
                                     share=chance.choice((.2, .3)), letters=chance.choice((17, 20, 23, 28)), tight=i % 5 == 0)
            found = marked(over_the_air(page.picture))
            if found and not found.doubt:
                sure, total = sure + 1, total + len(words(text))
                wrong += sum(a != b for a, b in zip(words(text), words(found.text), strict=False)) + abs(len(words(text)) - len(words(found.text)))
        self.assertGreater(sure, 85)
        self.assertLess(wrong / total, 0.01)

    def test_lines_that_wrap_are_one_and_paragraphs_are_not(self):
        found, text = self.read(["Liebe Anna", f"{NOTE} Bring Brot mit.", "Bis bald"], 0, 23)
        self.assertEqual((found.text, text), (f"Liebe Anna\n{NOTE} Bring Brot mit.\nBis bald",) * 2)

    def test_one_word(self):
        found, _ = self.read([NOTE], 4, 4)
        self.assertEqual(found, ("grossen", ""))

    def test_what_nobody_should_rely_on(self):
        for text in ("Schreib an anna.muster@example.com oder ruf an", "Alles steht auf www.example.com unter Kontakt",
                     "Der Code lautet H7KQ2X bis heute Abend",
                     "Ruf mich an unter 079 555 01 23 am Abend", "Das Passwort ist sonneRegen und mehr nicht", "Zahl auf CH93 0076 2011 6238 5295 7 ein",
                     "Die Nummer 482913 gilt nur kurz"):
            with self.subTest(text):
                self.assertEqual(self.doubt([text], 0, len(words(text)) - 1), "it has an address, a code or a long number in it")

    def test_dates_times_and_prices_are_no_codes(self):
        for text in ("am 24.12.2026 um 18.30 Uhr", "24. 12. 26", "für 12.50 Franken", "Seite 1024", "das 21. Jahrhundert", "Ist's 3-mal?", "A4 und B12"):
            self.assertIsNone(BRITTLE.search(DATE.sub("", text)), text)
        for text in ("a@b", "https://x", "C:\\Daten", "12/34/56/78", "4111 1111 1111 1111", "report.pdf", "#ff00aa", "eBay", "AB1234", "4821"):
            self.assertIsNotNone(BRITTLE.search(DATE.sub("", text)), text)

    def test_an_emoji_or_another_script_is_missed(self):
        page, _ = marked_page(["Bis bald und danke für alles was du tust mein Lieber", NOTE], 0, 12)
        page.disc(200, 150 + 26.4, 18, "#ff9500")
        self.assertEqual(marked(over_the_air(page.picture)).doubt, "there is something in it that cannot be read")

    def test_a_menu_over_it(self):
        page, _ = marked_page([GERMAN] * 3, 0, 70)
        page.box(0, 230, 500, 330, "#1c1c1e", 14)
        self.assertEqual(marked(over_the_air(page.picture)).doubt, "something lies over it")

    def test_from_the_middle_of_a_word(self):
        for into in 60, 100, 140:
            self.assertTrue(self.doubt(["Wir fahren mit der Donaudampfschifffahrt nach Wien"], 4, 6, into=into))

    def test_nothing_can_be_read_there(self):
        page, _ = marked_page([NOTE], 0, 4)
        self.assertEqual(marked(page.picture, read=lambda *_: []), ("", "nothing can be read there"))

    def test_a_word_that_both_readings_have_overlooked(self):
        def without(which):
            def read(picture, box=None):
                return [line._replace(words=tuple(word for word in line.words if word.text != which)) for line in ocr.read(picture, box)]
            return read

        page, _ = marked_page([NOTE], 0, 4)
        for which in "Wir", "grossen":
            self.assertEqual(marked(page.picture, without(which)).doubt, "there is something in it that cannot be read")

    def test_a_letter_that_became_a_bullet(self):
        page, _ = marked_page([NOTE], 0, 4)

        def read(picture, box=None):
            return [line._replace(words=tuple(word._replace(text=word.text.replace("Wir", "•ir")) for word in line.words)) for line in ocr.read(picture, box)]

        self.assertEqual(marked(page.picture, read).doubt, "it is not clear enough")

    def test_two_readings_have_to_agree(self):
        page, text = marked_page([NOTE], 0, 4)

        def read(picture, box=None):
            lines = ocr.read(picture, box)
            if picture.width > page.picture.width:
                return [line._replace(words=tuple(w._replace(text=w.text.replace("grossen", "grosser")) for w in line.words)) for line in lines]
            return lines

        self.assertEqual(marked(page.picture, read), (text, "it is not clear enough"))

    def test_a_word_that_goes_on_in_the_next_line(self):
        found, _ = self.read(["Das ist die Donau-", "dampfschifffahrt von heute"], 0, 6)
        self.assertEqual(found.doubt, "it is not clear enough")


class Nothing(unittest.TestCase):
    def none(self, page):
        self.assertIsNone(marked(over_the_air(page.picture)))

    def test_pages_without_a_marking(self):
        for dark in False, True:
            page = Page(dark=dark)
            page.status_bar(), page.bar("Settings", "Done")
            page.rows(130, [("Wi-Fi", True), ("Bluetooth", False), ("General", "On"), ("Sound", None)])
            page.photo(20, 400, 240, 620)
            page.box(260, 420, 480, 470, page.tint, 22)
            page.text(370, 445, "Continue", ink="#ffffff", anchor="mm")
            page.disc(440, 900, 60, page.tint, "add", "#ffffff")
            page.text(40, 700, "A link in blue", ink=page.tint)
            self.none(page)

    def test_it_goes_on_beyond_the_screen(self):
        for what, how in (([GERMAN] * 14, (0, 400)), ([GERMAN], (5, 9999))):
            self.none(marked_page(what, *how)[0])

    def test_two_markings(self):
        page, _ = marked_page([NOTE], 0, 3)
        other, _ = marked_page([NOTE], 0, 3, top=600)
        page.picture.paste(other.picture.crop((0, 700, 666, 900)), (0, 700))
        self.none(page)

    def test_a_ground_that_does_not_fit_the_handles(self):
        page, _ = marked_page([NOTE], 0, 3, share=0.0)
        self.none(page)
        page, _ = marked_page([NOTE], 0, 3, share=0.95)
        self.none(page)
        page, _ = marked_page([NOTE], 0, 3)
        pixels = np.asarray(page.picture).copy()
        pixels[(pixels == (204, 228, 255)).all(2)] = 255, 200, 200  # red ground between blue handles
        page.picture = Image.fromarray(pixels)
        self.none(page)

    def test_the_wrong_way_round_or_at_the_edge(self):
        for last in 5, 14:
            page, _ = marked_page([NOTE], 3, last)
            page.picture = page.picture.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            self.none(page)
        page, _ = marked_page([NOTE], 0, 6, left=3)
        self.none(page)  # nothing beside the first handle to compare with


if __name__ == "__main__":
    unittest.main()
