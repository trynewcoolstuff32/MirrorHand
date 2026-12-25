# SPDX-License-Identifier: FSL-1.1-MIT
"""The text that is marked on the iPhone, read from its picture: nothing opens there, and nobody has to wait.

    found = marked(picture)     None if nothing is marked, or not all of it is on the screen
    found.text, found.doubt     doubt: why this must not pass for what stands there, empty if there is no reason

It is read and not copied. Text recognition has no doubts of its own, so everything is read twice, in two sizes. Whoever uses the text
has to tell the person where it comes from. ADR 38 has the numbers, also those from an iPhone.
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
BAR = 12, 100  # units; height of a handle beside its knob, from the smallest writing to a large title
BARE = 0.36  # of the colour of its knob that a bar has at least: a compressed picture takes some of it from thin lines
THIN = 5  # units; a handle is 2 wide. More is a button
ROUND, OVER = (7, 24), 0.2  # units; how wide a knob is, and the share of it that lies over the line. With iOS 26 it is 19 on an iPhone 14 Plus
MANY = 5000  # rows of pixels as wide as a knob: so many are a colourful picture, and to look at all of them would take seconds
SHARE = 0.06, 0.7  # of the colour of the handles that the marked ground has taken on
FULL = 0.7  # of the strongest colour of a handle that the other one has at least
OFF = 24  # levels by which that may be missed: the picture is a compressed video
PALE = 8  # levels between marked and unmarked ground; with less nobody can say where the marking ends
AROUND = 80  # units: so much of a word may lie beside a frame that somebody has drawn
CORE = 1.3  # units around the middle of a handle that are the handle itself
ROW = 3  # units of marked ground in a row of pixels, else it does not belong to the marking
HOLE = 1.7  # heights of a line without marked ground: a menu, a picture or a bar lies there
INK = 70  # levels between writing and ground
GLOW = 0.5  # of its difference in brightness from the ground: with more difference between the channels it is no writing
BESIDE = 3.5  # units around a handle that have some of its colour
NEXT = 1.8, 4  # units beside a handle: between two words nothing is written there, within one there is
LOW = 0.22  # heights of a line: a comma, a full stop, a hyphen and a quotation mark are lower, a letter is higher
ARM = 0.36, 0.54  # heights of a line from its top: there an r has its arm, which is low as well, and no sign has anything
ABOVE = (0, .17), (.28, .5)  # of the height of a line, down and to the right from the first handle: there are the dots of an Ä
SURE = 20  # levels of grey by which writing differs from a handle at least: where a letter touches one, what differs less goes with it
LEFT_OVER = 12  # square units of writing that belong to no word: a bullet, an emoji, another script
MARGIN = 14  # units of empty ground above and below what is read
SIZES = 1, 1.5, 2  # times larger for the readings: the first two that find something count. Now and then a word alone is not seen in the first
GAP = 0.5  # heights of a line between a handle and the word beside it; with more, a word has been overlooked there
WHOLE = 0.2, 0.8  # share of a word that is marked: less is none of it, more is all of it
COLOURED = 60, 0.45  # levels between the channels, and share of the box: an emoji. A coloured letter fills less
# A single wrong sign makes these useless or dangerous, and nobody sees it
BRITTLE = re.compile(
    r"@|://|www\.|\w{2,}\.[a-z]{2,}\b|[\\{}<>=|~^_#*\[\]]"  # an address, a path, a program
    r"|\b(?=\w*\d)(?=\w*[^\W\d_])\w{4,}"  # digits and letters in one word: a code, a number plate, an IBAN
    r"|\b(?!i[A-Z][a-z]+\b)\w*[a-z][A-Z]"  # capitals in the middle: a password, a name in a program, but not an iPhone
    r"|\d(?:[ .'’()/+-]{0,2}\d){5,}"  # a long number, also in groups
    r"|^\d{4,}$")  # nothing but a number: a code
SIGNS = "\"'.,:;!?()[]«»‹›„“”‚‘’…"  # may stand beside a marked word without belonging to it: two taps mark a word without its comma
EATEN = "acivq"  # what is left of g, o, j and y where the last handle covers a part of them. Hardly a word ends like this
DEEP = "gjpqyQ,;()[]34579"  # reach below the line, the digits in some fonts. If something does and another letter was read first, it was a j
BELOW = 0.84, 0.2  # heights of a line: from its top to where only these letters have something, and how far to the right the first letter goes
FRENCH = re.compile("[àâçèéêëîïôùûœ]")
ODD = re.compile(r"[•■□]\w|^[-.:,;)](?=\S)")  # a letter that was read as a bullet, or a rest of the first handle as a sign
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
    knob: int


def _knobs(strong, k):
    """Discs of a strong colour: [(row of the centre, column of the centre, size)]"""
    edge = np.diff(np.pad(strong, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    (rows, begins), (_, ends) = np.nonzero(edge == 1), np.nonzero(edge == -1)
    wide = (ends - begins >= ROUND[0] * k) & (ends - begins <= ROUND[1] * k + 3)
    if np.count_nonzero(wide) > MANY:
        return []
    open_, discs = [], []  # each: [[row, begin, end]] of rows that follow each other
    for row in np.stack([rows, begins, ends], 1)[wide].tolist():
        open_ = [disc for disc in open_ if disc[-1][0] >= row[0] - 1]
        disc = next((disc for disc in open_ if disc[-1][0] == row[0] - 1 and abs(sum(disc[-1][1:]) - sum(row[1:])) < 6 * k), None)
        if disc:
            disc.append(row)
        else:
            open_.append([row])
            discs.append(open_[-1])
    found = []
    for disc in discs:
        middle, size = disc[len(disc) // 2], max(end - begin for _, begin, end in disc)
        # The rows at the top and at the bottom are too short to be here
        if size - (middle[2] - middle[1]) < 2 * k and abs(len(disc) - max(size ** 2 - (ROUND[0] * k) ** 2, 0) ** .5) < max(4 * k, 5):
            found.append((middle[0], (middle[1] + middle[2]) / 2, size))
    return found


def _bar(colour, least, k, y, x, size, way):
    """The thin line that begins at this knob and goes up (-1) or down (1): (the row where it ends, its column), or None"""
    begin, reach = round(y + way * (size / 2 + 2 * k)), round((BAR[1] + size) * k)
    rows = colour[begin:begin + reach] if way > 0 else colour[max(begin - reach, 0):max(begin, 0)][::-1]
    a, thin = max(round(x - THIN * k / 2), 0), rows[:, max(round(x - THIN * k / 2), 0):round(x + THIN * k / 2) + 1] > least
    there = thin.any(1)
    pale = int(there.argmax()) if there.any() else len(there)  # a compressed picture mixes the end of the knob with the ground
    thin, there = thin[pale:], there[pale:]
    high = len(there) if there.all() else int(there.argmin())
    if pale > 4 * k or high < BAR[0] * k or np.median(thin[:high].sum(1)) >= THIN * k:
        return None
    return begin + way * (pale + high), a + float(np.median(thin[:high] @ np.arange(thin.shape[1]) / thin[:high].sum(1))) + .5


def _handles(rgb, colour, least, k):
    """colour: of each pixel, how far it is from grey; least: what counts as strong"""
    found = []
    for y, x, size in _knobs(colour > least, k):
        at = min(round(x), colour.shape[1] - 1)
        # With less, marked ground above or below the bar would make it longer
        up, down = (_bar(colour, max(BARE * colour[y, at], least), k, y, x, size, way) for way in (-1, 1))
        if bool(up) != bool(down):
            middle = np.median(rgb[max(y - 1, 0):y + 2, max(at - 1, 0):at + 2].reshape(-1, 3), 0)
            begins = y + (1 if down else -1) * (.5 - OVER) * size  # there the line begins
            top, bottom = (round(begins), down[0]) if down else (up[0], round(begins))
            found.append(_Handle((down or up)[1], max(top, 0), bottom, bool(down), middle, size))
    # What is written on marked ground can look like handles, but only in a pale colour
    full = max((np.ptp(h.colour) for h in found), default=0)
    return [h for h in found if np.ptp(h.colour) > FULL * full]


def _ground(rgb, handle, side, k):
    """What lies beside a handle, to the left (-1) or to the right (1). Writing has many shades there, the ground has one."""
    near, far = sorted(round(handle.x + side * d * k) for d in (3, 9))
    strip = rgb[handle.top:handle.bottom, max(near, 0):max(far, 0)].reshape(-1, 3)
    if not len(strip):
        return None
    shades, times = np.unique(strip // 16, axis=0, return_counts=True)
    return np.median(strip[np.abs(strip - (shades[times.argmax()] * 16 + 8)).max(1) <= 16], 0)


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
        self.k = k
        self.first, self.last = (h._replace(top=h.top - above, bottom=h.bottom - above) for h in (first, last))
        self.rgb = rgb = rgb[above:last.bottom + round(2 * k)]
        self.ground, self.marked, end = _ground(rgb, self.first, -1, k), _ground(rgb, self.first, 1, k), _ground(rgb, self.last, -1, k)
        self.share = None
        if self.ground is not None and end is not None and np.abs(end - self.marked).max() <= OFF:
            self.share = _tinted(self.ground, self.marked, first.colour)
        if self.share is not None:  # a knob has a shadow, and only further away are the colours what they are everywhere else
            self.ground, self.marked = (self._mostly(colour) for colour in (self.ground, self.marked))
            self.share = _tinted(self.ground, self.marked, first.colour)

    def _mostly(self, colour):
        """The colour that most of what is like this one has."""
        alike = self.rgb[np.abs(self.rgb - colour).max(2) <= OFF / 2]
        return np.array([np.bincount(channel).argmax() for channel in np.maximum(alike, 0).T], float) if len(alike) else colour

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
        reach, close = round((one.bottom - one.top) / 4), round(2 * self.k)
        for y in range(max(one.top, 0), min(two.bottom, len(near))):
            if not any(i in ends for i in range(y - close, y + close + 1)):  # a compressed picture has rows where hardly anything has the right colour
                continue
            # A letter at the very edge hides the marked ground there, but not in all rows of its line
            around = [ends[i] for i in range(y - reach, y + reach + 1) if i in ends]
            left, right = min(a for a, _ in around), max(b for _, b in around)
            if y < one.bottom:
                left = round(one.x)
            if y >= two.top:
                right = round(two.x)
            inside[y, left:right + 1] = True
        return inside

    def edge(self):
        """How far the lines reach to the right, in units: where a marking goes on in the next line, all the ground up to there is marked."""
        columns = np.flatnonzero(self.inside[:max(self.last.top, 0)].any(0))
        return columns[-1] / self.k if columns.size else 0

    def hole(self):
        """Something lies over the marking or between two parts of it."""
        rows = np.flatnonzero(self.inside.any(1))
        return np.diff(rows, prepend=self.first.top, append=self.last.bottom).max() > HOLE * (self.first.bottom - self.first.top)

    def _parts(self, handle):
        """The bar of a handle, and what of its knob lies over the line or just beside it: [(how far from the middle, rows)]"""
        over = round(handle.knob * OVER + 2 * self.k)
        rows = slice(0, max(handle.top, 0) + over) if handle.first else slice(max(handle.bottom - over, 0), None)
        return (BESIDE * self.k, slice(max(handle.top, 0), handle.bottom)), (handle.knob / 2 + 2 * self.k, rows)

    def _writing(self, handle, a, b):
        """What is further from the ground than this handle, in these columns: the first letter often touches it."""
        light = np.array([.299, .587, .114])
        bar = np.median(self.rgb[max(handle.top, 0):handle.bottom, max(int(handle.x) - 1, 0):int(handle.x) + 2], 0)  # may be darker than its knob
        return np.abs((self.rgb[:, max(a, 0):max(b, 0)] - self.ground) @ light) > np.abs(([handle.colour, *bar] - self.ground) @ light).max() + SURE

    def _ink(self, ground, rows, a, b):
        """What is written there, but not the glow of a handle: that has more colour for its brightness."""
        part = self.rgb[rows, max(a, 0):max(b, 0)] - ground
        light = np.abs(part @ np.array([.299, .587, .114]))
        return (light > INK) & (np.ptp(part, 2) <= GLOW * light)

    def deep(self):
        """The first letter reaches below the line."""
        high = self.first.bottom - self.first.top
        rows = slice(max(self.first.top, 0) + round(BELOW[0] * high), self.first.bottom)
        return self._ink(self.marked, rows, round(self.first.x + CORE * self.k), round(self.first.x + BELOW[1] * high)).any()

    def goes_on(self, handle):
        """Something as high as a letter is written just outside of this end of the marking."""
        near, far = (round(d * self.k) for d in NEXT)
        columns = (round(handle.x) - far, round(handle.x) - near) if handle.first else (round(handle.x) + near, round(handle.x) + far)
        rows = np.flatnonzero(self._ink(self.ground, slice(max(handle.top, 0), handle.bottom), *columns).any(1))
        if not rows.size:
            return False
        top, bottom = (row / (handle.bottom - handle.top) for row in (rows[0], rows[-1] + 1))
        return bottom - top >= LOW or ARM[0] < (top + bottom) / 2 < ARM[1]

    def hidden(self):
        """The knob or something that is written lies where the first letter would have its dots or its accent."""
        high = self.first.bottom - self.first.top
        (top, bottom), (left, right) = ABOVE
        part = self.near[max(self.first.top, 0) + round(top * high):max(self.first.top, 0) + round(bottom * high),
                         round(self.first.x + left * high):round(self.first.x + right * high)]
        return part.size and part.mean() < .8

    def clean(self):
        """The lines without the colour of the marking and without its handles, with some empty ground above and below."""
        out = np.where(self.inside[:, :, None], (self.rgb - self.share * self.first.colour) / (1 - self.share), self.rgb)
        for handle, near, rows in [(h, near, rows) for h in (self.first, self.last) for near, rows in self._parts(h)]:
            a, b = max(round(handle.x - near), 0), round(handle.x + near) + 1
            beside = self.rgb[:, a:b]
            writing = self._writing(handle, a, b)
            tinted = np.ptp(beside - self.ground, 2) > 20
            at = np.zeros(writing.shape, bool)
            at[rows] = True
            out[:, a:b][at & tinted & ~writing] = self.ground
        for handle in self.first, self.last:
            if not self.goes_on(handle):  # a comma that stands there would be read as a part of the word. The words further away help to read
                near, far = sorted(max(round(handle.x + side * (-1 if handle.first else 1) * self.k), 0) for side in (1, NEXT[1] + 1))
                out[max(handle.top, 0):handle.bottom, near:far] = self.ground
        empty = np.broadcast_to(self.ground, (round(MARGIN * self.k), *out.shape[1:]))
        return np.clip(np.concatenate([empty, out, empty]), 0, 255).astype(np.uint8), len(empty)


def _marking(rgb, k):
    """The only one on the picture, None if there is none, if there are several, or if one of its ends is not on the screen."""
    colour = np.ptp(rgb, 2)
    handles = next((found for least in STRONG for found in [_handles(rgb, colour, least, k)] if len(found) == 2), None)
    if not handles:
        return None
    first, last = sorted(handles, key=lambda h: not h.first)
    if abs(first.x - last.x) < THIN * k and first.bottom > last.bottom + 2 * k:  # one stands right below the other, and together they look like one
        middle = (first.top + last.bottom) // 2
        first, last = first._replace(bottom=middle), last._replace(top=middle)
    if first.first == last.first or np.abs(first.colour - last.colour).max() > 2 * OFF:
        return None
    if last.top < first.top - 3 * k or (last.x <= first.x and last.top < (first.top + first.bottom) / 2):  # one below the other or side by side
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
        rows, beside = _rows(read(picture)), [None, None]
        self.edge = max([marking.edge(), *(word.x + word.w for row in rows for word in row)])
        for row in rows:
            marked, others = [], {}
            for at, word in enumerate(row):
                middle = word._replace(y=word.y + 0.35 * word.h, h=0.3 * word.h)
                share = _part(marking.inside, middle, k, down)
                share = share.mean() if share.size else 0
                self.cut |= WHOLE[0] < share < WHOLE[1]
                if share >= WHOLE[1]:
                    marked.append(word)
                    others.setdefault(0, row[at - 1] if at else None)
                    others[1] = row[at + 1] if at + 1 < len(row) else None
            if marked:
                beside = [beside[0] if self.rows else others[0], others[1]]
                self.rows.append(marked)
        for handle, row, at, other in zip((marking.first, marking.last), self.rows[:1] + self.rows[-1:], (0, -1), beside, strict=False):
            if marking.goes_on(handle):
                self._without_sign(row, at, other, handle.x / k)
        self.words = [word for row in self.rows for word in row]

    def _without_sign(self, row, at, other, x):
        """Something is written just beside the first (0) or the last (-1) marked word: a sign that does not belong to it, or the rest of the word."""
        word = row[at]
        inner = word.text.rstrip(SIGNS) if at else word.text.lstrip(SIGNS)
        if (word.x + word.w - x if at else x - word.x) > 1:
            if inner and len(word.text) - len(inner) == 1:
                row[at] = word._replace(text=inner)
                return
        elif other and not other.text.strip(SIGNS):
            return
        self.cut = True


def _part(pixels, word, k, down):
    """What of this array lies where the word stands. A word is lower than its line, so the marking covers its full height."""
    top = max(round(word.y * k) - down, 0)
    return pixels[top:max(round((word.y + word.h) * k) - down, 0), round(word.x * k):round((word.x + word.w) * k)]


def _overlooked(marking, words, down):
    """Whether there is room for a word between a handle and the first or the last one that was read, or none was read in the line of the handle."""
    k = marking.k
    ends = words[0].x * k - marking.first.x, marking.last.x - (words[-1].x + words[-1].w) * k
    for handle, word, room in zip((marking.first, marking.last), (words[0], words[-1]), ends, strict=True):
        if not handle.top <= (word.y + word.h / 2) * k - down <= handle.bottom or room > GAP * (handle.bottom - handle.top):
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
    first, last = text[0], text[-1]
    accent = first in "AOU0" or first == "E" and FRENCH.search(text)
    covered = last in EATEN or first == "3" or first not in DEEP and marking.deep() or accent and marking.hidden()
    if covered or [w.text for w in one.words] != [w.text for w in two.words] or ODD.search(text) or any(row[-1].text.endswith("-") for row in one.rows[:-1]):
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
    readings = []
    for times in SIZES:
        reading = _Reading(marking, page.resize([round(n * times) for n in page.size], Image.Resampling.BICUBIC), down, read)
        readings += [reading] if reading.words else []
        if len(readings) == 2:
            break
    if not readings:
        return Marked("", "nothing can be read there")
    one, two = readings[0], readings[-1]
    text = _flow(one.rows, one.edge)
    if one is two:
        return Marked(text, "it is not clear enough")
    return Marked(text, _doubt(marking, clean, down, one, two, text))
