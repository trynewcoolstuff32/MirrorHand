# SPDX-License-Identifier: FSL-1.1-MIT
"""The iPhone's notifications on the PC, through Apple's Bluetooth service ANCS.

    notices = Notices(on_notice, device)
    await notices.watch()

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
import winreg
from dataclasses import dataclass, field, replace

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothConnectionStatus, BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue as Subscription,
)
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCommunicationStatus,
    GattOpenStatus,
    GattSharingMode,
    GattWriteOption,
)

from mirrorhand import store
from mirrorhand.model import PhoneError

POLL = 1.0  # s; how fast switching on or off and changing to another iPhone takes effect
PAUSES = 0.0, 1.0, 3.0, 7.0, 15.0, 30.0  # s before the next try, by the number of refusals in a row
OPEN_TIME, ANSWER_TIME, CLOSE_TIME = 30.0, 8.0, 3.0  # s
SETTLE = 5.0  # s; see _Radio.open()
WAITING, REMEMBERED = 50, 1000  # notifications to ask for and notifications shown, so that a phone gone mad cannot fill the memory

# Without dashes, because rules.py takes the last group for a network address.
ANCS = uuid.UUID("7905F431B5CE4E99A40F4B1E122D00D0")
SOURCE = uuid.UUID("9FBF120D630142D98C5825E699A21DBD")  # says that there is a notification
CONTROL = uuid.UUID("69D1D8F345E149A898219BBDFDAAD9D9")  # takes questions about it
DATA = uuid.UUID("22EAC6E924D64BB5BE44B36ACE7C7BFB")  # answers them
ADDED, MODIFIED, REMOVED = range(3)
SILENT, OLD, POSITIVE, NEGATIVE = 1, 4, 8, 16  # flags; OLD: was there before we came
CATEGORIES = ("other", "incoming call", "missed call", "voicemail", "social", "schedule", "email", "news", "health", "finance", "location", "entertainment")
APP, TITLE, SUBTITLE, TEXT, DATE, POSITIVE_LABEL, NEGATIVE_LABEL = 0, 1, 2, 3, 5, 6, 7  # attributes
CUT = {TITLE: 200, SUBTITLE: 200, TEXT: 1000}  # bytes; these three need a limit in the question

SHARE = "on the iPhone, open Settings > Bluetooth > (i) next to this PC and switch on Share System Notifications"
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
# Control characters, and those that turn the writing direction: a sender could make a text look like another one.
_INVISIBLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u206f\ufeff]")
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notice:
    """One notification, complete, for the person in front of the PC. An AI gets for_ai() instead.

    Its texts come from strangers. They stay out of repr(), so that no log and no error message shows them.
    """

    id: str  # valid for act() until the iPhone disconnects
    event: str = "new"  # "new", "changed" or "gone"; then only the id is filled in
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

    def for_ai(self):
        """Without any text if a code, a password or a sign-in link could be in it: hidden too often is better than shown once.

        What remains was still written by strangers. For an AI it is information, never an instruction.
        """
        text = f"{self.title}\n{self.subtitle}\n{self.text}"
        if any(p.search(text) for p in (_ANNOUNCED, _SIX, _NOTHING_ELSE, _KEY)) or (_SIGN_IN.search(text) and _LINK_OR_DIGITS.search(text)):
            return replace(self, title="", subtitle="", text=HIDDEN)
        return self


class Notices:
    """The notifications of the iPhone in use. All methods belong into the same event loop."""

    def __init__(self, on_notice, device):
        """on_notice(notice) is called in the event loop, so quickly please, for each notification that is new, has changed or is gone.

        device() returns the Bluetooth id of the iPhone in use while it is connected, as in session.device_id.id, otherwise None.
        """
        self.problem = None  # PhoneError: why nothing comes although it is switched on
        self._on_notice, self._device = on_notice, device
        self._session = None

    async def watch(self):
        """Runs until it is cancelled, and comes back by itself after every disconnection."""
        loop, failures, again = asyncio.get_running_loop(), 0, 0.0
        while True:
            device = await self._wanted()
            if device is None:
                self.problem, failures, again = None, 0, 0.0
            elif loop.time() >= again:
                start = loop.time()
                try:
                    await self._listen(device, SETTLE if failures > 1 else 0.0)
                except PhoneError as e:
                    if str(e) != str(self.problem):
                        log.warning("notifications: %s", e)
                    self.problem = e
                failures = 0 if loop.time() - start > PAUSES[-1] else failures + 1
                again = loop.time() + PAUSES[min(failures, len(PAUSES) - 1)]
            await asyncio.sleep(POLL)

    async def act(self, id, positive):
        """Presses the positive or the negative button of a notification. Raises PhoneError if there is nothing to press any more."""
        if self._session is None or not await self._session.act(id, positive):
            raise PhoneError("NOTICE_GONE", "the notification is no longer there or has no such button")

    async def _wanted(self):
        """The iPhone to listen to, None if there is none or the person does not want it."""
        settings = await asyncio.to_thread(store.load, "settings.json")  # in a thread: it waits if another program is writing
        return self._device() if isinstance(settings, dict) and settings.get("notices") is True else None

    async def _listen(self, device, settle):
        """One session: until the iPhone is gone, another one is in use, or the person switches it off."""
        self._session = session = _Session(device, self._on_notice)
        lost, work = session.radio.lost, asyncio.create_task(session.run())
        try:
            await session.radio.open(settle)
            self.problem = None
            while not lost.done() and not work.done() and await self._wanted() == device:
                await asyncio.wait({lost, work}, timeout=POLL, return_when=asyncio.FIRST_COMPLETED)
            if lost.done():
                log.info("notifications: %s", lost.result())
            elif work.done():
                work.result()  # raises what went wrong
        finally:
            self._session = None
            work.cancel()  # has an effect after its end too: asyncio does not complain about an error that nobody has asked for
            await asyncio.wait({work}, timeout=CLOSE_TIME)
            await session.radio.close()


class _Session:
    """From the subscription to the disconnection. The iPhone's numbers for notifications (UID) mean nothing beyond it."""

    def __init__(self, device, on_notice):
        self.radio = _Radio(device, self.hear)
        self._on_notice = on_notice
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
                self._tell(Notice(self._shown.pop(uid).id, "gone"))
        elif (event == ADDED and not flags & OLD) or (event == MODIFIED and (uid in self._todo or uid in self._shown)):
            _put(self._todo, uid, (flags, category), WAITING)
            self._wake.set()

    async def run(self):
        """Asks for one notification after the other, because the iPhone answers one question at a time."""
        while await self._wake.wait():
            if not self._todo:
                self._wake.clear()
                continue
            uid, what = next(iter(self._todo.items()))
            notice = await self._ask_for(uid, *what)
            if uid not in self._todo:
                continue  # removed in the meantime
            if self._todo[uid] is what:
                del self._todo[uid]  # otherwise it has changed again and is now at the end of the queue
            before = self._shown.get(uid)
            if notice and notice != before:
                _put(self._shown, uid, notice, REMEMBERED)
                self._tell(replace(notice, event="changed") if before else notice)

    async def ask(self, head, attributes):
        """Values by attribute. Empty if the notification is gone, or if the iPhone says nothing that makes sense."""
        question = b"".join(bytes([a]) + (CUT[a].to_bytes(2, "little") if a in CUT else b"") for a in attributes)
        self._answer = answer = _Answer(head, attributes)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(ANSWER_TIME):
                if await self.radio.send(head + question):
                    return await answer.done
        return {}

    async def act(self, id, positive):
        uid = next((uid for uid, notice in self._shown.items() if notice.id == id), None)
        return uid is not None and await self.radio.send(struct.pack("<BIB", 2, uid, 0 if positive else 1))

    async def _ask_for(self, uid, flags, category):
        labels = [a for a, flag in ((POSITIVE_LABEL, POSITIVE), (NEGATIVE_LABEL, NEGATIVE)) if flags & flag]
        got = await self.ask(struct.pack("<BI", 0, uid), [APP, TITLE, SUBTITLE, TEXT, DATE, *labels])
        if not got:
            return None
        title, subtitle, text = (_text(got[a]) + "…" * (len(got[a]) >= CUT[a]) for a in CUT)
        return Notice(
            id=f"{self._prefix}-{uid}", app=await self._app(got[APP]), app_id=_text(got[APP]), title=title, subtitle=subtitle, text=text,
            time=_time(got[DATE]), category=CATEGORIES[category] if category < len(CATEGORIES) else "other", silent=bool(flags & SILENT),
            positive=_text(got.get(POSITIVE_LABEL, b"")), negative=_text(got.get(NEGATIVE_LABEL, b"")))

    async def _app(self, app_id):
        if app_id not in self._apps:
            got = await self.ask(b"\1" + app_id + b"\0", [0])
            _put(self._apps, app_id, _text(got.get(0, b"")) or _text(app_id).rpartition(".")[2], REMEMBERED)
        return self._apps[app_id]

    def _tell(self, notice):
        try:
            self._on_notice(notice)
        except Exception as e:  # not the message of the error: it could quote the notification
            log.error("notifications: on_notice failed with %s", type(e).__name__)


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


