# SPDX-License-Identifier: FSL-1.1-MIT
"""The text that is marked on the iPhone, read from its picture: nothing opens there, and nobody has to wait.

    found = marked(picture)     None if nothing is marked, or not all of it is on the screen
    found.text, found.doubt     doubt: why this must not pass for what stands there, empty if there is no reason

It is read and not copied. Text recognition has no doubts of its own, so everything is read twice, in two sizes. Whoever uses the text
has to tell the person where it comes from. ADR 38 has the numbers.
"""

import re
from typing import NamedTuple

import numpy as np
from PIL import Image

from mirrorhand import ocr
from mirrorhand.model import WIDTH

# Between the colour channels: handles have the strong colour of the app, but a compressed picture takes some of it from thin lines. The second
# is for a handle that has grown together with the letter beside it
STRONG = 70, 130
BAR = 20, 110  # units; height of a handle with its knob, from the smallest writing to a large title
THIN = 5  # units; a handle is 2 wide. More is a button
KNOB, ROUND = 11, (7, 17)  # units; the usual size, and what counts
SHARE = 0.06, 0.7  # of the colour of the handles that the marked ground has taken on
FULL = 0.7  # of the strongest colour of a handle that the other one has at least
OFF = 24  # levels by which that may be missed: the picture is a compressed video
PALE = 8  # levels between marked and unmarked ground; with less nobody can say where the marking ends
AROUND = 80  # units: so much of a word may lie beside a frame that somebody has drawn
ROW = 3  # units of marked ground in a row of pixels, else it does not belong to the marking
HOLE = 1.7  # heights of a line without marked ground: a menu, a picture or a bar lies there
INK = 70  # levels between writing and ground
BESIDE = 3.5  # units around a handle that have some of its colour
SURE = 20  # levels of grey by which writing differs from a handle at least: where a letter touches one, what differs less goes with it
LEFT_OVER = 12  # square units of writing that belong to no word: a bullet, an emoji, another script
MARGIN = 14  # units of empty ground above and below what is read
AGAIN = 1.5  # times larger for the second reading
GAP = 0.5  # heights of a line between a handle and the word beside it; with more, a word has been overlooked there
WHOLE = 0.2, 0.8  # share of a word that is marked: less is none of it, more is all of it
COLOURED = 60, 0.45  # levels between the channels, and share of the box: an emoji. A coloured letter fills less
# A single wrong sign makes these useless or dangerous, and nobody sees it
BRITTLE = re.compile(
    r"@|://|www\.|\w{2,}\.[a-z]{2,}\b|[\\{}<>=|~^_#*\[\]]"  # an address, a path, a program
    r"|\b(?=\w*\d)(?=\w*[^\W\d_])\w{4,}"  # digits and letters in one word: a code, a number plate, an IBAN
    r"|[a-z][A-Z]"  # capitals in the middle: a password, a name in a program
    r"|\d(?:[ .'’()/+-]{0,2}\d){5,}"  # a long number, also in groups
    r"|^\d{4,}$")  # nothing but a number: a code
ODD = re.compile(r"[•■□]\w")  # a letter that was read as a bullet
DATE = re.compile(r"(?<![\d/])\d{1,2}[./]\s?\d{1,2}[./]\s?(?:\d{4}|\d{2})\b(?!/)")


class Marked(NamedTuple):
    text: str
    doubt: str = ""


class _Handle(NamedTuple):
    """In pixels. The line it stands at goes from top to bottom, without the knob."""

    x: float
    top: int
    bottom: int
    first: bool  # the knob is above: here the marking begins
    colour: np.ndarray


