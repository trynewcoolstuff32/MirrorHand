# SPDX-License-Identifier: FSL-1.1-MIT
"""What an AI agent already knows about the screen: short numbers that stay, and only the news.

    memory = Memory()         one for each session
    memory.describe(screen)   1 back | 2 Settings
                              3 Wi-Fi: Home
                              4 Bluetooth [on]
    memory.describe(screen)   changed: 4 Bluetooth [off]
    memory.element(4)         where to touch
    memory.name(9, "Cart")    from now on this icon is called Cart, in all sessions

An agent pays for a line not once but in every later step, because it reads its whole history each time.

A number belongs to one thing on one page and never moves on to another. Recognising a thing again by its place is not enough:
after a row was deleted, the next row stands there with the same buttons. So a row is known by its first text, and everything
else in the row goes with it.
"""

import base64
import re
import threading
from collections import Counter
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from mirrorhand import store
from mirrorhand.model import WIDTH, Element, PhoneError

LAST = 999  # a step takes numbers of up to three digits
PAGES = 50
LONG, SMALL_PRINT = 200, 50  # characters: longer texts are cut, and explanations in small print already here. «read» has all of it
FORGET = 30_000  # characters: after so much other text an agent gets the whole page again instead of a reference to it
ICONS, MOST_ICONS = "icons.json", 500
SAME_LOOK, SURELY = .9, .95  # likeness of two pictures of one icon: at its place on a page, and anywhere for a learned name
BAR = 110  # points at the upper and lower edge where bars stay in place while the page scrolls
GRAPHIC = ("icon", "image")
SIDE, FILL = 24, 20  # points: every icon is brought to this size before it is compared


@dataclass(slots=True)
class _Mark:
    """One thing that has a number."""

    element: Element  # as last seen
    look: np.ndarray | None  # only of icons and pictures
    own: str  # its text before a learned name replaced it
    seen: int = 0  # the last look it was in
    told: Element | None = None  # as the agent knows it


@dataclass(slots=True)
class _Page:
    name: str
    title: Element | None
    marks: list
    seen: int = 0
    told: int = -1  # how much the agent had been told when it got the whole page, -1 never
    notes: tuple = ()  # those the agent knows, for the place it has scrolled to


# ---------- Texts ----------

_CONFUSED = str.maketrans("i|10", "lllo")  # signs that text recognition mixes up from one look to the next
_NUMBER = re.compile(r"[^\W\d_]{0,3}[\d\s.,:;%+\-/€$£°'’()]*\d[\d\s.,:;%+\-/€$£°'’()]*[^\W\d_]{0,3}")


def _plain(text):
    return " ".join(text.casefold().translate(_CONFUSED).split())


def _label(element):
    """What stays the same about an element: its text without the value behind the colon."""
    return _plain(element.text if element.kind in GRAPHIC else element.text.split(": ")[0])


def _alike(a, b):
    """Whether two readings may be of one text: in a long word a single letter may differ, but no digit and no short word («on», «no»)."""
    a, b = _plain(a), _plain(b)
    words = list(zip(a.split(), b.split(), strict=False))
    odd = [(v, w) for v, w in words if v != w]
    return len(a) == len(b) and len(odd) <= 1 + len(words) // 8 and all(
        len(v) == len(w) > 4 and sum(x != y for x, y in zip(v, w, strict=True)) == 1 and not re.search(r"\d", v + w) for v, w in odd)


def _line(element):
    """How an agent reads it. A text that starts with a digit stands in quotes, else it would run into the number."""
    text = " ".join(element.text.split())
    # Several lines in small print: 17 points of the iPhone are normal, explanations below a setting have 13
    most = SMALL_PRINT if element.h > 24 and element.w * element.h < 180 * len(text) else LONG
    if element.kind == "text" and len(text) > most + 20:
        text = text[:most].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"
    if text[:1].isdigit():
        text = f'"{text}"'
    field = "[field]" if element.kind == "field" else ""
    return " ".join(p for p in (str(element.n), text or ("" if field else element.kind), field, f"[{element.state}]" if element.state else "") if p)


def _side_by_side(elements):
    """A row as one line. Pictures without a name that follow each other share their word, such as the photos of a library: «12-14 images»."""
    parts = []  # [first number, last number, what stands behind it]
    for e in elements:
        number, _, words = _line(e).partition(" ")
        if parts and words == parts[-1][2] == e.kind and e.kind in GRAPHIC and e.n == parts[-1][1] + 1:
            parts[-1][1] = e.n
        else:
            parts.append([number, e.n, words])
    return " | ".join(f"{a} {words}" if int(a) == b else f"{a}-{b} {words}s" for a, b, words in parts)


