# SPDX-License-Identifier: FSL-1.1-MIT
"""One AI at work on the drawn iPhone, with everything around a step: what is done, who may what, what stays private, how it ends.

Link, control port, hands, pictures and recognition are real. The time is that of tests/clock.py, so a minute of waiting costs nothing.
"""

import asyncio
import json
import shutil
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import guard, session, skills, store
from mirrorhand.frames import LOST
from mirrorhand.link import Link
from mirrorhand.model import PhoneError
from mirrorhand.network import Net
from mirrorhand.session import Session
from mirrorhand.steps import parse
from tests import iphone
from tests.clock import Clock
from tests.stand import Stand

NUMBER, MAIL = "+41 79 000 01 23", "anna@example.com"  # on the page «Contacts» of the drawn iPhone


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clock = Clock()
        cls.enterClassContext(cls.clock.rules(session, skills))
        cls.stand = Stand(clock=cls.clock)
        cls.addClassCleanup(cls.stand.close)
        cls.person = cls.stand.person()
        cls.addClassCleanup(cls.person.close)
        cls.enterClassContext(cls.clock.takes(0.08))

    def setUp(self):
        self.iphone = self.stand.iphone
        self.iphone.reset()
        self.person.say("resume")
        self.clock.sleep(1)
        self.session, self.stop = self.begin(), None

    def begin(self):
        link = Link("Claude")
        out = Session("Claude", phone=self.stand.phone(link=link), link=link)
        self.addCleanup(link.close)
        self.addCleanup(out.journal.close)
        return out

    def act(self, steps, **more):
        """Runs steps. Returns the report; seconds is how long they took."""
        begin = self.clock.perf_counter()
        with self.clock.at_most(300):
            report = self.session.run(steps, **more)
        self.seconds = self.clock.perf_counter() - begin
        return report

    def settings(self, name, **values):
        store.save(name, values)
        self.addCleanup(store._patiently, lambda: (store.home() / name).unlink(missing_ok=True))  # the journal may be reading it

    def answer(self, yes, meanwhile=lambda: None):
        """The person answers the next question after two seconds. meanwhile() happens after one."""
        self.asked = None

        def look():
            question = self.stand.control.question
            if question:
                end()
                self.asked = dict(question)
                self.clock.later(1, meanwhile)
                self.clock.later(2, lambda: self.person.say("answer", id=question["id"], yes=yes))

        end = self.clock.every(0.1, look)
        self.addCleanup(end)

    def tapped(self):
        """What has been touched inside the apps."""
        return [name for what, name in self.iphone.log if what == "tap" and name not in iphone.APPS]

    def cut_off(self, spec, what, commands):
        """what() happens as soon as the reports of the last of these commands have arrived. The step has touched something by then."""
        link, commands = self.session.phone.link, list(commands)

        def watched(cmd, **more):
            answer = link(cmd, **more)
            if commands and cmd == commands[0]:
                commands.pop(0)
                if not commands:
                    what()
            return answer

        with mock.patch.object(self.session.phone, "link", watched):
            report = self.act(spec, stop=self.stop)
        self.assertIn("look before you repeat it", report.error.detail)
        self.assertFalse(report.untouched)
        return report


