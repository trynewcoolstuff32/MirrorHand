# SPDX-License-Identifier: FSL-1.1-MIT
"""The cards in the app switcher: which apps they belong to, and which of them goes with a finger.

    row = names(screen)                 [Card("Safari", 178, 165, 150), Card("Notes", 378, 165, 350)]
    named(row, "notes")                 the one with this name, None if there is none or more than one
    front(row, before, screen)          the one that shows the page that was in front a moment ago
    page(row, card, screen)             what can be seen on it
    lifted(row, card, lines, 90)        whether the finger has taken this one along by so many units, and no other

A swipe on the wrong card closes an app that nobody wanted to close, so a name counts only as a whole.
"""

from dataclasses import replace
from typing import NamedTuple

from mirrorhand import find

STATUS, HIGH = 44, 0.35  # below the clock and above this part of the height stand the names
ROW = 14  # units; names of one row stand no further apart
EDGE = 36  # units; a name that begins closer to the left edge has lost its icon, and perhaps its first word: «Chess Clock» would be «Clock»
ICON = 55  # units from the left edge of a card to its name: the icon stands there
SHARE = 1 / 3  # of the words of a page have to be on its card. They are small there, and another card covers a part
FEW = 3  # words; a page with fewer says nothing


class Card(NamedTuple):
    name: str
    x: float  # middle of the name
    y: float
    left: float  # edge of the name


def names(screen):
    """From left to right. They are the topmost texts of the app switcher."""
    texts = [e for e in screen.elements if e.text and e.kind in ("text", "button") and STATUS < e.y < HIGH * screen.height]
    top = min((e.y for e in texts), default=0)
    return sorted((Card(e.text, e.x, e.y, e.box[0]) for e in texts if e.y - top <= ROW and e.box[0] >= EDGE), key=lambda card: card.x)


def named(row, name):
    found = [card for card in row if find.fold(card.name) == find.fold(name)]
    return found[0] if len(found) == 1 else None


def front(row, before, now):
    """iOS puts the app that was in front on the right. None unless its page can be seen on that card."""
    if not row:
        return None
    here, there = _words(before), _words(page(row, row[-1], now))
    return row[-1] if len(here) >= FEW and len(here & there) >= max(SHARE * len(here), 2) else None


def page(row, card, screen):
    """A card reaches to the one on its right, which covers it."""
    ends = min((other.left for other in row if other.left > card.left), default=float("inf"))
    return replace(screen, elements=tuple(e for e in screen.elements if e.y > card.y + ROW and card.left - ICON <= e.box[0] < ends - ICON))


def _words(screen):
    return {find.fold(word) for e in screen.elements if e.y > STATUS for word in e.text.split() if len(word) > 3}


def lifted(row, card, lines, by):
    """lines: as ocr.read() returns them, while the finger still holds the card. A name that is missing in its row says nothing: text
    recognition may have left it out. And the title of a page is often the name of its app, so the place counts too."""
    def went(one):
        return any(abs(line.y + line.h / 2 - one.y + by) <= 2 * ROW and abs(line.x - one.left) <= 2 * ROW and
                   find.fold(one.name) == find.fold(line.text) for line in lines)

    return went(card) and not any(went(other) for other in row if other != card)
