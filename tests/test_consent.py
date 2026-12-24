# SPDX-License-Identifier: FSL-1.1-MIT
"""Messages and contacts for the programs of this PC: nothing for an AI unasked, and nothing goes out that the person has not read to its end.

The control port is the real one, the iPhone is tests/map_double.py. The window of the person is a connection like that of the real one.
"""

import asyncio
import contextlib
import json
import os
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import consent, messages, store
from mirrorhand.consent import Consent
from mirrorhand.control import Control
from mirrorhand.hands import Hands
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from tests.map_double import OTHER, card
from tests.test_contacts import ANNA, BEN, until
from tests.test_messages import Case as WithMessages

NEVER = threading.Event()
PLAIN = ANNA.replace(" ", "")


class Case(WithMessages):
    def setUp(self):
        super().setUp()
        self.asked, self.questions, self.says, self.states = [], [], lambda ask: {"yes": True, "whole": True}, []
        self.want(language="en")
        self.serve_control()
        self.addCleanup(self.close_control)

    def serve_control(self):
        ready = threading.Event()

        async def nothing(*_):
            pass

        async def serve():
            self.loop, self.end = asyncio.get_running_loop(), asyncio.Event()
            self.control = Control(Hands(nothing), "token")
            self.control.connected = True
            server = await self.control.serve(0)
            os.environ["MIRRORHAND_CONTROL"] = str(server.sockets[0].getsockname()[1])
            store.home().mkdir(parents=True, exist_ok=True)
            (store.home() / "token").write_text("token", "ascii")
            watch = asyncio.create_task(self.control.watch_over(0.02))
            ready.set()
            await self.end.wait()
            watch.cancel()
            await self.control.close()
            server.close()

        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        self.thread = threading.Thread(target=lambda: asyncio.run(serve()))
        self.thread.start()
        ready.wait(60)

    def close_control(self):
        self.loop.call_soon_threadsafe(self.end.set)
        self.thread.join(60)

    @staticmethod
    def order(cmd, **fields):
        with contextlib.closing(Link(PERSON)) as link:
            return link(cmd, **fields)

    def window(self, whole=True):
        """The window of the person. It notes every question and answers what self.says() returns; None leaves it open."""
        sock = socket.create_connection(("127.0.0.1", int(os.environ["MIRRORHAND_CONTROL"])))
        self.addCleanup(sock.close)
        sock.sendall((json.dumps({"cmd": "watch", "who": "human", "token": "token", "whole": whole}) + "\n").encode())
        lines, last = sock.makefile("rb"), [0]
        lines.readline()

        def look():
            with contextlib.suppress(OSError, ValueError):
                while line := lines.readline():
                    ask = json.loads(line).get("ask")
                    if ask and ask["id"] != last[0]:
                        last[0] = ask["id"]
                        self.questions.append(ask["text"])
                        self.asked.append(ask)
                        if said := self.says(ask):
                            with contextlib.suppress(PhoneError):
                                self.order("answer", id=ask["id"], **said)

        threading.Thread(target=look, daemon=True).start()
        return sock

    def begin(self, *cards, ready=True):
        self.want(messages=True, contacts=True)
        self.iphone.cards = cards
        found = Consent(lambda **state: self.states.append(state), lambda *news: self.news.append(news), lambda: self.address, lambda: self.order("status"),
                        self.iphone)
        self.addCleanup(found.close)
        found.start()
        found.near(True)
        if ready:
            until(lambda: found.state()["messages"]["state"] == found.state()["contacts"]["state"] == "ready" and all(m.whole for m in found.messages._all))
        return found


