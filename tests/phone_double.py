# SPDX-License-Identifier: FSL-1.1-MIT
"""A simulated iPhone: its pages load, scroll, change and get in the way like those of a real one.

It draws real pictures and knows what lies under every point, so a test can prove what was touched and what was not.
What it reports as elements has the form of mirrorhand.elements: a row and its value are one thing, an app and its name too.
Hand is a person who uses it through the window of the app, as events of the control port.
"""

import cmath
import functools
import heapq
import itertools
import math
import time
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from mirrorhand import keymap
from mirrorhand.model import WIDTH, Element, Outcome, PhoneError, Screen
from mirrorhand.steps import parse

HEIGHT = 1080
TOP, ROW = 150, 60  # where the content of a page begins, height of a row
PAGE = 0.6 * HEIGHT  # one step of «scroll», as in mirrorhand.phone
LEFT, VALUE, ARROW = 24, 432, 448  # left edge of a row, right edge of its value, middle of its arrow


class Clock:
    """Time that only passes while someone waits. A minute takes a moment, and every run is the same."""

    def __init__(self):
        self.now = 34_860.0

    strftime = staticmethod(time.strftime)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


# ---------- What a page consists of ----------


@dataclass(frozen=True)
class Thing:
    kind: str  # row, switch, text, title, button, field, icon, app
    text: str = ""
    to: object = ""  # the page that a touch opens, or a function that gets the phone
    value: str = ""  # at the right end of a row
    x: float = 48  # left edge of a text and of what stands in a field, centre of everything else
    y: float = 0  # 0: below the one before
    icon: str = ""  # its drawing
    size: int = 17
    after: float = 0  # s until it has loaded
    fixed: bool = False  # does not scroll
    secret: bool = False  # shows dots instead of what is typed
    active: bool = False  # a field that takes letters as soon as its page opens
    w: float = 44
    h: float = 44


def row(text, value="", to="", **more):
    return Thing("row", text, to, value, h=ROW, **more)


def switch(text, **more):
    return Thing("switch", text, h=ROW, **more)


def text(words, **more):
    return Thing("text", words, **{"h": 30, **more})


def button(words, to="", x=250, y=0, **more):
    return Thing("button", words, to, x=x, y=y, **{"w": 200, "h": 50, **more})


def field(words, to="", **more):
    """The recognition only knows those with a magnifier as fields, icon="search". The words in any other are a text."""
    return Thing("field", words, to, h=50, **{"w": 452, "x": 72 if more.get("icon") else 48, **more})


def icon(drawing, to="", x=450, y=81, name="", **more):
    """name: what the recognition of icons calls it; most of them it does not know."""
    return Thing("icon", name, to, x=x, y=y, w=56, h=56, icon=drawing, fixed=True, **more)


def app(name, x, y, to=""):
    return Thing("app", name, to or f"open {name}", x=x, y=y, w=64, h=64)


@dataclass(frozen=True)
class Page:
    title: str
    things: tuple[Thing, ...]
    back: str = ""  # page behind the round button at the top left
    down: float = 0  # how far it is scrolled when it opens
    sheet: bool = False  # lies on top of another page; pulled down at its beginning, it goes away


def page(title, *things, **more):
    return Page(title, things, **more)


@dataclass(frozen=True)
class Alert:
    """A dialog of the system. It dims the page and takes every touch."""

    text: str
    buttons: dict  # label -> function that gets the phone, or None

    def things(self):
        out = [Thing("text", self.text, x=80, y=470, size=19)]
        return out + [Thing("button", b, act or "close", x=250, y=540 + 60 * i, w=300, h=50) for i, (b, act) in enumerate(self.buttons.items())]


def _shape(draw, name, x, y, ink):
    """Drawings with as much detail as the icons of iOS."""
    def line(*points):
        draw.line([(x + a, y + b) for a, b in points], ink, 3)

    if name == "back":
        line((5, -9), (-4, 0), (5, 9))
    elif name == "arrow":
        line((-3, -6), (3, 0), (-3, 6))
    elif name == "search":
        draw.ellipse((x - 8, y - 8, x + 4, y + 4), None, ink, 2)
        line((3, 3), (8, 8))
    elif name == "plus":
        line((-10, 0), (10, 0))
        line((0, -10), (0, 10))
    elif name == "share":
        line((-5, -4), (-10, -4), (-10, 13), (10, 13), (10, -4), (5, -4))
        line((0, 5), (0, -14))
        line((-5, -9), (0, -14), (5, -9))
    elif name == "heart":
        line((0, 11), (-11, -1), (-8, -9), (-2, -8), (0, -4), (2, -8), (8, -9), (11, -1), (0, 11))
    elif name == "bin":
        line((-10, -8), (10, -8))
        line((-8, -8), (-6, 12), (6, 12), (8, -8))
        line((-3, -3), (-3, 8))
        line((3, -3), (3, 8))
    elif name == "star":
        line((0, -12), (3, -3), (12, -3), (5, 3), (8, 12), (0, 6), (-8, 12), (-5, 3), (-12, -3), (-3, -3), (0, -12))


