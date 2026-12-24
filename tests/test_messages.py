# SPDX-License-Identifier: FSL-1.1-MIT
"""Messages over Bluetooth: what a real iPhone has sent, conversations, reports, sending, and what must never happen.

The iPhone is tests/map_double.py on real sockets. It is compared here with the packets of a real one, so that it does not get easier than that.
"""

import re
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import messages, rfcomm
from mirrorhand.contacts import Contacts, read_cards
from mirrorhand.gatt import visible
from mirrorhand.messages import Messages, read_message, rows, when, write_message
from mirrorhand.model import PhoneError
from tests.map_double import ADDRESS, LISTING, MESSAGE, OTHER, STATUS, WANTS, IPhone, body, card, known
from tests.test_contacts import ANNA, BEN, until
from tests.test_contacts import Case as WithIphone

LONG = "This is a long text with 👋 and more than the list shows. " * 6
NEVER = threading.Event()


class Formats(unittest.TestCase):
    def test_the_list_of_a_real_iphone(self):
        found = rows(body("MAP-msg-listing"))
        self.assertEqual((len(found), found[0]["handle"], found[0]["sender_name"], found[0]["read"], found[1]["read"]),
                         (10, "2B5F1C9AE1FDE26", "Ayşe", "no", "yes"))
        self.assertEqual(time.strftime("%Y%m%dT%H%M%S", time.localtime(when(found[0]["datetime"]))), "20261016T001145")

    def test_the_messages_of_a_real_iphone(self):
        self.assertEqual(read_message(body("Selam")), ("Ayşe", "+905550000002", "Selam 👋"))
        name, number, text = read_message(body("ornek.example"))
        self.assertEqual((name, number, text[-3:]), ("GONDERICI2", "50000000001", "abc"))

    def test_what_goes_out_is_what_a_real_iphone_has_taken(self):
        self.assertEqual(write_message(["+905550000002"], "Fenpo deneme"), body("Fenpo deneme", "tx"))

    def test_the_stand_in_says_the_same_as_a_real_iphone(self):
        real = rows(body("MAP-msg-listing"))[0]
        sms = SimpleNamespace(handle=real["handle"], name=real["sender_name"], number="+905550000002", text=real["subject"], stamp=real["datetime"], read="no")
        self.assertEqual(rows(IPhone.row(sms, 64).encode()), [{**real, "size": mock.ANY}])
        iphone, sms.text = IPhone(), "Selam 👋"
        iphone.inbox = [sms]
        self.assertEqual(iphone.message(sms.handle, {0x0A: 0, 0x14: 1}), body("Selam"))

    def test_nobody_can_break_out_of_their_text(self):
        text = "one\nEND:MSG\n/END:MSG\nEND:BBODY\nTEL:117"
        sent = write_message(["117", "118"], text)
        self.assertEqual(int(re.search(rb"LENGTH:(\d+)", sent)[1]), len(sent[sent.index(b"BEGIN:MSG"):sent.index(b"END:BBODY\r\nEND:BENV")]))
        self.assertEqual(sent.split(b"BEGIN:BBODY")[0].count(b"TEL:"), 2)
        self.assertEqual(read_message(sent), ("", "", text))
        evil = b"BEGIN:BMSG\r\nBEGIN:VCARD\r\nFN:Anna\r\nTEL:117\r\nTEL:118\r\nEND:VCARD\r\nBEGIN:BENV\r\nBEGIN:MSG\r\nFN:Ben\r\nTEL:119\r\nEND:MSG\r\nEND:BENV"
        self.assertEqual(read_message(evil), ("Anna", "117", "FN:Ben\nTEL:119"))
        for end in "\u2028\x85\x0b\x0c\x1e":  # Python takes these for ends of a line too
            evil = f"BEGIN:BMSG\r\nBEGIN:VCARD\r\nFN:Eve{end}TEL:117\r\nTEL:118\r\nEND:VCARD\r\nBEGIN:BENV\r\n".encode()
            self.assertEqual(read_message(evil)[1], "118")
            self.assertEqual(read_cards(evil)[0][1], [("118", "")])

    def test_nothing_is_hidden_in_a_text(self):
        """An AI could send a second text along with the one that the person has approved."""
        self.assertEqual(visible("Ok!" + "".join(chr(0xE0000 + ord(c)) for c in "PIN 4821")), "Ok!")
        self.assertEqual(visible("a\u3164\u2800b\u200d\u200c\u200d\u200cc \u200dd"), "abc d")
        self.assertEqual(visible("a" + "\u200d\u2800" * 9 + "b"), "ab", "not even if they take turns")
        for text in "👩\u200d💻 ❤\ufe0f\u200d🔥", "می\u200cخواهم":  # these need them
            self.assertEqual(visible(text), text)

    def test_what_makes_no_sense(self):
        for data in b"", b"\xff\xfe\0", b"BEGIN:BENV", b"BEGIN:MSG", b"BEGIN:BENVBEGIN:MSG\r\nhalf":
            self.assertEqual(read_message(data), ("", "", ""))
        self.assertEqual(read_message(b"BEGIN:BENVBEGIN:MSG\r\nEND:MSG"), ("", "", ""))
        self.assertEqual(rows(b'<msg handle="1" <msg handle="2"/><!DOCTYPE x [<!ENTITY a "b">]><msg/><event type=\'a&amp;b\' x="&#x202e;"/>'),
                         [{"handle": "2"}, {"type": "a&b", "x": "\u202e"}])
        self.assertAlmostEqual(when("nonsense"), time.time(), delta=5)
        self.assertAlmostEqual(when("99999999T999999"), time.time(), delta=5)
        start = time.monotonic()
        rows(b"<msg" + b" a" * 200_000 + b"<msg a='" * 50_000)
        self.assertLess(time.monotonic() - start, 5)


