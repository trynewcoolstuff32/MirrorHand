# SPDX-License-Identifier: FSL-1.1-MIT
"""Finds on the screen what a step means: a number from the last look, a point or visible text.

Rather nothing than the wrong thing: «Connect» is not «Disconnect» and «Sign in» is not «Sign up». Only what text
recognition itself mixes up counts as the same.
"""

import re
import unicodedata
from bisect import bisect_left
from difflib import SequenceMatcher
from typing import NamedTuple

from mirrorhand.model import Element, PhoneError

SAME, ALIKE, WORDS, MISREAD = 4, 3, 2, 1  # how well a text fits; a share below 1 on top ranks texts within WORDS
_CONFUSED, _LETTERS = str.maketrans("01i|", "olll"), str.maketrans("i|", "ll")
_SHAPES = str.maketrans("5829", "sbzg")
_SMALL = set(".,:;'\"`´’‘‚“”„«»-–—_~^°·•")  # signs that text recognition often leaves out or changes
THIN = set("ltfjr")  # after fold(), so this includes i and 1; text recognition loses or adds one now and then
PER_THIN = 8  # characters for each lost or added letter
TAIL, SHORTEST = 24, 4  # signs at the end of a typed text that are compared, and how many there must be


class Spot(NamedTuple):
    """Where to touch, and why there."""

    x: float
    y: float
    element: Element | None = None
    score: float = SAME


def plain(text):
    return " ".join(text.casefold().split())


def fold(text, confused=_CONFUSED):
    """Equal for texts that text recognition mixes up: Über and Uber, v8.3.0 and v8.3.o, 87 % and 87 0/0."""
    text = unicodedata.normalize("NFKD", plain(text)).replace("0/0", "%")
    text = "".join(c for c in text if not unicodedata.combining(c)).translate(confused)
    return " ".join(re.sub(r"[^\w%+&@#€$£]", " ", text).split())


def _shapes(text):
    return text.replace(" ", "").replace("rn", "m").replace("vv", "w").translate(_SHAPES)


def _digits(words):
    return [c for word in words for c in word if c.isdecimal()]


def _misread(want, see, thin):
    """The same shapes, such as rn and m. thin: apart from a few thin letters."""
    a, b = _shapes(want), _shapes(see)
    changes = [op for op in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != "equal"]
    odd = "".join(a[i:j] + b[k:m] for _, i, j, k, m in changes)
    return len(odd) <= thin * len(a) // PER_THIN and set(odd) <= THIN and all(op[0] != "replace" for op in changes)


def likeness(wanted, seen):
    """SAME, ALIKE for text recognition, WORDS of a longer text, MISREAD or 0."""
    if not plain(wanted) or not plain(seen):
        return 0
    if plain(wanted) == plain(seen):
        return SAME
    want, see = fold(wanted), fold(seen)
    if not want or not see:  # signs such as «+» or «…» are all there is
        return 0
    if want.replace(" ", "") == see.replace(" ", ""):
        return ALIKE
    cut = re.sub(r"(…|\.\.\.?)$", "", plain(seen))  # a label that did not fit on the screen
    if f" {want} " in f" {see} " or (cut != plain(seen) and len(cut) >= PER_THIN and want.startswith(fold(cut))):
        return WORDS
    n, words = len(want.split()), see.split()
    mine, there = (fold(text, _LETTERS).split() for text in (wanted, seen))  # a 1 looks like a thin letter, but «Room 3» is not «Room 31»
    return MISREAD if any(
        _misread(want, " ".join(words[i: i + n]), _digits(mine) == _digits(there[i: i + n])) for i in range(max(1, len(words) - n + 1))) else 0


