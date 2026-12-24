# SPDX-License-Identifier: FSL-1.1-MIT
"""Watches while a person uses the mirrored iPhone, until a skill comes out of it.

    lesson = Lesson("ch")               everything counts from now on; "ch" is the keyboard layout of the iPhone
    draft = lesson.end("Wi-Fi off")     the skill. It is not proven yet, see record.py
    lesson.close()                      or forget it

Its first step is Home: the skill has to run from anywhere. The control port tells every touch and every key. We take the picture of that
moment at once, which costs 2 ms. Its texts are read afterwards, one picture after the other: that takes 100 ms and more, and a finger
that moves sends up to 120 places a second.
"""

import contextlib
import queue
import threading
import time

from mirrorhand import keymap
from mirrorhand.eyes import Eyes
from mirrorhand.frames import Frames
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from mirrorhand.record import Recorder

PATIENCE = 60.0  # s for the texts that are not read yet when the person stops


class _Moment:
    """One picture in place of those that keep coming."""

    def __init__(self, frame, info):
        self.frame, self.info = frame, lambda: info

    def latest(self):
        return self.frame.count, self.frame.time, self.frame.changed

    def read(self):
        return self.frame


class Lesson:
    def __init__(self, layout):
        """Raises PhoneError if no iPhone is mirrored or MirrorHand is not running."""
        self._frames, self._link = Frames(), Link(PERSON)
        self._recorder, self._todo = Recorder(keymap.LAYOUTS[layout], keymap.NAMED), queue.SimpleQueue()
        self._seen = self._screen = None  # the last picture and what is on it
        self._info, self._frame = self._frames.info(), self._frames.read()
        self._events = self._link.watch(inputs=True)
        next(self._events, None)  # the state: from now on nothing gets lost
        self.started, self._after = time.time(), None
        self._readers = [threading.Thread(target=work, name="backend lesson", daemon=True) for work in (self._listen, self._read)]
        for reader in self._readers:
            reader.start()
        try:
            with contextlib.closing(Link(PERSON)) as person:  # the other one only listens
                person("consumer", usage="home")
        except PhoneError:
            self.close()
            raise

    def end(self, name, description=""):
        """What was recorded, as a skill called name. Raises PhoneError if there was nothing. A second time, only the name is another one."""
        if not self._after:
            self.close()
            for reader in self._readers:
                reader.join(PATIENCE)
            if len(self._recorder.acts) < 2:  # the first one is our own
                raise PhoneError("BAD_SKILL", "nothing was recorded, so there is nothing to save")
            self._after = Eyes().screen()  # the last touch may still show its effect
        return self._recorder.finish(self._after, name, description)

    def close(self):
        self._link.hang_up()

    def _listen(self):
        for event in self._events:
            if event.pop("event") == "input":
                if self._begins(event):
                    with contextlib.suppress(PhoneError):  # locked just now: the last picture is still the best one
                        if self._frames.latest()[2] != self._frame.changed:
                            self._frame = self._frames.read()
                self._todo.put((event, self._frame))
        self._todo.put(None)
        self._frames.close()

    @staticmethod
    def _begins(event):
        """Whether something new may begin. Of a finger, only the screen where it comes down counts, and of a key only when it goes down."""
        return event.get("phase", "down") == "down" and event.get("down") != []

    def _read(self):
        while job := self._todo.get():
            event, frame = job
            self._recorder.input(event, lambda frame=frame: self._look(frame))  # it only looks if something new begins, and not at each letter

    def _look(self, frame):
        if frame is not self._seen:
            self._seen, self._screen = frame, Eyes(_Moment(frame, self._info)).screen(-1, loaded=False)
        return self._screen
