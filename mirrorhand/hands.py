# SPDX-License-Identifier: FSL-1.1-MIT
"""What a hand does, as reports of a keyboard and a touch screen: tap, move, type, press a key.

send(kind, data) delivers one report («keys», «touch» or «consumer») and returns once it has gone out. Whatever
happens in between, an error or a cancelled task: at the end no finger is down and no key is held.

Reports follow each other in the rhythm of the gesture, not in that of the answers. On a busy PC an answer takes up to
half a second: whoever waits for it before he lifts the finger has turned a tap into a long press. And before a gesture
begins, reports that say nothing show whether the way is free right now.
"""

import asyncio
import contextlib
import math
import time
from collections import deque

from mirrorhand import keymap
from mirrorhand.model import PhoneError

TOP = 10_000  # touch coordinates: 0 to TOP covers the screen in both directions
MAX_FINGERS, MAX_KEYS = 2, 6
MAX_PATH = 15.0  # s
TICK = 0.012  # s between two reports of a moving finger
WAITING = 8  # reports on their way at the same time; more would pile up if the radio does not keep up
BEHIND = 3  # so many on their way, and a moving finger leaves out a place: it arrives in time, on a busy PC with fewer steps
SEEN = 0.1  # s to wait until the first move of a finger has arrived. Not longer: a finger that rests becomes a long press
SLOWLY = 8  # none of the last places is left out if the finger is to rest at the end: whoever jumps there and lifts has thrown the page
GROUP = 8  # so many reports of a text set out at once, and after them no key is down: while the next ones are on their way none is repeated
TREMBLES = 4  # reports while the finger rests. For iOS one that says nothing goes on as fast as it came: 0.3 s of silence did not stop a page
# «keyboard» shows or hides the iPhone's own keyboard, which it leaves away while another one is connected
CONSUMER = {"home": 0x0040, "volup": 0x00E9, "voldown": 0x00EA, "play": 0x00CD, "lock": 0x0030, "brighter": 0x006F, "darker": 0x0070, "keyboard": 0x01AE}
TWICE = {"apps": "home"}  # two presses in a row
BETWEEN = 0.12  # s between them
TOUCH = 0.05  # s a finger stays down for a tap. A switch of iOS missed 4 of 26 taps of 20 ms and 1 of 20 of 30 ms, but none of 58 from 40 ms on
AGAIN = 0.06  # s between the two touches of a double tap
REPEATS = 0.4  # s; a key that stays down for longer counts again and again, a finger becomes a long press. Up to 0.4 s neither ever did
QUICK = 0.08  # s; a report that takes longer tells of a busy PC. Without load it takes 2 to 14 ms
CALM = 0.3  # s for which a quick report promises that the next ones are quick, too
PATIENCE = 1.5  # s to wait for a quick one, then the gesture begins anyway
EMPTY = {"touch": bytes(13), "keys": bytes(8), "consumer": bytes(2)}  # nothing is down
NEAR, FAR, PINCH = 600, 2800, 0.35  # distance of each finger from the middle, s


def _pressed(kind, data):
    """Whether this report leaves something down that means something else after a while."""
    return any(data[2:]) if kind == "keys" else any(data) if kind == "consumer" else bool(data[0] or data[6])


def _place(v):
    v = float(v)
    if not math.isfinite(v):
        raise ValueError("coordinates must be numbers")
    return round(min(max(v, 0), TOP))


def touch_report(fingers):
    """[(id, x, y, down)] -> 13 bytes: per finger down, id, x, y; then the number of fingers."""
    out = bytearray(13)
    for i, (n, x, y, down) in enumerate(fingers):
        out[i * 6: i * 6 + 6] = bytes([down, n]) + x.to_bytes(2, "little") + y.to_bytes(2, "little")
    out[12] = len(fingers)
    return bytes(out)


def _groups(reports):
    """The reports of a text in parts of about GROUP, and at the end of each no key is down."""
    group = []
    for i, (mods, code) in enumerate(reports, 1):
        group.append((mods, code))
        if len(group) >= GROUP - 1 and not mods and (not code or reports[i:][:1] != [(0, 0)]):  # else the next one lets go anyway
            yield [*group, (0, 0)] if code else group
            group = []
    if group:
        yield group


