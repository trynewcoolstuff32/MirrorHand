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
