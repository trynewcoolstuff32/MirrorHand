# SPDX-License-Identifier: FSL-1.1-MIT
"""No test uses the radio: Iphone takes the place of the Windows class behind which a real iPhone would be."""
import asyncio
import contextlib
import gc
import io
import json
import logging
import random
import struct
import subprocess
import sys
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import gatt_double  # first: it skips these tests if winrt is missing

# isort: split
from winrt.windows.devices.bluetooth import BluetoothConnectionStatus
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus, GattOpenStatus

from mirrorhand import gatt, notices, store
from mirrorhand.gatt import ANCS, Line
from mirrorhand.model import PhoneError
from mirrorhand.notices import CONTROL, DATA, HIDDEN, SOURCE, Notice, Notices
from tests import test_codes
from tests.gatt_double import ID, OK
from tests.test_share import locked

GONE = 0xA2
SMS, BANK = "com.apple.MobileSMS", "ch.example.bank"


class Iphone(gatt_double.Speaker, gatt_double.Phone):
    """An iPhone that speaks ANCS as Apple describes it, in pieces of a few bytes. Others of its services are in speakers."""

    NAMES = {SOURCE: "notifications", CONTROL: "", DATA: "answers"}

    def __init__(self, piece=20):
        gatt_double.Phone.__init__(self)
        gatt_double.Speaker.__init__(self, self)
        self.speakers[ANCS] = self
        self.piece = piece
        self.there = {}  # UID: flags, category and values by attribute
        self.apps = {SMS: "Nachrichten"}
        self.answer = self.command

    def subscribed(self, uuid):
        if uuid == SOURCE:
            for uid, (flags, category, _) in self.there.items():
                self.report(0, uid, flags | 4, category)

    def write(self, uuid, data):
        return self.answer(data)

    # What the iPhone does

    def report(self, event, uid, flags=0, category=4):
        self.send(SOURCE, struct.pack("<4BI", event, flags, category, 1, uid))

    def post(self, uid, title="Anna", text="Hoi", app=SMS, flags=0, category=4, event=0, date=b"20261222T143000", subtitle="", labels=("", "")):
        texts = dict(enumerate((app, title, subtitle, text))) | {6: labels[0], 7: labels[1]}
        self.there[uid] = flags, category, {a: t.encode() for a, t in texts.items()} | {5: date}
        self.report(event, uid, flags, category)

    def remove(self, uid):
        del self.there[uid]
        self.report(2, uid)

    def values(self, data):
        """The answer to a question, None if it is about something that is gone."""
        if data[0] == 0:
            uid, wanted = struct.unpack_from("<I", data, 1)[0], data[5:]
            if uid not in self.there:
                return None
            head, values = data[:5], self.there[uid][2]
        else:
            app, _, wanted = data[1:].partition(b"\0")
            if app.decode() not in self.apps:
                return None
            return data[:1] + app + b"\0" + struct.pack("<BH", 0, len(self.apps[app.decode()].encode())) + self.apps[app.decode()].encode()
        answer, at = head, 0
        while at < len(wanted):
            attribute = wanted[at]
            value = values[attribute]
            if attribute in (1, 2, 3):
                value = value[:struct.unpack_from("<H", wanted, at + 1)[0]]
                at += 2
            at += 1
            answer += struct.pack("<BH", attribute, len(value)) + value
        return answer

    def stream(self, answer):
        for i in range(0, len(answer), self.piece):
            self.send(DATA, answer[i:i + self.piece])

    def command(self, data):
        if data[0] == 2:
            return (OK,) if struct.unpack_from("<I", data, 1)[0] in self.there else (GattCommunicationStatus.PROTOCOL_ERROR, 0xA3)
        answer = self.values(data)
        if answer is None:
            return GattCommunicationStatus.PROTOCOL_ERROR, GONE
        self.stream(answer)  # before the PC knows that its question has arrived
        return (OK,)

    def questions(self):
        return [data for data in self.written if data[0] == 0]


class Base(gatt_double.Base):
    def make(self):
        return Iphone()


class Watching(Base):
    async def start(self):
        await self.start_anyway()
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)

    async def start_anyway(self):
        """Without waiting until it works."""
        store.save("settings.json", {"notices": True})
        self.got, self.current = [], ID
        self.notices = Notices(self.got.append)
        self.task = asyncio.create_task(Line(lambda: self.current, self.notices).watch())
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task
        self.assertNotIn("CALLED AN ABSENT IPHONE", self.phone.done)
        self.assertNotIn("Traceback", self.log.getvalue())

    async def notice(self, n=1):
        await self.until(lambda: len(self.got) >= n, f"only {len(self.got)} of {n} notices")
        return self.got[n - 1]


class Showing(Watching):
    async def test_a_new_notification_arrives_complete(self):
        await self.start()
        self.phone.post(7, "Zoë", "Chunsch hüt?\nIch warte 🙂", subtitle="Familie", category=4, flags=1 | 16, labels=("", "Löschen"))
        n = await self.notice()
        self.assertEqual((n.event, n.app, n.app_id, n.title, n.subtitle, n.text), ("new", "Nachrichten", SMS, "Zoë", "Familie", "Chunsch hüt?\nIch warte 🙂"))
        self.assertEqual((n.category, n.silent, n.positive, n.negative), ("social", True, "", "Löschen"))
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(n.time)), "2026-12-22 14:30:00")
        self.assertIsNone(self.notices.problem)

    async def test_asks_only_for_buttons_that_exist(self):
        """The iPhone need not answer a question about a button that is not there."""
        await self.start()
        self.phone.post(1, flags=8 | 16, labels=("Annehmen", "Ablehnen"), category=1)
        self.phone.post(2)
        both, none = await self.notice(1), await self.notice(2)
        self.assertEqual((both.category, both.positive, both.negative, none.positive, none.negative), ("incoming call", "Annehmen", "Ablehnen", "", ""))
        self.assertEqual([q[-3:] for q in self.phone.questions()], [b"\5\6\7", struct.pack("<H", 1000) + b"\5"])

    async def test_does_not_show_what_was_there_before(self):
        for uid in range(60):
            self.phone.there[uid] = (0, 4, {})
        await self.start()
        self.phone.post(100, "new one")
        self.assertEqual((await self.notice()).title, "new one")
        self.phone.report(1, 5, 4)  # an old one changes, once with the flag for old ones and once without it
        self.phone.report(1, 6, 0)
        self.phone.report(2, 7)
        await self.quiet()
        self.assertEqual((len(self.got), len(self.phone.questions())), (1, 1))

    async def test_is_ready_for_answers_before_the_first_notification_can_come(self):
        await self.start()
        self.assertEqual([d for d in self.phone.done if "NOTIFY" in d or "SHARED" in d], ["SHARED_READ_AND_WRITE", "NOTIFY answers", "NOTIFY notifications"])

    async def test_a_change_is_reported_once_and_with_the_same_id(self):
        await self.start()
        self.phone.post(1, text="one")
        first = await self.notice()
        self.phone.report(1, 1)  # changed, but not in a way that anyone could see
        await self.until(lambda: len(self.phone.questions()) == 2)
        await self.quiet()
        self.phone.post(1, text="two", event=1)
        second = await self.notice(2)
        await self.quiet()
        self.assertEqual((second.event, second.id, second.text, len(self.got)), ("changed", first.id, "two", 2))

    async def test_says_when_one_is_gone(self):
        await self.start()
        self.phone.post(1)
        first = await self.notice()
        self.phone.remove(1)
        self.assertEqual(await self.notice(2), Notice(first.id, "gone", category="social"))
        self.phone.report(2, 1)  # and again
        self.phone.report(2, 99)
        await self.quiet()
        self.assertEqual(len(self.got), 2)

    async def test_the_name_of_an_app_is_asked_for_only_once(self):
        await self.start()
        for uid in range(3):
            self.phone.post(uid)
        self.phone.post(3, app=BANK)
        self.phone.post(4, app=BANK)
        await self.notice(5)
        self.assertEqual([n.app for n in self.got], ["Nachrichten"] * 3 + ["bank"] * 2)
        self.assertEqual([q for q in self.phone.written if q[0] == 1], [b"\1" + app.encode() + b"\0\0" for app in (SMS, BANK)])

    async def test_a_long_text_is_cut_between_two_letters(self):
        await self.start()
        self.phone.post(1, "ü" * 300, "x" + "🙂" * 600)
        n = await self.notice()
        self.assertEqual((n.title, n.text), ("ü" * 100 + "…", "x" + "🙂" * 249 + "…"))

    async def test_pieces_of_any_size(self):
        for piece in (1, 7, 185, 5000):
            with self.subTest(piece):
                self.phone = Iphone(piece)
                self.addCleanup(self.phone.thread.shutdown)
                await self.start()
                self.phone.post(1, text="Grüezi " * 40)
                self.assertEqual((await self.notice()).text, ("Grüezi " * 40).strip())
                await self.stop()

    async def test_signs_that_disguise_a_text_are_removed(self):
        await self.start()
        self.phone.post(1, "Bank\u202egpj.exe\u200b", "a\x00b\x1b[31m\r\nc\td\u2067")
        n = await self.notice()
        self.assertEqual((n.title, n.text), ("Bankgpj.exe", "ab[31m\nc\td"))

    async def test_an_odd_date_counts_as_now(self):
        await self.start()
        for i, date in enumerate((b"", b"20261399T000000", b"\xff\xfe", b"00010101T000000"), 1):
            before = time.time()
            self.phone.post(i, date=date)
            self.assertTrue(before - 1 <= (await self.notice(i)).time <= time.time(), date)