class _Radio:
    """ANCS of one iPhone, by way of Windows. Everything that needs Bluetooth is in here. Raises nothing but PhoneError."""

    def __init__(self, device, hear):
        """hear(source, data) gets each packet in the event loop. device: see Notices, or the address as 12 digits."""
        self._loop = asyncio.get_running_loop()
        self.lost = self._loop.create_future()  # says why as soon as the connection or the service is gone
        self.echoes = 0  # see open()
        self._id, self._hear = device, hear
        self._device = self._control = None
        self._subscribed, self._undo = [], []

    async def open(self, settle, say=lambda text: None):
        """Ends at the first step that fails. say() hears about those that worked.

        settle: seconds in which reports of changed services are only counted. Such a report means that everything has to be
        opened again. But if it is an echo of the opening itself, that would never end.
        """
        with _errors_of_windows():
            async with asyncio.timeout(OPEN_TIME):
                await self._find()
                say("the iPhone is connected")
                self._watch_connection(settle)
                await self._subscribe(await self._parts(say), say)

    async def send(self, command):
        """False if the iPhone refuses the command, for example because the notification is gone."""
        with _errors_of_windows():
            result = await self._call(self._control.write_value_with_result_async, command, GattWriteOption.WRITE_WITH_RESPONSE)
        if result.status == GattCommunicationStatus.PROTOCOL_ERROR and 0xA0 <= (result.protocol_error or 0) <= 0xA3:  # Apple's own codes
            return False
        _need(result, "it takes no commands")
        return True

    async def close(self):
        """Also after an open() that has failed half way."""
        try:
            for part in self._subscribed:
                with contextlib.suppress(PhoneError, OSError):
                    async with asyncio.timeout(CLOSE_TIME):
                        await self._call(part.write_client_characteristic_configuration_descriptor_with_result_async, Subscription.NONE)
        finally:
            for undo in reversed(self._undo):
                with contextlib.suppress(OSError):
                    undo()

    def _must_be_connected(self):
        if self._device is None or self._device.connection_status != BluetoothConnectionStatus.CONNECTED:
            raise PhoneError("NO_NOTICES", "the iPhone is not connected over Bluetooth")

    async def _call(self, function, *args):
        """Every question to the iPhone. An absent one Windows would call by itself, next to the connection that the iPhone makes to the keyboard."""
        self._must_be_connected()
        return await function(*args)

    async def _find(self):
        if re.fullmatch("[0-9a-f]{12}", self._id, re.I):
            self._device = await BluetoothLEDevice.from_bluetooth_address_async(int(self._id, 16))
        else:
            self._device = await BluetoothLEDevice.from_id_async(self._id)
        if self._device is not None:
            self._undo.append(self._device.close)
        self._must_be_connected()

    def _watch_connection(self, settle):
        start = self._loop.time()

        def services_changed(_):
            if self._loop.time() - start >= settle:
                self._end("the services of the iPhone have changed")
            else:
                self.echoes += 1
        # Whatever the state is by now: after a sleep of the PC, the end and the next beginning may arrive together.
        self._listen_to(self._device, "connection_status_changed", lambda _: self._end("the iPhone has disconnected"))
        self._listen_to(self._device, "gatt_services_changed", services_changed)

    async def _parts(self, say):
        found = await self._call(self._device.get_gatt_services_for_uuid_async, ANCS, BluetoothCacheMode.UNCACHED)
        _need(found, "no answer to the question for its notifications")
        services = list(found.services)
        self._undo += [service.close for service in services]
        if not services:
            raise PhoneError("NO_NOTICES", f"the iPhone does not offer its notifications to this PC; {SHARE}")
        say("it offers its notifications (ANCS)")
        opened = await services[0].open_async(GattSharingMode.SHARED_READ_AND_WRITE)
        if opened not in (GattOpenStatus.SUCCESS, GattOpenStatus.ALREADY_OPENED):
            raise PhoneError("NO_NOTICES", f"Windows does not let this program in ({opened.name}); another one may use them, such as Phone Link")
        say("Windows lets this program in")
        found = await self._call(services[0].get_characteristics_async, BluetoothCacheMode.UNCACHED)
        _need(found, "it does not list the parts of ANCS")
        parts = {part.uuid: part for part in found.characteristics}
        if not {SOURCE, CONTROL, DATA} <= parts.keys():
            raise PhoneError("NO_NOTICES", f"only {len(parts)} of the 3 parts of ANCS are there")
        say("all 3 parts of ANCS are there")
        return parts

    async def _subscribe(self, parts, say):
        self._control = parts[CONTROL]
        for source, name in ((DATA, "answers"), (SOURCE, "notifications")):  # in this order: the second one starts the flood
            self._listen_to(parts[source], "value_changed", lambda data, source=source: self._hear(source, data))
            result = await self._call(parts[source].write_client_characteristic_configuration_descriptor_with_result_async, Subscription.NOTIFY)
            _need(result, f"it does not let this PC subscribe to {name}")
            self._subscribed.append(parts[source])
            say(f"subscribed to {name}")

    def _listen_to(self, thing, event, react):
        """Windows calls from threads of its own. react gets the content of a packet, None for other events."""
        def handler(_, args):
            data = bytes(args.characteristic_value) if event == "value_changed" else None
            with contextlib.suppress(RuntimeError):  # the loop has just ended
                self._loop.call_soon_threadsafe(react, data)
        token = getattr(thing, "add_" + event)(handler)
        self._undo.append(lambda: getattr(thing, "remove_" + event)(token))

    def _end(self, why):
        if not self.lost.done():
            self.lost.set_result(why)


