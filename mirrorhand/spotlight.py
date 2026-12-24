# SPDX-License-Identifier: FSL-1.1-MIT
"""The search of the iPhone: whether it is open, what stands in its field, and where it shows what it has found.

Its field is at the lower edge, and with iOS 27 it has been seen at the upper one too. A magnifier stands at its left.
Looking there takes 3 ms, reading the whole screen 80, so this can be asked after every picture.
"""

from dataclasses import dataclass

import numpy as np
from PIL import Image

from mirrorhand import ocr
from mirrorhand.model import WIDTH

# All of these in units, on the iPhone of devices.MEASURED
BESIDE, HIGH = 33, 34  # from both sides of the screen to the field, and its height; its edges are outside
LOW = 71  # from the lower edge of the screen to the middle of the field
CORNER = 28, 36, 90, 104  # left, top, right, bottom: here is its magnifier if it is at the top. An estimate: its middle was seen 48 to 63 points below the edge
LENS, ENDS = (8, 36), 34  # from its left edge: here is the magnifier, and here it ends; from 37 on hang the round handles of a marked text
TYPED = 42  # from its left edge: from here on stands what was typed
END = 54  # before its right edge: from here on there is a microphone or a cross
SMALL, LARGE = 14, 27  # width and height of the magnifier
TALL = 21  # higher than any letter: the cursor, and the bars beside a marked text. The recognition would take them for an «l» or half an «r»
NAMES = (190, 240), (226, 306)  # top and bottom of the strip with the names of the first hits, if the field is below and above. The second is an estimate
ICON, SIDE = 53, 84  # from the middle of such a name up to that of its icon, and the side of this icon
COLUMN = 108, 140  # between these begin the names in its list of apps, right of their small icons
FAINT = 40  # grey levels; whatever has less contrast is not there
SHARE = 0.5  # of the greatest contrast in the field
UNREAD = "?"  # something was typed, but it cannot be read, such as a single letter
BODY, ASIDE, OTHER, FULL = 0.8, 0.14, 12, 0.85  # of a tile: this part of it, beside it at this distance; grey levels, the share of points that differ so much


@dataclass(frozen=True)
class Search:
    """The open search. Everything is in units of the screen, and a box is its left, top, right and bottom."""

    text: str  # what was typed, "" if nothing was, UNREAD
    field: tuple  # box: here it stands, between the magnifier and what is at the right
    names: tuple  # box: here stand the names of the first apps that were found
    icon: float  # from the middle of such a name up to that of its icon
    side: float  # of this icon
    column: tuple  # between these begin the names in its list of apps
    larger: float  # see devices.larger(); of the sizes that were asked for, this one has fitted


def _loud(grey):
    contrast = np.abs(grey - np.median(grey))
    return contrast > max(np.percentile(contrast, 99.7), FAINT) * SHARE


def _is_magnifier(points):
    """A ring that is empty inside, a handle at the lower right and nothing in the other corners."""
    h, w = points.shape
    y, x = np.mgrid[:h, :w] + 0.5
    away = np.hypot(x / w - 0.42, y / h - 0.42)  # from the middle of the ring
    ring = [points[(away > 0.25) & (away < 0.46) & side].any() for a in range(8) for side in [_side(x / w - 0.42, y / h - 0.42, a)]]
    a, b = h // 6, w // 6  # small corners: a mere ring, such as that of a smiley in front of a chat, passes through larger ones
    handle, *others = (part.mean() for part in (points[-a:, -b:], points[:a, :b], points[:a, -b:], points[-a:, :b]))
    return all(ring) and points[away < 0.17].mean() < 0.15 and handle > 0.35 and max(others) < 0.35


def _side(x, y, eighth):
    return np.floor((np.arctan2(y, x) / np.pi + 1) * 4) % 8 == eighth


def _part(picture, box):
    """A part of the screen in grey, and what is loud in it."""
    k = picture.width / WIDTH
    grey = picture.crop([round(v * k) for v in box]).convert("L")
    return grey, _loud(np.asarray(grey, np.float32))


