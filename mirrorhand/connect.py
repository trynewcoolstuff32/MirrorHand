# SPDX-License-Identifier: FSL-1.1-MIT
"""Starts the mirroring as the person would: Control Center, «Screen Mirroring», the row of this PC. When they press a button, or by
itself after a short break. After a long one it only says that the iPhone is here, because that is locked then.

Until it runs there is no picture, so these touches are blind. That is why
- both places come from a look with a picture: once for each iPhone and each set of receivers in the network. The list stands elsewhere
  without one, and _lower() says how much,
- a touch in the list needs the same receivers as at that look, and the announcement of this one. Otherwise the picture could go to a television.
  Only if this PC stood above all others, some of them may be missing: a television on standby does not always answer, and the first row stays the first,
- it also waits until the iPhone asks the network for receivers. It does that when their list opens,
- nothing happens by itself without a sign that the iPhone is unlocked: its picture ran until a moment ago and broke off together with Bluetooth,
- no key is ever pressed here: on a locked iPhone, digits could count as a wrong passcode. For the PIN of the receiver, pin.py has rules of its own.
"""

import contextlib
import hashlib
import logging
import math
import re
import select
import socket
import struct
import sys
import threading
import time

import numpy as np

from mirrorhand import devices, share, store
from mirrorhand.airplay import MDNS, question
from mirrorhand.airplay import NAME as RECEIVER
from mirrorhand.exchange import NAME
from mirrorhand.frames import Frames
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.phone import STOP, TICK, TOP, glide
from mirrorhand.steps import parse

# {id of an iPhone: {"missed": looks without success, "places": {set of receivers: where to touch, null for never again}, "version": VERSION}}
FILE = "connect.json"
VERSION = 4  # of what it says: the first one had the rows as they stand with a picture, the second one stood too low with fewer than four, and the third
# one did not say which receivers belong to a set
SETS = 10  # of receivers, for each iPhone: at home with and without the television, at a friend's, …
EVERY = 0.5  # s between two looks at what the picture does
RUNS = 3.0  # s in which pictures must have come. A PC that wakes up still says «live», and one from before may be on its way
FRESH = 20.0  # s after its last picture an iPhone counts as unlocked: it locks itself after 30 at the earliest
LOST = 28.0  # s, the same if the Wi-Fi broke off and Bluetooth did not. The receiver waits 15 for the iPhone to come back
TOGETHER = 3.0  # s; if the picture ended so long before Bluetooth, the person has ended it
AGAIN = 4.0  # s between the two tries
AWAY = 600.0  # s without Bluetooth, or in which this PC slept: then the person hears that the iPhone is here
GREETS = 0.0, 10.0, 30.0, 60.0  # s after its return at which the way may be open: the Wi-Fi needs longer than Bluetooth
MISSES = 3  # times that the list has not opened, then the way is learned anew. Mostly the iPhone is only locked
LOOKS = 3  # without success, then it stays quiet: the Control Center must not jump up every time
CHANGED = 0.25  # of such a look counts one during which receivers have come or gone: that was not the iPhone
STILL = 3.0  # s without a movement before the Control Center opens for the first look: the person may be doing something there
CALM, SPOT, CELL = 10.0, 0.02, 20  # s in which only so much of the screen has moved, always in the same place, count as well: a widget may never stand still
RESTS = 5.0  # s between closing a list and the next look, which takes some seconds more to open it. Within 4 s the iPhone did not ask again, after 8 s it did
PULL = 450, 4, 450, 420  # from the top right corner down opens the Control Center
OPENS = 1.2  # s until it is there
SLIDES = 6  # looks at it, with a picture, until it stands still
ASKS = 3.0  # s in which the question must come
ANSWERS = 0.15, 0.15, 0.15, 0.15, 0.3  # s after each question for the answers. In one Wi-Fi they took up to 0.11 s, and every third question got none
STARTS, PICTURE = 12.0, 15.0  # s until the receiver hears from the iPhone, and until its first picture
NEAR = 25  # units
# The list as measured on an iPhone 14 Plus with iOS 26, in units: from the title to the first row, from row to row, and how much further down
# each row is while nothing is mirrored. With a picture there is «Stop Mirroring» below the rows. There is room for four of them even if there are
# fewer, with a picture and without one: with two receivers a touch 58 units further down missed the first row.
FIRST, ROW, LOWER = 59.0, 57.5, 29.0
LEAST, MOST = 4, 7  # rows that the list is high; what is beyond has to be scrolled
SCALES = 0.95, 1.36  # how large everything is in units on an iPhone between 440 and 320 points wide, compared with that one
OFF = 7.0  # units by which a row may be elsewhere
EMPTY = 120  # grey levels between the darkest and the brightest: the glass of the list had up to 42, a row 440
SERVICE = [b"_airplay", b"_tcp", b"local"]
ASKED = [[kind, *SERVICE[1:]] for kind in (b"_airplay", b"_raop", b"_airplay-bds")]  # by a list that opens. What it still knows, it leaves out
QUESTION = question(SERVICE[0])
LABEL = re.compile(r"screen mirroring|bildschirmsynchronisierung|recopie de l.écran|duplicazione schermo|duplicar pantalla", re.I)
SYMBOL = "copy"  # two sheets, one over the other: so the recognition calls the two screens of this symbol
log = logging.getLogger(__name__)


