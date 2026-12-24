# SPDX-License-Identifier: FSL-1.1-MIT
"""The mirrored picture in shared memory: one writer (airplay.py), any number of readers.

Readers are the servers of the AI agents, the app window and the local API. Each takes the newest picture when it
wants one, in under 2 ms and without a window on the screen. The layout is fixed, because the app reads it too:
4096 bytes for the header, then three slots for pictures (BGRx, top row first) that are used in turn.

Two Windows events wake readers: after the change that makes the header number s, event (s / 2) % 2 is set and the
other one reset. Whoever knows s waits for event (s / 2 + 1) % 2. That works for any number of readers.
"""

import ctypes
import ctypes.wintypes as W
import errno
import math
import os
import threading
import time
from dataclasses import dataclass

import numpy as np

from mirrorhand.model import PhoneError

MAGIC = b"MHFRAME1"
HEADER, SLOTS = 4096, 3
SLOT_SIZE = 16_800_000  # 1400 x 3000 px with 4 bytes each: more than any iPhone sends
# For an iPhone; it is there, though a still screen may send no pictures; it does not answer; one has chosen us; it is locked.
WAITING, LIVE, LOST, CONNECTING, ASLEEP = range(5)
NOBODY, SOON, NOW = range(3)  # who wants the PIN: the iPhones that were let in do not; the first one will; one asks at this moment
NAMES = {WAITING: "waiting", LIVE: "live", LOST: "lost", CONNECTING: "connecting", ASLEEP: "asleep"}
WRONG = {LOST: "the iPhone does not answer: check its Wi-Fi", ASLEEP: "the iPhone is locked: unlock it by hand"}
DEAD = 3.0  # s without a heartbeat
LATE = 3.0  # s after the end of a mirroring in which its last pictures may still arrive


class _Header(ctypes.Structure):
    _fields_ = [
        ("magic", ctypes.c_char * 8), ("slot_size", ctypes.c_uint32), ("state", ctypes.c_uint32), ("count", ctypes.c_uint64),
        ("slot", ctypes.c_uint32), ("width", ctypes.c_uint32), ("height", ctypes.c_uint32), ("stride", ctypes.c_uint32),
        ("time", ctypes.c_uint64), ("alive", ctypes.c_uint64), ("pid", ctypes.c_uint32), ("sequence", ctypes.c_uint32),
        ("name", ctypes.c_char * 64), ("model", ctypes.c_char * 32), ("pin", ctypes.c_char * 8),
        ("changed", ctypes.c_uint32), ("wants_pin", ctypes.c_uint32), ("reserved", ctypes.c_uint8 * 24),
        ("slot_count", ctypes.c_uint64 * SLOTS),
    ]


@dataclass(frozen=True)
class Frame:
    count: int  # running number
    time: float  # when it arrived, on the clock of time.perf_counter()
    pixels: np.ndarray  # height x width x 4, BGRx
    changed: int = 0  # goes up only when the content differs: a still iPhone sends 37 equal pictures per second


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.restype = k.OpenFileMappingW.restype = W.HANDLE
    k.CreateFileMappingW.argtypes = W.HANDLE, ctypes.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR
    k.OpenFileMappingW.argtypes = W.DWORD, W.BOOL, W.LPCWSTR
    k.MapViewOfFile.restype = ctypes.c_void_p
    k.MapViewOfFile.argtypes = W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t
    k.UnmapViewOfFile.argtypes = (ctypes.c_void_p,)
    k.CloseHandle.argtypes = k.SetEvent.argtypes = k.ResetEvent.argtypes = (W.HANDLE,)
    k.CreateEventW.restype = k.OpenEventW.restype = W.HANDLE
    k.CreateEventW.argtypes = ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR
    k.OpenEventW.argtypes = W.DWORD, W.BOOL, W.LPCWSTR
    k.WaitForSingleObject.argtypes = W.HANDLE, W.DWORD
    k.OpenProcess.restype = W.HANDLE
    k.OpenProcess.argtypes = W.DWORD, W.BOOL, W.DWORD
    return k


_k = _kernel()
_compare = ctypes.CDLL("ucrtbase").memcmp
_compare.argtypes = ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t


def _name():
    return os.environ.get("MIRRORHAND_FRAMES") or r"Local\MirrorHandFrames"