class Steps(Case):
    def test_it_says_which_steps_are_done_which_one_failed_and_which_were_not_begun(self):
        """An AI that does not know this sends or buys twice."""
        report = self.act("open Settings; tap Nonsense; tap Wi-Fi")
        self.assertEqual((report.total, report.done, report.error.code, report.failed), (3, 1, "NOT_FOUND", "tap Nonsense"))
        first, second, third = report.text.split("\n", 2)
        self.assertRegex(first, "^NOT_FOUND step 2 of 3 «tap Nonsense»: ")
        self.assertEqual(second, "done: 1; not done: 2-3")
        self.assertRegex(third, "(?s)^screen: .*Bluetooth")
        self.assertEqual(self.tapped(), [])

    def test_a_step_that_fails_at_once(self):
        report = self.act("tap Nonsense; home")
        self.assertIn("done: none; not done: 1-2", report.text)
        alone = self.act("tap Nonsense")
        self.assertRegex(alone.text, "^NOT_FOUND «tap Nonsense»: ")
        self.assertNotIn("done:", alone.text)

    def test_the_answer_shows_what_is_new_and_who_said_what(self):
        report = self.act("open Settings; find Wi-Fi; tap Wi-Fi")
        self.assertEqual((report.done, report.error), (3, None))
        self.assertRegex(report.text, r"^ok, all 3 steps done\n2: .*Wi-Fi(.|\n)*\nscreen: (.|\n)*Coffee House")
        self.assertNotIn("screen:", self.act("find Coffee").text)  # the AI knows now what it wanted to know
        self.assertEqual(self.tapped(), ["Wi-Fi"])

    def test_steps_that_cannot_be_read_do_nothing_at_all(self):
        for spec in ("open Settings; dance", "", " ; "):
            with self.assertRaises(PhoneError) as e:
                self.act(spec)
            self.assertEqual(e.exception.code, "BAD_STEP")
        self.assertEqual(self.iphone.log, [])

    def test_an_ai_that_goes_round_in_circles_is_told_so(self):
        """Many go on repeating what has no effect until the person stops them."""
        self.act("open Settings; tap Bluetooth")
        said = self.act("find Wi-Fi; tap Bluetooth; tap Bluetooth; home; tap Settings; tap Bluetooth").text.split("\n")
        self.assertEqual([line[:18] for line in said[1:5]], ["1: «Wi-Fi: Home ne", "2: nothing changed", "3: nothing changed", "6: nothing changed"])
        self.assertEqual([number for number, line in enumerate(said[:5]) if "3 steps in a row have changed nothing" in line], [3])

    def test_a_step_that_ends_after_its_touch_says_so(self):
        """It may have had its effect. Whoever repeats it without a look buys twice."""
        self.stop = threading.Event()
        report = self.cut_off("open Settings; tap Wi-Fi", self.stop.set, ["touch", "touch"])
        self.clock.sleep(0.1)  # a report is on its way for a moment
        self.assertEqual((report.done, report.error.code, self.tapped()), (1, "STOPPED", ["Wi-Fi"]))
        report = self.act("back", stop=self.stop)
        self.assertEqual((report.done, report.error.code, report.untouched), (0, "STOPPED", True))

    def test_so_does_one_that_the_person_has_interrupted(self):
        self.clock.later(12, lambda: self.person.say("resume"))
        report = self.cut_off("open Settings; scroll down 5", self.person.touch, ["path"])
        self.assertEqual((report.done, report.error.code), (1, "HUMAN_IN_CONTROL"))
        self.assertIn("now it is your turn again", report.text)

    def test_so_does_one_whose_effect_nobody_has_seen(self):
        def lost():
            self.iphone.locked = True
            self.iphone.publisher.tell(state=LOST)

        report = self.cut_off("open Settings; tap Bluetooth", lost, ["touch", "touch"])
        self.assertEqual((report.done, report.error.code), (1, "NO_PICTURE"))
        self.assertRegex(report.text, "(?s)not done: 2\nscreen: NO_PICTURE")

    def test_a_mistake_in_the_program_is_told_like_every_other_error(self):
        """Otherwise the AI would not learn that the first step has been done."""
        do = self.session.phone.do

        def broken(step):
            if step.name == "back":
                raise ZeroDivisionError("a mistake")
            return do(step)

        with mock.patch.object(self.session.phone, "do", broken), self.assertLogs("session", "ERROR"):
            report = self.act("open Settings; back; tap Wi-Fi")
        self.assertEqual((report.done, report.error.code), (1, "INTERNAL"))
        self.assertIn("done: 1; not done: 2-3", report.text)
        self.assertEqual(self.act("tap Wi-Fi").error, None)

    def test_a_call_ends_before_the_ai_program_loses_patience(self):
        report = self.act("wait 20; wait 20; wait 20; open Settings")
        self.assertEqual((report.done, report.error.code), (2, "TIME_IS_UP"))
        self.assertTrue(50 <= self.seconds < 52, self.seconds)
        self.assertEqual(self.iphone.log, [])
        self.assertIsNone(self.act("open Settings").error)

    def test_a_cancelled_call_stops_at_once_and_begins_no_further_step(self):
        stop, told = threading.Event(), []
        self.clock.later(1, stop.set)
        report = self.act("wait 0.5; wait 9; open Settings", stop=stop, progress=lambda n, total, step: told.append((n, total, step.source)))
        self.assertEqual((report.done, report.error.code), (1, "STOPPED"))
        self.assertLess(self.seconds, 2)
        self.assertEqual((self.iphone.log, told), ([], [(1, 3, "wait 0.5"), (2, 3, "wait 9")]))

    def test_the_person_sees_what_it_is_doing(self):
        watcher = self.stand.person()
        self.addCleanup(watcher.close)
        watcher.say("watch")
        self.session.look()
        self.act("open Settings")
        self.session.screen()  # as a skill does
        self.session.zoom()
        self.assertEqual([(e["state"], e["who"], e["step"], e["what"]) for e in watcher.news()], [("ai", "Claude", *doing) for doing in (
            ("look", ""), ("think", ""), ("open", "Settings"), ("look", ""), ("think", ""), ("look", ""), ("think", ""))])