class Calls(Watching):
    async def test_a_call_that_is_accepted(self):
        await self.start()
        self.phone.post(1, "Mum", "Incoming call", app="com.apple.mobilephone", flags=8 | 16, category=1, labels=("Answer", "Decline"))
        ringing = await self.notice()
        self.assertEqual(ringing.call(), {"id": ringing.id, "state": "ringing", "name": "Mum", "app": "mobilephone", "time": ringing.time,
                                          "accept": "Answer", "decline": "Decline"})
        self.assertEqual(self.notices.calls(), [ringing])
        await self.notices.act(ringing.id, True)
        self.phone.remove(1)  # at the same moment, an iPhone reports the call that goes on now
        self.phone.post(2, "Mum", "Call", app="com.apple.mobilephone", flags=8 | 16, category=12, labels=("Whatever", "End"))
        active = await self.notice(3)
        self.assertEqual((self.got[1].event, self.got[1].id, self.got[1].category), ("gone", ringing.id, "incoming call"))
        self.assertEqual({k: active.call()[k] for k in ("state", "accept", "decline")}, {"state": "active", "accept": "", "decline": "End"})
        self.assertEqual(self.notices.calls(), [active])

    async def test_one_that_was_there_before(self):
        """MirrorHand has started, or the iPhone has come into reach, while somebody is on the phone."""
        for uid, category in (1, 4), (2, 1), (3, 12):
            self.phone.there[uid] = 1, category, dict(enumerate(b"com.example.phone|Mum|||20261222T143000|||".split(b"|"))) | {5: b"20261222T143000"}
        await self.start()
        await self.notice(2)
        await self.quiet()
        self.assertEqual([(n.category, n.silent) for n in self.got], [("incoming call", False), ("active call", False)])

    async def test_a_flood_does_not_hold_it_up_and_does_not_push_it_out(self):
        await self.start()
        self.phone.answer = lambda data: (OK,)
        self.phone.post(1)
        await self.until(self.phone.questions)
        self.phone.post(2, "Mum", category=1)
        self.phone.post(3, "Dad", category=12)
        for uid in range(10, 3000):
            self.phone.report(0, uid)
        self.phone.thread.submit(lambda: None).result()
        await self.quiet()
        self.assertEqual(len(self.notices._session._todo), 50)
        self.phone.answer = self.phone.command
        await self.notice(2)
        self.assertEqual([n.title for n in self.got], ["Mum", "Dad"])
        asked = [struct.unpack_from("<I", question, 1)[0] for question in self.phone.questions()]
        self.assertLess(asked.index(2), 3, "it had to wait for the others")

    async def test_nothing_but_calls_stays_small_too(self):
        await self.start()
        self.phone.answer = lambda data: (OK,)
        for uid in range(3000):
            self.phone.report(0, uid, category=1)
        self.phone.thread.submit(lambda: None).result()
        await self.quiet()
        self.assertEqual(len(self.notices._session._todo), 50)

    async def test_a_long_one_is_not_forgotten(self):
        with mock.patch.object(notices, "REMEMBERED", 3):
            await self.start()
            self.phone.post(1, "Mum", category=12)
            for uid in range(2, 9):
                self.phone.post(uid)
            await self.notice(8)
            self.assertEqual([n.title for n in self.notices.calls()], ["Mum"])
            self.phone.remove(1)
            self.assertEqual((await self.notice(9)).event, "gone")

    async def test_it_ends_with_the_connection(self):
        await self.start()
        self.phone.post(1, "Mum", flags=16, category=1, labels=("", "Decline"))
        self.phone.post(2)
        ringing = await self.notice()
        await self.notice(2)
        self.phone.leave()
        self.assertEqual(await self.notice(3), Notice(ringing.id, "gone", category="incoming call"))
        await self.quiet()
        self.assertEqual((len(self.got), self.notices.calls()), (3, []))

    def test_everything_else_is_no_call(self):
        for category in "missed call", "social", "":
            self.assertIsNone(Notice("1-1", category=category).call())