def _name(content, at):
    """(parts of the name that begins here, where it ends). Its end may be a reference to an earlier place in the packet."""
    parts, end = [], 0
    for _ in range(64):
        length = content[at]
        if length >= 0xC0:
            end, at = end or at + 2, (length & 0x3F) << 8 | content[at + 1]
        elif length:
            parts.append(content[at + 1:at + 1 + length])
            at += 1 + length
        else:
            return parts, end or at + 1
    raise ValueError("a name that never ends")


def _read(content):
    """(whether it asks for AirPlay receivers, {name of a receiver: False if it says goodbye}) of a packet as in RFC 1035."""
    flags, questions, *records = struct.unpack_from(">5H", content, 2)
    at, asks, found = 12, False, {}
    for _ in range(questions):
        name, at = _name(content, at)
        asks, at = asks or name in ASKED and not flags & 0x8000, at + 4
    for _ in range(sum(records) if flags & 0x8000 else 0):  # in a question, these are the ones the asker knows already
        name, at = _name(content, at)
        kind, _, seconds, size = struct.unpack_from(">HHIH", content, at)
        if kind == 12 and name == SERVICE:
            found[_name(content, at + 10)[0][0]] = seconds > 0
        at += 10 + size
    return asks, found


class Ear:
    """Hears in the own network who looks for AirPlay receivers and who is one. They say that to everybody (mDNS, RFC 6762)."""

    def __init__(self, address, group=MDNS):
        self.address, self.group = address, group
        self.socket, self.direct = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Windows and the receiver listen here too
            self.socket.bind(("", group[1]))
            here = socket.inet_aton(address)
            self.socket.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group[0]) + here)
            # Who is asked from another port answers only there (RFC 6762, 6.7): at once, and with the Wi-Fi seeing to it that the answer arrives.
            self.direct.bind((address, 0))
            for s in self.socket, self.direct:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, here)
        except OSError:
            self.close()
            raise

    def close(self):
        self.socket.close()
        self.direct.close()

    def _hear(self, seconds):
        """(address, whether it asks, which receivers it names), one packet after the other."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            for s in select.select([self.socket, self.direct], [], [], left)[0]:
                content, (address, _) = s.recvfrom(9000)
                with contextlib.suppress(struct.error, IndexError, ValueError):  # anybody can send anything here
                    yield address, *_read(content)

    def receivers(self):
        """(whether the one of this PC is announced, the names of all others)"""
        there = {}
        for seconds in ANSWERS:
            for s in self.socket, self.direct:
                s.sendto(QUESTION, self.group)
            for address, _, names in self._hear(seconds):
                there.update({(name, address == self.address and name == RECEIVER.encode()): here for name, here in names.items()})
        there = {who for who, here in there.items() if here}
        return any(own for _, own in there), {name for name, own in there if not own}

    def forget(self):
        """What was asked until now."""
        for _ in range(1000):
            waiting = select.select([self.socket, self.direct], [], [], 0)[0]
            if not waiting:
                break
            waiting[0].recv(9000)

    def asks(self, address, seconds=ASKS):
        return any(asks and who == address for who, asks, _ in self._hear(seconds))

    def who_asks(self, seconds=ASKS):
        return {who for who, asks, _ in self._hear(seconds) if asks and who != self.address}


class Connector:
    """phone(stop): gives an iPhone for a moment, such as Exchange.phone. ear: hears the network, for the tests.
    greet: called once when the iPhone comes home and connect() would know the way."""

    def __init__(self, phone, ear=None, greet=lambda: None):
        self._phone, self._ear, self._greet = phone, ear or (lambda: Ear(share.own_address())), greet
        self._frames, self._turn = Frames(), threading.Lock()  # one thread at a time may read the pictures
        self._here = self._was_here = False
        self._awake = self._came = -math.inf  # when the iPhone was last seen unlocked; what that was when it came back
        self._count, self._last, self._began = 0, -math.inf, 0.0  # of the pictures: how many, when the last one, and since when without a gap
        self._tries, self._next = 0, 0.0
        self._near, self._greets = -math.inf, []  # when Bluetooth was last seen connected; when to look whether there is something to say
        self._at, self._woke = math.inf, -math.inf  # when it last looked at all; since when «live» may be only what it said before this PC slept
        self._was = ""  # what the picture did at the last look
        self._looked = False  # whether this picture was used for a look at the Control Center, well or not
        self._tidied, self._rests = False, 0.0  # whether the list of the person was closed since the picture is there; when the next look may come
        self._seen, self._moved = 0, 0.0  # number of the picture, and since when it is this one
        self._picture, self._spot, self._calm = None, None, 0.0  # that picture, the cells that have moved, and since when they are few
        self._closed = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name="connect", daemon=True).start()

    def close(self):
        self._closed.set()

    def near(self, here):
        """Whether the iPhone is connected over Bluetooth. Any number of times."""
        self._here = here

    def ready(self, picture):
        """Whether connect() knows a way. picture: the state of the receiver, because there is none to look for while it is not waiting."""
        iphone = devices.active()
        return bool(self._here and iphone and picture == "waiting" and any(_known(iphone["id"])["places"].values()))

    def connect(self, stop):
        """The person wants it now, and has unlocked the iPhone for it. Returns when the picture is there."""
        with self._turn:
            picture = self._state()
            if picture == "live":
                return
            if not self.ready(picture):
                raise PhoneError("CONNECT_FAILED", "the way is not known yet, or the iPhone is locked or not near")
            for last in False, True:
                why, again = self._go(devices.active()["id"], last, stop)
                if not why:
                    return
                if not again:
                    break
            raise PhoneError("CONNECT_FAILED", why)

    def _run(self):
        said = ""
        while not self._closed.wait(EVERY):
            try:
                with self._turn:
                    self._look()
            except Exception as e:
                said, before = getattr(e, "code", type(e).__name__), said
                if said != before:  # not twice a second
                    log.warning("connecting: %s", said)  # no more than that: the rest may name the network or what is on the screen
        with self._turn:
            self._frames.close()

    def _state(self):
        return self._frames.info()["state"]

    def _look(self):
        now, info, here = time.monotonic(), self._frames.info(), self._here
        picture = info["state"]
        came, self._was_here = here and not self._was_here, here
        if came:
            self._came, self._tries, self._next = self._awake, 2, now
        elif picture == "waiting" and self._was == "lost" and here:  # the Wi-Fi, not the person: they end it without a gap in the pictures
            self._came, self._tries, self._next = self._awake + LOST - FRESH, 2, now
        self._is_near(now, picture)
        self._was = picture
        if picture == "live":
            self._tries, self._greets = 0, self._greets if self._awake < self._woke else []
            if info["count"] != self._count:
                self._began = now if now - self._last > RUNS else self._began
                self._count, self._last = info["count"], now
                self._awake = now if now - self._began >= RUNS else self._awake
        elif picture == "asleep" or picture == "waiting" and here and now - self._awake > TOGETHER:
            self._awake = -math.inf
        if picture != "live":
            self._looked, self._seen, self._picture, self._tidied = False, None, None, False  # what it was like before the break says nothing about now
        if store.load("settings.json", {}).get("auto_connect") is not True:
            self._looked, self._seen, self._picture = False, None, None
            if store.load(FILE, {}):  # switched on again, it looks anew
                store.save(FILE, {})
            return
        iphone = devices.active()
        if not here or not iphone:
            return
        if picture == "live" and not self._looked and now >= self._rests and self._is_still(now):
            self._looked = True
            self._learn(iphone["id"])
        elif picture == "waiting" and self._tries and self._next <= now < self._came + FRESH:
            again, self._tries = self._tries - 1, 0  # not after an error: the person may have touched something
            if self._go(iphone["id"], last=not again)[1]:
                self._tries, self._next = again, time.monotonic() + AGAIN
        elif picture == "waiting" and self._greets and self._greets[0] <= now < self._greets[-1] + AGAIN:
            self._welcome(iphone["id"], now)

    def _is_near(self, now, picture):
        """Also after a gap without a break of Bluetooth: a PC that has slept hears of it only seconds after it has woken up, or never. So at first
        neither what Bluetooth says nor what the picture says is new."""
        slept, self._at = now - self._at > AWAY, now
        self._woke = -math.inf if picture != "live" else now if slept else self._woke
        if self._here:
            if now - self._near > AWAY:
                self._greets = [now + after for after in GREETS[slept:]]
            self._near = now

    def _welcome(self, id, now):
        with contextlib.closing(self._ear()) as ear:
            visible, others = ear.receivers()
        known = visible and _place(id, _key(ear, others))[1]
        self._greets = [] if known else [at for at in self._greets if at > now]
        if known:
            self._greet()

    def _is_still(self, now):
        seen = self._frames.latest()[2]
        if seen != self._seen:
            green = self._frames.read().pixels[..., 1].astype(np.int16)
            green = green[:green.shape[0] // CELL * CELL, :green.shape[1] // CELL * CELL]
            before, self._picture, self._seen, self._moved = self._picture, green, seen, now
            if before is None or before.shape != green.shape:
                self._spot, self._calm = None, now
            else:
                cells = (np.abs(green - before) > 24).reshape(green.shape[0] // CELL, CELL, -1, CELL).any(axis=(1, 3))
                self._spot = cells if self._spot is None else self._spot | cells
                if self._spot.mean() > SPOT:
                    self._spot, self._calm = None, now
        return now - self._moved >= STILL or now - self._calm >= CALM

    # With a picture

    def _learn(self, id):
        """Opens the Control Center and the list once and notes where one has to touch. Closes the list in which the person has chosen this PC."""
        known = _known(id)
        with contextlib.closing(self._ear()) as ear, self._phone() as phone:
            if phone.link.who != NAME:  # an AI is at work: later
                self._looked, self._moved = False, time.monotonic()
                self._calm = self._moved
                return
            here, others = ear.receivers()
            before, tile = phone.screen(), None
            if here and RECEIVER in before.texts() and _rows(before):
                self._tidy(phone, before, [place["tile"] for place in known["places"].values() if place])
                return
            key, place = _place(id, _key(ear, others))
            if not here or place or key in known["places"] or known["missed"] >= LOOKS:
                return
            _note(id, missed=known["missed"] + 1)
            try:
                _do(phone, "swipe {} {} {} {}".format(*PULL))
                screen, tile = self._opened(phone)
                if not tile:
                    log.warning("the Control Center: %s", _seen_there(screen))
                    raise PhoneError("NOT_FOUND", "no Screen Mirroring in the Control Center")
                ear.forget()
                _do(phone, f"tap {tile[0]} {tile[1]}")
                asking, there = ear.who_asks(), ear.receivers()
                screen = phone.screen()  # after the answers: the list grows with them
                rows, lower = [e for e in screen.elements if e.text == RECEIVER], _lower(screen)
                if lower is not None and not _is_empty(phone.eyes.picture(), screen):
                    lower = None
                if len(rows) != 1 or lower is None or len(asking) != 1 or there != (True, others):
                    log.warning("the list: %d times this PC, %s, %d devices ask, %s", len(rows), "as measured" if lower is not None else "not as measured",
                                len(asking), "the same receivers" if there == (True, others) else "other receivers than before")
                    if there != (True, others):
                        _note(id, missed=known["missed"] + CHANGED)
                    raise PhoneError("NOT_FOUND", "no list of receivers, or it is changing, or the network does not carry its question")
                _note(id, key, {"height": screen.height, "tile": tile, "row": [round(rows[0].x), round(rows[0].y + lower)], "from": asking.pop(),
                                "first": len(others) < LEAST and _is_first(screen, rows[0])}, missed=0)
            finally:
                _close(phone, tile, before)

    def _tidy(self, phone, screen, tiles):
        """The person has just chosen this PC, and their list is still open, with the Control Center behind it. The iPhone does not ask for receivers
        again at once, so the look has to wait. Only once for each beginning: afterwards they have opened it themselves. tiles: where Screen Mirroring
        has been before. A similar symbol elsewhere belongs to an app, which one more swipe would close."""
        if not self._tidied:
            self._tidied = True
            for _ in range(3):  # a swipe may do nothing, and the title of the list looks like the tile
                _up(phone, screen)
                screen, tile = self._opened(phone)
                if not _rows(screen):
                    if tile and (not tiles or min(math.dist(tile, known) for known in tiles) < NEAR):
                        _close(phone, tile)
                    break
        self._looked, self._seen, self._rests = False, None, time.monotonic() + RESTS

    def _opened(self, phone):
        """-> (the screen, the place of Screen Mirroring), once it has stood in the same place twice, otherwise without a place. One time in five the
        Control Center was read while it still slid in, and then its symbols are others and lie elsewhere."""
        tile = None
        for _ in range(SLIDES):
            before, screen = tile, phone.screen()
            tile = _tile(screen)
            if tile and before and math.dist(tile, before) < 4:
                return screen, tile
            self._closed.wait(0.3)
        return screen, None

    # Without one

    def _go(self, id, last, stop=None):
        """stop: if the person wants it, otherwise it makes way for an AI. -> (why there is no picture, whether a second try makes sense).
        It does not once the list has opened: a touch in the same place would hit a row then."""
        began = time.monotonic()
        with contextlib.closing(self._ear()) as ear, self._phone(stop) as phone:
            here, others = ear.receivers()
            seen = _key(ear, others)
            key, places = _place(id, seen)
            if not here or not places:
                return "MirrorHand is not visible in the network, or there are other AirPlay receivers than before", True
            if not stop and phone.link.who != NAME:
                return "an AI is at work", True

            def at(x, y):
                return [min(TOP, round(x / WIDTH * TOP)), min(TOP, round(y / places["height"] * TOP))]

            def touch(x, y):
                phone.meanwhile()
                if self._closed.is_set() or self._state() != "waiting":  # the person was quicker
                    raise PhoneError("STOPPED", "the iPhone is being connected already")
                phone.link("touch", **dict(zip("xy", at(x, y), strict=True)))

            phone.link("activity", step="tap", what="Screen Mirroring")  # the window shows it, and with the line it ends: the next try may start
            phone.link("path", points=[at(*point) for point in glide(*PULL, 300)], pause=TICK, rest=STOP)
            self._closed.wait(OPENS)
            ear.forget()
            touch(*places["tile"])
            if not ear.asks(places["from"]):
                if last:  # the iPhone is locked. Or the Control Center looks different now, or it has another address: the next picture shows it
                    missed = places.get("missed", 0) + 1
                    _note(id, key, {**places, "missed": missed} if missed < MISSES else ())
                return "the list of receivers has not opened", True
            here, now = ear.receivers()
            others |= now
            all_of_them = [_place(id, _key(ear, some))[1] for some in (now, others)]  # one may be silent each time, and the iPhone shows both
            if not here or not all(place and math.dist(place["row"], places["row"]) <= OFF for place in all_of_them):  # the rows may have moved
                return "the AirPlay receivers in the network are changing", False
            touch(*places["row"])
            if self._until(("connecting", "live"), STARTS, phone) and self._until(("live",), PICTURE, phone):
                _close(phone, places["tile"])
                if places.get("missed"):
                    _note(id, key, {**places, "missed": 0})
                log.info("connected in %.1f s", time.monotonic() - began)
                return "", False
            # The list looks different now, or the iPhone wants something from the person. Beside others, one such mistake is enough
            keys = {key, seen, _key(ear, now), _key(ear, others)}
            for one in keys:
                _note(id, one, None if any(" " in one for one in keys) else {})
            return "the iPhone has not started the mirroring", False

    def _until(self, states, seconds, phone):
        end = time.monotonic() + seconds
        while self._state() not in states:
            phone.meanwhile()
            if time.monotonic() > end or self._closed.wait(0.1):
                return False
        return True


def _known(id):
    found = store.load(FILE, {}).get(id, {})
    return {"missed": 0, "places": {}, "version": VERSION, **(found if found.get("version") == VERSION else {})}


def _note(id, key="", places=(), **more):
    """places: None to stay away from this set of receivers, nothing to learn it once more."""
    known = _known(id)
    kept = {k: p for k, p in known["places"].items() if k != key}
    if places or places is None:
        kept[key] = places
    store.save(FILE, {**store.load(FILE, {}), id: {**known, "places": dict([*kept.items()][-SETS:]), **more}})


def _place(id, key):
    """(the set of receivers it was learned with, where to touch). If only a larger set is known, this PC has to be the first one there: then nobody
    who is missing can move it. If there are several, it has to be the first one in all of them, because each of the missing ones may be shown."""
    places = _known(id)["places"]
    larger = [(k, p) for k, p in places.items() if {*key.split()} < {*k.split()}]
    return (key, places[key]) if key in places else larger[0] if larger and all(p and p["first"] for _, p in larger) else (key, None)


def _key(ear, others):
    """This set of receivers in this network, without their names: they are nobody's business. One word for each, so that a set can be found in another."""
    network = ear.address.rpartition(".")[0].encode()
    return " ".join(sorted(hashlib.sha256(network + b"\0" + name).hexdigest()[:12] for name in {b"", *others}))


