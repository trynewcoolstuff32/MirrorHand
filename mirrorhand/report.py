# SPDX-License-Identifier: FSL-1.1-MIT
"""What the journal is good for afterwards: a replay to look at, a draft for a bug report, comparisons and an overview of tokens and delays.

Everything becomes a file on this PC or a text for the caller. Nothing is sent.
"""

import base64
import contextlib
import hashlib
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from mirrorhand import __version__, journal
from mirrorhand.model import WIDTH, PhoneError, Screen
from mirrorhand.steps import quote

MARK = (255, 59, 48)
FINGER = (10, 132, 255)
NOISE = 36  # of 255; compression changes a colour by up to 30 at the edge of a letter
CELL = 4  # units
NEAR = 3  # units; two recognitions of the same text are that far apart
EDGE = 0.05, 0.975  # of the height; above are the clock and the battery, below is the home indicator
SLOWER = 1.5, 300  # a step counts as slower from this factor and this difference in ms on
PLACE = r"\d+,\d+|#\d+"  # the journal's name for something without a text
VALUE = r": .*|\d+"  # «Wi-Fi: Home», «Pay 6.20» and a place are the same thing with another value in the next run
QUIET = {"look", "read", "find", "help", "name", "status"}  # steps that do nothing on the iPhone
DELAYS = {"touch": "finger touched", "change": "first change", "still": "still"}