class _Memory:
    """The mapped memory. Mapping it once is cheap; opening it anew finds a restarted writer."""

    def __init__(self, write):
        size = HEADER + SLOTS * SLOT_SIZE
        names = [f"{_name()}.{i}" for i in (0, 1)]
        if write:
            self.events = [_k.CreateEventW(None, True, False, n) for n in names]
            self.handle = _k.CreateFileMappingW(W.HANDLE(-1), None, 0x04, 0, size, _name())  # PAGE_READWRITE
        else:
            self.events = [_k.OpenEventW(0x100000, False, n) for n in names]  # SYNCHRONIZE
            self.handle = _k.OpenFileMappingW(0x04, False, _name())  # FILE_MAP_READ
        self.address = self.handle and _k.MapViewOfFile(self.handle, 0x02 if write else 0x04, 0, 0, size)
        if not self.address:
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)
        self.header = _Header.from_address(self.address)

    def close(self):
        address, self.address = getattr(self, "address", None), None
        if address:
            _k.UnmapViewOfFile(address)
        for handle in filter(None, [self.handle, *self.events]):
            _k.CloseHandle(handle)
        self.handle, self.events = None, []

    def slot(self, i):
        return self.address + HEADER + i * SLOT_SIZE


def _runs(pid):
    """Whether this process is still there."""
    process = _k.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not process:
        return False
    try:
        return _k.WaitForSingleObject(process, 0) == 0x102  # WAIT_TIMEOUT
    finally:
        _k.CloseHandle(process)


def _short(text, size):
    """UTF-8 in at most size bytes, without half a character at the end."""
    return str(text).encode("utf-8")[:size].decode("utf-8", "ignore").encode("utf-8")


class Publisher:
    """The writing side. Raises OSError if another program writes already: whoever looks would see now this iPhone and now the other."""

    def __init__(self):
        self.lock = threading.RLock()  # the state and the pictures come from different threads
        self.began = 0.0  # when the present mirroring began, time.time(); 0.0 while there is none
        self._ended = -math.inf  # when a mirroring was over for the last time, time.monotonic()
        self._held = None  # since, as in publish(), of a picture that has not counted yet but may be the first of a new mirroring
        self._memory = m = _Memory(write=True)
        h = m.header
        if h.magic == MAGIC and h.pid != os.getpid() and time.perf_counter_ns() - h.alive < DEAD * 1e9 and _runs(h.pid):
            pid = h.pid
            m.close()
            raise OSError(errno.EEXIST, f"another program, process {pid}, already receives the picture of an iPhone")
        h.magic, h.slot_size, h.pid = MAGIC, SLOT_SIZE, os.getpid()
        h.sequence = h.sequence & ~1  # a writer that died in the middle left it odd
        for i in range(SLOTS):
            h.slot_count[i] = 0
        self.update(state=WAITING, count=0, name=b"", model=b"", pin=b"", wants_pin=NOBODY)
        self.beat()

    def update(self, **fields):
        """Change header fields so that readers never see half of the change."""
        with self.lock:
            h = self._memory.header
            h.sequence += 1
            for name, value in fields.items():
                setattr(h, name, value)
            h.sequence += 1
            if h.state in (WAITING, CONNECTING):
                self.began = 0.0
            else:
                self.began, self._held = self.began or time.time(), None
            now = h.sequence // 2 % 2
            _k.ResetEvent(self._memory.events[1 - now])
            _k.SetEvent(self._memory.events[now])

    def beat(self):
        self._memory.header.alive = time.perf_counter_ns()
        with self.lock:
            if self._held is not None and time.monotonic() - self._ended >= LATE:
                self.update(state=LIVE)  # its pipe is still open, so UxPlay has gone on with it. A still iPhone may send no second picture for a minute

    def rest(self):
        """For readers there is nobody until the next beat."""
        self._memory.header.alive = 0

    def tell(self, state=None, name=None, model=None, pin=None, wants_pin=None):
        values = {"state": state, "name": name if name is None else _short(name, 64), "model": model if model is None else _short(model, 32),
                  "pin": pin if pin is None else _short(pin, 8)}
        with self.lock:
            if wants_pin is not None and wants_pin != self._memory.header.wants_pin:
                self.update(wants_pin=wants_pin)
            if state == WAITING:
                self._ended = time.monotonic()
            if state in (WAITING, CONNECTING):
                self._held = None  # it was from the one before
            if said := {k: v for k, v in values.items() if v is not None}:
                self.update(**said)

    @property
    def state(self):
        return self._memory.header.state

    def begin(self):
        """Address of the slot for the next picture. It is invalid for readers until publish()."""
        i = (self._memory.header.slot + 1) % SLOTS
        self._memory.header.slot_count[i] = 0
        return self._memory.slot(i)

    def publish(self, width, height, stride, since=math.inf):
        """The picture at begin() is complete. since: when its pipe was opened, time.monotonic(). UxPlay opens a new one after each mirroring, so a
        picture from an older one is a late picture of the iPhone before. It must not count as one of the iPhone that has asked meanwhile."""
        h, m = self._memory.header, self._memory
        i, n = (h.slot + 1) % SLOTS, h.count + 1
        same = (h.width, h.height, h.stride) == (width, height, stride) and not _compare(m.slot(i), m.slot(h.slot), stride * height)
        h.slot_count[i] = n
        now = time.perf_counter_ns()
        with self.lock:
            # The last picture may arrive after the message that the iPhone is locked, or that it has stopped
            late = h.state in (WAITING, CONNECTING) and since <= self._ended and time.monotonic() - self._ended < LATE
            if late and h.state == CONNECTING:  # while nobody has asked, there is no new mirroring that it could belong to
                self._held = since
            self.update(slot=i, width=width, height=height, stride=stride, time=now, alive=now, count=n, state=h.state if late or h.state == ASLEEP else LIVE,
                        changed=h.changed if same else max(1, (h.changed + 1) % 2**32))
        return n

    def closed(self, since):
        """The pipe that was opened at this time is closed: what has not counted yet was indeed late."""
        with self.lock:
            if self._held == since:
                self._held = None

    def close(self):
        if self._memory.address:
            self.update(state=WAITING, count=0, pin=b"", wants_pin=NOBODY)
            self._memory.header.alive = 0
            self._memory.close()