def _do(phone, spec):
    for step in parse(spec):
        phone.do(step)


def _tile(screen):
    """The place of «Screen Mirroring» in the Control Center: it has a name only if the person has made it larger."""
    named = [e for e in screen.elements if LABEL.fullmatch(e.text)]
    found = named or [e for e in screen.elements if e.kind == "icon" and e.text == SYMBOL]
    return [round(found[0].x), round(found[0].y)] if len(found) == 1 else None


def _seen_there(screen):
    """For the log, without a word from the screen."""
    named, icons = (sum(1 for e in screen.elements if test(e)) for test in (lambda e: LABEL.fullmatch(e.text), lambda e: e.kind == "icon"))
    copies = sum(1 for e in screen.elements if e.kind == "icon" and e.text == SYMBOL)
    return f"{len(screen.elements)} things, {icons} symbols, {copies} of them like Screen Mirroring, {named} with its name"


def _rows(screen):
    """(the title, the scale, how many rows) of the list, or None if this does not look like the one that was measured. The recognition may miss the
    name of a row and see its symbol, so both count. The symbol above the title is read as another title."""
    titles = [e.y for e in screen.elements if LABEL.fullmatch(e.text) and e.kind != "icon"]
    below = sorted(e.y for e in screen.elements if len(titles) == 1 and e.y > titles[0] + OFF)
    if not below:
        return None
    scale = (below[0] - titles[0]) / FIRST
    for _ in range(2):  # the second time with the row that is furthest away, which is more exact
        number = [round(((y - titles[0]) / scale - FIRST) / ROW) for y in below]
        scale = (below[-1] - titles[0]) / (FIRST + ROW * number[-1])
    rows, last = {*number[:-1]}, number[-1]  # the last one is «Stop Mirroring»
    if (not SCALES[0] <= scale <= SCALES[1] or not rows or rows != {*range(len(rows))} or last != min(max(len(rows), LEAST), MOST)
            or any(abs(y - titles[0] - scale * (FIRST + ROW * n)) > OFF for y, n in zip(below, number, strict=True))):
        return None
    return titles[0], scale, len(rows)


