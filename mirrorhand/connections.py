# SPDX-License-Identifier: FSL-1.1-MIT
"""The history of the mirrorings: when each one began and ended, and which iPhone it was. Nothing of what was on the screen.

    past = Connections()
    past.look(receiver.shown, receiver.began)       once per second or so
    past.known()

«ended» in the file is always the last time the mirroring was seen. So after a crash there is nothing to repair.
"""

import contextlib
import logging
import secrets
import threading
import time

from mirrorhand import devices, store
from mirrorhand.model import PhoneError

FILE = "connections.json"
KEPT = 200  # mirrorings
EVERY = 60.0  # s between two notes while one is running
SLEPT = 10.0  # s without a look: this PC was asleep, and hardly a mirroring outlives that
AGAIN = 30.0  # s that a mirroring has to go on after such a gap to be believed. The receiver needs 15 s to notice that an iPhone is gone
TEXTS, TIMES = ("id", "device", "name", "model_name"), ("began", "ended")
log = logging.getLogger(__name__)


class Connections:
    """Only the service has one, so nobody else writes the file. Calls may come from any thread."""

    def __init__(self):
        self.on = True  # whether the person wants a history. Counts from the next mirroring on
        self._lock = threading.Lock()
        self._all = None  # the oldest first; read when it is needed for the first time
        self._began = 0.0  # of the mirroring at the last look
        self._now = None  # its line; None if there is none, or if it is not noted
        self._before = None  # the line that a gap has ended, as long as its mirroring may turn out to go on
        self._since = 0.0  # the first look after the last gap
        self._looked = self._noted = 0.0  # when somebody last looked, and when the file was last written
        self._silent = False  # that the file cannot be written is in the log already

    def look(self, shown, began):
        """shown, began: as in airplay.Receiver. Raises PhoneError if the file is busy; then the next look makes up for it."""
        with self._lock:
            self._load()
            now, before = time.time(), self._looked
            began, self._looked = began if shown else 0.0, now
            if gap := now - before > SLEPT:
                self._since = now
            if self._now and (gap or began != self._began):
                self._before, self._now = self._now, None
                self._note()
            if began != self._began:
                self._began, self._before = began, None
                if began:
                    self._begin(shown[1], began)
            elif self._before and now - self._since >= AGAIN:
                self._before = None
                self._begin(shown[1], self._since)
            if self._now:
                self._now["ended"] = max(now, self._now["ended"])  # the clock may have been set back
                if not self._now["device"] and (device := devices.shown_as(shown[0])):
                    self._now.update(device=device["id"], name=device["name"], model_name=device["model_name"])
                    self._noted = 0.0
                if now - self._noted >= EVERY:
                    self._note()

    def _begin(self, name, began):
        if self.on:
            name = "".join(c for c in name if c.isprintable())[:64] or "iPhone"
            self._now = {"id": secrets.token_hex(4), "device": "", "name": name, "model_name": "", "began": began, "ended": self._looked}
            self._all = [*self._all, self._now][-KEPT:]
            self._noted = 0.0

    def known(self):
        """[{"id", "device", "name", "model_name", "began", "ended", "seconds"}, …], the newest first. ended: None as long as it is running."""
        with self._lock:
            self._load()
            return [{**line, "ended": None if line is self._now else line["ended"], "seconds": round(line["ended"] - line["began"])}
                    for line in reversed(self._all)]

    def forget(self, id=None):
        """One mirroring, or all of them. The present one is not noted again."""
        with self._lock:
            self._load()
            left = [line for line in self._all if id is not None and line["id"] != id]
            if id is not None and len(left) == len(self._all):
                raise PhoneError("BAD_REQUEST", "no connection with this id")
            try:
                store.save(FILE, left)
            except OSError as e:
                raise PhoneError("SETTINGS_BUSY", f"{FILE} cannot be changed: {e.strerror}") from None
            self._all = left
            if self._now not in left:
                self._now = None
            if self._before not in left:
                self._before = None

    def close(self):
        """MirrorHand ends, and with it the mirroring."""
        with self._lock:
            if self._now:
                self._now = None
                self._note()

    def _load(self):
        if self._all is None:
            try:
                self._all = _read()
            except OSError as e:
                raise PhoneError("SETTINGS_BUSY", f"{FILE} cannot be read: {e.strerror}") from None

    def _note(self):
        """What cannot be written now stays in the memory until the next time."""
        self._noted = time.time()
        try:
            store.save(FILE, self._all)
            self._silent = False
        except OSError as e:
            if not self._silent:
                log.warning("%s cannot be written: %s", FILE, type(e).__name__)
            self._silent = True


def _read():
    """Raises OSError if the file is only busy: taken for empty, the next note would replace it."""
    found = store.load(FILE)
    if found is None:
        with contextlib.suppress(FileNotFoundError):
            (store.home() / FILE).read_bytes()
    lines = [line for line in found if isinstance(line, dict)] if isinstance(found, list) else []
    return [{name: line[name] for name in (*TEXTS, *TIMES)} for line in lines
            if all(isinstance(line.get(name), str) for name in TEXTS) and all(type(line.get(name)) in (int, float) for name in TIMES)][-KEPT:]
