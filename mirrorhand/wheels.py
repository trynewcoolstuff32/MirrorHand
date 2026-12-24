# SPDX-License-Identifier: FSL-1.1-MIT
"""The wheels on which iOS lets people choose a time, a date or one of several texts: reads them and says which has to turn how far.

    dials = read(picture)                           [Dial(x=180, y=420, high=37, rows={-1: "06", 0: "07", 1: "08"}), ...]
    plan(wanted("7:30"), dials)                     [(0, 0), (1, 5)]: the second one by five rows

The row in the middle is chosen. Text recognition leaves out a digit that stands alone, but it reads the same digit three times in a row,
so every row that it has missed is set side by side and read once more.
"""

import re
from collections import Counter
from typing import NamedTuple

import numpy as np
from PIL import Image

from mirrorhand import find, ocr
from mirrorhand.model import WIDTH, PhoneError

NEAR, FAR = 18, 50  # units from one row to the next. Rows of a list stand further apart, lines of a text closer
BESIDE, SIDE = 14, 6  # units between the middles or between the sides of two rows of one wheel
PALE, PALER = 0.85, 0.95  # so much less than the chosen row stands the next one out, and so much less than that one the third
SEEN = 12  # of 255; what stands out less is empty
APART = 12  # units; a wider gap in the chosen row separates two wheels
INK = 60  # of 255; differs so much from the ground
STRIDE, LEAP = 3, 8  # rows to turn at once to see every one of them, or only where in the alphabet the wheel stands
TILES, GAP, ROUND = 3, 2, 16  # how a single row is set side by side: times, pixels between and around
HALVES = {"am": 0, "a m": 0, "vorm": 0, "pm": 1, "p m": 1, "nachm": 1}
MONTHS = ("january januar janvier gennaio enero", "february februar fevrier febbraio febrero", "march marz mars marzo", "april avril aprile abril",
          "may mai maggio mayo", "june juni juin giugno junio", "july juli juillet luglio julio", "august aout agosto",
          "september septembre settembre septiembre", "october oktober octobre ottobre octubre", "november novembre noviembre",
          "december dezember decembre dicembre diciembre")
_TIME = re.compile(r"(?i)(\d{1,2})(?:[:.](\d{2}))?(?:[:.](\d{2}))? ?(am|pm|a\.m\.|p\.m\.|uhr)?")
_DAY, _MONTH, _YEAR = r"(?P<d>\d{1,2})(?:\.|st|nd|rd|th)?", r"(?P<m>[^\W\d]+)\.?", r"(?P<y>\d{4})"
_DATES = [re.compile("(?i)" + p) for p in (rf"{_DAY} {_MONTH},?(?: {_YEAR})?", rf"{_MONTH} {_DAY}(?:,? {_YEAR})?", rf"{_MONTH} {_YEAR}",
                                            rf"(?P<d>\d{{1,2}})\.(?P<m>\d{{1,2}})\.{_YEAR}?", r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})")]


class Dial(NamedTuple):
    x: float
    y: float  # of the chosen row
    high: float  # units from one row to the next
    rows: dict  # {0: what is chosen, 1: the row below it, -1: the one above, ...}, only what can be read

    @property
    def shows(self):
        return self.rows.get(0, "")


class Wanted(NamedTuple):
    text: str
    time: tuple = ()  # hour, minute, second as far as they were given
    half: int | None = None  # 0 for am, 1 for pm
    day: int = 0
    month: int = 0
    year: int = 0
    number: int | None = None


# What is wanted

def month(word):
    """1 to 12 for its name, also a short one, in the languages of the approvals. 0 if it is none."""
    word = find.fold(word).strip()
    return next((i for i, names in enumerate(MONTHS, 1) if len(word) >= 3 and any(find.fold(n).startswith(word) for n in names.split())), 0)


def wanted(text):
    text = " ".join(text.split())
    for pattern in _DATES:
        if m := pattern.fullmatch(text):
            given = {"y": 0, "d": 0, **{name: value for name, value in m.groupdict().items() if value}}
            number = int(given["m"]) if given["m"].isdecimal() else month(given["m"])
            if 0 < number <= 12:
                return Wanted(text, day=int(given["d"]), month=number, year=int(given["y"]))
    m = _TIME.fullmatch(text)
    if m and (m[2] or m[4]) and int(m[1]) < 24 and int(m[2] or 0) < 60 and int(m[3] or 0) < 60:
        half = HALVES.get(find.fold(m[4] or "").strip())
        return Wanted(text, tuple(int(v) for v in (m[1], m[2] or 0, m[3]) if v is not None), half)
    return Wanted(text, month=month(text), number=_number(text, unit=True))