def _lower(screen):
    """How much further down the rows of the list are while nothing is mirrored: the button below them is gone, and the list stands in the middle.
    None if this is not the list that was measured: then nobody knows what a blind touch would hit."""
    found = _rows(screen)
    return found and found[1] * LOWER


def _is_first(screen, row):
    """Whether it stands above all others, in a list that is as high with fewer rows."""
    title, scale, rows = _rows(screen)
    return rows <= LEAST and abs(row.y - title - scale * FIRST) <= OFF


def _is_empty(picture, screen):
    """Whether really nothing stands where one more row would be. One that is overlooked would lead a blind touch astray."""
    title, scale, rows = _rows(screen)
    if rows >= LEAST:
        return True  # then the button below comes at once, and a row that is overlooked leaves a gap
    k, y = picture.width / WIDTH, title + scale * (FIRST + ROW * rows)
    part = np.asarray(picture.convert("L").crop([round(v * k) for v in (WIDTH * 0.15, y - 12 * scale, WIDTH * 0.85, y + 12 * scale)]), np.float32)
    return float(np.ptp(part - np.median(part, axis=0, keepdims=True))) < EMPTY


def _up(phone, screen):
    _do(phone, f"swipe 250 {screen.height - 1:.0f} 250 {screen.height * 0.15:.0f} ms=120")


def _close(phone, tile, before=None):
    """First the list, then the Control Center. Only as long as one of them is there, because in an app the same swipe leads home."""
    with contextlib.suppress(PhoneError):
        for _ in range(3):
            screen = phone.screen()
            now = _tile(screen)
            if before and share.alike(before, screen) or tile and RECEIVER not in screen.texts() and not (now and math.dist(now, tile) < NEAR):
                return
            _up(phone, screen)


def main():
    """What a device has to show, and no name: python -m mirrorhand.connect"""
    with contextlib.closing(Ear(share.own_address())) as ear:
        here, others = ear.receivers()
        print(f"MirrorHand is {'' if here else 'NOT '}visible in the network, beside {len(others)} other AirPlay receivers.")
        print("Now open the list of receivers on the iPhone. Waiting 20 s for its question …", flush=True)
        ear.forget()
        print(f"Devices that have asked: {len(ear.who_asks(20.0))}")
    return not here


if __name__ == "__main__":
    sys.exit(main())
