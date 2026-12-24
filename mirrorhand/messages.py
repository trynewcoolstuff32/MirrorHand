# SPDX-License-Identifier: FSL-1.1-MIT
"""The messages of the iPhone, SMS and iMessage, over Bluetooth (Message Access Profile): read, mark as read, send.

Nothing happens until "messages" is true in settings.json. Texts, names and numbers stay in memory: they reach neither a file nor the log nor
an error message, and they are gone as soon as the person switches this off or another iPhone is in use.
«python -m mirrorhand.messages --check» tries it on the iPhone, step by step, sends nothing and shows no content.
Reasons: docs/adr/0041-messages-and-contacts.md
"""

import collections
import contextlib
import html
import logging
import math
import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field

from mirrorhand import contacts, obex, rfcomm, store
from mirrorhand.contacts import CONNECTING, POLL, READY, Duty, digits, same
from mirrorhand.gatt import paired, visible
from mirrorhand.model import PhoneError, mistake

MAP = bytes.fromhex("BB582B40420C11DBB0DE0800200C9A66")  # the service on the iPhone
REPORTS = bytes.fromhex("BB582B41420C11DBB0DE0800200C9A66")  # the one on this PC, which hears about new messages
ASKED = 50  # messages in one list. An iPhone 13 had no more than the last 10, and none that were sent
SUBJECT = 255  # letters of a text that the list may already have
TEXT_TIME = 45.0  # s for one text. Right after its arrival it once took 33 s
SEND_TIME = 30.0  # s; it took 1.8 s
RESULT_TIME = 8.0  # s to wait for the iPhone to say that a message has gone out
TRIES = 2  # for one text
LOOK, LOOK_ANYWAY = 30.0, 180.0  # s between two lists: without reports from the iPhone, and with them
KEPT, LENGTH = 500, 20_000  # messages in memory, and letters of one
MOST, TO = 1600, 10  # letters and recipients of a message to send: the person has to be able to read all of it before they say yes
SENDING, TAKEN, SENT, DELIVERED, FAILED, UNKNOWN = "sending", "taken", "sent", "delivered", "failed", "unknown"
OUTCOMES = {"SendingSuccess": SENT, "DeliverySuccess": DELIVERED, "SendingFailure": FAILED, "DeliveryFailure": FAILED}
# Parameters of the requests, with the bytes that they take
COUNT, NO_FILES, KEEP, AGAIN, REPORT, SHORT, UTF8, ABOUT, VALUE = 0x01, 0x0A, 0x0B, 0x0C, 0x0E, 0x13, 0x14, 0x17, 0x18
_ROW = re.compile(r"""<(msg|event)((?:\s+[\w:-]+\s*=\s*(?:"[^"<]*"|'[^'<]*'))+)\s*/?>""")
_FIELD = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_HANDLE = re.compile("[0-9A-F]{1,16}")
_HALF = re.compile("[\ud800-\udfff]")  # the first half of an emoji, cut off by a program: it cannot be sent
log = logging.getLogger(__name__)


# ---- What goes over the air


def rows(data):
    """[{attribute: value}] of a list of messages or a report. No XML parser: a stranger writes into these texts, and there is nothing else to read."""
    return [{f[1]: html.unescape(f[2] if f[2] is not None else f[3]) for f in _FIELD.finditer(m[2])}
            for m in _ROW.finditer(data.decode("utf-8", "replace"))]


def when(text):
    """«20261016T001145» -> time.time(). The iPhone does not say its time zone, so that of the PC counts."""
    try:
        return time.mktime(time.strptime(text[:15], "%Y%m%dT%H%M%S"))
    except (ValueError, OverflowError):
        return time.time()


def read_message(data):
    """(name, number, text) of a message in the format bMessage. Name and number are those of the sender."""
    head, _, body = data.decode("utf-8", "replace").partition("BEGIN:BENV")
    lines = re.split("\r?\n", head)  # not splitlines(): a name could hold one of its other ends, and a number after it
    card = dict(reversed([(key.partition(";")[0].lower(), value.strip()) for key, _, value in (line.partition(":") for line in lines)]))
    _, _, text = body.partition("BEGIN:MSG")
    text = text.rpartition("END:MSG")[0].removeprefix("\r").removeprefix("\n")  # what stands behind belongs to the envelope, however often the text says so
    text = re.sub("^/(/*END:MSG)", r"\1", visible(text).rstrip(), flags=re.M)
    return _line(card.get("fn") or card.get("n", "")), _line(card.get("tel") or card.get("email", "")), text[:LENGTH]