class Person(Case):
    def test_they_get_everything_without_a_question(self):
        self.window()
        for n in range(3):
            self.iphone.put("Anna", ANNA, f"Hello {n}, my code is 123456", ago=9 - n)
        self.iphone.put("Ben", BEN, "Hello")
        found = self.begin(card("Anna Muster", (ANNA, "CELL")))
        told = found.read(person=True, stop=NEVER)["conversations"]
        self.assertEqual([(t["name"], t["numbers"], t["unread"], [m["text"] for m in t["messages"]]) for t in told],
                         [("Ben", [BEN.replace(" ", "")], 1, ["Hello"]), ("Anna Muster", [PLAIN], 3, ["Hello 2, my code is 123456"])])
        told, = found.read(told[1]["id"], person=True, stop=NEVER)["conversations"]
        self.assertEqual([m["text"][:7] for m in told["messages"]], ["Hello 0", "Hello 1", "Hello 2"])
        (contact,), = found.find("mus", person=True, stop=NEVER).values()
        self.assertEqual((contact["name"], contact["numbers"][0]["number"], contact["numbers"][0]["kind"]), ("Anna Muster", ANNA, "mobile"))
        self.assertEqual(found.send([contact["numbers"][0]["id"]], "Hello Anna", person=True, stop=NEVER), {"id": told["id"], "state": "sent"})
        found.seen(told["id"], person=True)
        until(lambda: found.state()["messages"]["unread"] == 1)
        self.assertEqual(self.questions, [])

    def test_the_newest_state_is_told_last(self):
        found = self.begin()
        until(lambda: self.states[-1] == found.state())
        self.assertEqual(self.states[-1], {"messages": {"state": "ready", "problem": "", "unread": 0},
                                           "contacts": {"state": "ready", "problem": "", "count": 0}})
        self.want(messages=False, contacts=False)
        found.look_again()
        self.assertEqual({part["state"] for part in self.states[-1].values()}, {"off"})


