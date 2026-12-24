# SPDX-License-Identifier: FSL-1.1-MIT
"""The contacts of the iPhone, names and numbers only, over Bluetooth (Phone Book Access Profile).

Nothing happens until "contacts" is true in settings.json. What comes stays in memory: it reaches neither a file nor the log, and it is gone
as soon as the person switches this off or another iPhone is in use. Duty is the part that messages.py needs in the same way.
Reasons: docs/adr/0041-messages-and-contacts.md
"""

import contextlib
import logging
import math
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import dataclass, field

from mirrorhand import obex, rfcomm, store
from mirrorhand.gatt import visible
from mirrorhand.model import PhoneError, mistake

TARGET = bytes.fromhex("796135F0F0C511D809660800200C9A66")
POLL = 1.0  # s; how fast switching on or off and changing to another iPhone takes effect
PAUSES = 0.0, 2.0, 5.0, 15.0, 30.0, 60.0  # s before the next try, by the number of failures in a row
LASTS = 60.0  # s that a connection has to work before its end counts as the first failure again
GOODBYE = 2.0  # s for the thread at the end. While it is connecting, nobody can stop it: it then ends with the program
LOAD = 90.0  # s for all contacts; 485 with their photos took 17 s, and here the photos stay away
FRESH = 3600.0  # s after which they are read again
LARGEST = 16 << 20  # bytes of all contacts together
MOST, NUMBERS, FOUND = 20_000, 20, 50  # contacts, numbers of one of them, and answers to one search
KINDS = {"CELL": "mobile", "IPHONE": "mobile", "HOME": "home", "WORK": "work", "MAIN": "main", "FAX": "fax", "PAGER": "pager"}
PHONE = re.compile(r"\+?[\d\s().\-/\u00a0\u2010-\u2015\u202f]{3,30}")
_PARTS = re.compile(r"[\W_]+")
AWAY, CONNECTING, READY, OFF = "away", "connecting", "ready", "off"
log = logging.getLogger(__name__)


# ---- Numbers


def digits(number):
    """«+41 79 000 00 01» and «0041790000001» -> «+41790000001». Empty if it is no phone number."""
    if not PHONE.fullmatch(number.strip()):
        return ""
    number = re.sub(r"^(\s*(?:\+|00)[\d\s]{1,5})\(0\)", r"\1", number)  # «+41 (0)79 …»: from abroad nobody dials that 0
    plain = ("+" if number.strip().startswith("+") else "") + "".join(str(int(c)) for c in number if c.isdecimal())
    plain = "+" + plain[2:] if plain.startswith("00") else plain
    return plain if 3 <= len(plain.lstrip("+")) <= 15 else ""


def same(one, other):
    """Whether two results of digits() lead to the same phone: one of them may lack the country."""
    if one == other:
        return bool(one)
    if one.startswith("+") == other.startswith("+"):
        return False
    abroad, home = (one, other) if one.startswith("+") else (other, one)
    end = home[1:] if home.startswith("0") else home if len(home) >= 10 else ""  # in North America no 0 stands in front
    return len(end) >= 7 and abroad.endswith(end) and 1 <= len(abroad) - 1 - len(end) <= 3


# ---- What the iPhone sends


@dataclass(frozen=True)
class Number:
    id: str  # stands for it where the number itself must not be seen
    number: str = field(repr=False)
    kind: str = ""  # one of KINDS


@dataclass(frozen=True)
class Contact:
    name: str = field(repr=False)
    numbers: tuple[Number, ...] = field(repr=False)


def read_cards(data):
    """[(name, [(number, kind)])] of a file with vCards. Whoever has no number is left out."""
    text = re.sub(r"\r?\n[ \t]", "", data.decode("utf-8", "replace"))  # a line that begins with a space belongs to the one before
    found, name, parts, numbers = [], "", "", []
    for line in re.split("\r?\n", text):  # not splitlines(): a name could hold one of its other ends, and a number after it
        head, _, value = line.partition(":")
        key, *more = head.upper().split(";")
        key = key.rpartition(".")[2]  # «item1.TEL»
        if key == "BEGIN":
            name, parts, numbers = "", "", []
        elif key == "FN":
            name = _plain(value)
        elif key == "N":
            family, _, given = value.partition(";")
            parts = f"{_plain(given.partition(';')[0])} {_plain(family)}".strip()
        elif key == "TEL" and digits(value) and len(numbers) < NUMBERS:
            kinds = [k.rpartition("=")[2].strip('"') for piece in more for k in piece.split(",")]
            numbers.append((visible(value), next((KINDS[k] for k in kinds if k in KINDS), "")))
        elif key == "END" and numbers and len(found) < MOST:
            found.append((name or parts, numbers))
    return found