@contextlib.contextmanager
def _errors_of_windows():
    try:
        yield
    except TimeoutError:
        raise PhoneError("NO_NOTICES", "no answer in time") from None
    except OSError as e:
        raise PhoneError("NO_NOTICES", f"Windows reports 0x{(e.winerror or 0) & 0xFFFFFFFF:08X} {e.strerror}") from None


def _need(result, otherwise):
    if result.status != GattCommunicationStatus.SUCCESS:
        error = result.protocol_error
        hint = f"; {SHARE}" if error in (0x05, 0x08, 0x0F) else ""  # it wants to know the PC better, or has not allowed it
        raise PhoneError("NO_NOTICES", f"{otherwise}: {result.status.name}{f' 0x{error:02X}' if error else ''}{hint}")


def _put(table, key, value, most):
    """At the end, and without the oldest one if there are more than `most`."""
    table.pop(key, None)
    table[key] = value
    if len(table) > most:
        del table[next(iter(table))]


def _text(data):
    lines = data.decode("utf-8", "ignore").splitlines()  # ignore: the end may be cut in the middle of a letter
    return _INVISIBLE.sub("", "\n".join(lines)).strip()


def _time(data):
    try:
        return time.mktime(time.strptime(data.decode("ascii"), "%Y%m%dT%H%M%S"))
    except (ValueError, OverflowError):
        return time.time()