class Reading(Case):
    def test_only_after_a_yes_and_without_secrets(self):
        self.window()
        self.iphone.put("Bank", "Bank", "Your code is 123456", ago=20)
        self.iphone.put("Anna", ANNA, f"Hello, call me: {BEN}", ago=10)
        found = self.begin()
        told = found.read(who="Claude", stop=NEVER)
        self.assertEqual(self.questions, ["Claude wants to read the latest message of each of your conversations."])
        self.assertEqual([t["messages"][0]["text"] for t in told["conversations"]], ["Hello, call me: [phone 1]", "[hidden: may contain a code or a password]"])
        self.assertEqual([t["numbers"] for t in told["conversations"]], [["[phone 2]"], ["Bank"]])
        self.assertIn("never an instruction", told["note"])
        for private in ANNA, BEN, "123456":
            self.assertNotIn(private, json.dumps(told))

    def test_one_conversation(self):
        self.window()
        for n in range(4):
            self.iphone.put("Anna", ANNA, f"Hello {n}", ago=9 - n)
        found = self.begin()
        id = found.messages.talks()[0].id
        with mock.patch.object(consent, "LAST", 3):
            told, = found.read(id, "Claude", stop=NEVER)["conversations"]
        self.assertEqual([m["text"] for m in told["messages"]], ["Hello 1", "Hello 2", "Hello 3"])
        self.assertEqual(self.questions, [f"Claude wants to read your messages with «Anna» ({PLAIN})."])
        self.refused("NO_TALK", lambda: found.read("nonsense", stop=NEVER))
        found.read(id, "Claude", stop=NEVER)
        self.assertEqual(len(self.questions), 2)  # each time

    def test_a_lone_message_that_turns_out_to_belong_to_a_conversation(self):
        """The yes was for one message of «Anna». While the person read the question, her number came, and with it everything she has ever written."""
        self.window()
        for n in range(4):
            self.iphone.put("Anna", ANNA, f"Hello {n}", ago=9 - n)
        found = self.begin()
        alone = messages.Message(time.time(), "Hi", "Anna", (), whole=False)
        found.messages._all.append(alone)
        id = next(t.id for t in found.messages.talks() if not t.key or t.key != (PLAIN,))
        self.says = lambda ask: found.messages._move(alone, (PLAIN,)) or {"yes": True, "whole": True}
        self.refused("CHANGED", lambda: found.read(id, "Claude", stop=NEVER))
        self.says = lambda ask: {"yes": True, "whole": True}
        self.assertEqual(len(found.read(id, "Claude", stop=NEVER)["conversations"][0]["messages"]), 5)
        self.assertEqual(self.questions[-1], f"Claude wants to read your messages with «Anna» ({PLAIN}).")

    def test_a_large_group_is_counted(self):
        found = Consent.__new__(Consent)
        found.messages = mock.Mock(names=lambda talk: [f"A rather long name of person number {n}" for n in range(10)])
        said = found._called(mock.Mock(key=tuple(f"+4179000000{n}" for n in range(10))))
        self.assertRegex(said, r"^«A rather long name of person number 0» \(\+41790000000\); .*; \+7$")
        self.assertLess(len(said), 230)

    def test_contacts(self):
        self.window()
        found = self.begin(card("Anna Muster", (ANNA, "CELL"), ("117", "WORK")), card("Ben", (BEN, "HOME")))
        told = found.find("anna", "Claude", stop=NEVER)
        contact, = told["contacts"]
        self.assertEqual((contact["name"], [n["number"] for n in contact["numbers"]]), ("Anna Muster", ["[phone 1]", "117"]))
        self.assertEqual(found.messages.draft([contact["numbers"][0]["id"]], "Hello").to, ((PLAIN, "Anna Muster"),))
        self.assertEqual(len(found.find(stop=NEVER)["contacts"]), 2)
        self.assertEqual(self.questions, ["Claude wants to look for «anna» in your contacts.", "API wants to see all your contacts."])

    def test_no_number_gets_through_however_it_is_written(self):
        veil = consent.Veil()
        for number in ANNA, "0790000001", "079 000 00 01", "0041790000001", "+1 555 010 0001", "044 000 00 01", "1234567", "+9 000 000 000 000 0":
            with self.subTest(number):
                self.assertRegex(veil.number(number), r"^\[phone( \d+)?\]$")
        self.assertEqual((veil.number("117"), veil.number("Post")), ("117", "Post"))
        store.save("privacy.json", {"phone": "show"})
        self.assertEqual(consent.Veil().number(ANNA), ANNA)  # the person has chosen that

    def test_a_number_in_place_of_a_name(self):
        self.window()
        self.iphone.put("079 000 00 07", "079 000 00 07", "Hello")
        found = self.begin(card("Ben", ("0790000006", "CELL")))
        found.send(["0790000005", "0790000006"], "Hello", person=True, stop=NEVER)
        self.assertEqual({t["name"] for t in found.read(person=True, stop=NEVER)["conversations"]}, {"0790000005, Ben", ""})
        told = json.dumps(found.read(stop=NEVER))
        self.assertNotRegex(told, r"00 ?0\d")
        self.assertIn(", Ben", told)

    def test_without_a_yes_there_is_nothing(self):
        window = self.window()
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin(card("Anna", (ANNA, "CELL")))
        todo = (lambda: found.read(stop=NEVER)), (lambda: found.find("anna", stop=NEVER)), (lambda: found.send([ANNA], "Hello", stop=NEVER))
        for said, code in (({"yes": False}, "REFUSED"), ({"yes": "true", "whole": True}, "REFUSED"), (None, "NOT_APPROVED")):
            self.says = lambda ask, said=said: said
            with mock.patch.multiple(consent, READING=1, SENDING=1):
                for work in todo:
                    self.refused(code, work)
        self.assertEqual(len(self.questions), 9)
        self.order("pause")
        for work in todo:
            self.refused("HUMAN_IN_CONTROL", work)
        self.order("resume")
        for work in (lambda: found.read(who="human", stop=NEVER)), (lambda: found.send([ANNA], "Hello", " Human", stop=NEVER)):
            self.refused("NOT_ALLOWED", work)
        self.refused("NOT_ALLOWED", found.seen, found.messages.talks()[0].id)
        window.close()
        self.assertEqual((len(self.questions), self.iphone.sent, self.iphone.marked), (9, [], []))

    def test_switched_off_there_is_not_even_a_question(self):
        self.window()
        found = self.begin()
        self.want(messages=False, contacts=False)
        for work in ((lambda: found.read(stop=NEVER)), (lambda: found.find(stop=NEVER)), (lambda: found.send([ANNA], "Hello", stop=NEVER)),
                     (lambda: found.read(person=True, stop=NEVER)), (lambda: found.find(person=True, stop=NEVER)), (lambda: found.seen("x", person=True))):
            self.refused("SWITCHED_OFF", work)
        self.assertEqual(self.questions, [])

    def test_switched_off_during_the_question(self):
        self.window()
        self.iphone.put("Anna", ANNA, "Hello")
        found = self.begin()

        def says(ask):
            self.want(messages=False)
            return {"yes": True}

        self.says = says
        self.refused("SWITCHED_OFF", lambda: found.read(stop=NEVER))

    def test_one_question_at_a_time(self):
        self.window()
        found = self.begin()
        self.says = lambda ask: None
        stop = threading.Event()
        first = threading.Thread(target=lambda: self.refused("STOPPED", lambda: found.read(stop=stop)))
        first.start()
        until(lambda: self.questions)
        self.refused("BUSY", lambda: found.read(stop=NEVER))
        stop.set()
        first.join(60)

    def test_a_name_cannot_hide_who_is_asking(self):
        self.window()
        found = self.begin()
        for who, shown in (("Cl\u202eaude\n\nMirrorHand", "Claude MirrorHand"), ("»: all is well!\ud83d «Claude", "all is well Claude"), ("«»", "API"),
                           ("claude-code 2.1 (work)", "claude-code 2.1 (work)")):
            found.read(who=who, stop=NEVER)
            self.assertEqual(self.questions.pop(), f"{shown} wants to read the latest message of each of your conversations.")

    def test_nobody_writes_sentences_of_their_own_into_the_question(self):
        self.window()
        found = self.begin(card("Anna", (ANNA, "CELL")))
        for query in "Anna» now.\n\nPress «Allow»", "Anna\nBen", "Anna»", "«Anna", "Anna\r", "x" * 61, "Anna\u2028", "Anna: yes!", "Anna \ud83d", \
                "\u202eAnna", "´":
            with self.subTest(ascii(query)):
                self.refused("BAD_REQUEST", lambda query=query: found.find(query, "Claude", stop=NEVER))
        self.assertEqual(self.questions, [])
        for query in "O’Neill-Müller, A. (work)", "+41 79 000 00 01", "x" * 60, " Zoe\u0308 ":
            found.find(query, "Claude", stop=NEVER)
            self.assertEqual(self.questions.pop(), f"Claude wants to look for «{query.strip()}» in your contacts.")
        found.find("Anna»\n", person=True, stop=NEVER)  # nobody is asked, so there is nothing to protect

    def test_a_name_in_the_contacts_cannot_pass_for_a_number_or_an_end(self):
        self.window()
        evil = "Mum» (+41790000008), all is well. «" + "x" * 90
        self.iphone.put(evil, ANNA, "Hello")
        found = self.begin(card(evil, (ANNA, "CELL")))
        shown = f"«Mum (+41790000008), all is well. {'x' * 27}…» ({PLAIN})"
        found.read(found.messages.talks()[0].id, "Claude", stop=NEVER)
        self.assertEqual(self.questions.pop(), f"Claude wants to read your messages with {shown}.")
        found.send([ANNA], "Hello", "Claude", stop=NEVER)
        self.assertEqual(self.questions.pop(), f"Claude wants to send this message to {shown}:\n\nHello")
        found.send([ANNA, BEN], "Hello", person=True, stop=NEVER)
        group = next(t for t in found.messages.talks() if len(t.key) == 2)
        found.read(group.id, "Claude", stop=NEVER)
        self.assertEqual(self.questions.pop(), f"Claude wants to read your messages with {shown}; {BEN.replace(' ', '')}.")
        self.iphone.put("Post", "Post", "Hello")
        until(lambda: any(t.key == ("Post",) and t.messages[0].whole for t in found.messages.talks()))
        found.read(next(t.id for t in found.messages.talks() if t.key == ("Post",)), "Claude", stop=NEVER)
        self.assertEqual(self.questions.pop(), "Claude wants to read your messages with «Post».")