class NotBlindly(Case):
    """A step without a target of its own does not run on a page that never came."""

    def stops(self, spec, at):
        """The step with this number is not done, and the one before it is named. Returns the report."""
        self.iphone.log.clear()
        report = self.act(spec)
        self.assertEqual((report.done, report.error and report.error.code), (at - 1, "NO_EFFECT"), report.text)
        self.assertIn("has changed nothing", report.error.detail)
        self.assertIn("\nnext: ", report.text)
        return report

    def goes_on(self, spec):
        report = self.act(spec)
        self.assertIsNone(report.error, report.text)
        self.assertEqual(report.done, report.total)

    def test_a_touch_that_did_nothing_stops_what_would_press_anything(self):
        self.goes_on("open Settings")
        for blind in ("tap 250 600", "hold 250 600", "double 250 600", "key enter", "back", "flick left", "swipe 250 800 250 300", "pinch out",
                      "drag 100 200 to 100 400"):
            with self.subTest(blind):
                report = self.stops(f"tap Bluetooth; {blind}; tap Wi-Fi", 2)
                self.assertEqual(self.tapped(), ["Bluetooth"])
                self.assertIn("step 1 «tap Bluetooth»", report.error.detail)
                self.assertIn("done: 1; not done: 2-3", report.text)
                self.assertRegex(report.text, "^NO_EFFECT step 2 of 3 ")

    def test_what_stands_in_between_does_not_hide_it(self):
        self.goes_on("open Settings")
        for between in "wait 1", "look", "read", "find Wi-Fi", "tap? Not now", "set Airplane Mode off":
            with self.subTest(between):
                self.stops(f"tap Bluetooth; {between}; tap 250 600", 3)

    def test_a_step_with_a_target_of_its_own_goes_on(self):
        self.goes_on("open Settings; tap Bluetooth; tap Wi-Fi; back; tap Bluetooth; scroll down; tap 60 26")
        self.assertEqual(self.tapped()[:3], ["Bluetooth", "Wi-Fi", "back"])

    def test_who_has_checked_the_page_may_go_on(self):
        self.goes_on("open Settings; tap Bluetooth; expect Wi-Fi; pinch out")
        self.goes_on("tap Bluetooth; gone Nonsense; pinch out")

    def test_an_effect_that_comes_late_counts(self):
        self.goes_on("open Settings")
        self.iphone.log.clear()
        self.clock.later(1.1, lambda: self.iphone._go("Wi-Fi"))
        self.goes_on("tap Bluetooth; tap 250 206")
        self.assertEqual(self.tapped(), ["Bluetooth", "Home network"])

    def test_steps_that_may_change_nothing_stop_nobody(self):
        self.goes_on("open Notes; tap 250 300; clear; key enter")
        self.goes_on('type "."; key enter')
        self.goes_on("key esc; key enter; key cmd+c; key enter; key shift+tab left; home; home; pinch out")

    def test_the_end_of_a_page_and_a_text_field(self):
        self.iphone.below, self.iphone.page = ["Home"], "General"  # it does not scroll
        self.clock.sleep(1)
        self.stops("scroll down; tap 250 300", 2)
        self.goes_on("scroll down; scroll down; read")
        self.goes_on("open Safari")
        with mock.patch.object(self.iphone, "_take_address", lambda: None):  # as if only the cursor had come
            self.goes_on("tap example.com; key cmd+v")

    def test_the_next_call_begins_anew(self):
        """The AI has seen the answer and may know better: the touch has only set a cursor."""
        self.goes_on("open Settings; tap Bluetooth")
        self.goes_on("tap 250 600")


class TakingOver(Case):
    def test_whoever_takes_over_gets_the_iphone_and_the_ai_goes_on_by_itself_afterwards(self):
        self.clock.later(2, self.person.touch)
        self.clock.later(9, lambda: self.person.say("resume"))
        report = self.act("open Settings; wait 3; tap Wi-Fi; tap General")
        self.assertEqual((report.done, report.error.code), (2, "HUMAN_IN_CONTROL"))
        self.assertIn("now it is your turn again", report.text)
        self.assertIn("done: 1-2; not done: 3-4", report.text)
        self.assertTrue(9 <= self.seconds < 11, self.seconds)
        self.assertNotIn("Wi-Fi", self.tapped())
        self.assertIsNone(self.act("tap Wi-Fi").error)

    def test_whoever_keeps_it_is_not_disturbed(self):
        self.clock.later(1, self.person.touch)
        report = self.act("wait 2; open Settings", budget=20)
        self.assertEqual((report.done, report.error.code), (1, "HUMAN_IN_CONTROL"))
        self.assertIn("Resume", report.text)
        self.assertNotIn("Settings:", report.text.replace("open Settings»", ""), "what stands on the screen now is none of its business")
        self.assertTrue(20 <= self.seconds < 22, self.seconds)
        self.assertEqual(self.iphone.log, [("tap", "")])  # that of the person
        with self.assertRaises(PhoneError) as e:  # looking is not allowed either: they may be typing a password
            self.session.look()
        self.assertEqual(e.exception.code, "HUMAN_IN_CONTROL")

    def test_a_step_that_waits_for_something_reads_nothing_that_the_person_looks_at(self):
        for spec in "expect Guest network t=12", "gone Bluetooth t=12", "tap Guest network":
            with self.subTest(spec):
                self.iphone.below, self.iphone.page = ["Home"], "Settings"
                self.person.say("resume")
                self.clock.sleep(2)
                self.clock.later(0.5, self.person.touch)
                self.clock.later(0.8, lambda: self.iphone._go("Wi-Fi"))  # where it stands, and what is awaited to go is gone
                eyes = self.session.phone.eyes
                with mock.patch.object(eyes, "_read", wraps=eyes._read) as read:
                    self.clock.later(0.6, read.reset_mock)
                    self.assertEqual(self.act(spec, budget=8).error.code, "HUMAN_IN_CONTROL")
                read.assert_not_called()

    def test_a_cancelled_call_does_not_wait_for_the_person(self):
        stop = threading.Event()
        self.clock.later(1, self.person.touch)
        self.clock.later(5, stop.set)
        report = self.act("wait 2; open Settings", stop=stop)
        self.assertEqual((report.done, report.error.code), (1, "HUMAN_IN_CONTROL"))
        self.assertLess(self.seconds, 7)


