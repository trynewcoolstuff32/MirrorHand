# SPDX-License-Identifier: FSL-1.1-MIT
"""What can be used on the screen: switches, icons, buttons, fields, rows and paragraphs.

    find(picture, words) -> (Element, Element, ...), ("more below",)

Works without a trained model. The picture is split into cells of 4 x 4 points, and a cell counts if an edge runs through it.
Cells that touch form a blob: an icon, a photo, the outline of a button or a line between two rows. The words from text
recognition are taken out first, so what is left is not text.
"""

import math
import re
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from PIL import Image

from mirrorhand.model import WIDTH, Element
from mirrorhand.symbols import ink_of, is_like, name_all, patch_of, unframe

DIALOG, MORE = "dialog in front; the page behind is left out", "more below"
CELL = 4
FINE, CLEAR, STRONG = 12, 36, 64  # grey levels across two points: the edge of a card on black, a symbol, writing on a photo
EDGE_ZONE = 150  # points at the upper and lower edge, where a page goes on under the bars
SHARP, CRISP = .32, .55  # see _sharpness: below the first a word is blurred, if half of the words of the page are above the second
EVEN = 40  # grey levels: between photos a line of the ground differs less from one end to the other, also in a compressed picture
TINTED = 50  # difference between the colour channels: a link is blue, writing is black, white or grey
SOLID = 0.4  # share of cells with an edge: photos and symbols have more, outlines at most a third
SMALL = 76  # points: the largest symbol, including the circle around it
KEY = 128  # points: the largest surface of a single button, such as the key of a calculator


@dataclass(slots=True)
class _Part:
    """Something on the page while it is being understood."""

    x0: float
    y0: float
    x1: float
    y1: float
    kind: str = "text"  # also «sign», «frame» and «image» before the page is understood
    text: str = ""
    state: str = ""
    size: float = 0.0  # of the font
    base: float = 0.0  # the line the letters stand on
    lines: int = 1
    lead: object = None  # the symbol right in front of it
    ink: tuple = ()  # colour of the writing
    words: tuple = ()  # its words with their places
    room: tuple = ()  # free space around it: left, top, right, bottom
    first: float = 0.0  # width of the first word
    last: float = 0.0  # width of the last line
    group: int = -1  # number of its blob
    frame: str = ""  # of a symbol: «circle», «box»
    filled: bool = False
    plain: bool = False  # nothing in the frame
    touching: bool = False  # part of an outline in the fine cells
    was: tuple = ()  # of a single letter: the symbols at its place

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def box(self):
        return self.x0, self.y0, self.x1, self.y1

    @property
    def empty(self):
        """An empty box to tick."""
        return self.frame == "box" and self.plain and not self.filled

    def holds(self, other, slack=2):
        return self.x0 - slack <= other.cx <= self.x1 + slack and self.y0 - slack <= other.cy <= self.y1 + slack

    def grow(self, other):
        self.x0, self.y0 = min(self.x0, other.x0), min(self.y0, other.y0)
        self.x1, self.y1 = max(self.x1, other.x1), max(self.y1, other.y1)


def _parallel(a, b):
    """Whether two parts are strokes of the same length side by side. One of them may already consist of two."""
    for (a0, a1, a2, a3), (b0, b1, b2, b3) in ((a.box, b.box), ((a.y0, a.x0, a.y1, a.x1), (b.y0, b.x0, b.y1, b.x1))):
        length, thin, thick = a2 - a0, min(a3 - a1, b3 - b1), max(a3 - a1, b3 - b1)
        if (16 <= length <= 64 and max(abs(a0 - b0), abs(a2 - b2)) <= CELL and thin <= .5 * length
                and thick <= .7 * length and 0 < max(a1, b1) - min(a3, b3) <= .5 * length and max(a3, b3) - min(a1, b1) <= 1.2 * length):
            return True
    return False


def _overlap(a0, a1, b0, b1):
    return min(a1, b1) - max(a0, b0)


def _touch(a, b):
    return _overlap(a.x0, a.x1, b.x0, b.x1) > 0 and _overlap(a.y0, a.y1, b.y0, b.y1) > 0


# ---------- Picture ----------

def _blobs(cells):
    """Groups of touching cells: a box with the number of cells for each, and a map with the number of the group per cell."""
    h, w = cells.shape
    groups = np.full((h, w), -1)
    line = np.zeros((h, w + 2), bool)  # one empty column on both sides, so that no run crosses into the next row
    line[:, 1:-1] = cells
    line = line.ravel()
    turns = np.flatnonzero(line[1:] != line[:-1]) + 1
    start, end, stride = turns[::2], turns[1::2], w + 2
    if not len(start):
        return np.zeros((0, 5), int), groups
    # Runs of the next row that touch, also over a corner
    first, last = np.searchsorted(end, start + stride), np.searchsorted(start, end + stride, "right")
    count = np.maximum(last - first, 0)
    a = np.repeat(np.arange(len(start)), count)
    b = np.arange(len(a)) - np.repeat(np.cumsum(count) - count - first, count)
    group = np.arange(len(start))
    while True:
        fresh, low = group.copy(), np.minimum(group[a], group[b])
        np.minimum.at(fresh, group[a], low)
        np.minimum.at(fresh, group[b], low)
        while not np.array_equal(fresh, fresh[fresh]):
            fresh = fresh[fresh]
        if np.array_equal(fresh, group):
            break
        group = fresh
    _, group = np.unique(group, return_inverse=True)
    y, x0, x1 = start // stride, start % stride - 1, (end - 1) % stride
    boxes = np.zeros((group.max() + 1, 5), int)
    boxes[:, :2] = h + w
    for column, value, pick in ((0, x0, np.minimum), (1, y, np.minimum), (2, x1, np.maximum), (3, y + 1, np.maximum), (4, x1 - x0, np.add)):
        pick.at(boxes[:, column], group, value)
    groups[cells] = np.repeat(group, end - start)
    return boxes, groups