class Buttons(Watching):
    async def test_presses_the_button_on_the_iphone(self):
        await self.start()
        self.phone.post(0x01020304, flags=8 | 16, labels=("Answer", "Decline"))
        id = (await self.notice()).id
        await self.notices.act(id, True)
        await self.notices.act(id, False)
        self.assertEqual(self.phone.written[-2:], [bytes([2, 4, 3, 2, 1, 0]), bytes([2, 4, 3, 2, 1, 1])])

    async def test_a_button_pressed_during_a_question_is_not_lost(self):
        await self.start()
        self.phone.post(1, flags=8, labels=("Answer", ""))
        id = (await self.notice()).id
        for uid in range(2, 6):
            self.phone.post(uid)
        await self.until(lambda: len(self.phone.questions()) > 1)
        await asyncio.gather(*(self.notices.act(id, True) for _ in range(5)))
        await self.notice(5)
        self.assertEqual(len([c for c in self.phone.written if c[0] == 2]), 5)

    async def test_a_button_that_nobody_has_seen_is_not_pressed(self):
        await self.start()
        self.phone.post(1, flags=16, labels=("", "Clear"))
        id = (await self.notice()).id
        await self.assert_gone(id)
        self.assertFalse([c for c in self.phone.written if c[0] == 2])
        await self.notices.act(id, False)

    async def assert_gone(self, id):
        with self.assertRaises(PhoneError) as raised:
            await self.notices.act(id, True)
        self.assertEqual(raised.exception.code, "NOTICE_GONE")

    async def test_nothing_to_press(self):
        await self.start()
        self.phone.post(1, flags=8, labels=("Answer", ""))
        id = (await self.notice()).id
        for wrong in ("", "1", id + "0", id[:-1] + "2"):
            await self.assert_gone(wrong)
        del self.phone.there[1]  # the iPhone knows it already, the PC not yet
        await self.assert_gone(id)
        self.phone.report(2, 1)
        await self.notice(2)
        written = len(self.phone.written)
        await self.assert_gone(id)
        self.assertEqual(len(self.phone.written), written)

    async def test_an_old_button_never_presses_a_new_notification(self):
        """After a new connection, the iPhone gives the same numbers to others."""
        await self.start()
        self.phone.post(1, "old")
        old = (await self.notice()).id
        self.phone.leave()
        self.current = None
        await self.until(self.phone.is_free)
        await self.assert_gone(old)
        self.phone.there.clear()
        self.phone.done.clear()
        self.phone.come_back()
        self.current = ID
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)
        self.phone.post(1, "new")
        self.assertEqual((await self.notice(2)).title, "new")
        await self.assert_gone(old)
        self.assertFalse([c for c in self.phone.written if c[0] == 2])

    async def test_a_connection_that_breaks_meanwhile_is_named(self):
        await self.start()
        self.phone.post(1, flags=8, labels=("Answer", ""))
        id = (await self.notice()).id
        self.phone.answer = lambda data: (GattCommunicationStatus.UNREACHABLE,)
        with self.assertRaises(PhoneError) as raised:
            await self.notices.act(id, True)
        self.assertEqual(str(raised.exception), "NO_NOTICES it takes no commands: UNREACHABLE")


class Trouble(Watching):
    async def test_removed_while_it_waits_or_is_being_asked_for(self):
        await self.start()
        usual, held = self.phone.command, []

        def slow(data):
            held.append(data)
            return (OK,)
        self.phone.answer = slow
        self.phone.post(1, "removed during the answer")
        self.phone.post(2, "removed in the queue")
        self.phone.post(3, "stays")
        await self.until(lambda: held)
        self.phone.remove(2)
        answer = self.phone.values(held[0])
        self.phone.remove(1)
        self.phone.answer = usual
        self.phone.stream(answer)
        self.assertEqual((await self.notice()).title, "stays")
        await self.quiet()
        self.assertEqual((len(self.got), len(self.phone.questions())), (1, 2))

    async def test_changed_while_it_is_being_asked_for(self):
        await self.start()
        usual = self.phone.command

        def changes(data):
            if data[0] == 0:
                self.phone.answer = usual
                answer = self.phone.values(data)
                self.phone.post(1, text="after", event=1)
                self.phone.post(2, text="the next one")
                self.phone.stream(answer)
                return (OK,)
            return usual(data)
        self.phone.answer = changes
        self.phone.post(1, text="before")
        await self.notice(3)
        self.assertEqual([(n.event, n.text) for n in self.got], [("new", "before"), ("changed", "after"), ("new", "the next one")])

    @mock.patch.object(notices, "ANSWER_TIME", 0.3)
    async def test_one_that_is_gone_or_never_answered_does_not_hold_up_the_next(self):
        await self.start()
        usual = self.phone.command
        self.phone.answer = lambda data: (OK,) if data[:5] == struct.pack("<BI", 0, 1) else usual(data)
        self.phone.post(1, "never answered")
        self.phone.report(0, 2)  # unknown to the iPhone: error 0xA2
        self.phone.post(3, "fine")
        self.assertEqual((await self.notice()).title, "fine")

    @mock.patch.object(notices, "ANSWER_TIME", 0.3)
    async def test_a_late_answer_is_not_taken_for_the_next_one(self):
        await self.start()
        usual, late = self.phone.command, []

        def answer(data):
            if data[:5] == struct.pack("<BI", 0, 1):
                late.append(self.phone.values(data))
                return (OK,)
            if late:
                self.phone.stream(late.pop())
            return usual(data)
        self.phone.answer = answer
        self.phone.post(1, "late")
        self.phone.post(2, "right")
        self.assertEqual((await self.notice()).title, "right")
        self.assertEqual(len(self.got), 1)

    @mock.patch.object(notices, "ANSWER_TIME", 0.3)
    async def test_lengths_that_lie_and_attributes_nobody_asked_for(self):
        await self.start()
        usual = self.phone.command
        head = struct.pack("<BI", 0, 1)
        lies = [head + struct.pack("<BH", 0, 0xFFFF) + b"x" * 300, head + struct.pack("<BH", 9, 1) + b"x", head + struct.pack("<BH", 0, 3),
                head, b"", b"\xff" * 50, head + b"".join(struct.pack("<BHs", a, 1, b"x") for a in (0, 2, 1, 3, 5))]
        for i, lie in enumerate(lies, 1):
            def answer(data, lie=lie, i=i):
                if data[:5] == struct.pack("<BI", 0, i):
                    self.phone.send(DATA, lie.replace(head, data[:5]))
                    return (OK,)
                return usual(data)
            self.phone.answer = answer
            self.phone.post(i, "lie")
            self.phone.answer = answer
            self.phone.post(100 + i, "after it")
            with self.subTest(i):
                await self.until(lambda i=i: any(n.id.endswith(f"-{100 + i}") for n in self.got))
        self.assertEqual([n.title for n in self.got if "after" not in n.title], [])

    async def test_what_follows_a_complete_answer_does_not_count(self):
        await self.start()
        usual = self.phone.stream
        self.phone.stream = lambda answer: usual(answer + b"and more" * 20)
        self.phone.post(1, "one")
        self.phone.post(2, "two")
        await self.notice(2)
        self.assertEqual([n.title for n in self.got], ["one", "two"])

    async def test_nonsense_on_every_channel(self):
        """Whatever a phone sends, the program goes on and shows the next notification."""
        await self.start()
        dice = random.Random(5)
        self.phone.answer = lambda data: (self.phone.stream(dice.randbytes(dice.randrange(80))), (OK,))[1] if dice.random() < 0.9 else self.phone.command(data)
        with mock.patch.object(notices, "ANSWER_TIME", 0.002):  # until the last answer that never comes is given up
            for _ in range(300):
                self.phone.send(dice.choice((SOURCE, DATA)), dice.randbytes(dice.randrange(12)))
                self.phone.send(SOURCE, bytes([dice.randrange(4), 0, dice.randrange(256), 1]) + struct.pack("<I", dice.randrange(5)))
            await self.quiet()
        self.phone.answer = self.phone.command
        self.phone.post(1000, "fine", category=200)
        await self.until(lambda: any(n.title == "fine" and n.category == "other" for n in self.got))

    @mock.patch.object(notices, "ANSWER_TIME", 0.3)
    async def test_a_flood_stays_small_and_the_newest_wins(self):
        await self.start()
        self.phone.answer = lambda data: (OK,)
        for uid in range(3000):
            self.phone.report(0, uid)
        self.phone.thread.submit(lambda: None).result()
        await self.quiet()
        self.assertEqual(len(self.notices._session._todo), 50)
        self.phone.answer = self.phone.command
        for uid in range(2950, 3000):
            self.phone.there[uid] = 0, 4, {a: b"" for a in range(8)}
        self.phone.post(3000, "last")
        await self.until(lambda: any(n.title == "last" for n in self.got))

    async def test_an_error_in_the_receiver_does_not_end_it_and_is_logged_without_the_text(self):
        await self.start()
        self.notices._on_notice = mock.Mock(side_effect=[ValueError("cannot show: secret text"), None])
        self.phone.post(1, "secret text")
        self.phone.post(2, "secret text")
        await self.until(lambda: self.notices._on_notice.call_count == 2)
        self.assertIn("notifications: the listener failed with ValueError", self.log.getvalue())
        self.assertNotIn("secret", self.log.getvalue())

    async def test_no_text_in_the_log_and_nothing_on_the_disk(self):
        with self.assertLogs(level="DEBUG") as log:
            logging.getLogger().debug("start")
            await self.start()
            self.phone.post(1, "secret title", "secret text", app=BANK)
            n = await self.notice()
            self.phone.leave()
            await self.until(self.phone.is_free)
        self.assertNotRegex(f"{log.output} {n} {n!r}", "secret|bank")
        self.assertEqual({p.name for p in self.home.iterdir()}, {"settings.json", "notice_apps.json"})
        self.assertEqual(store.load("notice_apps.json"), {BANK: {"name": "bank", "on": True}})  # which app, and nothing of what it said