class AnotherIPhone(Case):
    """The steps of an AI are for the iPhone that it has seen. Which one is in use, the service decides."""

    def setUp(self):
        super().setUp()
        self.session.look()  # the service knows «Claude» from the test before
        self.assertIsNone(self.act("open Settings").error)

    def change(self):
        self.stand.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.stand.control.other_iphone()))

    def test_in_the_middle_of_a_list_of_steps_the_rest_is_not_done(self):
        for rest in "key cmd+l; tap 250 300", "tap Wi-Fi", "type secret", "expect Wi-Fi; tap Wi-Fi":
            with self.subTest(rest):
                self.iphone.log.clear()
                self.clock.later(1, self.change)
                report = self.act(f"wait 2; {rest}")
                self.assertEqual((report.done, report.error.code, self.iphone.log), (1, "CHANGED", []))
                self.assertIn("another iPhone", report.text)
                self.assertIn("screen: ", report.text, "it is told what is there now")
                self.assertIsNone(self.act("tap 250 400").error, "so it may go on")
                self.act("open Settings")

    def test_between_two_calls(self):
        for look, code in (self.session.look, None), (self.session.zoom, None), (lambda: None, "CHANGED"):
            with self.subTest(look):
                self.act("open Settings")
                self.change()
                self.clock.sleep(0.5)
                self.iphone.log.clear()
                look()
                error = self.act("tap Wi-Fi").error
                self.assertEqual((error and error.code, bool(self.iphone.log)), (code, not code))
                self.act("back")

    def test_between_the_last_step_and_the_look_after_it(self):
        """The answer would show the other iPhone as if it were the one that the steps went to."""
        look = self.session._last_look

        def late(*given):
            self.change()
            self.clock.sleep(0.5)
            return look(*given)

        for spec, code in ("open Settings", None), ("expect «no such text» t=0", "TIMEOUT"):
            with self.subTest(spec):
                with mock.patch.object(self.session, "_last_look", late):
                    report = self.act(spec)
                self.assertEqual(report.error and report.error.code, code)
                self.assertIn("CHANGED another iPhone is in use now", report.text)
                self.assertNotIn("Settings\n", report.screen)
                self.iphone.log.clear()
                self.assertEqual((self.act("tap 250 400").error.code, self.iphone.log), ("CHANGED", []))
                self.assertIsNone(self.act("tap 250 400").error, "now it has been told, and has seen what is there")

    def test_a_skill_that_only_waits_for_its_next_page_does_not_go_on_either(self):
        self.change()
        self.clock.sleep(0.5)
        with self.assertRaises(PhoneError) as e:
            self.session.screen()
        self.assertEqual(e.exception.code, "CHANGED")


class OnlyAVideo(Case):
    def test_nobody_sees_what_a_key_would_press(self):
        self.act("open Shop")
        self.iphone.video = 1280, 720
        self.clock.sleep(1)
        for spec in "key enter", "key space", "key cmd+shift+d", "key cmd+backspace", "tap Buy", "tap 250 346":
            self.assertEqual(self.act(spec).error.code, "VIDEO_ONLY", spec)
        report = self.act("key esc")
        self.assertIsNone(report.error)
        self.assertIn("screen: VIDEO_ONLY", "screen: " + report.text)
        with self.assertRaises(PhoneError) as e:
            self.session.look()
        self.assertEqual(e.exception.code, "VIDEO_ONLY")
        self.assertIn("Notes", self.act("home").text)


class TheEnd(Case):
    def test_what_was_done_is_told_even_if_mirrorhand_ends_while_the_person_has_the_iphone(self):
        """Else mcp.py would start MirrorHand again and do all steps a second time."""
        self.clock.later(2, self.person.touch)
        self.clock.later(6, self.stand.end)
        report = self.act("open Settings; wait 4; tap Wi-Fi")
        self.assertEqual((report.done, report.error.code), (2, "HUMAN_IN_CONTROL"))
        self.assertIn("done: 1-2; not done: 3", report.text)
        with self.assertRaises(PhoneError) as e:
            self.session.look()
        self.assertEqual(e.exception.code, "NOT_RUNNING")