def _bars(strong, k):
    """Upright bars of a strong colour: [(first column, last column, top, bottom)]"""
    edge = np.diff(np.pad(strong, ((1, 1), (0, 0))).astype(np.int8), axis=0).T
    (columns, tops), (_, bottoms) = np.nonzero(edge == 1), np.nonzero(edge == -1)
    high = (bottoms - tops >= BAR[0] * k) & (bottoms - tops <= BAR[1] * k)
    bars, beside, at = [], [], 0  # beside: those that reach as far as the column before
    for x, top, bottom in zip(columns[high].tolist(), tops[high].tolist(), bottoms[high].tolist(), strict=True):
        if x != at:
            beside, at = [bar for bar in beside if bar[1] == x - 1], x
        last = next((bar for bar in beside if bar[1] == x - 1 and min(bar[3], bottom) - max(bar[2], top) > 0.7 * (bottom - top)), None)
        if last:
            last[1:] = x, min(last[2], top), max(last[3], bottom)
        else:
            bars.append([x, x, top, bottom])
            beside.append(bars[-1])
    return [bar for bar in bars if bar[1] - bar[0] < THIN * k]


def _wide(strong, x, y):
    """How far the strong colour reaches to the left and to the right of this place."""
    row = ~strong[y]
    left, right = np.flatnonzero(row[:x][::-1]), np.flatnonzero(row[x:])
    return (left[0] if left.size else x), (right[0] if right.size else row.size - x)


def _handles(rgb, strong, k):
    found, knob = [], round(KNOB * k)
    for left, right, top, bottom in _bars(strong, k):
        x, centres = (left + right) // 2, (top + knob // 2, bottom - 1 - knob // 2)
        above, below = (bool(ROUND[0] * k <= a + b <= ROUND[1] * k and abs(a - b) < 4 * k) for a, b in (_wide(strong, x, y) for y in centres))
        if above != below:
            y = centres[below]
            colour = np.median(rgb[y - 1:y + 2, x - 1:x + 2].reshape(-1, 3), 0)
            found.append(_Handle((left + right + 1) / 2, top + knob * above, bottom - knob * below, above, colour))
    # The strokes of letters on marked ground can look like handles, but only in a pale colour
    full = max((np.ptp(h.colour) for h in found), default=0)
    return [h for h in found if np.ptp(h.colour) > FULL * full]


def _ground(rgb, handle, side, k):
    """What lies beside a handle, to the left (-1) or to the right (1): between two words there is always more ground than writing."""
    near, far = sorted(round(handle.x + side * d * k) for d in (3, 9))
    strip = rgb[handle.top:handle.bottom, max(near, 0):max(far, 0)].reshape(-1, 3)
    return np.median(strip, 0) if len(strip) else None


def _tinted(ground, marked, colour):
    """How much of the colour of the handles the ground has taken on, None if it is something else than a marking."""
    way = colour - ground
    share = float((marked - ground) @ way / max(way @ way, 1))
    fits = np.abs(ground + share * way - marked).max() <= OFF and np.abs(marked - ground).max() >= PALE
    return share if fits and SHARE[0] <= share <= SHARE[1] else None


