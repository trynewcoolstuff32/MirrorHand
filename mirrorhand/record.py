# SPDX-License-Identifier: FSL-1.1-MIT
"""Teach by doing: what a person does on the mirrored iPhone becomes a skill.

    recorder = Recorder(keymap.LAYOUTS["ch"], keymap.NAMED)
    recorder.input(event, screen)  # every «input» event of the control port, with the screen at that moment
    report = skills.run(recorder.finish(screen, "Wi-Fi off"), phone, risky=...)  # once more, without the person
    if report.proven:
        skills.save(report.proven)

A touch becomes a step with the text under the finger: a text survives the next update, a point does not. What led
nowhere is left out. What may be a password is never written down: the skill asks for it when it runs.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import math
import re
import textwrap
import unicodedata
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

import numpy as np
from PIL import Image

from mirrorhand import skills
from mirrorhand.model import WIDTH, Element, PhoneError, Screen
from mirrorhand.skills import STATUS, TOP, clean, written
from mirrorhand.steps import parse

SCALE = 10_000  # touch coordinates of the control port, in both directions
SILENT = 1.0  # s without a word after which the control port lifts a finger
STILL = 12  # units; so far a finger wanders during a tap
LONG = 0.5  # s; from here on iOS takes a tap for a long press
FAST = 400  # units/s at which a finger leaves the screen when it throws a page
GLIDE = 0.5  # s that a list needs to come to rest: it glides on for half of what the finger did in the last second
PAGE = 0.6  # of the height is one step of «scroll», as in mirrorhand.phone
ZOOM = 1.2  # so many times further apart, or closer together, two fingers zoom
DOUBLE = 0.4  # s between the two taps of a double tap
SLIP = 4.0  # s in which someone turns back who has tapped the wrong thing
ROW = 30  # units; half the height of a row in a list
AROUND = 14  # units; an icon can be touched beside its drawing too: iOS gives it at least 44 pt
WIDE = 300  # units; a button of this width is a row of a list
TILE = 55  # units; the icon of an app is larger, a symbol in a bar is smaller
COLUMNS = 75, 192, 308, 425  # centres of the apps on the home screen: 27 pt from the edge, 60 pt wide, the rest between them
LABEL = 47  # units from the centre of an app to that of its name
PIECE = skills.MAX_LINE // 2 - 20  # letters per line of the file; with a backslash in front of each of them it is still short enough
MOST = 400  # acts in one recording: each keeps a picture of 0.5 MB, and someone can forget to stop. A skill has at most 200 steps
EFFECT = 0.002  # share of the picture that changes at least if something happened
SPOT = 16  # units; another number or a new check mark changes a tenth of a square of this size. So does a blinking cursor, but that does no harm
UNSAVED = "typed here, but not saved"  # says of an input of a recorded skill that it may be a password
ACCENTS = {"^": "\u0302", "`": "\u0300", "~": "\u0303", "¨": "\u0308"}
MODIFIERS = {1: "ctrl", 2: "shift", 4: "alt", 8: "cmd"}
BROKEN = AttributeError, LookupError, TypeError, ValueError  # what an event raises that is no proper command
BLIND = "only a place, there is nothing to recognise it by"


@dataclass
class _Act:
    """One thing the person did."""

    kind: str  # tap, double, hold, drag, back, home, apps, open, scroll, flick, swipe, pinch, type, clear, key, note
    t: float
    end: float
    before: Screen
    path: tuple = ()  # (time, x, y) of the finger
    text: str = ""  # typed characters, names of keys, an app, a direction, or a remark for the reader
    far: float = 0.0  # steps of «scroll» that a page moved, downwards counted positive
    after: Screen | None = None  # when the next thing began
    later: Screen | None = None  # and the one after that
    page: Screen | None = None  # when the questions of iOS that came up after it were answered
    typed: str = ""  # what was typed right after it

    @property
    def spot(self):
        return self.path[0][1:]


@dataclass
class _Row:
    """One line of the skill to be."""

    step: str
    act: _Act | None = None
    said: list = field(default_factory=list)  # its remarks
    label: str = ""  # the text it aims at


@dataclass
class _Finger:
    before: Screen  # when it came down
    alone: bool  # was it the first one?
    path: list = field(default_factory=list)  # (time, x, y)


def _slim(screen):
    """The same with a small grey picture: a recording may have hundreds of them, and they only have to be compared."""
    p = screen.picture
    return replace(screen, picture=p and p.convert("L").resize((WIDTH, round(p.height * WIDTH / p.width)), Image.Resampling.BOX))


def _gesture(path, height, first, last):
    """What a finger did: the kind of gesture, its direction, and how many steps of «scroll» a page moved.

    first, last: False if another finger lay there when it came or left. It has taken over then, or the other one has: the page never came loose.
    """
    (t0, x0, y0), (t1, x1, y1) = path[0], path[-1]
    left = next((t for t, x, y in path if math.hypot(x - x0, y - y0) > STILL), None)
    if left is None:
        return ("hold" if t1 - t0 >= LONG else "tap"), "", 0.0
    dx, dy = x1 - x0, y1 - y0
    t2, x2, y2 = next(p for p in path if t1 - p[0] <= 0.08)  # only the end counts: the finger may have stopped before it was lifted
    vx, vy = (last * (b - a) / max(t1 - t2, 0.016) for a, b in ((x2, x1), (y2, y1)))
    fast = math.hypot(vx, vy) > FAST
    if y0 > height - 25 and dy < -100:
        return ("home" if fast else "apps"), "", 0.0
    if x0 < 20 and dx > 80 and dx > abs(dy):
        return "back", "", 0.0
    if left - t0 >= LONG:
        return "drag", "", 0.0
    if abs(dy) > 1.5 * abs(dx):  # down from the top closes a window or opens the messages, anywhere else it moves a page
        return ("swipe", "", 0.0) if first and y0 < TOP and dy > 0 else ("scroll", "", -(dy + GLIDE * vy) / height / PAGE)
    return ("flick" if fast else "swipe"), "right" if dx > 0 else "left", 0.0


def _place(x, y, screen):
    """A place of the control port in units."""
    if not math.isfinite(x + y):
        raise ValueError
    return tuple(min(max(v, 0), SCALE) * full / SCALE for v, full in ((x, WIDTH), (y, screen.height)))


def _way(event, t, screen):
    """(time, x, y) of the finger in a gesture that a program sends as a whole."""
    match event["cmd"]:
        case "touch":
            spot = _place(event["x"], event["y"], screen)
            return [(t, *spot), (t + event.get("hold", 0), *spot)]
        case "swipe":
            (x1, y1), (x2, y2) = (_place(event[f"x{i}"], event[f"y{i}"], screen) for i in (1, 2))
            s = event.get("ms", 300) / 1000
            return [(t + s * i / 20, x1 + (x2 - x1) * i / 20, y1 + (y2 - y1) * i / 20) for i in range(21)]
        case _:
            points = [(t + i * event.get("pause", 0.012), *_place(*p, screen)) for i, p in enumerate(event["points"])]
            return [*points, (points[-1][0] + event.get("rest", 0), *points[-1][1:])]


class Recorder:
    def __init__(self, layout, names):
        """layout: characters and dead keys as in keymap.LAYOUTS; names: codes of the named keys as in keymap.NAMED."""
        table, dead = layout
        self.chars = {key: char for char, key in table.items() if char.isprintable()}
        self.pairs = {tuple(map(tuple, keys)): char for char, keys in dead.items()}
        self.names = {code: name for name, code in reversed(names.items())}
        self.acts = []
        self.fingers, self.pair = {}, []  # what lies on the glass; the places of two that lie there together
        self.begun, self.zoomed = 0, False  # so many acts there were when the first one came down; nothing more is to come from these two
        self.held, self.accent, self.caps = {}, None, False
        self.seen = None, None  # the last screen as it came and as it was kept

    # ---------- Listen ----------

    def input(self, event, before):
        """One «input» event of the control port. before: the screen at that moment, which need not hold still, or a function that reads it.
        The function is only called if something new begins with this event: reading takes longer than the next letter."""
        def seen():
            try:
                screen = before() if callable(before) else before
            except BROKEN as e:  # that is not the fault of the event
                raise RuntimeError("the screen of this moment cannot be read") from e
            if screen is not self.seen[0]:
                self.seen = screen, _slim(screen)
            return self.seen[1]

        with contextlib.suppress(*BROKEN):  # no proper command: the control port has refused it too
            t = float(event["t"])
            match event.get("cmd") if math.isfinite(t) else None:
                case "finger":
                    self._finger(event, t, seen)
                case "touch" | "swipe" | "path":
                    self._whole(event, t, seen())
                case "pinch":
                    spot = _place(event["x"], event["y"], seen())
                    self._add("pinch", t, seen, [(t, *spot)], "out" if event.get("out", True) is True else "in")
                case "keys":
                    self._keys(event, t, seen)
                case "type":
                    for part in re.split(r"([\n\t])", skills.plain(event["text"])):
                        if part in ("\n", "\t"):
                            self._key("enter" if part == "\n" else "tab", t, seen)
                        else:
                            self._type(part, t, seen)
                case "key":
                    for combo in skills.plain(event["combo"]).split():
                        for _ in range(int(min(event.get("repeat", 1), 50))):
                            self._key(combo, t, seen)
                case "consumer":
                    self._button(event["usage"], t, seen)

    def _add(self, kind, t, before, path=(), text="", far=0.0):
        """Something new begins. before: the screen, or the function that reads it."""
        if len(self.acts) == MOST:
            kind, path, text = "note", (), "left out: everything from here on, because the recording was too long"
        if len(self.acts) <= MOST:
            self.acts.append(_Act(kind, t, path[-1][0] if path else t, before() if callable(before) else before, tuple(path), text, far))

    def _finger(self, event, t, seen):
        n, phase = (1, 2).index(event.get("id", 1)), event["phase"]
        if phase != "down" and n not in self.fingers:
            return
        before = seen() if phase == "down" else self.fingers[n].before
        spot = _place(event["x"], event["y"], before) if phase != "up" else ()  # an «up» can come without a place
        if phase == "down":
            for lost in [k for k, f in self.fingers.items() if k == n or t - f.path[-1][0] > SILENT]:  # the connection was gone, nobody said «up»
                self._lift(lost)
            if not self.fingers:
                self.begun, self.zoomed = len(self.acts), False
            self.fingers[n], self.pair = _Finger(before, not self.fingers), []
        path = self.fingers[n].path
        path.append((t, *(spot or path[-1][1:])))
        if len(self.fingers) == 2:
            self.pair.append([f.path[-1][1:] for f in self.fingers.values()])
        if phase == "up":
            self._lift(n)

    def _lift(self, n):
        """A finger is gone. If there was another one, did they move at the same time, or have they taken turns, as thumbs do on a long way?"""
        if len(self.fingers) == 2 and not self.zoomed:
            (a, b), (c, d) = self.pair[0], self.pair[-1]
            if max(math.dist(a, c), math.dist(b, d)) > STILL:
                self.zoomed, zoom, older = True, math.dist(c, d) / max(math.dist(a, b), 1), next(iter(self.fingers.values()))
                if not 1 / ZOOM < zoom < ZOOM:
                    t = older.path[0][0]
                    self._add("pinch", t, older.before, [(t, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)], "out" if zoom > 1 else "in")
        finger = self.fingers.pop(n)
        if not self.zoomed:
            self._moved(finger.path, finger.before, finger.alone, not self.fingers)
        if self.pair and not self.fingers:
            self.pair = []
            if len(self.acts) == self.begun:
                self._add("note", finger.path[0][0], finger.before, text="left out: two fingers at once, which no step can do")

    def _whole(self, event, t, before):
        """A gesture that a program sends as a whole. Two touches are a double tap."""
        for i in range(int(min(event.get("times", 1), 3))):
            self._moved(_way(event, t + i * DOUBLE / 4, before), before)

    def _moved(self, path, before, first=True, last=True):
        if all(math.isfinite(v) for point in path for v in point):
            kind, text, far = _gesture(path, before.height, first, last)
            if not self.pair or kind not in ("tap", "hold"):  # beside another finger, one that lies still is no touch
                self._add(kind, path[0][0], before, path, text, far)

    def _button(self, usage, t, before):
        last = self.acts[-1] if self.acts else None
        if usage == "search":
            self._key("cmd+space", t, before)  # does the same
        elif usage not in ("home", "apps"):
            if re.fullmatch("[a-z]{1,20}", usage):
                self._add("note", t, before, text=f"the button «{usage}», which no step can press yet")
        elif usage == "home" and last and last.kind == "home" and t - last.t < 2 * DOUBLE:
            last.kind = "apps"
        else:
            self._add(usage, t, before)

    # Keys come as codes, the way a keyboard sends them

    def _keys(self, event, t, before):
        mods = event.get("mods", 0)
        mods = (mods | mods >> 4) & 15  # left and right are the same
        if mods & 5 == 5:
            mods &= ~1  # Alt Gr of a Windows keyboard comes together with Ctrl
        down = event.get("down", [])
        for code in down:
            if code not in self.held:
                self._press(code, mods, t, before)
        for code, since in self.held.items():
            if code not in down and self.names.get(code) == "backspace" and t - since > LONG:
                self._erase(t - since, t, before)
        self.held = {code: self.held.get(code, t) for code in down}

    def _press(self, code, mods, t, before):
        key, first = (code, mods), self.accent
        self.accent = None
        if self.names.get(code) == "capslock":
            self.caps = not self.caps
        elif first:
            self._type(self._accented(first, key), t, before)
        elif key not in self.chars and any(key == pair[0] for pair in self.pairs):
            self.accent = key
        elif key in self.chars:
            char = self.chars[key]
            self._type(char.upper() if self.caps else char, t, before)
        else:
            name = self.names.get(code) or self.chars.get((code, 0)) or f"key-{code}"
            self._key("+".join([*(m for bit, m in MODIFIERS.items() if mods & bit), name]), t, before)

    def _accented(self, first, key):
        """«^» and «a» are «â»."""
        if char := self.pairs.get((first, key)):
            return char
        accent, base = next((c for pair, c in self.pairs.items() if pair[0] == first and c in ACCENTS), ""), self.chars.get(key, "")
        both = unicodedata.normalize("NFC", base + ACCENTS.get(accent, ""))
        return both if len(both) == 1 else accent + base

    def _type(self, text, t, before):
        if self.acts and self.acts[-1].kind == "type":
            self.acts[-1].text += text
            self.acts[-1].end = t
        elif text:
            self._add("type", t, before, text=text)

    def _key(self, combo, t, before):
        last = self.acts[-1] if self.acts else None
        if combo == "cmd+h":
            self._add("home", t, before)
        elif combo == "backspace" and last and last.kind == "type":
            last.text = last.text[:-1]
            if not last.text:
                self.acts.pop()
        elif combo == "backspace" and last and (last.kind, last.text) == ("key", "cmd+a"):
            last.kind, last.text = "clear", ""
        elif combo in ("cmd+a", "backspace") and last and last.kind == "clear" and t - last.end < 2:
            last.end = t  # «clear» looks itself whether something is left
        elif last and last.kind == "key" and t - last.end < 1:
            last.text += f" {combo}"
            last.end = t
        else:
            self._add("key", t, before, text=combo)

    def _erase(self, seconds, t, before):
        """Backspace was held: after a moment it takes about ten letters a second. If that is not right, _secret notices it on the screen."""
        n, last = int((seconds - LONG) * 10), self.acts[-1] if self.acts else None
        if last and last.kind == "type" and n < len(last.text):
            last.text = last.text[: len(last.text) - n]
            return
        if last and last.kind in ("type", "key"):
            before = self.acts.pop().before
        self._add("clear", t, before)

    # ---------- Write ----------

    def finish(self, after, name, description=""):
        """The skill as a draft, see Skill.draft. name can be a title, after is the screen at the end."""
        return _Writer(self.acts, _slim(after)).skill(skills.slug(name), skills.one_line(name), skills.one_line(description))


def _quiet(act):
    """Has nothing happened? A small thing counts too: another number beside a «+», a heart that is now filled. But only in the picture: the same
    picture may be read in two ways."""
    if skills.change(act.before, act.after) >= EFFECT:
        return False
    if not (act.before.picture and act.after.picture):
        return True
    a, b = (np.asarray(s.picture, np.int16)[STATUS:] for s in (act.before, act.after))
    h, w = (n // SPOT for n in a.shape)
    hot = np.abs(a - b)[: h * SPOT, : w * SPOT].reshape(h, SPOT, w, SPOT) > 40
    return bool(hot.mean((1, 3)).max() < 0.1)


def _answers(row):
    """Does this step answer a question of iOS, that may not come the next time?"""
    return row.step.split(" ")[0].endswith("?")


def _busy(picture, x, y):
    """Is there something at this place that the recognition does not know? The edge of a row or a card is nothing, it goes straight through."""
    if not picture:
        return False
    a = np.asarray(picture.crop([round(v) for v in (x - 14, y - 14, x + 14, y + 14)]), np.float64)
    return bool((a - a.mean(0) - a.mean(1)[:, None] + a.mean()).std() > 8)


def _apart(picture, x, y, e):
    """Is there an edge between this place and the text above or below it, as of a row, a field or a button?"""
    top, bottom = (e.box[3], y) if y > e.y else (y, e.box[1])
    if not picture or bottom - top < 2:
        return False
    strip = np.asarray(picture.crop([round(v) for v in (x - 4, top, x + 5, bottom)]), np.float64).mean(1)
    return bool(np.ptp(strip) > 6)  # a white field on a page of iOS is only 12 grey levels lighter


def _far(e, x, y):
    """How far this place is from the edge of the element, 0 inside of it."""
    left, top, right, bottom = e.box
    return math.hypot(max(left - x, 0, x - right), max(top - y, 0, y - bottom))


def _under(screen, x, y):
    """The element under the finger, or the one that this place belongs to. None if there is nothing with a name."""
    shown = [e for e in screen.elements if e.y > STATUS]
    if _is_home(screen):  # an icon can show a number or a date of its own, only the name below it stays
        apps = [e for e in shown if _is_app(e) and abs(e.x - x) <= 45 and -45 < y - e.y + LABEL * (e.kind == "text") < 65]
        if apps:
            return max(apps, key=lambda e: e.y)
    close = [e for e in shown if _far(e, x, y) <= (AROUND if e.kind == "icon" else 6 - 6 * _apart(screen.picture, x, y, e))]
    row = [e for e in close if x > WIDTH / 2 and e.kind == "button" and e.w > WIDE]  # an icon at its right end needs the room around it more than the row
    hit = min(close, key=lambda e: (_far(e, x, y) + AROUND * (e in row), e.w * e.h), default=None)
    value = hit and hit.kind == "text" and re.search(r"[>›]\s*$", hit.text)  # at the right end of a row; the label on the left stays, the value does not
    if hit and not value and (hit.text or hit.kind in ("switch", "field", "button")):
        return hit
    texts = [e for e in shown if e.text and e.kind in ("text", "button", "field") and e is not hit]
    if not value:
        near = [] if hit else [e for e in texts if abs(e.y - y) <= ROW and abs(e.x - x) <= e.w / 2 + 14 and not _apart(screen.picture, x, y, e)]
        near += [e for e in shown if e.kind == "icon" and e.text and abs(e.x - x) <= 40 and 0 < y - e.box[3] < 30]  # a tab, touched on its name
        if near:
            return min(near, key=lambda e: abs(e.y - y))
        if hit or _busy(screen.picture, x, y):
            return _label(texts, hit, x, y)
        if y < TOP:
            return None
    # An empty place in a row belongs to its text on the left. Next to a small button there is no such thing.
    left = [e for e in texts if abs(e.y - y) <= ROW and e.box[0] <= x and (e.kind != "button" or e.w > WIDE)]
    line = min(left, key=lambda e: (_apart(screen.picture, x, y, e), abs(e.y - y)), default=None)
    return min((e for e in left if abs(e.y - line.y) <= 6), key=lambda e: e.x, default=hit)


def _label(texts, hit, x, y):
    """The text that belongs to a drawing: right beside it or below it, but not below the bar at the top. The drawing itself without one."""
    middle, slack, bottom = (hit.y, 12, hit.box[3] + 30) if hit else (y, 24, y + 80)
    beside = [e for e in texts if abs(e.y - middle) <= slack and 0 < e.box[0] - x <= 60]
    below = [e for e in texts if abs(e.x - x) <= 40 and e.w < 130 and max(y, 100) < e.y <= bottom]
    return min(beside or below, key=lambda e: abs(e.y - y), default=hit)


def _is_app(e):
    """In one of the four columns of the home screen: an app with its name, or only the name if the recognition did not see the icon."""
    return bool(e.text) and e.kind in ("icon", "text") and any(abs(e.x - x) < 10 for x in COLUMNS)


def _is_home(screen):
    """Apps in at least two rows, and nothing where a page has its title."""
    shown = [e for e in screen.elements if e.y > STATUS]
    apps = [e for e in shown if _is_app(e) and (e.kind == "icon" or e.y > 100)]
    return len(apps) > 5 and len({round(e.y / 20) for e in apps}) > 1 and not any(e.y < 100 and e not in apps for e in shown)


def _bare(text):
    """Without accents, because text recognition often loses them."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


