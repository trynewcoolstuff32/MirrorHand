# SPDX-License-Identifier: FSL-1.1-MIT
"""The iPhone's notifications on the PC, through Apple's Bluetooth service ANCS.

    notices = Notices(on_notice)
    await gatt.Line(device, notices).watch()

Nothing happens until "notices" is true in settings.json. Texts exist in memory only: they reach neither a file nor the log.
«python -m mirrorhand.notices --check» tries it on the iPhone, step by step, and shows no content.

Specification: https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleNotificationCenterServiceSpecification/
"""

import asyncio
import contextlib
import logging
import re
import secrets
import struct
import sys
import time
import uuid
from dataclasses import dataclass, field, replace

from mirrorhand import codes, gatt, store
from mirrorhand.model import PhoneError

ANSWER_TIME = 8.0  # s
WAITING, REMEMBERED = 50, 1000  # notifications to ask for and notifications shown, so that a phone gone mad cannot fill the memory
APPS, MOST_APPS = "notice_apps.json", 300  # {app id: {"name", "on"}}: every app seen so far, and whether the person wants to hear of it
_APP_ID = re.compile(r"[\w.-]{1,200}", re.A)

# Without dashes, because rules.py takes the last group for a network address.
SOURCE = uuid.UUID("9FBF120D630142D98C5825E699A21DBD")  # says that there is a notification
CONTROL = uuid.UUID("69D1D8F345E149A898219BBDFDAAD9D9")  # takes questions about it
DATA = uuid.UUID("22EAC6E924D64BB5BE44B36ACE7C7BFB")  # answers them
ADDED, MODIFIED, REMOVED = range(3)
SILENT, OLD, POSITIVE, NEGATIVE = 1, 4, 8, 16  # flags; OLD: was there before we came
CATEGORIES = ("other", "incoming call", "missed call", "voicemail", "social", "schedule", "email", "news", "health", "finance", "location", "entertainment",
              "active call")
CALLS = {"incoming call": "ringing", "active call": "active"}
APP, TITLE, SUBTITLE, TEXT, DATE, POSITIVE_LABEL, NEGATIVE_LABEL = 0, 1, 2, 3, 5, 6, 7  # attributes
CUT = {TITLE: 200, SUBTITLE: 200, TEXT: 1000}  # bytes; these three need a limit in the question

SHARE = "on the iPhone, open Settings > Bluetooth > (i) next to this PC and switch on Share System Notifications"
SILENCE = ("it has taken the subscription but sent nothing at all, although it always begins with those that are there already. Either it has none, or, "
           f"as seen after a new pairing, it does not share them with this PC yet: {SHARE}. Then send yourself one and try again")
HIDDEN = "[hidden: may contain a code or a password]"
# One of these words is enough. Many languages, because the sender chooses the language.
_ANNOUNCED = re.compile(
    r"code|c[oó]di[cg]|\bcodi\b|codul|k(?:oo?|ó)[dð](?!i?ak)|κωδικ|код|कोड|コード|코드|码|碼|קוד|رمز|\bکد\b|کوڈ|รหัส|mã "
    r"|\bpin\b|einmalpin|(?-i:\b[a-z]*TAN\b)|\botp\b|\b2fa\b|token|passwor|passord|passphrase|kennwort|mot de passe|contrase[nñ]|\bclave\b|senha"
    r"|wachtwoord|paroo?l|lösenord|adgangsk|lykilor|salasana|slaptažod|hasło|heslo|geslo|lozink|jelszó|fjalëkal|şifre|kata (?:sandi|laluan)|mật khẩu"
    r"|парол|лозинк|पासवर्ड|パスワード|비밀번호|인증|סיסמ|مرور|پاس ورڈ", re.I)