# What the wheels show

def _middle(line):
    return line.y + line.h / 2


def _grey(picture):
    return np.asarray(picture.convert("L"), np.int16)


def _stands_out(grey, box, k):
    """How much the darkest or lightest part of this box differs from its ground."""
    x0, y0, x1, y1 = (max(0, round(v * k)) for v in box)
    part = grey[y0:y1, x0:x1]
    return float(np.percentile(np.abs(part - np.median(part)), 99)) if part.size else 0.0


def _beside(a, b):
    """Whether two texts can be rows of one wheel: their middles or one of their sides are in line."""
    return min(abs(a.x + a.w / 2 - b.x - b.w / 2) / BESIDE, abs(a.x - b.x) / SIDE, abs(a.x + a.w - b.x - b.w) / SIDE) <= 1


def _axis(lines, grey, k):
    """(height of the chosen row, distance of the rows), None if there is no wheel. In one place everything stands out in full, and above and below
    it less and less. To know the distance, any two rows of a wheel are enough, also with one or two between them that text recognition has left out."""
    found, lines = [], sorted(lines, key=_middle)
    for i, a in enumerate(lines):
        b = next((b for b in lines[i + 1:] if _middle(b) - _middle(a) >= NEAR and _beside(a, b)), None)
        if b:
            way, box = _middle(b) - _middle(a), (min(a.x, b.x) - 2, max(a.x + a.w, b.x + b.w) + 2)
            found += [(y, high) for high in (way, way / 2, way / 3) if NEAR <= high <= FAR for row in range(-2, round(way / high) + 3)
                      if _chosen(grey, box, y := _middle(a) + row * high, high, k)]
    if not found:  # of a wheel with numbers it is possible that only the chosen row was read
        found = [(_middle(a), high) for a in lines if _number(a.text) is not None for high in range(NEAR + 12, FAR, 3)
                 if _chosen(grey, (a.x - 2, a.x + a.w + 2), _middle(a), high, k, True)]
    if not found:
        return None
    near = max(([(other, far) for other, far in found if abs(y - other) < 6 and abs(high - far) < 4] for y, high in found), key=len)
    return tuple(float(np.median(values)) for values in zip(*near, strict=True))


def _chosen(grey, box, y, high, k, both=False):
    """Whether the chosen row of a wheel lies at this height. both: with rows above and below it."""
    def ink(row):
        return _stands_out(grey, (box[0], y + (row - .4) * high, box[1], y + (row + .4) * high), k)

    full = ink(0)
    if full <= INK:
        return False
    there = 0
    for way in -1, 1:  # the wheel may end behind the chosen row, or behind the next one
        near, far = ink(way), ink(2 * way)
        if near > PALE * full or far > max(PALER * near, SEEN):
            return False
        there += far > SEEN
    return there == 2 if both else there > 0


def _spans(grey, y, high, k):
    """[(left, right)] of what stands in the chosen row, in units."""
    band = grey[round((y - .4 * high) * k): round((y + .4 * high) * k)]
    ink = np.flatnonzero((np.abs(band - np.median(band)) > INK).any(0)) / k
    if not ink.size:
        return []
    cuts = np.flatnonzero(np.diff(ink) > APART)
    return list(zip(ink[[0, *(cuts + 1)]], ink[[*cuts, -1]], strict=True))


def _again(grey, left, right, y, high, k):
    """Reads one row alone. "" if nothing stands there, or nothing that can be read."""
    part = grey[max(0, round((y - .42 * high) * k)): round((y + .42 * high) * k), max(0, round(left * k)): round(right * k)]
    ink = np.abs(part - np.median(part)) if part.size else part
    if not part.size or ink.max() < INK / 2:
        return ""
    ink[ink < ink.max() / 4] = 0  # the edge of the marking
    rows, columns = (np.flatnonzero(ink.any(axis)) for axis in (1, 0))
    one = 255 - ink[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1] * 255 // ink.max()
    tiled = np.pad(np.tile(np.pad(one, ((0, 0), (GAP, GAP)), constant_values=255), (1, TILES)), ROUND, constant_values=255)
    picture = Image.fromarray(tiled.astype(np.uint8))
    text = "".join(line.text for line in ocr.read(picture.resize((picture.width * 2, picture.height * 2), Image.Resampling.BICUBIC))).replace(" ", "")
    size = len(text) // TILES
    parts = Counter(text[i: i + size] for i in range(0, size * TILES, size)) if size else {"": 0}
    best, often = Counter(parts).most_common(1)[0]
    return best if often >= 2 and len(text) == size * TILES else ""