class Frames:
    """The reading side. It never writes and survives writers that come and go."""

    def __init__(self):
        self._memory = None

    def _header(self):
        """Consistent copy of the header, None without a living writer."""
        for _ in range(2):
            if self._memory is None:
                try:
                    self._memory = _Memory(write=False)
                except OSError:
                    return None
            copy, live = _Header(), self._memory.header
            for _ in range(1000):
                before = live.sequence
                ctypes.memmove(ctypes.addressof(copy), self._memory.address, ctypes.sizeof(_Header))
                if not before & 1 and live.sequence == before:
                    break
            if copy.magic == MAGIC and time.perf_counter_ns() - copy.alive < DEAD * 1e9:
                return copy
            # Dead writer: this memory may be a leftover that only we still hold. The new one has the same name.
            self.close()
        return None

    def close(self):
        if self._memory:
            self._memory.close()
        self._memory = None

    def info(self):
        """{"state": "off" | "waiting" | "connecting" | "live" | "lost" | "asleep", "count", "name", "model", "pin", "size"}"""
        h = self._header()
        if h is None:
            return {"state": "off", "count": 0, "name": "", "model": "", "pin": "", "size": (0, 0)}
        text = {k: getattr(h, k).decode("utf-8", "replace") for k in ("name", "model", "pin")}
        return {"state": NAMES.get(h.state, "waiting"), "count": h.count, "size": (h.width, h.height), **text}

    def count(self):
        """Number of the newest picture, 0 if there is none."""
        h = self._header()
        return h.count if h and h.state == LIVE else 0

    def latest(self):
        """(number, arrival, Frame.changed) of the newest picture without copying it. Raises PhoneError if there is none."""
        h = self._header()
        if h is None:
            raise PhoneError("MIRROR_OFF", "MirrorHand is not running: start it first")
        if h.state != LIVE or not h.count:
            raise PhoneError("NO_PICTURE", WRONG.get(h.state, "on the iPhone: Control Center, Screen Mirroring, MirrorHand"))
        return h.count, h.time / 1e9, h.changed

    def read(self):
        """The newest picture as a copy. Raises PhoneError if there is none."""
        for _ in range(50):
            self.latest()  # says what is wrong if there is no picture
            h = self._header()
            if h is None:
                continue
            size = h.stride * h.height
            if not (0 < h.width * 4 <= h.stride and 0 < size <= SLOT_SIZE and h.slot < SLOTS):
                continue
            raw = np.empty(size, np.uint8)
            ctypes.memmove(raw.ctypes.data, self._memory.slot(h.slot), size)
            if self._memory.header.slot_count[h.slot] == h.count:
                pixels = raw.reshape(h.height, h.stride)[:, : h.width * 4].reshape(h.height, h.width, 4)
                return Frame(h.count, h.time / 1e9, pixels, h.changed)
        raise PhoneError("NO_PICTURE", "the picture changes faster than it can be read")

    def wait(self, after, timeout, changed=False):
        """Wait for a picture newer than number after, with changed=True for one that looks different from the one
        whose Frame.changed is after. False if none came in time."""
        end = time.perf_counter() + timeout
        while True:
            h = self._header()
            now = 0 if h is None or h.state != LIVE else h.changed if changed else h.count
            if now != after:
                return True
            left = end - time.perf_counter()
            if left <= 0:
                return False
            if h is None:
                time.sleep(min(0.05, left))
            else:  # the limit helps when two changes happen between reading the header and waiting
                _k.WaitForSingleObject(self._memory.events[(h.sequence // 2 + 1) % 2], int(min(0.25, left) * 1000) + 1)