class _Marking:
    """Where the marking lies, and what stands there without its colour. It only looks at the lines with the marking, in the full width."""

    def __init__(self, rgb, k, first, last):
        above = max(first.top - round(2 * k), 0)
        self.k, self.above = k, above
        self.first, self.last = (h._replace(top=h.top - above, bottom=h.bottom - above) for h in (first, last))
        self.rgb = rgb = rgb[above:last.bottom + round(2 * k)]
        self.ground, self.marked, end = _ground(rgb, self.first, -1, k), _ground(rgb, self.first, 1, k), _ground(rgb, self.last, -1, k)
        self.share = None
        if self.ground is not None and end is not None and np.abs(end - self.marked).max() <= OFF:
            self.share = _tinted(self.ground, self.marked, first.colour)

    def look(self):
        near = np.abs(self.rgb - self.marked).max(2) <= min(max(np.abs(self.marked - self.ground).max() / 3, 4), 14)
        self.near, self.inside = near, self._inside(near)
        return self.inside.any()

    def _inside(self, near):
        """Row by row from the first to the last marked ground. The handles say where the first and the last line begin and end."""
        inside, (one, two) = np.zeros(near.shape, bool), (self.first, self.last)
        ends = {}
        for y in range(max(one.top, 0), min(two.bottom, len(near))):
            columns = np.flatnonzero(near[y])
            columns = columns[(columns >= (one.x if y < one.bottom else 0)) & (columns <= (two.x if y >= two.top else near.shape[1]))]
            if columns.size >= ROW * self.k:
                ends[y] = columns[0], columns[-1]
        reach = round((one.bottom - one.top) / 4)
        for y in ends:
            # A letter at the very edge hides the marked ground there, but not in all rows of its line
            around = [ends[i] for i in range(y - reach, y + reach + 1) if i in ends]
            left, right = min(a for a, _ in around), max(b for _, b in around)
            if y < one.bottom:
                left = round(one.x)
            if y >= two.top:
                right = round(two.x)
            inside[y, left:right + 1] = True
        return inside

    def hole(self):
        """Something lies over the marking or between two parts of it."""
        rows = np.flatnonzero(self.inside.any(1))
        return np.diff(rows, prepend=self.first.top, append=self.last.bottom).max() > HOLE * (self.first.bottom - self.first.top)

    def clean(self):
        """The lines without the colour of the marking and without its handles, with some empty ground above and below."""
        out = np.where(self.inside[:, :, None], (self.rgb - self.share * self.first.colour) / (1 - self.share), self.rgb)
        light = np.array([.299, .587, .114])
        for handle in (self.first, self.last):
            a, b = max(round(handle.x - BESIDE * self.k), 0), round(handle.x + BESIDE * self.k) + 1
            beside = self.rgb[:, a:b]
            # What is further from the ground than the handle is writing: the first letter often touches it
            writing = np.abs((beside - self.ground) @ light) > np.abs((handle.colour - self.ground) @ light) + SURE
            tinted = np.ptp(beside - self.ground, 2) > 20
            at = np.zeros(writing.shape, bool)
            at[max(handle.top, 0):handle.bottom] = True
            out[:, a:b][at & tinted & ~writing] = self.ground
        empty = np.broadcast_to(self.ground, (round(MARGIN * self.k), *out.shape[1:]))
        return np.clip(np.concatenate([empty, out, empty]), 0, 255).astype(np.uint8), len(empty)


def _marking(rgb, k):
    """The only one on the picture, None if there is none, if there are several, or if one of its ends is not on the screen."""
    colour = np.ptp(rgb, 2)
    handles = next((found for least in STRONG for found in [_handles(rgb, colour > least, k)] if len(found) == 2), None)
    if not handles:
        return None
    first, last = sorted(handles, key=lambda h: not h.first)
    if first.first == last.first or np.abs(first.colour - last.colour).max() > 2 * OFF:
        return None
    if last.top < first.top - k or (last.x <= first.x and last.top < (first.top + first.bottom) / 2):  # one below the other or side by side
        return None
    marking = _Marking(rgb, k, first, last)
    return marking if marking.share is not None and marking.look() else None


def _rows(lines):
    """Pieces that stand side by side are one line: [[Word]]"""
    rows = []
    for line in lines:
        if rows and rows[-1][0] - line.y > 0.5 * line.h:
            rows[-1][0] = max(rows[-1][0], line.y + line.h)
            rows[-1][1].extend(line.words)
        else:
            rows.append([line.y + line.h, [*line.words]])
    return [sorted(words, key=lambda w: w.x) for _, words in rows]


def _flow(rows, edge):
    """One text of the lines. A line ends by itself where the next word would not have fitted, and by a line break where it would have."""
    text = ""
    for i, row in enumerate(rows):
        if i:
            last, word = rows[i - 1][-1], row[0]
            text += "\n" if last.x + last.w + 0.25 * last.h + word.w < edge - 0.5 * last.h else " "
        text += " ".join(word.text for word in row)
    return text


