# SPDX-License-Identifier: FSL-1.1-MIT
"""Whether a mirroring that nobody uses should end.

    idle = Idle()
    idle.after = 300
    if idle.over(control.used, receiver.began):     once per second or so
        receiver.hang_up()

An input of the person or of an AI counts as use, and so does a film: something large that goes on moving. The clock of the iPhone, a cursor
that blinks and a banner that comes and goes are none.
"""

import collections
import contextlib
import time

import numpy as np

from mirrorhand.frames import Frames
from mirrorhand.model import PhoneError

LOUD = 20  # grey levels; less is noise of the video
SHARE = 0.005  # of the screen that has to look different. Estimated so that the clock stays below and a small film above, not measured on an iPhone
MOVES, WITHIN = 3, 60.0  # so many of such changes in so many seconds are a film. A banner makes two
STEP = 4  # every fourth pixel in both directions is enough
GAP = 30.0  # s without a look: this PC was asleep


class Idle:
    """Calls may come from any thread, but only one at a time."""

    def __init__(self, clock=time.monotonic):
        self.after = 0.0  # s, 0 for never
        self.clock = clock
        self._known = None  # the mirroring and the setting that _since belongs to
        self._since = 0.0  # when it began to rest, as far as the picture tells
        self._looked = 0.0
        self._last, self._changed = None, 0  # the picture at the last look
        self._moves = collections.deque(maxlen=MOVES)  # when the last large changes were

    def over(self, used, began):
        """used: the clock at the last input. began: as in airplay.Receiver. True once it has rested long enough, and then not again for as long."""
        now, before = self.clock(), self._looked
        self._looked = now
        if self._known != (began, self.after) or now - before > GAP:
            self._known, self._since, self._last = (began, self.after), now, None
            self._moves.clear()
        if not began or not self.after:
            return False
        if self._moved():
            self._moves.append(now)
            if len(self._moves) == MOVES and now - self._moves[0] <= WITHIN:
                self._since = now
        if now - max(used, self._since) < self.after:
            return False
        self._since = now
        return True

    def _moved(self):
        """Whether a large part of the screen looks different from the last time."""
        with contextlib.closing(Frames()) as frames:
            try:
                if self._last is not None and frames.latest()[2] == self._changed:
                    return False
                frame = frames.read()
            except PhoneError:  # it is locked, or its Wi-Fi is gone. What comes afterwards is another page and no movement
                self._last = None
                return False
        before, self._last, self._changed = self._last, frame.pixels[::STEP, ::STEP, :3].astype(np.int16), frame.changed
        if before is None:
            return False
        return before.shape != self._last.shape or np.mean(np.abs(self._last - before).max(axis=2) > LOUD) >= SHARE
