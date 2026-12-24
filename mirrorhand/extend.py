# SPDX-License-Identifier: FSL-1.1-MIT
"""The iPhone or the iPad as a screen of this PC, without an app on it. See docs/EXTEND.md.

    extend = Extend(phone, changed)
    extend.start("desktop")     # opens the page on the iPhone. Then the person at this PC is asked
    extend.start(by_hand=True)  # or the person opens it, for example on an iPad: with the QR code in state()
    extend.allow(control=True)  # yes: this device may watch, and its fingers reach the PC
    extend.control(False)       # from now on it only watches
    extend.stop()               # back to the app from before

A small web server shows one page (extend.html) to one device. The page proves that it knows the key, and so does this side.
From then on everything goes through the encrypted connection of cast.py: the picture there, the fingers back to desktop.py.
"""

import collections
import contextlib
import hmac
import json
import logging
import math
import platform
import re
import secrets
import threading
import time
from pathlib import Path

from mirrorhand import desktop, qr, share, store
from mirrorhand.cast import Cast
from mirrorhand.model import PhoneError, mistake
from mirrorhand.steps import quote

PAGE = Path(__file__).with_name("extend.html")
ICON = Path(__file__).with_name("extend.png")  # on the Home Screen
TITLE = "PC Screen"  # of the page, and so its name on the Home Screen. The shortcut of bridge.py is called MirrorHand already
HOME = "extend.json"  # its address there
QUIET = 3.5  # s without a sign of life from the page, which gives one per second
ASKING = 120.0  # s for the person at the PC to answer
LOST = 600.0  # s without the page until the extra screen ends by itself
LINGER = 3.0  # s after the end in which the page can still learn about it
QUICK = 3.0  # s for Edge if MirrorHand itself ends
TICK = 0.1  # s between two looks at the clock, and at the fingers
MAX_TEXT = 10_000  # characters in one message

log = logging.getLogger("extend")


def sign(key, message):
    return hmac.digest(key.encode(), message.encode(), "sha256").hex()


def _home():
    """The lasting address: port, secret, key, and whether the page was already opened from the Home Screen. iOS shows it without
    any bars there, but always at the address it had when it was put there. Only a device the person has confirmed gets this one."""
    known, fresh = store.load(HOME), {"port": 0, "secret": secrets.token_hex(12), "key": secrets.token_hex(16), "used": False}
    return known if isinstance(known, dict) and all(type(known.get(name)) is type(value) for name, value in fresh.items()) else fresh