# What a step did, as a sentence. {what} and {more} are texts from the screen, {raw} is the first of them without quotation marks.
STEPS = {
    "en": {
        "open": "Open {what}", "home": "Go to the home screen", "back": "Go back", "apps": "Open the app switcher",
        "close": "Close {what}", "close ": "Close the app in front", "tap": "Tap {what}",
        "hold": "Hold {what}", "double": "Double tap {what}", "type": "Type {typed}", "paste": "Paste {typed}", "clear": "Empty the text field",
        "key": "Press {what}", "set on": "Turn on {what}", "set off": "Turn off {what}", "pick": "Turn the wheel to {what}",
        "scroll up": "Scroll up", "scroll down": "Scroll down",
        "scroll to": "Scroll to {what}", "flick up": "Flick up", "flick down": "Flick down", "flick left": "Flick left", "flick right": "Flick right",
        "pinch in": "Zoom out with two fingers", "pinch out": "Zoom in with two fingers", "swipe": "Swipe from {start} to {end}",
        "key keyboard": "Show or hide the keyboard on the screen",
        "rotate left": "Turn the app to the left", "rotate right": "Turn the app to the right", "rotate upright": "Turn the app upright",
        "drag": "Drag {what} to {more}", "expect": "Wait for {what}", "gone": "Wait until {what} is gone", "wait": "Wait {raw} s",
        "look": "Look at the screen", "read": "Read the screen",
        "read all": "Read the whole page", "read all back": "Read the whole page and scroll back",
        "find": "Find {what}", "name": "Name {what} {more}", "skill": "Run the skill {what}",
        "help": "Read the help", "status": "See what is connected", "connect": "Connect the iPhone",
        "pause": "Pause until the person goes on", "characters": "{} characters"},
    "de": {
        "open": "Öffne {what}", "home": "Geh zum Home-Bildschirm", "back": "Geh zurück", "apps": "Öffne den App-Umschalter",
        "close": "Schliesse {what}", "close ": "Schliesse die App, die vorne ist",
        "tap": "Tippe auf {what}", "hold": "Halte {what} gedrückt", "double": "Tippe zweimal auf {what}", "type": "Gib {typed} ein",
        "paste": "Füge {typed} ein", "clear": "Leere das Textfeld", "key": "Drücke {what}", "set on": "Schalte {what} ein",
        "set off": "Schalte {what} aus", "pick": "Dreh das Rad auf {what}",
        "scroll up": "Blättere nach oben", "scroll down": "Blättere nach unten", "scroll to": "Blättere bis {what}",
        "flick up": "Wische nach oben", "flick down": "Wische nach unten", "flick left": "Wische nach links", "flick right": "Wische nach rechts",
        "pinch in": "Verkleinere mit zwei Fingern", "pinch out": "Vergrössere mit zwei Fingern", "swipe": "Ziehe von {start} nach {end}",
        "key keyboard": "Blende die Bildschirmtastatur ein oder aus",
        "rotate left": "Drehe die App nach links", "rotate right": "Drehe die App nach rechts", "rotate upright": "Drehe die App ins Hochformat",
        "drag": "Ziehe {what} auf {more}", "expect": "Warte auf {what}", "gone": "Warte, bis {what} weg ist", "wait": "Warte {raw} s",
        "look": "Schau den Bildschirm an", "read": "Lies den Bildschirm",
        "read all": "Lies die ganze Seite", "read all back": "Lies die ganze Seite und geh zurück",
        "find": "Suche {what}", "name": "Nenne {what} {more}",
        "skill": "Starte den Skill {what}", "help": "Lies die Hilfe",
        "status": "Schau nach, was verbunden ist", "connect": "Verbinde das iPhone",
        "pause": "Mach Pause, bis der Mensch weiterschaltet", "characters": "{} Zeichen"},
}
# What is different between two screens.
CHANGES = {
    "en": {
        "new": "New: «{new}».", "gone": "Gone: «{old}».", "text": "{name}«{old}» is now «{new}».", "switch": "{name}now {new}.",
        "moved": "{count} texts, from «{name}» on, moved {way} by {by}.", "moved one": "«{name}» moved {way} by {by}.",
        "look": "Looks different: near «{name}».", "look all": "Looks different: almost everything.", "look alone": "Looks different: a part without texts.",
        "page": "Another page: {old} before, {new} now.", "page same": "Other content under {new}.", "page alone": "Another page.", "untitled": "untitled",
        "up": "up", "down": "down", "left": "left", "right": "right", "on": "on", "off": "off", "selected": "selected",
        "not": "not {}", "none": "No difference."},
    "de": {
        "new": "Neu: «{new}».", "gone": "Weg: «{old}».", "text": "{name}aus «{old}» wurde «{new}».", "switch": "{name}jetzt {new}.",
        "moved": "{count} Texte ab «{name}» sind um {by} nach {way} gerückt.", "moved one": "«{name}» ist um {by} nach {way} gerückt.",
        "look": "Sieht anders aus: bei «{name}».", "look all": "Sieht anders aus: fast alles.", "look alone": "Sieht anders aus: eine Stelle ohne Text.",
        "page": "Andere Seite: vorher {old}, jetzt {new}.", "page same": "Anderer Inhalt unter {new}.", "page alone": "Andere Seite.", "untitled": "ohne Titel",
        "up": "oben", "down": "unten", "left": "links", "right": "rechts", "on": "ein", "off": "aus", "selected": "gewählt",
        "not": "nicht {}", "none": "Kein Unterschied."},
}
# What is different between two runs, for one step and counted.
NOTES = {
    "en": {
        "fails": "Fails now: {}", "works": "Works again, before: {}", "slower": "Slower: {}", "missing": "Only in the earlier run",
        "added": "Only in the later run", "fails all": "new errors: {}", "works all": "fixed: {}", "slower all": "slower: {}", "missing all": "missing: {}",
        "added all": "added: {}", "looks all": "looks different: {}"},
    "de": {
        "fails": "Schlägt jetzt fehl: {}", "works": "Geht wieder, vorher: {}", "slower": "Langsamer: {}", "missing": "Nur im früheren Lauf",
        "added": "Nur im späteren Lauf", "fails all": "neue Fehler: {}", "works all": "behoben: {}", "slower all": "langsamer: {}",
        "missing all": "fehlend: {}", "added all": "dazugekommen: {}", "looks all": "sieht anders aus: {}"},
}
BUG = {
    "en": {
        "title": "Title", "publish": "Before you publish this:",
        "check": "look at the pictures and read the texts. They come from your iPhone and can show private things, the pictures also what was typed.",
        "contains": "This report contains:",
        "still": "{}: the screen at {}", "film": "{}: {} pictures of the steps from {} to {}", "texts": "texts that were read from the screen, set `like this`",
        "typed": "In the texts, what was typed is left out. Delete this paragraph at the end.", "happened": "What happened", "failed": "Step {} failed",
        "says": "The screen said:", "describe": "(please describe)", "drag": "(on GitHub, drag {} to this place)", "should": "What should have happened",
        "steps": "Steps to reproduce", "again": "The same steps for MirrorHand", "device": "Device", "last": "The last steps",
        "head": "Time | Who | Step | Result | Duration", "size": "Screen", "picture": "Picture", "time": "Time", "fails": "Fails: {}",
        "problem": "Problem on the page {}", "unknown": "Problem on the iPhone"},
    "de": {
        "title": "Titel", "publish": "Bevor du das veröffentlichst:",
        "check": "Schau die Bilder an und lies die Texte. Sie stammen von deinem iPhone und können Privates zeigen, die Bilder auch Getipptes.",
        "contains": "Dieser Bericht enthält:",
        "still": "{}: der Bildschirm um {}", "film": "{}: {} Bilder der Schritte von {} bis {}", "texts": "Texte vom Bildschirm, `so geschrieben`",
        "typed": "In den Texten ist Getipptes weggelassen. Lösche am Schluss diesen Absatz.", "happened": "Was passiert ist",
        "failed": "Schritt {} ist fehlgeschlagen",
        "says": "Auf dem Bildschirm stand:", "describe": "(bitte beschreiben)", "drag": "(auf GitHub {} an diese Stelle ziehen)",
        "should": "Was hätte passieren sollen", "steps": "Schritte zum Nachstellen", "again": "Dieselben Schritte für MirrorHand", "device": "Gerät",
        "last": "Die letzten Schritte", "head": "Zeit | Wer | Schritt | Ergebnis | Dauer", "size": "Bildschirm", "picture": "Bild", "time": "Zeit",
        "fails": "Schlägt fehl: {}", "problem": "Problem auf der Seite {}", "unknown": "Problem auf dem iPhone"},
}
# Words of error messages in the languages of the iPhones around here.
ERROR = re.compile(
    r"\b(errors?|failed|failure|cannot|can['’]t|couldn['’]t|unable to|not found|not responding|(un|not )available|invalid|denied|expired|timed out|crashed|"
    r"exception|something went wrong|no internet|try again|"
    r"\w*fehler|fehlgeschlagen|konnten? nicht|kann nicht|nicht (gefunden|verfügbar|möglich|erreichbar)|ungültige?s?|verweigert|abgelaufen|abgestürzt|"
    r"zeitüberschreitung|keine (internet)?verbindung|(erneut|noch einmal|nochmals?) versuchen|versuche? es|schiefgelaufen|"
    r"erreur|échec|échoué|impossible|introuvable|indisponible|réessaye[rz]|expiré|"
    r"errore|impossibile|non (riuscit|trovat|disponibil)\w+|riprova\w*|scadut\w|"
    r"no se (pudo|puede)|no disponible|inténtalo|caducad\w|HTTP [45]\d\d)\b", re.I)