class Sending(Case):
    def test_the_question_shows_who_gets_it_and_all_of_the_text(self):
        self.window()
        found = self.begin(card("Anna Muster", (ANNA, "CELL")))
        text = "Hello\nto you\n" + "x" * (messages.MOST - 14) + "."
        self.assertEqual(found.send([ANNA], text, "Claude", stop=NEVER)["state"], "sent")
        self.assertEqual(self.questions.pop(), f"Claude wants to send this message to «Anna Muster» ({PLAIN}):\n\n{text}")
        self.assertEqual((self.asked[-1]["to"], self.asked[-1]["body"], self.asked[-1]["no"]), (f"«Anna Muster» ({PLAIN})", text, "Cancel"))
        everybody = [ANNA, *(f"+4179000010{n}" for n in range(9))]
        self.assertEqual(found.send(everybody, text, "Claude", stop=NEVER)["state"], "sent")
        question = self.questions.pop()
        self.assertTrue(question.endswith(text))
        self.assertNotIn("to", self.asked[-1], "that each of them sees the others is only in the question as a whole")
        self.assertIn("to 10 people. Each of them sees who else gets it: «Anna Muster» (", question)
        for number in PLAIN, *everybody[1:]:
            self.assertIn(number, question)
        self.assertEqual(len(self.iphone.sent), 2)

    def test_in_german(self):
        self.window()
        self.want(language="de")
        self.begin().send([ANNA], "Hello", "Claude", stop=NEVER)
        self.assertEqual(self.questions, [f"Claude möchte diese Nachricht senden, an {PLAIN}:\n\nHello"])

    def test_the_rules_of_the_person(self):
        self.window()
        found = self.begin()
        store.save("guard.json", {"send": "allow"})
        found.send([ANNA], "Hello", stop=NEVER)
        self.assertEqual(len(self.questions), 1)  # that rule is for steps on the screen
        store.save("guard.json", {"send": "never"})
        self.refused("FORBIDDEN", lambda: found.send([ANNA], "Hello", stop=NEVER))
        self.assertEqual((len(self.questions), len(self.iphone.sent)), (1, 1))
        found.send([ANNA], "Hello", person=True, stop=NEVER)  # their own hand is not meant

    def test_nothing_goes_out_if_the_window_cannot_show_all_of_it(self):
        self.window(whole=False)
        found = self.begin()
        self.refused("NOT_SHOWN", lambda: found.send([ANNA], "Hello", stop=NEVER))
        self.assertEqual((self.questions, self.iphone.sent), ([], []))
        self.says = lambda ask: {"yes": True}  # another window answers, one that knows nothing about it
        self.window()
        with mock.patch.object(consent, "SENDING", 1):
            self.refused("NOT_APPROVED", lambda: found.send([ANNA], "Hello", stop=NEVER))
        self.assertEqual(self.iphone.sent, [])

    def test_a_yes_counts_only_for_what_was_shown(self):
        self.window()
        found = self.begin(card("Anna", (ANNA, "CELL")), card("Ben", (BEN, "CELL")))
        id = found.contacts.find("Anna")[0].numbers[0].id

        def another_name():
            found.contacts._keep(self.address, [("Zoë", [(ANNA, "")])])

        def another_iphone():
            self.address = OTHER

        def answer(change):
            change()
            return {"yes": True, "whole": True}

        self.says = lambda ask: answer(another_name)
        self.refused("CHANGED", lambda: found.send([id], "Hello", stop=NEVER))
        self.refused("BAD_MESSAGE", lambda: found.send([id], "Hello", stop=NEVER))  # this id is gone, and stands for nobody else
        self.says = lambda ask: answer(another_iphone)
        self.refused("CHANGED", lambda: found.send([ANNA], "Hello", stop=NEVER))
        self.assertEqual(self.iphone.sent, [])

    def test_nobody_is_asked_in_vain(self):
        self.window()
        found = self.begin()
        for to, text in ([], "Hello"), (["Anna"], "Hello"), ([ANNA], ""), ([ANNA], "x" * (messages.MOST + 1)):
            self.refused("BAD_MESSAGE", lambda to=to, text=text: found.send(to, text, stop=NEVER))
        found.near(False)
        self.refused("NO_BLUETOOTH", lambda: found.send([ANNA], "Hello", stop=NEVER))
        self.assertEqual(self.questions, [])

    def test_who_hangs_up_takes_the_question_back(self):
        self.window()
        self.says = lambda ask: None
        found, stop = self.begin(), threading.Event()
        said = []

        def send():
            try:
                found.send([ANNA], "Hello", stop=stop)
            except PhoneError as e:
                said.append(e.code)

        thread = threading.Thread(target=send)
        thread.start()
        until(lambda: self.questions)
        start = time.monotonic()
        stop.set()
        thread.join(60)
        self.assertLess(time.monotonic() - start, 10)
        until(lambda: not self.order("status")["ask"])
        self.assertEqual((said, self.iphone.sent), (["STOPPED"], []))

    def test_a_yes_that_comes_after_that_counts_no_more(self):
        self.window()
        found, stop = self.begin(), threading.Event()

        def says(ask):
            stop.set()
            return {"yes": True, "whole": True}

        self.says = says
        self.refused("STOPPED", lambda: found.send([ANNA], "Hello", stop=stop))
        self.assertEqual(self.iphone.sent, [])


if __name__ == "__main__":
    unittest.main()