def _ranges(numbers):
    """1, 2, 3, 7 as «1-3, 7»."""
    out = []
    for n in sorted(numbers):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in out)


def _rows(things, place=lambda thing: thing):
    """Things side by side, from top to bottom. place gives the element that belongs to a thing."""
    rows = []
    for thing in sorted(things, key=lambda t: place(t).y):
        if rows and place(thing).y - place(rows[-1][0]).y < 10:
            rows[-1].append(thing)
        else:
            rows.append([thing])
    return [sorted(row, key=lambda t: place(t).x) for row in rows]


# ---------- Icons ----------

def _look(picture, element):
    """What an icon looks like, whatever its colour, size and exact place: 24 x 24 points, how far each is from the colour of the ground."""
    if picture is None:
        return None
    k = picture.width / WIDTH
    inset = .12 * element.w if min(element.w, element.h) > 60 else 0  # app icons all have the same outline
    x0, y0, x1, y1 = (round((v + d) * k) for v, d in zip(element.box, (inset, inset, -inset, -inset), strict=True))
    box = max(x0, 0), max(y0, 0), min(x1, picture.width), min(y1, picture.height)
    if box[2] - box[0] < 4 or box[3] - box[1] < 4:
        return None
    grey = picture.crop(box).convert("L")
    if max(grey.size) > 80:
        grey.thumbnail((80, 80), Image.Resampling.BOX)
    grey = np.asarray(grey).astype(np.float32)
    ink = np.abs(grey - np.median(np.concatenate([grey[0], grey[-1], grey[:, 0], grey[:, -1]])))
    if ink.max() < 12:
        return None  # an even surface
    rows, columns = (np.flatnonzero((ink > .4 * ink.max()).any(axis)) for axis in (1, 0))
    ink = ink[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1]
    h, w = (max(1, round(n * FILL / max(ink.shape))) for n in ink.shape)
    look, top, left = np.zeros((SIDE, SIDE), np.float32), (SIDE - h) // 2, (SIDE - w) // 2
    look[top: top + h, left: left + w] = Image.fromarray(ink).resize((w, h), Image.Resampling.BOX if h < ink.shape[0] else Image.Resampling.BILINEAR)
    look -= look.mean()
    return (look / (np.linalg.norm(look) + 1e-6)).ravel()


def _likeness(look, others):
    """1 for the same picture, around 0 for unrelated ones."""
    return np.einsum("i,ji->j", look, others) if len(others) else np.zeros(1)


def _same_size(a, b):
    return .7 < (a + 1) / (b + 1) < 1.4


def _pack(look):
    return base64.b85encode(np.clip(look * 400, -127, 127).astype(np.int8).tobytes()).decode()


def _unpack(text):
    look = np.frombuffer(base64.b85decode(text), np.int8).astype(np.float32)
    if look.size != SIDE * SIDE or not look.any():
        raise ValueError("not an icon")
    return look / np.linalg.norm(look)


# ---------- Recognising a page ----------

def _title(things, height):
    """The heading of a page: writing much larger than the rest in the upper half, else the text in the middle of the top bar."""
    lines = [e for e in things if e.kind in ("text", "button") and e.y < height / 2 and re.search(r"[^\W\d_]{2}", e.text) and e.w > .3 * e.h * len(e.text)]
    big = max(lines, key=lambda e: e.h, default=None)
    if big and big.h > 1.5 * np.median([e.h for e in lines]):
        return big
    return min((e for e in lines if e.y < BAR and abs(e.x - WIDTH / 2) < 120), key=lambda e: abs(e.x - WIDTH / 2), default=None)


def _may_be(element, look, mark):
    """Whether a thing at the expected place can be the one that was there before."""
    old = mark.element
    if (element.kind in GRAPHIC) != (old.kind in GRAPHIC):
        return False
    if element.kind not in GRAPHIC:
        return _alike(_label(element), _label(old)) or bool(_NUMBER.fullmatch(element.text) and _NUMBER.fullmatch(old.text))
    if element.text and element.text == old.text:
        return True
    if look is None or mark.look is None:
        return not element.text and not old.text
    return float(look @ mark.look) > SAME_LOOK