def read(picture):
    """All wheels on the screen from left to right. Empty if there are none."""
    k, grey, lines = picture.width / WIDTH, _grey(picture), ocr.read(picture)
    axis = _axis(lines, grey, k)
    if not axis:
        return []
    y, high = axis
    spans, dials = _spans(grey, y, high, k), []
    for i, (left, right) in enumerate(spans):  # a longer text in another row reaches further, but not into the next wheel
        low = max(left - 40, (spans[i - 1][1] + left) / 2 if i else 0)
        far = min(right + 40, (right + spans[i + 1][0]) / 2 if i + 1 < len(spans) else WIDTH)
        rows = {}
        for line in lines:
            off = (_middle(line) - y) / high  # on a drum the outer rows stand closer together
            if low <= line.x + line.w / 2 <= far and abs(off) < 3.2:
                rows[round(off + .2 * np.sign(off))] = line.text
        numbers = any(_number(rows.get(row)) is not None for row in (-1, 0, 1))
        for row in -1, 0, 1:  # also once more if it is the only one that is no number: «ZU3U» is 2030
            if (row not in rows or numbers and _number(rows[row]) is None) and (text := _again(grey, low, far, y + row * high, high, k)):
                rows[row] = text
        if 1 in rows or -1 in rows:  # else a word beside a wheel, such as «hours»
            dials.append(_right(Dial((left + right) / 2, y, high, rows)))
    return dials


def _right(dial):
    """With the number alone that must stand in the middle: text recognition may take it for something else, or read a unit beside it as well."""
    found, text = _numbers(dial), dial.shows
    if not found or text.isdecimal() and int(text) == found[0]:
        return dial
    digits = 2 if any(re.match(r"0\d", other) for other in dial.rows.values()) else 1
    return dial._replace(rows={**dial.rows, 0: f"{found[0]:0{digits}}"})


# Which one has to turn

def _number(text, unit=False):
    """With what text recognition makes of digits: «oo» is 00. unit: also with a word behind it, as in «15 min»."""
    m = re.fullmatch(r"([\dOoIl|]{1,4})[.,]?" + (r"(?: ?([^\W\d]{1,7})\.?)?" if unit else "()"), text or "")
    return int(m[1].translate(str.maketrans("OoIl|", "00111"))) if m and not month(m[2] or "") else None


