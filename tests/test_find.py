# SPDX-License-Identifier: FSL-1.1-MIT
"""What a step means on the screen: the right thing, a clear question, or nothing. Never the wrong thing."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import find
from mirrorhand.model import Element, PhoneError, Screen
from mirrorhand.ocr import Line, Word
from mirrorhand.steps import Target


def line(x, y, text, size=8):
    """A line of text whose characters are size units wide."""
    words, at = [], x
    for word in text.split():
        words.append(Word(at, y, len(word) * size, 16, word))
        at += (len(word) + 1) * size
    return Line(x, y, at - size - x, 16, text, tuple(words))


def screen(*things, lines=()):
    """(x, y, text) or an Element"""
    elements = []
    for n, t in enumerate(things, 1):
        elements.append(t if isinstance(t, Element) else Element("text", t[0], t[1], len(t[2]) * 8, 16, t[2], n=n))
    return Screen(tuple(elements), 1082, lines=tuple(lines))


def where(target, scr, kind=""):
    spot = find.find(target if isinstance(target, Target) else Target(text=target), scr, kind)
    return spot and (round(spot.x), round(spot.y))


class Likeness(unittest.TestCase):
    def check(self, expected, pairs):
        for wanted, seen in pairs:
            with self.subTest(wanted=wanted, seen=seen):
                self.assertEqual(find.likeness(wanted, seen), expected)

    def test_the_same(self):
        self.check(find.SAME, [("Wi-Fi", "wi-fi"), ("+", "+"), ("…", "…"), ("Straße", "STRASSE")])

    def test_what_text_recognition_mixes_up(self):
        self.check(find.ALIKE, [("Übernehmen", "Ubernehmen"), ("v8.3.0", "v8.3.o"), ("87 %", "87 0/0"), ("Illinois", "lllinois"),
                                ("Wi-Fi", "WiFi"), ("Software Update", "SoftwareUpdate"), ("Weiter", "Weiter ›")])
        self.check(find.MISREAD, [("Internet", "Intemet"), ("Accessibility", "Accessiblity"), ("Bildschirmsynchronisierung", "Bildschirmsynchronsierung"),
                                  ("General Internet settings", "All General Intemet settings")])

    def test_part_of_a_longer_text(self):
        self.check(find.WORDS, [("Terms", "By continuing you accept the Terms."), ("Home-Bildschirm & App-Mediathek", "Home-Bildschirm & App-Me…"),
                                ("Home-Bildschirm & App-Mediathek", "Home-Bildschirm & App-Me..")])

    def test_another_word_is_not_meant(self):
        self.check(0, [("Send", "Sent"), ("Senden", "Gesendet"), ("Senden", "Sendet"), ("Connect", "Disconnect"), ("Anmelden", "Abmelden"),
                       ("Sign in", "Sign up"), ("Einschalten", "Ausschalten"), ("Notifications", "Applications"), ("Accessibility", "Availability"),
                       ("on", "Bluetooth"), ("Enable", "Enabled"), ("Turn on", "Turn off"), ("Version 12", "Version 13"),
                       ("Paragraph 3", "Paragraph 31"), ("Paragraph 11", "Paragraph 1"), ("Invoice 2024", "Open invoice 20241")])

    def test_signs_and_empty_text(self):
        self.check(0, [("+", "a+b"), ("+", "–"), ("", "x"), ("x", " "), ("Se", "Settings…")])


class Finding(unittest.TestCase):
    def test_points_and_numbers(self):
        s = screen((100, 200, "General"), (100, 300, "Sounds"))
        self.assertEqual(where(Target(at=(7, 9)), s), (7, 9))
        self.assertEqual(where(Target(n=2), s), (100, 300))
        self.assertIsNone(where(Target(n=9), s))

    def test_the_label_of_a_row_counts_as_its_name(self):
        s = screen((250, 200, "Wi-Fi: Home"), (250, 300, "Home: Wi-Fi off"), (250, 500, "Wi-Fi and cellular data"))
        self.assertEqual(where("Wi-Fi", s), (250, 200))
        self.assertEqual(where("Home", s), (250, 300))

    def test_a_word_in_a_paragraph_is_touched_itself(self):
        lines = [line(20, 400, "By continuing you accept the"), line(20, 420, "Terms of Service of this app"), line(20, 800, "Terms of Service")]
        text = "By continuing you accept the Terms of Service of this app"
        s = screen(Element("text", 135, 418, 230, 40, text), lines=lines)
        self.assertEqual(where("Terms of Service", s), (84, 428))
        self.assertEqual(where("this", s), (196, 428))
        self.assertEqual(where("accept the Terms", s), (135, 418))  # over two lines: the middle of the paragraph
        s = screen(Element("button", 135, 418, 230, 40, text), lines=lines)
        self.assertEqual(where("Terms of Service", s), (135, 418))

    def test_text_that_says_little_else_comes_first(self):
        s = screen((250, 100, "Search in all of your playlists"), (250, 1000, "Search songs"))
        self.assertEqual(where("Search", s), (250, 1000))

    def test_several_equal_ones_are_a_question(self):
        s = screen((100, 200, "Edit"), (100, 300, "Edit"), (400, 300, "Edit"))
        with self.assertRaises(PhoneError) as e:
            where("Edit", s)
        self.assertEqual(e.exception.code, "AMBIGUOUS")
        self.assertIn("3 times: 1 «Edit» at 100 200; 2 «Edit» at 100 300; 3 «Edit» at 400 300", e.exception.detail)
        self.assertEqual([where(Target(text="Edit", nth=n), s) for n in (1, 2, 3, 4)], [(100, 200), (100, 300), (400, 300), None])

    def test_a_button_is_meant_before_the_heading(self):
        heading, button, icon = (120, 100, "Search"), Element("button", 400, 1000, 60, 40, "Search", n=2), Element("icon", 400, 900, 60, 40, "search", n=3)
        self.assertEqual(where("Search", screen(heading, button)), (400, 1000))
        with self.assertRaises(PhoneError):
            where("Search", screen(heading, button, icon))

    def test_only_one_kind_of_thing(self):
        s = screen((120, 100, "Wi-Fi"), Element("switch", 420, 200, 60, 40, "Wi-Fi", "on", n=2))
        self.assertEqual(where("Wi-Fi", s, "switch"), (420, 200))
        self.assertIsNone(where("Bluetooth", s, "switch"))

    def test_nothing_similar_enough_is_nothing(self):
        s = screen((100, 200, "Sent"), (100, 300, "Drafts"), Element("icon", 30, 30, 20, 20))
        self.assertIsNone(where("Send", s))
        self.assertIsNone(where(Target(text="Sent", nth=2), s))

    def test_what_is_there_instead(self):
        s = screen((100, 200, "Bluetooth"), (100, 300, "Battery"), (100, 400, "x" * 80))
        self.assertEqual(find.similar("Blueteeth", s), ["Bluetooth"])
        self.assertEqual(find.similar("zzz", s), [])


if __name__ == "__main__":
    unittest.main()