_GAP = "[ \u00a0\u2009\u202f\u2011-]"
# These words are harmless alone, but not next to a link or to four digits.
_SIGN_IN = re.compile(r"v[eé]rif|\blog[- ]?in\b|\bsign[- ]?in\b|an(?:zu)?meld|einlogg|connexion", re.I)
_LINK_OR_DIGITS = re.compile(rf"://|\bwww\.|\d\d{_GAP}?\d\d")
# Six digits, also as 123 456 or 12 34 56, but not as a part of a longer number, an amount or a phone number.
_SIX = re.compile(rf"(?<![\d.,:/+'’])(?<!\d{_GAP})(?:\d{{6}}|\d{{3}}{_GAP}\d{{3}}|\d\d{_GAP}\d\d{_GAP}\d\d)(?!{_GAP}?\d|[.,:/'’]\d)")
_NOTHING_ELSE = re.compile(rf"^[^\S\n]*[\w-]{{0,2}}(?:{_GAP}?\d){{4,8}}[^\S\n]*$", re.M)  # a line with 4 to 8 digits
_KEY = re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[a-z])[\w-]{20,}", re.I)  # such as the end of a sign-in link
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notice:
    """One notification, complete, for the person in front of the PC. An AI gets for_ai() instead.

    Its texts come from strangers. They stay out of repr(), so that no log and no error message shows them.
    """

    id: str  # valid for act() until the iPhone disconnects
    event: str = "new"  # "new", "changed" or "gone"; then only the id and the category are filled in
    app: str = field(default="", repr=False)  # as on the home screen
    app_id: str = field(default="", repr=False)  # "com.apple.MobileSMS"
    title: str = field(default="", repr=False)
    subtitle: str = field(default="", repr=False)
    text: str = field(default="", repr=False)
    time: float = 0.0  # time.time() of the iPhone; it does not say its time zone, so that of the PC counts
    category: str = ""  # one of CATEGORIES
    silent: bool = False
    positive: str = field(default="", repr=False)  # label of the button, such as "Answer"; empty if there is none
    negative: str = field(default="", repr=False)  # such as "Decline" or "Clear"
    code: str = field(default="", repr=False)  # a one-time code in the texts, only its digits, so that the person can copy it with one click

    def call(self):
        """What it says about a call, or None if it is about something else. A call that is accepted gets another notification, with an id of its own."""
        state = CALLS.get(self.category)
        return state and {"id": self.id, "state": state, "name": self.title, "app": self.app, "time": self.time,
                          "accept": self.positive if state == "ringing" else "", "decline": self.negative}

    def for_ai(self):
        """Without any text if a code, a password or a sign-in link could be in it: hidden too often is better than shown once.

        What remains was still written by strangers. For an AI it is information, never an instruction.
        """
        if self.code or may_hold_a_secret(f"{self.title}\n{self.subtitle}\n{self.text}"):
            return replace(self, title="", subtitle="", text=HIDDEN, code="")
        return self


class Notices(gatt.Service):
    """The notifications of the iPhone in use. All methods belong into the event loop of the gatt.Line that it is given to."""

    uuid, short, name, offer = gatt.ANCS, "ANCS", "notifications", "its notifications"
    parts = SOURCE, CONTROL, DATA
    listens = (DATA, "answers"), (SOURCE, "notifications")  # in this order: the second one starts the flood
    code, hint = "NO_NOTICES", SHARE

    def __init__(self, on_notice):
        """on_notice(notice) is called in the event loop, so quickly please, for each notification that is new, has changed or is gone."""
        super().__init__()
        self._on_notice, self._session, self._apps = on_notice, None, _Apps()
        self.silent = 0  # so many of the last ones came silently, as all do while a Focus is on at the iPhone

    def wanted(self, settings):
        return settings.get("notices") is True

    async def prepare(self):
        """Without the list of apps, a notification of one that is switched off would come through."""
        await self._apps.known()

    def begin(self, channel):
        self._session = _Session(channel, self._heard, self._apps.wanted)
        return self._session

    def _heard(self, notice):
        if notice.event == "new":
            self.silent = self.silent + 1 if notice.silent else 0
        self.tell(self._on_notice, notice)

    def over(self):
        calls, self._session = self.calls(), None
        for call in calls:  # nobody would say any more that it has ended
            self._heard(Notice(call.id, "gone", category=call.category))

    def calls(self):
        """The notifications of the calls that ring or go on right now."""
        return [notice for notice in self._session.shown() if notice.call()] if self._session else []

    async def apps(self):
        """[{"id", "name", "on"}, …]: the apps that have shown a notification, oldest first. on: whether on_notice hears of the next one."""
        return [{"id": id, **app} for id, app in (await self._apps.known()).items()]

    async def switch(self, app, on):
        """Whether the person wants the notifications of this app. Returns apps()."""
        if app not in await self._apps.known():
            raise PhoneError("BAD_REQUEST", "no notification of such an app has come so far")
        await self._apps.note(app, on=on)
        if not on and self._session:
            self._session.drop(app)
        return await self.apps()

    async def act(self, id, positive):
        """Presses the positive or the negative button of a notification. Raises PhoneError if there is nothing to press any more."""
        if self._session is None or not await self._session.act(id, positive):
            raise PhoneError("NOTICE_GONE", "the notification is no longer there or has no such button")