class Hands:
    def __init__(self, send, layout="ch"):
        self._send = send
        self.layout = layout
        self.fingers = {}  # id -> (x, y), all that are down
        self.held = b""  # the last keyboard report, empty if no key is down
        self.button = False  # Home or another one is pressed
        self._down = {}  # kind of report -> since when it leaves something down, at the earliest
        self.calm = time.perf_counter()  # when a report was quick for the last time
        self._going = deque()  # reports on their way, the oldest first
        self.begin()

    def begin(self):
        """From here on watch the reports of a new command: how many the iPhone got that press or move something, since when it may have had
        the first of them, on the clock that all programs of this PC share, and whether a busy PC may have let something go so late that a
        key was repeated or a tap became a long press. On such a PC the news that a report has arrived comes up to a second after it did,
        and the page has moved by then. So what counts is when the report set out."""
        self.gone_out, self.landed, self.late = 0, None, False

    # Reports

    async def _deliver(self, kind, data, counts):
        """Returns what went wrong, if anything."""
        sets_out = time.perf_counter()
        try:
            await self._send(kind, data)
        except (PhoneError, OSError) as e:
            return e
        now = time.perf_counter()
        if now - sets_out < QUICK:
            self.calm = max(self.calm, now)
        if now - self._down.pop(kind, now) > REPEATS:
            self.late = True
        if _pressed(kind, data):
            self._down[kind] = sets_out
        if counts:
            self.gone_out += 1
            self.landed = self.landed or sets_out
        return None

    def _hand_over(self, kind, data, counts=True):
        """In a task of its own: whoever stops the gesture does not call the report back."""
        return asyncio.ensure_future(self._deliver(kind, data, counts))

    async def _report(self, kind, data):
        """Does not wait until the report has arrived. If it got lost, one of the next ones says so, or the end of the gesture."""
        report = self._hand_over(kind, data)
        self._going.append(report)
        await asyncio.sleep(0)  # now it sets out, before any other
        await self.arrived(0 if report.done() else WAITING)

    def _behind(self):
        return sum(not report.done() for report in self._going) >= BEHIND

    async def arrived(self, left=0):
        """Waits until at most so many reports are on their way. Raises the first error."""
        lost = None
        while len(self._going) > left:
            await asyncio.wait([self._going[0]])
            problem = self._going.popleft().result()
            lost = lost or problem
        if lost:
            raise lost

    async def _release(self, kind, data):
        """Letting go matters more than pressing: it sets out whatever has happened before, and again if it gets lost. Waits until it has arrived."""
        for patience in (0.05, 0.2, 0):
            report = self._hand_over(kind, data, counts=False)
            await asyncio.wait([report])
            problem = report.result()
            if not problem:
                return
            if getattr(problem, "code", "") == "NO_BLUETOOTH":  # nothing is connected, so nothing is held. But the gesture was cut off
                self._going.append(report)
                return
            await asyncio.sleep(patience)
        raise problem

    async def _wait_for_calm(self, kind):
        """On a busy PC a single report takes up to a second, but not every one."""
        end = time.perf_counter() + PATIENCE
        while (now := time.perf_counter()) - self.calm > CALM and now < end:
            if await self._hand_over(kind, EMPTY[kind], counts=False):
                return  # the gesture will say what is wrong

    @contextlib.asynccontextmanager
    async def _gesture(self, let_go, kind):
        """Before it and after it nothing is down, whatever happens. At its end all reports have arrived, or the first error is raised."""
        await let_go()
        await self._wait_for_calm(kind)
        self._going.clear()  # a gesture that was stopped may have left some
        try:
            yield
        finally:
            await let_go()
        await self.arrived()

    # Fingers

    async def finger(self, n, phase, x=0, y=0):
        """Lead one finger live. A second «down» or a late «move» does what the person expects: the finger is where it is."""
        if n not in range(1, MAX_FINGERS + 1) or phase not in ("down", "move", "up"):
            raise ValueError("a finger needs id 1 or 2 and the phase down, move or up")
        n = int(n)  # 1.0 is the same finger, but fits into no report
        if phase == "up":
            await self.lift(n)
            await self.arrived()
        elif phase == "down" or n in self.fingers:
            self.fingers[n] = _place(x), _place(y)
            await self._report("touch", self._now())

    def _now(self, up=()):
        return touch_report([(n, x, y, n not in up) for n, (x, y) in sorted(self.fingers.items())])

    async def lift(self, *which):
        """Lift fingers where they are: a report with other coordinates would look like a jump. Without a name all of them."""
        up = [n for n in which or list(self.fingers) if n in self.fingers]
        if not up:
            return
        await self._release("touch", self._now(up))
        for n in up:  # only now: if the report was lost, the next gesture lifts them first
            self.fingers.pop(n, None)
        if not self.fingers:
            await self._release("touch", touch_report([]))

    async def tap(self, x, y, hold=TOUCH, times=1):
        x, y = _place(x), _place(y)
        async with self._gesture(self.lift, "touch"):
            for i in range(times):
                if i:
                    await self._report("touch", self._now(self.fingers))
                    await asyncio.sleep(AGAIN)
                await self.finger(1, "down", x, y)
                await asyncio.sleep(hold)
        self.late = self.late and hold < REPEATS  # else it was meant to stay

    async def path(self, points, pause=TICK, rest=0.0):
        """One finger goes down at the first point, visits the others and is lifted after rest."""
        points = [(_place(x), _place(y)) for x, y in points]  # all of them first: with a wrong one nothing is touched
        if not points or (len(points) - 1) * pause + rest > MAX_PATH:
            raise ValueError(f"a path needs a point and takes at most {MAX_PATH:.0f} s")
        slowly = len(points) - (SLOWLY if rest else 1)
        async with self._gesture(self.lift, "touch"):
            await self.finger(1, "down", *points[0])
            for i, (x, y) in enumerate(points[1:], 1):
                await asyncio.sleep(pause)
                if i >= slowly:
                    await self.arrived(BEHIND - 1)
                if i >= slowly or not self._behind():
                    await self.finger(1, "move", x, y)
                if i == 1 and self._going:  # reports that come late come together, and then iOS takes a later place for the first one
                    await asyncio.wait(list(self._going), timeout=SEEN)
            if rest:
                x, y = points[-1]
                for i in range(TREMBLES):
                    await asyncio.sleep(rest / TREMBLES)
                    await self.arrived(BEHIND - 1)
                    await self.finger(1, "move", abs(x - (i + 1) % 2), y)
                await self.arrived()  # else the finger would lift while it still moves

    async def pinch(self, x, y, out=True):
        """Two fingers side by side move apart, or together."""
        x, y, n = min(max(_place(x), FAR), TOP - FAR), _place(y), round(PINCH / TICK)
        async with self._gesture(self.lift, "touch"):
            for i in range(n + 1):
                apart = NEAR + (FAR - NEAR) * (i if out else n - i) / n
                self.fingers = {1: (_place(x - apart), y), 2: (_place(x + apart), y)}
                if i in (0, n) or not self._behind():
                    await self._report("touch", self._now())
                await asyncio.sleep(TICK)

    # Keys

    async def keys(self, mods, codes):
        """Exactly these keys are down now."""
        codes = [int(c) for c in codes][:MAX_KEYS]
        report = bytes([int(mods), 0, *codes, *[0] * (MAX_KEYS - len(codes))])
        if not any(report):
            await self.let_go()
            await self.arrived()
            return
        self.held = report
        await self._report("keys", report)

    async def let_go(self):
        if self.held:
            await self._release("keys", bytes(8))
        self.held = b""

    async def key(self, combos, repeat=1, hold=0.02):
        """One shortcut or several with spaces between them. All are looked up first: with an unknown one nothing is pressed."""
        chords = [keymap.chord(c, self.layout) for c in combos.split() or [""]]
        async with self._gesture(self.let_go, "keys"):
            for mods, code in [chord for chord in chords for _ in range(repeat)]:
                if self.held:
                    await self._report("keys", bytes(8))
                if mods and code:
                    await self.keys(mods, [])
                await self.keys(mods, [code] if code else [])
                await asyncio.sleep(hold)
                if mods and code:
                    await self.keys(mods, [])

    async def type(self, text, whole=False, careful=False, together=0):
        """Returns the characters the keyboard does not have. whole: if there are any, type nothing at all. careful: see press().
        together: at most so many keys go down at once, which is an experiment."""
        reports, skipped = keymap.typing(text, self.layout, min(together, MAX_KEYS))
        if whole and skipped:
            raise PhoneError("NOT_TYPED", f"nothing was typed: this keyboard has no {' '.join(dict.fromkeys(skipped))}; use paste, or leave it out")
        await self.press(reports, careful)
        return "".join(skipped)

    async def press(self, reports, careful=False):
        """What keymap.typing() makes of a text. At the end no key may be down. careful: for a second try, if on a busy PC a letter was missing or
        repeated: it waits for a quick moment again and again, not only at the beginning."""
        async with self._gesture(self.let_go, "keys"):
            for group in _groups(reports):
                for mods, code in group:
                    codes = code if isinstance(code, tuple) else (code,)
                    self.held = bytes([mods, 0, *codes, *[0] * (MAX_KEYS - len(codes))])
                    self._going.append(self._hand_over("keys", self.held))
                    await asyncio.sleep(0)  # now it sets out, before the next one
                await self.arrived()
                self.held = b""
                if careful:
                    await self._wait_for_calm("keys")

    async def consumer(self, name):
        if name in TWICE:
            await self.consumer(TWICE[name])
            await asyncio.sleep(BETWEEN)
            name = TWICE[name]
        if name not in CONSUMER:
            raise ValueError(f"unknown key: {name}")
        async with self._gesture(self._let_button_go, "consumer"):
            self.button = True
            await self._report("consumer", CONSUMER[name].to_bytes(2, "little"))
            await asyncio.sleep(0.05)

    async def _let_button_go(self):
        if self.button:
            await self._release("consumer", bytes(2))  # holding Home would call Siri
        self.button = False

    def forget(self):
        """Another iPhone comes into use. The radio has let go of everything on the one before."""
        self.fingers, self.held, self.button, self._down = {}, b"", False, {}
        self._going.clear()

    async def rest(self):
        """Nothing down, nothing held."""
        await self.lift()
        await self.let_go()
        await self._let_button_go()