class Apps(Watching):
    """Which apps the person wants to hear of."""

    FILE = "notice_apps.json"

    async def test_an_app_is_known_from_its_first_notification_on(self):
        await self.start()
        self.assertEqual(await self.notices.apps(), [])
        self.phone.post(1)
        self.phone.post(2, app=BANK)
        self.phone.post(3)
        await self.notice(3)
        self.assertEqual(await self.notices.apps(), [{"id": SMS, "name": "Nachrichten", "on": True}, {"id": BANK, "name": "bank", "on": True}])

    async def test_says_how_many_came_silently(self):
        """While a Focus is on at the iPhone, the window shows none of them, and the person wants to know why."""
        await self.start()
        for uid, flags, silent in (1, 1, 1), (2, 1, 2), (3, 0, 0), (4, 1, 1):
            self.phone.post(uid, flags=flags)
            await self.notice(uid)
            self.assertEqual(self.notices.silent, silent)
        self.phone.post(4, title="Anna!", event=1, flags=1)
        await self.notice(5)
        self.assertEqual(self.notices.silent, 1)  # the same one, changed

    async def test_a_code_for_the_person(self):
        await self.start()
        for uid, title, text, code in (1, "Shop", "Dein Code lautet 482 913.", "482913"), (2, "Login-Code", "4821", "4821"), (3, "Anna", "Um 1830?", ""):
            self.phone.post(uid, title=title, text=text)
            notice = await self.notice(uid)
            self.assertEqual((notice.code, notice.text), (code, text))
            self.assertNotIn(code or "Anna", repr(notice))
            self.assertEqual(notice.for_ai().code, "")
        self.assertNotIn("4821", self.log.getvalue())

    async def test_one_that_is_switched_off_stays_silent_until_it_is_switched_on_again(self):
        await self.start()
        self.phone.post(1, app=BANK)
        await self.notice()
        self.assertEqual(await self.notices.switch(BANK, False), [{"id": BANK, "name": "bank", "on": False}])
        self.assertEqual(self.got[1:], [Notice(self.got[0].id, "gone", category="social")])
        self.phone.post(2, app=BANK)
        self.phone.post(3)
        self.assertEqual((await self.notice(3)).app_id, SMS)
        self.phone.remove(2)  # nobody has heard of it, so nobody hears that it is gone
        await self.notices.switch(BANK, True)
        self.phone.post(4, app=BANK)
        self.assertEqual((await self.notice(4)).app_id, BANK)

    async def test_nothing_of_a_silent_app_can_be_pressed(self):
        await self.start()
        self.phone.post(1, app=BANK)
        prefix = (await self.notice()).id.partition("-")[0]
        await self.notices.switch(BANK, False)
        self.phone.post(2, app=BANK, flags=16, labels=("", "Clear"))
        await self.quiet()
        with self.assertRaisesRegex(PhoneError, "NOTICE_GONE"):
            await self.notices.act(f"{prefix}-2", False)

    async def test_what_is_there_goes_when_its_app_is_switched_off(self):
        """Otherwise a button would stay in the window, of an app the person does not want to hear of."""
        await self.start()
        self.phone.post(1, app=BANK, flags=16, labels=("", "Clear"))
        self.phone.post(2, "Mum", app=BANK, flags=16, category=1, labels=("", "Decline"))
        self.phone.post(3, flags=16, labels=("", "Clear"))
        await self.notice(3)
        await self.notices.switch(BANK, False)
        there = {n.app_id: n for n in self.got}[SMS]
        silent = [n for n in self.got[:3] if n is not there]
        self.assertEqual(self.got[3:], [Notice(n.id, "gone", category=n.category) for n in silent])
        self.assertEqual(self.notices.calls(), [])
        for n in silent:
            with self.assertRaisesRegex(PhoneError, "NOTICE_GONE"):
                await self.notices.act(n.id, False)
        await self.notices.act(there.id, False)
        self.assertEqual([c[1] for c in self.phone.written if c[0] == 2], [3])
        self.phone.remove(1)
        self.phone.remove(3)
        await self.notice(6)
        await self.quiet()
        self.assertEqual(len(self.got), 6, "said twice that it is gone")

    async def test_the_choice_stays_when_mirrorhand_starts_again(self):
        store.save(self.FILE, {BANK: {"name": "Bank", "on": False}, SMS: {"name": "Messages", "on": True}})
        await self.start()
        self.phone.post(1, app=BANK)
        self.phone.post(2)
        self.assertEqual((await self.notice()).app_id, SMS)
        self.assertEqual(await self.notices.apps(), [{"id": BANK, "name": "bank", "on": False}, {"id": SMS, "name": "Nachrichten", "on": True}])
        await self.until(lambda: store.load(self.FILE)[SMS]["name"] == "Nachrichten", "the iPhone speaks another language now")

    async def test_an_app_that_nobody_knows_cannot_be_switched(self):
        await self.start()
        with self.assertRaisesRegex(PhoneError, "BAD_REQUEST"):
            await self.notices.switch("com.example.none", False)
        self.assertFalse((self.home / self.FILE).exists())

    async def test_a_damaged_file_counts_as_far_as_it_makes_sense(self):
        for content, left in (("no JSON", []), ("[1]", []), (json.dumps({SMS: 1, "no/id": {}, BANK: {"name": 2, "on": False}}), [BANK])):
            (self.home / self.FILE).write_text(content, "utf-8")
            self.assertEqual([app["id"] for app in await Notices(print).apps()], left)

    async def test_a_busy_file_is_not_taken_for_an_empty_one(self):
        """Otherwise the next app would replace everything the person has chosen."""
        store.save(self.FILE, {BANK: {"name": "bank", "on": False}})
        with mock.patch.object(store, "PATIENCE", 0.0), locked(self.home / self.FILE):
            notices_ = Notices(print)
            with self.assertRaisesRegex(PhoneError, "SETTINGS_BUSY"):
                await notices_.apps()
            await self.start_anyway()
            await self.until(lambda: self.notices.problem, "nobody said why nothing comes")
            self.assertIn("SETTINGS_BUSY", str(self.notices.problem))
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)
        self.phone.post(1, app=BANK)
        self.phone.post(2)
        self.assertEqual((await self.notice()).app_id, SMS)

    async def test_a_disk_that_takes_nothing(self):
        """The notification comes all the same. The person hears that their choice could not be kept."""
        await self.start()
        self.phone.post(1)
        await self.notice()
        with mock.patch.object(store, "save", side_effect=OSError(28, "secret name")):
            self.phone.post(2, app=BANK)
            self.assertEqual((await self.notice(2)).app_id, BANK)
            with self.assertRaisesRegex(PhoneError, "SETTINGS_BUSY"):
                await self.notices.switch(SMS, False)
        self.assertIn("notice_apps.json", self.log.getvalue())
        self.assertNotIn("secret", self.log.getvalue())
        self.assertEqual([(app["id"], app["on"]) for app in await self.notices.apps()], [(SMS, True)], "as the file says")

    async def test_a_phone_gone_mad_fills_neither_the_memory_nor_the_disk(self):
        with mock.patch.object(notices, "MOST_APPS", 3):
            store.save(self.FILE, {BANK: {"name": "bank", "on": False}})
            await self.start()
            for uid, app in enumerate(("a.b", "c.d", "e.f", "x" * 300, "no app/", "", "g.h"), 1):
                self.phone.apps[app] = "A name " * 100
                self.phone.post(uid, app=app)
            await self.notice(7)
            apps = await self.notices.apps()
        self.assertEqual([app["id"] for app in apps], [BANK, "e.f", "g.h"], "what the person has switched off is never forgotten")
        self.assertLessEqual(max(len(app["name"]) for app in apps), 100)