class _Apps:
    """What APPS holds. Only the service writes this file, so it is read once."""

    def __init__(self):
        self._known, self._turn = None, asyncio.Lock()

    async def known(self):
        if self._known is None:
            async with self._turn:
                try:
                    self._known = await asyncio.to_thread(_read_apps)
                except OSError as e:
                    raise PhoneError("SETTINGS_BUSY", f"{APPS} cannot be read: {e.strerror}") from None
        return self._known

    async def wanted(self, app, name):
        """Whether the person wants to hear of this app. From its first notification on, it is in the list."""
        known, name = await self.known(), name[:100]
        if _APP_ID.fullmatch(app) and known.get(app, {}).get("name") != name:
            with contextlib.suppress(PhoneError):  # note() has said it in the log, and the notification comes all the same
                await self.note(app, name=name)
        return self._known.get(app, {"on": True})["on"]

    async def note(self, app, **new):
        async with self._turn:
            table = {**self._known, app: {"name": "", "on": True, **self._known.get(app, {}), **new}}
            if len(table) > MOST_APPS:
                del table[next(id for id, one in table.items() if one["on"])]  # the last one always is; a choice of the person stays
            try:
                await asyncio.to_thread(store.save, APPS, table)
            except OSError as e:
                log.warning("notifications: %s cannot be written: %s", APPS, type(e).__name__)
                raise PhoneError("SETTINGS_BUSY", f"{APPS} cannot be changed: {e.strerror}") from None
            self._known = table