class Pasting(Case):
    """How the text gets into the clipboard of the iPhone over Safari is tested in test_share.py; here Safari only comes and goes."""

    def setUp(self):
        super().setUp()
        self.back = True  # whether the app from before comes back
        self.on_the_way = lambda: None
        self.net = None  # the public network this PC is in

        def copy(text, phone):
            self.assertIsNone(phone.check, "what Safari has to do is nothing that the person has to be asked about")
            self.iphone.page = "Safari"
            self.on_the_way()
            try:
                phone.do(parse("wait 1")[0])
                self.iphone.clipboard = text
            finally:
                phone.do(parse("wait 1")[0])  # the way back needs time as well, even after the call was cancelled
                self.iphone.page = "Notes" if self.back else "Safari"
            return self.back

        self.enterContext(mock.patch.object(session.share, "copy_to_phone", copy))
        self.enterContext(mock.patch.object(session.share, "public", lambda: self.net))
        self.act("open Notes; tap 250 400")

    def test_a_text_goes_over_the_clipboard_and_afterwards_the_person_is_asked_again(self):
        self.assertIsNone(self.act("paste Zürich 日本").error)
        self.assertEqual(self.iphone.notes, "Zürich 日本")
        self.assertEqual((self.session.phone.check, self.session.phone.meanwhile), (self.session._check, self.session._going_on))

    def test_in_each_public_network_the_person_is_asked_once(self):
        for name, yes, notes in (("Café", True, "ab"), ("Train", False, "")):
            with self.subTest(name):
                self.act("clear")
                self.net, self.iphone.clipboard = Net("Wi-Fi", 71, network=name, id=name), ""
                self.answer(yes)
                first, asked = self.act("paste a"), self.asked
                self.assertIn("Claude", asked["text"])
                self.answer(not yes)
                second = self.act("paste b")
                self.assertIsNone(self.asked, "the first answer counts")
                self.assertEqual([r.error and r.error.code for r in (first, second)], [None if yes else "REFUSED"] * 2)
                self.assertEqual((self.iphone.notes, self.iphone.clipboard), (notes, notes[-1:]))

    def test_if_the_app_does_not_come_back_nothing_is_pasted_into_another_one(self):
        self.back = False
        report = self.act("paste Zürich")
        self.assertEqual((report.error.code, self.iphone.notes), ("CLIPBOARD_FAILED", ""))
        self.assertIn("cmd+v", report.error.detail)

    def test_who_cancels_meanwhile_gets_the_app_from_before_back(self):
        self.stop = threading.Event()
        self.on_the_way = self.stop.set
        report = self.act("paste Zürich", stop=self.stop)
        self.assertEqual((report.error.code, self.iphone.page, self.iphone.notes, self.iphone.clipboard), ("STOPPED", "Notes", "", ""))
        self.assertEqual(self.session.phone.meanwhile, self.session._going_on)


class HalfAStep(Case):
    def test_a_step_is_not_begun_again_if_mirrorhand_ends_in_its_middle(self):
        """mcp.py starts MirrorHand and repeats the steps only if nothing has been touched yet."""
        def ends():
            self.stand.end()
            self.stand.thread.join(30)

        report = self.cut_off("open Chess", ends, ["key"])
        self.assertEqual((report.done, report.error.code), (0, "NOT_RUNNING"))


class Approval(Case):
    """«Buy» in the shop of the drawn iPhone."""

    def test_after_a_yes_it_is_touched(self):
        self.settings("settings.json", language="en")
        self.answer(True)
        report = self.act("open Shop; tap Buy")
        self.assertIsNone(report.error)
        self.assertEqual(self.tapped(), ["Buy"])
        self.assertIn("Buy", self.asked["text"])
        self.assertEqual((self.asked["yes"], self.asked["no"]), ("Go ahead", "Don't buy"))
        left, top, right, bottom = self.asked["box"]
        middle = (150 + 3.5 * 56) / self.iphone.h
        self.assertTrue(0 < left < 0.5 < right < 1 and top < middle < bottom < top + 0.1, self.asked["box"])

    def test_a_yes_counts_only_for_the_question_that_was_read(self):
        """Meanwhile another dialog has come, with the same button at the same place."""
        draft, bill = ("Delete “Draft 3”?", "This draft will be deleted.", "Cancel", "OK"), ("Pay CHF 480.00?", "Your card will be charged.", "Cancel", "OK")
        point = f"tap {self.iphone.w / 2 + 85:.0f} 605"
        for spec, dialog, code, rules in (("tap OK", bill, "CHANGED", {}), (point, bill, "CHANGED", {}), ("key enter", bill, "FORBIDDEN", {"pay": "never"}),
                                          ("tap OK", bill, "FORBIDDEN", {"pay": "never"}), ("tap OK", ("All is well", *draft[1:]), "CHANGED", {}),
                                          (point, (draft[0], "It is the last one.", *draft[2:]), "CHANGED", {})):
            with self.subTest(spec, dialog=dialog, rules=rules):
                self.settings("guard.json", **rules)
                self.iphone.ask(*draft)
                self.clock.sleep(1)
                self.answer(True, lambda dialog=dialog: self.iphone.ask(*dialog))
                self.assertEqual(self.act(spec).error.code, code)
                self.assertIn("Draft", self.asked["text"])
                self.assertEqual(self.iphone.asks, dialog, "nothing was touched")
        self.answer(True, lambda: self.iphone.ask(*self.iphone.asks))
        self.assertIsNone(self.act("tap OK").error)
        self.assertEqual(self.iphone.asks, (), "the same question all the time")

    def test_a_name_that_an_ai_gives_makes_nothing_harmless(self):
        """At the top left there may also be a trash can. An AI called it «back», and «back» touched it."""
        self.iphone.below, self.iphone.page = ["Home", "Contacts"], "Draft"
        self.clock.sleep(1)
        n = next(e.n for e in self.session.phone.screen().elements if e.kind == "icon" and e.x < 90)
        self.act(f"look; name {n} Arrow")
        store.save("icons.json", [{**icon, "name": "back"} for icon in store.load("icons.json")])  # an older version took this name
        self.session = self.begin()
        self.assertIn("back", self.session.look())
        for spec in "tap back", "tap 1":
            self.asked = None
            self.answer(False)
            self.assertEqual(self.act(spec).error.code, "REFUSED")
            self.assertIn("delete", self.asked["text"])
        self.act("back")
        self.assertEqual(self.tapped(), [])

    def test_a_key_that_sends_has_no_place_on_the_screen(self):
        self.answer(False)
        self.assertEqual(self.act("open Notes; key cmd+enter").error.code, "REFUSED")
        self.assertIsNone(self.asked["box"])

    def test_after_a_no_nothing_is_touched_and_the_steps_end(self):
        self.settings("settings.json", language="de")
        self.answer(False)
        report = self.act("open Shop; tap Buy; tap Terms")
        self.assertEqual((report.done, report.error.code), (1, "REFUSED"))
        self.assertEqual(self.tapped(), [])
        self.assertEqual(self.asked["no"], "Nicht kaufen")

    def test_without_an_answer_nothing_is_touched_either(self):
        report = self.act("open Shop; tap Buy")
        self.assertEqual((report.done, report.error.code), (1, "NOT_APPROVED"))
        self.assertIn("waiting for them", report.text)
        self.assertTrue(45 <= self.seconds < 49, self.seconds)
        self.assertEqual(self.tapped(), [])

    def test_what_the_person_never_allows_is_not_asked(self):
        self.settings("guard.json", pay="never")
        self.answer(True)
        report = self.act("open Shop; tap Buy")
        self.assertEqual((report.done, report.error.code), (1, "FORBIDDEN"))
        self.assertEqual((self.tapped(), self.asked), ([], None))

    def test_what_is_no_step_is_approved_in_the_same_way(self):
        risk, stop = guard.Risk("call", "ask", "Accept this call?", "Accept", "Don't accept"), threading.Event()
        self.answer(True)
        self.session.approve(risk)
        self.assertEqual((self.asked["text"], self.asked["yes"], self.asked["box"]), ("Accept this call?", "Accept", None))
        self.assertEqual(self.stand.control.state()["state"], "ready")
        self.session.approve(None)  # the person always allows it
        for yes, wanted, code in (False, risk, "REFUSED"), (True, guard.Risk("call", "never", "", "", ""), "FORBIDDEN"):
            self.answer(yes)
            with self.assertRaisesRegex(PhoneError, code):
                self.session.approve(wanted)
        self.answer(True, stop.set)  # the program that wanted it has gone
        with self.assertRaisesRegex(PhoneError, "STOPPED"), self.session.until(stop):
            self.session.approve(risk)
        self.person.say("pause")
        with self.assertRaisesRegex(PhoneError, "HUMAN_IN_CONTROL"):
            self.session.approve(None)

    def test_what_the_person_always_allows_is_not_asked(self):
        self.settings("guard.json", pay="allow")
        self.answer(False)
        self.assertIsNone(self.act("open Shop; tap Buy").error)
        self.assertEqual((self.tapped(), self.asked), (["Buy"], None))