@functools.lru_cache
def _font(size):
    return ImageFont.load_default(size)  # comes with Pillow, so it is the same on every PC


@functools.lru_cache(None)
def _width(words, size):
    return _font(size).getlength(words)


class SimPhone:
    """Implements mirrorhand.model.Phone."""

    def __init__(self, pages, apps=None, start="home"):
        self.pages, self.apps = dict(pages), dict(apps or {})
        self.clock = Clock()
        self.numbers = itertools.count(1)
        self.log = []  # everything that was done to it
        self.on = set()  # switches that are on
        self.fields = {}  # what was typed into them
        self.sides = {}  # (page, direction) -> page that a flick leads to
        self.focus = None
        self.front = ""  # the app that is open
        self.left = {}  # app -> where it was left: the page, and how far that was scrolled
        self.alert, self.banner = None, ""
        self.alerts = {}  # page -> (s after it opens, Alert)
        self.language, self.misread, self.corrects = {}, {}, {}
        self.dark = False
        self.noise = 0  # of the video, in grey levels
        self.lag = 0.3  # s until the picture shows that something happened
        self.reach = 0.1  # s that a finger needs
        self.eyes = None  # function that reads the texts from the picture, [(x, y, text)], instead of knowing them
        self.read = None  # what it has read
        self.queue, self.moving = [], 0.0
        self.seen, self.last = None, None
        self.show(start)

    # What happens on it

    def at(self, seconds, change):
        """Let something happen by itself, in so many seconds."""
        heapq.heappush(self.queue, (self.clock.now + seconds, next(self.numbers), change))

    def later(self, change):
        self.at(self.lag, change)
        self.moving = self.clock.now + self.lag + 0.35

    def tick(self):
        while self.queue and self.queue[0][0] <= self.clock.now:
            heapq.heappop(self.queue)[2]()

    def show(self, name):
        self.name, self.opened, self.offset = name, self.clock.now, self.pages[name].down
        self.focus = next((t.text for t in self.pages[name].things if t.active), None)
        if name in self.alerts:
            seconds, alert = self.alerts[name]
            self.at(seconds, lambda: setattr(self, "alert", alert))

    def go(self, to):
        if callable(to):
            to(self)
        elif to == "close":
            pass
        elif to == "home" or to.startswith("open "):
            self.later(lambda: self.switch(to[5:]))
        elif to:
            self.later(lambda: self.show(to))

    def switch(self, app):
        """Another app comes to the front, or with "" the home screen. Each opens where it was left."""
        if app and app == self.front:
            return
        self.left[self.front] = self.name, self.offset
        self.front = app
        page = self.apps[app] if app else "home"
        name, offset = self.left.get(app, (page, self.pages[page].down)) if app else (page, 0)
        self.show(name)
        self.offset = offset

    # What is on it

    def things(self):
        """Everything visible, from back to front, where it is now."""
        here, y, out = self.pages[self.name], TOP, []
        for t in here.things:
            if self.clock.now - self.opened < t.after:
                continue
            if not t.y:
                t = replace(t, y=y + t.h / 2)
                y += t.h
            if not t.fixed:
                t = replace(t, y=t.y - self.offset)
            if t.fixed or 120 < t.y < HEIGHT - 40:
                out.append(t)
        self.length = y
        if here.title:
            out.append(Thing("title", here.title, x=250, y=81, size=20))
        if here.back and not here.sheet:
            out.append(Thing("icon", "back", here.back, x=49, y=81, w=56, h=56, icon="back"))
        if self.banner:
            out = [t for t in out if t.y > 125] + [Thing("banner", self.banner, "messages", x=250, y=85, w=480, h=70), Thing("text", "now", x=440, y=65)]
        return out

    def say(self, words):
        return self.language.get(words, words)

    def words(self, t):
        typed = self.fields.get(t.text)
        return "•" * len(typed) if typed and t.secret else self.say(typed or t.text)

    def _reading(self, words, x, y, size=17):
        """A text as the recognition returns it. x: its left edge."""
        if self.read is None:
            return self.misread.get(words, words)
        return " ".join(text for cx, cy, text in self.read if x - 4 <= cx <= x + _width(words, size) + 4 and abs(cy - y) < 0.7 * size)

    def _elements(self, t):
        """What the recognition of texts and controls returns for one thing."""
        words = self.words(t)
        w, h = _width(words, t.size), t.size
        if t.kind == "icon":
            yield Element("icon", t.x, t.y, 28, 28, t.text)  # the drawing; a touch has more room
            return
        left = {"row": t.x, "switch": t.x, "text": t.x, "field": t.x}.get(t.kind, t.x - w / 2)
        said = self._reading(words, left, t.y + 47 * (t.kind == "app"), t.size)
        if t.value:
            value = self.say(t.value)
            said += f": {self._reading(value, VALUE - _width(value, 17), t.y)}"
        if t.kind == "app":
            yield Element("icon", t.x, t.y, 72, 72, said)
        elif t.kind == "switch":
            yield Element("switch", 416, t.y, 80, 40, said, "on" if t.text in self.on else "off")
        elif t.kind == "row" and t.to:  # from the edge of the card to the end of the arrow
            yield Element("button", (LEFT + ARROW + 4) / 2, t.y, ARROW + 4 - LEFT, h, said)
        elif t.value:
            yield Element("text", (left + VALUE) / 2, t.y, VALUE - left, h, said)
        elif t.kind == "field" and t.icon:
            yield Element("field", LEFT + t.w / 2, t.y, t.w, t.h, said)
        elif said:
            yield Element("button" if t.kind == "button" else "text", left + w / 2, t.y, w, h, said)

    def elements(self):
        """An alert covers what is behind it. The rest is dimmed, can still be read, and takes no touch."""
        front = self.things()
        if self.alert:
            bottom = 520 + 60 * len(self.alert.buttons)
            front = [t for t in front if not 420 < t.y < bottom + 20] + self.alert.things()
        clock = Element("text", 60, 30, 45, 16, f"{int(self.clock.now // 3600)}:{int(self.clock.now // 60 % 60):02d}")
        return tuple(sorted((clock, *(e for t in front for e in self._elements(t))), key=lambda e: (e.y, e.x)))

    # How it looks

    def _draw(self, draw, t, paper, card, ink):
        words = self.words(t)
        if t.kind in ("row", "switch"):
            draw.rectangle((LEFT, t.y - ROW / 2, WIDTH - LEFT, t.y + ROW / 2), card)
            draw.line((48, t.y + ROW / 2, WIDTH - LEFT, t.y + ROW / 2), paper)
        if t.kind == "row" and t.to:
            _shape(draw, "arrow", ARROW, t.y, (150, 150, 150))
        if t.kind == "field":
            draw.rounded_rectangle((LEFT, t.y - t.h / 2, WIDTH - LEFT, t.y + t.h / 2), 14, card)
            _shape(draw, t.icon, 48, t.y, (128, 128, 128))
        if t.kind == "banner":
            draw.rounded_rectangle((t.x - t.w / 2, t.y - t.h / 2, t.x + t.w / 2, t.y + t.h / 2), 14, card, (128, 128, 128))
        if t.kind == "button":
            draw.rounded_rectangle((t.x - t.w / 2, t.y - t.h / 2, t.x + t.w / 2, t.y + t.h / 2), 14, (0, 122, 255))
        if t.kind == "app":
            hue = sum(map(ord, t.text)) * 37 % 200
            draw.rounded_rectangle((t.x - 32, t.y - 32, t.x + 32, t.y + 32), 16, (hue, 90, 220 - hue))
            draw.text((t.x, t.y), t.text[:1], (255, 255, 255), _font(34), "mm")
            draw.text((t.x, t.y + 47), words, ink, _font(t.size), "mm")
        elif t.kind == "icon":
            draw.ellipse((t.x - 22, t.y - 22, t.x + 22, t.y + 22), card, (150, 150, 150))
            _shape(draw, t.icon, t.x, t.y, ink)
        else:
            left = t.kind in ("row", "switch", "text", "field")
            draw.text((t.x, t.y), words, (255, 255, 255) if t.kind == "button" else ink, _font(t.size), "lm" if left else "mm")
        if t.kind == "switch":
            on = t.text in self.on
            draw.rounded_rectangle((380, t.y - 18, 452, t.y + 18), 18, (52, 199, 89) if on else (120, 120, 128))
            draw.ellipse((418, t.y - 16, 450, t.y + 16) if on else (382, t.y - 16, 414, t.y + 16), (255, 255, 255))
        if t.value:
            draw.text((VALUE, t.y), self.say(t.value), (128, 128, 128), _font(17), "rm")

    def _paint(self):
        paper, card, ink = ((0, 0, 0), (28, 28, 30), (255, 255, 255)) if self.dark else ((242, 242, 247), (255, 255, 255), (0, 0, 0))
        image = Image.new("RGB", (WIDTH, HEIGHT), paper)
        draw = ImageDraw.Draw(image)
        for t in self.things():
            self._draw(draw, t, paper, card, ink)
        if self.alert:
            image = ImageEnhance.Brightness(image).enhance(0.6)
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((60, 440, 440, 520 + 60 * len(self.alert.buttons)), 20, card)
            for t in self.alert.things():
                self._draw(draw, t, paper, card, ink)
        draw.rectangle((0, 0, WIDTH, 48), paper)
        draw.text((60, 30), self.elements()[0].text, ink, _font(16), "mm")
        return image

    def _now(self):
        """The current screen. Its number only changes with its content."""
        self.tick()
        state = (self.name, self.elements(), self.dark, self.alert, self.focus)
        if state != self.seen or self.noise:
            image = self._paint()
            number = next(self.numbers)
            if self.noise:
                grain = np.random.default_rng(number).integers(-self.noise, self.noise + 1, (HEIGHT, WIDTH, 1))
                image = Image.fromarray((np.asarray(image, np.int16) + grain).clip(0, 255).astype(np.uint8))
            elements = state[1]
            if self.eyes:
                self.read = self.eyes(image)
                elements, self.read = self.elements(), None
            self.seen, self.last = state, Screen(elements, HEIGHT, image, number, self.clock.now)
        return self.last

    # mirrorhand.model.Phone

    def screen(self):
        before = self.last
        self._now()
        if self.clock.now < self.moving and self.queue == []:  # it waits until the movement has ended
            self.clock.sleep(self.moving - self.clock.now)
        found = self._now()
        if found is not before:
            self.clock.sleep(0.15)  # recognition of texts
        return found

    def picture(self):
        return self._now().picture

    def do(self, step):
        self.clock.sleep(self.reach)
        self.tick()
        return Outcome(step, getattr(self, f"_{step.name}")(step) or "")

    # The steps

    def under(self, x, y):
        """What a touch at this point hits."""
        for t in reversed(self.alert.things() if self.alert else self.things()):
            if t.kind == "switch":
                if abs(x - 416) <= 36 and abs(y - t.y) <= 18:
                    return t
            elif t.kind in ("row", "field"):
                if abs(y - t.y) < t.h / 2 and LEFT <= x <= WIDTH - LEFT:
                    return t
            elif t.kind not in ("text", "title") and abs(x - t.x) <= t.w / 2 and -t.h / 2 <= y - t.y <= t.h / 2 + 25 * (t.kind == "app"):
                return t
        return None

    def touch(self, x, y, how="tap"):
        t = self.under(x, y)
        if not t and y < 46 and not self.alert:  # the bar with the time
            self.log.append("to the top")
            return self.move(-self.offset)
        name = t and (t.text or t.icon)
        self.log.append(f"{'switch' if t.kind == 'switch' else how} {name}" if t else f"{how} nothing at {x:.0f},{y:.0f}")
        if not t:
            return "nothing changed"
        if self.alert:
            self.later(lambda: setattr(self, "alert", None))
        if t.kind == "switch" and not t.to:
            self.flip(t.text)
        elif t.kind == "field":
            self.later(lambda: setattr(self, "focus", t.text))
        else:
            self.go(t.to)
        return ""

    def flip(self, name):
        self.later(lambda: self.on.symmetric_difference_update({name}))

    def _tap(self, step):
        return self.touch(*step.target.at)

    def _hold(self, step):
        return self.touch(*step.target.at, "hold")

    def _double(self, step):
        return self.touch(*step.target.at, "double")

    def _pinch(self, step):
        self.log.append(step.source)

    def _drag(self, step):
        a, b = self.under(*step.target.at), self.under(*step.to.at)
        self.log.append(f"drag {a and a.text} to {b and b.text}")

    def _open(self, step):
        self.log.append(f"open {step.text}")
        if step.text not in self.apps:
            raise PhoneError("NO_APP", step.text)
        self.go(f"open {step.text}")

    def _home(self, step):
        self.log.append("home")
        self.go("home")

    def _apps(self, step):
        self.log.append("apps")

    def _flick(self, step):
        self.log.append(step.source)
        self.go(self.sides.get((self.name, step.text), ""))

    def _back(self, step):
        self.log.append("back")
        self.go(self.pages[self.name].back)

    def _type(self, step):
        if missing := keymap.typing(step.text)[1]:
            raise PhoneError("NOT_TYPED", f"nothing was typed: this keyboard has no {' '.join(missing)}")
        if not self.focus:
            raise PhoneError("NOT_TYPED", "nothing has changed, so no text field is active: tap it first")
        shown = self.corrects.get(step.text, step.text)
        self.type(shown)
        return f"typed, but there it says «{shown}»" if step.text in self.corrects else ""

    def type(self, words):
        self.log.append(f"type {words}")
        if self.focus:
            name = self.focus
            self.later(lambda: self.fields.__setitem__(name, self.fields.get(name, "") + words))

    def _clear(self, step):
        self.log.append("clear")
        self.later(lambda: self.fields.pop(self.focus, None))

    def _key(self, step):
        self.log.append(f"key {step.text}")
        if step.text == "enter" and self.focus:
            self.go(next(t.to for t in self.pages[self.name].things if t.text == self.focus))

    def _scroll(self, step):
        self.log.append(step.source)
        return self.move((1 if step.text == "down" else -1) * step.numbers[0] * PAGE)

    def move(self, by):
        self.things()
        to, here = max(min(self.offset + by, self.length - 800), 0), self.pages[self.name]
        if to != self.offset:
            self.later(lambda: setattr(self, "offset", to))
        elif here.sheet and by < 0:
            self.log.append("the sheet is gone")
            self.go(here.back)
        else:
            return f"this is the {'end' if by > 0 else 'top'} of the page"
        return ""

    def _swipe(self, step):
        x1, y1, x2, y2 = step.numbers
        self.log.append(f"swipe {x1:.0f} {y1:.0f} {x2:.0f} {y2:.0f}")
        if abs(y2 - y1) > abs(x2 - x1):
            self.move(y1 - y2)

    def _wait(self, step):
        self.clock.sleep(step.numbers[0])

    def _read(self, step):
        return " ".join(e.text for e in self._now().elements if e.text and e.y > 50)


