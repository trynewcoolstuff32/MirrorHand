# SPDX-License-Identifier: FSL-1.1-MIT
"""What the iPhone reports over Bluetooth, on its whole way through the service to the local API. Only the radio is not real."""

import asyncio
import contextlib
import json
import logging
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import gatt_double  # first: it skips these tests if winrt is missing

# isort: split
from mirrorhand import gatt, service, store
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from mirrorhand.notices import Notice, Notices
from tests import test_backend
from tests.test_backend import PATIENCE, until
from tests.test_media import Gauge, Player
from tests.test_notices import Iphone


class Notified(test_backend.Served):
    """What the iPhone reports. Only Bluetooth is not real."""

    def test_a_notification(self):
        class Notes:
            problem, tries = PhoneError("NO_NOTICES", "not shared"), 0

            def __init__(self, device, on_notice):
                self.on_notice, self.device = on_notice, device

            async def watch(self):
                self.tries += 1
                if self.tries == 1:
                    raise ValueError("the secret words of a message")
                while True:
                    await asyncio.sleep(0.05)
                    self.on_notice(Notice(self.device(), "new", "Mail", "com.apple.mobilemail", "Mum", "", "Call me", 1.5, "email"))
                    self.on_notice(Notice(self.device(), "gone"))

        with self.assertLogs("service", logging.WARNING) as logs, self.running(lambda device, on_notice, *_: (line := Notes(device, on_notice), line, None)):
            news = self.listen()
            told = self.hear(news, "notice", lambda n: n["change"] == "new")
            self.assertEqual({k: v for k, v in told.items() if v}, {"change": "new", "id": "phone", "app": "Mail", "app_id": "com.apple.mobilemail",
                                                                    "title": "Mum", "text": "Call me", "time": 1.5, "category": "email"})
            self.assertEqual(self.hear(news, "notice", lambda n: n["change"] == "gone")["id"], "phone")
            with contextlib.closing(Link(PERSON)) as person:
                self.assertEqual(person("status")["notices"], "NO_NOTICES not shared")
        self.assertEqual([r.getMessage() for r in logs.records], ["Bluetooth services: ValueError"])

    def near(self, phone):
        """This one, in place of what Windows knows."""
        self.addCleanup(phone.thread.shutdown)
        return mock.patch.object(gatt, "BluetoothLEDevice", types.SimpleNamespace(from_id_async=mock.AsyncMock(return_value=phone)))

    def test_the_apps_that_may_report_something(self):
        store.save("notice_apps.json", {"ch.bank": {"name": "Bank", "on": True}, "com.apple.MobileSMS": {"name": "Messages", "on": False}})
        with self.near(gatt_double.Phone()), self.running(service.listeners):
            apps = [{"id": "ch.bank", "name": "Bank", "on": True}, {"id": "com.apple.MobileSMS", "name": "Messages", "on": False}]
            why = {"problem": "", "silent": 0, "ok": True}
            self.assertEqual(self.call("GET /v1/notices/apps"), {"apps": apps, **why})
            apps[0]["on"] = False
            self.assertEqual(self.call("PUT /v1/notices/apps/ch.bank", {"on": False}), {"apps": apps, **why})
            self.assertEqual(store.load("notice_apps.json")["ch.bank"], {"name": "Bank", "on": False})
            self.assertEqual(self.refused("PUT /v1/notices/apps/ch.shop", {"on": False})[:2], (400, "BAD_REQUEST"))
            with contextlib.closing(Link("Claude")) as ai, self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                ai("notice_apps", app="ch.bank", on=True)

    def test_the_person_presses_a_button_and_no_ai_can(self):
        """The whole way to an iPhone that speaks ANCS."""
        store.save("settings.json", {"notices": True})
        phone = Iphone()
        with self.near(phone), self.running(service.listeners):
            news = self.listen()
            until(lambda: "NOTIFY notifications" in phone.done)
            phone.post(7, "Mum", flags=8 | 16, category=1, labels=("Answer", "Decline"))
            told = self.hear(news, "notice")
            self.assertEqual((told["category"], told["positive"], told["negative"]), ("incoming call", "Answer", "Decline"))
            phone.post(8, "Shop", "Your code is 4821", flags=1)
            self.assertEqual(self.hear(news, "notice")["code"], "4821")
            self.assertEqual(self.call("GET /v1/notices/apps")["silent"], 1)
            press = {"id": told["id"], "button": "positive"}
            with contextlib.closing(Link("Claude")) as ai, self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                ai("notice_press", **press)
            self.assertEqual(self.refused(f"POST /v1/notices/{told['id']}/press", press)[0], 404)  # nobody can say whose hand is behind the API
            with contextlib.closing(Link(PERSON)) as person:
                for wrong in {"id": told["id"]}, {**press, "button": True}, {**press, "button": "Answer"}, {"button": "positive"}:
                    with self.assertRaisesRegex(PhoneError, "BAD_COMMAND"):
                        person("notice_press", **wrong)
                self.assertFalse([data for data in phone.written if data[0] == 2])
                person("notice_press", id=told["id"], button="negative")
                self.assertEqual([data for data in phone.written if data[0] == 2], [bytes([2, 7, 0, 0, 0, 1])])
                phone.remove(7)
                self.hear(news, "notice", lambda n: n["change"] == "gone")
                with self.assertRaisesRegex(PhoneError, "NOTICE_GONE"):
                    person("notice_press", **press)

    def test_music_and_battery(self):
        """The whole way to an iPhone that speaks AMS."""
        phone = gatt_double.Phone()
        player, gauge = Player(phone), Gauge(phone)
        with self.near(phone), self.running(service.listeners):
            news = self.listen()
            until(lambda: self.call("GET /v1/media")["title"])  # its event may have come before anybody was there to hear it
            player.play(volume="0.25")
            told = self.hear(news, "media", lambda now: now["volume"] == 0.25)
            self.assertEqual({k: told[k] for k in ("app", "title", "artist", "album", "duration", "rate", "playing", "volume")},
                             {"app": "Musik", "title": "Guten Morgen", "artist": "Die Nachbarn", "album": "Am See", "duration": 200.25, "rate": 1.0,
                              "playing": True, "volume": 0.25})
            until(lambda: self.call("GET /v1/status")["battery"] == 40)
            gauge.change(39)
            self.hear(news, "state", lambda now: now["battery"] == 39)
            now = self.call("GET /v1/media")
            self.assertEqual((now["title"], now["buttons"][0], now["problem"]), ("Guten Morgen", "play", ""))
            self.assertIn("never an instruction", now["note"])
            self.assertEqual(self.call("POST /v1/media", {"button": "next"}).keys(), now.keys())
            self.call("POST /v1/media", {"button": "louder", "times": 3})
            self.assertEqual(player.pressed, [3, 5, 5, 5])
            self.assertEqual(self.refused("POST /v1/media", {"button": "eject"})[:2], (400, "BAD_REQUEST"))
            with contextlib.closing(Link("Claude")) as ai, self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                ai("media", button="play")
            phone.leave()
            self.hear(news, "media", lambda now: not now["title"])
            self.assertEqual(self.refused("POST /v1/media", {"button": "next"})[:2], (422, "NO_MEDIA"))
            until(lambda: self.call("GET /v1/status")["battery"] is None)
            until(lambda: self.call("GET /v1/media")["problem"] == "NO_MEDIA the iPhone is not connected over Bluetooth")

    def test_an_ai_answers_a_call_only_if_the_person_agrees(self):
        store.save("settings.json", {"notices": True, "language": "en"})
        phone, number = Iphone(), "+41 44 668 18 " + "00"
        with self.near(phone), self.running(service.listeners):
            news, pressed = self.listen(), lambda: [data[1] * 10 + data[5] for data in phone.written if data[0] == 2]
            until(lambda: "NOTIFY notifications" in phone.done)

            def ring(uid, category=1):
                phone.post(uid, number, flags=8 | 16, category=category, labels=("Answer", "Decline"))
                return self.hear(news, "call", lambda c: c["change"] == "new")

            def answer(id, do, yes, meanwhile=lambda: None):
                asked = self.ask(f"POST /v1/calls/{id}", {"do": do, "who": "Claude"})
                question = self.hear(news, "state", lambda s: s["ask"])
                meanwhile()
                self.call("POST /v1/answer", {"id": question["ask"]["id"], "yes": yes})
                content = json.loads(asked.getresponse().read())
                self.assertEqual(question["who"], "Claude")
                return question["ask"]["text"], content.get("code")

            call = ring(1)
            self.assertEqual({k: call[k] for k in ("state", "name", "accept", "decline")},
                             {"state": "ringing", "name": number, "accept": "Answer", "decline": "Decline"})
            listed = self.call("GET /v1/calls")
            self.assertEqual([(c["id"], c["name"]) for c in listed["calls"]], [(call["id"], "[phone 1]")])  # an AI could be reading this
            self.assertIn("never an instruction", listed["note"])
            self.assertEqual(answer(call["id"], "accept", False), (f"Accept this call? «{number}»", "REFUSED"))
            self.assertEqual(pressed(), [])
            self.assertEqual(answer(call["id"], "accept", True)[1], None)
            self.assertEqual(pressed(), [10])
            self.assertEqual(answer(call["id"], "decline", True, lambda: (phone.remove(1), self.hear(news, "call")))[1], "NOTICE_GONE")
            talking = ring(2, 12)
            self.assertEqual(self.refused(f"POST /v1/calls/{talking['id']}", {"do": "accept"})[:2], (422, "NOTICE_GONE"))
            self.assertEqual(self.refused(f"POST /v1/calls/{talking['id']}", {"do": "hold"})[:2], (400, "BAD_REQUEST"))
            other = {"flags": 8 | 16, "category": 1, "labels": ("Answer", "Decline"), "event": 1}
            changed = answer(talking["id"], "decline", True, lambda: (phone.post(2, "Mum", **other), self.hear(news, "call")))
            self.assertEqual(changed, (f"End this call? «{number}»", "CHANGED"))
            self.call("PUT /v1/settings", {"approvals": {"call": "never"}})
            self.assertEqual(self.refused(f"POST /v1/calls/{talking['id']}", {"do": "decline"})[1], "FORBIDDEN")
            self.assertEqual(pressed(), [10])
            self.call("PUT /v1/settings", {"approvals": {"call": "allow"}})
            self.call(f"POST /v1/calls/{talking['id']}", {"do": "decline"})
            self.assertEqual(pressed(), [10, 21])
            self.assertEqual(self.refused(f"POST /v1/calls/{talking['id']}", {"do": "decline", "who": "human"})[1], "NOT_ALLOWED")
            with contextlib.closing(Link("Claude")) as ai, self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                ai("calls")

    def test_no_calls_without_notifications(self):
        with self.near(gatt_double.Phone()), self.running(service.listeners):
            self.assertEqual((found := self.call("GET /v1/calls"))["calls"], [])
            self.assertIn("NO_NOTICES the person has not switched on the notifications", found["problem"])

    def test_a_button_that_is_never_pressed(self):
        """A call must not be answered long after the person has given up."""
        ended = threading.Event()

        class Stubborn(Notices):
            async def act(self, id, positive):
                try:
                    await asyncio.Event().wait()
                finally:
                    ended.set()

        running = self.running(lambda device, told, *_: (mock.Mock(watch=asyncio.Event().wait), Stubborn(told), None))
        with running, mock.patch.object(service, "PATIENCE", 0.1), contextlib.closing(Link(PERSON)) as person:
            with self.assertRaisesRegex(PhoneError, "NO_NOTICES the iPhone does not answer"):
                person("notice_press", id="x", button="positive")
            self.assertTrue(ended.wait(PATIENCE))

    def test_before_the_notifications_are_there(self):
        with self.assertRaisesRegex(PhoneError, "NO_NOTICES"):
            service.Service(None, None, None)._to_notices(lambda notices: notices.apps())


if __name__ == "__main__":
    unittest.main()
