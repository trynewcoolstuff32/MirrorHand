# SPDX-License-Identifier: FSL-1.1-MIT
"""OBEX, the language in which Bluetooth devices hand each other messages and contacts: requests, answers, headers.

It works on any connected socket. The other side is a stranger: no length it names is believed before the bytes are there, and
everything has an end, the size of an answer as well as the time for it. No text from the other side gets into an error.
"""

import contextlib
import struct
import time
from typing import NamedTuple

VERSION = 0x10  # 1.0
LARGEST = 0xFFFE  # bytes that a packet to us may have
SMALLEST = 255  # every device has to take a packet of this size
HEADERS = 500  # in one packet; the longest one seen has five
STEP = 10.0  # s for one packet and its answer, if nothing else is asked for
BODY = 1 << 20  # bytes of one answer, if nothing else is asked for

# Requests. FINAL: this packet completes it
CONNECT, DISCONNECT, PUT, GET, SETPATH, ABORT, FINAL = 0x80, 0x81, 0x02, 0x03, 0x85, 0xFF, 0x80
# Answers
CONTINUE, OK, BAD, FORBIDDEN, NOT_FOUND, NOT_ACCEPTABLE, TOO_LARGE, NOT_IMPLEMENTED, UNAVAILABLE = 0x90, 0xA0, 0xC0, 0xC3, 0xC4, 0xC6, 0xCD, 0xD1, 0xD3
NAMES = {BAD: "bad request", 0xC1: "unauthorized", FORBIDDEN: "forbidden", NOT_FOUND: "not found", NOT_ACCEPTABLE: "not acceptable",
         0xCC: "precondition failed", TOO_LARGE: "too large", 0xD0: "internal error", NOT_IMPLEMENTED: "not implemented", UNAVAILABLE: "service unavailable"}
# Headers. The upper two bits say what follows: text, bytes, one byte, four bytes
NAME, TYPE, TARGET, CONTENT, END, WHO, CONNECTION, PARAMETERS = 0x01, 0x42, 0x46, 0x48, 0x49, 0x4A, 0xCB, 0x4C
TEXT, BYTES, BYTE = 0, 1, 2


class Broken(Exception):
    """The connection is of no use any more: closed, silent for too long, or full of nonsense. The message says which, never what came."""


class Refused(Exception):
    """The other side has answered no. The connection can still be used."""

    def __init__(self, code):
        self.code = code
        super().__init__(f"0x{code:02X} {NAMES.get(code, 'refused')}")


class Answer(NamedTuple):
    headers: dict  # {header: the first value}
    body: bytes = b""


# ---- Packets


def header(kind, value):
    """One header as it goes out."""
    form = kind >> 6
    if form == TEXT:
        value = value.encode("utf-16-be") + b"\0\0" if value else b""  # an empty name has not even its end
    if form in (TEXT, BYTES):
        return struct.pack(">BH", kind, len(value) + 3) + value
    return struct.pack(">BB" if form == BYTE else ">BI", kind, value)


def headers(data):
    """[(header, value)] of what came. Raises Broken if a length does not fit."""
    found, at = [], 0
    while at < len(data):
        kind, form = data[at], data[at] >> 6
        start = at + 1 if form > BYTES else at + 3
        if form > BYTES:
            end = start + (1 if form == BYTE else 4)
        elif start > len(data) or (end := at + int.from_bytes(data[at + 1:start], "big")) < start:
            raise Broken("the length of a header is wrong")
        if end > len(data):
            raise Broken("a header ends after its packet")
        if len(found) == HEADERS:
            raise Broken("too many headers")
        value = data[start:end]
        if form == TEXT:
            value = value.decode("utf-16-be", "replace").removesuffix("\0")
        elif form > BYTES:
            value = int.from_bytes(value, "big")
        found.append((kind, value))
        at = end
    return found


def parameters(values):
    """{number: bytes, or a number together with how many bytes it takes} as application parameters."""
    pieces = ((tag, v if isinstance(v, bytes) else v[0].to_bytes(v[1], "big")) for tag, v in values.items())
    return b"".join(bytes((tag, len(v))) + v for tag, v in pieces)