# ---------- A person at the window of the app ----------


class Hand:
    """Uses the phone live, while a recorder listens. Everything takes the time a person needs."""

    def __init__(self, phone, recorder, layout="ch"):
        self.phone, self.recorder, self.layout = phone, recorder, layout

    def tell(self, cmd, **more):
        """An event of the control port. It comes with the last screen, no matter whether that is still moving."""
        self.recorder.input({"event": "input", "who": "human", "t": self.phone.clock.now, "cmd": cmd, **more}, self.phone._now())

    def finger(self, phase, x=None, y=None, n=1):
        place = {} if x is None else {"x": round(x * 10_000 / WIDTH), "y": round(y * 10_000 / HEIGHT)}
        self.tell("finger", id=n, phase=phase, **place)

    def wait(self, seconds):
        until = self.phone.clock.now + seconds
        while self.phone.clock.now < until:
            self.phone.clock.sleep(min(until - self.phone.clock.now, 0.25))
            self.phone.tick()

    def find(self, what):
        return next(e for e in self.phone._now().elements if what in (e.text, e.text.split(": ")[0]))

    def home(self):
        self.tell("consumer", usage="home")
        self.phone.go("home")
        self.wait(1)

    def tap(self, what, dx=0.0, dy=0.0, hold=0.09, then=1.5):
        """what: a text on the screen or a point."""
        x, y = what if isinstance(what, tuple) else (self.find(what).x + dx, self.find(what).y + dy)
        self.finger("down", x, y)
        self.wait(hold)
        self.finger("up")  # the window sends no place with it
        self.phone.touch(x, y, "hold" if hold > 0.5 else "tap")
        self.wait(then)

    def move(self, x1, y1, x2, y2, seconds=0.5, rest=0.0, before=0.0, does="", then=1.5):
        """One finger from here to there. before and rest: how long it stays at the start and at the end. does: the step that the phone takes it for."""
        self.finger("down", x1, y1)
        for _ in range(round(before / 0.25)):  # the window repeats the place of a resting finger
            self.wait(0.25)
            self.finger("move", x1, y1)
        n = max(round(seconds / 0.016), 2)
        for i in range(1, n + 1):
            self.wait(seconds / n)
            self.finger("move", x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n)
        for _ in range(round(rest / 0.25)):
            self.wait(0.25)
            self.finger("move", x2, y2)
        self.finger("up", x2, y2)
        self.phone.do(parse(does or f"swipe {x1} {y1} {x2} {y2}")[0])
        self.wait(then)

    def wheel(self, by, x=250, y=540, then=1.5):
        """The wheel of the mouse moves the page by so many units, as the window of the app does it: at the edge of the glass
        the other finger is set down before the first one is lifted, and at the end the finger rests, with a tremble."""
        n, left = 1, by + math.copysign(0.012 * HEIGHT, by)  # iOS ignores the first bit of a movement
        self.finger("down", x, y)
        while True:
            end = min(max(y - left, 0.08 * HEIGHT), 0.92 * HEIGHT)
            for i in range(1, (steps := math.ceil(abs(end - y) / 12)) + 1):
                self.wait(0.008)
                self.finger("move", x, y + (end - y) * i / steps, n)
            left -= y - end
            if abs(left) < 1:
                break
            y = (0.9 if left > 0 else 0.1) * HEIGHT
            self.finger("down", x, y, 3 - n)
            self.wait(0.032)
            self.finger("up", x, end, n)
            n = 3 - n
        for i in range(9):
            self.wait(0.016)
            self.finger("move", x, end - 0.4 * (i % 2), n)
        self.finger("up", x, end, n)
        self.phone.move(by)
        self.wait(then)

    def pinch(self, factor, x=250, y=540, then=1.5):
        """Ctrl and the wheel: two fingers around the pointer, apart or together."""
        half = 90 if factor > 1 else 260
        for i in range(21):
            far = half * factor ** (i / 20)
            for n, side in (1, -1), (2, 1):
                self.finger("move" if i else "down", x + side * 0.4 * far, y - side * 0.9 * far, n)
            self.wait(0.008)
        for n in 1, 2:
            self.finger("up", n=n)
        self.wait(then)

    def press(self, code, mods=0, hold=0.05):
        """One key, without any effect on the phone."""
        self.tell("keys", mods=mods, down=[code])
        self.wait(hold)
        self.tell("keys")  # everything is up
        self.wait(0.05)

    def key(self, name, mods=0, hold=0.05):
        """A key without a character. How many letters a held backspace takes is up to the phone."""
        self.press(keymap.NAMED[name], mods, hold)
        fields, focus, n = self.phone.fields, self.phone.focus, 1 + max(int((hold - 0.45) * 10), 0)
        if name == "backspace":
            self.phone.later(lambda: fields.__setitem__(focus, fields.get(focus, "")[:-n]))
        else:
            self.phone.do(parse(f"key {name}")[0])

    def write(self, words, then=1.5):
        """Letter by letter on the keyboard of the PC, as codes of the keys."""
        table, dead = keymap.LAYOUTS[self.layout]
        for c in words:
            for code, mods in [table[c]] if c in table else dead[c]:
                self.press(code, mods)
        self.phone.type(words)
        self.wait(then)


# ---------- Real text recognition ----------


def windows_ocr(image):
    """The words that Windows reads from the picture, with their middles."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine

    engine, scale = OcrEngine.try_create_from_user_profile_languages(), 2
    big = image.resize((image.width * scale, image.height * scale), Image.Resampling.LANCZOS)
    r, g, b = big.split()
    bitmap = SoftwareBitmap(BitmapPixelFormat.BGRA8, big.width, big.height, BitmapAlphaMode.PREMULTIPLIED)
    bitmap.copy_from_buffer(Image.merge("RGBA", (b, g, r, Image.new("L", big.size, 255))).tobytes())
    work = engine.recognize_async(bitmap)
    work.wait(60)
    result, (x0, y0) = work.get_results(), (big.width / 2, big.height / 2)
    turn = cmath.rect(1 / scale, math.radians(result.text_angle or 0))  # with little text Windows takes the page for a slanted one and turns it
    out = []
    for word in (word for line in result.lines for word in line.words):
        box = word.bounding_rect
        there = complex(box.x + box.width / 2 - x0, box.y + box.height / 2 - y0) * turn + complex(x0, y0) / scale
        out.append((there.real, there.imag, word.text))
    return out