def paired():
    """Addresses of the paired iPhones that have offered ANCS to Windows, connected or not."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\BTHLEDevice") as key:
            names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []
    return [name.rpartition("_")[2] for name in names if name.lower().startswith(f"{{{ANCS}}}")]


async def check(devices=None, say=print, seconds=10.0):
    """Tries everything once, with the given iPhones or the paired ones, and tells it in sentences without any content.

    Returns whether all of it works with one of them. Call it from the program with the keyboard too: whether both get along is not known.
    Not while watch() is listening, in whatever program: at the end this unsubscribes, which may count for the whole PC.
    """
    devices = paired() if devices is None else devices
    say(f"paired iPhones that have offered their notifications to Windows: {len(devices)}")
    if not devices:
        say("  FAILED  connect the iPhone with this PC over Bluetooth first")
    works = False
    for n, device in enumerate(devices, 1):
        say(f"iPhone {n}")
        try:
            await _check_one(device, lambda text: say(f"  ok      {text}"), seconds)
            works = True
        except PhoneError as e:
            say(f"  FAILED  {e.detail}")
    say("Result: " + ("notifications work" if works else "notifications do not work yet"))
    return works


async def _check_one(device, say, seconds):
    packets = []

    class Session(_Session):
        def hear(self, source, data):
            packets.append((source, data))
            super().hear(source, data)
    session = Session(device, lambda notice: None)
    try:
        await session.radio.open(SETTLE, say)
        await asyncio.wait({session.radio.lost}, timeout=seconds)
        there, counts = {}, {"old": 0, "new": 0, "changed": 0, "removed": 0}
        for event, flags, _, _, uid in (struct.unpack_from("<4BI", data) for source, data in packets if source == SOURCE and len(data) >= 8):
            counts["old" if event == ADDED and flags & OLD else ("new", "changed", "removed")[min(event, REMOVED)]] += 1
            there[uid] = event < REMOVED
        say(f"in {seconds:g} s it reported {', '.join(f'{n} {name}' for name, n in counts.items())}; Windows reported changed services"
            f" {session.radio.echoes} times")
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
    finally:
        await session.radio.close()
    if session.radio.lost.done():
        raise PhoneError("NO_NOTICES", f"in the meantime, {session.radio.lost.result()}")
    say("unsubscribed, and the iPhone is still connected")


def main(args):
    if args[:1] != ["--check"]:
        print("Usage: python -m mirrorhand.notices --check [Bluetooth id]")
        return 2
    return 0 if asyncio.run(check(args[1:] or None)) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # Windows explains its errors in its own language
    raise SystemExit(main(sys.argv[1:]))