def _numbers(dial):
    """(the chosen number, how much the next row has more), None if it is no wheel of numbers. A row that was misread is outvoted."""
    seen = {row: dial.rows[row] for row in (-1, 0, 1) if row in dial.rows}
    units = {re.sub(r"[\W\d]", "", text) for row, text in seen.items() if row and _number(text) is None}
    there = {row: n for row, text in seen.items() if (n := _number(text, unit=True)) is not None}
    if len(units) > 1 or len(there) < min(2, len(seen)):
        return None
    steps = Counter((there[b] - there[a]) // (b - a) for a in there for b in there if a < b and there[b] > there[a])
    step = min(steps, key=lambda step: (-steps[step], step), default=1)
    votes = Counter(dict.fromkeys(there.values(), 0))
    for row, n in there.items():
        votes[n - row * step] += 1.5 if row == 0 else 1
    return votes.most_common(1)[0][0], max(step, 1)


def _shorter(rows, around, straight):
    """The shorter way, if the wheel goes on from the start behind its end. around: after so many rows."""
    return rows if straight or not around else (rows + around // 2) % around - around // 2


def plan(want, dials, nth=0, straight=()):
    """[(number of the wheel, rows to turn: later ones if positive, 0 if it is right, None if the text is not in sight)]
    nth: which wheel, counted from 1. straight: wheels that have turned out to end somewhere."""
    if not dials:
        raise PhoneError("NOT_FOUND", "there is no wheel on the screen: " + ("look" if want.time or want.day else f'tap "{want.text}"'))
    if nth > len(dials):
        raise PhoneError("NOT_FOUND", f"there {_are(len(dials), 'wheel')}: pick {want.text} nth={len(dials)}")
    mine = [nth - 1] if nth else list(range(len(dials)))
    numbers = {i: found for i in mine if (found := _numbers(dials[i]))}

    def turn(i, goal, around=0):
        now, step = numbers[i]
        if odd := (goal - now) % step:
            there = re.sub(rf"(.*(?<!\d))0*{goal}(?!\d)", lambda m: f"{m[1]}{goal - odd:02}", want.text, count=1)
            raise PhoneError("NOT_FOUND", f"the wheel goes in steps of {step}, so it has no {goal}, the next one is {goal - odd}: pick {there}")
        return i, _shorter((goal - now) // step, around // step, i in straight)

    if want.time:
        return _plan_time(want, dials, list(numbers), turn)
    months = [i for i in mine if any(month(text) for text in dials[i].rows.values())]
    if want.month and months:
        return _plan_date(want, dials, months[0], numbers, turn, straight)
    if want.day or want.year:
        raise PhoneError("NOT_FOUND", "no wheel shows the names of the months: look")
    if want.number is not None and numbers:
        fit = [i for i, (now, _) in numbers.items() if (now > 999) == (want.number > 999)] or list(numbers)
        if len(fit) > 1:
            likely = max(fit) if want.number > 23 else min(fit)
            raise PhoneError("AMBIGUOUS", f"there {_are(len(fit), 'wheel')} with such numbers; say which one: pick {want.text} nth={likely + 1}")
        return [turn(fit[0], want.number)]
    return [_plan_text(want.text, dials, mine, numbers)]


def _are(count, what):
    return f"is only 1 {what}" if count == 1 else f"are {count} {what}s"


def _half(text):
    return HALVES.get(find.fold(text).strip())


def _plan_time(want, dials, numbers, turn):
    halves = [i for i, dial in enumerate(dials) if any(_half(text) is not None for text in dial.rows.values())]
    if len(numbers) < len(want.time):
        raise PhoneError("NOT_FOUND", f"a time needs {len(want.time)} wheels with numbers, there {_are(len(numbers), 'such wheel')}: look")
    hour, out = want.time[0], []
    if want.half is not None:
        hour = hour % 12 + 12 * want.half
    if halves:
        rows = dials[halves[0]].rows
        row = min((row for row, text in rows.items() if _half(text) is not None), key=abs)
        out = [(halves[0], row + (hour >= 12) - _half(rows[row])), turn(numbers[0], hour % 12 or 12, 12)]
    else:
        out = [turn(numbers[0], hour, 24)]
    return out + [turn(i, goal, 60) for i, goal in zip(numbers[1:], want.time[1:], strict=False)]


def _plan_date(want, dials, months, numbers, turn, straight):
    """The day comes last: iOS changes it if the month before has fewer days."""
    years, days = ([i for i, (now, _) in numbers.items() if (now > 31) == long] for long in (True, False))
    for asked, there, name in (want.year, years, "year"), (want.day, days, "day"):
        if asked and not there:
            raise PhoneError("NOT_FOUND", f"there is no wheel for the {name}: pick {MONTHS[want.month - 1].split()[0].capitalize()}")
    rows = dials[months].rows
    row = min((row for row, text in rows.items() if month(text)), key=abs)
    return [*([turn(years[0], want.year)] if want.year else []), (months, _shorter(row + want.month - month(rows[row]), 12, months in straight)),
            *([turn(days[0], want.day, 31)] if want.day else [])]


def _plan_text(text, dials, mine, numbers):
    for i in mine:
        for row in sorted(dials[i].rows, key=abs):
            if find.likeness(text, dials[i].rows[row]) >= find.ALIKE:
                return i, row
    words = [i for i in mine if i not in numbers]
    if len(words) == 1:
        return words[0], None
    raise PhoneError("AMBIGUOUS" if words else "NOT_FOUND", f"no wheel shows «{text}»" + (
        f"; say which one has it: pick {text} nth={words[0] + 1}" if words else ", they only have numbers: look"))


class Search:
    """The way to a text that is not in sight: from one end of its wheel to the other. If the rows are in the order of the alphabet, in larger steps."""

    def __init__(self, text):
        self.text, self.way, self.ends, self.sorted, self.rows = find.plain(text), 0, 0, True, []

    def next(self, dial):
        """How many rows to turn now. 0 if both ends have been seen."""
        rows, before = [find.plain(dial.rows[row]) for row in sorted(dial.rows)], self.rows
        self.rows = rows
        if rows == before:  # an end
            self.ends, self.way, self.sorted = self.ends + 1, -self.way, False
            return self.way * STRIDE if self.ends < 2 else 0
        further = (self.text > rows[-1]) - (self.text < rows[0]) if self.sorted and rows == sorted(rows) else 0
        if further and further != -self.way:
            self.way = further
            return further * LEAP
        self.sorted, self.way = False, further or self.way or 1  # it went past the text, or there is no order
        return self.way * STRIDE