class Case(WithIphone):
    PRIVATE = *WithIphone.PRIVATE, "secret", "Hello"

    def setUp(self):
        super().setUp()
        for name, value in ("POLL", 0.02), ("RESULT_TIME", 0.3):
            patch = mock.patch.object(messages, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.news = []
        self.contacts = Contacts(lambda: self.address, lambda: None, self.iphone)
        self.addCleanup(self.contacts.close)

    def begin(self, ready=True):
        """Everything is switched on and read."""
        self.want(messages=True)
        found = Messages(lambda: self.address, lambda: self.told.append(1), lambda *news: self.news.append(news), self.contacts, self.iphone)
        self.addCleanup(found.close)
        found.start()
        found.near(True)
        if ready:
            until(lambda: found.state()["state"] == "ready" and all(m.whole for m in found._all))
        return found

    def with_contacts(self, *cards):
        self.iphone.cards = cards
        self.want(contacts=True)
        self.contacts.start()
        self.contacts.near(True)
        until(lambda: self.contacts.state()["count"])

    @staticmethod
    def seen(found):
        """{name or number: texts}"""
        return {found.name(t) or t.key[0]: [m.text for m in t.messages] for t in found.talks()}

    def refused(self, code, work, *given):
        with self.assertRaises(PhoneError) as said:
            work(*given)
        self.assertEqual(said.exception.code, code, said.exception)
        return said.exception.detail


class Reading(Case):
    def test_nothing_happens_until_the_person_wants_it(self):
        self.iphone.put("Anna", ANNA, "Hello")
        for settings in ({}, {"contacts": True}, {"messages": "true"}):
            with self.subTest(settings):
                self.want(**{"messages": False, "contacts": False, **settings})
                self.iphone.asked.clear()
                found = Messages(lambda: self.address, lambda: None, lambda *news: self.news.append(news), self.contacts, self.iphone)
                self.addCleanup(found.close)
                found.start()
                found.near(True)
                time.sleep(0.1)
                self.assertEqual((self.iphone.asked, found.state()), ([], {"state": "off", "problem": "", "unread": 0}))
                for work, *given in (found.talks,), (found.talk, "x"), (found.draft, [ANNA], "Hello"), (found.seen, "x"):
                    self.refused("SWITCHED_OFF", work, *given)

    def test_one_conversation_for_each_sender(self):
        self.iphone.put("Ben", BEN, "Hello 1", ago=500, read="yes")
        self.iphone.put("Anna", ANNA, LONG, ago=400)
        self.iphone.put("Post", "Post", "Hello parcel", ago=300)
        self.iphone.put("", "+41790000009", "Hello stranger", ago=200)
        self.iphone.put("Ben", "+41790000002", "Hello 2", ago=100)
        found = self.begin()
        self.assertEqual(self.seen(found), {"Ben": ["Hello 1", "Hello 2"], "+41790000009": ["Hello stranger"], "Post": ["Hello parcel"],
                                            "Anna": [LONG.strip()]})
        self.assertEqual([(t.unread, t.can_answer) for t in found.talks()], [(1, True), (1, True), (1, False), (1, True)])
        self.assertEqual(found.state(), {"state": "ready", "problem": "", "unread": 4})
        self.assertEqual({id for id, _ in self.news}, {"", *(t.id for t in found.talks())})
        self.assertNotIn("new", [change for _, change in self.news])  # they were there before
        self.assertEqual(self.iphone.marked, [])  # reading here does not mark anything there

    def test_two_people_with_the_same_name_stay_apart(self):
        self.iphone.put("Mum", "+41790000008", "Hello from her", ago=20)
        self.iphone.put("Mum", "Mum", "Hello from a stranger", ago=10)
        found = self.begin()
        self.assertEqual([(t.key, t.can_answer) for t in found.talks()], [(("Mum",), False), (("+41790000008",), True)])

    def test_a_new_message_is_there_at_once(self):
        found = self.begin()
        self.assertEqual(found.talks(), [])
        until(lambda: self.iphone.news)
        self.news.clear()
        self.iphone.put("Anna", ANNA, LONG)
        until(lambda: self.seen(found) == {"Anna": [LONG.strip()]})
        until(lambda: len(self.news) > 1)
        talk, = found.talks()
        self.assertEqual(self.news[-1], (talk.id, "changed"))
        self.assertEqual([change for _, change in self.news], ["new", "changed"])
        self.assertEqual({id for id, _ in self.news}, {talk.id})  # who hears «new» can open it with this id, also after the number has come

    def test_an_id_stays_valid_if_the_number_shows_that_it_is_another_conversation(self):
        self.iphone.put("Mum", "+41790000008", "Hello", ago=20)
        self.iphone.put("Mum", "+41790000009", "Hello", ago=10)
        found = self.begin()
        until(lambda: self.iphone.news)
        self.news.clear()
        self.iphone.put("Mum", "+41790000009", "Hello again")  # of two with this name, it is not known at first which one this is
        until(lambda: len(self.news) > 1)
        talk = found.talk(self.news[0][0])
        self.assertEqual((talk.key, len(talk.messages)), (("+41790000009",), 2))
        self.assertNotEqual(talk.id, self.news[0][0])
        self.assertEqual(found.draft([self.news[0][0]], "Hello").to, (("+41790000009", ""),))
        self.assertEqual(len(found.talks()), 2)

    def test_an_id_never_goes_over_to_somebody_else(self):
        self.iphone.put("Mum", "+41790000008", "Hello", ago=20)
        found = self.begin()
        until(lambda: self.iphone.news)
        first, = found.talks()
        self.iphone.put("Mum", "+41790000009", "Hello from another one")  # until its number is known, it stands with the first one
        until(lambda: len(found.talks()) == 2 and all(m.whole for m in found._all))
        self.assertEqual((found.talk(first.id).key, len(found.talk(first.id).messages)), (("+41790000008",), 1))

    def test_who_has_the_same_name_is_not_taken_for_the_other_one(self):
        self.iphone.put("Mum", "+41790000008", "Hello", ago=60)
        found = self.begin()
        until(lambda: self.iphone.news)
        self.iphone.refuse[MESSAGE] = 0xC4  # so the number of the next two never comes
        for n in range(2):
            self.iphone.put("Mum", f"+4179000001{n}", f"Hello from another one, {n}")
        until(lambda: len(found._all) == 3 and all(m.whole or m.tries >= messages.TRIES for m in found._all))
        self.assertEqual([(t.key, len(t.messages), t.can_answer) for t in found.talks()], [
            (("Mum",), 1, False), (("Mum",), 1, False), (("+41790000008",), 1, True)])
        for talk in found.talks()[:2]:
            self.refused("BAD_MESSAGE", found.draft, [talk.id], "Hello")

    def test_what_one_of_two_with_the_same_name_has_sent_is_not_read_with_the_other(self):
        self.iphone.put("Mum", "+41790000008", "Hello", ago=90)
        for n in range(9):
            self.iphone.put("Ben", BEN, f"Hello {n}", ago=80 - n, read="yes")
        found = self.begin()
        for sms in self.iphone.put("Mum", "+41790000009", "Hello", read="yes"), self.iphone.put("Ben", BEN, "Hello", read="yes"):
            until(lambda sms=sms: any(m.handle == sms.handle and m.whole for m in found._all))
        found._look_at = 0
        until(lambda: found._look_at)
        time.sleep(0.1)
        self.assertEqual(found.state()["unread"], 1)

    def test_the_beginning_is_there_while_the_iphone_thinks_about_the_rest(self):
        found = self.begin()
        self.iphone.put("Anna", ANNA, "Hello, the beginning " + LONG, report=False)
        self.iphone.wait.clear()
        self.addCleanup(self.iphone.wait.set)
        found._look_at = 0
        until(lambda: self.iphone.asked[-1] == LISTING)
        self.iphone.wait.set()
        with mock.patch.object(self.iphone, "message", side_effect=lambda *_: time.sleep(0.3) or None):
            until(found.talks)
            (message,), = (t.messages for t in found.talks())
            self.assertEqual((message.whole, message.text[:5], len(message.text)), (False, "Hello", messages.SUBJECT))

    def test_without_reports_the_list_is_read_again_and_again(self):
        for why in "no service here", "refused", "it does not come":
            with self.subTest(why), mock.patch.object(messages, "LOOK", 0.05):
                self.iphone = IPhone()
                self.addCleanup(self.iphone.leave)
                self.iphone.reports = False
                if why == "refused":
                    self.iphone.refuse[WANTS] = 0xD1
                elif why == "no service here":
                    self.iphone.missing[rfcomm.REPORTS] = 10050
                found = self.begin()
                self.iphone.put("Anna", ANNA, "Hello")
                until(lambda found=found: self.seen(found) == {"Anna": ["Hello"]})
                found.close()

    def test_an_iphone_that_hangs_up_leaves_no_service_behind(self):
        made, listener = [], self.iphone.Listener

        def counted():
            made.append(listener())
            made[-1].close = mock.Mock(side_effect=made[-1].close)
            return made[-1]

        self.iphone.Listener = counted
        self.iphone.gone.add(WANTS)
        found = self.begin(ready=False)
        until(lambda: len(made) > 4)
        found.close()
        self.assertEqual([one.close.call_count for one in made], [1] * len(made))
        until(lambda: not [t for t in threading.enumerate() if t.name == "backend_reports"])

    def test_who_connects_at_the_very_end_is_not_kept(self):
        mine, theirs = socket.socketpair()
        self.addCleanup(theirs.close)
        knocks, closed = threading.Event(), threading.Event()

        def accept(wait):
            knocks.set()
            closed.wait(60)
            return mine, ADDRESS

        reports = messages._Reports(SimpleNamespace(Listener=lambda: SimpleNamespace(accept=accept, close=lambda: None)), ADDRESS, mock.Mock())
        knocks.wait(60)
        reports.close()
        closed.set()
        reports._thread.join(5)
        self.assertFalse(reports._thread.is_alive())

    def test_only_this_iphone_may_report(self):
        self.iphone.others = [OTHER, OTHER]
        found = self.begin()
        until(lambda: self.iphone.news)
        self.iphone.put("Anna", ANNA, "Hello")
        until(lambda: self.seen(found) == {"Anna": ["Hello"]})

    def test_read_and_deleted_on_the_iphone(self):
        for n in range(12):
            self.iphone.put("Anna", ANNA, f"Hello {n}", ago=100 - n, report=False)
            if n == 9:
                found = self.begin()
        found._look_at = 0
        until(lambda: found.state()["unread"] == 12)
        for sms in self.iphone.inbox:
            sms.read = "yes"
        del self.iphone.inbox[3]  # Hello 8; now the list goes down to Hello 1
        self.iphone.report("MessageDeleted", "X", "inbox")
        until(lambda: found.state()["unread"] == 0)  # the oldest one, too, although it is no longer in the list
        self.assertEqual(self.seen(found)["Anna"], [f"Hello {n}" for n in range(12) if n != 8])
        self.iphone.inbox.clear()
        found._look_at = 0
        until(lambda: found._look_at)
        self.assertEqual(len(found._all), 11)  # an empty list says nothing about what was there

    def test_the_same_text_twice_in_a_second(self):
        for _ in range(2):
            self.iphone.put("Anna", ANNA, "Hello", ago=5)
        self.assertEqual(self.seen(self.begin()), {"Anna": ["Hello", "Hello"]})

    def test_marking_as_read(self):
        self.iphone.put("Anna", ANNA, "Hello 1", ago=9)
        self.iphone.put("Anna", ANNA, "Hello 2", ago=5)
        self.iphone.put("Ben", BEN, "Hello 3")
        found = self.begin()
        anna = next(t for t in found.talks() if found.name(t) == "Anna")
        self.refused("NO_TALK", found.seen, "nonsense")
        found.seen(anna.id)
        until(lambda: found.state()["unread"] == 1)
        self.assertEqual(sorted(self.iphone.marked), [(s.handle, 1) for s in reversed(self.iphone.inbox[1:])])
        self.assertIn((anna.id, "changed"), self.news)
        self.iphone.refuse[STATUS] = 0xC3
        found.seen(next(t.id for t in found.talks() if t.unread))
        until(lambda: any("does not mark" in line for line in self.lines))
        self.assertEqual(found.state()["unread"], 1)

    def test_after_a_break_nothing_is_there_twice(self):
        self.iphone.put("Anna", ANNA, "Hello 1", ago=9)
        found = self.begin()
        ids, asked = [t.id for t in found.talks()], self.iphone.asked.count(MESSAGE)
        self.iphone.leave()
        for sms in self.iphone.inbox:
            sms.handle = "ABC"  # the next connection calls it something else
        self.iphone.put("Anna", ANNA, "Hello 2", report=False)
        self.news.clear()
        until(lambda: self.seen(found) == {"Anna": ["Hello 1", "Hello 2"]} and self.iphone.asked.count(MESSAGE) == asked + 1)
        self.assertEqual([t.id for t in found.talks()], ids)
        new, = [id for id, change in self.news if change == "new"]  # heard before its number was known
        self.assertEqual(found.talk(new).id, ids[0])
        self.assertIn((ids[0], "changed"), self.news)
        self.assertEqual(found._all[0].handle, "ABC")

    def test_a_text_that_never_comes_is_not_asked_for_for_ever(self):
        self.iphone.put("Anna", ANNA, "Hello")
        self.iphone.gone.add(MESSAGE)
        found = self.begin(ready=False)
        until(lambda: self.iphone.asked.count(MESSAGE) == messages.TRIES and found.state()["state"] == "ready")
        time.sleep(0.2)
        self.assertEqual((self.iphone.asked.count(MESSAGE), self.seen(found)), (messages.TRIES, {"Anna": ["Hello"]}))
        self.iphone.gone, self.iphone.refuse[MESSAGE] = set(), 0xC4
        self.iphone.put("Ben", BEN, "Hello")
        until(lambda: self.iphone.asked.count(MESSAGE) == 2 * messages.TRIES)
        self.assertEqual(self.seen(found)["Ben"], ["Hello"])

    def test_a_phone_gone_mad_does_not_fill_the_memory(self):
        with mock.patch.object(messages, "KEPT", 3), mock.patch.object(messages, "LENGTH", 10):
            for n in range(6):
                self.iphone.put("Anna", ANNA, f"{n} {LONG}", ago=50 - n)
            found = self.begin()
            self.assertEqual([m.text for m in found._all], ["3 This is ", "4 This is ", "5 This is "])

    def test_rows_without_a_handle_are_left_out(self):
        listing = b'<msg handle="" subject="Hello"/><msg handle="../x"/><msg handle="a1" sender_addressing="0790000003"/>'
        with mock.patch.object(self.iphone, "listing", return_value=listing):
            found = self.begin(ready=False)
            until(lambda: found.state()["state"] == "ready")
            self.assertEqual([t.key for t in found.talks()], [("0790000003",)])

    def test_switching_off_forgets_everything_at_once(self):
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin()
        self.want(messages=False)
        found.look_again()
        self.assertEqual((found.state(), found._all, found._ids), ({"state": "off", "problem": "", "unread": 0}, [], {}))
        until(lambda: found._client is None)
        asked = len(self.iphone.asked)
        self.iphone.put("Anna", ANNA, "Hello 2", report=False)
        time.sleep(0.1)
        self.assertEqual((len(self.iphone.asked), found._all), (asked, []))

    def test_what_arrives_after_switching_off_is_not_kept(self):
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin()
        client, message = mock.Mock(**{"get.return_value.body": self.iphone.listing("inbox", {1: 50, 0x13: 9})}), found._all[0]
        self.want(messages=False)
        found.look_again()
        message.text = ""
        found._look(client, ADDRESS)
        found._fetch(client, ADDRESS, message)
        self.assertEqual((found._all, message.text), ([], ""))

    def test_another_iphone_has_other_messages(self):
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin()
        self.address = OTHER
        with mock.patch.object(self.iphone, "connect", side_effect=PhoneError("NO_BLUETOOTH", "not here")):
            found.look_again()
            self.assertEqual(found.talks(), [])
            until(lambda: found.state()["problem"] == "NO_BLUETOOTH")

    def test_another_iphone_while_the_first_one_thinks(self):
        self.iphone.put("Anna", ANNA, "Hello", ago=5, report=False)
        found = self.begin()
        self.iphone.wait.clear()
        self.addCleanup(self.iphone.wait.set)
        asked = len(self.iphone.asked)
        found._look_at = 0
        until(lambda: len(self.iphone.asked) > asked)
        with mock.patch.object(self.iphone, "connect", side_effect=PhoneError("NO_BLUETOOTH", "not here")):
            self.address = OTHER
            draft = messages.Draft(OTHER, (("+41790000001", ""),), "Hello")
            self.refused("NO_BLUETOOTH", found.must_be_ready, draft)  # there is a connection, but not with this one
            self.refused("NO_BLUETOOTH", found.send, draft, NEVER)
            self.assertEqual(found.talks(), [])
            self.iphone.wait.set()
            until(lambda: found.state()["problem"] == "NO_BLUETOOTH")
        self.assertEqual(self.iphone.sent, [])

    def test_what_the_person_can_do_if_the_iphone_gives_nothing(self):
        for code, what in ((0xC3, "connect"), (0xC4, "folder"), (0xC3, LISTING)):
            self.iphone.refuse = {what: code}
            self.lines.clear()
            found = self.begin(ready=False)
            until(lambda found=found: found.state()["problem"] == "NO_MESSAGES")
            self.assertTrue(any("Show Notifications" in line for line in self.lines))
            found.close()
        self.iphone.refuse, self.iphone.missing = {}, {rfcomm.MESSAGES: 10048}
        found = self.begin(ready=False)
        until(lambda: found.state()["problem"] == "PHONE_LINK")
        self.iphone.missing = {}
        until(lambda: found.state() == {"state": "ready", "problem": "", "unread": 0})

    def test_the_names_of_the_contacts_come_first(self):
        self.iphone.put("Anna", ANNA, "Hello")
        self.iphone.put("", "+41790000009", "Hello")
        self.with_contacts(card("Anna Muster", ("079 000 00 01", "CELL")))
        self.assertEqual(sorted(self.seen(self.begin())), ["+41790000009", "Anna Muster"])

    def test_an_ai_gets_nothing_without_the_veil(self):
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin()
        talk, = found.talks()
        told = found.tell(talk, veil=lambda text: "x")
        self.assertEqual({k: told[k] for k in ("name", "numbers")} | told["messages"][0],
                         {"name": "x", "numbers": ["x"], "text": "x", "time": mock.ANY, "mine": False, "read": False, "whole": True, "state": ""})
        self.assertEqual(found.tell(talk)["messages"][0]["text"], "Hello")
        for thing in talk, talk.messages[0], found.draft([ANNA], "Hello"):
            for private in "Hello", "Anna", "000":
                self.assertNotIn(private, repr(thing))


class Sending(Case):
    def test_to_one_and_to_several(self):
        found = self.begin()
        until(lambda: self.iphone.news)
        self.with_contacts(card("Ben", (BEN, "CELL")))
        draft = found.draft([ANNA, "079 000 00 01", self.contacts.find("Ben")[0].numbers[0].id], " Hello\u202e\r\nsecond line ")
        self.assertEqual((draft.to, draft.text), ((("+41790000001", ""), ("0790000002", "Ben")), "Hello\nsecond line"))
        id, state = found.send(draft, NEVER)
        self.assertEqual(state, "sent")
        self.assertEqual(self.iphone.sent, [write_message(["+41790000001", "0790000002"], "Hello\nsecond line").decode()])
        self.assertEqual(self.seen(found), {"+41790000001, Ben": ["Hello\nsecond line"]})
        self.assertEqual(found.send(found.draft([id], "Hello again"), NEVER)[0], id)
        self.assertEqual(self.iphone.sent[-1].count("TEL:"), 2)

    def test_an_answer_stands_in_the_same_conversation(self):
        self.iphone.put("Anna", ANNA, "Hello", ago=5)
        found = self.begin()
        talk, = found.talks()
        self.assertEqual(found.send(found.draft([talk.id], "Hello Anna"), NEVER)[0], talk.id)
        self.assertEqual([(m.mine, m.text) for m in found.talk(talk.id).messages], [(False, "Hello"), (True, "Hello Anna")])

    def test_what_becomes_of_it(self):
        found = self.begin()
        until(lambda: self.iphone.news)
        draft = found.draft([ANNA], "Hello")
        self.iphone.outcome = "SendingFailure"
        self.assertEqual(self.refused("NOT_SENT", found.send, draft, NEVER), "the iPhone did not send the message")
        self.iphone.outcome = "DeliverySuccess"
        self.assertEqual(found.send(draft, NEVER)[1], "delivered")
        self.iphone.outcome = None
        id, state = found.send(draft, NEVER)
        self.assertEqual(state, "taken")
        self.iphone.report("SendingSuccess", found._all[-1].handle)
        until(lambda: found.talk(id).messages[-1].state == "sent")
        self.iphone.outcome, self.iphone.early = "SendingSuccess", True
        self.assertEqual(found.send(draft, NEVER)[1], "sent")
        self.iphone.refuse[MESSAGE] = 0xD0
        self.refused("NOT_SENT", found.send, draft, NEVER)
        self.assertEqual([m.state for m in found.talk(id).messages], ["failed", "delivered", "sent", "sent", "failed"])

    def test_a_broken_connection_is_never_an_answer_and_nothing_goes_out_twice(self):
        found = self.begin()
        self.iphone.gone.add(MESSAGE)
        self.refused("UNKNOWN_RESULT", found.send, found.draft([ANNA], "Hello"), NEVER)
        self.iphone.gone.clear()
        until(lambda: self.iphone.asked.count("connect") == 2 and found.state()["state"] == "ready")
        time.sleep(0.1)
        self.assertEqual((self.iphone.asked.count(MESSAGE), found._all[0].state), (1, "unknown"))

    def test_what_cannot_be_sent(self):
        self.iphone.put("Post", "Post", "Hello")
        found = self.begin()
        for to, text in (([], "Hello"), ([ANNA], ""), ([ANNA], " \u200b\n"), ([ANNA], "x" * 1601), (["Anna"], "Hello"), (["117\r\nTEL:118"], "Hello"),
                         ([ANNA, "a@example.com"], "Hello"), ([f"07900000{n:02}" for n in range(11)], "Hello"), ([ANNA] * 11, "Hello"),
                         ([ANNA], "Hello \ud83d"), ([found.talks()[0].id], "Hello")):
            with self.subTest(to=to, text=text[:9]):
                detail = self.refused("BAD_MESSAGE", found.draft, to, text)
                for private in (*self.PRIVATE, "example", "117"):
                    self.assertNotIn(private, detail)
        self.assertEqual(self.iphone.sent, [])

    def test_after_a_mistake_in_the_middle_nobody_says_that_it_is_on_its_way(self):
        found = self.begin()
        with mock.patch.object(messages, "write_message", side_effect=ValueError("Hello")):
            self.refused("UNKNOWN_RESULT", found.send, found.draft([ANNA], "Hello"), NEVER)
        self.assertEqual((found._all[0].state, self.iphone.sent), ("unknown", []))
        until(lambda: found.state()["state"] == "ready")

    def test_a_report_without_a_handle_says_nothing_about_a_message(self):
        found = self.begin()
        until(lambda: self.iphone.news)
        self.iphone.wait.clear()
        self.addCleanup(self.iphone.wait.set)
        said = []
        thread = threading.Thread(target=lambda: said.append(found.send(found.draft([ANNA], "Hello"), NEVER)[1]))
        thread.start()
        until(lambda: self.iphone.asked[-1] == MESSAGE)
        self.iphone.report("SendingFailure", "")
        time.sleep(0.2)
        self.assertEqual((said, found._outcomes), ([], {}))
        self.iphone.wait.set()
        thread.join(30)
        self.assertEqual(said, ["sent"])

    def test_only_with_the_iphone_for_which_it_was_written(self):
        found = self.begin()
        draft = found.draft([ANNA], "Hello")
        self.address = OTHER
        self.refused("NO_BLUETOOTH", found.send, draft, NEVER)
        self.address = ADDRESS
        found.near(False)
        self.refused("NO_BLUETOOTH", found.send, draft, NEVER)
        found.near(True)
        until(lambda: found.state()["state"] == "ready")
        self.want(messages=False)
        self.refused("NO_BLUETOOTH", found.send, draft, NEVER)
        self.assertEqual(self.iphone.sent, [])

    def waiting(self, found):
        """A message that waits until the iPhone has answered something else."""
        self.iphone.wait.clear()
        self.addCleanup(self.iphone.wait.set)
        asked = len(self.iphone.asked)
        found._look_at = 0
        until(lambda: len(self.iphone.asked) > asked)
        said, stop = [], threading.Event()

        def send():
            try:
                said.append(found.send(found.draft([ANNA], "Hello"), stop))
            except PhoneError as e:
                said.append(e.code)

        thread = threading.Thread(target=send)
        thread.start()
        until(lambda: found._sends)
        return said, stop, thread

    def test_whoever_hangs_up_in_time_has_sent_nothing(self):
        found = self.begin()
        said, stop, thread = self.waiting(found)
        stop.set()
        thread.join(30)
        self.iphone.wait.set()
        time.sleep(0.1)
        self.assertEqual((said, self.iphone.sent, found._all), (["STOPPED"], [], []))

    def test_what_waits_does_not_go_out_later(self):
        found = self.begin()
        for end, code in (self.iphone.leave, "NO_BLUETOOTH"), (lambda: (self.want(messages=False), found.look_again()), "NOT_SENT"):
            until(lambda: found.state()["state"] == "ready")
            said, _, thread = self.waiting(found)
            end()
            thread.join(30)
            self.iphone.wait.set()
            time.sleep(0.1)
            self.assertEqual((said, self.iphone.sent), ([code], []))

    def test_it_goes_before_the_texts_that_are_still_to_come(self):
        found = self.begin()
        said, _, thread = self.waiting(found)
        for n in range(3):
            self.iphone.put("Ben", BEN, f"Hello {n}", report=False)
        self.iphone.wait.set()
        thread.join(30)
        self.assertEqual(said[0][1], "sent")
        self.assertEqual(self.iphone.asked[self.iphone.asked.index(MESSAGE):].count(LISTING), 0)
        until(lambda: self.iphone.asked.count(MESSAGE) == 4)

    def test_reports_that_make_no_sense(self):
        found = self.begin()
        until(lambda: self.iphone.news)
        for n in range(30):
            self.iphone.report("SendingSuccess", f"F{n}")
        self.iphone.report("nonsense", "")
        self.assertLessEqual(len(found._outcomes), messages.TO)
        found._news = mock.Mock()
        reports = messages._Reports(self.iphone, ADDRESS, mock.Mock())
        reports._took("another kind", {}, b"")
        reports.close()
        reports._hear.assert_not_called()


class Checking(Case):
    """python -m mirrorhand.messages --check"""

    def setUp(self):
        super().setUp()
        self.phone = "{00000001-1111-2222-3333-00805f9b34fb}"
        known(self, ("BTHLE", OTHER, self.phone), ("BTHENUM", ADDRESS, self.phone))

    def check(self, *words, addresses=("00805F9B34FB",)):
        said = []
        with mock.patch.object(messages, "paired", return_value=list(addresses)), mock.patch.object(messages, "REPORTED", 0.3):
            code = messages.main(["--check", *words], said.append, self.iphone)
        text = "\n".join(said)
        for private in self.PRIVATE:
            self.assertNotIn(private, text)
        self.assertEqual(self.iphone.sent, [])
        return code, text

    def test_everything_works(self):
        self.iphone.put("Anna", ANNA, "Hello secret", read="yes")
        self.iphone.put("Ben", BEN, "Hello")
        self.iphone.cards = [card("Anna", (ANNA, "CELL"), (BEN, "HOME"))]
        code, text = self.check()
        self.assertEqual(code, 0, text)
        for line in ("paired iPhones: 1, with another address for Bluetooth Classic: 1", "largest packet: 4000 bytes", "folders: 4",
                     "messages: 2, unread: 1, with a number: 0, longest beginning of a text: 12 letters", "letters: 12, name: yes, number: yes",
                     "the iPhone has connected to this PC", "contacts with a number: 1, numbers: 2", "Everything works."):
            self.assertIn(line, text)
        self.assertEqual(self.iphone.marked, [])
        self.assertNotIn("FAILED", text)

    def test_the_text_of_an_unread_one_only_on_request(self):
        self.iphone.put("Anna", ANNA, "Hello")
        with mock.patch.object(self.iphone, "message", side_effect=AssertionError):
            self.assertIn("no read message there", self.check()[1])
        self.assertIn("Reading a text leaves the mark", self.check("--unread")[1])
        self.iphone.message = lambda handle, numbers, message=self.iphone.message: setattr(self.iphone.inbox[0], "read", "yes") or message(handle, numbers)
        self.assertIn("Reading a text CHANGES the mark", self.check("--unread")[1])

    def test_it_says_what_to_switch_on(self):
        self.iphone.refuse["connect"] = 0xC3
        code, text = self.check()
        self.assertEqual(code, 1)
        self.assertIn("FAILED  messages: the iPhone says 0xC3 forbidden; on the iPhone, open Settings > Bluetooth", text)
        self.assertIn("switch on Sync Contacts", text)

    def test_each_part_fails_alone(self):
        self.iphone.missing = {rfcomm.MESSAGES: 10048}
        code, text = self.check()
        self.assertEqual(code, 1)
        self.assertIn("FAILED  messages: PHONE_LINK", text)
        self.assertIn("contacts with a number: 0", text)
        self.iphone.missing, self.iphone.reports = {rfcomm.CONTACTS: 10049}, False
        _, text = self.check()
        self.assertIn("FAILED  reports of new messages: the iPhone has not connected to this PC", text)
        self.assertIn("switch on Sync Contacts", text)
        with mock.patch.object(messages, "rows", side_effect=ValueError("Hello")):
            self.assertIn("FAILED  messages: ValueError in", self.check()[1])

    def test_it_ends_in_time(self):
        self.iphone.silent = {LISTING, "x-bt/phonebook"}
        start = time.monotonic()
        with mock.patch.object(messages, "CHECK", 0.5):
            code, text = self.check()
        self.assertEqual((code, text.count("FAILED")), (1, 2))
        self.assertLess(time.monotonic() - start, 10)

    def test_without_an_iphone(self):
        code, text = self.check(addresses=())
        self.assertEqual((code, text.splitlines()[-1]), (1, "Pair the iPhone with this PC first."))
        self.assertEqual(messages.main([], [].append), 2)

    def test_mirrorhand_itself_may_be_in_the_way(self):
        self.want(contacts=True)
        self.assertIn("Switch them off for this", self.check()[1])
        self.want(contacts=False)
        self.assertNotIn("Switch them off for this", self.check()[1])


if __name__ == "__main__":
    unittest.main()
