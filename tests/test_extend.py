# SPDX-License-Identifier: FSL-1.1-MIT
"""The extra screen from the button to the way back: real server, real connections. In place of the iPhone, of Edge and of the
desktop there are doubles, so nothing is shown, touched or recorded. tests/test_extend_page.py has the real page in a real browser."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "brand")]

import draw
import numpy as np
import share_double
from PIL import Image
from share_double import Iphone, Web

from mirrorhand import bridge, desktop, extend, find, qr, share, store
from mirrorhand.desktop import Source
from mirrorhand.extend import Extend, sign
from mirrorhand.model import PhoneError

HERE = "127.0.0.1"
DESKTOP, LETTER, EXTRA = Source("screen", 0, "Entire screen", 2880, 1800), Source("window", 77, "Letter", 900, 700), Source("extra", 3, "Screen 2", 2778, 1284)
OFFER = "v=0\r\nan offer\r\n"
OPEN = 'open "PC Screen"'  # from the Home Screen


def clock(ago=0.0):
    """What the page sends along: its own time in ms."""
    return (time.time() - ago) * 1000


class Cast:
    """In place of Edge. all: every one that was started."""

    all, problem = [], None

    def __init__(self, source, heard, gone):
        self.source, self.heard, self.gone = source, heard, gone
        self.said, self.offers, self.stopped = [], [], threading.Event()
        Cast.all.append(self)

    def answer(self, offer, viewer, here):
        if Cast.problem:
            raise Cast.problem
        self.offers.append((offer, viewer, here))
        return "v=0\r\nan answer\r\n"

    def say(self, message):
        self.said.append(message)

    def stop(self):
        self.stopped.set()


class Hands:
    """In place of the desktop: keeps what it was told."""

    def __init__(self, source):
        self.done, self.held = [], 0

    def touch(self, kind, spots, late):
        self.done.append(("pen" if kind == desktop.PEN else "touch", spots, late > desktop.LATE))

    def hold(self):
        self.held += 1

    def __getattr__(self, name):  # release, write, key
        return lambda *values: self.done.append((name, *values))


class Page(share_double.Page):
    """What extend.html does, done by a program. Through the encrypted connection it speaks with the double of Edge."""

    kind = "extend"

    def __init__(self, url, phone, address=HERE):
        place, _, self.key = url.partition("#")
        self.web, self.phone, self.replies = Web(place, address), phone, []
        if self.web.ask("GET", "")[0] != 200:
            raise ConnectionError(url)
        self.connect()

    def connect(self, offer=OFFER, key=None):
        number = self.web.json("number", {})["number"]
        self.replies.append(self.web.json("connect", {"number": number, "offer": offer, "proof": sign(key or self.key, f"page {number} {offer}")}))
        self.number = number
        return self.replies[-1]

    def say(self, *message):
        Cast.all[-1].heard(json.dumps(message))

    def report(self, event):
        self.say(event)

    def alive(self):
        self.say("alive", clock())


class Phone(Iphone):
    def load(self, url):
        self.url = url
        self.tabs[-1] = Page(url, self) if self.loads else "Safari cannot open the page"


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        home = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": folder.name})
        home.start()
        self.addCleanup(home.stop)
        Cast.all, Cast.problem = [], None
        for what, value in ((desktop, {"sources": lambda: [DESKTOP, LETTER, EXTRA]}), (share, {"OPEN_TIME": 0.3}), (extend, {"TICK": 0.01, "LINGER": 0.05})):
            for name, new in value.items():
                patch = mock.patch.object(what, name, new)
                patch.start()
                self.addCleanup(patch.stop)
        for name in "fit", "restore", "Key", "to_front", "placement":
            patch = mock.patch.object(desktop, name)
            setattr(self, name.lower(), patch.start())
            self.addCleanup(patch.stop)
        self.placement.side_effect = lambda source: "its old place" if source.kind == "window" else None
        self.key.return_value.NAME, self.key.return_value.works = "Ctrl+Alt+Esc", True
        self.phone, self.states, self.stops = Phone(), [], []
        self.extend = Extend(self.with_phone, self.states.append, host=HERE, cast=Cast, hands=Hands)
        self.addCleanup(self.extend.stop)

    @contextlib.contextmanager
    def with_phone(self, stop=None):
        """As exchange.py has it."""
        if not self.phone:
            raise PhoneError("NOT_RUNNING", "MirrorHand is not running")
        self.stops.append(stop)
        yield self.phone

    def until(self, condition, seconds=5.0):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, self.extend.state())
            time.sleep(0.005)

    def step(self, name):
        self.until(lambda: self.extend.state()["step"] == name)

    def told(self, step):
        """Waits until the app has heard of it."""
        self.until(lambda: self.states and self.states[-1]["step"] == step)

    def closed(self):
        """Whether nobody listens at the address any more. For a moment the page still learns that it is over."""
        with contextlib.suppress(OSError):
            while Web(self.phone.url.partition("#")[0]).ask("POST", "number", {})[0] == 404:
                time.sleep(0.01)
            return False
        return True

    @property
    def page(self):
        return self.phone.page

    @property
    def hands(self):
        return self.extend._session._hands.done

    def live(self, source="desktop", control=True):
        self.extend.start(source)
        self.extend.allow(control)
        self.page.connect()
        self.page.say("size", 808, 381)
        self.page.alive()
        self.page.say("live")
        self.step("live")


class Switching(Case):
    def test_from_the_button_to_the_picture_and_back(self):
        state = self.extend.start("desktop")
        self.assertEqual((self.states[0]["step"], state["step"]), ("opening", "asks"))
        self.assertEqual((state["source"]["id"], state["viewer"], state["control"], state["key"]), ("screen:0", HERE, False, "Ctrl+Alt+Esc"))
        self.assertEqual(self.phone.apps[0], "Safari")
        self.assertEqual(self.page.replies, [{"asks": True}])
        self.told("asks")
        self.assertEqual(self.extend.allow(control=True)["step"], "connecting")
        self.told("connecting")
        reply = self.page.connect()
        self.assertEqual(reply["proof"], sign(self.page.key, f"pc {self.page.number} {reply['answer']}"))
        self.assertEqual(Cast.all[0].offers, [(OFFER, HERE, HERE)])
        self.page.alive()
        self.page.say("live")
        self.told("live")
        state = self.extend.stop()
        self.assertEqual((state["step"], state["problem"], state["source"]), ("off", "", None))
        self.assertEqual((self.phone.apps[0], len(self.phone.tabs)), ("Notes", 1))  # the tab is closed, the app from before is back
        self.assertTrue(Cast.all[0].stopped.wait(5))
        self.assertEqual(Cast.all[0].said[-1], ["over"])
        self.key.return_value.close.assert_called_once()
        self.told("off")
        self.assertTrue(self.closed())

    def test_the_person_on_the_iphone_ends_it(self):
        self.live()
        self.page.say("leave")
        self.step("off")
        self.until(lambda: self.phone.apps[0] == "Notes")

    def test_the_key_on_the_pc_ends_it(self):
        self.live()
        self.key.call_args[0][0]()  # what desktop.Key calls
        self.assertEqual(self.extend.state()["step"], "off")
        self.assertEqual(self.phone.apps[0], "Notes")

    def test_nothing_is_closed_where_the_person_is_by_now(self):
        self.live()
        self.phone.to_front("Mail")
        steps = len(self.phone.steps)
        self.extend.stop()
        self.assertEqual((self.phone.apps[0], len(self.phone.steps)), ("Mail", steps))

    def test_the_iphone_cannot_be_reached_at_the_end(self):
        """The picture ends all the same, only the tab stays open."""
        self.live()
        self.phone = None
        self.assertEqual(self.extend.stop()["step"], "off")

    def test_mirrorhand_itself_ends(self):
        self.live()
        steps, released = len(self.phone.steps), threading.Event()
        with mock.patch.object(Cast, "stop", lambda cast: (time.sleep(0.1), cast.stopped.set())):
            self.assertEqual(self.extend.stop(quick=True)["step"], "off")
        self.assertTrue(Cast.all[0].stopped.is_set())  # it has waited for Edge
        self.assertEqual((self.phone.apps[0], len(self.phone.steps)), ("Safari", steps))
        self.live()
        self.addCleanup(released.set)
        with mock.patch.object(Cast, "stop", lambda cast: released.wait()), mock.patch.object(extend, "QUICK", 0.05):
            self.assertEqual(self.extend.stop(quick=True)["step"], "off")  # but not for ever

    def test_the_page_does_not_open(self):
        self.phone.loads = False
        with self.assertRaisesRegex(PhoneError, "PAGE_NOT_OPENED"):
            self.extend.start()
        self.assertEqual(len([s for s in self.phone.steps if s.startswith("type")]), 2)  # it was tried twice
        self.assertEqual(self.extend.state()["step"], "off")
        self.assertTrue(Cast.all[0].stopped.wait(5))

    def test_ended_while_it_opens(self):
        self.phone.loads = False
        self.phone.hooks["key enter"] = lambda: threading.Thread(target=self.extend.stop).start()
        with mock.patch.object(share, "OPEN_TIME", 30):
            began = time.monotonic()
            self.assertEqual(self.extend.start()["step"], "off")
            self.assertLess(time.monotonic() - began, 5)

    def test_not_a_source(self):
        with self.assertRaisesRegex(PhoneError, "SOURCE_GONE"):
            self.extend.start("window:1")
        self.assertEqual((self.phone.steps, Cast.all), ([], []))

    def test_no_network(self):
        with self.assertRaisesRegex(PhoneError, "NO_NETWORK"):
            Extend(self.with_phone, host="192.0.2.1", cast=Cast, hands=Hands).start()

    def test_edge_is_missing(self):
        def broken(*_):
            raise PhoneError("CAST_FAILED", "Microsoft Edge is not installed")

        screen = Extend(self.with_phone, host=HERE, cast=broken, hands=Hands)
        with self.assertRaisesRegex(PhoneError, "CAST_FAILED"):
            screen.start()
        self.assertEqual(screen.state()["step"], "off")

    def test_only_while_it_is_on(self):
        for call in self.extend.allow, lambda: self.extend.control(True):
            with self.assertRaisesRegex(PhoneError, "EXTEND_OFF"):
                call()
        self.assertEqual(self.extend.stop()["step"], "off")

    def test_what_can_be_shown(self):
        self.assertEqual(self.extend.sources()[1], {"id": "window:77", "kind": "window", "name": "Letter", "width": 900, "height": 700})


class ByHand(Case):
    """For a device that MirrorHand does not operate, such as an iPad."""

    def test_the_person_opens_the_page(self):
        state = self.extend.start(by_hand=True)
        self.assertEqual((state["step"], state["code"]), ("opening", qr.rows(state["address"])))
        self.told("opening")
        page = Page(state["address"], self.phone)
        state = self.extend.state()
        self.assertEqual((state["step"], state["address"], state["code"]), ("asks", "", []))  # nobody else shall come in with it
        self.extend.allow(control=True)
        page.connect()
        page.alive()
        page.say("live")
        self.step("live")
        self.extend.stop()
        self.assertEqual(self.phone.steps, [])  # the iPhone has nothing to do with all of this

    def test_nobody_opens_it(self):
        with mock.patch.object(extend, "LOST", 0.1):
            self.extend.start(by_hand=True)
            self.step("off")


class Sources(Case):
    def test_another_source_for_the_same_page(self):
        self.live()
        self.assertEqual(self.extend.start("extra")["source"]["id"], "extra:3")
        self.assertTrue(Cast.all[0].stopped.wait(5))
        self.assertEqual(Cast.all[1].source, EXTRA)
        self.assertEqual(self.extend.state()["step"], "connecting")
        self.assertIn("answer", self.page.connect())  # nobody is asked again: it is the same device
        self.assertEqual(self.phone.steps.count("open Safari"), 1)

    def test_a_window_takes_the_shape_of_the_iphone(self):
        self.live("window:77")
        self.to_front.assert_called_once_with(LETTER)  # so that Edge finds this one if several have the title
        self.fit.assert_called_once_with(LETTER, 808, 381)
        self.page.say("size", 808, 381)
        self.page.say("size", 390, 763)  # turned
        self.assertEqual([c.args[1:] for c in self.fit.call_args_list], [(808, 381), (390, 763)])
        self.extend.start("window:77")  # chosen once more: nothing changes
        self.assertEqual(len(Cast.all), 1)
        self.extend.stop()
        self.restore.assert_called_once_with(LETTER, "its old place")

    def test_the_next_window_too(self):
        self.live("window:77")
        self.extend.start("desktop")
        self.restore.assert_called_once()
        self.extend.start("window:77")
        self.assertEqual(self.fit.call_count, 2)

    def test_the_window_is_closed(self):
        self.live("window:77")
        Cast.all[0].gone("SOURCE_GONE")
        self.step("off")
        self.assertEqual(self.extend.state()["problem"], "SOURCE_GONE")

    def test_the_window_from_before_is_closed(self):
        self.live("window:77")
        self.extend.start("desktop")
        Cast.all[0].gone("SOURCE_GONE")
        self.assertFalse(self.extend._session.over)
        self.assertEqual(self.extend.state()["step"], "connecting")

    def test_edge_cannot_record(self):
        Cast.problem = PhoneError("CAST_FAILED", "why")
        self.extend.start()
        self.extend.allow()
        self.assertEqual(self.page.connect(), {})
        self.step("off")
        self.assertEqual(self.extend.state()["problem"], "CAST_FAILED why")
        self.assertEqual(self.extend.start()["problem"], "")  # at once, while the last one may still be cleaning up
        self.assertEqual(self.extend.state()["step"], "asks")

    def test_edge_does_not_start_for_the_next_one(self):
        self.live()
        with (mock.patch.object(self.extend._session, "_make_cast", side_effect=PhoneError("CAST_FAILED", "no memory")),
              self.assertRaisesRegex(PhoneError, "CAST_FAILED")):
            self.extend.start("extra")
        state = self.extend.state()
        self.assertEqual((state["step"], state["source"]["id"]), ("live", "screen:0"))
        self.assertFalse(Cast.all[0].stopped.is_set())

    def test_the_page_connects_while_the_source_changes(self):
        self.extend.start()
        self.extend.allow()

        def answer(*_):
            self.extend.start("extra")
            raise PhoneError("CAST_FAILED", "Edge has ended")  # that one was no longer needed

        with mock.patch.object(Cast.all[0], "answer", answer):
            self.assertEqual(self.page.connect(), {})  # it asks again
        self.assertIn("answer", self.page.connect())
        self.assertEqual(self.extend.state()["source"]["id"], "extra:3")

    def test_ended_while_the_source_changes(self):
        self.live()
        session = self.extend._session
        session.close()
        session.show(LETTER)
        self.assertEqual((session.source, len(Cast.all)), (DESKTOP, 1))


class Fingers(Case):
    def test_are_let_go_before_anything_that_takes_time(self):
        """Edge may need longer to start or to listen than Windows waits for news of a finger. Then Windows would lift it with a click."""
        self.live()
        before, seen = self.hands, []

        class Slow(Cast):
            def __init__(self, *values):
                seen.append(before[-1])
                super().__init__(*values)

        self.page.say("touch", clock(), [[1, .5, .5]])
        with mock.patch.object(self.extend._session, "_make_cast", Slow):
            self.extend.start("window:77")
        self.page.connect()
        self.page.alive()
        self.page.say("touch", clock(), [[2, .5, .5]])
        now = self.hands
        self.assertEqual(now[-1][0], "touch")
        with mock.patch.object(Cast, "say", lambda cast, message: seen.append(now[-1])):
            self.extend.stop()
        self.assertEqual(seen, [("release",), ("release",)])

    def test_the_app_makes_a_mistake(self):
        """The thread that tells it about changes also looks after the fingers."""
        self.live()
        with mock.patch.object(self.extend, "_changed", mock.Mock(side_effect=RuntimeError)), self.assertLogs("extend", "ERROR"):
            self.page.say("hidden")
            self.extend._session._seen = time.monotonic() - 10
            self.step("lost")
            held = self.extend._session._hands.held
            self.until(lambda: self.extend._session._hands.held > held + 5)

    def test_only_if_the_person_at_the_pc_has_turned_it_on(self):
        self.live(control=False)
        messages = (["touch", clock(), [[1, 0.5, 0.25]], False], ["pen", clock(), [[7, 0.1, 0.2, 0.3, 4, 5]]], ["text", "hello"], ["key", "enter", ["ctrl"]])
        for message in messages:
            self.page.say(*message)
        self.assertEqual(self.hands, [("release",)])
        self.assertTrue(self.extend.control(True)["control"])
        self.assertEqual(Cast.all[0].said[-1], ["control", True])
        for message in messages:
            self.page.say(*message)
        self.assertEqual(self.hands[1:], [
            ("touch", {1: (0.5, 0.25)}, False), ("pen", {7: (0.1, 0.2, 0.3, 4, 5)}, False), ("write", "hello"), ("key", "enter", ["ctrl"]),
        ])
        self.page.say("pen", clock(), [], True)
        self.assertEqual(self.hands[-1], ("pen", {}, True))
        self.assertFalse(self.extend.control(False)["control"])
        self.assertEqual(self.hands[-1], ("release",))
        self.page.say(*messages[0])
        self.assertEqual(self.hands[-1], ("release",))

    def test_what_arrives_too_late_does_not_count(self):
        """After a break in the Wi-Fi the PC gets all the attempts to click at once, and by then something else may be there."""
        self.live()
        for ago, cancelled in ((0.0, False), (0.9, True), (0.0, False)):
            self.page.say("touch", clock(ago), [[1, 0.5, 0.5]])
            self.page.say("pen", clock(ago), [[1, 0.5, 0.5, 1, 0, 0]])
            self.assertEqual([done[2] for done in self.hands[-2:]], [cancelled, cancelled], ago)
        for _ in range(10):  # somebody has set the clock of the iPhone back
            self.page.say("alive", clock(3600))
        self.page.say("touch", clock(3600), [])
        self.assertEqual(self.hands[-1], ("touch", {}, False))

    def test_a_finger_does_not_slip_into_the_next_source(self):
        self.live()
        first = Cast.all[0]
        self.extend.start("extra")
        first.heard(json.dumps(["touch", clock(), [[1, 0.5, 0.5]]]))  # the page still has the picture from before
        self.assertEqual(self.hands, [])
        self.page.alive()
        self.page.say("touch", clock(), [[2, 0.5, 0.5]])
        self.assertEqual(self.hands, [("touch", {2: (0.5, 0.5)}, False)])

    def test_the_hands_hear_that_time_goes_by(self):
        self.live()
        hands = self.extend._session._hands
        self.until(lambda: hands.held > 5)

    def test_nothing_before_the_answer_and_nothing_after_the_end(self):
        self.extend.start()
        session, hands = self.extend._session, self.extend._session._hands
        self.page.alive()
        self.page.say("touch", clock(), [[1, 0.5, 0.5]])
        self.assertEqual(hands.done, [])
        self.extend.allow(control=True)
        page = self.page
        self.extend.stop()
        page.say("touch", clock(), [[1, 0.5, 0.5]])
        page.say("size", 1, 2)
        page.say("hidden")
        session.steer(True)
        self.assertEqual(set(hands.done), {("release",)})

    def test_messages_that_are_no_use(self):
        self.live()
        before = list(self.hands)
        with self.assertLogs("extend", "WARNING") as logged:
            for text in ("", "[", "[]", "{}", "7", '["touch"]', '["touch", 5]', '["touch", 5, 5]', '["touch", 5, [[1, 2]]]', '["touch", 5, [["a", 0, 0]]]',
                         '["touch", "secret", []]', '["pen", 5, [1]]', '["pen", 5, [[1, 2]]]', '["alive"]', '["alive", "a"]', '["size", "a", 1]',
                         '["size", Infinity, 1]', '["text"]', '["key"]', "[" * 50_000):
                Cast.all[0].heard(text)
        self.assertEqual(self.hands, before)
        self.assertNotIn("secret", "".join(logged.output))
        self.page.say("unknown", 1)
        self.page.say("__init__")
        self.page.say("_drop")
        self.assertEqual(self.extend.state()["step"], "live")

    def test_a_key_that_does_not_exist(self):
        self.live()
        hands = desktop.Hands(DESKTOP)
        with mock.patch.object(self.extend._session, "_hands", hands), self.assertLogs("extend", "WARNING") as logged:
            for name in "eject", ["enter"]:
                self.extend._session.heard(json.dumps(["key", name]), hands)
        self.assertEqual(len(logged.output), 2)


class Watching(Case):
    def test_a_break_and_the_way_back(self):
        with mock.patch.object(extend, "QUIET", 0.1):
            self.extend.start()
            self.extend.allow(True)
            self.page.connect()
            self.page.say("live")
            self.step("lost")
            self.page.alive()
            self.step("live")
            self.assertEqual(self.extend._session.visible, True)

    def test_going_to_another_app_lets_go(self):
        self.live()
        self.phone.to_front("Mail")
        self.assertEqual(self.hands[-1], ("release",))
        self.assertFalse(self.extend._session.visible)

    def test_ends_if_nobody_comes_back(self):
        with mock.patch.object(extend, "QUIET", 0.05), mock.patch.object(extend, "LOST", 0.2):
            self.live()
            self.step("off")

    def test_ends_if_nobody_answers(self):
        with mock.patch.object(extend, "ASKING", 0.2):
            self.extend.start()
            self.step("off")
        self.until(lambda: self.phone.apps[0] == "Notes")

    def test_ends_if_the_page_never_connects(self):
        with mock.patch.object(extend, "LOST", 0.2):
            self.extend.start()
            self.extend.allow()
            self.step("off")


class HomeScreen(Case):
    """iOS opens a page from there without any bars, but always at the same address."""

    def known(self):
        """After a first session in which the page was opened from there. -> the lasting address"""
        self.live()
        addresses = next(m for m in Cast.all[-1].said if m[0] == "home")[1]
        self.assertRegex(addresses[0], "^http://[a-z0-9-]+[.]local:[0-9]+/[0-9a-f]{24}/#[0-9a-f]{32}$")
        self.assertEqual(addresses[1].partition(":")[0], "http")
        self.assertNotIn(self.page.key, addresses[1])  # that one is good for one session
        self.page.say("home")
        self.page.say("home")
        self.extend.stop()
        self.phone.steps.clear()
        self.phone.pages["PC Screen"] = "Screen of the PC"
        return addresses[1]

    def test_a_known_device_comes_back_without_a_question(self):
        address = self.known()
        self.phone.hooks[OPEN] = lambda: Page(address, self.phone)
        state = self.extend.start()
        self.assertEqual((state["step"], state["control"]), ("connecting", False))  # it may watch. Its fingers are off until the person turns them on
        self.assertEqual(self.phone.steps, [OPEN])
        self.assertEqual(len(Cast.all[-1].offers), 1)

    def test_it_was_deleted_there(self):
        self.known()

        def gone():
            raise PhoneError("NOT_FOUND", "no app «PC Screen»")

        self.phone.hooks[OPEN] = gone
        self.assertEqual(self.extend.start()["step"], "asks")  # over Safari, with a new key
        self.assertEqual(self.phone.steps[:2], [OPEN, "open Safari"])

    def test_the_call_is_cancelled(self):
        """Then Safari must not be opened any more."""
        self.known()

        def cancelled():
            raise PhoneError("STOPPED", "the call was cancelled")

        self.phone.hooks[OPEN], hung_up = cancelled, threading.Event()
        with self.assertRaisesRegex(PhoneError, "STOPPED"):
            self.extend.start(stop=hung_up)
        self.assertEqual((self.phone.steps, self.stops[-1], self.extend.state()["step"]), ([OPEN], hung_up, "off"))

    def test_the_shortcut_has_another_name(self):
        """Otherwise the search of the iPhone would find one of them for the other."""
        self.assertLess(max(find.likeness(bridge.NAME, extend.TITLE), find.likeness(extend.TITLE, bridge.NAME)), find.WORDS)

    def test_it_opens_but_does_not_find_this_pc(self):
        self.known()
        self.assertEqual(self.extend.start()["step"], "asks")
        self.assertEqual(self.phone.steps[:2], [OPEN, "open Safari"])

    def test_nothing_is_kept_without_a_yes(self):
        self.extend.start()
        self.extend.stop()
        self.assertIsNone(store.load(extend.HOME))

    def test_the_devices_are_forgotten(self):
        self.assertFalse(self.extend.remembers())
        address = self.known()
        self.assertTrue(self.extend.remembers())
        self.phone.hooks[OPEN] = lambda: Page(address, self.phone)
        self.phone.tabs *= 2  # the double also closes one if the page was not in Safari
        self.assertEqual(self.extend.start()["step"], "connecting")
        self.assertEqual(self.extend.forget()["step"], "off")  # the one that is here has the key too
        self.assertFalse(self.extend.remembers())
        self.phone.steps.clear()
        self.assertEqual(self.extend.start()["step"], "asks")
        self.assertNotIn(OPEN, self.phone.steps)
        self.assertNotIn(address.partition("#")[2], str(store.load(extend.HOME)))

    def test_a_late_word_of_the_page_does_not_bring_it_back(self):
        self.live()
        session = self.extend._session
        self.extend.forget()
        session.heard(json.dumps(["home"]), None)
        self.assertFalse(self.extend.remembers())

    def test_forgetting_fails(self):
        """The person has to know that the devices can still come back."""
        self.known()
        with mock.patch.object(store, "save", side_effect=PermissionError(13, "Permission denied")), self.assertRaisesRegex(PhoneError, "SETTINGS_BUSY"):
            self.extend.forget()
        self.assertTrue(self.extend.remembers())

    def test_another_program_has_the_port(self):
        self.known()
        self.assertTrue(self.closed())
        with share.Server(HERE, None, store.load(extend.HOME)["port"]):
            self.live()
        self.assertEqual([m[0] for m in Cast.all[-1].said if m[0] == "home"], [])  # that address would lead nowhere now
        self.extend.stop()

    def test_the_file_is_damaged_or_cannot_be_written(self):
        for content in ([], {"port": "80"}, {"port": 1, "secret": "a", "key": 5, "used": True}):
            store.save(extend.HOME, content)
            self.assertEqual({"port": 0, "used": False}, {name: extend._home()[name] for name in ("port", "used")})
        store.save(extend.HOME, {"port": 99_999, "secret": "a", "key": "b", "used": False})
        self.live()
        self.extend.stop()
        with mock.patch.object(store, "save", side_effect=OSError(28, "no space")):
            self.live()


class Strangers(Case):
    def start(self):
        self.extend.start()
        self.page.connect()

    def test_without_the_key_nobody_gets_in(self):
        self.phone.loads = False
        with contextlib.suppress(PhoneError), mock.patch.object(share, "OPEN_TIME", 0.01):
            session = extend.Session(DESKTOP, lambda: None, lambda _: None, host=HERE, cast=Cast, hands=Hands)
        self.addCleanup(session.close)
        with self.assertRaises(ConnectionError):  # it knows the address, as anybody would who listens in the Wi-Fi
            Page(session.url.partition("#")[0] + "#" + "0" * 32, self.phone)
        self.assertFalse(session.ready.is_set())
        self.assertIsNone(session.guest)
        page = Page(session.url, self.phone)  # and it has not taken the place of the right device
        self.assertEqual(page.replies, [{"asks": True}])

    def test_nothing_can_be_repeated_or_changed(self):
        self.start()
        page = self.page

        def ask(**changed):
            number = page.web.json("number", {})["number"]
            asked = {"number": number, "offer": OFFER, "proof": sign(page.key, f"page {number} {OFFER}"), **changed}
            return page.web.ask("POST", "connect", asked)[0], page.web.ask("POST", "connect", asked)[0]

        self.assertEqual(ask(), (200, 404))  # nobody can send it once more
        for wrong in ({"offer": OFFER + "a=x\r\n"}, {"number": page.number}, {"proof": "ü"}, {"proof": ""}):
            self.assertEqual(ask(**wrong), (404, 404), wrong)

    def test_one_device_only(self):
        self.start()
        other = Web(self.phone.url.partition("#")[0], "127.0.0.2")
        with self.assertRaises(OSError):
            other.ask("GET", "")

    def test_no_request_beyond_the_four(self):
        self.start()
        web = self.page.web
        refused = (
            ("GET", "number", None, 404), ("GET", "state", None, 404), ("GET", "../x/", None, 404), ("PUT", "up/0/0", "x", 404),
            ("POST", "event", {"name": "alive"}, 404), ("POST", "connect", {}, 400), ("POST", "connect", {"number": 1, "offer": 2, "proof": 3}, 400),
            ("POST", "connect", "[", 400), ("POST", "connect", "x" * 70_000, 400),
        )
        for method, path, body, code in refused:
            with self.subTest(method=method, path=path, body=str(body)[:20]):
                self.assertEqual(web.ask(method, path, body)[0], code)
        status, headers, content = web.ask("GET", "")
        self.assertEqual((status, headers["Cache-Control"], headers["Referrer-Policy"]), (200, "no-store", "no-referrer"))
        self.assertIn("default-src 'none'; script-src 'nonce-", headers["Content-Security-Policy"])
        self.assertNotIn(b"{nonce}", content)

    def test_the_icon_for_the_home_screen(self):
        """As brand/draw.py draws the symbol, without rounded corners: iOS cuts them itself."""
        self.start()
        status, headers, content = self.page.web.ask("GET", "icon.png")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        with Image.open(io.BytesIO(content)) as icon:
            shown = np.asarray(icon, int)
        size, line, space, middle = 180, 11, 22, 24
        at, (low, high) = np.add.outer(np.arange(size), np.arange(size))[..., None] / (2 * size - 2), (np.array(draw.rgb(draw.DEEP[k])) for k in ("from", "to"))
        drawn, first = low + (high - low) * at, (size - 4 * line - 2 * space - middle) / 2
        for (place, edge, radius), colour, dense in zip(draw.squares(line, space, middle), ("back", "front"), (.1, .22), strict=True):
            outer, pane, inner = (draw.cover(size, first + place + d, edge - 2 * d, radius - d)[..., None] for d in (-line / 2, 0, line / 2))
            for covered, paint in ((pane * dense, "#FFFFFF"), (outer - inner, draw.DEEP[colour])):
                drawn = drawn + (np.array(draw.rgb(paint)) - drawn) * covered
        self.assertLessEqual(abs(shown - drawn).max(), 1)

    def test_the_proof_is_the_usual_one(self):
        self.assertEqual(sign("Jefe", "what do ya want for nothing?"), "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")  # RFC 4231


if __name__ == "__main__":
    unittest.main()