# What a page asks for, in the languages that Windows can read. In doubt a text is a secret: then the skill asks once too often.
ASKING = re.compile(_bare(
    r"(?P<code>passcode|\b(pin|tan|otp|cvc|cvv)\b|code\b|codigo|codice|\bkod[eu]?\b|koodi|\bкод\b|パスコード|コード|코드|验证码|驗證碼)"
    r"|pass(word|wort|phrase|ord\b)|kennwort|wachtwoord|losenord|adgangskode|salasana|mot de passe|contrasena|\bsenha\b|palavra-passe|parola|heslo|has[łl]o"
    r"|geslo|lozinka|jelszo|sifre|парол|лозинка|κωδικος|密码|密碼|パスワード|비밀번호|암호|كلمة (المرور|السر)"), re.I)


def _asked(*texts):
    """The word for a password or a code in these texts."""
    return ASKING.search(_bare(" ".join(texts)))


def _questions(screen):
    """What asks for a password or a code."""
    return [e for e in screen.elements if _asked(e.text)]


# What refuses a permission when iOS asks for it, without accents. In other languages the answer becomes a step like any other.
REFUSE = re.compile(r"don.?t allow|not to track|nicht erlauben|tracking ablehnen|ne pas (autoriser|(me )?suivre)|non (consentire|traccia)"
                    r"|no (permitir|rastre)", re.I)