def write_message(numbers, text):
    """A message to these numbers, as the iPhone takes it. All of them get the same one, and each of them sees the others."""
    lines = (re.sub("^(/*END:MSG)", r"/\1", line) for line in text.split("\n"))
    content = "\r\n".join(("BEGIN:MSG", *lines, "END:MSG", ""))
    cards = [line for number in numbers for line in ("BEGIN:VCARD", "VERSION:2.1", "N:", f"TEL:{number}", "END:VCARD")]
    return "\r\n".join(("BEGIN:BMSG", "VERSION:1.0", "STATUS:READ", "TYPE:SMS_GSM", "FOLDER:telecom/msg/outbox", "BEGIN:BENV", *cards, "BEGIN:BBODY",
                        "CHARSET:UTF-8", f"LENGTH:{len(content.encode())}", f"{content}END:BBODY", "END:BENV", "END:BMSG", "")).encode()


def _line(text):
    return " ".join(visible(text).split())[:100]


def _list(client, wait=obex.STEP):
    return client.get("x-bt/MAP-msg-listing", "inbox", {COUNT: (ASKED, 2), SHORT: (SUBJECT, 1)}, wait=wait)


def _get(client, handle, wait=TEXT_TIME):
    return client.get("x-bt/message", handle, {NO_FILES: (0, 1), UTF8: (1, 1)}, wait=wait)


def _want_reports(client, on, wait=obex.STEP):
    client.put("x-bt/MAP-NotificationRegistration", b"0", given={REPORT: (int(on), 1)}, wait=wait)


# ---- What this program keeps


@dataclass(eq=False)
class Message:
    """One message. Its text comes from a stranger, so it stays out of repr(): no log and no error message shows it."""

    time: float
    text: str = field(repr=False)
    name: str = field(default="", repr=False)  # of the sender, as the iPhone shows it
    numbers: tuple[str, ...] = field(default=(), repr=False)  # of the sender, or of all who get it; empty as long as it is not known
    mine: bool = False  # sent from here. What was sent on the iPhone itself, it does not tell
    read: bool = True
    whole: bool = True  # False: only its beginning, the text is still to come
    state: str = ""  # of one that was sent from here: SENDING, TAKEN, SENT, DELIVERED, FAILED or UNKNOWN
    handle: str = field(default="", repr=False)  # its name on the iPhone, valid for one connection
    key: tuple = field(default=(), repr=False)  # finds it again in the next connection
    tries: int = 0
    id: str = field(default_factory=lambda: secrets.token_hex(6), repr=False)  # of its conversation as long as its number is not known
    done: threading.Event = field(default_factory=threading.Event, repr=False)  # nothing more is to be expected


@dataclass(eq=False)
class Talk:
    """All messages with one person or one group, oldest first."""

    id: str
    key: tuple = field(repr=False)
    messages: list[Message] = field(default_factory=list, repr=False)

    @property
    def can_answer(self):
        """A parcel service may have sent its name in place of a number."""
        return bool(self.key) and all(digits(n) for n in self.key)

    @property
    def unread(self):
        return sum(not m.read for m in self.messages)


@dataclass(frozen=True)
class Draft:
    """What the person says yes to: this text to these numbers from this iPhone, and nothing else."""

    device: str = field(repr=False)
    to: tuple[tuple[str, str], ...] = field(repr=False)  # (number, name)
    text: str = field(repr=False)


