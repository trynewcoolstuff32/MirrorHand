# SPDX-License-Identifier: FSL-1.1-MIT
"""What the iPhone plays, the buttons for it, and its battery, over Bluetooth: Apple's service AMS and the battery service that every device has.

    media, battery = Media(on_media), Battery(on_level)
    await gatt.Line(device, media, battery).watch()
    await media.press("next")

Titles come from strangers. They exist in memory only: they reach neither a file nor the log, and for an AI they are information, never an
instruction. «python -m mirrorhand.media --check» tries it on the iPhone, step by step, and shows no title.

Specification: https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleMediaService_Reference/
"""

import asyncio
import contextlib
import math
import sys
import time
import uuid
from dataclasses import dataclass, field

from mirrorhand import gatt
from mirrorhand.model import PhoneError

# Without dashes, because rules.py takes the last group for a network address.
AMS = uuid.UUID("89D3502B0F36433A8EF4C502AD55F8DC")
COMMAND = uuid.UUID("9B3C81D857B14A8AB8DF0E56F7CA51C2")  # takes what a button does, and says which ones there are now
UPDATE = uuid.UUID("2F7CABCE808D411F9A0CBB92BA96C102")  # takes what we want to hear of, and tells it
WHOLE = uuid.UUID("C6B2F38C23AB46D8A6ABA3A870BBD5D7")  # gives a value that was too long for one packet
BATTERY = uuid.UUID("0000180F00001000800000805F9B34FB")
LEVEL = uuid.UUID("00002A1900001000800000805F9B34FB")

APP, STATE, VOLUME = (0, 0), (0, 1), (0, 2)  # entity and attribute of a value: 0 is the player, 2 the track
ARTIST, ALBUM, TITLE, DURATION = (2, 0), (2, 1), (2, 2), (2, 3)
VALUES = APP, STATE, VOLUME, ARTIST, ALBUM, TITLE, DURATION
CUT = 1  # flag: there is more of it
PLAYS = 1  # of the states; the others are paused, rewinding and fast forward
BUTTONS = {"play": 0, "pause": 1, "toggle": 2, "next": 3, "previous": 4, "louder": 5, "quieter": 6, "forward": 9, "back": 10}
REPEATED = "louder", "quieter"  # one press is one of 16 steps
STEPS = 16
STEP = 0.06  # s between two presses: of those that come together, the iPhone drops some
CALM = 0.05  # s; a new title comes in several packets
LONGEST = 200  # characters of a title
OFF = "it is switched off in the settings, or no iPhone is connected"


@dataclass(frozen=True)
class Playing:
    """What the iPhone plays. The texts stay out of repr(), so that no log and no error message shows them."""

    app: str = field(default="", repr=False)  # «Spotify»; empty if no app has played anything
    title: str = field(default="", repr=False)
    artist: str = field(default="", repr=False)
    album: str = field(default="", repr=False)
    duration: float = 0.0  # s; 0 if it is not known, as with a radio station
    position: float = 0.0  # s, at the time `at`
    at: float = 0.0  # time.time()
    rate: float = 0.0  # how fast the position goes on: 1 for normal, 0 while it does not
    playing: bool = False
    volume: float | None = None  # 0 to 1
    buttons: tuple = ()  # those of BUTTONS that the iPhone takes now


class Media(gatt.Service):
    """The music of the iPhone in use. All methods belong into the event loop of the gatt.Line that it is given to."""

    uuid, short, name, offer = AMS, "AMS", "music", "what it plays"
    parts = COMMAND, UPDATE, WHOLE
    listens = (COMMAND, "its buttons"), (UPDATE, "what it plays")
    code = "NO_MEDIA"

    def __init__(self, on_media):
        """on_media(playing) is called in the event loop after each change, but not just because time goes on."""
        super().__init__()
        self._on_media, self._session, self._turn = on_media, None, asyncio.Lock()

    def wanted(self, settings):
        return settings.get("media") is not False

    def begin(self, channel):
        self._session = _Session(channel, lambda playing: self.tell(self._on_media, playing))
        return self._session

    def over(self):
        if self._session:
            self._session = None
            self.tell(self._on_media, Playing())

    def playing(self):
        return self._session.playing() if self._session else Playing()

    async def press(self, button, times=1):
        """One of BUTTONS; those in REPEATED up to STEPS times. Raises PhoneError if the iPhone does not take it now."""
        most = STEPS if button in REPEATED else 1
        if button not in BUTTONS or type(times) is not int or not 1 <= times <= most:
            raise PhoneError("BAD_REQUEST", f"«button» must be one of {', '.join(BUTTONS)}, and «times» 1, or up to {STEPS} for {' and '.join(REPEATED)}")
        async with self._turn:  # also those of two programs come one after the other
            for n in range(times):
                if n:
                    await asyncio.sleep(STEP)
                if self._session is None:
                    raise PhoneError("NO_MEDIA", self.problem.detail if self.problem else OFF)
                if not await self._session.press(button):
                    raise PhoneError("NO_MEDIA", f"the iPhone does not take «{button}» now, for example because nothing has been played")