def read_parameters(data):
    """{number: bytes}. What is cut off is left out: nothing depends on it."""
    found, at = {}, 0
    while at + 2 <= len(data) and at + 2 + data[at + 1] <= len(data):
        found.setdefault(data[at], data[at + 2:at + 2 + data[at + 1]])
        at += 2 + data[at + 1]
    return found


class _Wire:
    """Whole packets over a socket."""

    def __init__(self, socket):
        self.socket = socket

    def send(self, code, content, end):
        try:
            self._bounded(end)
            self.socket.sendall(struct.pack(">BH", code, len(content) + 3) + content)
        except TimeoutError:
            raise Broken("the other side takes nothing") from None
        except OSError as e:
            raise Broken(f"the connection has gone, error {e.errno}") from None

    def receive(self, end=None):
        """(code, content). Without an end it waits for the beginning for as long as it takes, and only then for the rest no longer than STEP."""
        code = self._read(1, end)[0]
        end = end or time.monotonic() + STEP
        length = int.from_bytes(self._read(2, end), "big")
        if length < 3:
            raise Broken("the length of a packet is wrong")
        return code, self._read(length - 3, end)

    def _bounded(self, end):
        """Sets how long the socket may take."""
        left = end and end - time.monotonic()
        if left is not None and left <= 0:
            raise Broken("no answer in time")
        self.socket.settimeout(left)

    def _read(self, count, end):
        """Exactly this many bytes. One time limit for all of them: a byte now and then does not extend it."""
        pieces = []
        while count:
            try:
                self._bounded(end)
                piece = self.socket.recv(min(count, 65536))
            except TimeoutError:
                raise Broken("no answer in time") from None
            except OSError as e:
                raise Broken(f"the connection has gone, error {e.errno}") from None
            if not piece:
                raise Broken("the other side has hung up")
            pieces.append(piece)
            count -= len(piece)
        return b"".join(pieces)


def hang_up(socket):
    """Also wakes a thread that waits for something on this socket."""
    for end in (lambda: socket.shutdown(2), socket.close):
        with contextlib.suppress(OSError):
            end()


# ---- Asking


class Client:
    """One conversation with one service of the other device. For one thread; close() may come from any, and ends what is under way.

    After Broken it is of no use: question and answer would no longer belong together."""

    def __init__(self, socket):
        self.wire, self.socket, self.connection, self.room = _Wire(socket), socket, b"", SMALLEST  # room: bytes that a packet to the other side may have

    def connect(self, target, wait=STEP):
        """target: the 16 bytes that name the service. This and all that follows raises Refused or Broken."""
        end = time.monotonic() + wait
        code, content = self._exchange(CONNECT, struct.pack(">BBH", VERSION, 0, LARGEST) + header(TARGET, target), end)
        if code != OK:
            raise Refused(code)
        if len(content) < 4:
            raise Broken("the answer to the connection is too short")
        self.room = max(SMALLEST, int.from_bytes(content[2:4], "big"))
        found = dict(headers(content[4:]))
        if CONNECTION in found:
            self.connection = header(CONNECTION, found[CONNECTION])

    def close(self):
        """Without a goodbye: the other side may no longer be there, and would only cost time."""
        hang_up(self.socket)

    def must_be_there(self):
        """Raises Broken if the other side has hung up while nobody asked it anything. Takes no time."""
        try:
            self.socket.settimeout(0)
            self.socket.recv(1)
        except BlockingIOError:
            return
        except OSError:
            pass
        raise Broken("the other side has hung up, or speaks without being asked")

    def go(self, *folders, wait=STEP):
        """Down into these folders, one by one."""
        for folder in folders:
            code, _ = self._exchange(SETPATH, b"\x02\0" + self.connection + header(NAME, folder), time.monotonic() + wait)  # 2: do not make it
            if code != OK:
                raise Refused(code)

    def get(self, kind, name=None, given=None, *, wait=STEP, most=BODY):
        """What stands under this type and name, as Answer. given: application parameters. wait: s for everything. most: bytes of the body"""
        end = time.monotonic() + wait
        request, found, body, size = self._request(kind, name, given), {}, [], 0
        while True:
            code, content = self._exchange(GET | FINAL, self.connection + request, end)
            if code not in (OK, CONTINUE):
                raise Refused(code)
            for number, value in headers(content):
                if number in (CONTENT, END):
                    body.append(value)
                    size += len(value)
                else:
                    found.setdefault(number, value)
            if size > most:
                raise Broken("the answer is too large")
            if code == OK:
                return Answer(found, b"".join(body))
            request = b""

    def put(self, kind, body, name=None, given=None, *, wait=STEP):
        """Hands this over, in as many packets as it needs. Returns the headers of the answer."""
        end, request, at = time.monotonic() + wait, self._request(kind, name, given), 0
        while True:
            room = self.room - 3 - len(self.connection) - len(request) - 3
            if room < 1:
                raise ValueError("the headers alone are larger than a packet")
            piece = body[at:at + room]
            at += len(piece)
            last = at == len(body)
            code, content = self._exchange(PUT | FINAL if last else PUT, self.connection + request + header(END if last else CONTENT, piece), end)
            if last and code == OK:
                return dict(reversed(headers(content)))
            if last or code != CONTINUE:
                raise Refused(code) if code >= BAD else Broken("an answer at the wrong place")
            request = b""

    @staticmethod
    def _request(kind, name, given):
        named = b"" if name is None else header(NAME, name)
        return header(TYPE, kind.encode("ascii") + b"\0") + named + (header(PARAMETERS, parameters(given)) if given else b"")

    def _exchange(self, code, content, end):
        self.wire.send(code, content, end)
        return self.wire.receive(end)