class Messages(Duty):
    """Reads what has come in, keeps it in conversations, and sends.

    The thread of Duty does everything that asks something of the iPhone, one thing at a time: what the person waits for comes first."""

    WHAT, SERVICE, TARGET = "messages", rfcomm.MESSAGES, MAP
    NOTHING = "NO_MESSAGES"
    ALLOW = "on the iPhone, open Settings > Bluetooth > (i) next to this PC and switch on Show Notifications"

    def __init__(self, address, tell, news, contacts, radio=rfcomm):
        """news(id, change) hears that a conversation has a "new" message or has "changed". contacts: Contacts, for the names."""
        super().__init__(address, tell, radio)
        self._news, self._contacts = news, contacts
        self._sends, self._look_at = (), 0.0  # _look_at: when to ask for the list again
        self._forget()

    def _forget(self):
        with self._lock:
            for message in self._sends:
                message.state = FAILED
                message.done.set()
            self._all, self._ids, self._first = [], {}, True  # _ids: {who takes part: id}; _first: nothing has been read yet
            self._moved = {}  # {former id: id} of conversations that have turned out to be another one
            self._sends, self._marks, self._outcomes = collections.deque(), collections.deque(), {}  # _outcomes: {handle: state} of reports that came early

    # What others see

    def state(self):
        with self._lock:
            return {**super().state(), "unread": sum(not m.read for m in self._all)}

    def talks(self):
        """All conversations, the latest first."""
        self.must_be_on()
        self._tidy()  # never while the lock is held: this tells others, who then ask for the state
        with self._lock:
            return sorted(self._sorted(), key=lambda t: t.messages[-1].time, reverse=True)

    def talk(self, id):
        for talk in self.talks():
            if talk.id == self._moved.get(id, id):
                return talk
        raise PhoneError("NO_TALK", "no conversation with this id: list them again")

    def name(self, talk):
        """Who takes part, as the person knows them. Empty without a name."""
        names = self.names(talk)
        return ", ".join(n or k for n, k in zip(names, talk.key, strict=True)) if any(names) else ""

    def names(self, talk):
        """The name of each one who takes part, in the order of the key. Empty if it is not known."""
        names = [self._contacts.name(n) for n in talk.key]
        if len(names) == 1 and not names[0]:
            names = [next((m.name for m in reversed(talk.messages) if m.name and not digits(m.name)), "")]
        return names

    def tell(self, talk, last=1, veil=None):
        """A conversation as the API gives it away, with its last messages. veil: function(text) for an AI, which gets nothing without it."""
        veil = veil or (lambda text: text)
        messages = [{"time": m.time, "text": veil(m.text), "name": veil(m.name), "mine": m.mine, "read": m.read, "whole": m.whole, "state": m.state}
                    for m in talk.messages[-last:]]
        return {"id": talk.id, "name": veil(self.name(talk)), "numbers": [veil(n) for n in talk.key], "can_answer": talk.can_answer, "unread": talk.unread,
                "messages": messages}

    def _sorted(self):
        """The messages by who takes part. The number of a sender comes later than their name, and two people may have the same name. So a message
        stands alone until its number is there: an answer to it must not go to the other one, and a yes to reading one of them is none for both."""
        talks, alone = [], []
        for m in sorted(self._all, key=lambda m: m.time):
            if not m.numbers:
                alone.append(Talk(m.id, (m.name,), [m]))
                continue
            talk = next((t for t in talks if _alike(t.key, m.numbers)), None)
            if not talk:
                talk = Talk(self._id(m.numbers), m.numbers)
                talks.append(talk)
            talk.messages.append(m)
        return talks + alone

    def _id(self, key):
        for other, id in self._ids.items():
            if _alike(other, key):
                return id
        return self._ids.setdefault(key, secrets.token_hex(6))

    def _move(self, message, numbers):
        """The number of a sender has come after their name. The id under which the message stood alone goes on to be valid: a client may just have
        heard it."""
        former, before = self._where(message), set(self._ids.values())
        message.numbers = numbers
        now = self._where(message)
        if former and former != now:
            if now in before:
                self._moved[former] = now
            else:
                self._ids = {key: former if id == now else id for key, id in self._ids.items()}

    def _where(self, message):
        """The id of its conversation, empty if it has been forgotten."""
        with self._lock:
            return next((t.id for t in self._sorted() if any(m is message for m in t.messages)), "")

    # Sending

    def draft(self, to, text):
        """to: phone numbers, ids of numbers from the contacts, or the id of one conversation. Raises PhoneError if this cannot be sent."""
        self.must_be_on()
        self._tidy()
        text = visible(text).strip()
        if not text or len(text) > MOST or _HALF.search(text):
            raise PhoneError("BAD_MESSAGE", f"a text has 1 to {MOST} letters, and none of them is only half of one")
        if len(to) > TO:  # before anybody looks for them
            raise PhoneError("BAD_MESSAGE", f"a message goes to 1 to {TO} numbers")
        numbers = []
        for n, one in enumerate(to, 1):
            for number in self._numbers(n, one):
                if not any(same(digits(number), digits(other)) for other in numbers):
                    numbers.append(number)
        if not 1 <= len(numbers) <= TO:
            raise PhoneError("BAD_MESSAGE", f"a message goes to 1 to {TO} numbers")
        return Draft(self._address(), tuple((digits(n), self._contacts.name(n)) for n in numbers), text)

    def _numbers(self, n, one):
        with self._lock:
            talk = next((t for t in self._sorted() if t.id == self._moved.get(one, one)), None)
        if talk and not talk.can_answer:
            raise PhoneError("BAD_MESSAGE", f"recipient {n} has sent a name in place of a number, so nobody can answer")
        numbers = talk.key if talk else (self._contacts.number(one) or one,)
        if not all(digits(number) for number in numbers):
            raise PhoneError("BAD_MESSAGE", f"recipient {n} is no phone number, no id from the contacts and no conversation")
        return numbers

    def send(self, draft, stop):
        """Hands it to the iPhone, once and never again. Returns (id of the conversation, state)."""
        self.must_be_ready(draft)
        message = Message(time.time(), draft.text, numbers=tuple(n for n, _ in draft.to), mine=True, state=SENDING)
        with self._lock:
            self._sends.append(message)
        self._wake.set()
        end = math.inf
        while not message.done.wait(0.05) and time.monotonic() < end:
            with self._lock:
                if message in self._sends and (stop.is_set() or self.phase != READY):  # its turn has not come yet
                    self._sends.remove(message)
                    raise PhoneError("STOPPED" if stop.is_set() else "NO_BLUETOOTH", "nothing was sent")
            if message.state == TAKEN:
                end = min(end, time.monotonic() + RESULT_TIME)
        if message.state == UNKNOWN:
            raise PhoneError("UNKNOWN_RESULT", "the connection broke in the middle: look at the iPhone before you send it again")
        if message.state == FAILED:
            raise PhoneError("NOT_SENT", "the iPhone did not send the message")
        return self._where(message), message.state

    def must_be_ready(self, draft):
        """Raises PhoneError if the iPhone for which this was written cannot take it now."""
        if not draft.device or not draft.device == self._wanted() == self._whose or self.phase != READY:  # the connection may still be that of another
            raise PhoneError(self.problem or "NO_BLUETOOTH", "the iPhone is not connected for messages, so nothing was sent")

    def seen(self, id):
        """Marks a conversation as read, on the iPhone too. The sender may get a receipt for that."""
        talk = self.talk(id)
        with self._lock:
            self._marks.extend(m for m in talk.messages if not m.read)
        self._wake.set()

    # The thread that talks with the iPhone

    def _serve(self, address):
        with self._lock:
            self._outcomes.clear()
            for m in self._all:
                m.handle = ""  # the next connection may give it to another message
        with self._connection(address) as client:
            client.go("telecom", "msg")
            with self._reports(client, address) as reports:
                self._look(client, address, reports)
                self._be(READY)
                try:
                    while self._wanted() == address:
                        if not self._one(client, address, reports):
                            client.must_be_there()
                            self._wake.wait(POLL)
                            self._wake.clear()
                finally:
                    self._be(CONNECTING)  # nothing more is taken for sending

    @contextlib.contextmanager
    def _reports(self, client, address):
        """The iPhone tells at once when something has come in. Without that, the list is read more often. Yields the _Reports, None without."""
        reports = None
        try:
            try:
                reports = _Reports(self._radio, address, self._heard)
                _want_reports(client, on=True)
            except (PhoneError, obex.Refused) as e:
                log.info("messages: the iPhone will not report new ones: %s", e)
            yield reports
        finally:
            if reports:
                reports.close()

    def _heard(self, body):
        """A report. It says only that there is something new, or what has become of a message that was sent from here."""
        for row in rows(body):
            handle, kind = row.get("handle", "").upper(), row.get("type")
            if kind in OUTCOMES:
                self._outcome(handle, OUTCOMES[kind])
            elif kind != "MessageShift":  # from the outbox to those that were sent
                self._look_at = 0.0
        self._wake.set()

    def _outcome(self, handle, state):
        if not handle:  # one that is on its way has none yet, and this may be about any other
            return
        with self._lock:
            message = next((m for m in self._all if m.mine and m.handle == handle), None)
            if not message:  # quicker than the answer to the sending itself
                self._outcomes = dict([*self._outcomes.items(), (handle, state)][-TO:])
                return
            message.state = state
            message.done.set()
        self._news(self._where(message), "changed")

    def _one(self, client, address, reports):
        """Does what comes first now. False if there is nothing to do."""
        with self._lock:
            text = next((m for m in reversed(self._all) if not m.whole and m.handle and m.tries < TRIES), None)
            send, mark = self._sends and self._sends.popleft(), None
            if send:
                self._all.append(send)
            elif self._marks:
                mark = self._marks.popleft()
        if send:
            self._push(client, send)
        elif mark:
            self._mark(client, mark)
        elif time.monotonic() >= self._look_at:
            self._look(client, address, reports)
        elif text:
            self._fetch(client, address, text)
        else:
            return False
        return True

    def _push(self, client, message):
        try:
            found = client.put("x-bt/message", write_message(message.numbers, message.text), "outbox", {UTF8: (1, 1), KEEP: (0, 1), AGAIN: (1, 1)},
                               wait=SEND_TIME)
        except obex.Refused as e:
            log.warning("messages: the iPhone does not send: %s", e)
            message.state = FAILED
        except BaseException:  # also a mistake of this program: nobody waits for a message that may never have gone
            message.state = UNKNOWN
            raise
        else:
            with self._lock:
                message.handle = str(found.get(obex.NAME, "")).upper()
                message.state = self._outcomes.pop(message.handle, TAKEN)
        finally:
            if message.state != TAKEN:
                message.done.set()
        self._news(self._where(message), "changed")

    def _mark(self, client, message):
        if message.handle:
            try:
                client.put("x-bt/messageStatus", b"0", message.handle, {ABOUT: (0, 1), VALUE: (1, 1)})
            except obex.Refused as e:
                return log.warning("messages: the iPhone does not mark as read: %s", e)
        message.read = True
        self._news(self._where(message), "changed")
        return self._say()

    def _look(self, client, address, reports=None):
        """Reads the list. New ones come with the beginning of their text."""
        self._look_at = time.monotonic() + (LOOK_ANYWAY if reports and reports.connected else LOOK)
        found = rows(_list(client).body)
        with self._lock:
            if self._whose != address:
                return
            before = len(self._all)
            new, changed = self._merge(found)
            all_of_them, self._first = self._first or len(self._all) < before + len(new), False  # some are gone, and nobody knows any more whose
        if all_of_them:
            self._news("", "changed")
        else:
            for change, some in ("new", new), ("changed", changed):
                for id in {self._where(m) for m in some}:
                    self._news(id, change)
        self._say()

    def _merge(self, found):
        """(messages that are new, messages that have changed)"""
        known, count, new, changed = {m.key: m for m in self._all if not m.mine}, collections.Counter(), [], []
        there = []
        for row in found:
            handle, same_one = row.get("handle", "").upper(), tuple(row.get(k, "") for k in ("datetime", "sender_name", "subject"))
            if not _HANDLE.fullmatch(handle):
                continue
            count[same_one] += 1
            key, read = (*same_one, count[same_one]), row.get("read") == "yes"
            m = known.get(key)
            if not m:
                number = digits(row.get("sender_addressing", ""))
                m = Message(when(key[0]), visible(key[2])[:LENGTH], _line(key[1]), (number,) if number else (), read=read, whole=False, key=key)
                new.append(m)
            elif read and not m.read:
                changed.append(m)
            m.handle, m.read = handle, read or m.read
            there.append(m)
        changed += self._older(there)
        self._all = sorted(self._all + new, key=lambda m: m.time)[-KEPT:]
        return new, changed

    def _older(self, there):
        """What the list of the last ten says about the others: deleted, if it goes further back than they do; read, if a later one from the same
        number is read. Returns the messages that have changed by that."""
        if not there:
            return []
        begin = min(m.time for m in there)
        gone = {id(m) for m in self._all if not m.mine and m.time > begin and not any(m is t for t in there)}
        self._all = [m for m in self._all if id(m) not in gone]
        until = {}
        for m in there:
            if m.read and m.numbers:  # not by the name: two people may have the same one
                until[m.numbers] = max(m.time, until.get(m.numbers, 0))
        read = [m for m in self._all if not m.read and not m.mine and m.time < until.get(m.numbers, 0) and not any(m is t for t in there)]
        for m in read:
            m.read = True
        return read

    def _fetch(self, client, address, message):
        """The whole text, and the number of the sender: the list has only the name."""
        message.tries += 1
        try:
            name, number, text = read_message(_get(client, message.handle).body)
        except obex.Refused as e:
            log.info("messages: no text: %s", e)
            return
        with self._lock:
            if self._whose != address:
                return
            message.whole, message.text = True, text or message.text
            if number:
                self._move(message, (digits(number) or number,))
            message.name = name or message.name
        self._news(self._where(message), "changed")


