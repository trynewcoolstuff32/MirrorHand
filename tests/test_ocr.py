# SPDX-License-Identifier: FSL-1.1-MIT
"""Text recognition of the real Windows on drawn pictures with known words."""

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as Fake
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    HAS_WINRT = importlib.util.find_spec("winrt.windows.media.ocr") is not None
except ModuleNotFoundError:
    HAS_WINRT = False

from mirrorhand import ocr
from mirrorhand.model import PhoneError

FONT = r"C:\Windows\Fonts\segoeui.ttf"


def draw(*texts, size=(500, 1082), k=1, ground="white", ink="black", points=18):
    """A picture with texts at (x, y, text), in units of WIDTH, k pixels per unit."""
    picture = Image.new("RGB", (round(size[0] * k), round(size[1] * k)), ground)
    pen, font = ImageDraw.Draw(picture), ImageFont.truetype(FONT, round(points * k))
    for x, y, text in texts:
        pen.text((x * k, y * k), text, ink, font)
    return picture


@unittest.skipUnless(HAS_WINRT, "winrt is missing: run the tests with the project's own Python")
class Reading(unittest.TestCase):
    def test_words_and_places_at_every_picture_size(self):
        for k in (1, 1.33, 2, 2.6):
            with self.subTest(k=k):
                line, = ocr.read(draw((100, 300, "Bluetooth settings"), k=k))
                self.assertEqual(line.text, "Bluetooth settings")
                self.assertAlmostEqual(line.x, 100, delta=8)  # Windows draws its boxes a little too large
                self.assertTrue(300 <= line.y <= 312 and 10 <= line.h <= 22, line)
                first, second = line.words
                self.assertEqual((first.text, second.text), ("Bluetooth", "settings"))
                self.assertAlmostEqual(second.x + second.w, line.x + line.w, delta=.5)

    def test_percent_signs(self):
        line, = ocr.read(draw((100, 300, "Battery 87%"), k=1.33))
        self.assertEqual(line.text, "Battery 87%")
        self.assertEqual([ocr._word(t) for t in ("870/0", "0/0", "o/o", "10/01", "1/2")], ["87%", "%", "%", "10/01", "1/2"])

    def test_the_mark_between_thousands_is_not_a_one(self):
        """Windows reads 1'311 as 11311. An AI once told that to a person as the result of a sum."""
        for k, points in ((1, 18), (1.664, 28), (1.664, 60)):
            for ground, ink in (("white", "black"), ("black", "white")):
                for text in ("1'311", "12'345", "123'456", "1'234'567", "-1'311", "41'100", "1'311 kcal"):
                    with self.subTest(text, k=k, points=points, ground=ground):
                        line, = ocr.read(draw((60, 300, text), k=k, points=points, ground=ground, ink=ink))
                        self.assertEqual(line.text, text)

    def test_prices_with_thousands(self):
        for text in ("CHF 1'250.00", "2'100.50"):
            with self.subTest(text):
                line, = ocr.read(draw((60, 300, text), k=1.664, points=18))
                self.assertEqual(line.text, text)

    def test_other_long_numbers_stay_as_they_are(self):
        for text in ("11311", "2026", "14115", "12/24/2026"):
            with self.subTest(text):
                line, = ocr.read(draw((60, 300, text), k=1.664, points=28))
                self.assertEqual(line.text, text)
        empty = Image.new("L", (90, 30), 255)
        self.assertEqual(ocr._thousands(empty, ocr.Word(5, 5, 60, 20, "11311")).text, "11311", "nothing to be seen there")
        wide = draw((5, 5, "1'311"), size=(90, 40), points=24).convert("L")
        wide.paste(0, (30, 14, 56, 28))  # two digits that touch
        self.assertEqual(ocr._thousands(wide, ocr.Word(5, 8, 62, 26, "11311")).text, "11311", "it cannot be told what is what")
        four = draw((5, 5, "1'31"), size=(90, 40)).convert("L")
        self.assertEqual(ocr._thousands(four, ocr.Word(5, 8, 45, 22, "1131")).text, "1131", "no thousands")

    def test_a_number_torn_in_two(self):
        def joined(*texts, gap=3):
            empty = Image.new("L", (300, 40), 255)
            return [w.text for w in ocr._numbers(empty, [ocr.Word(i * (40 + gap), 0, 40, 20, t) for i, t in enumerate(texts)])]

        self.assertEqual(joined("CHF", "11", "'111.50"), ["CHF", "11'111.50"])
        self.assertEqual(joined("4'", "711"), ["4'711"])
        self.assertEqual(joined("1", "'234'567"), ["1'234'567"])
        self.assertEqual(joined("11", "'111", gap=30), ["11", "'111"], "two things side by side")
        for text in ("5' 300 m", "Bus 7' 450 m", "12' 350 m"):  # minutes, and then a distance
            for points in (17, 28):
                with self.subTest(text, points=points):
                    line, = ocr.read(draw((60, 300, text), k=1.664, points=points))
                    self.assertNotRegex(line.text, r"'\d")
        self.assertEqual(joined("5", "111"), ["5", "111"], "no mark, no number with thousands")
        self.assertEqual(joined("5'", "11"), ["5'", "11"], "a height in feet")
        self.assertEqual([ocr._word(t) for t in ("1'250.OO", "12,oo", "3.O", "FOO")], ["1'250.00", "12,00", "3.O", "FOO"])

    def test_light_on_dark_and_on_colour(self):
        for ground, ink in (("black", "white"), ("#0a84ff", "white"), ("#1c1c1e", "#8e8e93")):
            with self.subTest(ground):
                line, = ocr.read(draw((60, 200, "Continue with this account"), ground=ground, ink=ink))
                self.assertEqual(line.text.lower(), "continue with this account")

    def test_the_labels_of_a_tab_bar_are_separate_things(self):
        lines = ocr.read(draw((40, 1040, "Home"), (150, 1040, "Search"), (270, 1040, "Library"), (400, 1040, "Profile"), points=12))
        self.assertEqual([line.text for line in lines], ["Home", "Search", "Library", "Profile"])
        self.assertAlmostEqual(lines[1].x + lines[1].w / 2, 167, delta=4)

    def test_a_region_keeps_the_places_of_the_whole_screen(self):
        picture = draw((60, 200, "First line"), (60, 400, "Second line"), k=2)
        line, = ocr.read(picture, (0, 380, 500, 440))
        self.assertEqual(line.text, "Second line")
        self.assertAlmostEqual(line.x, 61, delta=3)
        self.assertTrue(400 <= line.y <= 412, line)
        self.assertEqual(len(ocr.read(picture, (-50, -50, 900, 9000))), 2)  # too large is cut
        self.assertEqual(ocr.read(picture, (600, 0, 700, 50)), [])

    def test_order_from_top_to_bottom(self):
        lines = ocr.read(draw((300, 100, "Right side"), (40, 100, "Left side"), (40, 60, "Above them")))
        self.assertEqual(lines[0].text, "Above them")
        self.assertEqual({line.text for line in lines[1:]}, {"Left side", "Right side"})

    def test_nothing_to_read(self):
        self.assertEqual(ocr.read(draw()), [])


