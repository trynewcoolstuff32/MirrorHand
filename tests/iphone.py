# SPDX-License-Identifier: FSL-1.1-MIT
"""A drawn iPhone for tests, the only thing in them that is not real.

It reads the reports of keyboard and touch screen as iOS does, shows its pages as pictures in shared memory, and takes
the times measured on an iPhone: 20 ms until a report counts, 80 ms until its picture is here, pages that slide in for
400 ms, lists that roll on after a quick swipe and give a little at their ends, apps that show an empty page while they
start, a search that is deaf for a moment after it was closed, still shows its last text when it opens and marks that a
moment later, a key that counts again and again if it is held. Its places are those of an iPhone 14 Plus; another model
shows the same points on a screen of its own size.
"""

import asyncio
import contextlib
import ctypes
import math
import threading
import time
from collections import deque
from functools import cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from mirrorhand import devices, keymap
from mirrorhand.frames import Publisher
from mirrorhand.hands import TOP

HIGH = 1440  # pixels
K = 666 / 500  # pixels for each unit on the usual one, and its height in units
H = HIGH / K
ROW, FIRST = 56, 150  # height of a row, upper edge of the first one
REPORT, PICTURE = 0.02, 0.08  # s
GLASS = 1 / 60  # s; of all places of a finger within this time an app hears only the last one
FASTEST = 5000  # units/s of a page that was thrown
STARTS = 12  # units; a page follows a finger from the first place on that is further away than this. What came before is lost
NEAR = 82  # so far from a button a finger may lift and still press it
SLIDE, FADE, START = 0.4, 0.3, 0.6  # s: next page, another app, an app that has to load
SPRING = 0.08  # s; in this time a page that was pulled beyond its end comes back by two thirds
DEAF = 0.15  # s after the search has faded away
MARKS = 0.1  # s after the search has begun to open: from now on the next letter replaces its last text, and all letters typed before
LONG = 0.5  # s; a finger that rests for so long picks a row up or opens a menu, a key that is held for so long counts again
AGAIN = 0.1  # s until it counts once more
LOWER = 52  # units; so much lower stands what the search has found if its field is at the top
APPS = ["Settings", "Notes", "Shop", "Photos", "Clock", "Music", "Books", "Contacts"]  # on the home screen
MORE = ["Wetter", "Google Maps", "Chess", "Chess Clock", "Safari", "Cinema", "Trailers", "Timer", "Slow", "X"]  # only the search finds them
STORE = {"Threema": "CHF 6"}  # not installed, but the search offers them from the App Store
FOUND_AS = {"Wetter": "weather"}  # Apple's own apps are found by their English name too
LATER = ["Calculator"]  # its time is up: the first hit is a page of the settings, the app itself stands in a list with an hourglass
SETTINGS = "Settings"  # has its own search field at the lower edge
FILMS = {"Cinema": (0, 1), "Trailers": (.12, .4)}  # app: where a film runs, from and to in shares of the height
GUARDED = "Protection"  # a switch that is on and asks before it is turned off
QUESTION = "Chess cannot be installed", "", "Keep", "Delete"  # what it asks: title, text, left and right button
LISTS = {  # page: rows of (label, what it shows on the right or where it leads)
    "Settings": [("Airplane Mode", "switch"), ("Wi-Fi", "Home network"), ("Bluetooth", "On"), ("Mobile Data", ""), ("Notifications", ""), ("Sounds", ""),
                 ("Focus", ""), ("Screen Time", ""), ("General", ""), ("Control Center", ""), ("Display and Brightness", ""), ("Wallpaper", ""),
                 ("Battery", "87 %"), ("Privacy and Security", ""), ("App Store", ""), ("Wallet", ""), ("Passwords", ""), ("Mail", ""), ("Contacts", ""),
                 ("Calendar", ""), ("Reminders", ""), ("Developer", "")],
    "Wi-Fi": [("Wi-Fi enabled", "switch"), ("Home network", "Connected"), ("Guest network", ""), ("Coffee House", "")],
    "General": [("About", ""), ("Software Update", ""), ("AirDrop", ""), ("Keyboard", ""), ("Edit", ""), ("Edit", ""), (GUARDED, "switch")],
    "Battery": [("Low Power Mode", "switch"), ("Battery Health", "Normal")],
    "Shop": [("Headphones", "CHF 49"), ("Loudspeaker", "CHF 99"), ("Terms", ""), ("Buy", "button"), ("Delete account", "button")],
    "Terms": [(f"Paragraph {i}", "") for i in range(1, 41)],
    "Trailers": [("", "")] * 5 + [("Play", ""), ("Next film", ""), ("Cast", "")],
    "Slow": [("First", ""), ("Second", ""), ("Third", "")],
    "Contacts": [("Anna Example", ""), ("Mobile", "+41 79 000 01 23"), ("Mail", "anna@example.com"), ("Birthday", "1 May")],
    "Music": [("Playlist", ""), ("Now playing", "")],
    "Now playing": [("Next song", "")],
    "Reminders": [("Milk", ""), ("Bread", ""), ("Eggs", ""), ("Tea", "")],
    "Share": [("", "")] * 4 + [("Copy", ""), ("Print", "")],
    "Empty": [],
    "Draft": [("To", "Anna"), ("Subject", "Lunch")],
    "Feed": [(f"Post {i}", f"{i} likes") for i in range(1, 401)],
    "Story": [],
}
WORDS = ["river", "stone", "garden", "window", "morning", "paper", "bridge", "letter", "summer", "engine", "silver", "market", "forest", "kitchen", "planet",
         "mirror", "harbour", "pencil", "winter", "candle", "ladder", "pocket", "basket", "button", "corner", "island"]
STORY = [f"Part {n}: " + " ".join(f"the {WORDS[(7 * n + 5 * i + i // 26) % 26]} and" for i in range(size)) + f" so part {n} is over."
         for n, size in enumerate((9, 24, 5, 120, 14, 30, 8, 60, 3, 40), 1)]  # the fourth is higher than what two screens in a row both show
LINE = 25  # units from one line to the next
TABS = {"Story": ("Today", "Library", "Profile")}  # names in a bar at the lower edge that stays while the page moves
SHEETS = {"Terms"}  # slide in from below and close when they are pulled down at their top
COVERS = {"Now playing", "Draft"}  # only a symbol of their own at the top left leads back, or something else happens
TRASH = "\ue74d"  # at the top left of «Draft», in the font of Windows for symbols
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
WHEELS = {  # page: its wheels from left to right, each with its texts and whether it goes on from the start behind its end
    "Alarm": [([f"{h:02}" for h in range(24)], True), ([f"{m:02}" for m in range(60)], True)],
    "Reminder": [([str(h or 12) for h in range(12)], True), ([f"{m:02}" for m in range(0, 60, 5)], True), (["AM", "PM"], False)],
    "Birthday": [([str(d) for d in range(1, 32)], True), (MONTHS, True), ([str(y) for y in range(1900, 2031)], False)],
    "Countdown": [([str(h) for h in range(24)], False), ([str(m) for m in range(60)], True), ([str(s) for s in range(60)], True)],
    "Country": [(["Austria", "Belgium", "Croatia", "Denmark", "Estonia", "Finland", "France", "Germany", "Greece", "Hungary", "Iceland", "Ireland", "Italy",
                  "Latvia", "Luxembourg", "Malta", "Norway", "Poland", "Portugal", "Spain", "Sweden", "Switzerland"], False)],
}
UNITS = {"Countdown": ("hours", "min", "sec")}  # stand beside the chosen row and do not turn
AXIS, NOTCH, DRUM = 420, 37.4, 126  # units: middle of the wheels, from one row to the next, and radius of the drum that iOS paints them on
CARD, APART, UNDER = .64, 200, 190  # in the app switcher: size of a card, units from one to the next, and its upper edge
TARGETS = ["AirDrop", "Messages", "Mail", "Notes", "Chess"]  # of «Share»: icons of apps, closer to each other than on the home screen
BARE = {"Safari", "Share", "Empty"}  # nothing at the top leads back, only the swipe from the edge
TURNS = {"Safari", "Terms", "Reminders", "Photos", "Shop", "Cinema"}  # these apps turn with the iPhone. All others and the home screen stay upright
DOT = 35  # units; radius of the dot of AssistiveTouch
# Its menu: what is written there, how far from its middle, and what it leads to. Measured are those of «rotate», and in the others «Device» and
# the two of the upper row of «device». The rest is made up
MENUS = {
    "main": [("Notification Center", 0, -124, ""), ("Device", 102, -4, "device"), ("Control Center", 52, 116, ""), ("Home", -50, 116, ""),
             ("Siri", -102, -4, "")],
    "device": [("Lock Screen", -50, -124, "lock"), ("Rotate Screen", 52, -124, "rotate"), ("More", 52, 116, ""), ("Volume Up", 102, -4, ""),
               ("Volume Down", -102, -4, "")],
    "rotate": [("Portrait", 0, -118, "upright"), ("Left", -102, 0, "left"), ("Right", 106, 0, "right"), ("Upside Down", 0, 100, "")],
}
GERMAN = {"Notification Center": "Mitteilungszentrale", "Device": "Gerät", "Control Center": "Kontrollzentrum", "Lock Screen": "Bildschirm sperren",
          "Rotate Screen": "Bildschirm drehen", "More": "Mehr", "Volume Up": "Lauter", "Volume Down": "Leiser", "Portrait": "Hochformat", "Left": "Links",
          "Right": "Rechts", "Upside Down": "Umgedreht"}