class Recipient(Case):
    """A yes to a message, a letter or a payment counts for whoever gets it, for the button and for what is in it, and for nothing else."""

    LATE = "I will be late"

    def setUp(self):
        super().setUp()
        self.settings("settings.json", language="en")
        self.show("Chat")

    def show(self, page):
        self.iphone.reset()
        self.iphone.below, self.iphone.page, self.iphone.focus, self.iphone.notes = ["Home"], page, page == "Chat", self.LATE
        self.clock.sleep(1)

    def becomes(self, **values):
        """What the iPhone shows from now on."""
        for name, value in values.items():
            setattr(self.iphone, name, value)

    def sent(self):
        return [text for what, text in self.iphone.log if what == "sent"]

    def test_the_question_says_to_whom(self):
        for spec in "tap up", "tap 466 1022", "key enter":
            for language, to in ("en", "To: «Anna Example»"), ("de", "An: «Anna Example»"):
                with self.subTest(spec, language=language):
                    self.settings("settings.json", language=language)
                    self.answer(False)
                    self.assertEqual(self.act(spec).error.code, "REFUSED")
                    self.assertIn(to, self.asked["text"])
                    self.assertIn(self.LATE, self.asked["text"])
        self.assertEqual(self.sent(), [])

    def test_a_yes_for_one_person_sends_nothing_to_another(self):
        """The title is far above the arrow."""
        for spec in "tap up", "tap 466 1022", "key enter":
            with self.subTest(spec):
                self.show("Chat")
                self.answer(True, lambda: self.becomes(partner="Ben Sample"))
                report = self.act(spec)
                self.assertEqual((report.error and report.error.code, self.sent()), ("CHANGED", []))
                self.answer(True)
                self.assertIsNone(self.act(spec).error)
                self.assertIn("To: «Ben Sample»", self.asked["text"], "the next try is asked about anew")
                self.assertEqual(self.sent(), [f"Ben Sample: {self.LATE}"])

    def test_a_yes_counts_for_this_message_only(self):
        for spec in "tap up", "key enter":
            with self.subTest(spec):
                self.show("Chat")
                self.answer(True, lambda: self.becomes(notes="I will never come"))
                self.assertEqual((self.act(spec).error.code, self.sent()), ("CHANGED", []))

    def test_what_goes_on_by_itself_costs_no_yes(self):
        """The clock, a hint that somebody is typing, a message that comes in, the keyboard, a notification that comes and goes."""
        talk = self.iphone.talk
        for name, change in {"clock": {"time": "9:42"}, "typing": {"hint": "typing…"}, "dots": {"talk": [*talk, "…"]}, "message": {"talk": [*talk, "And you?"]},
                             "keyboard": {"keys": True}, "notification": {"banner": ("Ben Sample", "Lunch at noon?")}}.items():
            for spec in "tap up", "key enter":
                with self.subTest(name, spec=spec):
                    self.show("Chat")
                    self.answer(True, lambda change=change: (self.becomes(**change), self.clock.later(5, lambda: self.becomes(banner=()))))
                    self.assertIsNone(self.act(spec).error)
                    self.assertEqual(self.sent(), [f"Anna Example: {self.LATE}"])
        self.show("Chat")
        self.becomes(hint="typing…")
        self.clock.sleep(1)
        self.answer(True, lambda: self.becomes(hint="", time="9:42"))
        self.assertIsNone(self.act("tap up").error, "the hint has gone")

    def test_a_title_that_nobody_can_read_is_no_title(self):
        """A notification that stays in front of it."""
        self.answer(True, lambda: self.becomes(banner=("Ben Sample", "Lunch at noon?")))
        self.assertEqual((self.act("tap up").error.code, self.sent()), ("CHANGED", []))
        self.answer(False)
        self.act("tap up")
        self.assertIn("To whom: not readable on the screen", self.asked["text"])
        self.assertNotIn("Ben", self.asked["text"])

    def test_the_person_reads_the_number_and_the_ai_does_not(self):
        self.becomes(partner=NUMBER)
        self.clock.sleep(1)
        self.answer(True, lambda: self.becomes(partner="+41 79 000 45 67"))
        report = self.act("tap up")
        self.assertIn(f"To: «{NUMBER}»", self.asked["text"])
        self.assertEqual(report.error.code, "CHANGED")
        self.assertNotRegex(report.text, r"\d\d \d\d")
        self.assertRegex(self.session.look(full=True), r"\[phone \d\]")

    def test_a_letter(self):
        first = self.iphone.letter
        for line, other in enumerate(("To: ben@example.com", "Cc: carla@example.com", "Subject: Invoice", "Dear Anna, see you in July")):
            with self.subTest(other):
                self.show("Letter")
                self.answer(True, lambda line=line, other=other: self.becomes(letter=[*first[:line], other, *first[line + 1:]]))
                self.assertEqual((self.act("tap 460 76").error.code, self.sent()), ("CHANGED", []))
                self.assertIn("To: «anna@example.com, Cc: ben@example.com»", self.asked["text"])
        self.show("Letter")
        self.answer(True, lambda: self.becomes(time="9:42"))
        self.assertIsNone(self.act("tap 460 76").error)
        self.assertEqual(self.sent(), [first[0]])

    def test_the_total_far_above_the_button(self):
        for more, code in (("CHF 480.00", "CHANGED"), ("CHF 48.00", None)):
            with self.subTest(more):
                self.show("Checkout")
                self.answer(True, lambda more=more: self.becomes(bill=[("Total", more), *self.iphone.bill[1:]], time="9:42"))
                error = self.act("tap 'Buy now'").error
                self.assertEqual((error and error.code, self.tapped()), (code, [] if code else ["Buy now"]))