class _Page:
    """The picture with its short side at 500 points, fewer if everything on it is larger, and the cells that contain an edge.

    Only the grey picture is brought to this size as a whole. Of the colours just the few parts are needed that somebody looks at.
    """

    def __init__(self, picture, larger=1.0):
        self.picture = picture if picture.mode == "RGB" else picture.convert("RGB")
        k = WIDTH / larger / min(picture.size)
        self.w, self.h = round(picture.width * k), round(picture.height * k)
        self.k = self.w / WIDTH
        grey = self.picture.convert("L")
        self.grey = grey = np.asarray(grey if k == 1 else grey.resize((self.w, self.h), Image.Resampling.BOX))
        step = np.zeros((-(-self.h // CELL) * CELL, -(-self.w // CELL) * CELL), np.uint8)
        step[1: self.h - 1, : self.w] = self._change(grey[2:], grey[:-2])
        np.maximum(step[: self.h, 1: self.w - 1], self._change(grey[:, 2:], grey[:, :-2]), out=step[: self.h, 1: self.w - 1])
        self.fine, self.clear, self.strong = (self._cells(step > limit) for limit in (FINE, CLEAR, STRONG))
        self.words, self.faint = [], []  # all that were read, and those of them that are blurred

    @staticmethod
    def _change(a, b):
        return np.maximum(a, b) - np.minimum(a, b)

    @staticmethod
    def _cells(points):
        """One cell for 4 x 4 points: four neighbours in a row are looked at as one number."""
        return (points.view(np.uint32) != 0).reshape(-1, CELL, points.shape[1] // CELL).any(1)

    def hide(self, parts):
        """Take writing out of the cells, so that only shapes are left."""
        self.hidden, self.edges = parts, self.fine.copy()
        for p in parts:
            where = slice(max(int(p.y0 - 1) // CELL, 0), int(p.y1 + 1) // CELL + 1), slice(max(int(p.x0 - 1) // CELL, 0), int(p.x1 + 1) // CELL + 1)
            self.fine[where] = self.clear[where] = self.strong[where] = False

    def areas(self):
        """Everything that is not writing: symbols, outlines with separators, and pictures."""
        self.noise = self._noise()
        self.cells = np.where(self.noise, self.strong, self.fine)
        boxes, self.groups = _blobs(self.cells)
        symbols, frames, pictures = [], [], []
        for i, (x0, y0, x1, y1, n) in enumerate(boxes.tolist()):
            w, h = x1 - x0, y1 - y0
            part = _Part(x0 * CELL, y0 * CELL, min(x1 * CELL, self.w), min(y1 * CELL, self.h), "icon", group=i, size=n / (w * h))
            if max(w, h) * CELL <= SMALL and max(w, h) > 1:
                symbols.append(part)
            elif min(w, h) > 5 and n > SOLID * w * h:
                bar = h * CELL <= SMALL and w > 2.5 * h or h * CELL <= 100 and w > 1.6 * h and any(part.holds(t) for t in self.hidden)
                part.kind, part.filled = "frame" if bar else "image", bar
                (frames if bar else pictures).append(part)
            else:
                part.kind = "frame"
                frames.append(part)
        self.parts = symbols + frames + pictures
        symbols = self._joined(symbols)
        # A symbol that touches an outline in the fine cells, such as the microphone in a field, stands alone in the clear or the strong ones.
        # It needs a name, else it is a piece of the outline
        outlines = np.isin(self.groups, [f.group for f in frames if not f.filled])
        for cells in (self.strong,) if self.noise.any() else (self.clear, self.strong):
            for x0, y0, x1, y1, n in _blobs(cells & outlines)[0].tolist():
                if 3 < max(x1 - x0, y1 - y0) <= SMALL // CELL and n > .3 * (x1 - x0) * (y1 - y0):
                    part = _Part(x0 * CELL, y0 * CELL, x1 * CELL, y1 * CELL, "icon", group=int(self.groups[y0: y1, x0: x1].max()), touching=True)
                    if not any(s.holds(part) for s in symbols):
                        symbols.append(part)
        return symbols, frames, pictures

    def _joined(self, symbols):
        """Strokes of the same length side by side are one symbol: the three of a menu, the two of pause."""
        out, strokes = [], []
        for s in symbols:
            stroke = s.size > .85 and max(s.w, s.h) >= 16
            other = next((o for o in strokes if _parallel(o, s)), None) if stroke else None
            if other:
                y0, x0, y1, x1 = (int(n) // CELL for n in (s.y0, s.x0, s.y1, s.x1))
                zone = self.groups[y0: y1 + 1, x0: x1 + 1]
                zone[zone == s.group] = other.group
                other.grow(s)
            else:
                out.append(s)
                strokes += [s] * stroke
        return out

    def _noise(self):
        """Cells on a photo: around them nearly half of all cells have an edge. Counts only if this is a large part of the screen."""
        r = 8
        total = np.pad(self.fine, ((r + 1, r), (r + 1, r))).cumsum(0, np.int32).cumsum(1)
        side = 2 * r + 1
        around = total[side:, side:] - total[:-side, side:] - total[side:, :-side] + total[:-side, :-side]
        high, wide = (np.minimum(np.arange(n) + r + 1, n) - np.maximum(np.arange(n) - r, 0) for n in self.fine.shape)
        noise = around > .42 * high[:, None] * wide
        return noise if noise.mean() > .2 else np.zeros_like(noise)

    def cut(self, part, edge=0, every=1):
        """The points of a part as (height, width, 3), or only every fourth, for example."""
        x0, y0 = max(int(part.x0) - edge, 0), max(int(part.y0) - edge, 0)
        x1, y1 = min(math.ceil(part.x1) + edge, self.w), min(math.ceil(part.y1) + edge, self.h)
        kx, ky = self.picture.width / self.w, self.picture.height / self.h
        if every == kx == ky == 1:
            return np.asarray(self.picture.crop((x0, y0, x1, y1))).astype(np.int16)
        box = x0 * kx, y0 * ky, min(x1 * kx, self.picture.width), min(y1 * ky, self.picture.height)
        size = max((x1 - x0) // every, 1), max((y1 - y0) // every, 1)
        return np.asarray(self.picture.resize(size, Image.Resampling.BOX if every == 1 else Image.Resampling.NEAREST, box)).astype(np.int16)

    def blurred(self, part):
        """Whether it has slid under a bar, where iOS blurs it: nobody can read or touch it there."""
        if part.y1 > EDGE_ZONE and part.y0 < self.h - EDGE_ZONE or self._sharpness(part) >= SHARP:
            return False
        return not self.soft

    @cached_property
    def soft(self):
        """The picture as a whole is not sharp, as after strong compression. Then nothing can be said about one part of it."""
        return np.median([self._sharpness(w) for w in self.words if EDGE_ZONE < w.cy < self.h - EDGE_ZONE] or [0]) < CRISP

    def _sharpness(self, part):
        """The eighth largest step from one point to the next, as a share of the whole contrast. A single step may be noise.

        In 1400 sharp words it was .40 or more, also when compressed or in another size, and in blurred ones .25.
        """
        points = self.grey[max(int(part.y0) - 1, 0): int(part.y1) + 2, max(int(part.x0) - 1, 0): int(part.x1) + 2].astype(np.int16)
        steps = np.concatenate([np.abs(np.diff(points, axis=axis)).ravel() for axis in (0, 1)])
        return np.partition(steps, -8)[-8] / max(np.ptp(points), 1)

    def alone(self, symbol):
        """Whether the ground on the four sides of a symbol is even, as on a button. The corners may stick out of a round one."""
        x0, y0, x1, y1 = (int(v) // CELL for v in symbol.box)
        sides = self.edges[max(y0 - 2, 0): y1 + 2, x0:x1], self.edges[y0:y1, max(x0 - 2, 0): x1 + 2]
        around, inside = sum(s.sum() for s in sides), 2 * self.edges[y0:y1, x0:x1].sum()
        return around - inside < .25 * (sum(s.size for s in sides) - 2 * (y1 - y0) * (x1 - x0))

    def on_top(self, symbol):
        """Whether a symbol lies on a photo as a button: it has a name, and a frame or an even ground around it."""
        return bool(symbol.text and (symbol.frame or self.alone(symbol)))

    def slim(self, part):
        """Width of the shape for a height of 1."""
        shape = ink_of(self.cut(part, 1)) > 100
        across, down = (np.flatnonzero(shape.any(axis)) for axis in (0, 1))
        return (np.ptp(across) + 1) / (np.ptp(down) + 1) if len(across) else 0

    def ink(self, part):
        """Colour of the ground and of the writing: the points that differ most from the ground. The first letters are enough."""
        if not part.ink:
            points = self.cut(_Part(part.x0, part.y0, min(part.x1, part.x0 + 60), min(part.y1, part.y0 + 24))).reshape(-1, 3)
            ground = np.median(points, 0)
            far = np.abs(points - ground).sum(1)
            part.ink = ground, points[far >= .75 * far.max()].mean(0)
        return part.ink

    def weight(self, part):
        """Share of the ink in the box of a text: about a third more in bold writing."""
        ground, ink = self.ink(part)
        return float(np.clip((self.cut(part) - ground) @ (ink - ground) / max(((ink - ground) ** 2).sum(), 1), 0, 1).mean())


# ---------- Writing ----------

_TALL = re.compile(r"[^\W_a-z]|[bdfhijklt]")  # reaches the full height, all others end lower
_DEEP = re.compile(r"[gjpqyQ,;()„]")  # reaches below the line
_CLOSING = re.compile(r"[.…,:;!?%€$°)»“\"']+")
DIGITS = str.maketrans("IlOo|", "11001")  # as what recognition takes them in front of the small ring of a temperature
_LIKE_SYMBOLS = set("OQCXVDUGoxvcul")  # letters that text recognition reads out of rings, crosses, arrows and magnifiers


def _plain(text):
    """Only letters and digits, to compare."""
    return re.sub(r"[\W_]", "", text).lower()


def _is_word(text, part):
    """Whether this is surely writing. Recognition also reads letters out of symbols: zeros out of rings, two or three high ones out of others."""
    if sum(c.isalnum() for c in text) < 2 or re.fullmatch("[O0oQ]+", text) or not .15 < part.w / (len(text) * part.size) < 1.1:
        return False
    if part.h > 40 and len(set(text)) <= len(text) / 2 and not re.search("[1-9]", text):
        return False  # the keys of a keyboard or a calculator: «oaoaoo», «000'»
    return len(text) > 3 or part.h < 24 or bool(re.fullmatch(r"[\d.,:]*[2-9][\d.,:]*", text))


def _words(lines, page, k):
    """Texts from recognition word by word. Single signs may just as well be symbols and get the kind «sign»."""
    words = []
    for x, y, w, h, text in lines:
        # What sticks out over the edge a little is cut off there. The rest cannot have been read on this picture
        inside = _overlap(x * k, (x + w) * k, 0, page.w), _overlap(y * k, (y + h) * k, 0, page.h)
        if min(w, h) * k < 2 or inside[0] < .6 * w * k or inside[1] < .6 * h * k:
            continue
        x, y, w, h = max(x, 0), max(y, 0), inside[0] / k, inside[1] / k
        deep = .2 if _DEEP.search(text) else 0
        size = max((h * k - 1) / ((.72 if _TALL.search(text) else .53) + deep), 1)  # boxes are one point too high
        step, at = w * k / max(len(text), 1), 0
        for word in text.split():
            at = text.index(word, at)
            part = _Part(x * k + at * step, y * k, x * k + (at + len(word)) * step, (y + h) * k, "sign", word, size=size, base=(y + h) * k - deep * size)
            at += len(word)
            if re.search(r"(?<![^\W\d_])[\dIlOo|]+[0oO]$", word) and _ring(page, part):
                part.text = re.sub(r"[\dIlOo|]+$", lambda m: m[0].translate(DIGITS), word[:-1]) + "°"
            if _is_word(word, part):
                part.kind = "text"
            words.append(part)
    page.words, out = page.words or words, []  # those of the second look are few
    for word in words:
        (page.faint if page.blurred(word) else out).append(word)
    return out


def _ring(page, part):
    """Where the small ring behind a number begins, or None: recognition reads 30 for 3°. It hangs above the line, the digit before it stands on it."""
    ink = ink_of(page.cut(part)) > 100
    columns = np.flatnonzero(ink.any(0))
    if len(columns) < 8:
        return None
    gaps = columns[np.flatnonzero(np.diff(columns) > 1) + 1]  # where a sign begins behind an empty column
    for x in [*gaps[-1:], int(columns[-1] + 1 - .4 * len(ink))]:  # without an empty column it is about as wide as this
        sign, before = (np.flatnonzero(points.any(1)) / len(ink) for points in (ink[:, x:], ink[:, max(int(x - .5 * len(ink)), 0): max(x - 1, 0)]))
        if len(sign) and len(before) and sign[0] < .25 < sign[-1] < .65 and before[-1] > .8 and .15 < (columns[-1] - x) / len(ink) < .6:
            return max(int(part.x0), 0) + int(x)
    return None


def _follows(last, word):
    """Whether a word continues a line: at the same height, and with no more than a space in between."""
    size = max(last.size, word.size)
    if not -.4 * size < word.x0 - last.x1 < .62 * size:
        return False
    if "sign" in (last.kind, word.kind):
        sign, known = (word, last) if word.kind == "sign" else (last, word)
        line = size if last.kind == word.kind else known.size  # between two signs, a dot says nothing about the size of the writing
        return _overlap(last.y0, last.y1, word.y0, word.y1) > .5 * min(last.h, word.h) and sign.h < 1.4 * line
    return abs(last.base - word.base) < .25 * size and .72 < last.size / word.size < 1.4


def _is_text(sign, size):
    """Whether a single sign at the end of a line belongs to the text."""
    return bool(_CLOSING.fullmatch(sign.text)) or sign.text.isalnum() and sign.text not in _LIKE_SYMBOLS and .8 < sign.size / size < 1.25


def _lines(words):
    """Words side by side as one text. Single signs at its ends that may be symbols are returned separately."""
    rows, lines, signs = {}, [], []
    for word in sorted(words, key=lambda w: w.x0):
        row = int(word.cy // 16)
        near = [line for r in (row - 1, row, row + 1) for line in rows.get(r, ()) if _follows(line[-1], word)]
        if near:
            max(near, key=lambda line: line[-1].x1).append(word)
        else:
            lines.append([word])
            rows.setdefault(row, []).append(lines[-1])
    texts = []
    for line in lines:
        known = [w for w in line if w.kind == "text"]
        size = float(np.median([w.size for w in known])) if known else 0
        for end in (-1, 0):
            while line and line[end].kind == "sign" and not (known and _is_text(line[end], size)):
                signs.append(line.pop(end))
        if line:
            text = _Part(*line[0].box, text=" ".join(w.text for w in line), size=size, base=float(np.median([w.base for w in known])),
                         first=line[0].w, words=tuple(line))
            for w in line[1:]:
                text.grow(w)
            texts.append(text)
    return texts, signs


def _continues(page, above, line):
    """Whether a line belongs to the paragraph above it."""
    size = above.size
    if min(line.first, above.first) < 0 or line.lead and line.lead is not above.lead:
        return False
    if not (.84 < line.size / size < 1.19 and .75 < (line.base - above.base) / size < 1.75):
        return False
    differs = np.abs(page.ink(above)[1] - page.ink(line)[1]).max()
    if line.size < .9 * size and (differs > 40 or differs > 20 and page.weight(line) < .8 * page.weight(above)):
        return False  # a title and what stands below it
    centred = abs(line.cx - above.cx) < 8
    if abs(line.x0 - above.x0) > 4 and not centred:
        return False
    # Somebody ended the line above on purpose if the next word would have had plenty of room
    spare = max(line.w, above.w) - above.last - .3 * size - line.first
    even = above.lines > 1 and abs(line.base - above.base - (above.h - line.h) / (above.lines - 1)) < 3 and np.ptp(page.ink(line)[1]) < 40
    return spare < 3 * size and (even or centred and max(line.w, above.w) < 125 or differs < 60)


def _paragraphs(page, texts):
    """Lines one below the other as one text."""
    out = []
    for line in sorted(texts, key=lambda t: t.base):
        line.last = line.w
        above = next((p for p in reversed(out) if _continues(page, p, line)), None)
        if above is None:
            out.append(line)
            continue
        hyphen = above.text.endswith("-") and line.text[0].islower()
        above.text = above.text[:-1] + line.text if hyphen else f"{above.text} {line.text}"
        above.grow(line)
        above.base, above.last, above.lines, above.words = line.base, line.w, above.lines + 1, above.words + line.words
    return out


def _links(page, texts):
    """Coloured words at the end of a longer text are a link that needs a place of its own: it is not where the middle of the text is."""
    out = []
    for t in texts:
        out.append(t)
        n = len(t.words)
        if t.w < 200 and t.lines == 1 or n < 3 or np.ptp(page.ink(t)[1]) > TINTED:
            continue
        while n > 1 and (not _plain(t.words[n - 1].text) or np.ptp(page.ink(t.words[n - 1])[1]) > TINTED):
            n -= 1
        link = t.words[n:]
        text = " ".join(w.text for w in link)
        if not _plain(text) or not t.text.endswith(f" {text}"):
            continue
        last = [w for w in link if abs(w.base - link[-1].base) < .5 * t.size]  # if it runs over two lines, one of them is enough to hit it
        out.append(_Part(*last[0].box, "button", text, size=t.size, base=last[0].base))
        for part, words in ((out[-1], last), (t, t.words[:n])):
            part.x0, part.y0, part.x1, part.y1 = words[0].box
            for w in words[1:]:
                part.grow(w)
        t.text, t.words = t.text[: -len(text) - 1], t.words[:n]
        t.lines = max(round((t.words[-1].base - t.words[0].base) / (1.2 * t.size)) + 1, 1)
    return out


# ---------- Shapes ----------

def _runs(cells, x, bottom):
    """What stands above a point, piece by piece from bottom to top, separated by free rows."""
    x0, x1, bottom = max(int(x - 52) // CELL, 0), int(x + 52) // CELL + 1, int(bottom) // CELL
    zone = cells[max(bottom - 36, 0): bottom, x0:x1]
    rows = np.flatnonzero(zone.any(1))
    for run in reversed(np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)) if len(rows) else ():
        columns = np.flatnonzero(zone[run[0]: run[-1] + 1].any(0))
        top = max(bottom - 36, 0) + run[0]
        yield _Part((x0 + columns[0]) * CELL, top * CELL, (x0 + columns[-1] + 1) * CELL, (top + len(run)) * CELL, "icon")


def _is_tile(part):
    """Whether a part has the size of an app icon. A wider one is the outline of something else."""
    return 60 <= part.h <= 96 and 60 <= part.w <= 96


def _above(page, x, bottom):
    """The part right above a name: an app icon if there is one, else what comes first in the rows of cells."""
    tile = next((p for p in page.parts if _is_tile(p) and abs(p.cx - x) < 14 and -4 <= bottom - p.y1 < 24), None)
    return tile or next((r for r in _runs(page.cells, x, bottom) if r.h > CELL), None)


def _is_label(text, largest=18):
    """Whether a text can be the name below an icon."""
    return 8 < text.size < largest and text.w < 125 and text.lines < 3


def _home(page, texts):
    """The names on a home screen as rows of (text, middle of its column), else [].

    They stand in four columns that are symmetrical to the middle, in rows of the same distance. That is enough to know where the
    icons are, even if a photo behind them hides their edges. A list with texts on the left and right has two columns, and nothing above the names.
    """
    names = [t for t in texts if _is_label(t, 30) and t.y0 > 64]  # on a photo, recognition gives too high boxes
    middle, best, step = page.w / 2, [], 0
    for t in names:
        width = abs(t.cx - middle) / (1.5 if abs(t.cx - middle) > 90 else .5)
        fitting = [n for n in names if min(abs(abs(n.cx - middle) - s * width) for s in (.5, 1.5)) < 8] if 100 < width < 130 else []
        if len(fitting) > len(best):
            best, step = fitting, float(np.median([abs(n.cx - middle) / (1.5 if abs(n.cx - middle) > 90 else .5) for n in fitting]))
    rows, line = [], {id(t): t.base - 1.17 * t.size * (t.lines - 1) for t in best}  # the first line of each name
    for t in sorted(best, key=lambda t: line[id(t)]):
        if rows and line[id(t)] - line[id(rows[-1][0])] < 6:
            rows[-1].append(t)
        else:
            rows.append([t])
    full = [line[id(row[0])] for row in rows if len(row) > 1]
    far = [b - a for i, a in enumerate(full) for b in full[i + 1:] if 100 < b - a < 150]
    if not far:
        return []
    high = float(np.median(far))
    rows = [[(t, middle + math.copysign(1.5 if abs(t.cx - middle) > 90 else .5, t.cx - middle) * step) for t in row]
            for row in rows if abs((line[id(row[0])] - full[0] + high / 2) % high - high / 2) < 8]
    icons = [page.fine[max(int(t.y0 - 88) // CELL, 0): int(t.y0 - 4) // CELL, int(x - 40) // CELL: int(x + 40) // CELL].mean() > .12
             for row in rows for t, x in row]
    return rows if np.mean(icons) > .7 and len({round(x) for row in rows for _, x in row}) > 2 else []


def _named(page, texts, text, icon):
    """The icon with its name. The name is taken out of the texts, also its second line if recognition cut one of the two."""
    rest = [t for t in texts if t is not text and abs(t.cx - text.cx) < 40 and 0 < t.base - text.base < 1.6 * text.size
            and t.size < 1.3 * text.size and t.w > 12]
    name = " ".join(t.text for t in [text, *rest] if not re.fullmatch(r"(.)\1{3,}", t.text))
    icon.text, icon.ink = re.sub(r"^\W+(?=\w)|(?<=\w)[^\w+!)…]+$", "", name), page.ink(text)  # dots around it come from the photo behind
    for t in rest:
        text.grow(t)
    icon.kind, icon.room = "icon", text.box
    texts[:] = [t for t in texts if t is not text and t not in rest]
    return icon


def _grid(page, texts, symbols, rows):
    """All icons of a home screen, each where its row and its column cross, also those whose name was not recognised, and the dock."""
    big = [p for p in page.parts if _is_tile(p)]
    columns = sorted({x for row in rows for _, x in row})
    last = [p for p in big if p.y1 > max(rows[-1][0][0].y1 + 80, page.h - 80)]
    middle, step = page.w / 2, 2 * min(abs(x - page.w / 2) for x in columns)
    side = .69 * step  # the same on every iPhone; the edges of a photo behind make it hard to measure
    gaps = [t.y0 - p.y1 for row in rows for t, x in row for p in big if abs(p.cx - x) < 8 and 0 < t.y0 - p.y1 < 24]
    gap = float(np.median(gaps)) + CELL / 2 if gaps else 10
    tiles, unnamed, dock = [], [], []
    for row in rows:
        bottom, high = float(np.median([t.y0 for t, _ in row])) - gap, 11 + 14 * max(t.lines for t, _ in row)
        tiles += [_named(page, texts, t, _Part(x - side / 2, bottom - side, x + side / 2, bottom, "icon")) for t, x in row]
        for x in columns:
            if any(x == other for _, other in row):
                continue
            name = _Part(x - 56, bottom + 3, x + 56, bottom + 3 + high)
            pieces = [t.text for t in sorted(texts, key=lambda t: (t.y0 // 8, t.x0)) if name.holds(t, 0)]
            tile = _Part(x - side / 2, bottom - side, x + side / 2, bottom, "icon", " ".join(pieces), room=name.box)
            if pieces or any(abs(p.cx - x) < 8 and abs(p.y1 - bottom) < 8 for p in big) or any(tile.holds(s, -CELL) for s in symbols):
                unnamed.append(tile)
    if len(last) > 1:
        bottom = float(np.median([p.y1 for p in last])) - CELL / 2
        shift = .5 if abs((last[0].cx - middle) / step % 1 - .5) < .2 else 0  # an even or an odd number of icons
        dock = [_Part(x - side / 2, bottom - side, x + side / 2, bottom, "icon") for n in range(-2, 3) for x in [middle + (n + shift) * step]
                if side / 2 < x < page.w - side / 2]
    return tiles, unnamed, [d for d in dock if page.cells[tuple(slice(int(a) // CELL, int(b) // CELL) for a, b in ((d.y0, d.y1), (d.x0, d.x1)))].mean() > .08]


def _tiles(page, texts):
    """Icons with their name below: share sheet, tab bar. Takes the names out of the texts."""
    tiles, labels = [], sorted((t for t in texts if _is_label(t)), key=lambda t: t.y0)
    while labels:
        row = [t for t in labels if t.y0 < labels[0].y0 + 6]
        labels = labels[len(row):]
        above = [(t, r) for t in row for r in [_above(page, t.cx, t.y0 - 1)] if r and t.y0 - r.y1 < 24]
        big = [(t, r) for t, r in above if _is_tile(r) and abs(r.cx - t.cx) < 14]
        small = [(t, r) for t, r in above if 14 <= r.h <= 44 and 12 <= r.w <= 60 and abs(r.cx - t.cx) < 8]
        tiles += [_named(page, texts, t, r) for t, r in (big if len(big) > 1 or len(row) == len(big) else small if len(small) > 1 else ()) if t in texts]
    return tiles


def _switch(page, part):
    """«on» or «off» if the part is a pill with a white knob on one side, else «»."""
    if not (48 <= part.w <= 104 and 24 <= part.h <= 52):
        return ""
    points = page.cut(part)
    ground = np.median(np.concatenate([points[:3, :3], points[:3, -3:], points[-3:, :3], points[-3:, -3:]]).reshape(-1, 3), 0)
    # On a white card the knob has the colour of the ground, and only the rim of the pill runs above and below it
    inside = np.abs(points - ground).max(2) > 8
    rows, columns = np.flatnonzero(inside.mean(1) > .15), np.flatnonzero(inside.sum(0) > 2)
    if len(rows) < 20 or not 1.4 < len(columns) / len(rows) < 2.7:
        return ""
    points = points[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1]
    h, w = points.shape[:2]
    line = np.median(points[int(.35 * h): int(.65 * h)], 0)
    left, right = line[int(.15 * w): int(.3 * w)], line[int(.7 * w): int(.85 * w)]
    knob, track = (np.median(side, 0) for side in ((right, left) if right.sum() > left.sum() else (left, right)))
    if max(np.ptp(left, 0).max(), np.ptp(right, 0).max()) > 24 or np.abs(knob - track).max() < 12 or np.ptp(knob) > 24:
        return ""
    if np.abs(points[[1, 1, -2, -2], [1, -2, 1, -2]] - ground).max() > max(.4 * np.abs(track - ground).max(), 12):
        return ""  # a pill has round ends
    return "on" if right.sum() > left.sum() else "off"


def _ringed(page, row):
    """The switch at the right end of a row that has an outline so close around it that both are one shape: Full Keyboard Access draws a blue ring
    around what is active. None if there is none."""
    if row.w < page.w / 2 or not 40 <= row.h <= 84:
        return None
    end = _Part(row.x1 - 130, row.y0, row.x1, row.y1)
    points = page.cut(end)
    inside = np.abs(points - np.median(points[len(points) // 2, :12], 0)).max(2) > 8  # not in the colour of the ground
    for x0, y0, x1, y1, _ in _blobs(inside)[0].tolist():
        part = _Part(end.x0 + x0, end.y0 + y0, end.x0 + x1, end.y0 + y1, group=row.group, touching=True)
        part.state = _switch(page, _Part(part.x0 - 2, part.y0 - 2, part.x1 + 2, part.y1 + 2)) if part.h >= 24 else ""
        if part.state:
            return part
    return None


def _keyboard(page, keys):
    """Upper edge of the keyboard on the screen, or None: two rows of small parts whose distances are multiples of the width of a key.

    One of them must hold at least nine keys. The days of a month stand in rows of seven.
    """
    keys = sorted((k for k in keys if k.cy > page.h / 2 and max(k.w, k.h) <= 40), key=lambda k: k.cy)
    rows = np.split(np.array([(k.cx, k.cy) for k in keys]).reshape(-1, 2), np.flatnonzero(np.diff([k.cy for k in keys]) > 6) + 1)
    found = []
    for row in rows:
        steps = np.diff(np.sort(row[:, 0]))
        steps = steps[steps > page.w / 16]
        key = np.percentile(steps, 25) if len(steps) > 4 else 0
        fits = np.abs(steps / key - np.round(steps / key)) < .2 if page.w / 14 < key < page.w / 8 else np.zeros(1)
        if fits.sum() > 4 and fits.mean() > .8 and np.ptp(row[:, 0]) > .55 * page.w and np.ptp(row[:, 1]) < 12:
            found.append((float(row[:, 1].mean()), key, np.ptp(row[:, 0]) / key))
    alike = [(y, wide) for y, key, wide in found if sum(abs(key - other) < 5 for _, other, _ in found) > 1]
    return min(alike)[0] - 40 if alike and max(wide for _, wide in alike) > 7.5 else None


def _dialog(page, low):
    """The box of a dialog, or None if there is any doubt. low: upper edge of the keyboard, or the lower end of the page.

    No colour outside may be as bright as on a page in use. The dialog must be narrower than any card, with closed edges all around,
    and the page behind it must look out at its sides.
    """
    limit = LIT if np.median(page.grey[ISLAND:low]) < 128 else LIT_LIGHT
    for points in (lambda: page.grey[ISLAND:low], lambda: page.cut(_Part(0, ISLAND, page.w, low)).max(2)):  # the colours take 4 ms, so they come second
        bright = points() > limit
        rows, columns = np.flatnonzero(bright.any(1)), np.flatnonzero(bright.any(0))
        if len(rows) < 8 or columns[0] < ASIDE or columns[-1] > page.w - ASIDE:
            return None
    edges, corner = page.edges, 44 // CELL
    upright, flat = edges.copy(), edges.copy()  # an edge between two cells may be in one or the other
    upright[:, 1:] |= edges[:, :-1]
    flat[1:] |= edges[:-1]
    y0, y1, middle = (rows[0] + ISLAND) // CELL, (rows[-1] + ISLAND) // CELL, (rows[0] + rows[-1] + 2 * ISLAND) // (2 * CELL)

    def wall(columns):
        """The first of the columns with an edge along the whole dialog: (column, its upper end, its lower end)."""
        for x in columns:
            gaps = np.flatnonzero(~upright[:, x])
            top, bottom = gaps[gaps < middle].max(initial=0) + 1, gaps[gaps > middle].min(initial=len(edges))
            if top <= y0 + corner and bottom >= y1 - corner and bottom - top > 8:
                return x, top, bottom
        return None

    left, right = wall(range(columns[0] // CELL + 2, ASIDE // CELL, -1)), wall(range(columns[-1] // CELL - 1, (page.w - ASIDE) // CELL))
    if not left or not right or abs(left[0] + right[0] - edges.shape[1]) > 4:
        return None
    straight = flat[:, left[0] + corner: right[0] - corner].mean(1) > .9
    above, below = np.flatnonzero(straight[: left[1] + 2]), np.flatnonzero(straight[left[2] - 2:]) + left[2] - 2
    if not len(above) or not len(below) or left[1] - above[-1] > corner + 2 or below[0] - left[2] > corner + 2:
        return None
    zone = edges[above[-1] + 2: below[0] - 1]
    if not zone[:, : left[0] - 2].any() and not zone[:, right[0] + 3:].any():
        return None
    return _Part(left[0] * CELL, int(above[-1]) * CELL, right[0] * CELL, int(below[0]) * CELL)


def _photos(page):
    """Photos in rows, as in a library or a picker: pieces of one size with narrow, straight gaps of one colour between them."""
    def stretches(line):
        return np.flatnonzero(np.diff(np.r_[False, line, False])).reshape(-1, 2)

    best = []
    bands = [b for b in stretches(np.ptp(page.grey, 1) > EVEN) if 56 < b[1] - b[0] < 260]
    for high in {b[1] - b[0] for b in bands}:
        rows = [b for b in bands if abs(b[1] - b[0] - high) < 4]
        # Something may lie over the photos, such as a title: most of the rows decide
        columns = stretches(np.mean([np.ptp(page.grey[y0:y1], 0) > EVEN for y0, y1 in rows], 0) > .5)
        wide = np.diff(columns)[:, 0]
        whole = wide[(columns[:, 0] > 0) & (columns[:, 1] < page.w)] if len(wide) > 2 else wide
        if len(wide) * len(rows) < 3 or len(wide) < 2 or np.ptp(whole) > 4 or max(wide) > max(whole) + 4 or not .7 < high / max(whole) < 1.5:
            continue
        gaps = np.zeros(page.w, bool)
        for (_, x0), (x1, _) in zip(columns[:-1], columns[1:], strict=True):
            gaps[x0:x1] = True
        pieces = [_Part(*map(float, (x0, y0, x1, y1)), "image", size=1) for y0, y1 in bands for x0, x1 in columns
                  if abs(y1 - y0 - high) < 4 or (np.ptp(page.grey[y0:y1, gaps], 0) <= EVEN).all()]
        dense = np.median([page.edges[int(p.y0) // CELL: int(p.y1) // CELL, int(p.x0) // CELL: int(p.x1) // CELL].mean() for p in pieces])
        if gaps.sum() <= 16 * (len(wide) - 1) and dense > .3 and len(pieces) > len(best):
            best = pieces
    return best


def _empty_box(page, symbol):
    """Whether it is a box to tick, in front of a text. Asked only for what is as small as a speck of a photo."""
    if min(symbol.w, symbol.h) < 12 or not any(0 < t.x0 - symbol.x1 < 40 and abs(t.cy - symbol.cy) < 10 for t in page.hidden):
        return False
    points = page.cut(symbol, 1)
    return unframe(points, ink_of(points)) == ("box", False, None)


def _symbols(page, symbols, frames):
    """Symbols with their names. Those in a circle or a box of their own get it as room."""
    def around(a, b):
        return a is not b and a.x0 <= b.x0 and a.y0 <= b.y0 and a.x1 >= b.x1 and a.y1 >= b.y1

    symbols = [s for s in symbols if max(s.w, s.h) > (8 if min(s.w, s.h) > CELL else 12)]
    rings = [r for r in symbols if min(r.w, r.h) >= 28 and any(around(r, s) and min(s.w, s.h) > CELL for s in symbols)]
    if page.noise.any():  # smaller specks belong to the photo behind
        symbols = [s for s in symbols if max(s.w, s.h) > 16 or page.alone(s) or _empty_box(page, s)]
    symbols = [s for s in symbols if s not in rings]
    _rooms(page, frames + rings, symbols)
    for s in symbols:
        x0, y0, x1, y1 = s.room
        if x0 <= 0 or y0 <= 0 or max(x1 - x0, y1 - y0) > KEY or sum(x0 <= o.cx <= x1 and y0 <= o.cy <= y1 for o in symbols) > 1:
            s.room = ()
    symbols = [s for s in symbols if s.room or not (s.w >= 36 and s.h <= 24 and s.w > 2 * s.h)]  # a long flat one is unread writing
    marks, patches, inner = [], [], []
    for s in symbols:
        points = page.cut(s, 1)
        x, y = max(int(s.x0) - 1, 0), max(int(s.y0) - 1, 0)
        groups = page.groups[y // CELL: (y + len(points)) // CELL + 1, x // CELL: (x + points.shape[1]) // CELL + 1].repeat(CELL, 0).repeat(CELL, 1)
        groups = groups[y % CELL:, x % CELL:][: points.shape[0], : points.shape[1]]
        ink = ink_of(points, (groups >= 0) & (groups != s.group))
        s.frame, s.filled, inside = unframe(points, ink, groups == s.group)
        s.plain = inside is None
        for mark in (ink, inside):
            patch = None if mark is None else patch_of(mark)
            if patch is not None:
                marks.append(s)
                patches.append(patch)
                inner.append(mark is inside)
    for s, name in zip(marks, name_all(patches, inner), strict=True):
        s.text = name or s.text
    return symbols


# ---------- Page ----------

ARROWS = {"forward", "choose", "down", "up"}  # at the end of a row they belong to it
CONTROLS = {"play", "pause", "close", "delete", "heart", "star", "more", "menu", "back", "add", "send", "edit"}  # worth a number even in front of a text
COPIES, HIGH = 3, 30  # on the sheet for the second look: how often a digit stands side by side, and its height in points
EDGE, GAP = 40, 90  # points: the white border of this sheet, and the distance between two things on it
BAR, ISLAND = 48, 62  # points: the height of the status bar, and of the black pill in it that shows what is running
LIT, LIT_LIGHT = 170, 219  # of 255: on a page in use something is brighter, writing or a white ground. Behind a dialog iOS leaves 133 and 204
ASIDE = 48  # points at least on both sides of a dialog, iOS has 64 to 78; cards have 16 to 24
KEYS = {"close": "×", "add": "+", "0/0": "%", "o/o": "%"}  # what they mean between the digits of a calculator


def _second_look(page, glyphs, strips, read):
    """Recognition overlooks single digits and sometimes a whole line. Both go onto a small sheet, black on white, and are read again.

    A digit stands there three times in a row and so looks like a word. The sheet ends right behind the writing: with much white around
    a single word, recognition takes the page for a slanted one. Returns a text for each glyph, and the words of the strips.
    """
    placed, x, y, wide = [], EDGE, EDGE, 0
    for i, part in enumerate(glyphs + strips):
        # Everything pale is taken away: the texture of a photo behind the writing disturbs recognition
        ink, copies, high = np.clip((ink_of(page.cut(part, 1)) - 90) * 1.6, 0, 255), 1, 54
        if i < len(glyphs):
            copies, high = COPIES, HIGH
            rows, columns = (np.flatnonzero((ink > 60).any(axis)) for axis in (1, 0))
            if len(rows):  # as close to each other as the letters of a word: that way all of 90 digits were read, with free space around them 77
                ink = np.pad(ink[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1], ((0, 0), (round(.08 * len(rows)),) * 2))
        ink = Image.fromarray(255 - ink.astype(np.uint8))
        k = high / ink.height
        ink = ink.resize((max(round(ink.width * k), 1), high), Image.Resampling.BICUBIC)
        if x > EDGE and (x + copies * ink.width > 1500 or i == len(glyphs)):
            x, y = EDGE, y + placed[-1][1].height + EDGE
        placed.append((part, ink, k, x, y, x + copies * ink.width))
        x = placed[-1][-1] + GAP
        wide = max(wide, x)
    if not placed:
        return [], []
    sheet = Image.new("L", (wide - GAP + EDGE, y + ink.height + EDGE), 255)
    for _, ink, _, x, y, end in placed:
        for left in range(x, end, ink.width):
            sheet.paste(ink, (left, y))
    pieces, words = [[] for _ in glyphs], []
    for left, top, w, h, text in read(sheet):
        i = next((i for i, (_, ink, _, x, y, end) in enumerate(placed) if x < left + w / 2 < end and y < top + h / 2 < y + ink.height), None)
        if i is None:
            continue
        part, _, k, x, y, _ = placed[i]
        if i < len(glyphs):
            pieces[i].append((left, text.replace(" ", "")))
        else:
            words.append((part.x0 - 1 + (left - x) / k, part.y0 - 1 + (top - y) / k, w / k, h / k, text))
    return [_once("".join(text for _, text in sorted(p))) for p in pieces], words


def _sign(page, part):
    """«=», «-» or «.» by the rows of the ink, else «»: a wrong key does more harm than one without a name."""
    dark = ink_of(page.cut(part, 1)) > 100
    rows, columns = (np.flatnonzero(dark.any(axis)) for axis in (1, 0))
    if not len(rows):
        return ""
    dark = dark[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1]
    h, w = dark.shape
    if dark.mean() > .6 and (w > 2.5 * h or max(w, h) <= 12):
        return "-" if w > 2.5 * h else "."
    return "=" if w > h and min(dark[0].mean(), dark[-1].mean()) > .8 and not dark[h // 2].any() else ""


def _goes_on(run, sign):
    """Whether a sign continues a number: the next digit, the first one behind a minus, or the small ring at the end."""
    high = max(run.h, sign.h)
    near, even = max(.12 * high, CELL), abs(run.y0 - sign.y0)
    if run.words[-1].kind == "ring" or run.room != sign.room or not -CELL <= sign.x0 - run.x1 < .3 * high:
        return False
    if max(sign.w, sign.h) - CELL < .55 * run.h and even <= near:
        sign.kind = "ring"
        return True
    return not sign.frame and (even <= near >= abs(run.y1 - sign.y1) or run.h < .25 * sign.h and run.w < .7 * sign.h and sign.y0 < run.cy < sign.y1)


def _once(text):
    """What stands there three times, or «». All glyphs are equally high on the sheet, so «c» and «C» look the same: alone it is a capital."""
    once = text[: len(text) // COPIES]
    if text.lower() != once.lower() * COPIES:
        return ""
    return once.upper() if once in set("cosuvwxz") else once


class _Screen:
    """All parts of one picture. The steps run in the order of find and hand their results on in these lists."""

    def __init__(self, page, lines):
        self.page = page
        self.texts, self.signs = _lines(_words(lines, page, page.k))
        page.hide(self.texts + page.faint)
        self.symbols, self.frames, self.pictures = page.areas()
        self.symbols, self.pictures = ([p for p in parts if not page.blurred(p)] for parts in (self.symbols, self.pictures))
        self.tiles, self.switches, self.others, self.notes = [], [], [], []
        self.ended = False  # a bar or the lower edge cuts something off
        self.still = False  # a home screen or a page with a keyboard: what stands at the lower edge says nothing about more
        self.given = [_Part(*t.box, words=t.words) for t in self.texts]  # to see at the end whether something got lost
        # Writing that was not recognised: flat blobs, and bars full of edges
        self.unread = [_Part(*s.box) for s in self.symbols if s.w >= 36 and 10 < s.h <= 24 and s.w > 2 * s.h]
        # The bars may be buttons, whose edge must not get into the reading
        self.unread += [_Part(f.x0 + 12, f.y0 + .22 * f.h, f.x1 - 12, f.y1 - .22 * f.h) if f.h > 28 else _Part(*f.box) for f in self.frames if f.filled]
        self.edges = [s for s in self.symbols if min(s.w, s.h) <= 8 and s.size > .85]  # pieces of an outline that a text covers in part
        self.lines = [s for s in self.symbols if s.h <= 12 and s.w >= 16 and not s.touching]  # flat ones: the line below an active tab

    def walls(self):
        """What limits the free space around a part. A picture with few edges may also be a bar over something else."""
        return self.frames + [p for p in self.pictures if p.size <= SOLID]

    def keep(self, wanted):
        """Leaves out all parts that are not wanted."""
        for name in ("texts", "signs", "symbols", "frames", "pictures", "switches", "unread", "lines"):
            setattr(self, name, [p for p in getattr(self, name) if wanted(p)])

    def shapes(self):
        """Names for symbols, switches, photos; the status bar and the inside of photos count for nothing."""
        page = self.page
        if page.h > page.w and any(re.match(r"\d?\d[:.]\d\d", t.text) and t.y1 < 48 for t in self.texts):
            self.symbols, self.pictures = ([p for p in parts if p.cy > 44] for parts in (self.symbols, self.pictures))
        for part in [*self.frames, *self.pictures, *self.symbols]:
            part.state = _switch(page, part)
            if part.state:
                part.kind = "switch"
                self.switches.append(part)
        for ringed in filter(None, (_ringed(page, f) for f in self.frames if f.kind == "frame" and not any(f.holds(s) for s in self.switches))):
            ringed.kind = "switch"
            self.switches.append(ringed)
        self.pictures = [p for p in self.pictures + self.frames if p.kind != "switch" and (p.kind == "image" or self._is_photo(p))]
        self.frames = [f for f in self.frames if f.kind == "frame" and f not in self.pictures]
        for p in self.pictures:
            p.kind = "image" if max(p.w, p.h) > 100 else "icon"
        self.keep(lambda p: p.kind == "switch" or not any(w.holds(p) for w in self.switches))
        self.symbols = _symbols(page, [s for s in self.symbols if s.kind == "icon"], self.frames)
        self._back()
        self.symbols = [s for s in self.symbols if s.text or s.empty or (s.frame or not s.touching) and (s.room or not page.noise.any())]
        self.symbols = [s for s in self.symbols if s.y1 < page.h - CELL and (s.text or s.x0 > 0 and s.x1 < page.w and self._is_clear(s))]
        large = [p for p in self.pictures if min(p.w, p.h) > 90]
        # What looks like a symbol in a photo is a part of it. A picture with few edges may also be a bar over something else
        self.symbols = [s for s in self.symbols if not any(p.holds(s) and (p.size > SOLID or not s.text) for p in large) or page.on_top(s)]
        self.pictures = [p for p in self.pictures if not any(o is not p and o.holds(p) and o.w > p.w for o in self.pictures)]
        small = [p for p in self.pictures if p not in large]
        self.texts, self.signs = ([t for t in texts if not any(p.holds(t) and p.w > t.w for p in small)] for texts in (self.texts, self.signs))
        self.unread += [p for p in small if p.h <= SMALL and p.w > 1.2 * p.h]
        photos = _photos(page)
        if photos:
            self.keep(lambda p: p.kind in ("text", "sign", "frame") or not any(_touch(p, q) for q in photos) or page.on_top(p))
            self.pictures += photos

    def _back(self):
        """The round button at the top left, if it is not found yet because the page shines through its glass: by the pure colour of its arrow."""
        page, corner = self.page, _Part(20, 36, 82, 124)  # with a home button the bar begins 27 points higher than with a notch, with an island 16 lower
        if page.h < page.w or any(s.text == "back" and corner.holds(s) for s in self.symbols):
            return
        points = page.cut(corner)
        for pure in (points.min(2) > 215, points.max(2) < 60):  # white in the dark design, black in the light one
            boxes, groups = _blobs(pure)
            for i, (x0, y0, x1, y1, _) in enumerate(boxes.tolist()):
                arrow = _Part(corner.x0 + x0, corner.y0 + y0, corner.x0 + x1, corner.y0 + y1)
                if not (7 <= arrow.w <= 18 and 14 <= arrow.h <= 28 and 34 < arrow.cx < 58) or any(t.holds(arrow) and arrow.h < .8 * t.size for t in self.texts):
                    continue  # too small or too large, beside the middle of the button, or a letter of a text
                if is_like("back", patch_of(np.where(groups[y0:y1, x0:x1] == i, 255.0, 0))):
                    disc = _Part(arrow.cx - 24, arrow.cy - 25, arrow.cx + 26, arrow.cy + 25, "icon", "back", frame="circle", filled=True)
                    disc.room = disc.box
                    self.symbols, self.pictures = ([p for p in parts if not disc.holds(p) and not (p.holds(arrow) and p.w < 2 * SMALL)]
                                                   for parts in (self.symbols, self.pictures))
                    self.symbols.append(disc)
                    return

    def _is_clear(self, symbol):
        """Without one clear edge it is a shadow. A plain grey disc is the pointer that AssistiveTouch draws."""
        if symbol.filled and symbol.plain and symbol.frame == "circle" and symbol.w < 36:
            return False
        x0, y0, x1, y1 = (int(n) // CELL for n in symbol.box)
        where = slice(y0, y1), slice(x0, x1)
        return symbol.group < 0 or (self.page.clear[where] & (self.page.groups[where] == symbol.group)).any()

    def _is_photo(self, frame):
        """A card or a button has one ground colour and holds texts, a photo has many colours. On a wallpaper frames say nothing."""
        page = self.page
        if page.noise.any() or frame.size < .15 or min(frame.w, frame.h) < 56 or frame.w * frame.h > .6 * page.w * page.h:
            return False
        if sum(frame.holds(t) for t in self.texts) > (2 if frame.h > 120 else 0):
            return False
        points = page.cut(_Part(frame.x0 + 8, frame.y0 + 8, frame.x1 - 8, frame.y1 - 8), every=4).reshape(-1, 3)
        _, counts = np.unique((points // 12) @ np.array([1, 32, 1024]), return_counts=True)
        return counts.max() < .3 * len(points)

    def panel(self):
        """What is behind a dialog does not count, for it cannot be used."""
        dialog = _dialog(self.page, int(min([k.y0 for k in self.others], default=self.page.h - 24)))
        if dialog:
            self.notes = [DIALOG]
            self.keep(lambda p: dialog.holds(p, 0) or p.y1 <= BAR)
            self.given = [t for t in self.given if dialog.holds(t, 0)]

    def covered(self):
        """Leaves out lines that the bar of a browser or the lower edge cuts off: half a line looks like an entry of its own."""
        page = self.page
        bar = next(filter(None, (_address_bar(page, t) for t in self.texts)), None)

        def whole(p):
            return p.y1 < page.h - 1 and not (bar and _covers(page, bar, p))

        for name in ("given", "texts", "signs", "unread") + ("symbols",) * bool(bar):
            parts = getattr(self, name)
            setattr(self, name, [p for p in parts if whole(p)])
            self.ended |= len(parts) > len(getattr(self, name))

    def writing(self, read):
        """Decides what the single signs are, takes up what was unread, and joins lines to paragraphs."""
        for sign in self.signs:
            there = [s for s in self.symbols if s.holds(sign, 4)]
            # An empty box in front of a line
            if not there and sign.text in "O0oDQU" and any(0 < t.x0 - sign.x1 < 40 and abs(t.cy - sign.cy) < 10 for t in self.texts):
                points = self.page.cut(sign, 2)
                sign.frame, sign.filled, inside = unframe(points, ink_of(points))
                if sign.frame == "box" and not sign.filled:
                    sign.kind, sign.text, sign.plain = "icon", "", inside is None
                    self.symbols.append(sign)
                    continue
            if any(s.text or s.frame for s in there) or not (sign.text.isalnum() or sign.text in "+-×÷=%"):
                continue
            if there and re.fullmatch("[O0oQ]+", sign.text) and sign.w < .6 * len(sign.text) * sign.h:
                continue  # too narrow for zeros: the two bars of «pause»
            line = next((t for t in self.texts if _follows(t, sign) or _follows(sign, t)), None)
            if line and sign.text in "OQo":  # a magnifier, a box or a dot in front of the text
                for s in there if sign.text == "Q" else ():
                    s.text = "search"
                continue
            if line and sign.text in _LIKE_SYMBOLS and any(s.h > 1.1 * line.size for s in there or [sign]):
                continue  # higher than a letter of this line
            if not line and sign.text in _LIKE_SYMBOLS and there and not there[0].room:
                continue  # a letter without a surface of its own is a symbol
            self.symbols = [s for s in self.symbols if s not in there]
            if line:
                line.text = f"{line.text} {sign.text}" if sign.x0 > line.x0 else f"{sign.text} {line.text}"
                line.grow(sign)
            elif sign.h < 60:
                sign.kind, sign.first, sign.was = "text", -1, tuple(there)  # a single letter only counts with a surface of its own, see lone
                self.texts.append(sign)
        for t in self.texts:  # what recognition left of a letter: dots, accents, the end of a line
            self.symbols = [s for s in self.symbols if s.frame or s.room or not (t.x0 - 6 < s.cx < t.x1 + 24 and t.y0 - 8 < s.cy < t.y1 + 8)
                            or not (s.text == "more" and s.w > s.h and s.cy > t.cy and s.x0 - t.x1 < t.size or not s.text and s.h <= .7 * t.h)]
        if read:
            self._reread(read)
        self.symbols = [s for s in self.symbols if s.kind == "icon"]
        for t in self.texts:
            self._neighbours(t)
        self.texts = _links(self.page, _paragraphs(self.page, self.texts))
        self.symbols = [s for s in self.symbols if s.text or s.frame or s.room or self._counts(s)]

    def _neighbours(self, text):
        """The symbol in front of a text, or the box around it."""
        text.lead = next((s for s in self.symbols if 0 <= text.x0 - s.x1 < 1.3 * text.size and s.y0 - 4 < text.cy < s.y1 + 4 and max(s.w, s.h) > 12), None)
        # A number in a box, such as the count of open tabs
        box = next((s for s in self.symbols if not s.text and s.holds(text) and s.w < 60 and text.w < s.w), None)
        if box:
            self.symbols.remove(box)
            text.x0, text.y0, text.x1, text.y1 = box.box
            text.kind = "button"

    def _counts(self, symbol):
        """Whether a symbol without a name is more than a speck or a sign between the words of a paragraph."""
        if min(symbol.w, symbol.h) <= 8 or max(symbol.w, symbol.h) <= 14:
            return False
        return not any(t.lines > 1 and t.holds(symbol) and symbol.h < 1.6 * t.size for t in self.texts)

    def _numbers(self):
        """What may be a number that recognition overlooked, each as one part with its signs in words."""
        large = [p for p in self.pictures + self.frames if SMALL < p.h <= 2 * SMALL and .2 * p.h < p.w < .8 * p.h
                 and not any(p.holds(o) for o in self.texts + self.symbols)]
        minus = [u for u in self.unread if u.h <= 16]  # as wide as unread writing in front of very large digits
        runs = []
        for s in sorted([s for s in self.symbols if not s.text] + large + minus, key=lambda s: s.x0):
            run = next((r for r in runs if _goes_on(r, s)), None)
            if run:
                run.grow(s)
                run.words += (s,)
            elif not s.frame or s.room:
                runs.append(_Part(*s.box, "icon", room=s.room, words=(s,)))
        return [r for r in runs if r.h > 8 and 8 < r.w < 2 * r.h * len(r.words)]

    def _reread(self, read):
        numbers = self._numbers()
        rings = [r.words[-1].x0 if r.words[-1].kind == "ring" else _ring(self.page, r) for r in numbers]
        strips = [u for u in self.unread if not any(u.holds(t) for t in self.texts)]
        shapes = [_Part(r.x0, r.y0, x or r.x1, r.y1) for r, x in zip(numbers, rings, strict=True)]
        letters, words = _second_look(self.page, shapes, strips, read)
        keypad = sum(text.isdigit() for text in letters + [t.text for t in self.texts]) > 4
        for part, text, ring in zip(numbers, letters, rings, strict=True):
            # Many symbols look like letters, a cursor looks like a 1 and a ring like a 0
            digits = re.fullmatch(r"[-−]?\d+", text)
            if text and keypad and part.room and not digits or digits and .22 < self.page.slim(part) < .88 * len(text) + .5 * bool(ring):
                self.symbols, self.pictures, self.frames = ([p for p in parts if p not in part.words] for parts in (self.symbols, self.pictures, self.frames))
                part.kind, part.text, part.size, part.base, part.first = "text", text + "°" * bool(ring), part.h / .72, part.y1, -1
                self.texts.append(part)
        texts, _ = _lines(_words(words, self.page, 1))
        texts = [t for t in texts if .28 < t.w / (len(t.text) * t.size) < .78 and not re.search(r"\w*[@#*^|<>]\w", t.text)]
        self.texts += texts
        self.symbols, self.pictures = ([s for s in parts if not any(t.holds(s) and s.h < 1.6 * t.h for t in texts)] for parts in (self.symbols, self.pictures))

    def icons(self, read):
        """App icons and tabs with their names."""
        rows = _home(self.page, self.texts)
        if rows:
            self.symbols = [s for s in self.symbols if (s.text or s.frame) and self._is_clear(s)]  # the others are pieces of the photo behind
            named, unnamed, dock = _grid(self.page, self.texts, self.symbols, rows)
            again = [t for t in unnamed if not t.text] if read else []
            for x, y, w, h, text in _second_look(self.page, [], [_Part(*t.room) for t in again], read)[1]:
                tile = min(again, key=lambda t: abs(t.cx - x - w / 2) + abs(t.y1 + 14 - y - h / 2))
                tile.text = f"{tile.text} {text}".strip()
            self.tiles, self.pictures, self.still = named + unnamed + dock, [], True
        else:
            self.tiles = _tiles(self.page, self.texts)
        for t in self.tiles:
            label = _Part(*(t.room or t.box))
            label.x0, label.x1 = label.x0 - 20, label.x1 + 20
            self.keep(lambda p, t=t, label=label: not (t.holds(p, 12) or label.holds(p)))
        self.pictures = [p for p in self.pictures if not any(p.holds(t) for t in self.tiles)]

    def keys(self):
        top = _keyboard(self.page, self.symbols + self.signs + self.texts)
        if top:
            self.keep(lambda p: p.cy < top)
            self.given = [t for t in self.given if t.cy < top]
            self.others.append(_Part(0, top, self.page.w, self.page.h, "image", "keyboard"))
            self.still = True

    def lone(self):
        """A single letter without a surface of its own was no letter, and letters in a small box in front of a text are its symbol."""
        def decorates(t):
            left, _, right, _ = t.box if t.kind == "button" else t.room
            return right - left < 60 and (t.kind == "button" or self._own(t)) and any(-2 <= o.x0 - right < 40 and abs(o.cy - t.cy) < 14 for o in self.texts)

        self.texts = [t for t in self.texts if not decorates(t)]
        letters = [t for t in self.texts if t.first < 0 and not re.search(r"\d", t.text) and not (self._own(t) and t.room[2] - t.room[0] <= KEY)]
        self.texts = [t for t in self.texts if t not in letters]
        symbols = [s for t in letters for s in t.was if max(s.w, s.h) > 20]  # smaller ones may well be letters, such as the index of a list
        _rooms(self.page, self.walls(), symbols)
        self.symbols += symbols
        lines = [u for u in self.unread if u.w > 120 and not any(u.holds(t) for t in self.texts)]
        if lines:
            _rooms(self.page, self.frames, lines)
        for u in lines:  # a line that cannot be read, but stands in a surface of its own
            if self._own(u):
                u.kind, u.text, u.lines = "text", "…", 1
                u.x1 = min([u.x1] + [s.x0 for s in self.symbols if u.holds(s) and s.x0 > u.cx])
                self.texts.append(u)

    def cells(self):
        """A title and the smaller text right below it become «title: text»."""
        out = []
        for low in sorted(self.texts, key=lambda t: t.y0):
            high = next((t for t in reversed(out) if t.kind == low.kind == "text" and self._is_title(t, low)), None)
            if high:
                high.text = f"{high.text}: {low.text}"
                high.grow(low)
                high.lines += low.lines
            else:
                out.append(low)
        self.texts = out

    def _is_title(self, high, low):
        left = min(high.x0, high.lead.x0 if high.lead else high.x0)
        if min(abs(high.x0 - low.x0), abs(left - low.x0)) > 4 or not -4 < low.y0 - high.y1 < min(.9 * high.size, 24) or max(high.lines, low.lines) > 2:
            return False
        if low.lead and low.lead is not high.lead or abs(high.room[1] - low.room[1]) > CELL:
            return False
        return high.size > 1.1 * low.size or np.abs(self.page.ink(high)[1] - self.page.ink(low)[1]).max() > 50

    def fields(self):
        """A bar with a magnifier at its left end and texts behind it is a field. What iOS suggests in it has a surface of its own."""
        for lens in [s for s in self.symbols if s.text == "search" and not s.frame]:
            left, top, right, bottom = lens.room
            row = sorted((t for t in self.texts if t.kind == "text" and t.x0 > lens.cx and abs(t.cy - lens.cy) < 9), key=lambda t: t.x0)
            if not row or not 0 < left > lens.x0 - 32 or not 24 < bottom - top <= 72:
                continue
            field, *rest = row
            for t in rest:
                if t.x0 - field.x1 < 2.5 * field.size:
                    field.text, right = f"{field.text} {t.text}", max(right, t.room[2])
                    field.grow(t)
                    self.texts.remove(t)
            field.kind = "field"
            field.x0, field.y0, field.x1, field.y1 = left, top, max(right, field.room[2]), bottom
            field.room = field.box
            self.symbols.remove(lens)

    def front(self):
        """Symbols and pictures in front of a text: a box to tick, or a check mark that says what is chosen. Others only decorate the row."""
        left = []
        for s in self.symbols + self.pictures:
            text = next((t for t in self.texts if t.kind == "text" and (t.lead is s or -2 <= t.x0 - s.x1 < 36 and t.y0 - 6 < s.cy < t.y1 + 6)), None)
            if text and self._is_checkbox(s):
                left.append(s)
            elif text and (s.text not in CONTROLS or s.frame == "box" and s.filled):
                text.lead = s
                if s.text == "check" and s.h >= 16:  # the small ones say that a message was delivered
                    text.state = "selected"
            elif not self._ends_link(s) and (s in self.symbols or s.h > 100 or not any(_same_space(s, t) for t in self.texts)):
                left.append(s)
        self.symbols, self.pictures = [s for s in left if s.kind == "icon"], [s for s in left if s.kind == "image"]

    def _is_checkbox(self, symbol):
        """An empty frame, or one with a check mark or a dot. Gives it its name and its state."""
        if not symbol.frame or symbol.w >= 40 or symbol.y1 >= self.page.h or not (symbol.text in ("check", "dot") or symbol.plain and not symbol.filled):
            return False
        symbol.text, symbol.state = "checkbox", "off" if symbol.plain else "on"
        return True

    def _ends_link(self, symbol):
        """The small arrow behind «Open in the App Store» belongs to the text."""
        return symbol.text in ("", "open") and symbol.h < 24 and any(
            0 <= symbol.x0 - t.x1 < 1.2 * t.size and abs(symbol.cy - t.cy) < 8 and t.lines == 1 for t in self.texts)

    def rows(self):
        """Switches, arrows and check marks at the end of a row take the texts of the row with them."""
        for end in self.switches + [s for s in self.symbols if s.w <= 60 and (s.text in ARROWS or s.text == "check" or s.frame)]:
            ringed = end.kind == "switch" and end.touching  # then the free space of its name ends at the switch
            row = sorted((t for t in self.texts if t.kind == "text" and t.x1 < end.x0 + 6 and t.lines < 4 and
                          (_beside(end, t) or ringed and abs(end.cy - t.cy) < 9)), key=lambda t: t.x0)
            if not row:
                continue
            if end.text in ARROWS and len(row) > 1 and not self._is_value(row[-1], row[0]):
                row = row[-1:]  # a link at the end of a heading
            if end.kind == "switch":
                end.text = _join(row)
            elif (any(p.x0 > end.x1 and _beside(end, p) for p in self.symbols + self.texts)
                  or min(end.room[2] - end.x1, end.x0 - max(t.x1 for t in row) + 16) >= 40):
                continue  # not the end of the row
            elif self._is_checkbox(end) or not (end.text in ARROWS or end.text == "check" and end.h >= 16):
                continue
            else:
                self.symbols = [s for s in self.symbols if s is not end]
                left = min(t.x0 for t in row)
                box = row[0].room[0] if left - row[0].room[0] < 90 and row[0].room[0] else left, min(t.y0 for t in row), end.x1, max(t.y1 for t in row)
                self.others.append(_Part(*box, "button", _join(row), "selected" if end.text == "check" else ""))
            self.texts = [t for t in self.texts if t not in row]

    def _is_value(self, text, label):
        """Whether a text at the end of a row says how something is set: it is paler than its label, a link is not."""
        contrast = [np.abs(ink - ground).max() for ground, ink in (self.page.ink(text), self.page.ink(label))]
        return contrast[0] < .85 * contrast[1] and np.ptp(self.page.ink(text)[1]) < TINTED

    def values(self):
        """A value at the right edge of the row belongs to its label."""
        for value in [t for t in self.texts if t.kind == "text" and t.lines == 1]:
            before = [t for t in self.texts if t is not value and value.room[0] <= t.x0 and t.x1 < value.x0 and _beside(t, value)]
            left, top, _, bottom = before[0].room if len(before) == 1 else (0, 0, 0, 0)  # tabs are more than two
            if 0 < left > before[0].x0 - 90 and bottom - top < 140 and value.room[2] - value.x1 < 36:
                before[0].text = f"{before[0].text}: {value.text}"
                before[0].grow(value)
                self.texts = [t for t in self.texts if t is not value]

    def _own(self, part):
        """Whether the part has a surface of its own, such as a pill or the key of a calculator, and not just a row in a list."""
        left, top, right, bottom = part.room
        if left <= 0 or top <= 0 or right >= self.page.w or bottom >= self.page.h or bottom - top > KEY:
            return False
        near = [p.room for p in self.texts + self.symbols + self.switches if p is not part and abs(p.room[0] - left) < 40 and abs(p.room[2] - right) < 9]
        return not any(abs(room[1] - bottom) < 9 or abs(top - room[3]) < 9 for room in near)

    def buttons(self):
        """A text in the middle of its own surface is a button, and so is a short one in the colour of a link."""
        for t in self.texts:
            left, top, right, bottom = t.room
            own = self._own(t)
            inside = [p for p in self.texts + self.symbols if p is not t and left <= p.cx <= right and top <= p.cy <= bottom]
            if t.kind == "field":
                continue
            ends = [p for p in self.symbols if abs(p.x0 - right) <= CELL and top <= p.cy <= bottom]  # depending on its place it stands in the room or closes it
            if own and right - left > 160 and self._is_field(t, inside + ends):
                t.kind = "field"
                t.x0, t.y0, t.x1, t.y1 = t.room
            elif (own and abs((left + right) / 2 - t.cx) < 14 and t.lines < 3 and not any(p.kind == "text" for p in inside)
                  or t.lines == 1 and len(t.text) < 40 and np.ptp(self.page.ink(t)[1]) > TINTED):
                t.kind = "button"

    @staticmethod
    def _is_field(text, inside):
        """Fields hold a magnifier, an address, or on the right a microphone or a cross."""
        if text.lead and text.lead.text == "search" or _ADDRESS.fullmatch(text.text):
            return True
        return text.x0 - text.room[0] < 70 and any(p.text in ("microphone", "close") and p.x0 > text.x1 for p in inside)

    def tabs(self):
        """Several short texts side by side are tabs. The active one stands out by its colour, its surface or a line below it."""
        rows = {}
        for t in self.texts + self.tiles:
            if t.lines == 1 and t.w < 170 and t.h < 56 and t.kind != "field":
                rows.setdefault((t.kind == "icon", next((b for i, b in rows if i == (t.kind == "icon") and abs(b - t.y1) < 5), t.y1)), []).append(t)
        for (icons, _), row in rows.items():
            lined = [t for t in row if self._line_below(t)]
            active = lined if len(lined) == 1 else self._odd(row) if len(row) > 2 and not self.page.noise.any() else []
            if len(row) > 1 and len(active) == 1:
                active[0].state = "selected"
                line = self._line_below(active[0])
                self.symbols = [s for s in self.symbols if s is not line]
            if not icons and (len(row) > 2 or len(row) > 1 and active):
                for t in row:
                    t.kind = "button"

    def _line_below(self, tab):
        return next((line for line in self.lines + self.frames if line.h <= 12 and abs(line.cx - tab.cx) < 8 and 4 <= line.y0 - tab.y1 < 24
                     and .5 * tab.w < line.w < 2 * tab.w + 16), None)

    def _odd(self, row):
        """The only one with another colour of writing or ground, if the others are alike and without a colour of their own."""
        for which in (1, 0):
            colours = np.array([self.page.ink(t)[which] for t in row])
            far = np.abs(colours - np.median(colours, 0)).max(1)
            odd = far > 40 if which else far > 12
            if odd.sum() == 1 and far[~odd].max() < (24 if which else 8) and np.ptp(np.median(colours, 0)) < 40:
                return [row[int(odd.argmax())]]
        return []

    def calculator(self):
        """Between keys with digits a cross means «times»."""
        keys = [t for t in self.texts + self.symbols if t.room and t.room[0] > 0 and max(t.room[2] - t.room[0], t.room[3] - t.room[1]) <= KEY]
        digits = [t for t in keys if t.text.isdigit() and len(t.text) == 1]
        for part in keys if len(digits) > 6 else ():
            part.text = KEYS.get(part.text, part.text)
            sign = _sign(self.page, part) if part.text in ("", "menu") else ""
            if sign:
                part.text, part.y0, part.y1 = sign, part.room[1], part.room[3]  # the dot is far below the middle of its key

    def rest(self):
        """Nothing that was read gets lost in silence: words that stand in no element become one, unless they lie in an icon or a switch."""
        made = [(p, _plain(p.text)) for p in self.all()]

        def told(part, text):
            return any(text in known and abs(p.cy - part.cy) < p.h / 2 + 40 and (p.kind == "switch" or p.x0 - 40 < part.cx < p.x1 + 40) for p, known in made)

        for line in self.given:
            words = [(w, _plain(w.text)) for w in line.words]
            if told(line, "".join(text for _, text in words)) or any(p.kind in ("icon", "switch") and p.holds(line) for p, _ in made):
                continue
            left = [w for w, text in words if not told(w, text)]
            if left:
                rest = _Part(*left[0].box, text=" ".join(w.text for w in left))
                for w in left[1:]:
                    rest.grow(w)
                self.texts.append(rest)

    def goes_on(self):
        """Says so if the page shows that it goes on below. That it has come to its end cannot be seen, so nothing is said about that.

        In the last 20 points nothing stands at the end of a page but the line that leads home, and below a field that floats there nothing at all.
        """
        page = self.page
        if self.notes or self.still or page.h < 1.9 * page.w:
            return
        low, middle = page.edges[-5:].copy(), page.edges.shape[1] // 2
        low[:, middle - 27: middle + 27] = False  # the line
        bars = [t for t in self.texts if t.kind == "field" and t.y0 > page.h - 130]
        under = [page.edges[int(b.y1 + 10) // CELL:].sum() for b in bars]
        into = any(f.y0 < b.y0 - 40 and b.y0 < f.y1 < b.y1 + 12 for b in bars for f in self.frames)
        cut = any(p.y1 > page.h - 20 and p.w < page.w / 2 for p in self.pictures)
        if self.ended or cut or not page.noise[-8:].any() and (into or max(low.sum(), *under, 0) > 8 or any(w.cy > page.h - EDGE_ZONE for w in page.faint)):
            self.notes = [MORE]

    def all(self):
        """Everything from top to bottom, and from left to right in each row."""
        rows = []
        for part in sorted([*self.texts, *self.symbols, *self.tiles, *self.switches, *self.pictures, *self.others], key=lambda p: p.cy):
            if rows and part.cy - rows[-1][0].cy < 13:
                rows[-1].append(part)
            else:
                rows.append([part])
        return [part for row in rows for part in sorted(row, key=lambda p: p.x0)]


_ADDRESS = re.compile(r"(https?://)?[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?")


def _address_bar(page, text):
    """The bar of a browser around an address, or None. On a light page its glass is hardly darker than the page, too little for an edge.

    So the grey levels are compared row by row: they change above and below the address, about equally far from it.
    """
    if not _ADDRESS.fullmatch(text.text) or abs(text.cx - page.w / 2) > 10 or text.cy < page.h - 90:
        return None
    x0, y0, x1, y1 = (int(v) for v in text.box)
    rows, columns = (np.median(part.astype(np.int16), axis) for part, axis in ((page.grey[:, x0:x1], 1), (page.grey[y0:y1], 0)))
    up, down, left, right = (_even(way) for way in (rows[max(y0 - 3, 0):: -1], rows[y1 + 3:], columns[max(x0 - 3, 0):: -1], columns[x1 + 3:]))
    if not up or not down or abs(up - down) > 8:
        return None
    if up + down + y1 - y0 > 50:  # in full, with symbols on both sides. While somebody scrolls only a pill with the address is left
        return _Part(36, y0 - up, page.w - 36, y1 + down, first=18)  # the page ends this far above it
    return _Part(x0 - (left or 21), y0 - up, x1 + (right or 21), y1 + down)


def _even(levels):
    """How far it is to where the grey level changes, or 0."""
    other = np.abs(levels[:40] - levels[:1]) > 1
    return int(np.flatnonzero(other[1:] & other[:-1])[0]) + 3 if (other[1:] & other[:-1]).any() else 0


def _covers(page, bar, part):
    """Whether a bar covers a piece of this part, or of the line it belongs to: then something goes on between the two that was not read."""
    inside = part.x0 > bar.x0 and part.x1 < bar.x1 and part.y0 > bar.y0 and part.y1 < bar.y1
    if inside or _overlap(part.y0, part.y1, bar.y0 - bar.first, bar.y1) < -3:
        return False  # boxes of writing are a point or two too small where something is cut off
    rows, before = page.edges[int(part.y0) // CELL: int(part.y1) // CELL + 1].any(0), part.cx < bar.cx
    gap = rows[int(part.x1) // CELL + 1: int(bar.x0) // CELL] if before else rows[int(bar.x1) // CELL + 1: int(part.x0) // CELL][::-1]
    return len(gap) < 3 or gap[: int(part.h / CELL)].any()


def _rooms(page, frames, parts, share=.6):
    """Gives each part the free space around it: how far it is to the next line above, below, left and right.

    share: how much of the length of the part a line must cover.
    """
    walls = np.zeros(int(page.groups.max()) + 2, bool)
    walls[[f.group for f in frames]] = True
    walls = walls[page.groups]
    upright = walls.copy()
    upright[:, 1:] |= walls[:, :-1]  # round ends of a button run through two columns
    for p in parts:
        x0, y0, x1, y1 = (int(n) // CELL for n in p.box)
        across, along = walls[:, x0: x1 + 1].mean(1) > share, upright[y0: y1 + 1].mean(0) > share
        up, down, left, right = (np.flatnonzero(n) for n in (across[:y0], across[y1 + 1:], along[:x0], along[x1 + 1:]))
        p.room = (int(left[-1] + 1) * CELL if len(left) else 0, int(up[-1] + 1) * CELL if len(up) else 0,
                  int(right[0] + x1 + 1) * CELL if len(right) else page.w, int(down[0] + y1 + 1) * CELL if len(down) else page.h)


def _same_space(a, b):
    """Whether two parts lie between the same two lines, not far apart."""
    return (a.room[1] > 0 and b.room[1] > 0 and max(a.room[3] - a.room[1], b.room[3] - b.room[1]) <= 140 and a.room[0] - 4 <= b.cx <= a.room[2] + 4
            and abs(a.room[1] - b.room[1]) <= CELL and abs(a.room[3] - b.room[3]) <= CELL)


def _beside(a, b):
    """Whether two parts are in the same row."""
    if a.room and b.room and not (a.room[0] - 4 <= b.cx <= a.room[2] + 4 and b.room[0] - 4 <= a.cx <= b.room[2] + 4):
        return False
    if min(a.room[1], b.room[1]) > 0 and max(a.room[3] - a.room[1], b.room[3] - b.room[1]) <= 140 and a.room[0] - 4 <= b.cx <= a.room[2] + 4:
        return _same_space(a, b)
    return abs(a.cy - b.cy) < 9


def _join(texts):
    return ": ".join(t.text for t in sorted(texts, key=lambda t: t.x0))


def find(picture, lines, read=None, larger=1.0):
    """All elements of the picture (RGB, any size) from top to bottom, and notes on what is not among them.

    lines: [(x, y, width, height, text)] from text recognition in units of WIDTH, best one entry per word.
    read: the recognition itself, picture -> entries in points; with it single digits are found that it overlooked at first.
    larger: how much larger things are than on the iPhone they were measured on, see devices.larger().
    """
    page = _Page(picture, larger)
    screen = _Screen(page, lines)
    screen.keys()
    screen.shapes()
    screen.panel()
    screen.covered()
    screen.writing(read)
    screen.icons(read)
    _rooms(page, screen.walls(), [*screen.texts, *screen.symbols, *screen.switches, *screen.pictures])
    screen.lone()
    screen.fields()
    screen.cells()
    screen.front()
    screen.rows()
    screen.values()
    screen.buttons()
    screen.tabs()
    screen.calculator()
    screen.rest()
    screen.goes_on()
    k = page.k
    return tuple(Element(p.kind, p.cx / k, p.cy / k, p.w / k, p.h / k, p.text, p.state) for p in screen.all()), tuple(screen.notes)