def _words(wanted, element, screen):
    """The middle of the words in a paragraph that say it: «Terms» in «By continuing you accept the Terms»."""
    left, top, right, bottom = element.box
    best = None
    for line in screen.lines:
        x, y = line.x + line.w / 2, line.y + line.h / 2
        if not (left - 4 <= x <= right + 4 and top - 4 <= y <= bottom + 4):
            continue
        words = line.words
        for i in range(len(words)):
            for j in range(i, len(words)):
                if likeness(wanted, " ".join(w.text for w in words[i: j + 1])):
                    if best is None or j - i < best[0]:
                        best = j - i, (words[i].x + words[j].x + words[j].w) / 2, y
                    break
    return best[1:] if best else (element.x, element.y)


def spots(text, screen, kind=""):
    """Everything on the screen that says text, best first, equal ones from top to bottom."""
    out = []
    for e in screen.elements:
        if not e.text or (kind and e.kind != kind):
            continue
        name = e.text.partition(": ")[0]  # of a row such as «Wi-Fi: Home»
        score = max(likeness(text, e.text), likeness(text, name))
        if not score:
            continue
        x, y = e.x, e.y
        if score < ALIKE:
            if e.kind == "text":
                x, y = _words(text, e, screen)
            if score == WORDS:  # of several longer texts, the one that says little else
                score += 0.9 * min(1, len(fold(text)) / len(fold(e.text)))
        out.append(Spot(x, y, e, score))
    return sorted(out, key=lambda s: (-s.score, s.element.kind == "text", s.y, s.x))


def _signs(text):
    """All that can be seen of a text but spaces and the smallest signs, those that look alike as one."""
    text = unicodedata.normalize("NFKD", text.casefold()).replace("0/0", "%").translate(_CONFUSED)
    return _shapes("".join(c for c in text if not unicodedata.combining(c) and c not in _SMALL and not c.isspace()))


def typed(text, screen):
    """(share of the signs at the end of this text that are missing, too many or others on the screen, element in which it ends there).
    0 if all is well, about 0.7 if there is nothing like it, for example dots instead of a password."""
    want, see, ends = _signs(text)[-TAIL:], "", []
    for e in screen.elements:  # a long text goes on in the next line
        see += _signs(e.text)
        ends.append(len(see))
    if len(want) < SHORTEST or not see:
        return 0.0, None
    odd = [0] * (len(see) + 1)  # signs to change so that the text up to here ends at each place of what is there; it may begin anywhere
    for i, a in enumerate(want, 1):
        before, odd = odd, [i]
        for j, b in enumerate(see):
            odd.append(min(before[j] + (a != b), before[j + 1] + 1, odd[j] + 1))
    least = min(odd)
    return least / len(want), screen.elements[bisect_left(ends, max(odd.index(least), 1))]


def similar(text, screen, limit=3):
    """What is there instead, for the error message."""
    def share(seen):
        return SequenceMatcher(None, fold(text), fold(seen)).ratio()

    return sorted({t for t in screen.texts() if len(t) < 60 and share(t) > 0.5}, key=lambda t: (-share(t), t))[:limit]


def find(target, screen, kind=""):
    """The Spot that target means, None if it is not there. Raises AMBIGUOUS if several fit equally well."""
    if target.at:
        return Spot(*target.at)
    if target.n:
        return next((Spot(e.x, e.y, e) for e in screen.elements if e.n == target.n), None)
    found = spots(target.text, screen, kind)
    if not found:
        return None
    first = found[0]
    if target.nth:
        same = sorted((s for s in found if int(s.score) == int(first.score)), key=lambda s: (s.y, s.x))
        return same[target.nth - 1] if target.nth <= len(same) else None
    # A button with this name is meant before the heading above it.
    rivals = [s for s in found if first.score - s.score < 0.1 and (s.element.kind == "text") == (first.element.kind == "text")]
    if len(rivals) > 1:
        names = "; ".join(f"{s.element.n or ''} «{s.element.text[:40]}» at {s.x:.0f} {s.y:.0f}".strip() for s in rivals[:6])
        raise PhoneError("AMBIGUOUS", f"«{target.text}» is there {len(rivals)} times: {names}. Use the number, or nth=1 for the first from the top")
    return first