class Private(Case):
    def setUp(self):
        super().setUp()
        self.act("open Contacts")

    def hides(self, text):
        for piece in (NUMBER, NUMBER[4:], NUMBER[-9:], MAIL, "anna@"):
            self.assertNotIn(piece, text)
        return text

    def test_numbers_and_addresses_leave_as_placeholders_in_every_answer(self):
        text = self.hides(self.session.look(full=True))
        self.assertIn("[phone 1]", text)
        self.assertIn("[mail 1]", text)
        self.settings("guard.json", call="allow")
        for steps in "read", "find Mobile", "find Mail", "tap Mobil3", f"tap {NUMBER[:-1]}4; home", "expect Nothing t=1", "tap [phone 1]":
            text = self.hides(self.act(steps).text.replace(f"{NUMBER[:-1]}4", ""))  # what the AI has written itself comes back
        self.assertEqual(self.tapped(), ["Mobile"])  # a placeholder can be touched
        report = self.act("type [mail 1]")
        self.assertEqual(report.error.code, "HIDDEN")

    def test_the_person_who_is_asked_reads_the_real_number_and_the_ai_does_not(self):
        self.answer(False)
        report = self.act("tap [phone 1]")
        self.assertEqual(report.error.code, "REFUSED")
        self.assertIn(NUMBER, self.asked["text"])
        self.hides(report.text)

    def test_an_error_of_the_program_does_not_give_them_away_either(self):
        with mock.patch.object(self.session.phone, "do", mock.Mock(side_effect=KeyError(f"Mobile {NUMBER}"))), self.assertLogs("session", "ERROR") as logs:
            self.assertIn("INTERNAL", self.hides(self.act("tap Mobile").text))
        self.assertNotIn("Mobile", str(logs.output))  # the log is a file on the drive

    def test_they_are_black_in_a_picture_and_missing_in_the_journal(self):
        picture, scale, part = self.session.zoom()
        self.assertEqual((picture.size, scale, part), ((500, 1081), 1.0, (0, 0, 500, self.session.phone.eyes.height)))
        rows = np.asarray(picture.convert("L"))
        for row in 1, 2:  # number and address
            strip = rows[150 + row * 56 + 21: 150 + row * 56 + 35, 330:440]
            self.assertLess(strip.max(), 5)
        self.assertGreater(rows[150 + 3 * 56 + 18: 150 + 3 * 56 + 38, 330:440].max(), 200)
        self.act("tap Birthday")
        self.session.journal.close()
        notes = "".join(p.read_text("utf-8") for p in (store.home() / "sessions").rglob("*.jsonl"))
        self.assertIn("Birthday", notes)
        self.hides(notes)