def _near(element, old):
    """Whether one of the edges or the middle is at the same place from left to right."""
    return min(abs(a - b) for a, b in zip((element.x, *element.box[::2]), (old.x, *old.box[::2]), strict=True)) < 9


class _Matcher:
    """Finds for each thing on the screen its mark on a page that is already known."""

    def __init__(self, marks, things, looks, height):
        self.marks, self.things, self.looks, self.height = marks, things, looks, height
        self.pairs = {}
        self._by_label()
        self._by_look()
        rows = _rows(range(len(things)), lambda i: things[i])
        heads = [next((i for i in row if things[i].kind not in GRAPHIC and things[i].text), row[0]) for row in rows]
        for r, (row, head) in enumerate(zip(rows, heads, strict=True)):
            if head not in self.pairs:
                around = [self.shift(h) for h in (heads[max(r - 1, 0)], heads[min(r + 1, len(rows) - 1)]) if h in self.pairs]
                self._take(head, around + [0] * (len(rows) == 1))
            for i in row:
                if i != head:
                    self._go_with(head, i)

    def shift(self, i):
        """How far a thing has moved down."""
        return self.things[i].y - self.pairs[i].element.y

    def _by_label(self):
        """Texts that are there exactly once, before and now. Icons and short texts, such as the digits of a keypad, only count at their place."""
        labels, known = [_label(e) for e in self.things], {}
        for m in self.marks:
            known.setdefault(_label(m.element), []).append(m)
        count = Counter(labels)
        for i, (e, label) in enumerate(zip(self.things, labels, strict=True)):
            if label and count[label] == 1 and len(known.get(label, ())) == 1:
                old = known[label][0].element
                if len(label) > 3 and e.kind not in GRAPHIC and old.kind not in GRAPHIC or _near(e, old) and abs(e.y - old.y) < 9:
                    self.pairs[i] = known[label][0]

    def _by_look(self):
        """Photos that are there exactly once. Icons are not enough on their own: each row may have the same."""
        marks = [m for m in self.marks if m.look is not None and m.element.kind == "image"]
        places = [i for i, e in enumerate(self.things) if e.kind == "image" and self.looks[i] is not None]
        if not marks or not places:
            return
        alike = np.stack([self.looks[i] for i in places]) @ np.stack([m.look for m in marks]).T > SAME_LOOK
        for row, column in zip(*np.nonzero(alike), strict=True):
            if alike[row].sum() == alike[:, column].sum() == 1:
                self.pairs[places[row]] = marks[column]

    def _go_with(self, head, i):
        """A thing further right in a row is the one that was in this row before, or it is new. A photo is known by its look alone."""
        old = self.pairs.get(i)
        if old and old.element.kind == "image" or old and head in self.pairs and abs(self.things[i].y - old.element.y - self.shift(head)) < 9:
            return
        self.pairs.pop(i, None)
        self._take(i, [self.shift(head)] if head in self.pairs else [])

    def _take(self, i, shifts):
        """Looks for the mark at the place where the thing was before. In the bars at the edges that is the same place."""
        e = self.things[i]
        taken = {id(m) for m in self.pairs.values()}
        for shift in shifts + [0] * (not BAR < e.y < self.height - BAR):
            for m in self.marks:
                if id(m) not in taken and abs(e.y - shift - m.element.y) < 9 and _near(e, m.element) and _may_be(e, self.looks[i], m):
                    self.pairs[i] = m
                    return


# ---------- Memory ----------

_NAMING = threading.Lock()  # several agents in one program: read, add and write must not mix


