# SPDX-License-Identifier: FSL-1.1-MIT
"""The logo: the files are as brand/draw.py draws them, the symbol keeps its measures down to 16 pixels, and the pictures fit GitHub."""

import contextlib
import io
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "brand"), str(ROOT / "tests")]

import draw
import pictures


def run(*argv, root=ROOT):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = draw.main(argv, root)
    return code, out.getvalue()


class Files(unittest.TestCase):
    def test_nobody_has_changed_a_file_by_hand(self):
        self.assertEqual(run("--check"), (0, "All files are as drawn.\n"))

    def test_a_missing_and_a_changed_file_are_named(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            self.assertEqual(run(root=root)[0], 0)
            self.assertEqual(run("--check", root=root)[0], 0)
            (root / "brand/logo.svg").unlink()
            (root / "brand/symbol.svg").write_text("<svg/>", encoding="utf-8")
            (root / "website/favicon.ico").write_bytes((root / "brand/mirrorhand.ico").read_bytes())
            code, said = run("--check", root=root)
        self.assertEqual(code, 1)
        self.assertEqual(re.findall(r": (\S+)", said), ["brand/symbol.svg", "brand/logo.svg", "website/favicon.ico"])


class Symbol(unittest.TestCase):
    def test_four_lines_and_three_spaces_fill_each_size(self):
        for size, (line, space, middle) in draw.FITTED.items():
            self.assertEqual(4 * line + 2 * space + middle, size)
            self.assertAlmostEqual(line / size, .1, delta=.026)

    def test_every_size_of_the_icon_is_sharp(self):
        """Right above the front square, the back one has two lines of full pixels and nothing beside them."""
        for size, (line, space, middle) in draw.FITTED.items():
            picture, back = draw.icon(size), draw.rgb(draw.LIGHT["back"])
            edge = 3 * line + space + middle
            row = [picture.getpixel((x, line + space - 1)) for x in range(size)]
            is_line = [max(abs(a - b) for a, b in zip(pixel, (*back, 255), strict=True)) < 16 for pixel in row]
            self.assertEqual(is_line, [x < line or edge - line <= x < edge for x in range(size)], size)
            self.assertEqual([pixel[3] > 250 for pixel in row], [x < edge for x in range(size)], size)

    def test_the_icon_file_has_all_sizes_for_windows(self):
        content = (ROOT / "brand/mirrorhand.ico").read_bytes()
        kind, count = struct.unpack_from("<2H", content, 2)
        sizes = [content[6 + 16 * i] or 256 for i in range(count)]
        self.assertEqual(kind, 1)
        self.assertEqual(sizes, [width for (width, _), _ in draw.pictures(content)])
        self.assertLessEqual({16, 20, 24, 32, 48, 256}, set(sizes))

    def test_a_corner_has_no_gap_and_stays_inside(self):
        for w, h, radius in ((60, 60, 15), (60, 60, 30), (100, 40, 8), (100, 40, 0)):
            points = [p for _, *points in draw.rounded(0, 0, w, h, radius) for p in points]
            self.assertEqual({(min(v), max(v)) for v in [[round(x, 6) for x, _ in points]]}, {(0, w)})
            self.assertEqual({(min(v), max(v)) for v in [[round(y, 6) for _, y in points]]}, {(0, h)})
        reach, curves = draw.corner(15, 30)
        self.assertEqual(reach, 24)
        for (_, before, end), (after, _, _) in zip(curves, curves[1:], strict=False):  # the direction does not jump
            a, b = [(end[0] - before[0], end[1] - before[1]), (after[0] - end[0], after[1] - end[1])]
            self.assertAlmostEqual(a[0] * b[1] - a[1] * b[0], 0, places=6)

    def test_what_a_square_covers(self):
        full = draw.cover(10, 2, 5, 1)
        self.assertEqual(full[4].round(6).tolist(), [0, 0, 1, 1, 1, 1, 1, 0, 0, 0])
        self.assertEqual(full[:, 4].round(6).tolist(), full[4].round(6).tolist())
        self.assertTrue(24 < full.sum() < 25)
        self.assertEqual(draw.cover(6, 1.5, 3, .001)[3].round(3).tolist(), [0, .5, 1, 1, .5, 0])


class Pictures(unittest.TestCase):
    def test_each_has_its_size_and_github_takes_the_one_for_links(self):
        for name, (_, width, height, _, _) in pictures.PICTURES.items():
            with Image.open(ROOT / "brand" / name) as picture:
                self.assertEqual(picture.size, (width, height), name)
        social = ROOT / "brand/social.png"
        self.assertLess(social.stat().st_size, 1_000_000)
        self.assertEqual(social.read_bytes(), (ROOT / "website/pictures/social.png").read_bytes())

    def test_they_show_what_the_website_shows_now(self):
        """Drawn anew in Edge without a window, they look like the ones here. If not: python brand/pictures.py"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, contextlib.redirect_stdout(io.StringIO()):
            pictures.main(Path(folder), effort=1)
            for name in pictures.PICTURES:
                with self.subTest(name), Image.open(Path(folder, name)) as new, Image.open(ROOT / "brand" / name) as kept:
                    self.assertEqual(new.size, kept.size)
                    change = np.abs(np.asarray(new.convert("RGB"), np.int16) - np.asarray(kept.convert("RGB"), np.int16)).max(-1)
                    self.assertLess((change > 40).mean(), 0.01)  # another version of Edge may smooth the letters in another way

    def test_they_take_the_drawing_out_of_the_website(self):
        """Without a browser: only whether the parts are still found there."""
        page = pictures.page("", pictures.WORDS)
        self.assertEqual(page.count("<div"), page.count("</div>"))
        for part in ('<symbol id="mark"', '<div class="phone"', 'class="hold-button"', '<svg class="logo"', "Windows PC</b>"):
            self.assertEqual(page.count(part), 1, part)
        for rest in ("<h1", "<input", "<figcaption"):
            self.assertNotIn(rest, page)


if __name__ == "__main__":
    unittest.main()
