# SPDX-License-Identifier: FSL-1.1-MIT
"""A clock for tests that goes on only while somebody waits. So a slow PC changes no result, and nobody really waits.

Shared memory, sockets and text recognition stay real. What the program computes takes no time on this clock, unless a
test says how much with takes(): then the iPhone goes on meanwhile, as on a real PC or on a very slow one.
"""

import asyncio
import contextlib
import selectors
import threading
from unittest import mock

from mirrorhand import eyes, frames, hands, ocr, phone

SECOND = 1_000_000_000  # ns
WHOLE = 666 * 1440  # pixels of a usual picture


class Endless(AssertionError):
    """The program waits for something that never comes, or goes round in circles."""


class Clock:
    """Takes the place of the module time. Everything regular, such as the pictures of an iPhone, happens while it goes on."""

    def __init__(self):
        self.now = 1000 * SECOND
        self.regular = []  # [when next, how often, what]
        self.end = None  # after which a test has failed
        self.lock = threading.RLock()

    # What the module time has

    def perf_counter_ns(self):
        return self.now

    def perf_counter(self):
        return self.now / SECOND

    monotonic = perf_counter

    def time(self):
        return 1.7e9 + self.now / SECOND

    def sleep(self, seconds):
        end = self.now + max(round(seconds * SECOND), 1)  # else whoever sleeps for the tiny rest of a time would never get there
        while self.now < end:
            self.step(end)

    # For tests

    def every(self, seconds, what, first=0.0):
        """From now on, or first seconds later, what() happens again and again. Returns a function that ends it."""
        entry = [self.now + round(first * SECOND), round(seconds * SECOND), what]
        self.regular.append(entry)
        return lambda: self.regular.remove(entry) if entry in self.regular else None

    def later(self, seconds, what):
        """what() happens once."""
        def once():
            end()
            what()

        end = self.every(1, once, seconds)

    def step(self, end):
        """Go on to the next thing that happens, but not beyond end."""
        with self.lock:
            due = min(self.regular, key=lambda entry: entry[0], default=None)
            if due is None or due[0] > end:
                self.now = max(self.now, end)
            else:
                self.now = max(self.now, due[0])
                due[0] = self.now + due[1]
                due[2]()
            if self.end is not None and self.now > self.end:
                raise Endless("it is still not over")

    @contextlib.contextmanager
    def at_most(self, seconds):
        """What happens in here has to be over by then."""
        self.end = self.now + round(seconds * SECOND)
        try:
            yield
        finally:
            self.end = None

    @contextlib.contextmanager
    def rules(self, *modules):
        """The program and these modules go by this clock."""
        with contextlib.ExitStack() as patches:
            for module in (eyes, frames, hands, phone, *modules):
                patches.enter_context(mock.patch.object(module, "time", self))
            yield self

    @contextlib.contextmanager
    def takes(self, seconds):
        """Reading a whole screen takes so long, a part of it less."""
        recognise = ocr._recognise

        def slowly(grey):
            words = recognise(grey)
            self.sleep(seconds * grey.width * grey.height / WHOLE)
            return words

        with mock.patch.object(ocr, "_recognise", slowly):
            yield


class Frames(frames.Frames):
    """Reads the real shared memory. While it waits for the next picture the clock goes on."""

    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def wait(self, after, timeout, changed=False):
        end = self.clock.now + round(timeout * SECOND)
        while not super().wait(after, 0, changed):
            if self.clock.now >= end:
                return False
            self.clock.step(end)
        return True


class _Selector(selectors.SelectSelector):
    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def select(self, timeout=None):
        found = super().select(None if timeout is None else 0)  # without a timer it waits for a command, and that for real
        end = self.clock.now + round((timeout or 0) * SECOND)
        while not found and self.clock.now < end:
            self.clock.step(end)
            found = super().select(0)
        return found


class Loop(asyncio.SelectorEventLoop):
    """Its timers go by the clock."""

    def __init__(self, clock):
        self.clock = clock
        super().__init__(_Selector(clock))

    def time(self):
        return self.clock.perf_counter()