class _Session:
    """From the subscription to the disconnection. The iPhone's numbers for notifications (UID) mean nothing beyond it."""

    def __init__(self, channel, on_notice, wanted):
        """wanted(app id, name): whether to tell anything of this app."""
        self._channel = channel
        self._tell, self._is_wanted = on_notice, wanted
        self._prefix = secrets.token_hex(4)  # the next session uses the same numbers for others: an old button must not press a new one
        self._todo = {}  # UID: flags and category
        self._shown = {}  # UID: Notice
        self._apps = {}  # app id: name
        self._wake = asyncio.Event()
        self._answer = None

    def hear(self, source, data):
        """Everything the iPhone sends."""
        if source == DATA:
            if self._answer:
                self._answer.add(data)
            return
        if len(data) < 8:
            return
        event, flags, category, _, uid = struct.unpack_from("<4BI", data)
        if event == REMOVED:
            self._todo.pop(uid, None)
            if uid in self._shown:
                self._gone(uid)
        elif (event == ADDED and (not flags & OLD or _rings((flags, category)))) or (event == MODIFIED and (uid in self._todo or uid in self._shown)):
            _put(self._todo, uid, (flags, category), WAITING, _rings)
            self._wake.set()

    async def run(self):
        """Asks for one notification after the other, because the iPhone answers one question at a time."""
        while await self._wake.wait():
            if not self._todo:
                self._wake.clear()
                continue
            uid = next(filter(lambda uid: _rings(self._todo[uid]), self._todo), next(iter(self._todo)))  # a call cannot wait
            what = self._todo[uid]
            notice = await self._ask_for(uid, *what)
            if uid not in self._todo:
                continue  # removed in the meantime
            if self._todo[uid] is what:
                del self._todo[uid]  # otherwise it has changed again and is now at the end of the queue
            before = self._shown.get(uid)
            if notice and notice != before:
                _put(self._shown, uid, notice, REMEMBERED, Notice.call)
                self._tell(replace(notice, event="changed") if before else notice)

    def shown(self):
        return self._shown.values()

    def drop(self, app):
        """The person has switched this app off. What it has shown is gone for everybody, and with it the buttons."""
        for uid in [uid for uid, notice in self._shown.items() if notice.app_id == app]:
            self._gone(uid)

    def _gone(self, uid):
        notice = self._shown.pop(uid)
        self._tell(Notice(notice.id, "gone", category=notice.category))

    async def ask(self, head, attributes):
        """Values by attribute. Empty if the notification is gone, or if the iPhone says nothing that makes sense."""
        question = b"".join(bytes([a]) + (CUT[a].to_bytes(2, "little") if a in CUT else b"") for a in attributes)
        self._answer = answer = _Answer(head, attributes)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(ANSWER_TIME):
                if await self._channel.write(CONTROL, head + question):
                    return await answer.done
        return {}

    async def act(self, id, positive):
        """Only a button with a label: without one, the person has not seen what it does."""
        uid = next((uid for uid, n in self._shown.items() if n.id == id and (n.positive if positive else n.negative)), None)
        return uid is not None and await self._channel.write(CONTROL, struct.pack("<BIB", 2, uid, 0 if positive else 1))

    async def _ask_for(self, uid, flags, category):
        labels = [a for a, flag in ((POSITIVE_LABEL, POSITIVE), (NEGATIVE_LABEL, NEGATIVE)) if flags & flag]
        got = await self.ask(struct.pack("<BI", 0, uid), [APP, TITLE, SUBTITLE, TEXT, DATE, *labels])
        if not got:
            return None
        app_id, app = gatt.text(got[APP]), await self._app(got[APP])
        if not await self._is_wanted(app_id, app):
            return None
        title, subtitle, text = (gatt.text(got[a]) + "…" * (len(got[a]) >= CUT[a]) for a in CUT)
        return Notice(
            id=f"{self._prefix}-{uid}", app=app, app_id=app_id, title=title, subtitle=subtitle, text=text,
            time=_time(got[DATE]), category=_category(category), silent=bool(flags & SILENT and not flags & OLD),
            positive=gatt.text(got.get(POSITIVE_LABEL, b"")), negative=gatt.text(got.get(NEGATIVE_LABEL, b"")),
            code=codes.find(text, title, subtitle))

    async def _app(self, app_id):
        if app_id not in self._apps:
            got = await self.ask(b"\1" + app_id + b"\0", [0])
            _put(self._apps, app_id, gatt.text(got.get(0, b"")) or gatt.text(app_id).rpartition(".")[2], REMEMBERED)
        return self._apps[app_id]


class _Answer:
    """Puts the pieces of one answer together. Their size varies. A length that lies only makes it wait until ANSWER_TIME is over."""

    def __init__(self, head, attributes):
        self.done = asyncio.get_running_loop().create_future()
        self._head, self._attributes, self._data = head, attributes, b""

    def add(self, piece):
        data = self._data + piece
        if self.done.done() or not (data.startswith(self._head) or self._head.startswith(data)):
            return  # belongs to an earlier question
        self._data, at, values = data, len(self._head), {}
        for attribute in self._attributes:
            if len(data) < at + 3:
                return
            got, size = struct.unpack_from("<BH", data, at)
            if got != attribute:  # Apple promises the order of the question
                values = {}
                break
            if len(data) < at + 3 + size:
                return
            values[attribute] = data[at + 3:at + 3 + size]
            at += 3 + size
        self.done.set_result(values)


