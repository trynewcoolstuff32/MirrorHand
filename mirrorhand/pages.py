# SPDX-License-Identifier: FSL-1.1-MIT
"""Puts a page together again that was read screen by screen while it rolled.

    page = Page(screen, lines)          what stands there first
    page.add(screen, lines, 541.0)      after it was rolled by so many units: "", END or CHANGED
    page.texts()                        every text once, from top to bottom

Two screens in a row have a part in common. In the middle of it, where no bar covers anything, the page is cut between two
lines: above the cut the first screen counts, below it the second one. So a line that was read in two ways does not come twice,
and a bar that stays in its place comes once.
"""

from collections import Counter
from difflib import SequenceMatcher
from typing import NamedTuple

from mirrorhand import find

END, CHANGED = "this is the end of the page", "stopped, because the page has changed meanwhile"
SAME = 4  # units; what has moved no further is in its place
BARS = 0.14  # of the height at the top and at the bottom, where bars may cover the page or stay while it moves
LOST = 1 / 3  # of the lines that have to be there again: if more are gone, it is another page, or it has changed while it was being read
FEW = 2  # lines; fewer say nothing about what has happened, for example between two photos
SURE = 3  # words in a row that show where two readings of one paragraph overlap
STATUS, TABS = 44, 97  # units: down to here stands the time, and within so many above the lower edge the names of the tabs


class Item(NamedTuple):
    top: float  # from the first screen on, however far the page has rolled
    bottom: float
    text: str
    symbol: bool = False


def shift(before, now, height):
    """How far the page has moved up between these two lists of ocr.Line. None if nothing of it is there again.

    A bar stays in its place although the page moves, so only lines in the middle count as a page that has not moved."""
    known = {}
    for line in now:
        known.setdefault(find.fold(line.text), []).append(line)
    pairs = [(old, new) for old in before for new in known.get(find.fold(old.text), ()) if len(old.text) > 1 and abs(old.x - new.x) < 2 * SAME]
    ways = [old.y - new.y for old, new in pairs if abs(old.y - new.y) >= SAME]
    rests = sum(abs(old.y - new.y) < SAME and BARS * height < old.y < (1 - BARS) * height for old, new in pairs)
    votes = Counter({way: sum(abs(way - other) < SAME for other in ways) for way in ways})
    way, most = votes.most_common(1)[0] if votes else (0.0, 0)
    once = Counter(find.fold(line.text) for line in before)
    if rests >= most and not (0 < rests == most and any(abs(old.y - new.y - way) < SAME and once[find.fold(old.text)] == 1 for old, new in pairs)):
        return 0.0 if rests else None  # one against one is no rest: a title that stays, and a single line that has moved
    near = [other for other in ways if abs(way - other) < SAME]
    return sum(near) / len(near)


def stitch(above, below):
    """Two readings of one paragraph whose middle stands in both."""
    a, b = above.split(), below.split()
    same = SequenceMatcher(None, [find.fold(w) for w in a], [find.fold(w) for w in b], autojunk=False).find_longest_match()
    if same.size < min(SURE, len(a), len(b)):
        return f"{above} … {below}"
    return " ".join(a[: same.a + same.size] + b[same.b + same.size:])


class Page:
    def __init__(self, screen, lines):
        self.height, self.way, self.lines = screen.height, 0.0, lines
        self.items = self._items(screen)

    def __len__(self):
        """In characters."""
        return sum(len(text) + 1 for text in self.texts())

    def _items(self, screen):
        return [Item(e.box[1] + self.way, e.box[3] + self.way, e.text, e.kind == "icon") for e in screen.elements
                if e.text and not (e.y < STATUS and len(e.text) < 9)]

    def texts(self):
        """Without the names of symbols: an arrow behind each row says nothing."""
        return [item.text for item in self.items if not item.symbol]

    def ends(self):
        """The first and the last text of the page itself, if it has any, and not the arrow back or the name of a tab: these stand side by side."""
        own = [i for i in self.items if not i.symbol]
        low = self.way + self.height - TABS
        last = [i for i in own if i.top < low or sum(abs(i.top - other.top) < 2 * SAME for other in own) == 1]
        return own and (own[0].text, (last or own)[-1].text)

    def add(self, screen, lines, units):
        """The next screen, after the finger has moved the page up by so many units. "" if it goes on."""
        moved = shift(self.lines, lines, self.height)
        shared = [line for line in self.lines if units + BARS * self.height < line.y < (1 - BARS) * self.height]
        if moved is None and len(shared) < FEW:
            moved = units
        if moved is None or moved <= -SAME:
            return CHANGED
        if moved < SAME:
            return END
        if self._is_another(lines, moved):
            return CHANGED
        self.way, self.lines = self.way + moved, lines
        self._join(self._items(screen), self.way - moved + (1 - BARS) * self.height)
        return ""

    def _is_another(self, lines, moved):
        """Whether too much of what both screens show is not there again."""
        shared = [line for line in self.lines if moved + BARS * self.height < line.y < (1 - BARS) * self.height]
        lost = [old for old in shared if not any(abs(old.y - moved - new.y) < 2 * SAME and find.likeness(old.text, new.text) for new in lines)]
        return len(lost) >= FEW and len(lost) > LOST * len(shared)

    def _join(self, items, high):
        """Cut as near to the middle of what both screens show as no text is cut through. high: down to there the screen before was not covered."""
        both, middle = [*self.items, *items], (self.way + BARS * self.height + high) / 2
        reach = range(int(abs(high - middle)) + 1)
        clean = (at for far in reach for at in (middle - far, middle + far) if not any(item.top < at < item.bottom for item in both))
        cut = next(clean, None)
        if cut is not None:
            self.items = [i for i in self.items if i.bottom <= cut] + [i for i in items if i.top >= cut]
            return
        torn = [i for i in both if i.top < middle < i.bottom]  # a paragraph as high as all that both show
        top, bottom = min(i.top for i in torn), max(i.bottom for i in torn)
        above, below = (" ".join(i.text for i in some if i.bottom > top and i.top < bottom) for some in (self.items, items))
        self.items = [*(i for i in self.items if i.bottom <= top), Item(top, bottom, stitch(above, below) if above and below else above or below),
                      *(i for i in items if i.top >= bottom)]