def _fits(points, k):
    return all(SMALL * k <= size <= LARGE * k for size in points.shape) and _is_magnifier(points)


def _runs(filled):
    """[(first, last + 1)] of everything that stands without a gap."""
    return np.flatnonzero(np.diff(np.concatenate(([0], filled, [0])))).reshape(-1, 2)


def _below(picture, height, larger):
    """Where the field is at the lower edge: its left edge and its middle."""
    return [(BESIDE * larger, height - LOW * larger)]


def _above(picture, height, larger):
    """Where it may be at the upper edge. Nobody has measured that, so everything in the corner that looks like its magnifier is one place."""
    (left, top, *_), k = corner, unit = [v * larger for v in CORNER], picture.width / WIDTH
    loud, places = _part(picture, corner)[1], []
    for y0, y1 in _runs(loud.any(1)):
        for x0, x1 in _runs(loud[y0:y1].any(0)):
            rows = np.flatnonzero(loud[y0:y1, x0:x1].any(1)) + y0
            if _fits(loud[rows[0]: rows[-1] + 1, x0:x1], unit * larger):
                places.append((left + float(x1) / k - ENDS * larger, top + float(rows[0] + rows[-1] + 1) / 2 / k))
    return places


def _field(picture, left, middle, larger):
    """(what was typed, the box of it) if there is a field with a magnifier at this place, else None."""
    top, bottom, right = middle - HIGH / 2 * larger, middle + HIGH / 2 * larger, WIDTH - BESIDE * larger
    (grey, loud), k = _part(picture, (left, top, right, bottom)), picture.width / WIDTH * larger
    first, last, begin = (round(v * k) for v in (*LENS, TYPED))
    end = grey.width - round(END * k)
    lens = loud[:, first: last]
    rows, columns = np.flatnonzero(lens.any(1)), np.flatnonzero(lens.any(0))
    if not len(rows) or columns[0] == 0 or columns[-1] == lens.shape[1] - 1:
        return None
    if not _fits(lens[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1], k):
        return None
    text, bars = "", loud.sum(0) > TALL * k
    if (loud & ~bars)[:, begin: end].any():
        pixels = np.array(grey)
        pixels[:, bars] = np.median(pixels)
        text = " ".join(w.text for w in ocr.loudest(Image.fromarray(pixels), k) if begin < w.x + w.w / 2 < end) or UNREAD
    return text, (left + TYPED * larger, top, right - END * larger, bottom)


def is_tile(picture, x, y, side):
    """Whether the icon of an app is there. A suggestion for the web can stand at the same height as the names, and above it is no icon but
    another suggestion: whoever touches that has opened a search in Safari."""
    k, half = picture.width / WIDTH, side / 2
    grey = np.asarray(picture.convert("L"), np.float32)

    def part(left, right, high):
        return grey[max(0, round((y - high) * k)): round((y + high) * k), max(0, round((x + left) * k)): round((x + right) * k)]

    near, far = half + ASIDE * side / 3, half + ASIDE * side
    beside = np.concatenate([part(-far, -near, half).ravel(), part(near, far, half).ravel()])
    body = part(-BODY * half, BODY * half, BODY * half)
    return bool(body.size and beside.size) and float((np.abs(body - np.median(beside)) > OTHER).mean()) > FULL


def find(picture, height, sizes=(1.0,)):
    """The search if it is open, else None. picture: the whole screen, height: its height in units, sizes: see devices.larger()."""
    for places, names in zip((_below, _above), NAMES, strict=True):
        for larger in sizes:
            for left, middle in places(picture, height, larger):
                if there := _field(picture, left, middle, larger):
                    top, bottom, icon, side, *column = (v * larger for v in (*names, ICON, SIDE, *COLUMN))
                    return Search(*there, (0, top, WIDTH, bottom), icon, side, tuple(column), larger)
    return None