@dataclass(frozen=True)
class Change:
    """One difference between two screens. Boxes are (left, top, right, bottom), None where there is nothing to see."""

    kind: str  # "new", "gone", "text", "switch", "moved", "look", "page"
    name: str = ""  # the text beside it
    old: str = ""
    new: str = ""
    before: tuple | None = None
    after: tuple | None = None
    count: int = 0  # of texts that moved together
    by: tuple = (0, 0)  # to the right and down

    def say(self, language="en"):
        words, (dx, dy), name, old, new = CHANGES[language], self.by, self.name, self.old, self.new
        detail = {"moved": " one" if self.count == 1 else "", "look": "" if name else " alone" if self.after or self.before else " all",
                  "page": "" if old != new else " same" if new else " alone"}.get(self.kind, "")
        way = ("up" if dy < 0 else "down") if abs(dy) >= abs(dx) else ("left" if dx < 0 else "right")
        if self.kind in ("text", "switch"):
            name = name and name + ": "
            if self.kind == "switch":  # also the active one of several tabs, which is "selected" and then nothing
                new = words.get(new, new) or words["not"].format(words.get(old, old))
        elif self.kind == "page":
            old, new = (f"«{title}»" if title else words["untitled"] for title in (old, new))
        return words[self.kind + detail].format(name=name, old=old, new=new, count=self.count, way=words[way], by=max(abs(dx), abs(dy)))


@dataclass(frozen=True)
class Comparison:
    before: Screen
    after: Screen
    changes: tuple[Change, ...]

    @property
    def text(self):
        return "\n".join(c.say() for c in self.changes) or CHANGES["en"]["none"]

    def picture(self):
        """Both pictures side by side, the differences in numbered boxes. None if a picture is missing."""
        if not (self.before.picture and self.after.picture):
            return None
        halves = [s.picture.convert("RGB").resize((WIDTH, round(s.height))) for s in (self.before, self.after)]
        out = Image.new("RGB", (2 * WIDTH + 20, max(h.height for h in halves)), (128, 128, 128))
        for half, side, x in zip(halves, ("before", "after"), (0, WIDTH + 20), strict=True):
            pen, font = ImageDraw.Draw(half), ImageFont.load_default(15)
            for n, box in ((n, getattr(c, side)) for n, c in enumerate(self.changes, 1)):
                if box:
                    left, top, right, bottom = box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4
                    pen.rounded_rectangle((left, top, right, bottom), 6, outline=MARK, width=2)
                    pen.rounded_rectangle((left, top - 18, left + 12 + 8 * len(str(n)), top), 4, MARK)
                    pen.text((left + 6, top - 9), str(n), (255, 255, 255), font, "lm")
            out.paste(half, (x, 0))
        return out


def compare(before, after):
    """What is different on a screen: for people and AI agents in words, for programs as boxes. Clock, battery and cursor do not count."""
    a, b = _ordered(before), _ordered(after)
    pairs, gone, new = _matched(a, b)
    alike = abs(before.height - after.height) < 1  # with another resolution of the video, the height differs by a fraction
    views = [_view(s.picture, round(before.height)) for s in (before, after)] if before.picture and after.picture and alike else None
    # Pixels that only the later one has, and only the earlier one. Both, because a thin black letter that turns grey is only seen from the second side.
    fresh, stale = (_differs(views[1], views[0]), _differs(*views)) if views else (None, None)
    if views and not (fresh | stale).any():
        return Comparison(before, after, ())
    *most, common = (sum(e.text != "" and e.kind != "icon" for e in side) for side in (a, b, [e for e, _ in pairs]))
    if max(most) > 4 and common < 0.3 * max(most):  # on real pages at least 0.8 if it is the same one, otherwise at most 0.1
        return Comparison(before, after, (Change("page", old=_title(a, before.height), new=_title(b, after.height)),))
    moved = _moves(pairs, fresh, views, alike)
    steps = [by for by, _ in moved if abs(by[0]) < WIDTH and abs(by[1]) < before.height - 1][:4]
    if views and not steps:
        fresh = stale = fresh | stale
    for dx, dy in steps if views else ():
        fresh, stale = fresh & _differs(views[1], views[0], dx, dy), stale & _differs(views[0], views[1], -dx, -dy)
    out = [Change("switch", f.text or _beside(f, b), e.state, f.state, e.box, f.box) for e, f in pairs
           if e.state != f.state and (_shows(fresh, f) or _shows(stale, e))]
    out += [Change("moved", found[0][0].text, before=_around(e for e, _ in found), after=_around(f for _, f in found), count=len(found), by=by)
            for by, found in moved]
    gone, new = [e for e in gone if _shows(stale, e)], [f for f in new if _shows(fresh, f)]
    for e in list(gone):
        f = next((f for f in new if any(_same_place(e, f, *by) for by in [(0, 0), *steps])), None)
        if f:
            gone.remove(e)
            new.remove(f)
            out.append(Change("text", _beside(f, b), e.text or e.kind, f.text or f.kind, e.box, f.box))
    out += [Change("gone", old=_said(row), before=_around(row)) for row in _rows(gone)]
    out += [Change("new", new=_said(row), after=_around(row)) for row in _rows(new)]
    if views:
        out = _looks(fresh, stale, out, steps, a, b)
    return Comparison(before, after, tuple(c for row in _rows(out, lambda c: c.after or c.before or (0, 0)) for c in row))


def _rows(things, place=lambda e: (e.x, e.y)):
    """From top to bottom, and each row from the left. place: gives x and y of a thing."""
    rows = []
    for thing in sorted(things, key=lambda t: place(t)[1]):
        if rows and place(thing)[1] - place(rows[-1][0])[1] < 8:
            rows[-1].append(thing)
        else:
            rows.append([thing])
    return [sorted(row, key=lambda t: place(t)[0]) for row in rows]