def _refusal(screen):
    """The button that refuses a permission, None if iOS does not ask for one. In a list the same words begin further to the left."""
    return next((e for e in screen.elements if e.box[0] > 80 and len(e.text) < 60 and REFUSE.search(_bare(e.text))), None)


def _keypad(act):
    """Does the finger enter a code or a password, on a number pad or on the keyboard of the iPhone? Then not even its place may be saved."""
    if not act.path or act.kind == "scroll":  # the wheel of the mouse can stand anywhere
        return False
    if any(e.text == "keyboard" and e.kind == "image" and not _far(e, *act.spot) for e in act.before.elements):
        return True
    words = [w for e in act.before.elements if e.y > TOP for w in e.text.split()]
    keys = sum(len(w) == 1 and w.isalnum() for w in words)
    under = _under(act.before, *act.spot)
    if under and (under.kind in ("switch", "field") or re.search(r"\w\w", re.sub(r"\b[A-Z]{3,4}\b", "", under.text))):  # a key says «Q», «2 ABC» or nothing
        return False
    asked = _questions(act.before)
    return keys > 14 or (bool(asked) and (keys > 4 or any(abs(e.x - WIDTH / 2) < 40 for e in asked)))  # the title above a pad is in the middle


class _Writer:
    """Turns what was done into the lines of a skill."""

    def __init__(self, acts, last):
        self.rows, self.pictures = [], {}
        self.inputs, self.secrets = {}, {}
        self.acts = []
        for i, act in enumerate(acts):
            coming = [a for a in acts[i + 1:] if a.t > act.t]  # several lines typed in one go have begun on the same screen
            screens = [*(a.before for a in coming), last, last]
            answers = itertools.takewhile(lambda a: a.kind == "tap" and _refusal(a.before), coming)
            typed = "".join(a.text for a in coming[:1] if a.kind == "type")
            self.acts.append(replace(act, after=screens[0], later=screens[1], page=screens[len(list(answers))], typed=typed))

    def skill(self, name, title, description):
        acts = self._tidy()
        self.typed = [w.casefold() for act in acts if act.kind == "type" for w in (act.text, *act.text.split()) if len(w) > 2]
        for act, following in zip(acts, [*acts[1:], None], strict=False):
            self._write(act, following)
        done = [row for row in self.rows if row.act]
        if not done:
            raise PhoneError("BAD_SKILL", "nothing was recorded, so there is nothing to save")
        before = done[0].act.before
        if done[0].step.split()[0] not in ("open", "home", "apps") and not _refusal(before) and (marks := skills.landmarks(None, before)):
            self.rows.insert(0, _Row(f"expect {' '.join(map(written, marks))}", said=["it begins on this page"]))
        lines = [row.step + (f"  # {'; '.join(row.said)}" if row.said else "") for row in self.rows]
        about = description or f"{title}. On the iPhone: " + "; ".join(row.step for row in done if row.act.kind != "type")
        about = re.sub(r"[<>]", "", about)
        inputs = "".join(f"- `{{{key}}}`: {text}\n" for key, text in self.inputs.items())
        text = (f"---\nname: {name}\ndescription: {json.dumps(about[:1000], ensure_ascii=False)}\n---\n\n# {title}\n\n"
                f"Recorded with MirrorHand. Run it with the step `skill {name}`. If something looks different, it stops and says where.\n\n"
                + (inputs + "\n" if inputs else "") + "```act\n" + "\n".join(lines) + "\n```\n")
        return replace(skills.read(text, name), pictures=self.pictures, draft=True)

    # What led nowhere

    def _tidy(self):
        out = []
        for act in self.acts:
            last = out[-1] if out else None
            if act.kind == "tap" and last and last.kind == "tap" and act.t - last.end < DOUBLE and math.dist(act.spot, last.spot) < 2 * STILL:
                last.kind, last.after, last.end = "double", act.after, act.end
            elif app := self._sought(out[-2:], act):
                out[-2:] = [replace(act, kind="open", text=app, before=out[-2].before)]
            elif act.kind == "back" or (act.kind == "tap" and self._is_back(act)):
                if last and last.kind == "tap" and act.t - last.end < SLIP and skills.change(last.before, act.after) < EFFECT:
                    out[-1] = replace(last, kind="note", text="left out: a tap into a page and back again", after=act.after)
                else:
                    out.append(replace(act, kind="back"))
            else:
                out.append(act)
        return out

    @staticmethod
    def _is_back(act):
        button = skills.way_back(act.before)
        return button is not None and _under(act.before, *act.spot) is button

    @staticmethod
    def _sought(earlier, act):
        """The app that was opened with the search of the iPhone: Cmd and Space, a few letters, then Enter or a touch on it."""
        if [(a.kind, a.text) for a in earlier[:1]] != [("key", "cmd+space")] or earlier[-1].kind != "type":
            return ""
        apps = [e for e in act.before.elements if e.kind == "icon" and e.w > TILE]
        if act.kind == "tap":
            apps = [e for e in apps if e is _under(act.before, *act.spot)]
        elif (act.kind, act.text) == ("key", "enter"):
            apps = [e for e in apps if e.text.casefold().startswith(earlier[-1].text.strip().casefold())]
        else:
            return ""
        return clean(apps[0].text) if apps else ""

    # One act, one line

    def _write(self, act, following):
        if act.kind == "note":
            self.rows.append(_Row(f"# {act.text}"))
            return
        sends = act.kind in ("tap", "double", "hold", "key") and self._sends(act)
        quiet = not sends and _quiet(act)
        if act.kind not in ("back", "home", "apps") and (_keypad(act) or self._goes_on(act)):
            self._by_hand(act)
            return
        if act.kind == "tap" and quiet and following and following.t - act.end > 1.5 and self._missed(act, following):
            self.rows.append(_Row(f"# left out: a tap at {act.spot[0]:.0f},{act.spot[1]:.0f}, nothing happened"))
            return
        if act.kind == "back" and self.rows and self.rows[-1].step.startswith("open "):  # it was still where it had been left: a skill sees that itself
            if not quiet:
                self.rows[-1].said = self._then(self.rows[-1], act, following)
            return
        row = {"tap": self._touch, "hold": self._touch, "double": self._touch, "drag": self._drag, "type": self._type, "scroll": self._scroll,
               "flick": self._flick, "swipe": self._swipe, "pinch": self._pinch, "open": self._open, "key": self._key,
               }.get(act.kind, lambda act: _Row(act.kind, act))(act)
        if not row:
            return
        self.rows.append(row)
        if _answers(row) and len(self.rows) > 1 and self.rows[-2].act and self.rows[-2].act.kind == "scroll":
            self.rows[-2:] = self.rows[:-3:-1]  # the question came with the page, and what the list was scrolled for comes after it
        if quiet or act.kind not in ("tap", "double", "hold", "drag", "back", "open", "key"):  # another day of the calendar is full of other texts
            return
        row.said += [skills.SENDS] * sends + self._then(row, act, following)

    def _sends(self, act):
        """Is the text that was typed gone from its field after this, on a page that is otherwise the same? Then it went out, whatever the button
        is called. The second run must not send it again, and does not depend on other rules to know the button."""
        typed = next((a.text for a in reversed(self.acts) if a.kind == "type" and a.t < act.t), "")
        fields = [e for e in act.before.elements if e.kind != "field" and skills.entered(typed, "", (e.x, e.y), act.before) is e]
        if not fields:  # a search is no message
            return False
        field = max(fields, key=lambda e: (len(e.text), e.y))
        rest, now = [e.text for e in act.before.elements if e.text and e.y > STATUS and e.kind != "icon" and e is not field], act.after.texts()
        return not skills.entered(typed, "", (field.x, field.y), act.after) and 2 * sum(text in now for text in rest) > len(rest)

    def _then(self, row, act, following):
        """What shows that the step has arrived, as a remark."""
        opens = row.step.startswith("open ")
        if not (marks := self._marks(act, None if opens else act.before)):  # the title of an app is its name, which also stands on the home screen
            return []
        pause = min(2 * (following.t - act.end), 60) if following and not opens else 0  # perhaps the page has needed the time
        return [f"then {' or '.join(map(written, marks))}" + f" within {pause:.0f} s" * (pause > skills.PATIENCE)]

    def _marks(self, act, before):
        """Not a text that was typed, the next time it is another one. Or the question that iOS asks first."""
        if _refusal(act.page):  # nobody has answered it, so what comes after it is not known
            return ()
        typed = [e.text for e in act.page.elements if self._reveals(e) or any(t in e.text.casefold() for t in self.typed)]
        marks, asked = skills.landmarks(before, act.page, typed), _refusal(act.after)
        return (marks[0], clean(asked.text)) if marks and asked else marks

    @staticmethod
    def _missed(act, following):
        """A tap into a text field shows nothing but a cursor, so what comes next tells whether it was one. And on the active one of several tabs,
        it may be there on purpose: the next time, the app can open at another one."""
        under = _under(act.before, *act.spot)
        return following.kind not in ("type", "key", "clear") and not (under and (under.kind == "field" or under.state == "selected"))

    def _key(self, act):
        with contextlib.suppress(PhoneError):
            if [step.text for step in parse(f"key {act.text}")] == [act.text]:  # «cmd+;» would become two steps
                return _Row(f"key {act.text}", act)
        which = "a key" if self._asks(act) else f"{act.text}, a key"  # it may have been a character of the password
        return _Row(f"# left out: {which} that no step can press")

    def _type(self, act):
        if name := self._secret(act):
            return _Row(f"type {{{name}}}", act)
        for i in range(0, len(act.text) - PIECE, PIECE):
            self.rows.append(_Row(f"type {written(act.text[i: i + PIECE])}", act))
        text = act.text[(len(act.text) - 1) // PIECE * PIECE:]
        plain = text == text.strip() and not re.search(r'[;#"\\{]', text)
        return _Row(f"type {text if plain else written(text)}", act)

    def _secret(self, act):
        """The name of an input, if this text must not stand in a file. In doubt it must not."""
        if act.text in self.secrets:
            return self.secrets[act.text]
        if m := self._asks(act):
            kind = "code" if m["code"] else "password"
            why = f"the page asked for a {kind}"
        elif self._shown(act):
            return ""
        else:
            kind, why = "text", "the screen did not show it, as with a password"
        n = sum(k.startswith(kind) for k in self.inputs) + 1
        name = self.secrets[act.text] = kind + (str(n) if n > 1 else "")
        self.inputs[name] = f"{UNSAVED}: {why}"
        return name

    @staticmethod
    def _shown(act):
        """Did the text appear on the screen? A field hides all of its letters or none, so of a long text a part is enough."""
        parts = [act.text] if len(act.text) <= 60 else [part for part in textwrap.wrap(act.text, 40) if len(part) > 20]
        if any(skills.there(part, s) for s in (act.after, act.later) for part in parts):
            return True
        begun = range(len(act.text) - 1, max(math.ceil(len(act.text) * 0.6), 5) - 1, -1) if len(act.text) <= 60 else ()
        return any(skills.there(act.text[:n], act.after) for n in begun)  # the picture lags behind, so the last letters may be missing

    def _asks(self, act):
        """Is a password or a code wanted? What to type stands in the field that was touched or above it, on a page that has come since anywhere."""
        page = [e for e in act.before.elements if e.text]
        if tap := next((a for a in reversed(self.acts) if a.path and a.t < act.t), None):
            near = [e for e in page if -20 < tap.spot[1] - e.y < 80]
            if any(e.text == o.text and skills.is_at(o, (e.x, e.y)) for e in near for o in tap.before.elements):
                page = near
        return _asked(*(e.text for e in page))

    def _reveals(self, e):
        """Does it show what was typed and must not be saved? Many apps can make a password visible, and the recognition may misread it."""
        def alike(text, part):
            match = SequenceMatcher(None, text, part)
            return match.real_quick_ratio() > 0.7 and match.ratio() > 0.7

        parts = {part.casefold() for part in (e.text, *e.text.split(), *e.text.split(": "))}
        return any(text.casefold() in e.text.casefold() or alike(text.casefold(), part) for text in self.secrets if len(text) > 2 for part in parts)

    def _scroll(self, act):
        last = self.rows[-1].act if self.rows else None
        if last and last.kind == "scroll":
            act = replace(act, before=last.before, far=act.far + last.far)
            self.rows.pop()
        if abs(act.far) < 0.05:
            return None
        return _Row(f"scroll {'down' if act.far > 0 else 'up'} {min(max(abs(act.far), 0.1), 20):.1f}", act)

    def _flick(self, act):
        """A page is thrown over its whole width. A row that was pushed aside, to show its buttons, stays where the others are."""
        y = act.spot[1]
        rest = [replace(s, picture=s.picture and s.picture.crop((0, 0, WIDTH, max(round(y) - 60, 1)))) for s in (act.before, act.after)]
        if y > TOP + 60 and rest[0].picture and skills.change(*rest) < EFFECT:
            return self._swipe(act)
        return _Row(f"flick {act.text}", act)

    def _swipe(self, act):
        (t0, x0, y0), (t1, x1, y1) = act.path[0], act.path[-1]
        ms = min(max(round((t1 - t0) * 1000), 50), 3000)
        return _Row(f"swipe {x0:.0f} {y0:.0f} {x1:.0f} {y1:.0f} ms={ms}", act, self._anchor(act.before, x0, y0))

    @staticmethod
    def _pinch(act):
        """What lies there, a map or a photo, shows other texts the next time. So only its place counts."""
        return _Row(f"pinch {act.text} {act.spot[0]:.0f} {act.spot[1]:.0f}", act)

    def _open(self, act):
        if self.rows and self.rows[-1].step == "home":  # an app can be opened from anywhere
            self.rows.pop()
        return _Row(f"open {written(act.text)}", act)

    def _drag(self, act):
        (_, x0, y0), (_, x1, y1) = act.path[0], act.path[-1]
        return _Row(f"drag {x0:.0f} {y0:.0f} to {x1:.0f} {y1:.0f}", act, self._anchor(act.before, x0, y0))

    def _goes_on(self, act):
        """Is this the rest of a code that was begun on a number pad?"""
        last = self.rows[-1].act if self.rows else None
        return bool(last and last.kind == "by hand" and act.kind in ("type", "key", "clear") and self._same_question(last, act))

    @staticmethod
    def _same_question(a, b):
        asked = [[e.text for e in _questions(act.before)] for act in (a, b)]
        return bool(asked[0]) and asked[0] == asked[1]

    def _by_hand(self, act):
        """Which keys were pressed is nobody's business. The skill waits for what comes after them. Corrections in between belong to it too."""
        i = len(self.rows)
        while i and (last := self.rows[i - 1].act) and (last.kind == "by hand" or self._same_question(last, act)):
            i -= 1
            if last.kind == "by hand":
                del self.rows[i:]
        marks = self._marks(act, act.before)
        step = f"expect {' '.join(map(written, marks))} t=60" if marks else "wait 10"
        self.rows.append(_Row(step, replace(act, kind="by hand"), ["enter it yourself, it was not saved"]))

    # What the finger meant

    def _touch(self, act):
        option = f" s={min(act.end - act.t, 5):.1f}" if act.kind == "hold" else ""
        meant = _under(act.before, *act.spot)
        if meant and meant.kind == "switch" and act.kind == "tap":
            return self._switch(act, meant)
        row = meant and self._labelled(act, meant, act.kind, option)
        if not row:
            return self._picture(act, meant, option)
        row = self._shorter(row, meant)
        if meant.kind == "icon" and not row.step.startswith("open "):  # the next version of the app may draw it in the same way at another place
            row.said += self._look(act.before, meant)
        return row

    def _labelled(self, act, e, name, option):
        """The step with the text of this element. None if a text does not lead back to it."""
        x, y = act.spot
        if e.kind == "text" and len(e.text.split()) > 4 and math.hypot(x - e.x, y - e.y) > 40 and e.box[0] <= x <= e.box[2]:
            return None  # a word in a long text, probably a link: the middle of the text is something else
        if self._reveals(e):
            return None
        asked = _refusal(act.before)  # then the answer belongs to this question, and there may be none the next time
        name += "?" * bool(asked)
        others = [(f"beside {written(text)}", o.y < e.y and len(text) > 20) for text, o in self._near(act.before, e.x, e.y) if not skills.says(text, e.text)]
        for label in self._labels(e.text):
            for remark in (*(text for text, long in others if asked and long), "", *(text for text, _ in others), f"was at {e.x:.0f},{e.y:.0f}"):
                found = skills.finds(f"{name} {label}{option}  # {remark}", act.before)
                if found and skills.one_thing(found, e):
                    hint = skills.entered(act.typed, clean(e.text.split(": ")[0]), (found.x, found.y), act.later)  # the text has taken its place
                    place = f"{'empty field' if hint else 'field' if found.kind == 'field' else 'was'} at {found.x:.0f},{found.y:.0f}"
                    return _Row(f"{name} {label}{option}", act, [remark] * remark.startswith("beside") + [place], label)
        return None

    @staticmethod
    def _labels(text):
        """Forms of a text for the file, the best one first."""
        whole, label = clean(text), clean(text.split(": ")[0])
        if _asked(text):  # «Password: hunter2», «Your code is 123456»
            whole = label = re.sub(r"\d{3,}", "*", label)
        if len(whole) > 60:
            yield written(whole[:40].rsplit(" ", 1)[0]).removesuffix('"') + '*"'
        yield from (written(form) for form in dict.fromkeys([label] * (len(label) > 3) + [whole]) if form)

    def _near(self, screen, x, y):
        """Labels near a place that will still be there next time, first those in the same row. One with a number in it may not."""
        near = [e for e in screen.elements if e.kind in ("text", "button") and e.y > STATUS and abs(e.y - y) < 200 and not self._reveals(e)]
        near = [(clean(e.text.split(": ")[0]), e) for e in near]
        near = [(name, e) for name, e in near if 0 < len(name) <= 60 and not re.search(r"\d", name)]
        return sorted(near, key=lambda pair: (not skills.is_at(pair[1], (pair[1].x, y)), 3 * abs(pair[1].y - y) + abs(pair[1].x - x)))[:4]

    def _anchor(self, screen, x, y):
        """A text that a point moves with, as a remark. Bars stay where they are."""
        for name, e in self._near(screen, x, y) if TOP < y < screen.height - TOP else ():
            said = f"beside {written(name)} at {e.x:.0f},{e.y:.0f}"
            if skills.finds(f"tap {x:.0f} {y:.0f}  # {said}", screen):
                return [said]
        return []

    def _picture(self, act, e, option):
        """A step for something without a text: its place, a text that it moves with, and what it looks like."""
        place = e if e and e.kind == "icon" else Element("point", *act.spot)
        said = self._anchor(act.before, place.x, place.y)
        if not e or e.kind != "text":
            said += self._look(act.before, place)
        return _Row(f"{act.kind} {place.x:.0f} {place.y:.0f}{option}", act, said or [BLIND])

    def _look(self, screen, place):
        """The picture of this place as a remark, if there is enough in it to recognise the place by."""
        x, y, half = place.x, place.y, min(max(place.w, place.h, 44) + 8, 120) / 2
        if not screen.picture or any(_far(e, x, y) < 1.5 * half and self._reveals(e) for e in screen.elements):
            return []
        crop = screen.picture.crop([round(v) for v in (x - half, y - half, x + half, y + half)])
        name = f"icon-{hashlib.sha256(crop.tobytes()).hexdigest()[:6]}.png"
        if not skills.finds(f"tap {x:.0f} {y:.0f}  # looks like {name}", screen, {name: crop}):
            return []
        self.pictures[name] = crop
        return [f"looks like {name}"]

    def _switch(self, act, e):
        """A switch is set, not tapped: that also works when it is already where it should be."""
        now = next((s.state for s in act.after.elements if s.kind == "switch" and s.state and skills.is_at(s, (e.x, e.y))), "")
        state = now or ("off" if e.state == "on" else "on")
        row = [e] if e.text else sorted((t for t in act.before.elements if t.kind == "text" and abs(t.y - e.y) < 24), key=lambda t: t.x)
        rows = (self._labelled(act, t, "set", f" {state}") for t in row)
        return next(filter(None, rows), None) or _Row(f"tap {e.x:.0f} {e.y:.0f}", act, self._anchor(act.before, e.x, e.y) or [BLIND])

    def _shorter(self, row, e):
        """home and a tap on an app are «open», a search in a list and a tap are «scroll to»."""
        act, way = row.act, []
        while self.rows and self.rows[-1].act and self.rows[-1].act.kind in ("flick", "home") and (not way or way[-1].act.kind != "home"):
            way.append(self.rows.pop())
        name = clean(e.text)
        folder = any(skills.says(name, o.text) and o.y > TOP and abs(o.x - WIDTH / 2) < 40 for o in act.after.elements)  # its name stands above it
        if act.kind in ("tap", "double") and _is_app(e) and not folder and "…" not in name and ((way and way[-1].act.kind == "home") or _is_home(act.before)):
            return _Row(f"open {written(name)}", act)
        self.rows += reversed(way)
        if self.rows and self.rows[-1].act and self.rows[-1].act.kind == "scroll" and not _answers(row):
            last = self.rows.pop()
            if not skills.finds(row.step, last.act.before):
                self.rows.append(_Row(f"scroll to {row.label}", replace(last.act, kind="found")))
        return row