class Failures(unittest.TestCase):
    def failing(self, **engine):
        ocr._engine.cache_clear()
        self.addCleanup(ocr._engine.cache_clear)
        return mock.patch.object(ocr, "_engine", return_value=(Fake(**engine), 10000))

    def code(self, picture=None):
        with self.assertRaises(PhoneError) as e:
            ocr.read(picture or draw(size=(50, 50)))
        return e.exception.code

    @unittest.skipUnless(HAS_WINRT, "winrt is missing")
    def test_windows_without_a_language(self):
        ocr._engine()  # Windows modules that are first imported under patch.dict cannot be imported a second time
        ocr._engine.cache_clear()
        self.addCleanup(ocr._engine.cache_clear)
        nothing = Fake(OcrEngine=Fake(try_create_from_user_profile_languages=lambda: None))
        with mock.patch.dict(sys.modules, {"winrt.windows.media.ocr": nothing}):
            self.assertEqual(self.code(), "NO_OCR_LANGUAGE")

    @unittest.skipUnless(HAS_WINRT, "winrt is missing")
    def test_an_error_and_no_answer(self):
        def broken(_):
            raise OSError("WinError -2147467259")

        stopped, tried = [], []

        def broken_once(bitmap):
            tried.append(1)
            return broken(bitmap) if len(tried) == 1 else Fake(wait=lambda _: True, get_results=lambda: Fake(text_angle=None, lines=[]))

        with self.failing(recognize_async=broken):
            self.assertEqual(self.code(), "OCR_FAILED")
        with self.failing(recognize_async=broken_once):
            self.assertEqual((ocr.read(Image.new("L", (500, 100), 255)), len(tried)), ([], 2))
        with self.failing(recognize_async=lambda _: Fake(wait=lambda _: False, cancel=lambda: stopped.append(1))):
            self.assertEqual((self.code(), stopped), ("OCR_FAILED", [1]))


if __name__ == "__main__":
    unittest.main()