def _plain(value):
    """Without the backslashes of the format, and in one line."""
    return " ".join(visible(re.sub(r"\\(.)", lambda m: " " if m[1] in "nN" else m[1], value)).split())[:100]


def _letters(text):
    """For comparing: «Zoë» and «zoe» are the same."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


# ---- Keeping up a connection


class Duty:
    """Fetches something from the iPhone in use, as long as the person wants it and the iPhone is there. In a thread of its own.

    Subclasses fill in the capitals, _serve() and _forget(). The address of the iPhone, texts, names and numbers never get into the log."""

    WHAT = ""  # name of the setting
    SERVICE, TARGET = 0, b""  # on the iPhone
    NOTHING, ALLOW = "", ""  # code if the iPhone gives nothing, and what the person can do about it

    def __init__(self, address, tell, radio=rfcomm):
        """address() returns the Bluetooth address of the iPhone in use, empty if there is none. tell() is called after every change of state()."""
        self.problem, self.phase = "", AWAY  # problem: the code of the last failure, until it works again
        self._address, self._tell, self._radio = address, tell, radio
        self._here = self._closed = False
        self._lock, self._wake = threading.RLock(), threading.Event()
        self._client, self._whose, self._said = None, "", None  # _whose: address of the iPhone whose data is in memory
        self._ready = math.inf  # since when it works
        self._thread = threading.Thread(target=self._run, name=f"backend_{self.WHAT}", daemon=True)

    def start(self):
        self._thread.start()

    def close(self):
        self._closed = True
        self._cut()
        self._wake.set()
        if self._thread.ident:
            self._thread.join(GOODBYE)
        self._forget()

    def near(self, here):
        """Whether an iPhone is connected with this PC as its keyboard. Only then may anything be asked of it."""
        changed, self._here = here != self._here, here
        if changed or here and self._whose and self._address() not in ("", self._whose):  # another iPhone has come in the place of the first
            self.look_again()

    def look_again(self):
        """The settings or the iPhone in use may have changed. What nobody wants any more is gone when this returns."""
        self._tidy()
        self._wake.set()

    def on(self):
        found = store.load("settings.json")
        return isinstance(found, dict) and found.get(self.WHAT) is True

    def state(self):
        on = self.on()
        return {"state": self.phase if on else OFF, "problem": self.problem if on else ""}

    def must_be_on(self):
        if not self.on():
            raise PhoneError("SWITCHED_OFF", f"the person has not switched on «{self.WHAT}» in the settings of MirrorHand")

    def _wanted(self):
        """The address of the iPhone to talk to, empty if nothing may be asked now."""
        return self._address() if self._here and not self._closed and self.on() else ""

    def _tidy(self):
        """Forgets what the person does not want any more, and what comes from another iPhone."""
        with self._lock:
            if self.on() and (not self._whose or self._address() in ("", self._whose)):
                return
            self._forget()
            self._whose, self.problem = "", ""
        self._cut()
        self._say()

    def _say(self):
        now = self.state()
        if now != self._said:
            self._said = now
            self._tell()

    def _cut(self):
        if client := self._client:
            client.close()

    def _run(self):
        failures = 0
        while not self._closed:
            self._tidy()
            with self._lock:
                address = self._wanted()
                if address and self._whose and address != self._whose:
                    self._forget()  # another iPhone since _tidy()
                self._whose = address or self._whose
            if address:
                self._ready = math.inf
                self._be(CONNECTING)
                try:
                    self._serve(address)
                    failures = 0
                except PhoneError as e:
                    failures = self._failed(failures, e)
                except Exception as e:  # not its message: it could quote what the iPhone has sent
                    failures = self._failed(failures, PhoneError("INTERNAL", mistake(e)))
                self._be(AWAY)
            else:
                failures = 0
            self._wake.wait(max(POLL, PAUSES[min(failures, len(PAUSES) - 1)]))
            self._wake.clear()

    def _failed(self, failures, e):
        """The failures in a row, with this one."""
        if self._wanted():  # otherwise the person has ended it, or the iPhone has gone
            if e.code != self.problem:
                log.warning("%s: %s", self.WHAT, e)
            self.problem = e.code
            self._say()
        return 1 if time.monotonic() - self._ready >= LASTS else failures + 1

    def _be(self, phase):
        if phase == READY:
            self.problem, self._ready = "", time.monotonic()
        self.phase = phase
        self._say()

    @contextlib.contextmanager
    def _connection(self, address):
        """The conversation with the service of the iPhone. Whatever goes wrong with it becomes a PhoneError."""
        client = obex.Client(self._radio.connect(address, self.SERVICE))
        self._client = client
        try:
            if self._wanted() != address:  # it was switched off while this was connecting
                raise obex.Broken("not wanted any more")
            client.connect(self.TARGET)
            yield client
        except obex.Broken as e:
            raise PhoneError("NO_BLUETOOTH", f"no answer over Bluetooth: {e}") from None
        except obex.Refused as e:
            raise PhoneError(self.NOTHING, f"the iPhone says {e}; {self.ALLOW}") from None
        finally:
            self._client = None
            client.close()


class Contacts(Duty):
    """All contacts that have a number."""

    WHAT, SERVICE, TARGET = "contacts", rfcomm.CONTACTS, TARGET
    NOTHING = "NO_CONTACTS"
    ALLOW = "on the iPhone, open Settings > Bluetooth > (i) next to this PC and switch on Sync Contacts"

    def __init__(self, *given):
        super().__init__(*given)
        self._forget()

    def _forget(self):
        with self._lock:
            self._all, self._ids, self._loaded = (), {}, None

    def state(self):
        return {**super().state(), "count": len(self._all)}

    def _serve(self, address):
        while self._wanted() == address:
            if self._loaded is None or time.monotonic() - self._loaded > FRESH:
                with self._connection(address) as client:
                    self._keep(address, read_cards(book(client).body))
            if self.phase != READY:
                self._be(READY)
            self._wake.wait(POLL)
            self._wake.clear()

    def _keep(self, address, cards):
        with self._lock:
            if self._whose != address:
                return  # switched off in the meantime
            before, self._ids = self._ids, {}
            self._all = tuple(Contact(name, tuple(self._number(before, name, *n) for n in numbers)) for name, numbers in cards)
            self._loaded = time.monotonic()

    def _number(self, before, name, number, kind):
        """With the id that it had before: a program may have asked for it just now."""
        key = name, number
        found = Number(before.get(key) or secrets.token_hex(6), number, kind)
        self._ids[key] = found.id
        return found

    def find(self, query=""):
        """Contacts of whose name each word of the query begins a word, or that have a number with these digits. At most FOUND."""
        self.must_be_on()
        self._tidy()
        words, part = [w for w in _PARTS.split(_letters(query)) if w], re.sub(r"\D", "", query)
        number = part.lstrip("0") if len(part) >= 3 and not re.search(r"[^\W\d]", query) else ""

        def fits(contact):
            if number:
                return any(number in digits(n.number) for n in contact.numbers)
            name = _PARTS.split(_letters(contact.name))
            return all(any(n.startswith(w) for n in name) for w in words) and bool(words or not query.strip())  # «´» alone is not everybody

        return sorted((c for c in self._all if fits(c)), key=lambda c: _letters(c.name))[:FOUND]

    def name(self, number):
        """Of the contact with this number. Empty if there is none, or if several could be meant."""
        plain = digits(number)
        names = {c.name for c in self._all if any(same(digits(n.number), plain) for n in c.numbers)} if plain else set()
        return names.pop() if len(names) == 1 else ""

    def number(self, id):
        """The number behind an id, empty without one."""
        return next((n.number for c in self._all for n in c.numbers if n.id == id), "")


def book(client, wait=LOAD):
    """Asks for all contacts, only version, name and numbers of each. The rest, above all the photos, would only take time."""
    only = 1 << 0 | 1 << 1 | 1 << 2 | 1 << 7
    return client.get("x-bt/phonebook", "telecom/pb.vcf", {0x06: (only, 8), 0x07: (1, 1), 0x04: (0xFFFF, 2)}, wait=wait, most=LARGEST)
