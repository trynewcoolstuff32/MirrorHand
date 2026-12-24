# SPDX-License-Identifier: FSL-1.1-MIT
"""What the doctor examines in its tests: a PC on which all is well, objects of Windows made of Python, and an iPhone that can be out of order."""

import ctypes
import inspect
import time
from concurrent.futures import Future
from functools import partial
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

from mirrorhand import doctor, keymap
from mirrorhand.doctor import Program
from mirrorhand.network import Net
from mirrorhand.phone import Phone
from tests import stand
from tests.iphone import IPhone, K

EXE = Path(r"C:\Program Files\MirrorHand\receiver\uxplay.exe")
PYTHON = r"C:\Program Files\MirrorHand\python\python.exe"
PORT = 18_999  # of the control port; nothing ever connects to it here
FIRST = 21_000  # port of the receiver
APP, LAUNCHER, SERVICE, RECEIVER = 1010, 1090, 1100, 1200  # pids


def rule(action="Allow", protocol=6, profiles=("Private", "Public"), app=EXE, active="TRUE", way="In"):
    """A rule as the Windows firewall keeps it."""
    number = f"Protocol={protocol}|" if protocol else ""
    where = "".join(f"Profile={p}|" for p in profiles)
    return f"v2.33|Action={action}|Active={active}|Dir={way}|{number}{where}App={app}|Name=uxplay|Desc=uxplay|Defer=User|"


def python(pid, parent, *words, age=3600.0):
    return Program(pid, parent, "python.exe", time.time() - age, priority=doctor.HIGH, path=PYTHON, words=(PYTHON, *words))


def service(pid, parent, age=3600.0):
    return python(pid, parent, "-m", "mirrorhand", age=age)


def receiver(pid=RECEIVER, parent=SERVICE, age=3500.0, name="MirrorHand", priority=doctor.HIGH):
    return Program(pid, parent, "uxplay.exe", time.time() - age, priority=priority, path=str(EXE), words=(str(EXE), "-n", name, "-nh"))


def client(name, **changes):
    """An AI program, as mirrorhand.clients describes it."""
    return {"name": name, "installed": True, "connected": False, "outdated": False, "problem": "", **changes}


def healthy():
    """What the doctor reads on a PC where all is well."""
    return {
        "windows": 26_100, "disk": 50e9, "memory": (12.3e9, "game.exe", True), "processor": (12.0, "game.exe", True),
        "radio": doctor.RADIO_ON, "adapter": (True, True), "paired": (1, True, False), "settings": False,
        "networks": [Net("Wireless Adapter", 71, "192.0.2.7", True, "Home", doctor.PUBLIC), Net("Bluetooth Device (Personal Area Network)", 6)],
        "allowed": None, "wanted": [],
        "firewall": ([rule(), rule(protocol=17), rule(app=PYTHON)], {c: {"EnableFirewall": 1, "DoNotAllowExceptions": 0} for c in doctor.PROFILES}),
        "programs": [Program(APP, 1, "MirrorHand.exe", time.time() - 4000), service(LAUNCHER, APP, 3601), service(SERVICE, LAUNCHER), receiver()],
        "ports": {PORT: SERVICE, FIRST: RECEIVER, FIRST + 1: RECEIVER}, "delay": 8.0, "api": True,
        "service": {"state": "ready", "keyboard": 1, "touch": 1, "media": 1, "reports": 12, "advertising": ["STARTED"]},
        "receiver": EXE, "receiver_port": FIRST, "decoder": True, "picture": {"state": "live", "fps": 37.0, "age": 0.02}, "text": "",
        "clients": [client("Claude Code", connected=True), client("Codex", installed=False)],
    }


def hold_loader(free, seconds):
    """What happens while Windows loads a program file: no thread can begin or end, and no program can end the usual way."""
    ntdll, cookie = ctypes.WinDLL("ntdll"), ctypes.c_size_t()
    ntdll.LdrLockLoaderLock(0, None, ctypes.byref(cookie))
    try:
        free.wait(seconds)
    finally:
        ntdll.LdrUnlockLoaderLock(0, cookie)


class AtOnce(doctor.Doctor):
    """Does one thing after the other: for values that are there already, 19 threads take longer than the test, and on a busy PC even
    longer than a value may take. but: what has a thread all the same"""

    but = ()

    def _start(self, name, function, *given):
        if name in self.but:
            return super()._start(name, function, *given)
        work = Future()
        doctor._run(work, function, *given)
        return work