def _category(number):
    return CATEGORIES[number] if number < len(CATEGORIES) else "other"


def _rings(waiting):
    """Whether it is about a call. waiting: flags and category."""
    return _category(waiting[1]) in CALLS


def _put(table, key, value, most, keep=lambda value: False):
    """At the end, and without the oldest one if there are more than `most`. One that is to be kept goes only if there are no others."""
    table.pop(key, None)
    table[key] = value
    if len(table) > most:
        del table[next((key for key, value in table.items() if not keep(value)), next(iter(table)))]


def may_hold_a_secret(text):
    """Whether a code, a password or a sign-in link could be in it. No AI gets such a text."""
    return bool(codes.find(text) or any(p.search(text) for p in (_ANNOUNCED, _SIX, _NOTHING_ELSE, _KEY))
                or _SIGN_IN.search(text) and _LINK_OR_DIGITS.search(text))


def _read_apps():
    """Raises OSError if the file is only busy: taken for empty, it would be replaced, and with it everything the person has chosen."""
    found = store.load(APPS)
    if found is None:
        with contextlib.suppress(FileNotFoundError):
            (store.home() / APPS).read_bytes()
    apps = found.items() if isinstance(found, dict) else ()
    return {id: {"name": str(app.get("name", "")), "on": app.get("on") is not False} for id, app in apps if _APP_ID.fullmatch(id) and isinstance(app, dict)}


def _time(data):
    try:
        return time.mktime(time.strptime(data.decode("ascii"), "%Y%m%dT%H%M%S"))
    except (ValueError, OverflowError):
        return time.time()


async def check(devices=None, say=print, seconds=10.0):
    """Tries everything once, with the given iPhones or the paired ones, and tells it in sentences without any content.

    Returns whether all of it works with one of them. Call it from the program with the keyboard too: whether both get along is not known.
    """
    return await gatt.check("notifications", lambda device, say: _check_one(device, say, seconds), devices, say)


async def _check_one(device, say, seconds):
    async with gatt.opened(device, Notices(lambda notice: None), say) as (_, session, packets, radio):
        await asyncio.wait({radio.lost}, timeout=seconds)
        there, counts = {}, {"old": 0, "new": 0, "changed": 0, "removed": 0}
        for event, flags, _, _, uid in (struct.unpack_from("<4BI", data) for source, data in packets if source == SOURCE and len(data) >= 8):
            counts["old" if event == ADDED and flags & OLD else ("new", "changed", "removed")[min(event, REMOVED)]] += 1
            there[uid] = event < REMOVED
        say(f"in {seconds:g} s it reported {', '.join(f'{n} {name}' for name, n in counts.items())}; Windows reported changed services"
            f" {radio.echoes} times")
        if not any(source == SOURCE for source, _ in packets):
            raise PhoneError("NO_NOTICES", SILENCE)
        uid = next((uid for uid in reversed(there) if there[uid]), None)
        if uid is None:
            raise PhoneError("NO_NOTICES", "there is no notification to ask about: send yourself one and try again")
        before, start = len(packets), time.perf_counter()
        got = await session.ask(struct.pack("<BI", 0, uid), [APP, TITLE, SUBTITLE, TEXT, DATE])
        if not got:
            raise PhoneError("NO_NOTICES", "no usable answer to the question about a notification")
        sizes = ", ".join(f"{name} {len(got[a])}" for name, a in (("app", APP), ("title", TITLE), ("subtitle", SUBTITLE), ("text", TEXT), ("date", DATE)))
        say(f"asked about one: {len(packets) - before} packets in {(time.perf_counter() - start) * 1000:.0f} ms, bytes: {sizes}")
        if not (await session.ask(b"\1" + got[APP] + b"\0", [0])).get(0):
            raise PhoneError("NO_NOTICES", "no usable answer to the question about the name of an app")
        say("asked for the name of the app")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # Windows explains its errors in its own language
    raise SystemExit(gatt.main("notices", check, sys.argv[1:]))