def _alike(one, other):
    """Whether these are the same people. The one that a number belongs to may be written with or without the country."""
    return len(one) == len(other) and all(any(a == b or same(digits(a), digits(b)) for b in other) for a in one)


class _Reports:
    """The service of this PC to which the iPhone reports. Only this one iPhone gets in."""

    def __init__(self, radio, address, hear):
        self.connected = self._closed = False
        self._address, self._hear, self._socket = address, hear, None
        self._listener = radio.Listener()
        self._thread = threading.Thread(target=self._run, name="backend_reports", daemon=True)
        self._thread.start()

    def close(self):
        self._closed = True
        self._listener.close()
        if self._socket:
            obex.hang_up(self._socket)
        self._thread.join(2 * POLL)

    def _run(self):
        while not self._closed:
            self._socket, where = self._listener.accept(POLL) or (None, "")
            if not self._socket:
                continue
            if self._closed:  # it came in at the very end, when close() did not know it yet
                obex.hang_up(self._socket)
                return
            try:
                if rfcomm.number(where) == rfcomm.number(self._address):
                    self.connected = True
                    obex.Server(self._socket, REPORTS, self._took).run()
            except obex.Broken as e:
                log.info("messages: the iPhone reports no more: %s", e)
            finally:
                self.connected = False
                obex.hang_up(self._socket)

    def _took(self, kind, _, body):
        if kind.lower() == "x-bt/map-event-report":
            self._hear(body)