@cache
def font(pixels, bold=False):
    return ImageFont.truetype(rf"C:\Windows\Fonts\{'segoeuib' if bold else 'segoeui'}.ttf", pixels)


@cache
def _noise(w, h):
    """What a film shows: large spots, no letters."""
    spots = np.random.default_rng(1).integers(0, 255, (h // 60 + 2, w // 60 + 2, 3), np.uint8)
    return np.asarray(Image.fromarray(spots).resize((w, h), Image.Resampling.BICUBIC))


def ease(p):
    return 1 - (1 - min(max(p, 0), 1)) ** 3


class IPhone:
    def __init__(self, fps=30, layout="ch", model="iPhone14,8", told=True, clock=None):
        """told: the receiver knows the model. clock: of tests/clock.py, else it goes by the real time in a thread of its own."""
        across, down = devices.MODELS[model].displays[0].points
        self.upright = round(HIGH * across / down), HIGH
        self.k = self.upright[0] / 500 * devices.MEASURED / across  # pixels for each unit
        self.points = np.zeros((*self.upright[::-1], 4), np.uint8)  # the picture as it is sent
        self.fps, self.publisher = fps, Publisher()
        self.publisher.tell(name="iPhone", model=model if told else "")
        table, dead = keymap.LAYOUTS[layout]
        self.chars = {(code, mods): c for c, (code, mods) in table.items()}
        self.accented = {tuple(way): c for c, way in dead.items()}  # (accent, letter): what the two keys make
        self.lock, self.stopping = threading.RLock(), threading.Event()
        self.reset()
        if clock:
            self.end = clock.every(1 / fps, self._tick)
        else:
            thread = threading.Thread(target=self._run, daemon=True)
            thread.start()
            self.end = lambda: (self.stopping.set(), thread.join(5))

    @property
    def lies(self):
        """«left» or «right» if what is in front lies on that side."""
        return self.turned if self.page in TURNS and self.search is None and self._loaded() else ""

    @property
    def size(self):
        """Of the picture, across and down."""
        return self.upright[::-1] if self.lies else self.upright

    @property
    def w(self):
        return self.size[0] / self.k

    @property
    def h(self):
        return self.size[1] / self.k

    def reset(self):
        """As it was at the beginning, for the next test."""
        with self.lock:
            self._reset()

    def _reset(self):
        self.page, self.below, self.search = "Home", [], None  # search: what is in its field, None if it is closed
        self.selected = False  # what is in the field will be replaced by the next letter
        self.sought, self.marks = "", None  # the last text of the search, and when it will be marked
        self.top = 0  # where the middle of the search field is if it is not at the lower edge
        self.asks = ()  # the question in front of everything, such as QUESTION; until it is answered no key does anything
        self.address, self.typing = "example.com", False  # of Safari, and whether its field takes the keys
        self.board = False  # the keyboard on the screen. It stays away as long as a real one is connected, unless somebody asks for it
        self.clipboard = ""
        self.chat = False  # what is written in Notes is sent by Enter alone, as in a chat
        self.partner, self.hint, self.keys = "Anna Example", "", False  # of the page «Chat»: its title, the small line below it, whether it shows a keyboard
        self.talk = ["Are you coming tonight?", "I will bring a cake"]  # what was said there so far; «…»: the other one is typing
        self.letter = ["To: anna@example.com", "Cc: ben@example.com", "Subject: Holidays", "Dear Anna, see you in June"]
        self.bill = [("Total", "CHF 48.00"), ("Headphones", "1"), ("Color", "Black"), ("Address", "Home"), ("Delivery", "Friday"), ("Gift", "No"),
                     ("Buy now", "button")]  # of the page «Checkout»: the price stands far above the button
        self.banner, self.time = (), "9:41"  # a notification in front of everything: (title, text)
        self.corrects = {}  # words that it replaces by itself as soon as a space comes behind them
        self.zoom = 1  # of the page «Photos»
        self.menu = None  # the app whose menu is open on the home screen
        self.cards, self.moved, self.lifts = {}, 0.0, ("", 0.0)  # app: its last page, the oldest first; how far they were moved; the one on the finger
        self.clings, self.mixes = 0, False  # so many cards come back although they were thrown; the finger takes the one beside it
        self.wheels = {page: [0.0] * len(wheels) for page, wheels in WHEELS.items()}  # which row stands in the middle
        self.rusty = False  # they do not turn
        self.order = [label for label, _ in LISTS["Reminders"]]
        self.picked = None  # the row that hangs on the finger
        self.numb = 0  # so many touches get lost
        self.loses, self.whole = 0, True  # so many texts lose their third letter, as now and then on a busy PC; whether this one still has it
        self.stiff = 0  # so many swipes on a list do nothing, as sometimes the first one on a fresh page
        self.sleepy = 0.0  # s that the first reports of each touch take: then they arrive together
        self.jam = 0.0  # s that the next report takes which lets a key or a finger go, as on a busy PC. Those behind it have to wait
        self.slips = 0  # so many swipes from the edge do not lead back: the page slides away and returns
        self.loads = 0.0  # s in which the app «Slow» shows nothing but a spinner
        self.switches = {"Airplane Mode": False, "Wi-Fi enabled": True, "Low Power Mode": False}
        self.notes, self.focus = "", False
        self.pale = False  # a marking in light yellow, which hardly differs from the page
        self.offset, self.speed = {}, 0.0  # units, units/s
        self.finger = None  # (time, x, y) where it went down
        self.trail, self.dragging, self.idle = deque(maxlen=40), False, False  # idle: this swipe does nothing
        self.log = []  # what a person would tell: ("tap", "Wi-Fi"), ("type", "a")
        self.started = {}  # app: when, for its empty first page
        self.move = None  # (kind, start, length, picture before)
        self.stall, self.dead = 0.0, False  # until when no picture leaves; ignores every report
        self.locked = False  # it sends no picture at all
        self.turned = ""  # the side to which the iPhone was turned, by hand or over the menu
        self.assistive, self.german, self.wraps = False, False, True  # AssistiveTouch is on; language of its menu; whether its names take two lines
        self.dot, self.faint = (460, 540), 1.0  # middle of its dot, on an upright iPhone 14 Plus, and how much of it covers what lies behind
        self.opened, self.held, self.stays = "", False, False  # the page of its menu; the finger belongs to it; it stays open after turning
        self.video = ()  # pixels across and down of the video that the app in front sends instead of the screen, as if this PC were a television
        self.films = {}  # app: pixels of the video with which it begins
        self.quiet, self.last = False, None  # sends no picture that equals the last one
        self.deaf = self.homed = self.tapped = 0.0  # until when the search does not open; when Home was last pressed; when it was last touched
        self.apart = []  # distances of two fingers
        self.down, self.mods, self.again = (), 0, 0.0  # keys that are down, and when they count once more
        self.accent = None  # a key that waits for its letter
        self.free, self.pressed = 0.0, {}  # when the radio is free again; kind of report: whether the last one has pressed something
        self.todo, self.shown = deque(), deque()
        self.drawn = None, None  # what the last picture depended on, and that picture
        self.before, self.width = time.perf_counter(), 0  # for which width the story was wrapped

    def close(self):
        self.end()
        self.publisher.close()

    # Reports

    async def send(self, kind, data):
        now, before, self.pressed[kind] = time.perf_counter(), self.pressed.get(kind), any(data[2:]) if kind == "keys" else bool(data[0])
        if self.jam and before and not self.pressed[kind]:
            self.free, self.jam = now + self.jam, 0.0
        if self.sleepy and kind == "touch" and self.pressed[kind] and not before:
            self.free = now + self.sleepy
        self.todo.append((max(now, self.free) + REPORT, kind, bytes(data)))  # before it waits: those that wait together would wake in any order
        if self.free > now:
            await asyncio.sleep(self.free - now)

    def _take(self, kind, data):
        if self.dead:
            return
        if kind == "consumer":
            if data[0] == 0x40:
                self._home()
            elif int.from_bytes(data, "little") == 0x1AE and self._text() is not None:
                self.board = not self.board
        elif kind == "keys":
            codes = tuple(c for c in data[2:] if c)
            for code in codes:
                if code not in self.down:
                    self.again = time.perf_counter() + LONG
                    self._press(data[0], code)
            self.down, self.mods = codes, data[0]
        else:
            def place(i):
                """The touch screen keeps the grid of the upright iPhone."""
                x, y = (int.from_bytes(data[j: j + 2], "little") / TOP for j in (i + 2, i + 4))
                x, y = {"": (x, y), "left": (1 - y, x), "right": (y, 1 - x)}[self.lies]
                return x * self.w, y * self.h

            fingers = [(data[i], *place(i)) for i in range(0, data[12] * 6, 6)]
            if len(fingers) == 2 and all(f[0] for f in fingers):
                self.apart.append(math.hypot(fingers[0][1] - fingers[1][1], fingers[0][2] - fingers[1][2]))
            elif self.apart:
                if not fingers:
                    out = self.apart[-1] > self.apart[0]
                    self.log.append(("pinch", "out" if out else "in"))
                    self.apart = []
                    if self.page == "Photos":
                        self._zoom(1 + out)
            elif fingers:
                self._touch(*fingers[0])

    def _press(self, mods, code):
        if self.asks or self.assistive and mods:
            return
        if mods & keymap.CMD:
            if code == keymap.NAMED["space"]:
                now = time.perf_counter()
                if self.search is None and now < self.deaf:
                    return
                self._change("fade")
                self.deaf = now + FADE + DEAF
                self.selected, self.marks = False, now + MARKS
                self.search = self.sought if self.search is None else None
            elif code == 0x0B:  # H
                self._home()
            elif code == 0x04:  # A
                self.selected = bool(self.order if self._text() is None and self.page == "Reminders" else self._text())
            elif code == 0x19 and self._text() is not None:  # V
                self._write(("" if self.selected else self._text()) + self.clipboard)
            elif code == 0x0F and self.page == "Safari" and self.search is None and self._loaded():  # L
                self._take_address()
            return
        text = self._text()
        if text is None and self.selected and code == keymap.NAMED["backspace"]:
            self.order, self.selected = [], False  # a list whose rows are marked
        elif text is None:
            self.log.append(("lost", self.chars.get((code, mods), "?")))
        elif code == keymap.NAMED["enter"]:
            self._enter(mods)
        elif code == keymap.NAMED["esc"]:
            self._escape()
        elif code == keymap.NAMED["backspace"]:
            self._write("" if self.selected else text[:-1])
        elif code and self.accent is None and any(accent == (code, mods) for accent, _ in self.accented):
            self.accent = code, mods
        elif code:
            self.whole = self.whole or self.selected or not text
            if self.loses and self.whole and len(text) == 2 and not self.selected:
                self.loses, self.whole = self.loses - 1, False
                return
            letter, self.accent = self.accented.get((self.accent, (code, mods))) or self.chars.get((code, mods), ""), None
            self._write(self._corrected(("" if self.selected else text) + letter))

    def _text(self):
        """What stands in the active field, None if no field is active."""
        return self.search if self.search is not None else self.address if self.typing else self.notes if self.focus else None

    def _write(self, text):
        self.selected = False
        if self.search is not None:
            self.search = self.sought = text
        elif self.typing:
            self.address = text
        else:
            self.notes = text

    def _corrected(self, text):
        before, _, word = text[:-1].rpartition(" ")
        return f"{before} {self.corrects[word]} ".lstrip() if text.endswith(" ") and word in self.corrects else text

    def _enter(self, mods):
        if self.search is not None:
            hits = self._hits()
            if hits:
                self._start(hits[0])
        elif self.typing:
            self._change("fade")
            self.typing = self.selected = False
            self.log.append(("load", self.address))
        elif self.chat and not mods & keymap.SHIFT:
            self.log.append(("sent", self.notes))
            self._write("")
        elif self.page == "Chat" and not mods & keymap.SHIFT:
            self._send()
        else:
            self._write(self.notes + "\n")

    def _send(self):
        """What is written goes to whoever the page belongs to now."""
        self.log.append(("sent", f"{self.partner}: {self.notes}"))
        self._write("")

    def _escape(self):
        """Empties the search first, the second time it closes it."""
        if self.search:
            self._write("")
        elif self.search is not None:
            self._change("fade")
            self.search, self.deaf = None, time.perf_counter() + FADE + DEAF
        self.typing = False

    def _place_of_dot(self):
        """On its side it stands at the same edge, a little further in because of the camera."""
        x, y = self.dot
        return (self.w - 79 if x > 250 else 79, y * self.h / (self.upright[1] / self.k)) if self.lies else (x, y)

    def _middle_of_menu(self):
        return self.w / 2, min(max(self._place_of_dot()[1], 190), self.h - 190)

    def _assisted(self, down, x, y):
        """Whether this finger belongs to the dot or its menu, and what it does there."""
        if not self.assistive:
            return False
        if self.finger is None:
            self.held, self.dragging = down and bool(self.opened or math.dist(self._place_of_dot(), (x, y)) <= DOT), False
        if not self.held:
            return False
        if down:
            self.finger = self.finger or (time.perf_counter(), x, y, False)
            if not self.opened and (self.dragging or math.dist(self.finger[1:3], (x, y)) > STARTS):
                self.dragging, high = True, self.upright[1] / self.k
                self.dot = self.dot[0], min(max(y * high / self.h, 80), high - 80)
            return True
        self.finger, moved, self.dragging = None, self.dragging, False
        if self.opened:
            middle = self._middle_of_menu()
            _, _, _, goes = next((e for e in MENUS[self.opened] if max(abs(middle[0] + e[1] - x), abs(middle[1] + e[2] - y)) < 45), (0, 0, 0, ""))
            inside = max(abs(x - middle[0]), abs(y - middle[1])) < 172
            self.log.append(("menu", goes or ("nothing" if inside else "closed")))
            if goes in ("left", "right", "upright"):
                self.turn("" if goes == "upright" else goes)
                self.opened = self.opened if self.stays else ""
            elif goes == "lock":
                self.locked = True
            else:
                self.opened = goes or (self.opened if inside else "")
        elif not moved:
            self.opened = "main"
        return True

    def turn(self, side):
        """By hand or over the menu."""
        self._change("turn")
        self.turned = side

    def _touch(self, down, x, y):
        if self._assisted(down, x, y):
            return
        if self.page == "Open apps" and self.search is None:
            self._on_cards(down, x, y)
            return
        if self.page in WHEELS and self.search is None and self._on_wheels(down, x, y):
            return
        now = time.perf_counter()
        if self.finger is None:
            if down:
                self.finger, self.dragging = (now, x, y, abs(self.speed) > 40), False
                self.speed = 0.0
                self.trail.clear()
                self.trail.append((now, y))
            return
        began, x0, y0, rolling = self.finger
        if down:
            if not self.dragging and math.hypot(x - x0, y - y0) > STARTS:
                self.dragging = True
                self.trail.append((now, y))
                self.idle, self.stiff = self.stiff > 0, max(self.stiff - 1, 0)
                if self.page == "Reminders" and now - began >= LONG:
                    self.picked = self._row(y0)
            if self.dragging and not self.idle and self.picked is None and self.page in LISTS and self.search is None:
                self._scroll(self.trail[-1][1] - y)
            self.trail.append((now, y))
            return
        self.finger = None
        if self.picked:
            to, self.picked, name = self._row(y), None, self.picked
            if to:
                self.log.append(("drag", name, to))
                place = self.order.index(to)
                self.order.remove(name)
                self.order.insert(place, name)
        elif self.dragging and (button := self._still_on(x0, y0, x, y)):
            self._tap(*button, now - began)
        elif self.dragging:
            old = next(((t, v) for t, v in self.trail if now - t < 0.06), None)
            if x0 < 5 and x - x0 > 100:
                if self.page in SHEETS | COVERS:
                    pass
                elif self.slips and self.below:
                    self.slips -= 1
                    self._change("slip")
                else:
                    self._back()
            elif self.page in SHEETS and self.offset.get(self.page, 0) < -40:
                self.log.append(("closed", self.page))
                self._back()
            elif self.page == "Home" and self.search is None and not self.asks and y - y0 > 100:  # a swipe down opens the search
                self._change("fade")
                self.search = self.sought
            elif old and now - old[0] > 0.005 and self.page in LISTS and not self.idle:
                self.speed = (old[1] - y) / (now - old[0])
                self.speed = 0 if abs(self.speed) < 60 else min(max(self.speed, -FASTEST), FASTEST)
        elif rolling:
            self.log.append(("stops rolling", ""))
        else:
            self._tap(x, y, now - began)

    def _columns(self):
        """The middle of each wheel."""
        count = len(WHEELS[self.page])
        return [self.w / 2 + 125 * (i - (count - 1) / 2) for i in range(count)]

    def shows(self, page):
        return [texts[round(at) % len(texts)] for (texts, _), at in zip(WHEELS[page], self.wheels[page], strict=True)]

    def _on_wheels(self, down, x, y):
        """Whether this finger belongs to a wheel. It turns with the finger, rolls on if it was thrown, and stops at a row."""
        now, state = time.perf_counter(), self.wheels[self.page]
        if self.finger is None:
            i = next((i for i, middle in enumerate(self._columns()) if abs(x - middle) < 60 and abs(y - AXIS) < DRUM), None)
            if not down or i is None:
                return False
            self.finger, self.dragging = (now, x, y, i, state[i]), False
            self.trail.clear()
        if len(self.finger) != 5:
            return False
        _, _, y0, i, at = self.finger
        texts, around = WHEELS[self.page][i]
        if down:
            if not self.dragging and abs(y - y0) > STARTS:  # it follows from here on
                self.dragging, y0, self.finger = True, y, (*self.finger[:2], y, i, at)
            self.trail.append((now, y))
            if self.dragging and not self.rusty:
                state[i] = at - (y - y0) / NOTCH if around else min(max(at - (y - y0) / NOTCH, -.4), len(texts) - .6)
            return True
        old = next(((t, v) for t, v in self.trail if now - t < 0.06), (now, y))
        speed = (old[1] - y) / (now - old[0]) if now - old[0] > .005 else 0
        self.finger, goal = None, round(state[i] + (speed * .3 / NOTCH if abs(speed) > 60 else 0))
        self.log.append(("wheel", i) if self.dragging else ("tap", f"wheel {i}"))
        self._change("fade")
        state[i] = goal % len(texts) if around else min(max(goal, 0), len(texts) - 1)
        return True

    def _draw_wheels(self, text, box):
        box(20, AXIS - NOTCH / 2, self.w - 20, AXIS + NOTCH / 2, "#ececee", 9)
        for x, unit in zip(self._columns(), UNITS.get(self.page, ()), strict=False):
            text(x + 20, AXIS, unit, 17, bold=True)
        for x, (texts, around), at in zip(self._columns(), WHEELS[self.page], self.wheels[self.page], strict=True):
            for row in range(round(at) - 4, round(at) + 5):
                turn = (row - at) * NOTCH / DRUM
                if abs(turn) < 1.35 and (around or 0 <= row < len(texts)):
                    far = min(abs(row - at), 4)
                    grey = round(min(255, 0 if far < .5 else 120 + 32 * far))
                    text(x, AXIS + DRUM * math.sin(turn), texts[row % len(texts)], 23 * math.cos(turn), (grey,) * 3, anchor="mm")

    def _lefts(self):
        """[(app, left edge of its card)] in the app switcher, from the last one used to the oldest."""
        return [(app, 140 - APART * i + self.moved) for i, app in enumerate(reversed(self.cards))]

    def _on_cards(self, down, x, y):
        now = time.perf_counter()
        if self.finger is None:
            if down:
                self.dragging, there = "", [app for app, left in self._lefts() if left <= x <= left + CARD * self.w and y >= UNDER]
                self.finger = now, x, y, (there[1 if self.mixes and len(there) > 1 else 0] if there else ""), self.moved
                self.trail.clear()
                self.trail.append((now, y))
            return
        _, x0, y0, app, moved = self.finger
        if down:
            if not self.dragging and math.hypot(x - x0, y - y0) > STARTS:
                self.dragging = "up" if abs(y - y0) > abs(x - x0) else "along"
            if self.dragging == "along":
                self.moved = min(max(moved + x - x0, 0), APART * (len(self.cards) - 1))
            elif self.dragging and app:
                self.lifts = app, min(y - y0, 0)
            self.trail.append((now, y))
            return
        self.finger, (_, high), self.lifts = None, self.lifts, ("", 0.0)
        old = next(((t, v) for t, v in self.trail if now - t < 0.06), (now, y))
        if self.dragging == "up" and app:
            self._change("fade")
            if (old[1] - y > 300 * (now - old[0]) or -high > .3 * self.h) and not self.clings:
                self.log.append(("closes", app))
                del self.cards[app]
                self.moved = min(self.moved, max(APART * (len(self.cards) - 1), 0))
                self.page = "Open apps" if self.cards else "Home"
            else:
                self.clings = max(self.clings - 1, 0)
                self.log.append(("puts back", app))
        elif not self.dragging and app:
            self._start(app)

    def _leave(self):
        """What is in front becomes the last card."""
        app = (self.below or [self.page])[0]
        if app not in ("Home", "Open apps"):
            page = Image.fromarray(self._draw())
            self.cards.pop(app, None)
            self.cards[app] = page.resize((round(page.width * CARD), round(page.height * CARD)), Image.Resampling.LANCZOS)

    def _row(self, y):
        """The row of the reminders at this height."""
        i = math.floor((y - FIRST) / ROW)
        return self.order[i] if 0 <= i < len(self.order) else None

    def _still_on(self, x0, y0, x, y):
        """The place of the button that a finger which has moved still presses: it began there and lifts not far from it, and no page went along."""
        if not self.lies or self.page in LISTS:
            return None
        return next(((x0, y0) for (a, b, c, d), _, act in self._spots()
                     if act and a <= x0 <= c and b <= y0 <= d and a - NEAR <= x <= c + NEAR and b - NEAR <= y <= d + NEAR), None)

    def _tap(self, x, y, seconds):
        if self.numb:
            self.numb -= 1
            self.log.append(("lost touch", ""))
            return
        if y < 46 and not self.lies:
            self._change("fade")
            self.offset[self.page] = 0
            return
        what, now = "tap" if seconds < LONG else "hold", time.perf_counter()
        name, act = next(((name, act) for (x0, y0, x1, y1), name, act in self._spots() if x0 <= x <= x1 and y0 <= y <= y1), ("", None))
        if self.page == "Photos" and what == "tap" and now - self.tapped < 0.35:
            self.log[-1] = "double", name
            self._zoom(3 - self.zoom)
            return
        self.tapped = now
        self.log.append((what, name))
        if self.menu:
            self._open_menu(None)
        elif self.page == "Home" and self.search is None and not self.asks and what == "hold":
            self._open_menu(name or None)
        elif act:
            act()

    # What it does

    def _change(self, kind):
        self.move = kind, time.perf_counter(), FADE if kind == "fade" else SLIDE, self._draw()

    def _go(self, page, kind="push"):
        if page != self.page and (page in LISTS or page in WHEELS or page in APPS + MORE + LATER):
            self._change("rise" if page in SHEETS else kind)
            self.below, self.page = ([*self.below, self.page] if kind == "push" else []), page
            self.focus = self.typing = False

    def _back(self):
        if self.below:
            self._change("pop")
            self.page, self.below, self.focus = self.below[-1], self.below[:-1], False

    def _open_menu(self, app):
        self._change("fade")
        self.menu = app

    def _zoom(self, zoom):
        if zoom != self.zoom:
            self._change("fade")
            self.zoom = zoom

    def _home(self):
        if self.assistive:
            return
        if self.menu:
            self._open_menu(None)
            return
        self._change("fade")
        self._leave()
        now, self.moved = time.perf_counter(), 0.0
        self.page, self.below, self.search, self.focus = "Open apps" if now - self.homed < 0.4 else "Home", [], None, False
        self.asks, self.video = (), ()
        self.homed = now

    def _start(self, app):
        self.log.append(("start", app))
        self._change("fade")
        self._leave()
        self._go(app, "fade")
        self.search, self.video = None, self.films.get(app, ())
        self.started[app] = time.perf_counter()

    def _loaded(self):
        """The app shows its content."""
        takes = {"Shop": START, "Safari": START, "Slow": self.loads}.get(self.page, 0)
        return time.perf_counter() - self.started.get(self.page, -math.inf) >= takes

    def _switch(self, name):
        self._change("fade")
        if name == GUARDED:
            self.asks = QUESTION
        else:
            self.switches[name] = not self.switches[name]

    def _end(self):
        """How far the page can be scrolled. A field that floats over it leaves room below the last row."""
        high = LINE * len(self._story()) if self.page == "Story" else ROW * len(self._rows())
        return max(0, FIRST + high + (110 if self.page == SETTINGS or self.page in TABS else 40) - self.h)

    def _story(self):
        """Its lines, with an empty one between two paragraphs."""
        if self.width != self.w:
            self.width, self.lines = self.w, [line for part in STORY for line in (*self._wrapped(part, self.w - 60), "")]
        return self.lines

    def _rows(self):
        lines = {"Reminders": self.order, "Letter": self.letter}.get(self.page)
        return [(line, "") for line in lines] if lines is not None else self.bill if self.page == "Checkout" else LISTS.get(self.page, ())

    def _scroll(self, by):
        """Beyond its ends the page follows the finger only a little, and a page that rolls stops there."""
        at, end = self.offset.get(self.page, 0), self._end()
        if self.finger:
            self.offset[self.page] = at + (by / 3 if not 0 <= at + by <= end else by)
        else:
            self.offset[self.page] = min(max(at + by, 0), end)

    def _hits(self):
        words = (self.search or "").lower().strip()
        return [a for a in APPS + MORE if words and (words in a.lower() or FOUND_AS.get(a, "").startswith(words))]

    def _offered(self):
        """The app that is not here, if it is sought."""
        words = (self.search or "").lower().strip()
        return next((a for a in STORE if words and a.lower().startswith(words)), "") if not self._hits() else ""

    def _suggested(self):
        """What people look for in the web, if no app has this name: with a letter too few that is often the name itself, at the height of the names."""
        words = (self.search or "").lower().strip()
        if not words or self._hits() or self._offered() or self._late():
            return []
        names = [a.lower() for a in APPS + MORE if all(c in rest for rest in [iter(a.lower())] for c in words)]
        return [(101 + 56 * i, line) for i, line in enumerate((words, f"{names[0]} online", names[0], f"{names[0]} rules"))] if names else []

    closed = ()  # the apps that Screen Time keeps closed: they have an hourglass in front of their names, and it is read like that

    def _late(self):
        """The app whose time is up, if it is sought."""
        words = (self.search or "").lower().strip()
        return next((a for a in LATER if words and a.lower().startswith(words)), "")

    def _offer(self):
        """What the field says behind the text: the name of the first hit, or only that it opens."""
        hits, words = self._hits(), (self.search or "").lower().strip()
        return " — Open" if self._late() or hits and words in hits[0].lower() else f" — {hits[0]}" if hits else ""

    def ask(self, *question):
        self._change("fade")
        self.asks = question

    def _focus(self):
        self.focus = True

    def _take_address(self):
        self.typing = self.selected = True

    def _spots(self):
        """[(box, name, action)] of everything that can be touched."""
        w, middle, down = self.w, self.w / 2, LOWER if self.top else 0
        if self.asks:
            return [((middle - 160, 580, middle - 10, 630), self.asks[2], self.ask), ((middle + 10, 580, middle + 160, 630), self.asks[3], self.ask)]
        if self.search is not None and self._late():
            return [((24, 118 + down, w - 24, 215 + down), "settings of the app", lambda: self._start("General")),
                    ((24, 400 + down, w - 24, 485 + down), self._late(), lambda: self._start(self._late()))]
        if self.search is not None and self._offered():
            return [((24, 118 + down, w - 24, 200 + down), "App Store", lambda: self._start("App Store"))]
        if self.search is not None:
            web = [((24, y - 28 + down, w - 24, y + 28 + down), "web", lambda: self._start("Safari")) for y, _ in self._suggested()]
            return web or [((x, 118 + down, x + 84, 225 + down), a, lambda a=a: self._start(a)) for x, a in self._tiles()]
        if self.page == "Home":
            return [((x, y, x + 75, y + 75), a, lambda a=a: self._start(a)) for x, y, a in self._icons()]
        spots = [((0, 50, 80, 100), "back" if self.page != "Draft" else "trash", self._back)] if self.below and self.page not in SHEETS | BARE else []
        if self.page == "Shop":
            spots.append(((w - 80, 50, w, 100), "chart", lambda: None))
        if self.page == "Share":
            spots += [((x, FIRST + 10, x + 75, FIRST + 85), f"share with {app}", lambda: None) for x, app in self._targets()]
        if self.page == "Cinema":
            spots.append(((middle - 100, 800, middle + 100, 860), "Skip intro", lambda: None))
        if self.page == "Notes":
            spots.append(((0, FIRST, w, self.h), "field", self._focus))
        if self.page == "Chat":
            spots.append(((w - 60, self._line() - 25, w, self._line() + 25), "arrow", self._send))
        if self.page == "Letter":
            spots.append(((w - 70, 50, w, 100), "arrow", lambda: self.log.append(("sent", self.letter[0]))))
        if self.page == "Safari" and self._loaded():
            spots.append(((60, self.h - 96, w - 60, self.h - 46), "address", self._take_address))
        top = FIRST - self.offset.get(self.page, 0)
        for i, (label, more) in enumerate(self._rows()):
            y = top + i * ROW
            if more == "switch":
                spots.append(((w - 110, y, w - 30, y + ROW), label, lambda n=label: self._switch(n)))
            elif label:
                spots.append(((24, y, w - 24, y + ROW), label, lambda n=label: self._go(n)))
        return spots

    def _icons(self):
        """[(left, top, name)] of the home screen."""
        return [(self.w * (.08 + i % 4 * .23), 110 + i // 4 * 130, app) for i, app in enumerate(APPS)]

    def _targets(self):
        return [(20 + 98 * i, app) for i, app in enumerate(TARGETS)]

    def _tiles(self):
        """[(left, name)] of what the search has found."""
        return [(45 + i * (self.w - 52) / 4, app) for i, app in enumerate(self._hits()[:4])]

    def _line(self):
        """Height of the line in which a message is written."""
        return self.h - (375 if self.keys else 60)

    # What it shows

    def _draw(self):
        """The current page as an array, without a transition and without what moves in it."""
        blink = self.focus and int(time.perf_counter() * 2) % 2
        state = (self.page, tuple(self.below), self.search, self.selected, self.asks, tuple(self.switches.values()), self.notes, blink, self._loaded(),
                 self.offset.get(self.page, 0), self.address, self.typing, self.sought, self.zoom, self.menu, *self.order,
                 self.size, *self.cards, *self.wheels.get(self.page, ()),
                 self.moved, self.lifts, self.assistive, self.opened, self.dot, self.faint, self.board and self._text() is not None,
                 self.time, self.partner, self.hint, self.keys, self.banner, *self.talk, *self._rows())
        if self.drawn[0] != state:
            self.drawn = state, self._paint(blink)
        return self.drawn[1]

    def _paint(self, blink):
        picture = Image.new("RGB", self.size, "white" if self.search is None else "#d8d8de")
        pen, k, w, down = ImageDraw.Draw(picture), self.k, self.w, LOWER if self.top else 0

        def text(x, y, words, size=18, ink="black", bold=False, anchor="lm"):
            if words:  # at some heights Pillow fails with an empty one
                pen.text((x * k, y * k), words, ink, font(round(size * k), bold), anchor=anchor)

        def box(x0, y0, x1, y1, fill, radius=14):
            pen.rounded_rectangle([v * k for v in (x0, y0, x1, y1)], radius * k, fill)

        if self.search is not None and self._late():
            text(24, 80 + down, "Top hits", 15, "#606066", True)
            for y, name, below in (118 + down, self._late(), "Apps"), (400 + down, f"X {self._late()}", ""):
                box(24, y, 99, y + 75, "#5577cc", 18)
                text(116, y + (28 if below else 37), name)
                text(116, y + 52, below, 15, "#606066")
            text(24, 372 + down, "Apps", 15, "#606066", True)
            self._draw_field(pen, text, box, self.search, self._offer())
        elif self.search is not None and self._offered():
            text(24, 80 + down, "App Store", 15, "#606066", True)
            box(24, 118 + down, 99, 193 + down, "#5577cc", 18)
            text(116, 146 + down, self._offered())
            text(116, 170 + down, "Messages", 15, "#606066")
            box(w - 120, 138 + down, w - 30, 174 + down, "#c8c8d0", 18)
            text(w - 75, 156 + down, STORE[self._offered()], 15, "#0a7aff", True, "mm")
            self._draw_field(pen, text, box, self.search)
        elif self.search is not None:
            text(24, 80 + down, "Top hits" if self._hits() else "Suggestions", 15, "#606066", True)
            for x, app in self._tiles():
                box(x, 118 + down, x + 84, 202 + down, "#5577cc", 20)
                text(x + 42, 213 + down, f"X {app}" if app in self.closed else app, 13, anchor="mm")
            for y, line in self._suggested():
                text(60, y + down, line)
            self._draw_field(pen, text, box, self.search, self._offer())
        elif self.page == "Home":
            for i, (x, y, app) in enumerate(self._icons()):
                box(x, y, x + 75, y + 75, ("#5577cc", "#d08030", "#40a060", "#a04080")[i % 4], 18)
                text(x + 37, y + 92, app, 13, anchor="mm")
            if self.menu:
                box(150, 420, 420, 580, "#e0e0e6", 20)
                for i, line in enumerate(("Edit Home Screen", "Share App", "Remove App")):
                    text(170, 450 + 50 * i, line, ink="#d02020" if i == 2 else "black")
        elif self.page == "Open apps":
            pen.rectangle([0, 0, *self.size], "#6a7488")
            for app, left in reversed(self._lefts()):
                high = self.lifts[1] if self.lifts[0] == app else 0
                box(left, UNDER - 40 + high, left + 28, UNDER - 12 + high, "#d08030", 7)
                text(left + 38, UNDER - 26 + high, app, 15, "white", True)
                picture.paste(self.cards[app], (round(left * k), round((UNDER + high) * k)))
        elif not self._loaded():
            if self.page != "Slow":
                box(w / 2 - 50, 480, w / 2 + 50, 580, "#40a060", 24)
        else:
            if self.page == "Story":
                for i, line in enumerate(self._story()):
                    y = FIRST - self.offset.get("Story", 0) + LINE * (i + 0.5)
                    if -LINE < y < self.h and line:
                        text(30, y, line)
            self._draw_page(pen, text, box, blink)
            for i, name in enumerate(TABS.get(self.page, ())):
                if not i:
                    pen.rectangle([0, (self.h - 97) * k, *self.size], "#f6f6f8")
                text(w * (i + 0.5) / len(TABS[self.page]), self.h - 50, name, 13, anchor="mm")
            if self.page == SETTINGS:
                self._draw_field(pen, text, box)
        if self.board and self._text() is not None:
            pen.rectangle([0, (self.h - 300) * k, *self.size], "#d0d0d8")
            for i, row in enumerate(("qwertzuiop", "asdfghjkl", "yxcvbnm")):
                for j, letter in enumerate(row):
                    text((j + .5 + (10 - len(row)) / 2) * w / 10, self.h - 260 + 60 * i, letter, 22, anchor="mm")
        if self.asks:
            box(w / 2 - 180, 440, w / 2 + 180, 650, "#d0d0d8", 34)
            text(w / 2, 500, self.asks[0], 19, bold=True, anchor="mm")
            text(w / 2, 535, self.asks[1], 15, anchor="mm")
            box(w / 2 - 160, 580, w / 2 - 10, 630, "#b8b8c0", 25)
            box(w / 2 + 10, 580, w / 2 + 160, 630, "#b8b8c0", 25)
            text(w / 2 - 85, 605, self.asks[2], bold=True, anchor="mm")
            text(w / 2 + 85, 605, self.asks[3], ink="#d02020", bold=True, anchor="mm")
        pen.rectangle([0, 0, self.size[0], 46 * k], picture.getpixel((2, self.size[1] - 3)))
        if not self.lies:
            text(60, 26, self.time, 17, bold=True)
        if self.banner:
            box(10, 52, w - 10, 136, "#e4e4ea", 24)
            box(24, 72, 68, 116, "#40a060", 11)
            text(82, 80, self.banner[0], 16, bold=True)
            text(82, 104, self.banner[1], 16)
            text(w - 28, 80, "now", 14, "#606066", anchor="rm")
        if self.opened:
            self._draw_menu(text, box)
        elif self.assistive:
            picture = self._with_dot(picture)
        return np.asarray(picture)

    def _with_dot(self, picture):
        """As on an iPhone 14 Plus, where it lets a little shine through."""
        side = 8 * round(2 * DOT * self.k)
        dot, k = Image.new("L", (side, side)), side / 2 / DOT
        pen = ImageDraw.Draw(dot)
        for far, grey in (1, 121), (.75, 160), (.6, 190), (.47, 255):
            pen.ellipse([v * k for v in (DOT * (1 - far), DOT * (1 - far), DOT * (1 + far), DOT * (1 + far))], grey)
        small = dot.resize((side // 8, side // 8), Image.Resampling.LANCZOS)
        cover = dot.point(lambda v: v and round(255 * .95 * self.faint)).resize(small.size, Image.Resampling.LANCZOS)
        x, y = self._place_of_dot()
        picture.paste(Image.merge("RGB", (small,) * 3), (round((x - DOT) * self.k), round((y - DOT) * self.k)), cover)
        return picture

    def _draw_menu(self, text, box):
        x0, y0 = self._middle_of_menu()
        box(x0 - 172, y0 - 172, x0 + 172, y0 + 172, "#1c1c1e", 34)
        for name, dx, dy, _ in MENUS[self.opened]:
            x, y = x0 + dx, y0 + dy
            box(x - 22, y - 22, x + 22, y + 22, "#e8e8ea", 8)
            box(x - 17, y - 17, x + 17, y + 17, "#1c1c1e", 5)
            name = GERMAN.get(name, name) if self.german else name
            for i, line in enumerate(name.split(" ") if self.wraps else [name]):
                text(x, y + 36 + 17 * i, line, 10 if " " in line else 15, "white", True, "mm")

    def _draw_field(self, pen, text, box, words="", more=""):
        k, y = self.k, self.top if self.top and self.search is not None else self.h - 71
        box(33, y - 25, self.w - 33, y + 25, "#ffffff" if self.search is not None else "#ececf0", 25)
        if words and self.selected:  # marked, with a round handle at both ends
            end = 80 + font(round(18 * k)).getlength(words) / k
            box(79, y - 14, end + 1, y + 14, "#c5dcfb", 0)
            for x, side in (79, -1), (end + 1, 1):
                box(x - 1, y - 15, x + 1, y + 15, "#007aff", 0)
                box(x - 5.5, y + 18 * side - 5.5, x + 5.5, y + 18 * side + 5.5, "#007aff", 5.5)
        pen.ellipse([v * k for v in (48, y - 10, 62, y + 4)], outline="black", width=round(2.3 * k))
        pen.line([v * k for v in (60, y + 2, 67, y + 9)], "black", round(2.3 * k))
        text(80, y, words or "Search", ink="black" if words else "#8a8a8e")
        text(80 + font(round(18 * k)).getlength(words) / k, y, more, ink="#8a8a8e")

    def _draw_page(self, pen, text, box, blink):
        top, k, w = FIRST - self.offset.get(self.page, 0), self.k, self.w
        for i, (label, more) in enumerate(self._rows()):
            y = top + i * ROW
            if not -ROW < y < self.h or not label:
                continue
            if more == "button":
                box(w / 2 - 130, y + 6, w / 2 + 130, y + ROW - 6, "#0a7aff", 22)
                text(w / 2, y + ROW / 2, label, 17, "white", True, "mm")
                continue
            pen.line([v * k for v in (30, y + ROW, w - 24, y + ROW)], "#d0d0d4", 1)
            text(30, y + ROW / 2, label)
            if more == "switch":
                on = self.switches.get(label, True)
                box(w - 95, y + 11, w - 35, y + 45, "#34c759" if on else "#d8d8dc", 17)
                box(w - (67 if on else 93), y + 13, w - (37 if on else 63), y + 43, "white", 15)
            elif self.page == "Reminders" and self.selected:
                box(w - 60, y + 17, w - 38, y + 39, "#0a7aff", 11)
            else:
                text(w - 50, y + ROW / 2, more, 17, "#8a8a8e", anchor="rm")
                pen.line([v * k for v in (w - 40, y + 21, w - 33, y + 28, w - 40, y + 35)], "#b0b0b4", 3)
        pen.rectangle([0, 46 * k, self.size[0], 140 * k], "white")
        if self.page == "Cinema":  # nothing but the film
            return
        if self.page == "Draft":
            pen.text((37 * k, 75 * k), TRASH, "black", ImageFont.truetype(r"C:\Windows\Fonts\segmdl2.ttf", round(28 * k)), "mm")
        for i in range(3 * (self.page in {"Now playing", "Shop"})):  # a small bar chart: no symbol that has a name
            x = 9 * i + (24 if self.page in COVERS else w - 62)
            box(x, 84 - 8 * (i + 1), x + 6, 88, "black", 1)
        if self.page in COVERS:
            text(w / 2, 76, self.page, bold=True, anchor="mm")
        elif self.page == "Chat":
            text(w / 2, 76, self.partner, bold=True, anchor="mm")
            pen.line([v * k for v in (40, 62, 27, 75, 40, 88)], "#0a7aff", 5, "curve")
        elif not self.below or self.page in SHEETS | BARE:
            text(24, 118, self.page, 30, bold=True)
        else:
            text(w / 2, 76, self.page, bold=True, anchor="mm")
            pen.line([v * k for v in (40, 62, 27, 75, 40, 88)], "#0a7aff", 5, "curve")
        if self.page == "Notes":
            box(20, FIRST, w - 20, self.h - 40, "#f2f2f7")
            lines = self._wrapped(self.notes, w - 72)
            ends = [36 + font(round(18 * k)).getlength(line) / k for line in lines]
            for i, (line, x) in enumerate(zip(lines, ends, strict=True)):
                y = FIRST + 30 + 26 * i
                if self.selected and self.focus:
                    box(36, y - 13, x, y + 13, "#f7eedf" if self.pale else "#c5dcfb", 0)
                text(36, y, line)
                for at, side in ((35, -1),) * (i == 0) + ((x + 1, 1),) * (i == len(lines) - 1) if self.selected and self.focus else ():
                    box(at - 1, y - 15, at + 1, y + 15, "#007aff", 0)
                    box(at - 5.5, y + 18 * side - 5.5, at + 5.5, y + 18 * side + 5.5, "#007aff", 5.5)
            if blink and not self.selected:
                box(ends[-1] + 2, y - 12, ends[-1] + 4.5, y + 12, "#0a7aff", 0)
        elif self.page == "Chat":
            self._draw_chat(pen, text, box)
        elif self.page == "Letter":
            box(w - 58, 58, w - 22, 94, "#007aff", 18)
            self._draw_arrow(pen, w - 40, 76)
        elif self.page == "Share":
            for x, app in self._targets():
                box(x, FIRST + 10, x + 75, FIRST + 85, "#5577cc", 18)
                text(x + 37, FIRST + 102, app, 13, anchor="mm")
        elif self.page == "Photos":
            for i, line in enumerate(("Holiday", "Beach", "Sunset")):
                text(30, FIRST + 40 + i * 80 * self.zoom, line, 18 * self.zoom)
        elif self.page == "Safari":
            text(24, 220, f"Welcome to {self.address}" if not self.typing else "Favourites", 22, bold=True)
            text(24, 270, "This page has a few lines of text,")
            text(24, 300, "and nothing else happens on it.")
            box(60, self.h - 96, w - 60, self.h - 46, "#ececf0", 25)
            words = self.address
            while font(round(18 * k)).getlength(words) > (w - 150) * k:  # whoever types sees the end of a long one, else the beginning
                words = words[1:] if self.typing else words[:-1]
            text(w / 2, self.h - 71, words, ink="#0a7aff" if self.selected and self.typing else "black", anchor="mm")
        elif self.page in WHEELS:
            self._draw_wheels(text, box)
            text(w - 50, 76, "Save", ink="#0a7aff", anchor="mm")
        elif self.page not in LISTS and not self._rows():
            for i, line in enumerate(("New", "Open", "Recent", "Help")):
                text(30, FIRST + 28 + i * ROW, f"{line} {self.page.lower()}")

    def _draw_chat(self, pen, text, box):
        """What was said, from the bottom up, and below that what is being written, with a plus on the left and the arrow on the right."""
        y, w, letters = self._line(), self.w, font(round(18 * self.k))
        lines = self._wrapped(self.notes or " ", w - 160)
        high = 26 * len(lines) + 14
        box(8, y - 18, 44, y + 18, "#dcdce0", 18)
        for x0, y0, x1, y1 in ((17, y - 1.5, 35, y + 1.5), (24.5, y - 9, 27.5, y + 9)):
            box(x0, y0, x1, y1, "black", 0)
        box(56, y + 20 - high, w - 12, y + 20, "#c0c0c6", 20)
        box(57.5, y + 21.5 - high, w - 13.5, y + 18.5, "white", 19)
        for i, line in enumerate(reversed(lines)):
            text(74, y - 26 * i, line)
        box(w - 51, y - 17, w - 17, y + 17, "#007aff", 17)
        self._draw_arrow(pen, w - 34, y)
        text(w / 2, 100, self.hint, 13, "#8a8a8e", anchor="mm")
        y += 20 - high
        for i, said in enumerate(reversed(self.talk)):
            y -= 54
            wide, mine = (letters.getlength(said) / self.k if said != "…" else 36) + 32, i % 2 == 0 and said != "…"
            left = w - 16 - wide if mine else 16
            box(left, y, left + wide, y + 44, "#0a7cff" if mine else "#e9e9eb", 20)
            if said == "…":
                for x in range(3):
                    box(left + 20 + 11 * x, y + 18, left + 27 + 11 * x, y + 25, "#8a8a8e", 3.5)
            else:
                text(left + 16, y + 22, said, ink="white" if mine else "black")
        if self.keys:
            top = self.h - 330
            box(0, top, w, self.h, "#d1d4da", 0)
            for i, row in enumerate(("qwertyuiop", "asdfghjkl", "zxcvbnm")):
                for j, letter in enumerate(row):
                    x, y = w / 2 + (j - (len(row) - 1) / 2) * w * .098, top + 45 + i * 66
                    box(x - 21, y - 26, x + 21, y + 26, "white", 7)
                    text(x, y, letter, 28, anchor="mm")

    def _draw_arrow(self, pen, x, y):
        for corners in ((x, y + 9, x, y - 8), (x - 7, y - 1, x, y - 8, x + 7, y - 1)):
            pen.line([v * self.k for v in corners], "white", round(4 * self.k), "curve")

    def _wrapped(self, text, width):
        """Lines of a text that are not wider than this."""
        out, letters = [], font(round(18 * self.k))
        for line in text.split("\n"):
            out.append("")
            for word in line.split(" "):
                if out[-1] and letters.getlength(f"{out[-1]} {word}") > width * self.k:
                    out.append(word)
                else:
                    out[-1] = f"{out[-1]} {word}" if out[-1] or word == "" and line else word
        return out

    def _moving(self, picture):
        """What goes on by itself: a film, a spinner, the seconds of a timer."""
        now, k = time.perf_counter(), self.k
        if self.search is not None or self.asks:
            return picture
        if self.page in FILMS:
            (h, w), (y0, y1) = picture.shape[:2], (round(share * self.size[1]) for share in FILMS[self.page])
            picture, noise = picture.copy(), _noise(w, h)
            picture[y0:y1] = np.roll(noise, round(now * 700), 0)[y0:y1]
            if self.page == "Cinema":  # its only button lies over the film and stays where it is
                page = Image.fromarray(picture)
                pen = ImageDraw.Draw(page)
                pen.rounded_rectangle([v * k for v in (self.w / 2 - 100, 800, self.w / 2 + 100, 860)], 14 * k, "#202024")
                pen.text((self.w / 2 * k, 830 * k), "Skip intro", "white", font(round(20 * k), True), "mm")
                picture = np.asarray(page)
        elif self.page in ("Slow", "Timer") and (self.page == "Timer" or not self._loaded()):
            page = Image.fromarray(picture)
            pen = ImageDraw.Draw(page)
            if self.page == "Timer":  # counts four times a second
                pen.rectangle([v * k for v in (self.w - 170, 90, self.w, 140)], "white")
                pen.text(((self.w - 24) * k, 115 * k), f"{int(now * 4) % 1000 / 4:.2f}", "black", font(round(26 * k)), "rm")
            else:
                for i in range(8):
                    x, y, turn = self.w / 2, self.h / 2, math.tau * i / 8
                    line = [v * k for far in (8, 17) for v in (x + far * math.cos(turn), y + far * math.sin(turn))]
                    pen.line(line, (90 + round(150 * ((i / 8 - now) % 1)),) * 3, round(4 * k))
            picture = np.asarray(page)
        return picture

    def _frame(self):
        if self.video:
            return np.roll(_noise(*self.video), round(time.perf_counter() * 700), 0)
        now = self._moving(self._draw())
        if self.move and self.move[3].shape != now.shape:
            self.move = None  # from upright to the side at once
        if self.move:
            kind, start, length, before = self.move
            p, (w, h) = ease((time.perf_counter() - start) / length), self.size
            if p >= 1:
                self.move = None
            elif kind in ("fade", "turn"):  # from one side to the other what was there before stands on its head
                before = before[::-1, ::-1].copy() if kind == "turn" else before
                return np.asarray(Image.blend(Image.fromarray(before), Image.fromarray(now), p))
            elif kind == "rise":
                y = round(h * (1 - p))
                return np.concatenate([before[:y], now[: h - y]])
            else:  # a page that slips goes away by a third and comes back
                left, right = (before, now) if kind == "push" else (now, before)
                x = round(w * (1 - p if kind == "push" else p if kind == "pop" else min(p, 1 - p) * .6))
                return np.concatenate([left[:, w - x:] if kind != "push" else left[:, :x], right[:, : w - x]], 1)
        return now

    def _run(self):
        while not self.stopping.wait(max(0, 1 / self.fps - (time.perf_counter() - self.before))):
            self._tick()

    def _tick(self):
        now, passed = time.perf_counter(), time.perf_counter() - self.before
        self.before = now
        self.publisher.beat()
        with self.lock:
            if self.marks and now >= self.marks:
                self.selected, self.marks = bool(self.search), None
            while self.todo and self.todo[0][0] <= now:
                with contextlib.suppress(IndexError):
                    when, kind, data = self.todo.popleft()
                    after = self.todo[0] if self.todo else (math.inf, "", b"")
                    moves = kind == after[1] == "touch" and self.finger and all(d[0] and d[12] == 1 for d in (data, after[2]))
                    if moves and after[0] - when < GLASS / 2:
                        continue  # two places of the same finger at once
                    self._take(kind, data)
            if self.down and now >= self.again and not self.dead:
                self.again = now + AGAIN
                self._press(self.mods, self.down[-1])
            if self.page in LISTS and not self.finger:
                self._roll_on(passed)
            self.shown.append((now + PICTURE, self._frame()))
        while self.shown and self.shown[0][0] <= now and now >= self.stall:
            picture = self.shown.popleft()[1]
            if not self.locked:
                self._publish(picture)

    def _roll_on(self, passed):
        at, end = self.offset.get(self.page, 0), self._end()
        if not 0 <= at <= end:  # was pulled beyond its end
            goal, self.speed = min(max(at, 0), end), 0.0
            at = goal + (at - goal) * math.exp(-passed / SPRING)
            self.offset[self.page] = goal if abs(at - goal) < 1 else at
        elif self.speed:
            self._scroll(self.speed * passed)
            self.speed *= math.exp(-passed / 0.5)
            self.speed = 0.0 if abs(self.speed) < 20 else self.speed

    def _publish(self, picture):
        if self.quiet and self.last is not None and np.array_equal(picture, self.last):
            return
        if picture is not self.last:
            self.last = picture
            if picture.shape[:2] != self.points.shape[:2]:
                self.points = np.zeros((*picture.shape[:2], 4), np.uint8)
            for i in range(3):  # red, green, blue; three times as fast as all at once
                self.points[:, :, 2 - i] = picture[:, :, i]
        ctypes.memmove(self.publisher.begin(), self.points.ctypes.data, self.points.nbytes)
        self.publisher.publish(picture.shape[1], picture.shape[0], picture.shape[1] * 4)
