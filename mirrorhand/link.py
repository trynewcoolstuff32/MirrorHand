# SPDX-License-Identifier: FSL-1.1-MIT
"""The way to MirrorHand for every program on this PC. To the control port: one line there, one line back.

What moves the iPhone goes out once and never again: if the answer is missing, nobody knows whether it was done.
"""

import contextlib
import json
import os
import re
import select
import socket
import unicodedata

from mirrorhand import store
from mirrorhand.model import PhoneError

PORT = 8765
ANSWER = 90.0  # s; the longest gesture takes 15 s, typing a long text more
# What moves the iPhone.
ACTIONS = {"finger", "keys", "touch", "path", "swipe", "pinch", "type", "key", "consumer"}
HUMAN = "human"  # at the control port the person's own programs have this name. It may do everything, and nobody is asked
PERSON = object()  # says to Link that this is one of them. Not a text: so no name from outside can become the person


PARTS = re.compile(r"(?i)skill .*|website test|extra screen|mirrorhand")  # what the parts of MirrorHand are called that the person has started
# Nothing to see, although Unicode calls them letters and signs
_BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\ufe00-\ufe0f\U000e0100-\U000e01ef]")


LONGEST = 200  # letters of a name that anybody looks at. Unicode makes up to 18 out of one, and a very long name would hold up every gesture


class Ours(str):
    """The name of a part of MirrorHand. At its end the person's window lets everybody of that name go on, so no program from outside may have it."""


def port():
    return int(os.environ.get("MIRRORHAND_CONTROL") or PORT)


def shown(name):
    """A name as the person sees it, without what they would not see. Raises PhoneError for the one that belongs to them."""
    signs = _BLANK.sub("", unicodedata.normalize("NFKC", str(name)[:LONGEST]))
    name = " ".join("".join(c for c in signs if c.isspace() or unicodedata.category(c)[0] != "C").split())[:40].rstrip()
    if name.casefold() == HUMAN:
        raise PhoneError("NOT_ALLOWED", "this name belongs to the person: nobody approves what they do, and nothing is hidden from them")
    return name


def program(name):
    """The name of a program, for the person. Raises PhoneError for one that belongs to them or, unless it comes as Ours, to a part of MirrorHand."""
    clean = shown(name)
    if isinstance(name, Ours):
        return Ours(clean)
    if PARTS.fullmatch(clean):
        raise PhoneError("NOT_ALLOWED", "this name belongs to a part of MirrorHand")
    return clean


def api(request, wait=10.0, **fields):
    """One request to the local API and its answer: api("POST /v1/studio", page="skills"). Raises PhoneError."""
    entry, body = store.load("api.json"), json.dumps(fields).encode()
    try:
        with socket.create_connection(("127.0.0.1", entry["port"]), wait) as s:
            head = (f"{request} HTTP/1.1", f"Host: 127.0.0.1:{entry['port']}", f"Authorization: Bearer {entry['token']}",
                    "Content-Type: application/json", f"Content-Length: {len(body)}", "", "")
            s.sendall("\r\n".join(head).encode() + body)
            answer = json.loads(b"".join(iter(lambda: s.recv(65536), b"")).partition(b"\r\n\r\n")[2])
    except (OSError, ValueError, TypeError, KeyError):  # nobody there, or none of ours
        raise PhoneError("NOT_RUNNING", "the local API of MirrorHand does not answer: start MirrorHand first") from None
    if not answer.pop("ok", False):
        raise PhoneError(answer.get("code", "ERROR"), answer.get("detail", ""))
    return answer


class Link:
    """who: PERSON for the person's own programs, otherwise the name shown to the person, such as «Claude»."""

    def __init__(self, who):
        self.who = HUMAN if who is PERSON else program(who)
        self.socket = self.lines = None

    def close(self):
        for thing in (self.lines, self.socket):
            if thing:
                with contextlib.suppress(OSError):
                    thing.close()
        self.socket = self.lines = None

    def _open(self):
        try:
            self.token = (store.home() / "token").read_text("ascii")
            self.socket = socket.create_connection(("127.0.0.1", port()), timeout=5)
        except OSError:
            raise PhoneError("NOT_RUNNING", "MirrorHand is not running: start it first") from None
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.lines = self.socket.makefile("rb")

    def _exchange(self, message, wait):
        self.socket.settimeout(wait)
        self.socket.sendall((json.dumps({**message, "who": self.who, "token": self.token}) + "\n").encode())
        return self.lines.readline()

    @staticmethod
    def _lost(cmd, code, detail):
        return PhoneError("UNKNOWN_RESULT", detail + ": look at the screen before you repeat it") if cmd in ACTIONS else PhoneError(code, detail)

    def _stale(self):
        """The other side has closed, for example because the service was started again."""
        return bool(select.select([self.socket], [], [], 0)[0])  # nothing is expected now, so this can only be the end

    def __call__(self, cmd, wait=ANSWER, **fields):
        """Send a command and return its answer. Raises PhoneError."""
        if self.socket and self._stale():
            self.close()
        again = cmd not in ACTIONS and self.socket is not None
        if self.socket is None:
            self._open()
        try:
            line = self._exchange({"cmd": cmd, **fields}, wait)
        except TimeoutError:
            self.close()  # a late answer must not count for the next command
            raise self._lost(cmd, "NO_ANSWER", f"no answer to «{cmd}» within {wait:.0f} s") from None
        except OSError:
            line = b""
        if not line.endswith(b"\n"):  # nothing, or half an answer
            self.close()
            if again:  # the service was started again
                return self(cmd, wait, **fields)
            raise self._lost(cmd, "NOT_RUNNING", "MirrorHand closed the connection")
        answer = json.loads(line)
        if not answer.pop("ok", False):
            raise PhoneError(answer.get("code", "ERROR"), answer.get("detail", ""))
        return answer

    def hang_up(self):
        """Ends watch() from another thread: the service answers the end of our side with that of its own."""
        with contextlib.suppress(OSError, AttributeError):  # closed already
            self.socket.shutdown(socket.SHUT_WR)

    def watch(self, inputs=False):
        """Yields every change of state, with inputs=True also what is being pressed. Ends when the service ends."""
        self._open()
        try:
            self.socket.settimeout(None)
            self.socket.sendall((json.dumps({"cmd": "watch", "inputs": inputs, "who": self.who, "token": self.token}) + "\n").encode())
            while (line := self.lines.readline()).endswith(b"\n"):
                yield json.loads(line)
        except OSError:
            return
        finally:
            self.close()