class Memory:
    """What one agent has seen and been told in its session."""

    def __init__(self):
        self._lock = threading.RLock()  # an agent may send two calls at once
        self._numbers = {}  # number: mark
        self._pages = []
        self._page = self._last = None  # the current one, and the one told about last
        self._view = []  # marks of the current screen in its order
        self._screen = None  # as see has returned it last
        self._now = 0  # number of the look
        self._told = 0  # characters told so far
        self._stamp, self._icons, self._known = None, [], np.zeros((0, SIDE * SIDE), np.float32)

    def see(self, screen):
        """The same screen with numbers, and with the names learned for icons. What was there before keeps its number."""
        with self._lock:
            self._now += 1
            bar = [e for e in screen.elements if _in_status_bar(e, screen)]
            own = [e for e in screen.elements if e not in bar]
            looks = [_look(screen.picture, e) if e.kind in GRAPHIC else None for e in own]
            things = [self._learned(e, look) for e, look in zip(own, looks, strict=True)]
            pairs, moved = self._recognise(things, looks, screen.height)
            page = self._page
            if moved:
                page.notes = ()  # «more below» is said again after each scrolling, so that its absence says something
            self._view = []
            for i, (e, look) in enumerate(zip(things, looks, strict=True)):
                mark = pairs.get(i)
                if mark is None:
                    mark = _Mark(replace(e, n=self._free_number()), look, own[i].text)
                    self._numbers[mark.element.n] = mark
                    page.marks.append(mark)
                old = mark.element
                # A name that recognition finds in one look and not in the next would be news each time
                same = _alike(old.text, e.text) or not e.text and look is not None and mark.look is not None and look @ mark.look > SAME_LOOK
                mark.element = replace(e, n=old.n, text=old.text if same else e.text)
                mark.look, mark.own, mark.seen = mark.look if look is None else look, own[i].text or mark.own, self._now
                self._view.append(mark)
            for mark in page.marks:
                if moved and mark.seen < self._now:  # scrolled out of sight, still above or below the rest
                    mark.element = replace(mark.element, y=mark.element.y + moved)
            self._screen = replace(screen, elements=(*bar, *(m.element for m in self._view)))
            return self._screen

    def describe(self, screen, full=False, region=None):
        """The screen for an agent, in as few characters as possible: all of it the first time, then only what is new.

        full: all of it again, for an agent that has lost its history. region: only what is in (x0, y0, x1, y1).
        """
        with self._lock:
            if screen is not self._screen:
                self.see(screen)
            page, view = self._page, self._view
            if region:
                x0, y0, x1, y1 = region
                view = [m for m in view if x0 <= m.element.x <= x1 and y0 <= m.element.y <= y1]
            text = "\n".join(_side_by_side([m.element for m in row]) for row in _rows(view, lambda m: m.element)) or "nothing recognised"
            if not region:
                text = "\n".join([text, *screen.notes])
                gone = [m for m in page.marks if m.told and m.seen < self._now]
                news = self._news(view, gone, [n for n in screen.notes if n not in page.notes])
                if full or page.told < 0 or self._told - page.told > FORGET or len(news) >= len(text):
                    page.told = self._told
                else:
                    text = news
                for m in gone:
                    m.told = None
                page.notes, self._last = screen.notes, page
            for m in view:
                m.told = m.element
            self._told += len(text)
            return text

    def element(self, n):
        """Where number n is now. Raises NUMBER_GONE if the agent means something else than what is there, or something that has left the screen."""
        with self._lock:
            mark = self._numbers.get(n)
            if mark is None or mark.told is None:
                raise PhoneError("NUMBER_GONE", f"{n}, look again")
            if mark.seen < self._now:
                raise PhoneError("NUMBER_GONE", f"{_line(mark.told)}, not on the screen any more")
            if not _alike(_label(mark.told), _label(mark.element)):
                raise PhoneError("NUMBER_GONE", f"{_line(mark.told)}, it is now {_line(mark.element)}")
            return mark.element

    def name(self, n, name):
        """Teaches the icon with number n its name for good."""
        with self._lock, _NAMING:
            mark = self._numbers.get(n)
            if mark is None or mark.look is None:
                raise PhoneError("NO_ICON", f"{n} is not an icon")
            self._stamp = None  # another session may have written just now
            self._load()
            size, likeness = max(mark.element.w, mark.element.h), _likeness(mark.look, self._known)
            others = [icon for icon, like in zip(self._icons, likeness, strict=False) if like < SURELY or not _same_size(icon["size"], size)]
            store.save(ICONS, [*others, {"name": name, "was": mark.own, "size": round(size), "look": _pack(mark.look)}][-MOST_ICONS:])
            mark.element = replace(mark.element, text=name)
            self._screen = None

    # ---------- Inside ----------

    def _recognise(self, things, looks, height):
        """Finds the page and makes it the current one, a new one if none fits. Returns its marks for the things, and how far it was scrolled."""
        title = _title(things, height)
        labels = {_label(e) for e in things}
        known = sorted(self._pages, key=lambda p: (p is self._page, len(labels & {_label(m.element) for m in p.marks}), p.seen), reverse=True)
        for page in known[:4]:
            pairs = _Matcher(page.marks, things, looks, height).pairs
            same, moved = _is_page(page, title, things, pairs, height)
            if same:
                break
        else:
            page, pairs, moved = _Page(title.text if title else "", title, []), {}, 0
            self._pages.append(page)
            if len(self._pages) > PAGES:
                self._pages.remove(min(self._pages[:-1], key=lambda p: p.seen))
        page.title, page.seen, self._page = title or page.title, self._now, page
        return pairs, moved

    def _news(self, view, gone, notes):
        """What has changed on the page since the agent was told about it."""
        known = [m for m in view if m.told and _line(m.told) == _line(m.element)]
        changed = [m for m in view if m.told and m not in known]
        new = _rows([m for m in view if not m.told], lambda m: m.element)
        parts = []
        if self._page is not self._last:
            parts.append(f"{self._page.name or 'known page'} again: {_ranges(m.element.n for m in known)}")
        if gone:
            parts.append(f"gone: {_ranges(m.element.n for m in gone)}")
        if changed:
            parts.append("changed: " + " | ".join(_line(m.element) for m in changed))
        if new:
            parts.append("new: " + "\n".join(_side_by_side([m.element for m in row]) for row in new))
        return "\n".join(parts + notes) or "no change"

    def _free_number(self):
        """The next number. Only when all are used up, the one that has been out of sight for longest is given out again."""
        if len(self._numbers) < LAST:
            return len(self._numbers) + 1
        n, old = min(self._numbers.items(), key=lambda item: item[1].seen)
        for page in self._pages:
            page.marks = [m for m in page.marks if m is not old]
        return n

    def _learned(self, element, look):
        """The element with its learned name, if somebody named an icon that looks like it and had the same text or none."""
        self._load()
        if look is None or not self._icons:
            return element
        size, likeness = max(element.w, element.h), _likeness(look, self._known)
        fitting = [i for i in np.flatnonzero(likeness > SURELY) if element.text in ("", self._icons[i]["was"]) and _same_size(self._icons[i]["size"], size)]
        return replace(element, text=self._icons[max(fitting, key=lambda i: likeness[i])]["name"]) if fitting else element

    def _load(self):
        """Reads the learned icons again if another session has added one."""
        try:
            stamp = (store.home() / ICONS).stat().st_mtime_ns
        except OSError:
            stamp = 0
        if stamp == self._stamp:
            return
        self._stamp, saved, icons, looks = stamp, store.load(ICONS), [], []
        if stamp and not isinstance(saved, list):
            return  # damaged or locked by another program: what is known so far still counts
        for icon in saved or ():
            try:
                looks.append(_unpack(icon["look"]))
                icons.append({"name": str(icon["name"]), "was": str(icon.get("was", "")), "size": float(icon["size"]), "look": icon["look"]})
            except (AttributeError, KeyError, TypeError, ValueError):
                del looks[len(icons):]  # damaged by hand: the others still count
        self._icons, self._known = icons, np.stack(looks) if looks else np.zeros((0, SIDE * SIDE), np.float32)


