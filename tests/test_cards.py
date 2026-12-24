# SPDX-License-Identifier: FSL-1.1-MIT
"""The cards in the app switcher, told apart by their names."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import cards
from mirrorhand.model import Element, Screen
from mirrorhand.ocr import Line

HIGH = 1082


def text(words, left, y, kind="text"):
    wide = 8 * len(words)
    return Element(kind, left + wide / 2, y, wide, 16, words)


def switcher(*names, more=()):
    """Cards from left to right, 200 units apart, the last one at 340."""
    first = 340 - 200 * (len(names) - 1)
    titles = [text(name, first + 200 * i + 38, 165) for i, name in enumerate(names)]
    return Screen((text("9:41", 60, 26), *titles, *(text("9:41", first + 200 * i + 40, 208) for i in range(len(names))), *more), HIGH)


def lines(row, *gone, by=90, without=()):
    """What is read while a finger holds some of them."""
    return [Line(c.left, c.y - by * (c.name in gone) - 8, 60, 16, c.name, ()) for c in row if c.name not in without]


class Cards(unittest.TestCase):
    def test_their_names_from_left_to_right(self):
        row = cards.names(switcher("Notes", "Shop"))
        self.assertEqual([(c.name, c.left) for c in row], [("Notes", 178), ("Shop", 378)])
        self.assertEqual(cards.names(Screen((text("No Recent Apps", 180, 540),), HIGH)), [])
        shown = Screen((text("Clock", 20, 165), text("Shop", 178, 164), text("mail", 140, 165, "icon")), HIGH)
        self.assertEqual([c.name for c in cards.names(shown)], ["Shop"])

    def test_only_a_whole_name_counts(self):
        row = cards.names(switcher("Chess Clock", "Shop"))
        self.assertEqual(cards.named(row, "shop").name, "Shop")
        for name in "Chess", "Clock", "Sho", "":
            self.assertIsNone(cards.named(row, name), name)
        self.assertIsNone(cards.named(cards.names(switcher("Shop", "Shop")), "Shop"))

    def test_what_is_seen_on_a_card(self):
        inside, beside = text("Cancel", 160, 300), text("Buy", 350, 300)
        shown = switcher("Notes", "Shop", more=(inside, beside))
        row = cards.names(shown)
        self.assertEqual([e.text for e in cards.page(row, row[0], shown).elements], ["9:41", "Cancel"])
        self.assertEqual([e.text for e in cards.page(row, row[1], shown).elements], ["9:41", "Buy"])

    def test_the_app_that_was_in_front(self):
        def page(*words, left=30):
            return tuple(text(word, left, 250 + 40 * i) for i, word in enumerate(words))

        shop = "Headphones", "Loudspeaker", "Delete account", "Terms"
        before = Screen(page(*shop), HIGH)
        now = switcher("Notes", "Shop", more=page("Headphones", "Terms", left=345))
        row = cards.names(now)
        self.assertEqual(cards.front(row, before, now).name, "Shop")
        for case, shown, seen in (("on the other card", before, switcher("Notes", "Shop", more=page(*shop, left=145))),
                                  ("another page", Screen(page("Buy milk", "Call Anna", "Water plants"), HIGH), now),
                                  ("too few words", Screen(page("Shop", "Terms"), HIGH), now)):
            with self.subTest(case):
                self.assertIsNone(cards.front(cards.names(seen), shown, seen))
        self.assertIsNone(cards.front([], before, now))

    def test_the_one_that_goes_with_the_finger(self):
        row = cards.names(switcher("Notes", "Shop"))
        notes, shop = row
        self.assertTrue(cards.lifted(row, shop, lines(row, "Shop"), 90))
        self.assertTrue(cards.lifted(row, shop, lines(row, "Shop", without=("Notes",)), 90), "a name that was not read says nothing")
        for case, seen in (("nothing", lines(row)), ("the other one", lines(row, "Notes")), ("the whole page", lines(row, "Notes", "Shop")),
                           ("its name was not read", lines(row, without=("Shop",))), ("hardly", lines(row, "Shop", by=20)),
                           ("the same word elsewhere", [Line(30, 67, 60, 16, "Shop", ())])):
            with self.subTest(case):
                self.assertFalse(cards.lifted(row, shop, seen, 90))
        self.assertFalse(cards.lifted(row, notes, lines(row, "Shop"), 90))


if __name__ == "__main__":
    unittest.main()