class Session:
    """From switching on to switching off: one key, one viewer. The source may change.

    changed() is called when step or problem have changed, stop(problem) when it is over: both from threads of their own.
    """

    def __init__(self, source, changed, stop, *, by_hand=False, host=None, cast=Cast, hands=desktop.Hands):
        self._changed, self._stop, self._make_cast, self._make_hands, self.by_hand = changed, stop, cast, hands, by_hand
        self.secret, self.key = secrets.token_hex(12), secrets.token_hex(16)
        self.guest = None  # network address of the device that knows the key
        self.ready = threading.Event()  # it has shown that
        self.before = None  # the screen of the iPhone before the page was opened
        self.allowed = self.control = self.over = False
        self.problem = ""  # why it has ended
        self.size = None  # of the screen of the iPhone, in its points
        self._numbers = collections.deque(maxlen=16)
        self._asked, self._seen, self._front, self._live = 0.0, time.monotonic(), False, False
        self._ways = collections.deque(maxlen=10)  # how long the last signs of life took. Two clocks: only the difference between two of them means something
        self.source = self._cast = self._hands = self._shape = self.ending = None
        self._lock = threading.RLock()  # guards the source and the hands
        self.host, self.home = host or share.own_address(), _home()
        self.end = threading.Thread(target=self._quit, daemon=True, name="extend end")
        try:
            self._server = self._listen()
        except OSError as e:
            raise PhoneError("NO_NETWORK", f"cannot listen on {self.host}: {e.strerror}") from None
        self.url = self._address(self.host, self.secret, self.key)
        self.code = qr.rows(self.url)
        self.name = re.sub("[^a-z0-9-]", "", platform.node().lower()) + ".local"  # stays the same if the router gives the PC another address
        try:
            self.show(source)
        except Exception:
            self._server.stop()
            raise
        for work in self._server.serve_forever, self._watch:
            threading.Thread(target=work, daemon=True, name="extend").start()

    def _listen(self):
        """On the port of the lasting address, unless another program has it."""
        with contextlib.suppress(OSError, OverflowError):
            return share.Server(self.host, self, self.home["port"], _Handler)
        return share.Server(self.host, self, 0, _Handler)

    def _address(self, host, secret, key):
        return f"http://{host}:{self._server.server_address[1]}/{secret}/#{key}"

    @property
    def step(self):
        if self.over:
            return "off"
        if not self.guest:
            return "opening"
        if not self.allowed:
            return "asks"
        if not self._live:
            return "connecting"
        return "live" if time.monotonic() - self._seen < QUIET else "lost"

    @property
    def visible(self):
        """Whether the page is in front on the iPhone."""
        return self._front and time.monotonic() - self._seen < QUIET

    def show(self, source):
        """Another source for the same viewer. The page connects again by itself. If Edge does not start, the last one stays."""
        with self._lock:
            if self.over or (self.source and self.source.id == source.id):
                return
            if self._hands:
                self._hands.release()  # the rest takes time, and without news Windows would lift a finger with a click
            shape = desktop.placement(source)
            desktop.to_front(source)  # Edge takes the first one with this title
            hands = self._make_hands(source)
            cast = self._make_cast(source, lambda text: self.heard(text, hands), lambda problem: self._gone(hands, problem))
            self._drop()
            self.source, self._hands, self._cast, self._shape, self._live = source, hands, cast, shape, False
            self._fit()

    def _drop(self):
        """Lets go of the source, and leaves its window as it was."""
        if self._hands:
            self._hands.release()
        if self._shape:
            desktop.restore(self.source, self._shape)
        if self._cast:
            self.ending = threading.Thread(target=self._cast.stop, daemon=True, name="cast stop")
            self.ending.start()
        self._hands = self._shape = self._cast = None

    def _fit(self):
        if self.size and self.source.kind == "window":
            desktop.fit(self.source, *self.size)

    def allow(self, control):
        """From now on this device is known: with the lasting address it may come back in a later session."""
        self.allowed = True
        self.home["port"] = self.home["port"] or self._server.server_address[1]
        self._remember()
        self.steer(control)

    def _remember(self):
        with self._lock, contextlib.suppress(OSError):  # no room on the drive: then the person is asked again
            if not self.over:  # afterwards the person may have made MirrorHand forget it
                store.save(HOME, self.home)

    def steer(self, control):
        with self._lock:
            self.control = bool(control)
            if self._cast:
                if not control:
                    self._hands.release()
                self._cast.say(["control", self.control])

    def close(self, problem=""):
        """At once, from any thread. The page still hears about it."""
        with self._lock:
            if self.over:
                return
            self.over, self.problem = True, problem
            self._hands.release()
            self._cast.say(["over"])
            self._drop()
            self.end.start()
        self.ready.set()  # start() has nothing to wait for any more

    def _quit(self):
        time.sleep(LINGER)
        self._server.shutdown()
        self._server.stop()

    def _gone(self, hands, problem):
        with self._lock:
            now = self._hands is hands  # the source has not been changed in the meantime
        if now:
            self._stop(problem)

    def _watch(self):
        last = "opening"
        while not self.over:
            time.sleep(TICK)
            with self._lock:
                if self._hands:
                    self._hands.hold()
            now, step = time.monotonic(), self.step
            if step != last:
                last = step
                self._changed()
            waits = step != "opening" or self.by_hand  # otherwise start() looks after that
            if waits and now - self._seen > LOST or step == "asks" and now - self._asked > ASKING:
                return self._stop("")

    # The rest is called by the web server.

    def admit(self, secret, address):
        """Whether this device may load the page. It says nothing that would be worth protecting: the key is what counts."""
        return any(secrets.compare_digest(secret.encode(), known.encode()) for known in (self.secret, self.home["secret"])) and self.guest in (None, address)

    def number(self):
        """For the next attempt to connect, and good for one: so nobody can repeat what the page has sent."""
        self._numbers.append(secrets.token_hex(12))
        return self._numbers[-1]

    def connect(self, number, offer, proof, address):
        """-> the reply to the page. None if it does not know the key, or if it is over. Empty: it should ask again."""
        if number not in self._numbers:
            return None
        self._numbers.remove(number)
        key = next((k for k in (self.key, self.home["key"]) if hmac.compare_digest(proof.encode(), sign(k, f"page {number} {offer}").encode())), None)
        if not key:
            return None
        self.allowed |= key == self.home["key"]
        self.guest, self._front, self._seen = address, True, time.monotonic()  # the page only asks while somebody can see it
        self._asked = self._asked or self._seen
        self.ready.set()
        if not self.allowed:
            return {"asks": True}
        with self._lock:
            hands, cast = self._hands, self._cast
        if self.over:
            return None
        try:
            answer = cast.answer(offer, address, self.host)
        except PhoneError as e:
            self._gone(hands, str(e))
            return {}
        return {"answer": answer, "proof": sign(key, f"pc {number} {answer}")}

    # What the page says, through the encrypted connection

    def heard(self, text, hands):
        """hands: those of the source this connection shows. If the source has changed, a finger must not reach the next one: nobody has seen it yet."""
        self._seen = time.monotonic()
        try:
            kind, *values = json.loads(text)
            if kind in ("touch", "pen", "text", "key"):
                with self._lock:
                    if self.control and self._hands is hands:
                        getattr(self, f"_{kind}")(*values)
            elif kind in ("alive", "hidden", "live", "size", "home", "leave"):
                getattr(self, f"_on_{kind}")(*values)
        except (ValueError, TypeError, LookupError, OverflowError, RecursionError, PhoneError) as e:
            log.warning("a message of the page was no use: %s", type(e).__name__)  # not what it said: that may be private

    def _touch(self, clock, spots, cancelled=False):
        self._hands.touch(desktop.TOUCH, {int(finger): (x, y) for finger, x, y in spots}, math.inf if cancelled else self._late(clock))

    def _pen(self, clock, spots, cancelled=False):
        self._hands.touch(desktop.PEN, {int(finger): (x, y, *more) for finger, x, y, *more in spots}, math.inf if cancelled else self._late(clock))

    def _late(self, clock):
        """How many s longer than the last signs of life this one took. After a break in the Wi-Fi several touches arrive at once,
        and by then something else may be in their place."""
        return time.monotonic() - clock / 1000 - min(self._ways)

    def _text(self, text):
        self._hands.write(str(text)[:MAX_TEXT])

    def _key(self, name, modifiers=()):
        self._hands.key(name, modifiers)

    def _on_alive(self, clock):
        self._front = True
        self._ways.append(time.monotonic() - clock / 1000)

    def _on_hidden(self):
        self._front = False
        with self._lock:
            if self._hands:
                self._hands.release()

    def _on_live(self):
        self._front = self._live = True

    def _on_size(self, width, height):
        """The page has just connected, or was turned."""
        size = min(max(int(width), 200), 4000), min(max(int(height), 200), 4000)
        with self._lock:
            if self._cast:
                self._cast.say(["control", self.control])
                if self._server.server_address[1] == self.home["port"]:
                    self._cast.say(["home", [self._address(host, self.home["secret"], self.home["key"]) for host in (self.name, self.host)]])
                if size != self.size:
                    self.size = size
                    self._fit()

    def _on_home(self):
        """It was opened from the Home Screen. The next time that is the first way to try."""
        if not self.home["used"]:
            self.home["used"] = True
            self._remember()

    def _on_leave(self):
        self._stop("")