def _in_status_bar(element, screen):
    """Time, network and battery change all the time and are not worth a line."""
    return element.y < 44 and screen.height > WIDTH and len(element.text) < 9


def _contradict(old, new, scrolled, height):
    """Whether two headings show that the pages are different: two contacts, for example, have all the same buttons."""
    if not old or not new or _alike(_label(old), _label(new)):
        return False
    if not scrolled or max(old.y, new.y) < BAR:
        return True
    return BAR < old.y + scrolled < height and BAR < new.y - scrolled < height  # else one of them has scrolled out of sight or into sight


def _is_page(page, title, things, pairs, height):
    """Whether these things are on this page, and how far it was scrolled in between."""
    moves = [things[i].y - m.element.y for i, m in pairs.items()]
    moves = [m for m in moves if abs(m) > 6]
    scrolled = float(np.median(moves)) if moves else 0.0
    same_title = page.title and title and _alike(_label(page.title), _label(title))
    if sum(abs(m - scrolled) < 4 for m in moves) < (2 if same_title else 3):
        scrolled = 0.0
    if _contradict(page.title, title, scrolled, height):
        return False, 0
    if scrolled:
        return True, scrolled
    def counts(e):
        return e.kind not in GRAPHIC or few

    # The icons of a toolbar are the same for every mail, the texts are not. On a home screen there are only icons
    few = sum(e.kind not in GRAPHIC for e in things) < 3
    places = [i for i, e in enumerate(things) if counts(e)]
    before = sum(m.seen == page.seen and counts(m.element) for m in page.marks)
    return sum(i in pairs for i in places) >= max(.5 * min(len(places), before), 1), 0
