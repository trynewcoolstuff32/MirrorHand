# SPDX-License-Identifier: FSL-1.1-MIT
"""An address as a QR code, for the camera of an iPhone or iPad.

Always version 5 with error correction L of ISO/IEC 18004: 37 x 37 squares for up to 106 bytes, all in one block. So this needs
neither the tables for other sizes nor several blocks that are woven together. A screen has no dirt that more correction would help with.
"""

SIZE, MOST = 37, 106
DATA, CHECK = 108, 26  # bytes: content with what fills it up, and correction
FORMAT = "111011111000100"  # correction L, and every second square turned around


def _times(a, b):
    """Multiplication in the field of 256 numbers in which the correction is calculated."""
    product = 0
    while b:
        product ^= a * (b & 1)
        a <<= 1
        a ^= 0x11D * (a >> 8)
        b >>= 1
    return product


def _divisor():
    found, root = [1], 1
    for _ in range(CHECK):
        found, root = [a ^ _times(b, root) for a, b in zip([*found, 0], [0, *found], strict=True)], _times(root, 2)
    return found[1:]


def _correction(data):
    rest, divisor = [0] * CHECK, _divisor()
    for byte in data:
        first = byte ^ rest[0]
        rest = [a ^ _times(first, b) for a, b in zip([*rest[1:], 0], divisor, strict=True)]
    return rest


def _fixed():
    """What looks the same in every code of this kind: (row, column) -> whether it is dark."""
    squares = {(at, 6): at % 2 == 0 for at in range(8, SIZE - 8)} | {(6, at): at % 2 == 0 for at in range(8, SIZE - 8)}
    for top, left in (0, 0), (0, SIZE - 7), (SIZE - 7, 0):  # the three large marks with a light edge
        for row in range(max(top - 1, 0), min(top + 8, SIZE)):
            for column in range(max(left - 1, 0), min(left + 8, SIZE)):
                squares[row, column] = max(abs(row - top - 3), abs(column - left - 3)) not in (2, 4)
    for row in range(-2, 3):  # the small one
        for column in range(-2, 3):
            squares[SIZE - 7 + row, SIZE - 7 + column] = max(abs(row), abs(column)) != 1
    across, down = [(8, n) for n in (0, 1, 2, 3, 4, 5, 7, 8)], [(n, 8) for n in (7, 5, 4, 3, 2, 1, 0)]
    below, right = [(SIZE - 1 - n, 8) for n in range(7)], [(8, SIZE - 8 + n) for n in range(8)]
    for places in across + down, below + right:
        squares |= {place: bit == "1" for place, bit in zip(places, FORMAT, strict=True)}
    return squares | {(SIZE - 8, 8): True}


def rows(text):
    """-> 37 lines with 37 characters each, «1» for a dark square and «0» for a light one. A camera needs 4 light squares around them."""
    content = text.encode()
    if len(content) > MOST:
        raise ValueError(f"at most {MOST} bytes, not {len(content)}")
    bits = f"0100{len(content):08b}" + "".join(f"{byte:08b}" for byte in content) + "0000"
    data = [int(bits[at:at + 8], 2) for at in range(0, len(bits), 8)]
    data = (data + [0xEC, 0x11] * DATA)[:DATA]
    stream, squares = iter("".join(f"{byte:08b}" for byte in data + _correction(data))), _fixed()
    for turn, right in enumerate((*range(SIZE - 1, 6, -2), 5, 3, 1)):  # in pairs of columns from the right, first upwards, then downwards
        for row in range(SIZE) if turn % 2 else reversed(range(SIZE)):
            for column in right, right - 1:
                if (row, column) not in squares:
                    squares[row, column] = (next(stream, "0") == "1") != ((row + column) % 2 == 0)
    return ["".join("01"[squares[row, column]] for column in range(SIZE)) for row in range(SIZE)]