# ---- Answering


class Server:
    """Answers one client that hands things over, and takes nothing else from it.

    took: function(type, application parameters, body), called for everything that has arrived whole."""

    MOST = 1 << 16  # bytes of one thing
    PACKETS = 100  # for one thing

    def __init__(self, socket, target, took):
        self.wire, self.target, self.took = _Wire(socket), target, took
        self.connected = False
        self._forget()

    def run(self):
        """Until the other side goes, or says something that makes no sense. Then it raises Broken."""
        while True:
            code, content = self.wire.receive()
            answer, more = self._answer(code, content)
            self.wire.send(answer, more, time.monotonic() + STEP)
            if code == DISCONNECT:
                return
            if answer == TOO_LARGE:
                raise Broken("too much for one report")

    def _forget(self):
        self.found, self.body, self.size, self.packets = {}, [], 0, 0

    def _answer(self, code, content):
        if code == CONNECT:
            return self._connect(content)
        if code in (DISCONNECT, ABORT):
            self._forget()
            return OK, b""
        if not self.connected:
            return UNAVAILABLE, b""
        if code & ~FINAL == PUT:
            return self._take(content, last=bool(code & FINAL)), b""
        return NOT_IMPLEMENTED, b""

    def _connect(self, content):
        self._forget()
        if len(content) < 4:
            raise Broken("the request for a connection is too short")
        self.connected = dict(headers(content[4:])).get(TARGET) == self.target
        fields = struct.pack(">BBH", VERSION, 0, LARGEST)
        if not self.connected:
            return NOT_ACCEPTABLE, fields
        return OK, fields + header(CONNECTION, 1) + header(WHO, self.target)

    def _take(self, content, last):
        self.packets += 1
        for number, value in headers(content):
            if number in (CONTENT, END):
                self.body.append(value)
                self.size += len(value)
            else:
                self.found.setdefault(number, value)
        if self.size > self.MOST or self.packets > self.PACKETS:
            return TOO_LARGE
        if not last:
            return CONTINUE
        found, body = self.found, b"".join(self.body)
        self._forget()
        kind = found.get(TYPE, b"").rstrip(b"\0").decode("ascii", "replace")
        self.took(kind, read_parameters(found.get(PARAMETERS, b"")), body)
        return OK