def _ordered(screen):
    """Everything below the status bar, in rows: two recognitions list the ends of a row in a different order."""
    return [e for row in _rows(e for e in screen.elements if e.y >= EDGE[0] * screen.height) for e in row]


def _matched(a, b):
    """The same things in both lists as pairs, and what is left of each list."""
    keys = [[e.text or e.kind for e in side] for side in (a, b)]
    blocks = SequenceMatcher(None, *keys, autojunk=False).get_matching_blocks()
    pairs = [(i + k, j + k) for i, j, n in blocks for k in range(n)]
    gone, new = sorted(set(range(len(a))) - {i for i, _ in pairs}), sorted(set(range(len(b))) - {j for _, j in pairs})
    for i in list(gone):  # sorted differently
        same = [j for j in new if keys[1][j] == keys[0][i]]
        if a[i].text and len(same) == 1:
            pairs.append((i, same[0]))
            gone.remove(i)
            new.remove(same[0])
    return [(a[i], b[j]) for i, j in sorted(pairs)], [a[i] for i in gone], [b[j] for j in new]


def _moves(pairs, still, views, comparable):
    """[((right, down), pairs)]: what moved together, the largest group first."""
    groups = {}
    for e, f in pairs if comparable else ():
        dx, dy = f.x - e.x, f.y - e.y
        key = next((k for k in groups if abs(k[0] - dx) <= NEAR and abs(k[1] - dy) <= NEAR), (dx, dy))
        groups.setdefault(key, []).append((e, f))
    out = []
    for found in groups.values():
        by = tuple(round(median(getattr(f, axis) - getattr(e, axis) for e, f in found)) for axis in "xy")
        seen = [(e, f) for e, f in found if e.text and _shows(still, f)]
        if max(map(abs, by)) <= NEAR or not seen:
            continue
        if views:  # the picture must agree: the recognition may also draw a frame differently around the same thing
            there = _differs(views[1], views[0], *by)
            if sum(int(there[_part(f.box)].sum()) - int(still[_part(f.box)].sum()) for _, f in seen) >= 0:
                continue
        out.append((by, seen))
    return sorted(out, key=lambda m: -len(m[1]))


def _view(picture, height):
    """The picture in units, one layer per colour, and the darkest and brightest value that still counts as the same.

    That is the value of one of the neighbours: moved letters fall on other pixels.
    """
    pixels = np.asarray(picture.convert("RGB").resize((WIDTH, height), Image.Resampling.BOX))
    pixels = np.ascontiguousarray(np.moveaxis(pixels, 2, 0))
    low = high = pixels
    for axis in (1, 2):
        low = np.minimum(low, np.minimum(np.roll(low, 1, axis), np.roll(low, -1, axis)))
        high = np.maximum(high, np.maximum(np.roll(high, 1, axis), np.roll(high, -1, axis)))
    return pixels, np.maximum(low, NOISE) - NOISE, np.minimum(high, 255 - NOISE) + NOISE


def _differs(a, b, dx=0, dy=0):
    """Where view a shows something that b does not show at the same place, moved by dx and dy."""
    (pixels, *_), (_, low, high) = a, b
    height, width = pixels.shape[1:]
    out = np.ones((height, width), bool)
    to = slice(max(0, dy), height + min(0, dy)), slice(max(0, dx), width + min(0, dx))
    of = slice(max(0, -dy), height - max(0, dy)), slice(max(0, -dx), width - max(0, dx))
    out[to] = ((pixels[:, *to] < low[:, *of]) | (pixels[:, *to] > high[:, *of])).any(0)
    out[: round(EDGE[0] * height)] = out[round(EDGE[1] * height):] = False
    return out


def _part(box, grow=0):
    left, top, right, bottom = box
    return slice(max(0, int(top - grow)), max(0, int(bottom + grow + 1))), slice(max(0, int(left - grow)), max(0, int(right + grow + 1)))


def _shows(mask, element):
    """Is there a visible difference? The text recognition sometimes reads the same pixels differently."""
    return mask is None or mask[_part(element.box, 1)].sum() >= 3


def _same_place(e, f, dx, dy):
    ends = [(p + dx, q) for p, q in ((e.box[0], f.box[0]), (e.x, f.x), (e.box[2], f.box[2]))]
    return bool(e.text) == bool(f.text) and abs(e.y + dy - f.y) < 10 and min(abs(p - q) for p, q in ends) < 12


def _around(elements):
    boxes = [e.box for e in elements]
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _said(elements):
    return ", ".join(e.text or e.kind for e in elements)


def _beside(element, elements):
    """The text on the left in the same row."""
    return next((e.text for e in elements if e.text and e is not element and abs(e.y - element.y) < 12 and e.x < element.x), "")


def _title(elements, height):
    """Of the page: in the middle of the top or, on many first pages, large on the left."""
    top = [e for e in elements if e.text and e.y < 0.2 * height and e.kind not in ("icon", "switch")]
    return max(top, key=lambda e: (abs(e.x - WIDTH / 2) < 40, e.h)).text if top else ""


def _looks(fresh, stale, changes, steps, a, b):
    """The changes so far, and the differences that no text explains: a picture, a colour, an icon."""
    for mask, side in ((fresh, "after"), (stale, "before")):
        for box in (getattr(c, side) for c in changes if c.kind != "moved"):
            if box:
                mask[_part(box, 6)] = False
    if fresh.mean() > 0.4:
        return [*changes, Change("look")]
    out = list(changes)
    for box in _regions(fresh):
        if not (_card(out, "new", box) or not steps and _card(out, "gone", box)):
            out.append(Change("look", _near(box, b), before=None if steps else box, after=box))
    there = [c.after for c in out if c.kind == "look"]
    for box in _regions(stale) if steps else ():
        if not (_card(out, "gone", box) or any(_touch(after, box, *by) for after in there for by in [(0, 0), *steps])):
            out.append(Change("look", _near(box, a), before=box))
    return out


