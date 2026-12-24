# SPDX-License-Identifier: FSL-1.1-MIT
"""An iPhone that shows an app in landscape: where a finger has to touch then, and the menu of AssistiveTouch that turns it.

    finger(1002 / 1081, 335 / 500, LEFT) -> (0.67, 0.07)

The touch screen of MirrorHand keeps the grid of the upright iPhone, however its picture lies. There are two ways to lie on the
side, the picture looks the same in both, and one is the other turned by half a turn. See docs/adr/0043-landscape.md.
"""

import math
from collections import Counter
from functools import cache
from typing import NamedTuple

import numpy as np
from PIL import Image

from mirrorhand.model import WIDTH

LEFT, RIGHT, UPRIGHT = "left", "right", "upright"
LEAST = 6  # units; a text that has moved by less stands where it stood
DOT = 35  # units; radius of the dot of AssistiveTouch on the iPhone it was measured on
RINGS = (.48, 255), (.61, 190), (.76, 160), (.98, 121)  # of the dot: up to this part of its radius it is so bright
SMALL = 10  # points of its radius when it is looked for
LIKE, SHOWS = .93, 12  # likeness of a place to the dot, and by how many grey levels its rings have to differ
ICON = 36  # units from the name in the menu up to the middle of its symbol
MENU = 260  # units; what belongs to the same menu is not further apart
# Of each page of the menu: the names that lead on, those beside them, and how many of these must be there. In German and English
PAGES = {
    "device": (("Gerät", "Device"), "Home Siri Kontrollzentrum Mitteilungszentrale Eigene Control Notification Custom", 2),
    "rotate": (("Bildschirm drehen", "Rotate Screen"), "sperren Lock", 1),
    LEFT: (("Links", "Left"), "Rechts Hochformat Umgedreht Right Portrait Down", 2),
    RIGHT: (("Rechts", "Right"), "Links Hochformat Umgedreht Left Portrait Down", 2),
    UPRIGHT: (("Hochformat", "Portrait"), "Links Rechts Umgedreht Left Right Down", 2),
}
EDGE = 90  # units; the dot always clings to an edge, its middle is no further away
LASTS = 120.0  # s for which a side counts, even if nothing speaks against it


class Place(NamedTuple):
    x: float
    y: float


class Side:
    """Which way the iPhone lies, as long as that is certain. All times are those of time.perf_counter()."""

    def __init__(self):
        self.last = LEFT  # the best guess
        self.forget()

    def forget(self):
        self._found = self._calm = -math.inf

    def learn(self, side, now):
        self.last, self._found, self._calm = side, now, now

    def mine(self, now):
        """What has changed until now was the finger of MirrorHand."""
        self._calm = now

    def known(self, now, changed):
        """The side, empty if nobody knows. changed: when the picture last changed so much that the iPhone may have been turned."""
        return self.last if self._calm > changed and now - self._found < LASTS else ""


def finger(x, y, side=""):
    """Where a finger has to touch for this place of the picture. All of them from 0 to 1. side: which way the iPhone lies, empty if it is upright."""
    return (y, 1 - x) if side == LEFT else (1 - y, x) if side == RIGHT else (x, y)


def other(side):
    return RIGHT if side == LEFT else LEFT


def _heights(lines):
    """{text: y} of every text that stands there once."""
    times = Counter(line.text for line in lines)
    return {line.text: line.y for line in lines if times[line.text] == 1}


def stays(before, now):
    """Whether most texts stand where they stood."""
    old, new = _heights(before), _heights(now)
    return sum(abs(new.get(text, math.inf) - y) <= LEAST for text, y in old.items()) > len(old) / 2


@cache
def _rings():
    """The dot as a drawing with a mean of 0 and a length of 1, and which points belong to it."""
    y, x = np.indices((2 * SMALL + 1,) * 2) - SMALL
    far = np.hypot(x, y) / SMALL
    grey = np.select([far <= end for end, _ in RINGS], [level for _, level in RINGS], 0).astype(np.float32)
    inside = far <= RINGS[-1][0]
    grey = np.where(inside, grey - grey[inside].mean(), 0)
    return grey / np.linalg.norm(grey), inside.astype(np.float32)


