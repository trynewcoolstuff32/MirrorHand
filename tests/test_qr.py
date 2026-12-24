# SPDX-License-Identifier: FSL-1.1-MIT
"""QR codes: read back here by the rules of the standard, and one of them exactly as two other programs have read it."""

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand import qr

ADDRESS = "http://192.0.2.7:50123/0123456789abcdef01234567/#0123456789abcdef0123456789abcdef"


def powers():
    value = 1
    for _ in range(255):
        yield value
        value = value << 1 ^ (0x11D if value > 127 else 0)


def read(code):
    """The content. Goes through the squares like a camera would, and finds every wrong byte."""
    def for_reading(row, column):  # neither a mark nor a line between two marks
        corner = row < 9 and column < 9 or row < 9 and column > 28 or row > 28 and column < 9
        return not (corner or row == 6 or column == 6 or 28 <= row <= 32 and 28 <= column <= 32)

    bits, rows = "", range(36, -1, -1)
    for right in [36, 34, 32, 30, 28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 5, 3, 1]:
        for row in rows:
            bits += "".join(str(int(code[row][c]) ^ ((row + c) % 2 == 0)) for c in (right, right - 1) if for_reading(row, c))
        rows = rows[::-1]
    data, power = [int(bits[i:i + 8], 2) for i in range(0, 134 * 8, 8)], [*powers()]
    for n in range(26):  # the polynomial of all bytes is 0 at the first 26 powers of 2
        total = 0
        for byte in data:
            total = (power[(power.index(total) + n) % 255] if total else 0) ^ byte
        assert total == 0, f"wrong correction at {n}"
    assert len(bits) == 134 * 8 + 7
    assert bits[:4] == "0100", "not bytes"
    length = int(bits[4:12], 2)
    return bytes(int(bits[12 + 8 * i:20 + 8 * i], 2) for i in range(length)).decode()


class Codes(unittest.TestCase):
    def test_as_other_programs_have_read_it(self):
        """zbar and OpenCV 4.13 have read exactly this one, on 2026-12-23. zbar also read all of 118 others, OpenCV 295 of 298."""
        self.assertEqual(hashlib.sha256("\n".join(qr.rows(ADDRESS)).encode()).hexdigest(), "7b73a5a6ef73979de02de2a2d710ed46fc7270cb40b63d3a0a1fa2572499e86c")

    def test_what_goes_in_comes_out(self):
        for text in "", "x", ADDRESS, "ä" * 53, "z" * 105, "z" * 106:
            with self.subTest(text=text[:10], length=len(text)):
                self.assertEqual(read(qr.rows(text)), text)

    def test_not_longer_than_that(self):
        with self.assertRaisesRegex(ValueError, "at most 106 bytes, not 107"):
            qr.rows("z" * 107)


if __name__ == "__main__":
    unittest.main()