# ---- Trying it out


CHECK = 28.0  # s for everything
REPORTED = 8.0  # s for the iPhone to connect to this PC; it took 0.3 s
MESSAGES_ON, CONTACTS_ON = Messages.ALLOW, contacts.Contacts.ALLOW


class Check:
    """Every step once, with one iPhone. It says numbers, codes and lengths only, never a text, a name, a number or an address."""

    def __init__(self, address, say=print, radio=rfcomm, seconds=CHECK, unread=False):
        """unread: also reads a message that is still unread, to see whether that marks it as read. It could give its sender a receipt."""
        self._address, self._say, self._radio, self._unread = address, say, radio, unread
        self._end, self.works = time.monotonic() + seconds, True

    def run(self):
        """Returns whether everything works."""
        with self._part("messages", MESSAGES_ON), self._open("messages", rfcomm.MESSAGES, MAP) as client:
            self._messages(client)
            with self._part("reports of new messages", ""):
                self._reports(client)
        with self._part("contacts", CONTACTS_ON), self._open("contacts", rfcomm.CONTACTS, contacts.TARGET) as client:
            found = self._timed("contacts", lambda: contacts.book(client, self._left(contacts.LOAD)).body, len)
            cards = contacts.read_cards(found)
            self._ok(f"contacts with a number: {len(cards)}, numbers: {sum(len(n) for _, n in cards)}")
        return self.works

    def _left(self, most):
        """s for the next step. At least a little, so that it is that step which reports that the time is over."""
        return max(0.01, min(most, self._end - time.monotonic()))

    def _ok(self, text):
        self._say(f"  ok      {text}")

    def _timed(self, what, work, size=None):
        start = time.monotonic()
        found = work()
        self._ok(f"{what}: {(time.monotonic() - start) * 1000:.0f} ms{f', {size(found)} bytes' if size else ''}")
        return found

    @contextlib.contextmanager
    def _part(self, name, hint):
        try:
            yield
        except PhoneError as e:
            self._failed(name, f"{e}{f'; {hint}' if e.code in ('NO_MESSAGES', 'NO_CONTACTS') else ''}")
        except obex.Refused as e:
            self._failed(name, f"the iPhone says {e}{f'; {hint}' if hint else ''}")
        except obex.Broken as e:
            self._failed(name, str(e))
        except Exception as e:  # its message could quote what the iPhone has sent
            self._failed(name, mistake(e))

    def _failed(self, name, why):
        self.works = False
        self._say(f"  FAILED  {name}: {why}")

    @contextlib.contextmanager
    def _open(self, name, service, target):
        socket = self._timed(f"{name}, connection", lambda: self._radio.connect(self._address, service, self._left(rfcomm.CONNECT)))
        client = obex.Client(socket)
        try:
            self._ok(f"channel {socket.getpeername()[1]}")
            self._timed("OBEX", lambda: client.connect(target, self._left(obex.STEP)))
            self._ok(f"largest packet: {client.room} bytes")
            yield client
        finally:
            client.close()

    def _messages(self, client):
        self._timed("folder telecom/msg", lambda: client.go("telecom", "msg", wait=self._left(obex.STEP)))
        folders = self._timed("folders", lambda: client.get("x-obex/folder-listing", wait=self._left(obex.STEP)).body, len)
        self._ok(f"folders: {folders.count(b'<folder ')}")
        found = self._list(client)
        numbers, longest = sum(bool(digits(r.get("sender_addressing", ""))) for r in found), max((len(r.get("subject", "")) for r in found), default=0)
        self._ok(f"messages: {len(found)}, unread: {self._count(found)}, with a number: {numbers}, longest beginning of a text: {longest} letters")
        some = next((r for r in found if (r.get("read") == "yes") != self._unread), None)
        if not some:
            return self._ok(f"no {'unread' if self._unread else 'read'} message there to try the text with")
        text = self._timed("one text", lambda: _get(client, some.get("handle", ""), self._left(TEXT_TIME)).body, len)
        name, number, content = read_message(text)
        self._ok(f"letters: {len(content)}, name: {_yes(name)}, number: {_yes(digits(number))}")
        if self._unread:
            now = self._count(self._list(client))
            self._ok(f"unread after that: {now}. Reading a text {'leaves' if now == self._count(found) else 'CHANGES'} the mark")
        return None

    def _list(self, client):
        return rows(self._timed("list", lambda: _list(client, self._left(obex.STEP)).body, len))

    @staticmethod
    def _count(found):
        return sum(r.get("read") == "no" for r in found)

    def _reports(self, client):
        reports = self._timed("own service", lambda: _Reports(self._radio, self._address, lambda body: None))
        try:
            self._timed("asking for reports", lambda: _want_reports(client, on=True, wait=self._left(obex.STEP)))
            start, end = time.monotonic(), time.monotonic() + self._left(REPORTED)
            while not reports.connected and time.monotonic() < end:
                time.sleep(0.01)
            if not reports.connected:
                raise obex.Broken("the iPhone has not connected to this PC")
            self._ok(f"the iPhone has connected to this PC: {(time.monotonic() - start) * 1000:.0f} ms")
            self._timed("no more reports", lambda: _want_reports(client, on=False, wait=self._left(obex.STEP)))
        finally:
            reports.close()


def _yes(thing):
    return "yes" if thing else "no"


def main(words, say=print, radio=rfcomm):
    """The exit code."""
    if "--check" not in words:
        say("python -m mirrorhand.messages --check [--unread]")
        return 2
    low = paired()
    found = [rfcomm.classic(address) for address in low]
    own = sum(rfcomm.number(a) != rfcomm.number(b) for a, b in zip(low, found, strict=True))
    say(f"paired iPhones: {len(low)}, with another address for Bluetooth Classic: {own}")
    chosen = store.load("settings.json")
    if isinstance(chosen, dict) and (chosen.get("messages") is True or chosen.get("contacts") is True):
        say("  note    messages or contacts are on in MirrorHand: if it is running, it holds the connection. Switch them off for this")
    works = bool(low)
    for n, address in enumerate(found, 1):
        say(f"iPhone {n}")
        works &= Check(address, say, radio, CHECK / len(low), unread="--unread" in words).run()
    say("Everything works." if works else "Something does not work, see above." if low else "Pair the iPhone with this PC first.")
    return 0 if works else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))