class Thing:
    """An object of Windows. methods: {number in its interface: what it returns, or a function that makes that out of the numbers it gets}"""

    def __init__(self, methods=()):
        self.handed = self.released = 0
        self.methods = [(number, self._method(what)) for number, what in dict(methods).items()]
        self.table = (ctypes.c_void_p * 24)()
        for number, method in [*self.methods, (2, ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(self._release))]:
            self.table[number] = ctypes.cast(method, ctypes.c_void_p)
            self.methods.append((number, method))  # ctypes keeps no hold on them
        self.pointer = ctypes.pointer(ctypes.c_void_p(ctypes.addressof(self.table)))

    @property
    def address(self):
        return ctypes.cast(self.pointer, ctypes.c_void_p)

    def _release(self, _):
        self.released += 1
        return 0

    @staticmethod
    def _method(what):
        def call(_, *given):
            *given, place = given
            result = what(*given) if callable(what) else what
            if isinstance(result, Thing):
                result.handed += 1
                ctypes.cast(place, ctypes.POINTER(ctypes.c_void_p))[0] = result.address
            else:
                ctypes.cast(place, ctypes.POINTER(ctypes.c_int))[0] = result
            return 0

        inputs = len(inspect.signature(what).parameters) if callable(what) else 0
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[ctypes.c_uint32] * inputs, ctypes.c_void_p)(call)


def later(result, *states):
    """Work that Windows does in the background, and what it says each time it is asked: 0 not yet, 1 done, 3 failed."""
    said = iter(states or (0, 1))
    info = Thing({7: lambda: next(said)})
    work = Thing({0: lambda _: info, 8: result})
    work.info = info
    return work


class Sick(IPhone):
    """The drawn iPhone with all that the connection test needs, and with what can be wrong on a real one."""

    def __init__(self, *given, **more):
        self.full = False  # Full Keyboard Access is on: no key has an effect, and the iPhone shows its own keyboard
        self.zoom = True  # off: no effect of touches
        self.lost = self.repeated = ""  # characters that do not arrive, and those that arrive several times
        self.cross = True  # off: the button that empties the field is somewhere else
        self.own = False  # the app in front keeps Cmd+Space for itself
        super().__init__(*given, **more)

    def _press(self, mods, code):
        sign = self.chars.get((code, mods))
        if self.full or sign in list(self.lost):
            return
        if self.own and mods & keymap.CMD and code == keymap.NAMED["space"]:
            self._go("Shop" if self.page != "Shop" else "Settings", "fade")
            return
        for _ in range(3 if sign in list(self.repeated) else 1):
            super()._press(mods, code)

    def _home(self):
        if not self.full:
            super()._home()

    def _touch(self, down, x, y):
        if self.zoom:
            super()._touch(down, x, y)

    def _mark(self):
        self.selected = True

    def _empty(self):
        self.search, self.selected = "", False

    def _spots(self):
        spots = super()._spots()
        if self.search:
            spots = [((420, 990, 455, 1030), "cross", self._empty)] * self.cross + [((75, 985, 415, 1035), "word", self._mark), *spots]
        return spots

    def _draw(self):
        page = super()._draw()
        if not self.search:
            return page
        picture = Image.fromarray(page)
        pen = ImageDraw.Draw(picture, "RGBA")
        if self.selected:
            pen.rectangle([v * K for v in (78, 996, 180, 1026)], (0, 122, 255, 90))
        pen.ellipse([v * K for v in (428, 1001, 446, 1019)], "#8a8a8e")
        for x0, x1 in ((433, 441), (441, 433)):
            pen.line([v * K for v in (x0, 1006, x1, 1014)], "white", 2)
        return np.asarray(picture)


class Watched(Phone):
    """The real Phone. It notes every step, and something can happen before or after one."""

    def __init__(self):
        super().__init__("Test")
        self.steps, self.before, self.after = [], {}, {}  # {beginning of a step: function}

    @staticmethod
    def _happen(what, step):
        for beginning, function in what.items():
            if step.source.startswith(beginning):
                function()

    def do(self, step):
        self._happen(self.before, step)
        self.steps.append(step.source)
        outcome = super().do(step)
        self._happen(self.after, step)
        return outcome


def connect(case, layout="ch"):
    """(Phone, drawn iPhone, control port), put together as the service does it. layout: what the iPhone believes the keyboard is"""
    with mock.patch.object(stand, "IPhone", partial(Sick, layout=layout)):
        parts = stand.Stand(fps=15)  # half the work, so that the tests also pass on a busy PC
    case.addCleanup(parts.close)
    phone = Watched()
    case.addCleanup(phone.eyes.frames.close)
    case.addCleanup(phone.link.close)
    phone.eyes.frames.wait(0, 10)  # the first picture
    return phone, parts.iphone, parts.control