class Connection(Watching):
    async def test_is_off_until_someone_switches_it_on(self):
        for settings in (None, {}, {"notices": False}, {"notices": "yes"}, {"notices": 1}, ["notices"]):
            with self.subTest(settings):
                if settings is not None:
                    store.save("settings.json", settings)
                task = asyncio.create_task(Line(lambda: ID, Notices(self.fail)).watch())
                await self.quiet()
                self.assertFalse(task.done())
                task.cancel()
                self.assertEqual(self.asked_for, [])

    async def test_switching_off_unsubscribes_and_closes_everything(self):
        await self.start()
        store.save("settings.json", {"notices": False})
        await self.until(self.phone.is_free)
        self.assertEqual([d for d in self.phone.done if d.startswith("NONE")], ["NONE answers", "NONE notifications"])
        self.phone.done.clear()
        store.save("settings.json", {"notices": True})
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)

    async def test_cancelling_closes_everything_too(self):
        await self.start()
        await self.stop()
        self.assertTrue(self.phone.is_free())
        self.assertIn("NONE notifications", self.phone.done)

    async def test_comes_back_after_a_disconnection_and_says_nothing_to_the_absent_iphone(self):
        await self.start()
        self.phone.post(1, "before")
        await self.notice()
        self.phone.leave()
        await self.until(self.phone.is_free)
        self.assertNotIn("NONE notifications", self.phone.done)
        await self.until(lambda: self.notices.problem)
        self.assertEqual(str(self.notices.problem), "NO_NOTICES the iPhone is not connected over Bluetooth")
        self.phone.done.clear()
        self.phone.come_back()
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)
        self.phone.post(2, "after")
        self.assertEqual((await self.notice(2)).title, "after")
        self.assertIsNone(self.notices.problem)

    async def test_a_disconnection_counts_even_if_the_iphone_is_back_before_anyone_looks(self):
        """After a sleep of the PC, both may arrive together. The iPhone has started to number again."""
        await self.start()
        self.phone.post(1, "before")
        first = await self.notice()
        self.phone.happens("connection_status")
        await self.until(lambda: self.phone.done.count("NOTIFY notifications") == 2)
        self.phone.remove(1)
        self.phone.post(1, "after")
        second = await self.notice(2)
        self.assertEqual((second.event, second.title, second.id == first.id), ("new", "after", False))

    async def test_never_calls_an_iphone_that_leaves_while_everything_is_being_opened(self):
        for step in range(1, 6):  # services, parts, two subscriptions, the first question
            with self.subTest(step):
                self.phone = Iphone()
                self.addCleanup(self.phone.thread.shutdown)
                self.phone.there[1] = (0, 4, {})
                usual, count = self.phone.radio, []

                async def radio(usual=usual, count=count, step=step, phone=self.phone):
                    await usual()
                    count.append(1)
                    if len(count) == step:
                        phone.connection_status = BluetoothConnectionStatus.DISCONNECTED  # Windows says so only later
                self.phone.radio = radio
                store.save("settings.json", {"notices": True})
                task = asyncio.create_task(Line(lambda: ID, bridge := Notices(self.fail)).watch())
                if step == 5:
                    await self.until(lambda: "NOTIFY notifications" in self.phone.done)
                    self.phone.post(2)
                    self.phone.post(3)
                await self.until(lambda count=count, step=step: len(count) == step)
                await self.quiet()
                self.phone.happens("connection_status")
                await self.until(lambda bridge=bridge: bridge.problem and self.phone.is_free())
                task.cancel()
                await asyncio.wait({task})
                self.assertNotIn("CALLED AN ABSENT IPHONE", self.phone.done)
                self.assertEqual(len(count), step)

    @mock.patch.object(gatt, "PAUSES", (0, 60, 0.05))
    async def test_starts_again_when_the_iphone_changes_its_services(self):
        """For example after a change of the permission in the settings of the iPhone. After a session that lasted, there is no pause."""
        with self.assertLogs("mirrorhand.gatt", "INFO") as log:
            await self.start()
            await self.quiet()
            self.phone.happens("gatt_services")
            self.phone.happens("gatt_services")
            await self.until(lambda: self.phone.done.count("NOTIFY notifications") == 2)
        self.assertEqual([r.getMessage() for r in log.records], ["Bluetooth services: the services of the iPhone have changed"])

    async def test_an_echo_of_its_own_opening_does_not_make_it_start_again_for_ever(self):
        usual = self.phone.get_gatt_services_for_uuid_async

        async def echo(uuid, mode):
            self.phone.happens("gatt_services")
            return await usual(uuid, mode)
        self.phone.get_gatt_services_for_uuid_async = echo
        # On a busy PC a session of this test may last as long as a real one: only 60 s count as that here.
        with mock.patch.object(gatt, "SETTLE", 60), mock.patch.object(gatt, "PAUSES", (0.0, 0.02, 0.02, 60.0)):
            await self.start_anyway()
            await self.until(lambda: len(self.asked_for) == 3 and self.phone.done[-1:] == ["NOTIFY notifications"])
            await self.quiet()
            await self.quiet()
        self.assertEqual(len(self.asked_for), 3)
        self.phone.post(1, "fine")
        self.assertEqual((await self.notice()).title, "fine")

    async def test_another_iphone_comes_into_use(self):
        await self.start()
        first, self.phone = self.phone, Iphone()
        self.addCleanup(first.thread.shutdown)
        self.current = ID.replace("56", "57")
        await self.until(lambda: "NOTIFY notifications" in self.phone.done)
        self.assertTrue(first.is_free())
        self.assertEqual(self.asked_for, [ID, self.current])
        self.phone.post(1, "from the second")
        self.assertEqual((await self.notice()).title, "from the second")

    async def test_without_an_iphone_nothing_happens(self):
        await self.start()
        self.current = None
        await self.until(self.phone.is_free)
        asked = len(self.asked_for)
        await self.quiet()
        self.assertEqual((len(self.asked_for), self.notices.problem), (asked, None))

    async def test_names_what_is_missing_and_tries_again(self):
        error, away = GattCommunicationStatus.PROTOCOL_ERROR, GattCommunicationStatus.UNREACHABLE
        for change, expected in (
                ({"fails": {"services": (away,)}}, "no answer to the question for its notifications: UNREACHABLE"),
                ({"offers": False}, "does not offer its notifications to this PC; on the iPhone, open Settings > Bluetooth"),
                ({"access": GattOpenStatus.SHARING_VIOLATION}, "SHARING_VIOLATION); another one may use them, such as Phone Link"),
                ({"fails": {"parts": (away,)}}, "does not list the parts of ANCS: UNREACHABLE"),
                ({"missing": {CONTROL}}, "only 2 of the 3 parts of ANCS are there"),
                ({"fails": {"answers": (error, 0x05)}}, "does not let this PC subscribe to answers: PROTOCOL_ERROR 0x05; on the iPhone, open"),
                ({"fails": {"notifications": (error, 0x08)}}, "does not let this PC subscribe to notifications: PROTOCOL_ERROR 0x08; on the iPhone, open"),
                ({"fails": {"notifications": (error, 0x0E)}}, "does not let this PC subscribe to notifications: PROTOCOL_ERROR 0x0E")):
            with self.subTest(expected):
                self.phone = Iphone()
                self.addCleanup(self.phone.thread.shutdown)
                vars(self.phone).update(change)
                store.save("settings.json", {"notices": True})
                task = asyncio.create_task(Line(lambda: ID, bridge := Notices(self.fail)).watch())
                await self.until(lambda bridge=bridge: bridge.problem)
                self.assertEqual(bridge.problem.code, "NO_NOTICES")
                self.assertIn(expected, bridge.problem.detail)
                self.assertEqual(bridge.problem.detail.endswith("0x0E"), "0x0E" in expected)
                await self.until(self.phone.is_free)
                vars(self.phone).update(fails={}, offers=True, access=GattOpenStatus.ALREADY_OPENED, missing=set())
                await self.until(lambda bridge=bridge: bridge.problem is None)
                task.cancel()
                await asyncio.wait({task})

    async def test_a_problem_that_lasts_is_logged_once(self):
        self.phone.offers = False
        store.save("settings.json", {"notices": True})
        task = asyncio.create_task(Line(lambda: ID, bridge := Notices(self.fail)).watch())
        await self.until(lambda: len(self.asked_for) >= 4)
        self.assertEqual(self.log.getvalue().count("NO_NOTICES"), 1)
        self.assertIn("Share System Notifications", str(bridge.problem))
        task.cancel()
        await asyncio.wait({task})

    async def test_errors_of_windows_and_unknown_iphones(self):
        store.save("settings.json", {"notices": True})
        closed = OSError(22, "Das Objekt wurde geschlossen.", None, -2147483629)
        for found, expected in ((mock.AsyncMock(side_effect=closed), "Windows reports 0x80000013 Das Objekt wurde geschlossen."),
                                (lambda id: asyncio.sleep(9), "no answer in time"),
                                (mock.AsyncMock(return_value=None), "the iPhone is not connected over Bluetooth")):
            with self.subTest(expected), mock.patch.object(gatt, "BluetoothLEDevice", SimpleNamespace(from_id_async=found)), \
                    mock.patch.object(gatt, "OPEN_TIME", 0.05):
                task = asyncio.create_task(Line(lambda: ID, bridge := Notices(self.fail)).watch())
                await self.until(lambda bridge=bridge: bridge.problem)
                self.assertEqual(str(bridge.problem), f"NO_NOTICES {expected}")
                task.cancel()
                await asyncio.wait({task})

    async def test_a_refusal_in_the_middle_ends_the_session_and_says_why(self):
        for answer, expected in (((GattCommunicationStatus.UNREACHABLE,), "it takes no commands: UNREACHABLE"),
                                 ((GattCommunicationStatus.PROTOCOL_ERROR, 0x08), "it takes no commands: PROTOCOL_ERROR 0x08; on the iPhone, open Settings")):
            with self.subTest(expected):
                self.phone.done.clear()
                await self.start()
                self.phone.answer = lambda data, answer=answer: answer
                self.phone.done.clear()
                self.phone.post(1)
                await self.until(lambda: "NOTIFY notifications" in self.phone.done)
                self.assertIn(expected, self.log.getvalue())
                await self.stop()

    async def test_an_error_of_windows_in_the_middle_ends_the_session_but_not_the_program(self):
        await self.start()
        usual = self.phone.command

        def fails_once(data):
            self.phone.answer = usual
            raise OSError(22, "Das Objekt wurde geschlossen.", None, -2147483629)
        self.phone.answer = fails_once
        self.phone.post(1)
        await self.until(lambda: self.phone.done.count("NOTIFY notifications") == 2 or self.task.done())
        self.assertFalse(self.task.done())
        self.assertIn("NO_NOTICES Windows reports 0x80000013 Das Objekt wurde geschlossen.", self.log.getvalue())
        self.phone.post(2, "fine")
        self.assertEqual((await self.notice()).title, "fine")

    async def test_disconnected_in_the_middle_of_a_question(self):
        """The connection and the question end at the same time. That is not worth an error in the log."""
        await self.start()

        def answer(data):
            self.phone.leave()
            self.phone.thread.submit(lambda: None).result()  # now the event loop knows it
            return (GattCommunicationStatus.UNREACHABLE,)
        self.phone.answer = answer
        self.phone.post(1)
        await self.until(self.phone.is_free)
        self.current = None
        await self.quiet()
        gc.collect()
        self.assertNotIn("never retrieved", self.log.getvalue())

    async def test_closes_the_iphone_only_after_the_question_has_ended(self):
        await self.start()
        usual = self.phone.radio

        async def radio():
            await usual()
            try:
                self.phone.done.append("asking")
                await asyncio.sleep(10)
            finally:
                await asyncio.sleep(0.02)  # Windows takes a moment to cancel
                self.phone.done.append("no longer asking")
        self.phone.radio = radio
        self.phone.post(1)
        await self.until(lambda: "asking" in self.phone.done)
        self.phone.leave()
        await self.until(self.phone.is_free)
        self.assertEqual(self.phone.done[-3:], ["asking", "no longer asking", "closed"])

    async def test_never_gives_up_an_iphone_that_refuses(self):
        self.phone.offers = False
        store.save("settings.json", {"notices": True})
        task = asyncio.create_task(Line(lambda: ID, Notices(self.fail)).watch())
        await self.until(lambda: len(self.asked_for) > 2 * len(gatt.PAUSES) or task.done())
        self.assertFalse(task.done())
        task.cancel()
        await asyncio.wait({task})

    async def test_an_iphone_that_refuses_gets_a_rest_but_not_after_switching_on_again(self):
        self.phone.offers, self.current = False, ID
        store.save("settings.json", {"notices": True})
        with mock.patch.object(gatt, "PAUSES", (0, 30)):
            task = asyncio.create_task(Line(lambda: self.current, bridge := Notices(self.fail)).watch())
            await self.until(lambda: bridge.problem)
            await self.quiet()
            self.assertEqual(len(self.asked_for), 1)
            self.current = None
            await self.until(lambda: bridge.problem is None)
            self.current = ID
            await self.until(lambda: len(self.asked_for) == 2)
            task.cancel()
            await asyncio.wait({task})

    async def test_closing_does_not_wait_for_a_stubborn_windows(self):
        self.phone.close = mock.Mock(side_effect=OSError("closed already"))
        await self.start()
        start = time.monotonic()
        self.phone.parts[DATA].write_client_characteristic_configuration_descriptor_with_result_async = lambda value: asyncio.sleep(60)
        await self.stop()
        self.assertLess(time.monotonic() - start, 1)
        self.phone.close.assert_called_once()
        self.assertIn("NONE notifications", self.phone.done)

    async def test_windows_calls_once_more_after_the_end(self):
        """A handler can already be on its way when it is removed."""
        await self.start()
        handler = next(iter(self.phone.parts[SOURCE].handlers.values()))
        with mock.patch.object(self.notices._session._channel._radio, "_loop") as loop:
            loop.call_soon_threadsafe.side_effect = RuntimeError("Event loop is closed")
            handler(None, SimpleNamespace(characteristic_value=b"12345678"))
            loop.call_soon_threadsafe.assert_called_once()