class _Handler(share._Handler):
    ROUTES = tuple((method, re.compile(path), name) for method, path, name in (
        ("GET", "", "page"), ("GET", "icon[.]png", "icon"), ("POST", "number", "number"), ("POST", "connect", "connect"),
    ))

    def page(self):
        nonce = secrets.token_urlsafe(12)
        body = PAGE.read_bytes().replace(b"{nonce}", nonce.encode())
        self.head(200, len(body), {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                       f"connect-src 'self' http://{self.share.name}:{self.server.server_address[1]}; "
                                       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        })
        self.wfile.write(body)

    def icon(self):
        body = ICON.read_bytes()
        self.head(200, len(body), {"Content-Type": "image/png"})
        self.wfile.write(body)

    def number(self):
        self.json()
        self.reply({"number": self.share.number()})

    def connect(self):
        asked = self.json(2**16)
        values = asked["number"], asked["offer"], asked["proof"]
        if not all(isinstance(v, str) for v in values):
            raise TypeError
        reply = self.share.connect(*values, self.client_address[0])
        if reply is None:
            self.refuse(404)
        else:
            self.reply(reply)


class Extend:
    """Switches between «the iPhone on the PC» and «the PC on the iPhone».

    phone(stop) is a context manager with the iPhone, as exchange.py has it. changed(state) is called from other threads whenever step changes.
    """

    def __init__(self, phone, changed=lambda state: None, *, host=None, back=share.go_back, **parts):
        self._phone, self._changed, self._host, self._back, self._parts = phone, changed, host, back, parts
        self._session, self._key, self._problem, self._turn, self._end = None, None, "", threading.RLock(), None

    def sources(self):
        """What can be shown: screens, then windows from front to back. The names of windows are private."""
        return [{"id": s.id, "kind": s.kind, "name": s.name, "width": s.width, "height": s.height} for s in desktop.sources()]

    def state(self):
        """step: off, opening, asks (the person at the PC has to answer), connecting, live, lost (the page does not answer).
        problem: why it has ended, empty if somebody has ended it. address and code (see qr.py): only while the person has to open it."""
        s = self._session
        source = {"id": s.source.id, "kind": s.source.kind, "name": s.source.name} if s else None
        waits = s and s.by_hand and s.step == "opening"
        return {
            "step": s.step if s else "off", "source": source, "control": bool(s and s.control), "viewer": s.guest if s else None,
            "key": self._key.NAME if s and self._key and self._key.works else "", "problem": s.problem if s else self._problem,
            "address": s.url if waits else "", "code": s.code if waits else [],
        }

    def start(self, source="desktop", stop=None, by_hand=False):
        """Opens the page on the iPhone and returns once it is there. If it is there already, only the source changes.

        source: «desktop», «extra» (a screen that exists in software only) or an id from sources(). stop: an event that ends the call, with STOPPED.
        by_hand: for a device that MirrorHand does not operate, such as an iPad. Returns at once, and the person opens the page there.
        """
        with self._turn:
            chosen = desktop.find(source)
            if self._session and self._session.over:
                self.stop()  # it has just ended by itself, and nobody has cleaned up yet
            if self._session:
                self._session.show(chosen)
                return self.state()
            if self._end:
                self._end.join()  # until then the last session has the port of the lasting address
            self._problem = ""
            session = self._session = Session(chosen, self._tell, self._stopped, by_hand=by_hand, host=self._host, **self._parts)
            self._key = desktop.Key(self.stop)
            self._tell()
            if by_hand:
                return self.state()
            try:
                self._open(session, stop)
            except Exception:
                self.stop()
                raise
            return self.state()

    def _open(self, session, stop):
        """From the Home Screen if it is there, or in a Safari tab of its own, like share.py does it."""
        with self._phone(stop) as phone, share.turn:
            session.before = phone.screen()
            if session.home["used"]:
                try:
                    share._do(phone, f"open {quote(TITLE)}")
                    if session.ready.wait(share.OPEN_TIME):
                        return
                except PhoneError as e:  # the person has deleted it there
                    if e.code == "STOPPED":
                        raise
            address = f"key cmd+l; type {quote(session.url)}; key enter"
            for spec in (f"open Safari; key cmd+t; {address}", address):
                share._do(phone, spec)
                if session.ready.wait(share.OPEN_TIME):
                    return
        raise PhoneError("PAGE_NOT_OPENED", "is the iPhone in the same Wi-Fi as this PC, and does the Windows firewall let MirrorHand through?")

    def allow(self, control=False):
        """The person at the PC says yes to the device that waits. control: its fingers reach the PC."""
        self._on().allow(control)
        return self.state()

    def control(self, on):
        self._on().steer(on)
        return self.state()

    def remembers(self):
        """Whether a device can come back without the person at the PC being asked."""
        return bool(store.load(HOME))

    def forget(self):
        """Every device has to be confirmed again, and to put the page on its Home Screen once more. The one that is here has the key too, so this
        ends the extra screen."""
        self.stop()  # at once, also if start() is still waiting for the page
        with self._turn:
            self.stop()  # in case somebody has been quicker
            try:
                store.save(HOME, {})
            except OSError as e:
                raise PhoneError("SETTINGS_BUSY", f"{HOME} cannot be changed: {e.strerror}") from None
        return self.state()

    def _on(self):
        if not self._session:
            raise PhoneError("EXTEND_OFF", "the extra screen is off")
        return self._session

    def stop(self, problem="", quick=False):
        """Ends the picture at once, then closes the page and returns to the app from before.

        quick: MirrorHand itself ends. Then the iPhone stays as it is, and this only waits a moment for Edge. If Windows had to end Edge
        in the middle of a recording, it would keep the dead process."""
        if session := self._session:
            session.close(problem)
            with self._turn:
                if self._session is session:
                    self._problem, self._session, self._end = session.problem, None, session.end
                    self._key.close()
                    if quick:
                        session.ending.join(QUICK)
                    elif session.visible and not session.by_hand:  # otherwise the person is somewhere else on the iPhone already
                        with contextlib.suppress(PhoneError), self._phone() as phone, share.turn:
                            share._leave(session, phone, self._back)
                    self._tell()
        return self.state()

    def _stopped(self, problem):
        threading.Thread(target=self.stop, args=(problem,), daemon=True, name="extend stop").start()

    def _tell(self):
        try:
            self._changed(self.state())
        except Exception as e:
            log.error("the app was not told: %s", mistake(e))  # and this thread has to go on: it is the one that looks after the fingers