def inside(picture, box, read=ocr.read):
    """The text in a frame that somebody has drawn by hand: every word whose middle lies in it, also if the frame cuts it. In units, like the answer of read."""
    left, top, right, bottom = box
    around = left - AROUND, top - AROUND / 4, right + AROUND, bottom + AROUND / 4
    words = [[w for w in line.words if left <= w.x + w.w / 2 <= right and top <= w.y + w.h / 2 <= bottom] for line in read(picture, around)]
    rows = _rows([ocr.line(kept) for kept in words if kept])
    return _flow(rows, max((word.x + word.w for row in rows for word in row), default=0))


class _Reading:
    """The marked words of one reading, in units on the cleaned picture."""

    def __init__(self, marking, picture, down, read):
        k, self.cut, self.rows = marking.k, False, []
        rows = _rows(read(picture))
        self.edge = max((word.x + word.w for row in rows for word in row), default=0)
        for row in rows:
            marked = []
            for word in row:
                middle = word._replace(y=word.y + 0.35 * word.h, h=0.3 * word.h)
                share = _part(marking.inside, middle, k, down)
                share = share.mean() if share.size else 0
                self.cut |= WHOLE[0] < share < WHOLE[1]
                if share >= WHOLE[1]:
                    marked.append(word)
            if marked:
                self.rows.append(marked)
        self.words = [word for row in self.rows for word in row]


def _part(pixels, word, k, down):
    """What of this array lies where the word stands. A word is lower than its line, so the marking covers its full height."""
    top = max(round(word.y * k) - down, 0)
    return pixels[top:max(round((word.y + word.h) * k) - down, 0), round(word.x * k):round((word.x + word.w) * k)]


def _overlooked(marking, words, down):
    """Whether there is room for a word between a handle and the first or the last one that was read in its line."""
    k = marking.k
    ends = words[0].x * k - marking.first.x, marking.last.x - (words[-1].x + words[-1].w) * k
    for handle, word, room in zip((marking.first, marking.last), (words[0], words[-1]), ends, strict=True):
        if handle.top <= (word.y + word.h / 2) * k - down <= handle.bottom and room > GAP * (handle.bottom - handle.top):
            return True
    return False


def _left_over(ink, words, k, down):
    """Square units of writing that belong to no word."""
    for w in words:
        ink[max(round((w.y - 4) * k) - down, 0):max(round((w.y + w.h + 4) * k) - down, 0), max(round((w.x - 1.5) * k), 0):round((w.x + w.w + 1.5) * k)] = False
    return ink.sum() / k ** 2


def _doubt(marking, clean, down, one, two, text):
    """Why nobody should rely on what was read. The order is that of the harm."""
    k, page = marking.k, clean[down:down + len(marking.inside)].astype(np.int16)
    if BRITTLE.search(DATE.sub("", text)):
        return "it has an address, a code or a long number in it"
    if marking.hole():
        return "something lies over it"
    if one.cut or two.cut:
        return "it begins or ends within a word"
    ink = (np.abs(page - marking.ground).max(2) > INK) & marking.inside
    colour = np.ptp(page, 2) > COLOURED[0]
    emoji = any(_part(colour, word, k, down).mean() > COLOURED[1] for word in one.words)
    if emoji or _left_over(ink, one.words, k, down) > LEFT_OVER or _overlooked(marking, one.words, down):
        return "there is something in it that cannot be read"
    if [w.text for w in one.words] != [w.text for w in two.words] or ODD.search(text) or any(row[-1].text.endswith("-") for row in one.rows[:-1]):
        return "it is not clear enough"
    return ""


def marked(picture, read=ocr.read):
    """What is marked on this picture of the iPhone. Takes about 0.1 s."""
    k = picture.width / WIDTH
    marking = _marking(np.asarray(picture.convert("RGB")).astype(np.int16), k)
    if not marking:
        return None
    clean, down = marking.clean()
    page = Image.fromarray(clean)
    one = _Reading(marking, page, down, read)
    if not one.words:
        return Marked("", "nothing can be read there")
    two = _Reading(marking, page.resize([round(n * AGAIN) for n in page.size], Image.Resampling.BICUBIC), down, read)
    text = _flow(one.rows, one.edge)
    return Marked(text, _doubt(marking, clean, down, one, two, text))