class ForAi(unittest.TestCase):
    CODES = """Your Uber code is 4821. Never share this code.
        482913 is your Facebook confirmation code
        G-482913 is your Google verification code.
        G-482913
        PIN 1234 für Karte 4567
        Ihr Einmalpin lautet 1234
        Ihr Einmalpasswort (OTP) für die Zahlung von CHF 1250.00 lautet 839201.
        Ihre mTAN für die Überweisung von 1.250,00 EUR auf das Konto 1234 lautet: 839201
        Login: 839 201
        Dein WhatsApp-Code: 839-201
        Code de sécurité : 48 29 13
        Vérifiez votre compte avec 4829
        Il tuo codice è 4829.
        Tu código de verificación es 4829.
        Steam Guard code: R4K9T
        Twój kod to 4829
        Kontrollkod 48291
        Код: 4829
        您的验证码是482913,5分钟内有效
        あなたのコードは4829です
        @apple.com #482913
        4821
        4 8 2 1
        48 29 13
        Use 482913 to continue
        482913 gir deg tilgang
        Tapez 48 29 13 pour continuer
        Dein neues Passwort lautet Sommerregen
        WLAN-Kennwort: blaue Katze tanzt
        Tippe hier, um dich anzumelden: https://example.com/x
        Here is your magic link: https://example.com/a/8f3kd92mfl20dkfm39dkq
        Log in with 48 29
        Verifizieren Sie sich mit 4829"""
    HARMLESS = """Kommst du heute um 18.30 Uhr?
        18:30
        24.12.2026
        Treffen am 24.12.2026 um 14:30
        Rechnung über CHF 1'250'000.00
        Zahlung CHF 125000.00 an Example AG
        Ruf mich an: +41 44 000 18 00
        Ruf mich an: 044 000 18 00
        Ruf mich an: 0440001800
        Paket 99.60.123456.12345678 wird heute zugestellt
        Tanja kommt um 1830
        Kannst du mir einmal helfen?
        Bitte bis am 24.12. anmelden
        New sign-in from Windows
        Der Kodiakbär und die Kodak
        You have 3 new messages
        The meeting moved to room 2041
        Kurs 1.234567
        https://www.example.com/news/schweiz
        Danke!"""

    def test_never_gets_a_text_with_a_code_a_password_or_a_sign_in_link(self):
        for text in map(str.strip, self.CODES.splitlines()):
            for place in ("title", "subtitle", "text"):
                with self.subTest(text, place=place):
                    n = Notice("1-1", app="Shop", code="4821", **{"title": "Shop", "subtitle": "b", "text": "c"} | {place: text})
                    ai = n.for_ai()
                    self.assertEqual((ai.app, ai.title, ai.subtitle, ai.text, ai.code), ("Shop", "", "", HIDDEN, ""))
                    self.assertEqual(replace(n, code="").for_ai(), ai, "it does not need the code for that")
                    self.assertEqual(getattr(n, place), text, "the person still sees it")

    # "Your code is", and the word for password
    LANGUAGES = """English: Your code is, password; German: Dein Code lautet, Passwort; French: Votre code est, mot de passe; Italian: Il tuo codice, password
        Spanish: Tu código es, contraseña; Portuguese: Seu código, senha; Catalan: El teu codi, contrasenya; Romanian: Codul tău este, parola
        Dutch: Je code is, wachtwoord; Danish: Din kode er, adgangskode; Norwegian: Koden din er, passord; Swedish: Din kod är, lösenord
        Icelandic: Kóðinn þinn er, lykilorð; Finnish: Koodisi on, salasana; Estonian: Teie kood on, parool; Latvian: Jūsu kods ir, parole
        Lithuanian: Jūsų kodas, slaptažodis; Polish: Twój kod to, hasło; Czech: Váš kód je, heslo; Slovak: Tvoj kód je, heslo
        Slovenian: Vaša koda je, geslo; Croatian: Vaš kod je, lozinka; Hungarian: Az Ön kódja, jelszó; Albanian: Kodi juaj, fjalëkalimi
        Turkish: Doğrulama kodunuz, şifre; Greek: Ο κωδικός σας, κωδικός πρόσβασης; Russian: Ваш код, пароль; Ukrainian: Ваш код, пароль
        Bulgarian: Вашият код, парола; Serbian: Ваш код је, лозинка; Macedonian: Вашиот код, лозинка; Japanese: 認証コード, パスワード
        Korean: 인증번호, 비밀번호; Simplified Chinese: 您的验证码, 密码; Traditional Chinese: 您的驗證碼, 密碼; Hindi: आपका कोड, पासवर्ड
        Thai: รหัสของคุณ, รหัสผ่าน; Vietnamese: mã xác minh, mật khẩu; Indonesian: Kode Anda, kata sandi; Malay: Kod anda, kata laluan
        Hebrew: הקוד שלך, סיסמה
        Arabic: رمز التحقق, كلمة المرور
        Persian: کد تایید شما, رمز عبور
        Urdu: آپ کا کوڈ, پاس ورڈ"""

    def test_knows_the_words_for_code_and_password_in_many_languages(self):
        languages = [part.split(":") for part in self.LANGUAGES.replace("\n", ";").split(";")]
        self.assertEqual(len(languages), 44)
        for language, words in languages:
            for word in words.split(","):
                with self.subTest(language.strip(), word=word):
                    self.assertEqual(Notice("1-1", title="Shop", text=f"{word} R4K9T").for_ai().text, HIDDEN)

    def test_every_kind_of_line_break_leaves_a_code_alone_in_its_line(self):
        for line_break in ("\n", "\r\n", "\r", "\v", "\u2028", "\u2029"):
            with self.subTest(repr(line_break)):
                text = gatt.text(f"Shop{line_break}4821{line_break}Danke".encode())
                self.assertEqual(text, "Shop\n4821\nDanke")
                self.assertEqual(Notice("1-1", title="Shop", text=text).for_ai().text, HIDDEN)

    def test_title_and_text_belong_together(self):
        for title, text in (("Bestätigungscode", "4829"), ("Anmeldung", "Deine Nummer: 4829"), ("48 29", "Dein Login"), ("Anmelden", "www.example.com/x")):
            with self.subTest(title):
                self.assertEqual(Notice("1-1", title=title, text=text).for_ai().text, HIDDEN)

    def test_gets_everything_else(self):
        for text in map(str.strip, self.HARMLESS.splitlines()):
            with self.subTest(text):
                n = Notice("1-1", app="Anna", title="Anna", text=text)
                self.assertIs(n.for_ai(), n)

    def test_never_gets_a_code_that_the_person_can_copy(self):
        for text in test_codes.CODES:
            with self.subTest(text):
                self.assertEqual(Notice("1-1", title="Shop", text=text).for_ai().text, HIDDEN)
        self.assertEqual(Notice("1-1", text="Whatever it was found in", code="4821").for_ai(), Notice("1-1", text=HIDDEN))

    def test_a_long_text_takes_no_time(self):
        """The sender chooses the text: it must not make the search slow."""
        for text in ("1 " * 500, "1-" * 500, "a" * 1000, "-" * 1000, "a1-" * 333, "12 " * 333, " " * 1000, "\n" * 1000, "1\n" * 500):
            start = time.perf_counter()
            Notice("1-1", title=text, text=text).for_ai()
            self.assertLess(time.perf_counter() - start, 0.05, text[:10])