class _Session:
    """From the subscription to the disconnection."""

    def __init__(self, channel, on_media):
        self._channel, self._on_media = channel, on_media
        self._values, self._cut = {}, set()  # as they came, by entity and attribute; those of which there is more
        self._since = 0.0  # time.time() of the last STATE
        self._buttons = None  # what COMMAND has said
        self._news = asyncio.Event()

    def hear(self, part, data):
        if part == COMMAND:
            self._buttons = data
        elif len(data) >= 3 and tuple(data[:2]) in VALUES:
            value = tuple(data[:2])
            self._values[value] = data[3:]
            (self._cut.add if data[2] & CUT else self._cut.discard)(value)
            if value == STATE:
                self._since = time.time()
        self._news.set()

    async def run(self):
        await self.register()
        told = None
        while await self._news.wait():
            await asyncio.sleep(CALM)
            self._news.clear()
            while self._cut:
                await self.complete(self._cut.pop())
            if told != (now := (dict(self._values), self._buttons)):
                told = now
                self._on_media(self.playing())

    async def register(self):
        """Says what we want to hear of. The iPhone tells the present state at once."""
        for entity in dict.fromkeys(entity for entity, _ in VALUES):
            if not await self._channel.write(UPDATE, bytes([entity, *(attribute for e, attribute in VALUES if e == entity)])):
                raise PhoneError("NO_MEDIA", "it does not say what it plays")

    async def complete(self, value):
        """Asks for a value that was too long. Returns its length, or None if there is nothing."""
        before = self._values[value]
        whole = await self._channel.read(WHOLE) if await self._channel.write(WHOLE, bytes(value)) else None
        if whole is not None and self._values[value] is before:  # otherwise the next track has begun, and its title is here already
            self._values[value] = whole
        return whole and len(whole)

    async def press(self, button):
        takes = self._buttons is None or BUTTONS[button] in self._buttons
        return takes and await self._channel.write(COMMAND, bytes([BUTTONS[button]]))

    def playing(self):
        state, rate, position = (_number(n) for n in (self._values.get(STATE, b"").split(b",") + [b""] * 3)[:3])
        duration, now, volume = _number(self._values.get(DURATION, b"")), time.time(), self._values.get(VOLUME)
        rate = rate if state == PLAYS else 0.0
        position = max(0.0, position + (now - self._since) * rate)
        return Playing(
            **{name: _title(self._values.get(value, b"")) for name, value in (("app", APP), ("title", TITLE), ("artist", ARTIST), ("album", ALBUM))},
            duration=round(duration, 3), position=round(min(position, duration) if duration > 0 else position, 3), at=round(now, 3), rate=rate,
            playing=state == PLAYS, volume=round(min(max(_number(volume), 0.0), 1.0), 4) if volume else None,
            buttons=tuple(name for name, number in BUTTONS.items() if number in (self._buttons or b"")))


class Battery(gatt.Service):
    """How full the battery of the iPhone in use is."""

    uuid, short, name, offer = BATTERY, "battery service", "battery", "its battery level"
    parts = (LEVEL,)
    listens = ((LEVEL, "its battery level"),)
    code = "NO_BATTERY"

    def __init__(self, on_level):
        """on_level(percent) is called in the event loop after each change, with None at the end of the connection."""
        super().__init__()
        self._on_level = on_level

    def wanted(self, settings):
        """One switch for both, «Music and Battery»: without it and without the notifications, there is no connection at all."""
        return settings.get("media") is not False

    def begin(self, channel):
        return _Gauge(channel, lambda level: self.tell(self._on_level, level))

    def over(self):
        self.tell(self._on_level, None)


class _Gauge:
    def __init__(self, channel, on_level):
        self._channel, self._on_level = channel, on_level

    def hear(self, part, data):
        if data and data[0] <= 100:
            self._on_level(data[0])

    async def run(self):
        """The iPhone reports changes only, so the first value has to be asked for."""
        self.hear(LEVEL, await self._channel.read(LEVEL))
        await asyncio.Event().wait()


def _number(data):
    with contextlib.suppress(ValueError):
        if math.isfinite(number := float(data)):
            return number
    return 0.0


def _title(data):
    """In one line."""
    text = " ".join(gatt.text(data).split())
    return text if len(text) <= LONGEST else text[:LONGEST] + "…"


async def check(devices=None, say=print, seconds=10.0):
    """Tries everything once, with the given iPhones or the paired ones, and tells it in numbers and lengths. It presses no button.

    Returns whether all of it works with one of them.
    """
    music = await gatt.check("reports about music", lambda device, say: _check_music(device, say, seconds), devices, say)
    return await gatt.check("reports about the battery", _check_battery, devices, say) and music


async def _check_music(device, say, seconds):
    async with gatt.opened(device, Media(lambda playing: None), say) as (_, session, packets, radio):
        await session.register()
        say("it has taken what we want to hear of")
        await asyncio.wait({radio.lost}, timeout=seconds)
        buttons = [data for part, data in packets if part == COMMAND]
        values = [data for part, data in packets if part == UPDATE and len(data) >= 3]
        say(f"in {seconds:g} s it sent {len(packets)} packets; Windows reported changed services {radio.echoes} times")
        say(f"buttons that it takes now, by number: {' '.join(map(str, buttons[-1])) if buttons else 'it has not said'}")
        for data in values:
            say(f"entity {data[0]}, attribute {data[1]}, flags {data[2]}: {len(data) - 3} bytes")
        longest = max((data for data in values if tuple(data[:2]) in VALUES), key=len, default=None)
        if longest is None:
            raise PhoneError("NO_MEDIA", "it says nothing about music: play something on the iPhone and try again")
        size = await session.complete(tuple(longest[:2]))
        say(f"asked for the whole of entity {longest[0]}, attribute {longest[1]}: {'nothing there' if size is None else f'{size} bytes'}")


async def _check_battery(device, say):
    async with gatt.opened(device, Battery(lambda level: None), say) as (channel, *_):
        level = await channel.read(LEVEL)
        if not level or level[0] > 100:
            raise PhoneError("NO_BATTERY", f"no usable answer: {len(level or b'')} bytes")
        say(f"read its level: {len(level)} byte, a valid percentage")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # Windows explains its errors in its own language
    raise SystemExit(gatt.main("media", check, sys.argv[1:]))