class Pictures(Case):
    def test_a_part_is_enlarged_twice_at_most_and_never_too_small_to_recognise_anything(self):
        for region, size, scale, part in (
                ([100, 100, 200, 160], (200, 200), 2.0, (100, 80, 200, 180)),
                ([0, 0, 500, 1000], (500, 1000), 1.0, (0, 0, 500, 1000)),
                ([-50, 1050, 600, 2000], (1000, 200), 2.0, (0, 981, 500, 1081)),
                ([495, 0, 500, 5], (200, 200), 2.0, (400, 0, 500, 100))):
            picture, k, seen = self.session.zoom(region)
            self.assertEqual((picture.size, k), (size, scale))
            self.assertTrue(all(abs(a - b) < 1 for a, b in zip(seen, part, strict=True)), (seen, part))
        for region in ([10, 10, 10, 50], [600, 0, 700, 50], [200, 0, 100, 50], [0, 1200, 500, 1300], [-20, 0, -10, 50]):
            with self.assertRaises(PhoneError) as e:
                self.session.zoom(region)
            self.assertEqual(e.exception.code, "BAD_REGION")

    def test_the_lines_of_the_grid_stand_where_their_numbers_say(self):
        """Every number is at the beginning of its line, so the lines are looked for at their other end."""
        for region, scale, down, across in ([0, 600, 200, 700], 2, [0, 100, 200, 300], [0, 100]), ([20, 630, 180, 730], 2, [60, 160, 260], [40, 140]):
            plain, lined = (np.asarray(self.session.zoom(region, grid)[0], int) for grid in (False, True))
            changed = np.abs(plain - lined).sum(2) > 0
            height, width = changed.shape
            self.assertEqual([x for x in range(width) if changed[height - 20:, x].all()], down)
            self.assertEqual([y for y in range(height) if changed[y, width - 30:].all()], across)
            self.assertEqual(width, (region[2] - region[0]) * scale)


class Words(Case):
    SKILL = "---\nname: wifi\ndescription: Shows the networks\n---\n- `{page}`: what to open there\n\n```act\nopen Settings\ntap {page}\n```\n"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(skills, "BUNDLED", store.home() / "none"))
        folder = store.home() / "skills" / "wifi"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(self.SKILL, "utf-8")

    def test_help_comes_from_the_steps_themselves_and_from_the_skills(self):
        self.assertIn("help skills", self.act("help").text)
        self.assertIn("act: open Settings", self.act("help settings").text)
        self.assertIn("scroll", self.act("help steps").text)
        self.assertIn("wifi: Shows the networks", self.act("help skills").text.splitlines())
        self.assertEqual(self.act("help wifi").text, "wifi: Shows the networks\npage: what to open there")
        self.assertEqual(self.act("help nothing").error.code, "NO_SKILL")

    def test_a_skill_goes_through_the_same_doors(self):
        report = self.act("skill wifi page=Wi-Fi; tap Coffee")
        self.assertIsNone(report.error, report.text)
        self.assertIn("wifi: all 2 steps done", report.text)
        self.assertEqual(self.tapped(), ["Wi-Fi", "Coffee House"])
        report = self.act("home; skill wifi page=Nonsense; tap Coffee")
        self.assertEqual((report.done, report.error.code), (1, "SKILL_STOPPED"))
        self.assertIn("step 2 of 2", report.text)

    def test_a_no_within_a_skill_ends_everything(self):
        """«To go on, run it again» would lead the AI around the answer of the person."""
        folder = store.home() / "skills" / "buy"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        (folder / "SKILL.md").write_text("---\nname: buy\ndescription: Buys it\n---\n\n```act\nopen Shop\ntap Buy\n```\n", "utf-8")
        self.answer(False)
        report = self.act("skill buy; tap Terms")
        self.assertEqual((report.done, report.error.code), (0, "REFUSED"))
        self.assertIn("stop here", report.text)
        self.assertNotIn("To go on", report.text)
        self.assertEqual(self.tapped(), [])


class RealTime(unittest.TestCase):
    def test_a_name_is_enough(self):
        """As the protocol server makes it: it finds everything else by itself, and the iPhone goes by its own time."""
        stand = Stand()
        self.addCleanup(stand.close)
        alone = Session("Codex")
        self.addCleanup(alone.link.close)
        self.addCleanup(alone.phone.eyes.frames.close)
        self.addCleanup(alone.journal.close)
        self.assertIn("Settings", alone.look())
        self.assertEqual((alone.screen().height, alone.picture().size), (alone.phone.eyes.height, stand.iphone.size))
        report = alone.run("open Settings; tap Wi-Fi")
        self.assertIsNone(report.error, report.text)
        self.assertIn("Coffee House", report.text)
        alone.journal.close()
        notes = [json.loads(line) for path in (store.home() / "sessions").rglob("*.jsonl") for line in path.read_text("utf-8").splitlines()]
        self.assertIn("iPhone14,8", json.dumps(notes))


if __name__ == "__main__":
    unittest.main()
