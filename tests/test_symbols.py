# SPDX-License-Identifier: FSL-1.1-MIT
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from drawn import ICONS, SIZES, Page

from mirrorhand import symbols
from mirrorhand.symbols import ink_of, is_like, name_all, patch_of, unframe


def points(draw, dark=False, size=SIZES[0], ground=None):
    """draw(page, x, y) puts something on a page. Returns the 80 x 80 points around it."""
    p = Page(size, dark, ground)
    draw(p, 250, 250)
    return np.asarray(p.picture.crop([round(v * p.k) for v in (210, 210, 290, 290)]).resize((80, 80), Image.Resampling.BOX)).astype(np.int16)


def named(points, inside=False):
    return name_all([patch_of(ink_of(points))], [inside])[0]


class Free(unittest.TestCase):
    """A symbol that stands on the page itself."""

    def test_icons_of_another_make_get_their_name_or_none(self):
        for size in SIZES:
            for dark in (False, True):
                for high in (22, 26, 32):
                    with self.subTest(size=size, dark=dark, high=high):
                        names = [named(points(lambda p, x, y, i=icon, h=high: p.icon(x, y, i, h), dark, size)) for icon in ICONS]
                        self.assertEqual([(a, b) for a, b in zip(ICONS, names, strict=True) if b not in (a, "")], [])
                        self.assertGreaterEqual(sum(map(bool, names)), 23)

    def test_letters_and_signs_get_none(self):
        for sign in "ABCDEFGHJKMNPQRSTUVWYZabdeghkmnrstuyz23456789&€@#$§":
            for high in (24, 34):
                with self.subTest(sign=sign, high=high):
                    self.assertEqual(named(points(lambda p, x, y, s=sign, h=high: p.text(x, y, s, h, anchor="mm"))), "")

    def test_no_drawing_is_taken_for_another(self):
        """Each one with other lines and at another size, as apps vary them."""
        for name, drawings in symbols.SYMBOLS.items():
            for i, drawing in enumerate(drawings):
                for bold, size in ((.85, 40), (1.2, 28)):
                    if name not in symbols.FRAMED:
                        with self.subTest(name=name, drawing=i, bold=bold):
                            ink = np.asarray(Image.fromarray(symbols._draw(drawing, bold)).resize((size, size), Image.Resampling.BOX))
                            self.assertIn(name_all([patch_of(ink)], [False])[0], (name.strip(), ""))

    def test_what_is_expected_at_a_place(self):
        """In the corner of the back button its arrow counts even if it is not much closer to its name than to the others."""
        for size in SIZES:
            for icon in ICONS:
                with self.subTest(size=size, icon=icon):
                    self.assertEqual(is_like("back", patch_of(ink_of(points(lambda p, x, y, i=icon: p.icon(x, y, i, 26), size=size)))), icon == "back")
            for sign in "(C{[1lIJ":
                with self.subTest(size=size, sign=sign):
                    self.assertFalse(is_like("back", patch_of(ink_of(points(lambda p, x, y, s=sign: p.text(x, y, s, 26, anchor="mm"), size=size)))))

    def test_nothing_to_name(self):
        self.assertEqual(name_all([], []), [])
        self.assertFalse(ink_of(np.full((30, 30, 3), 200)).any(), "an even surface")
        self.assertIsNone(patch_of(np.zeros((30, 30))))
        self.assertEqual(name_all([patch_of(np.full((1, 1), 255.0))], [False]), [""])

    def test_what_belongs_to_something_else_does_not_count(self):
        both = points(lambda p, x, y: (p.icon(x - 14, y, "heart", 24), p.icon(x + 22, y, "star", 24)))
        self.assertEqual(named(both), "")
        others = np.zeros((80, 80), bool)
        others[:, 45:] = True
        ink = ink_of(both, others)
        self.assertFalse(ink[others].any())
        self.assertEqual(name_all([patch_of(ink)], [False]), ["heart"])


class Framed(unittest.TestCase):
    """A symbol in a circle or a box: the frame is taken off before it gets its name."""

    def look(self, draw, **more):
        seen = points(draw, **more)
        frame, filled, inside = unframe(seen, ink_of(seen))
        return frame, filled, None if inside is None else name_all([patch_of(inside)], [True])[0]

    def test_discs_and_rings(self):
        for dark in (False, True):
            for size in SIZES:
                for icon in ("close", "back", "add", "check", "search"):
                    with self.subTest(dark=dark, size=size, icon=icon):
                        found = self.look(lambda p, x, y, i=icon: p.disc(x, y, 50, "#007aff", i, "#ffffff"), dark=dark, size=size)
                        self.assertEqual(found, ("circle", True, icon))
                        frame, _, name = self.look(lambda p, x, y, i=icon: (p.tick(x, y, False, 50, True), p.icon(x, y, i, 22)), dark=dark, size=size)
                        self.assertEqual((frame, name), ("circle", icon))

    def test_boxes(self):
        self.assertEqual(self.look(lambda p, x, y: (p.box(x - 20, y - 20, x + 20, y + 20, "#34c759", 8), p.icon(x, y, "check", 24, "#ffffff"))),
                         ("box", True, "check"))
        self.assertEqual(self.look(lambda p, x, y: p.tick(x, y, False, 24)), ("box", False, None))
        self.assertEqual(self.look(lambda p, x, y: p.disc(x, y, 30, "#ff3b30")), ("circle", True, None))

    def test_what_is_no_frame(self):
        def bubble(p, x, y):
            p.disc(x, y, 40, "#34c759")
            p.box(x - 20, y, x, y + 20, "#34c759")

        for draw in (bubble, lambda p, x, y: p.icon(x, y, "refresh", 34), lambda p, x, y: p.icon(x, y, "delete", 40),
                     lambda p, x, y: p.text(x, y, "C", 40, anchor="mm"), lambda p, x, y: p.box(x - 30, y - 12, x + 30, y + 12, "#34c759", 12),
                     lambda p, x, y: p.disc(x, y, 9, "#34c759"), lambda p, x, y: None):
            self.assertEqual(self.look(draw), ("", False, None))


if __name__ == "__main__":
    unittest.main()