class Check(Base):
    async def run_check(self, **more):
        lines = []
        works = await notices.check(["021122334456"], lines.append, 0.05, **more)
        return works, "\n".join(lines)

    async def test_everything_works(self):
        self.phone.post(1, "secret title", "secret text")
        self.phone.post(2, "secret title", "secret text", app="secret.app")
        self.phone.apps["secret.app"] = "secret name"
        works, text = await self.run_check()
        self.assertTrue(works, text)
        self.assertEqual(self.asked_for, [int("021122334456", 16)])
        self.assertIn("in 0.05 s it reported 2 old, 0 new, 0 changed, 0 removed; Windows reported changed services 0 times\n", text)
        self.assertRegex(text, r"asked about one: 4 packets in \d+ ms, bytes: app 10, title 12, subtitle 0, text 11, date 15\n")
        self.assertTrue(text.endswith("unsubscribed, and the iPhone is still connected\nResult: notifications work"), text)
        self.assertNotIn("secret", text)
        self.assertNotIn("FAILED", text)
        self.assertTrue(self.phone.is_free())
        self.assertNotIn(2, [c[0] for c in self.phone.written], "it presses no button")

    async def test_counts_what_happens_meanwhile(self):
        self.phone.post(1)
        self.phone.post(2)
        usual = self.phone.subscribe

        def busy(uuid, value):
            answer = usual(uuid, value)
            if (uuid, value) == (SOURCE, "NOTIFY"):
                self.phone.post(3)
                self.phone.post(3, event=1)
                self.phone.remove(3)
                self.phone.send(SOURCE, b"short")
            return answer
        with mock.patch.object(self.phone, "subscribe", busy):
            works, text = await self.run_check()
        self.assertTrue(works, text)
        self.assertIn("2 old, 1 new, 1 changed, 1 removed", text)
        self.assertEqual(self.phone.questions()[0][1], 2, "asks about the newest one that is still there")

    @mock.patch.object(notices, "ANSWER_TIME", 0.3)
    async def test_names_the_step_that_fails(self):
        works, text = await self.run_check()
        self.assertFalse(works)
        self.assertIn("ok      subscribed to notifications\n  ok      it confirms the subscriptions\n", text)
        self.assertIn("ok      in 0.05 s it reported 0 old, 0 new, 0 changed, 0 removed", text)
        self.assertIn(f"FAILED  {notices.SILENCE}\nResult: notifications do not work yet", text)
        self.assertIn("Share System Notifications", text)
        self.phone.subscribed = lambda uuid: uuid == SOURCE and self.phone.report(2, 1)  # one that has just gone
        self.assertIn("FAILED  there is no notification to ask about: send yourself one and try again", (await self.run_check())[1])
        del self.phone.subscribed
        self.phone.post(1)
        self.phone.answer = lambda data: (OK,)
        self.assertIn("FAILED  no usable answer to the question about a notification", (await self.run_check())[1])
        self.phone.answer = lambda data: self.phone.command(data) if data[0] == 0 else (GattCommunicationStatus.PROTOCOL_ERROR, GONE)
        self.assertIn("FAILED  no usable answer to the question about the name of an app", (await self.run_check())[1])
        self.phone.fails = {"notifications": (GattCommunicationStatus.PROTOCOL_ERROR, 0x08)}
        works, text = await self.run_check()
        self.assertIn("ok      subscribed to answers\n  FAILED  it does not let this PC subscribe to notifications: PROTOCOL_ERROR 0x08; on the iPhone", text)
        self.assertTrue(self.phone.is_free())

    async def test_an_iphone_that_does_not_confirm_a_subscription(self):
        self.phone.post(1)
        with mock.patch.object(gatt_double.Part, "read_client_characteristic_configuration_descriptor_async",
                               mock.AsyncMock(return_value=gatt_double.result(gatt_double.ERROR, 0x02))):
            works, text = await self.run_check()
        self.assertTrue(works)  # nothing depends on it as long as the iPhone does not report changed services
        self.assertIn("ok      it does not confirm the subscriptions", text)

    async def test_a_connection_that_breaks_is_a_failure(self):
        self.phone.post(1)
        self.phone.answer = lambda data: (self.phone.leave() if data[0] == 1 else None, self.phone.command(data))[1]
        works, text = await self.run_check()
        self.assertFalse(works)
        self.assertIn("FAILED  in the meantime, the iPhone has disconnected", text)

    async def test_shows_whether_windows_reports_changed_services_while_opening(self):
        self.phone.post(1)
        usual = self.phone.subscribe
        self.phone.subscribe = lambda uuid, value: (self.phone.happens("gatt_services"), usual(uuid, value))[1]
        with mock.patch.object(gatt, "SETTLE", 60):
            works, text = await self.run_check()
        self.assertTrue(works, text)
        self.assertIn("Windows reported changed services 2 times", text)

    async def test_one_iphone_that_works_is_enough(self):
        self.phone.post(1)
        with mock.patch.object(gatt, "paired", return_value=["021122334455", "021122334456"]), \
                mock.patch.object(gatt.BluetoothLEDevice, "from_bluetooth_address_async", mock.AsyncMock(side_effect=[None, self.phone])):
            lines = []
            self.assertTrue(await notices.check(say=lines.append, seconds=0.05))
        self.assertEqual(lines[:3], ["paired iPhones that have offered their notifications to Windows: 2", "iPhone 1",
                                     "  FAILED  the iPhone is not connected over Bluetooth"])

    async def test_without_an_iphone_it_says_what_to_do(self):
        lines = []
        self.assertFalse(await notices.check([], lines.append))
        self.assertEqual(lines[1:], ["  FAILED  connect the iPhone with this PC over Bluetooth first", "Result: notifications do not work yet"])


class Command(unittest.TestCase):
    def run_main(self, *args, works=True):
        check = mock.AsyncMock(return_value=works)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            return gatt.main("notices", check, list(args)), check, out.getvalue()

    def test_exit_code_and_device(self):
        code, check, _ = self.run_main("--check")
        self.assertEqual((code, check.await_args.args), (0, (None,)))
        code, check, _ = self.run_main("--check", ID, works=False)
        self.assertEqual((code, check.await_args.args), (1, ([ID],)))

    def test_does_nothing_without_the_option(self):
        code, check, out = self.run_main("--help")
        self.assertEqual(code, 2)
        self.assertIn("--check", out)
        check.assert_not_called()

    def test_as_a_program(self):
        """Without the option, so it does not use the radio."""
        done = subprocess.run([sys.executable, "-m", "mirrorhand.notices"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "Usage: python -m mirrorhand.notices --check [Bluetooth id]\n", ""))


if __name__ == "__main__":
    unittest.main()