def dot(picture, sizes=(1.0,)):
    """The middle of the dot of AssistiveTouch, in units. None if it is not there. sizes: as of Eyes. The page behind it shines through more or
    less, so only the steps from ring to ring count."""
    like, place = max(_likest(picture, larger) for larger in sizes)
    return place if like >= LIKE else None


def _likest(picture, larger):
    """(how much it looks like the dot, where) of the place near an edge that looks most like it."""
    step = DOT * larger / SMALL  # units for each point
    size = round(WIDTH / step), round(WIDTH / step * picture.height / picture.width)
    grey = np.asarray(picture.convert("L").resize(size, Image.Resampling.BOX), np.float32)
    rings, inside = _rings()
    if min(grey.shape) < len(rings):
        return 0.0, Place(0.0, 0.0)

    def sums(points, weights):
        """The weighted sum around each point, by the Fourier transform."""
        shape = [a + b - 1 for a, b in zip(points.shape, weights.shape, strict=True)]
        whole = np.fft.irfft2(np.fft.rfft2(points, shape) * np.fft.rfft2(weights[::-1, ::-1], shape), shape)
        return whole[2 * SMALL: points.shape[0], 2 * SMALL: points.shape[1]]

    count = inside.sum()
    spread = np.sqrt(np.maximum(sums(grey ** 2, inside) - sums(grey, inside) ** 2 / count, 1e-3))
    like = np.where(spread > SHOWS * np.sqrt(count), sums(grey, rings) / spread, 0)
    down, across = ((np.arange(n) + SMALL + .5) * step for n in like.shape)
    far = np.minimum(np.minimum(across, across[::-1])[None], np.minimum(down, down[::-1])[:, None])  # from the next edge
    y, x = np.unravel_index(np.where(far <= EDGE * larger, like, 0).argmax(), like.shape)
    return float(like[y, x]), Place(float(across[x]), float(down[y]))


def _words(lines):
    """All words. In small letters Windows reads «Rotate» as «Rota» and «te» without a gap."""
    out = []
    for line in lines:
        for i, word in enumerate(line.words):
            if i and word.x - out[-1].x - out[-1].w < .15 * word.h:
                out[-1] = out[-1]._replace(w=word.x + word.w - out[-1].x, text=out[-1].text + word.text)
            else:
                out.append(word)
    return out


def _named(words, name):
    """Where this name stands: its words side by side, or below each other as under a narrow symbol. [(x, y) of the middle of its first line]"""
    first, *rest = name.split()
    out = []
    for a in words:
        if a.text != first:
            continue
        if not rest:
            out.append(Place(a.x + a.w / 2, a.y + a.h / 2))
        for b in words if rest else ():
            beside = 0 < b.x - a.x - a.w < 1.5 * a.h and abs(b.y - a.y) < a.h
            below = a.h * .5 < b.y - a.y < 2.5 * a.h and abs(b.x + b.w / 2 - a.x - a.w / 2) < 1.5 * a.h
            if b.text == rest[0] and (beside or below):
                left, right = min(a.x, b.x), max(a.x + a.w, b.x + b.w)
                out.append(Place((left + right) / 2, a.y + a.h / 2))
    return out


def is_menu(lines):
    """Whether the menu is open: three of its names stand there."""
    known = " ".join(f"{' '.join(names)} {others}" for names, others, _ in PAGES.values()).split()
    return len({word.text for word in _words(lines) if word.text in known}) >= 3


def item(page, lines, larger=1.0):
    """Where to touch for this entry of the menu, see PAGES. None unless its name stands there once, letter for letter, among others of the same
    menu: right beside «Rotate Screen» is «Lock Screen»."""
    names, others, least = PAGES[page]
    words = _words(lines)
    places = [place for name in names for place in _named(words, name)]
    if len(places) != 1:
        return None
    x, y = places[0]
    near = {w.text for w in words if w.text in others.split() and max(abs(w.x + w.w / 2 - x), abs(w.y - y)) < MENU * larger}
    return Place(x, y - ICON * larger) if len(near) >= least else None
