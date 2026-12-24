# SPDX-License-Identifier: FSL-1.1-MIT
"""Types the PIN of our own receiver on the iPhone when that asks for it, so that the person has nothing to copy.

A locked iPhone takes digits for its passcode, and Bluetooth does not say whether it is locked. So all of this has to be true, again before every digit:
- the person has begun to connect within the last minute, in the window,
- exactly one iPhone is connected over Bluetooth, and it is the one in use,
- an iPhone has asked for the PIN a moment ago and still waits for it, and no picture is there,
- MirrorHand has not typed it before, or an iPhone has got in since. A wrong PIN is never typed twice.
The window shows the PIN all the same. The reasons are in docs/adr/0044-type-the-pin.md.
"""

import asyncio
import logging
import math
import time

from mirrorhand.model import PhoneError

BEGUN = 60.0  # s after the person has begun to connect
ASKED = 20.0  # s after the question. Somebody has touched the iPhone for it, and it locks itself after 30 s at the earliest
DIALOG = 1.0  # s until the iPhone shows its field; not measured
log = logging.getLogger("pin")


class Pin:
    """Everything here runs in the event loop. control: whose turn it is and whose hands type. radio and receiver as in service.py."""

    def __init__(self, control, radio, receiver):
        self.control, self.radio, self.receiver = control, radio, receiver
        self.wanted = False  # the setting
        self.begun = -math.inf  # when the person has begun to connect
        self.tried = False  # typed, and nobody has got in since
        self.task = None

    def expect(self):
        """The person begins to connect. The question may be there already."""
        self.begun = time.monotonic()
        if self.receiver.asks_pin:
            self.asked()

    def right(self):
        """An iPhone has got in, so the person is not connecting any more."""
        self.begun, self.tried = -math.inf, False

    def asked(self):
        """An iPhone asks for the PIN."""
        self.task = asyncio.ensure_future(self._type())

    def _why_not(self):
        now, asked = time.monotonic(), self.receiver.asks_pin
        if not self.wanted:
            return "this is turned off"
        if now - self.begun > BEGUN:
            return "nobody has begun to connect within the last minute"
        if not self.radio.device() or self.radio.here() != [self.radio.device()]:
            return "not exactly one iPhone is connected"
        if self.receiver.shown:
            return "an iPhone is mirrored already"
        if not asked or now - asked > ASKED:
            return "no iPhone waits for it any more"
        return ""

    async def _type(self):
        why = "it was typed before, without success" if self.tried else self._why_not()
        if not why:
            self.tried = True  # already now: the next question may come while this one waits
            await asyncio.sleep(DIALOG)
            why = await self._digits()
        log.info("PIN: %s", f"left to the person, because {why}" if why else "typed")

    async def _digits(self):
        """Returns why it has stopped."""
        async with self.control.lock:
            for n, digit in enumerate(self.receiver.pin):
                if why := self._why_not():
                    self.tried = n > 0
                    return why
                try:
                    await self.control.hands.type(digit)
                except (PhoneError, OSError) as e:
                    return getattr(e, "code", "Windows did not send it")
        return ""