def _card(changes, kind, box):
    """New texts on a new card, or a card that disappeared with its texts, are one change with the size of the card. False if there are none in this box."""
    side, words = ("after", "new") if kind == "new" else ("before", "old")
    on = [c for c in changes if c.kind == kind for e in [getattr(c, side)] if box[0] <= e[0] and box[1] <= e[1] and e[2] <= box[2] and e[3] <= box[3]]
    if on:
        changes[:] = [c for c in changes if c not in on] + [Change(kind, **{words: ", ".join(getattr(c, words) for c in on), side: box})]
    return bool(on)


def _touch(p, q, dx=0, dy=0):
    return p[0] < q[2] + dx + CELL and q[0] + dx - CELL < p[2] and p[1] < q[3] + dy + CELL and q[1] + dy - CELL < p[3]


def _regions(mask):
    """Boxes around changed pixels that lie together, without specks and what is as thin and upright as a text cursor or a scroll bar."""
    h, w = (n // CELL for n in mask.shape)
    cells = mask[: h * CELL, : w * CELL].reshape(h, CELL, w, CELL).sum((1, 3)) >= 3
    left, out = set(zip(*(v.tolist() for v in np.nonzero(cells)), strict=True)), []
    while left:
        todo, found = [left.pop()], []
        while todo:
            y, x = todo.pop()
            found.append((y, x))
            near = {(y + i, x + j) for i in range(-2, 3) for j in range(-6, 7)} & left  # words of a line are further apart than lines
            left -= near
            todo += near
        top, start = min(y for y, _ in found) * CELL, min(x for _, x in found) * CELL
        ys, xs = np.nonzero(mask[top: max(y for y, _ in found) * CELL + CELL, start: max(x for _, x in found) * CELL + CELL])
        box = int(start + xs.min()), int(top + ys.min()), int(start + xs.max() + 1), int(top + ys.max() + 1)
        if len(xs) >= 12 and not (box[2] - box[0] <= 6 and box[3] - box[1] >= 3 * (box[2] - box[0])):
            while other := next((o for o in out if _touch(o, box)), None):  # one inside the other, such as the parts of a symbol
                out.remove(other)
                box = min(box[0], other[0]), min(box[1], other[1]), max(box[2], other[2]), max(box[3], other[3])
            out.append(box)
    return sorted(out, key=lambda b: b[1])


def _near(box, elements):
    """The text a person would point to: inside, otherwise in the same row, otherwise the closest."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    texts = [e for e in elements if e.text]
    inside = [e for e in texts if box[0] <= e.x <= box[2] and box[1] <= e.y <= box[3]]
    row = [e for e in texts if box[1] - 6 <= e.y <= box[3] + 6]
    return min(inside or row or texts, key=lambda e: (e.x - x) ** 2 + (e.y - y) ** 2).text if texts else ""


@dataclass(frozen=True)
class Pair:
    """The same step in two runs. steps: its places in Session.steps, None in the run that does not have it."""

    steps: tuple[int | None, ...]
    notes: tuple[tuple[str, str], ...] = ()  # (kind, detail): "fails", "works", "slower", "missing", "added"
    changes: tuple[Change, ...] = ()  # on the screen afterwards

    def say(self, language="en"):
        return [NOTES[language][kind].format(detail) for kind, detail in self.notes] + [c.say(language) for c in self.changes]


@dataclass(frozen=True)
class Runs:
    before: journal.Session
    after: journal.Session
    pairs: tuple[Pair, ...]

    def summary(self, language="en"):
        """["new errors: 1", "looks different: 2"]"""
        kinds = [kind for p in self.pairs for kind, _ in p.notes] + ["looks" for p in self.pairs if p.changes]
        return [NOTES[language][f"{kind} all"].format(kinds.count(kind)) for kind in dict.fromkeys(kinds)] or [CHANGES[language]["none"]]

    @property
    def text(self):
        out, said = [f"{_called(self.before)} against {_called(self.after)}: {', '.join(self.summary())}"], {}
        for p in self.pairs:
            run, n = (self.before, p.steps[0]) if p.steps[1] is None else (self.after, p.steps[1])
            first = said.setdefault(p.changes, n + 1) if p.changes else n + 1
            lines = p.say() if first == n + 1 else [*replace(p, changes=()).say(), f"The same differences as in step {first}."]
            out += [f"{n + 1} {run.steps[n]['step']}: {line}" for line in lines]
        return "\n".join(out)


def compare_runs(before, after):
    """The same steps in two sessions, for example with two versions of an app: what fails now, takes longer or looks different afterwards."""
    keys = [[(s["name"], *(re.sub(VALUE, "", s.get(k, "")) for k in ("what", "more"))) for s in run.steps] for run in (before, after)]
    places = []
    for same, i, i2, j, j2 in SequenceMatcher(None, *keys, autojunk=False).get_opcodes():
        places += zip(range(i, i2), range(j, j2), strict=True) if same == "equal" else [(n, None) for n in range(i, i2)] + [(None, n) for n in range(j, j2)]

    def seen(i, j):
        """The numbers of what the two runs saw after a step."""
        return tuple(s.get("after", s.get("before")) for s in (before.steps[i], after.steps[j]))

    def differences(numbers):
        one, two = before.screen(numbers[0]), after.screen(numbers[1])
        return compare(one, two).changes if one and two else ()

    screens = list(dict.fromkeys(seen(i, j) for i, j in places if None not in (i, j)))
    with ThreadPoolExecutor(4) as pool:  # most of the 50 to 150 ms per comparison is spent in Pillow and numpy, which let other threads run
        changes = dict(zip(screens, pool.map(differences, screens), strict=True))
    pairs = []
    for i, j in places:
        if i is None or j is None:
            pairs.append(Pair((i, j), (("added" if i is None else "missing", ""),)))
        else:
            pairs.append(Pair((i, j), _notes(before.steps[i], after.steps[j]), changes[seen(i, j)]))
    return Runs(before, after, tuple(pairs))


def _notes(a, b):
    bad = [" ".join(s["error"]).strip() if "error" in s else "" for s in (a, b)]
    was, now = a.get("ms") or 0, b.get("ms") or 0
    if bool(bad[0]) != bool(bad[1]):
        return (("fails", bad[1]) if bad[1] else ("works", bad[0]),)
    if not any(bad) and now > was * SLOWER[0] and now - was > SLOWER[1]:
        return (("slower", f"{_span(was)} → {_span(now)}"),)
    return ()


def _span(ms):
    return "" if ms is None else f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def _clock(t, form="%H:%M:%S"):
    return time.strftime(form, time.localtime(t))


def _called(session):
    return f"{session.name} «{session.title}»" if session.title else session.name


def totals(session):
    """{"steps", "failed", "tokens", "seconds"} of a session, and the medians {"ms", "touch", "change", "still"} of its steps, None if nobody measured."""
    def middle(values):
        values = [v for v in values if v is not None]
        return median(values) if values else None

    first, last = session.steps[0], session.steps[-1]
    return {
        "steps": len(session.steps), "failed": sum("error" in s for s in session.steps), "tokens": sum(s.get("tokens", 0) for s in session.steps),
        "seconds": round(last["t"] - first["t"] + (first.get("ms") or 0) / 1000, 1), "ms": middle(s.get("ms") for s in session.steps),
        **{k: middle(s.get("delays", {}).get(k) for s in session.steps) for k in DELAYS}}


def overview(session):
    """Tokens and delays of a session as text: in total, per kind of step, and the steps that stand out."""
    total = totals(session)
    out = [f"{_called(session)}: {total['steps']} step{'s' * (total['steps'] != 1)} in {total['seconds']:g} s, {total['failed']} failed, "
           f"about {total['tokens']} tokens (estimated)"]
    delays = [f"{text} after {_span(total[k])}" for k, text in DELAYS.items() if total[k] is not None]
    if delays:
        out.append(f"Median: {', '.join(delays)}")
    out += ["", f"{'step':<10}{'count':>7}{'failed':>8}{'median':>10}{'tokens':>9}"]
    kinds = {}
    for s in session.steps:
        kinds.setdefault(s["name"], []).append(s)
    for name, steps in sorted(kinds.items(), key=lambda k: -len(k[1])):
        took = _span(median([s.get("ms") or 0 for s in steps]))
        out.append(f"{name:<10}{len(steps):>7}{sum('error' in s for s in steps):>8}{took:>10}{sum(s.get('tokens', 0) for s in steps):>9}")
    for text, key, show in (("Slowest", "ms", _span), ("Most tokens", "tokens", str)):
        top = sorted(enumerate(session.steps, 1), key=lambda s: -(s[1].get(key) or 0))[:3]
        out.append(f"{text}: " + ", ".join(f"{n} {s['step'][:60]} ({show(s.get(key) or 0)})" for n, s in top))
    return "\n".join(out)


def _say(step, language, mark="«{}»".format, clear=True):
    """A step as a sentence. mark: how texts from the iPhone are set. clear: typed text as it is, if the journal has it."""
    words, name, what, more = STEPS[language], step["name"], step.get("what", ""), step.get("more", "")
    form = words.get(f"{name} {more}") or words.get(f"{name} {what}") or words.get(name)  # «close » is a close without a name
    if not form:  # a step that a later version knows
        return mark(step["step"])
    typed = [mark(t) if clear and isinstance(t, str) else words["characters"].format(len(t) if isinstance(t, str) else t) for t in step.get("typed", [])]
    start, end = ([f"{x:g},{y:g}" for x, y in step.get("at", [])] + ["", ""])[:2]
    return form.format(what=what if re.fullmatch(PLACE, what) else mark(what), more=mark(more), raw=what, typed=", ".join(typed), start=start, end=end)


def _device(about):
    """Only what helps to understand a problem. The name of an iPhone is left out: it usually contains the name of its owner."""
    def size(value):
        return " × ".join(str(v) for v in value) if isinstance(value, list | tuple) else str(value)

    parts = {"iPhone": about.get("model"), "iOS": about.get("ios"), "points": about.get("points"), "pixels": about.get("pixels"), "App": about.get("app")}
    return {k: size(v)[:80] for k, v in parts.items() if v}


def replay(session, reference=None):
    """Write a session as one HTML page and return its path. With an earlier session as reference, the page shows both side by side.

    The page needs no network. It lies in the folder of the session and disappears with it: it shows everything the journal has, so it is for this PC.
    """
    runs = [reference, session] if reference else [session]
    found = compare_runs(reference, session) if reference else None
    pairs = found.pairs if found else [Pair((n,)) for n in range(len(session.steps))]
    data = {
        "runs": [_run(run) for run in runs], "summary": {k: found.summary(k) if found else [] for k in NOTES},
        "pairs": [{
            "steps": p.steps, "notes": [{"say": {k: NOTES[k][kind].format(detail) for k in NOTES}, "bad": kind == "fails"} for kind, detail in p.notes],
            "changes": [{"say": {k: c.say(k) for k in CHANGES}, "boxes": [c.before, c.after]} for c in p.changes]} for p in pairs]}
    page = Path(__file__).with_name("replay.html").read_text("utf-8")
    for tag in ("style", "script"):  # the browser runs exactly these two parts and nothing that a text from the iPhone could smuggle in
        part = re.search(rf"<{tag}>(.*?)</{tag}>", page, re.S)[1]
        page = page.replace(f"sha256-{tag.upper()}", "sha256-" + base64.b64encode(hashlib.sha256(part.encode()).digest()).decode())
    page = page.replace(">DATA<", ">" + json.dumps(data).replace("<", "\\u003c") + "<")
    return _write(session.folder / ("compared.html" if reference else "replay.html"), page.encode())


def _run(session):
    numbers = sorted({n for s in session.steps for n in (s.get("before"), s.get("after")) if n in session.screens})
    device = _device(session.about)
    with ThreadPoolExecutor(8) as pool:  # the virus scanner looks at each file when it is read for the first time, which takes about 13 ms
        pictures = list(pool.map(session.picture, numbers))
    return {
        "title": session.title, "started": session.started, "totals": totals(session),
        "device": [form.format(device[k]) for k, form in (("iPhone", "{}"), ("iOS", "iOS {}"), ("App", "{}")) if k in device],
        "steps": [{**s, "say": {k: _say(s, k) for k in STEPS}} for s in session.steps],
        "screens": {n: {"height": session.screens[n]["height"], "picture": picture and "data:image/webp;base64," + base64.b64encode(picture).decode()}
                    for n, picture in zip(numbers, pictures, strict=True)}}


def _write(path, content):
    try:
        path.write_bytes(content)
    except OSError as e:
        raise PhoneError("NOT_WRITTEN", f"{path.name}: {e}") from None
    return path


@dataclass(frozen=True)
class Report:
    folder: Path
    title: str
    text: str  # Markdown, the same as in report.md
    files: tuple[str, ...]  # the pictures beside it


def bug(title="", screen=None, session=None, video=False, language="en"):
    """Write a draft for a bug report on GitHub into a folder of its own: report.md, screen.png and, if wanted, steps.gif.

    screen: as it is now, otherwise the last one of the session. session: from journal.read, otherwise the newest; call Journal.flush before.
    Nothing is sent. Typed text is left out, and the first paragraph tells the person what to look at before publishing.
    """
    now, words = time.time(), BUG[language]
    if not session:
        with contextlib.suppress(PhoneError):
            session = journal.read()
        if session and screen and now - session.steps[-1]["t"] > journal.PAUSE:  # has nothing to do with what is on the screen now
            session = None
    steps, numbers = session.steps if session else [], {}
    for s in reversed(steps[-5:]):
        for n in (s.get("after"), s.get("before")):
            numbers.setdefault(n, s["t"])
    seen = [(t, session.screen(n)) for n, t in numbers.items() if n in session.screens]
    if screen:
        seen.insert(0, (screen.time or now, _without_typed(screen, steps, seen)))
    if not seen and not steps:
        raise PhoneError("NO_SESSION", "nothing has been recorded yet, and no screen was given")
    headline, message = next((found for _, s in seen for found in [_message(s)] if found), ("", []))
    path = _path(steps)
    failed = path[-1] if path and "error" in path[-1] else None
    name = seen and _title(_ordered(seen[0][1]), seen[0][1].height)
    title = title or headline or failed and words["fails"].format(_say(failed, language, clear=False)) or words["problem" if name else "unknown"].format(name)
    title = _plain(title)[:100]
    shot = next(((t, s.picture) for t, s in seen if s.picture), None)
    try:
        folder, pictures = journal.new_folder("reports", now), {}
        if shot:
            shot[1].convert("RGB").save(folder / "screen.png")
            pictures["screen.png"] = words["still"].format("`screen.png`", _clock(shot[0]))
        if video and (film := _film(session, path, folder / "steps.gif")):
            pictures["steps.gif"] = words["film"].format("`steps.gif`", *film)
        text = _draft(words, language, title, pictures, message, path, failed, _table(words, session, shot, now), steps[-15:])
        (folder / "report.md").write_text(text, "utf-8", newline="\n")
    except OSError as e:
        raise PhoneError("NOT_WRITTEN", str(e)) from None
    return Report(folder, title, text, tuple(pictures))


def _draft(words, language, title, pictures, message, path, failed, device, steps):
    def said(step):
        return _say(step, language, _code, clear=False)

    def folded(name, lines):
        return ["<details>", f"<summary>{name}</summary>", "", *lines, "", "</details>", ""]

    out = [f"**{words['title']}:** {_code(title)}", "", f"> **{words['publish']}** {words['check']} {words['contains']}", ">"]
    out += [f"> - {line}" for line in [*pictures.values(), words["texts"]]] + [">", f"> {words['typed']}", ""]
    out += [f"## {words['happened']}", ""]
    if failed:
        out += [f"{words['failed'].format(len(path))}: {said(failed)}. {' '.join(_code(v) for v in failed['error'] if v)}", ""]
    if message:
        out += [words["says"], "", *_block(message), ""]
    if not failed and not message:
        out += [words["describe"], ""]
    out += [line for name in pictures for line in (words["drag"].format(f"`{name}`"), "")]
    out += [f"## {words['should']}", "", words["describe"], ""]
    if path:
        out += [f"## {words['steps']}", "", *(f"{n}. {said(s)}" for n, s in enumerate(path, 1)), "", *folded(words["again"], _block(map(_act, path)))]
    out += [f"## {words['device']}", "", "| | |", "| --- | --- |", *(f"| {k} | {_code(v, True)} |" for k, v in device.items()), ""]
    if steps:
        rows = [(_clock(s["t"]), s.get("who") or " ", s["step"], " ".join(s.get("error", ["ok"])), _span(s.get("ms"))) for s in steps]
        rows = [f"| {' | '.join(_code(v, True) for v in row)} |" for row in rows]
        out += folded(words["last"], [f"| {words['head']} |", "| --- | --- | --- | --- | ---: |", *rows])
    return "\n".join(out)


def _table(words, session, shot, now):
    device = _device(session.about) if session else {}
    out = {k: device[k] for k in ("iPhone", "iOS", "App") if k in device}
    if size := ", ".join(f"{device[k]} {k}" for k in ("points", "pixels") if k in device):
        out[words["size"]] = size
    if shot:
        out[words["picture"]] = " × ".join(map(str, shot[1].size))
    return {**out, "MirrorHand": __version__, words["time"]: _clock(now, "%Y-%m-%d %H:%M %z")}


def _path(steps):
    """The steps that lead to the last one: from where an app was opened, without looking around and without attempts that failed."""
    steps = [s for s in steps if s["name"] not in QUIET]
    while len(steps) > 1 and steps[-1]["name"] == "home":  # tidying up afterwards
        steps.pop()
    start = max((n for n, s in enumerate(steps) if s["name"] in ("open", "home") and "error" not in s), default=0)
    return [s for s in steps[start:] if "error" not in s or s is steps[-1]][-30:]


def _act(step):
    """The step as it can be repeated: a number from look is only valid until the next one."""
    m = re.fullmatch(r"(tap|hold|double|set) \d{1,3}(?! \d)( .*)?", step["step"])
    if not m or "at" not in step:
        return step["step"]
    x, y = step["at"][0]
    return f"{m[1]} {f'{x:g} {y:g}' if re.fullmatch(PLACE, step['what']) else quote(step['what'])}{m[2] or ''}"


def _without_typed(screen, steps, seen):
    """The screen as the journal would have it. What was typed is known from the last recorded screen, or from the steps if the human allows it."""
    hide = journal.hider([t for s in steps for t in s.get("typed", []) if isinstance(t, str)])
    hidden = [e for e in seen[0][1].elements if e.text.endswith("characters)")] if seen else []
    found = [next((h.text for h in hidden if abs(h.x - e.x) < 9 and abs(h.y - e.y) < 9), hide(e.text)) for e in screen.elements]
    return replace(screen, elements=tuple(replace(e, text=text) for e, text in zip(screen.elements, found, strict=True)))


def _message(screen):
    """The first line that sounds like an error message, and all lines of it: what stands close above and below. None if nothing sounds like one."""
    lines = [e for e in _ordered(screen) if e.text]
    block = [e for e in lines if ERROR.search(e.text)][:1]
    if not block:
        return None
    while more := [e for e in lines if e not in block and any(  # 30: a higher text is a paragraph
            abs(e.y - b.y) - (e.h + b.h) / 2 < 0.8 * min(30, max(e.h, b.h)) and e.box[0] < b.box[2] and b.box[0] < e.box[2] for b in block)]:
        block += more
    return block[0].text, [e.text for e in sorted(block, key=lambda e: e.y)][:12]


def _film(session, steps, path):
    """The steps as an animated picture with the finger in it. Returns how many pictures it has, and the times of the first and the last."""
    steps = [s for s in steps if s.get("before", s.get("after")) in session.screens][-12:] if session else []
    shots = [(s.get("before", s.get("after")), s.get("at", [])) for s in steps]
    shots += [(steps[-1]["after"], [])] if steps and steps[-1].get("after") in session.screens else []
    frames = []
    for number, points in shots:
        screen = session.screen(number)
        if screen.picture:
            frame = screen.picture.resize((360, round(360 * screen.height / WIDTH)))
            pen = ImageDraw.Draw(frame, "RGBA")
            for x, y in points:
                pen.ellipse([v * 360 / WIDTH for v in (x - 24, y - 24, x + 24, y + 24)], (*FINGER, 130), (255, 255, 255), 2)
            frames.append(frame)
    if not frames:
        return None
    height = max(f.height for f in frames)
    frames = [ImageOps.pad(f, (360, height)) if f.height != height else f for f in frames]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[1200] * (len(frames) - 1) + [2500], loop=0)
    return len(frames), _clock(steps[0]["t"]), _clock(steps[-1]["t"])


def _plain(text):
    """On one line, without characters that are invisible or turn the direction of writing."""
    return " ".join("".join(c for c in str(text) if c.isspace() or unicodedata.category(c)[0] != "C").split())


def _code(text, table=False):
    """Text from the iPhone in Markdown: as code, where nothing is a link, a mention of somebody or HTML."""
    text = _plain(text)[:300] or " "  # some errors list everything on the screen
    fence = "`" * (1 + max(map(len, re.findall("`+", text)), default=0))
    pad = " " if "`" in (text[0], text[-1]) else ""
    return f"{fence}{pad}{text.replace('|', '¦') if table else text}{pad}{fence}"


def _block(lines):
    lines = [_plain(line) for line in lines]
    fence = "`" * max(3, 1 + max((len(run) for line in lines for run in re.findall("`+", line)), default=0))
    return [f"{fence}text", *lines, fence]
