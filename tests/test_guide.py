# SPDX-License-Identifier: FSL-1.1-MIT
"""What an AI does next when something stalls, mirrorhand/guide.py: exactly one move for every code, and one that can be carried out.

The second half uses the drawn iPhone and does nothing but what the answers say. If that leads to the end, a model that only copies gets there too.
"""

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import frames, guide, mcp, session, skills, steps, store
from mirrorhand.guide import Circles, Move, Stall
from mirrorhand.link import Link
from mirrorhand.model import Element, PhoneError
from mirrorhand.session import Session
from scripts import rules
from tests import iphone
from tests.clock import Clock
from tests.stand import Stand

NEXT = re.compile(r"next: (?:stop here and )?(?:tell the person: «([^«»]+)»)?(?: Then | When they have done it, )?"
                  r"(?:to write here, |only if [^:]+ the person wants, )?(?:call (?:act with: (.+)|(look with full: true|look|zoom)))?")
EXAMPLES = ("open Chess", "tap Battery", 'tap "7" nth=2', "tap 12", "tap 250 500", "hold Photo s=1", 'set "Low Power Mode" on', "scroll to Privacy",
            "scroll down", "drag Milk to Bread", "type Milk\\; bread", "paste Grüezi", "clear", "key enter", "expect Sent t=2", 'expect "A" "B"',
            "gone Loading", "back", "skill new-note title=Milk", "find Total", "name 12 Cart", "wait 2", "pinch out", "flick left", "swipe 1 2 3 4",
            "read", "look", "help")
FIELD = Element("field", 250, 300, 400, 40, "Search", n=14)
TEXT = Element("text", 250, 200, 400, 30, "Wi-Fi", n=3)


def moves(text):
    """(what the person is told, steps for act, another call) of every move in an answer."""
    found = [NEXT.fullmatch(line) for line in text.splitlines() if line.startswith("next: ")]
    assert all(found), text
    return [m.groups() for m in found]


class OneMove(unittest.TestCase):
    def right(self, text):
        """There is one move, it says something, and MirrorHand understands it."""
        (say, spec, tool), = moves(text)
        self.assertTrue(say or spec or tool, text)
        if spec:
            self.assertTrue(steps.parse(spec), text)
        self.assertLess(len(text), 420, "an AI reads it again in each later step")
        return say, spec, tool

    def test_every_code_has_exactly_one_that_can_be_carried_out(self):
        rest = "tap Wi-Fi", "type a\\; b", 'expect "x; y"'
        for code in [*guide.MOVES, "SOMETHING_NEW"]:
            for step in (None, *EXAMPLES):
                for detail in ("", "the «tap» of «Send»", "this keyboard has no €", "now it is your turn again", "faster than it can be read"):
                    for elements, height, home in ((), 0, False), ((TEXT,), 1080, True), ((TEXT, FIELD), 1080, False), ((FIELD, FIELD), 1080, False):
                        parsed = step and steps.parse(step)[0]
                        behind = tuple(s.source for s in steps.parse("; ".join(rest))) if step else ()
                        with self.subTest(code=code, step=step, detail=detail):
                            self.right(str(guide.move(Stall(code, detail, parsed, behind, elements, height, home, ("Please unlock the iPhone.",)))))

    def test_a_move_is_for_the_ai_or_for_the_person_and_a_no_ends_everything(self):
        for code in "REFUSED", "FORBIDDEN":
            say, spec, tool = self.right(str(guide.move(Stall(code, "", steps.parse("tap Buy")[0], ("home",)))))
            self.assertTrue(say)
            self.assertEqual((spec, tool), (None, None), "after a no there is no other way")
        public = "the person does not want a text to go over this public Wi-Fi; the step type goes over Bluetooth instead"
        say, spec, tool = self.right(str(guide.move(Stall("REFUSED", public, steps.parse('paste "a; b"')[0], ("back",)))))
        self.assertEqual((say.endswith("May I type it over Bluetooth instead?"), spec, tool), (True, None, None), "the person decides, not the AI")
        self.assertIn("«You said no to ‹tap Buy›, so I have stopped.»", str(guide.move(Stall("REFUSED", "", steps.parse("tap Buy")[0]))))

    def test_nothing_gives_an_ai_what_belongs_to_the_person(self):
        """No move resumes, approves or answers."""
        said = [str(guide.move(Stall(code, "", steps.parse("tap Buy")[0]))) for code in guide.MOVES]
        self.assertFalse([s for s in said for _, spec, _ in moves(s) if spec and re.search(r"resume|approve|answer|allow", spec, re.I)])
        self.assertFalse({"resume", "approve", "answer", "allow"} & set(steps.STEPS))

    def test_the_rule_knows_all_codes_and_the_fallback_is_only_for_new_ones(self):
        self.assertEqual(rules.next_moves(ROOT), [])

    def test_steps_that_were_not_done_come_with_the_move(self):
        def after(code, step, *rest, **more):
            return moves(str(guide.move(Stall(code, more.pop("detail", ""), steps.parse(step)[0], rest, **more))))[0][1:]

        self.assertEqual(after("NOT_FOUND", "tap Battery", "back"), ('scroll to "Battery"; tap Battery; back', None))
        self.assertEqual(after("NOT_FOUND", "tap Battery", "back", home=True), ('open "Battery"; back', None))
        self.assertEqual(after("NOT_FOUND", "scroll to Battery"), (None, "look with full: true"))
        self.assertEqual(after("NOT_FOUND", "tap Battery", "type " + "x" * 400), ('scroll to "Battery"', None))
        self.assertEqual(after("TIME_IS_UP", "tap A", "tap B"), ("tap A; tap B", None))
        self.assertEqual(after("TIME_IS_UP", "tap A", "tap B", begun=True), (None, "look with full: true"))
        self.assertEqual(after("NOT_TYPED", "type a", "key enter", elements=(TEXT, FIELD), height=1080), ("tap 14; type a; key enter", None))
        self.assertEqual(after("NOT_TYPED", "type a", elements=(TEXT,), height=1080), ("tap 250 578; type a", None))
        self.assertEqual(after("NOT_TYPED", "type 5 €", detail="this keyboard has no €"), ('paste "5 €"', None))
        self.assertEqual(after("NOT_OPENED", "open Chess", "read"), ("home; open Chess; read", None))
        self.assertEqual(after("BAD_INPUT", "skill new-note"), ("help new-note", None))

    def test_pick_close_and_rotate_name_their_own_way_out(self):
        def after(code, step, detail):
            return moves(str(guide.move(Stall(code, detail, steps.parse(step)[0], ("tap Save",)))))[0]

        look = None, None, "look with full: true"
        self.assertEqual(after("NOT_FOUND", "pick 7:07", "the wheel goes in steps of 5, so it has no 7, the next one is 5: pick 7:05"),
                         (None, "pick 7:05", None), "nobody has said that 7:05 may be saved")
        self.assertEqual(after("NOT_FOUND", "pick Finland", 'there is no wheel on the screen: tap "Finland"'), (None, 'tap "Finland"', None))
        self.assertEqual(after("NOT_FOUND", "pick 7:30", "there is no wheel on the screen: look"), look)
        self.assertEqual(after("NO_EFFECT", "pick 7:30", "the wheel does not turn"), (None, None, "zoom"))
        self.assertEqual(after("NO_EFFECT", "close Notes", "the card «Notes» came back twice, so the app is still open: look"), look)
        self.assertEqual(after("AMBIGUOUS", "close", "nothing shows which app was in front; say which one: close Notes"), (None, "apps", None),
                         "an example is not what the person wants closed")
        self.assertEqual(after("NO_EFFECT", "rotate left", "the picture still lies the other way: rotate upright"), (None, "rotate upright", None))
        self.assertEqual(after("NOT_FOUND", "tap Send", "Send; similar: tap Spend"), (None, "scroll to \"Send\"; tap Send; tap Save", None))
        self.assertIn("AssistiveTouch", after("NOT_AVAILABLE", "rotate left", "nothing looks like the dot")[0])
        self.assertIn("NOT_AVAILABLE", after("NOT_AVAILABLE", "paste a", "the clipboard cannot be reached")[0])
        self.assertEqual(after("LANDSCAPE", "tap Send", "nothing shows which way"), (None, "home", None))

    def test_a_page_without_room_is_not_touched_blindly(self):
        full = tuple(Element("text", 250, y, 400, 40, "row") for y in range(100, 1080, 60))
        self.assertEqual(moves(str(guide.move(Stall("NOT_TYPED", "", steps.parse("type a")[0], (), full, 1080))))[0][2], "look with full: true")
        self.assertIsNone(guide.blank(full, 1080))
        self.assertIsNone(guide.blank((), 200))
        title = Element("text", 80, 118, 100, 30, "Notes")
        self.assertEqual(str(guide.blank((title,), 1080)), "next: to write here, call act with: tap 250 540; type TEXT")

    def test_what_is_missing_for_a_connection(self):
        good = {"bluetooth": True, "trouble": "", "receiver": "", "paused": False}
        self.assertEqual(guide.connection(good, {"state": "live"}), ())
        for status, state, parts in (
                ({"bluetooth": False}, "live", ["open Settings, then Bluetooth"]),
                ({"trouble": "BLUETOOTH_OFF this PC has no Bluetooth"}, "live", ["turn on Bluetooth on the PC"]),
                ({"trouble": "BLUETOOTH_REFUSED service"}, "live", ["BLUETOOTH_REFUSED service"]),
                ({}, "off", ["start it again"]), ({"receiver": "the port is taken"}, "off", ["the port is taken"]),
                ({}, "asleep", ["unlock"]), ({}, "lost", ["Wi-Fi", "Screen Mirroring"]), ({}, "waiting", ["Screen Mirroring"]), ({}, "connecting", ["PIN"]),
                ({"bluetooth": False}, "waiting", ["then Bluetooth", "Screen Mirroring"])):
            said = guide.state(good | status, {"state": state})
            for part in parts:
                self.assertIn(part, self.right(said)[0])
        self.assertIn("Resume", self.right(guide.state(good | {"paused": True}, {"state": "live"}))[0])
        self.assertEqual(moves(guide.state(good, {"state": "live"})), [], "if all is well there is nothing to do")
        self.assertEqual(self.right(guide.state(good, {"state": "waiting"}, True))[1], "connect", "that costs the person one click")
        self.assertIn("Resume", self.right(guide.state(good | {"paused": True}, {"state": "waiting"}, True))[0])
        self.assertEqual(self.right(str(guide.move(Stall("NO_PICTURE", known=True))))[1], "connect")
        self.assertIn("Screen Mirroring", self.right(str(guide.move(Stall("CONNECT_FAILED"))))[0])
        self.assertEqual({*frames.NAMES.values()}, {"waiting", "live", "lost", "connecting", "asleep"}, "a new state of the picture needs a sentence")

    def test_what_to_copy_from_the_help_is_understood(self):
        for name, (what, how) in guide.TOPICS.items():
            spec, = re.findall(r"^act: (.+)$", how, re.M)
            self.assertGreater(len(steps.parse(spec)), 0)
            self.assertLess(len(how), 300)
            self.assertIn(f"help {name}: {what}", guide.topics())
        self.assertEqual(guide.topic("tap"), f"tap: {steps.STEPS['tap'][2]}")
        self.assertIsNone(guide.topic("new-note"))

    def test_circles(self):
        circles = Circles()
        calls = ("tap A", 1), ("TAP  a", 1), ("tap A", 2), ("tap B", 1), ("tap A", 1)
        self.assertEqual([circles.again(*call) for call in calls], [1, 2, 1, 1, 3])
        self.assertEqual([guide.way_out(n) for n in (1, 2)], [None, None])
        self.assertEqual([str(guide.way_out(n)) for n in (3, 4)], ["next: call zoom"] * 2)
        self.assertEqual(self.right(str(guide.way_out(5)))[0], guide.HELP)
        self.assertEqual(guide.way_out(2, guide.LOOK), guide.LOOK)
        video = guide.move(Stall("VIDEO_ONLY"))
        self.assertEqual(str(guide.way_out(1, video)), "next: call act with: home")
        self.assertIn("its website in Safari", self.right(str(guide.way_out(3, video)))[0])  # a picture would show the same video
        self.assertEqual(str(guide.way_out(3, Move(guide.UNLOCK, tool="look"))), "next: stop here and tell the person: «Please unlock the iPhone.»")

    def test_errors_that_never_reach_a_session_have_one_too(self):
        for error in PhoneError("UNKNOWN_TOOL", "shell"), PhoneError("NOT_RUNNING", "MirrorHand is not running"), PhoneError("BAD_REGION", "four numbers"):
            text = mcp.Server._with_move(error)
            self.assertTrue(text.startswith(str(error)))
            self.right(text)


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
        link = Link("Claude")
        self.session = Session("Claude", phone=self.stand.phone(link=link), link=link)
        self.addCleanup(link.close)
        self.addCleanup(self.session.journal.close)

    def act(self, spec):
        with self.clock.at_most(300):
            try:
                return self.session.run(spec).text
            except PhoneError as e:
                return f"{e}\n{e.move}"

    def look(self, **more):
        try:
            return self.session.look(**more)
        except PhoneError as e:
            return f"{e}\n{e.move}"

    def answer(self, meanwhile):
        """The person says yes to the next question after two seconds. meanwhile() happens after one."""
        def look():
            if question := self.stand.control.question:
                end()
                self.clock.later(1, meanwhile)
                self.clock.later(2, lambda: self.person.say("answer", id=question["id"], yes=True))

        end = self.clock.every(0.1, look)
        self.addCleanup(end)

    def follow(self, text, most=4):
        """Does what the answer says until nothing is left to do or the person has to do something. Returns the last answer."""
        for _ in range(most):
            told = moves(text)
            self.assertLessEqual(len(told), 1, text)
            if not told or told[0][0]:
                return text
            _, spec, tool = told[0]
            if tool == "zoom":
                return text
            text = self.act(spec) if spec else self.look(full="full" in tool)
        self.fail(f"it goes on for ever: {text}")


class OnTheIPhone(Case):
    def test_a_name_below_the_edge(self):
        self.act("open Settings")
        said = self.act("tap Developer; back")
        self.assertIn('next: call act with: scroll to "Developer"; tap Developer; back', said)
        self.assertEqual(moves(self.follow(said)), [])
        self.assertIn(("tap", "Developer"), self.iphone.log)

    def test_an_app_that_somebody_taps_on_the_home_screen_where_it_is_not(self):
        self.follow(self.act("tap Chess"))
        self.assertEqual(self.iphone.page, "Chess")

    def test_an_app_that_is_not_there(self):
        self.assertIn("«I cannot find an app ‹Threema› on the iPhone.»", self.act("open Threema"))

    def test_a_name_that_is_nowhere_ends_with_the_whole_list(self):
        self.act("open Settings")
        said = self.follow(self.act("tap Nonsense"))
        self.assertIn("Developer", said)
        self.assertEqual(moves(said), [])

    def test_a_text_without_a_field(self):
        self.act("open Notes")
        self.follow(self.act("type Milk and bread"))
        self.assertEqual(self.iphone.notes, "Milk and bread")

    def test_an_empty_page_says_where_to_write_and_a_touch_there_that_one_can_write_now(self):
        for said in self.act("open Notes"), self.look(), self.look(full=True):
            (_, spec, _), = moves(said)
        self.assertIn("a text field is active", self.act(spec.split(";")[0]))
        self.assertEqual(moves(self.look()), [], "it is ready, so there is nothing more to say")
        self.assertEqual(moves(self.act("wait 1")), [])
        self.act("type Milk and bread")
        self.assertEqual((self.iphone.notes, moves(self.act("tap Milk"))), ("Milk and bread", []))

    def test_a_step_that_would_press_anything_leads_to_the_list_with_the_numbers(self):
        self.act("open Settings")
        said = self.act("tap Bluetooth; key enter")
        self.assertRegex(said, "^NO_EFFECT step 2 of 2 ")
        self.assertEqual(moves(said), [(None, None, "look with full: true")])
        self.assertEqual(str(guide.move(Stall("NO_EFFECT", "the switch did not turn"))), "next: call zoom")

    def test_a_film_is_no_page_to_write_on(self):
        self.assertEqual(moves(self.act("open Cinema")), [])

    def test_a_touch_that_does_nothing_is_no_text_field(self):
        self.assertIn("nothing changed", self.act("open Settings; tap Bluetooth"))

    def test_what_works_says_nothing_of_all_this(self):
        for spec in "open Settings", "tap Wi-Fi", "back", 'expect "Wi-Fi"', "read", "help", "status":
            self.assertEqual(moves(self.act(spec)), [], spec)

    def test_a_question_in_front_of_everything(self):
        self.iphone.ask(*iphone.QUESTION)
        said = self.follow(self.act("open Chess"))
        self.assertIn("Keep", said)  # the AI reads what it is asked, and nothing was answered for it
        self.assertEqual((moves(said), self.iphone.asks), ([], iphone.QUESTION))
        self.act("tap Keep; open Chess")
        self.assertEqual(self.iphone.page, "Chess")


class Circling(Case):
    def test_the_same_call_with_the_same_end_leads_to_the_picture_and_then_to_the_person(self):
        self.act("open Settings")
        said = [moves(self.act("tap Bluetooth")) for _ in range(5)]
        self.assertEqual(said, [[], [], [(None, None, "zoom")], [(None, None, "zoom")], [(guide.HELP, None, None)]])

    def test_two_calls_in_turn_are_a_circle_as_well(self):
        for _ in range(2):
            self.assertEqual([moves(self.act(spec)) for spec in ("open Settings; tap Wi-Fi", "back")], [[], []])
        self.assertEqual(moves(self.act("open Settings; tap Wi-Fi")), [(None, None, "zoom")])

    def test_different_steps_without_any_effect(self):
        self.assertEqual(moves(self.act("open Settings; tap Bluetooth; tap Sounds")), [])
        said = self.act("tap 250 1000")
        self.assertIn("3 steps in a row have changed nothing", said)
        self.assertEqual(moves(said), [(None, None, "zoom")])

    def test_looking_again_and_again(self):
        self.act("open Settings")
        said = [self.look() for _ in range(3)]
        self.assertEqual([moves(s) for s in said], [[], [], [(None, None, "zoom")]])
        self.assertEqual([s.split("\n")[0] for s in said], [guide.SEEN, "no change", "no change"])

    def test_one_look_after_each_step_is_no_circle(self):
        """Not even if nothing has changed: behind a no, «call zoom» would sound as if there were another way."""
        for step in "scroll down", "find Terms":
            self.act("open Shop; tap Terms")
            said = [self.look() for _ in range(4) if self.act(step)]
            self.assertEqual([moves(s) for s in said], [[]] * 4)

    def test_steps_that_move_on_are_no_circle(self):
        self.act("open Shop; tap Terms")
        self.assertEqual([moves(self.act("scroll down")) for _ in range(3)], [[], [], []])


class ThePerson(Case):
    def test_whoever_has_paused_is_asked_once_and_then_it_is_quiet(self):
        self.person.say("pause")
        self.assertEqual(moves(self.look()), [(guide.RESUME, None, "look")])
        self.assertEqual(moves(self.look()), [(guide.RESUME, None, "look")])
        self.assertEqual(moves(self.look()), [(guide.RESUME, None, None)], "an AI that nobody answers must not go on asking")
        self.assertIn("the person has paused you", self.act("status"))

    def test_an_ai_can_pause_itself_but_not_go_on_by_itself(self):
        self.assertIn("until the person presses Resume", self.act("pause"))
        self.assertTrue(self.stand.control.held)
        for spec in "resume", "help resume":
            self.assertRegex(self.act(spec), "^(BAD_STEP|NO_SKILL)")
        with self.assertRaises(PhoneError) as e:
            self.session.link("resume")
        self.assertEqual((e.exception.code, self.stand.control.blocked), ("NOT_ALLOWED", True))

    def test_nobody_has_answered(self):
        (say, spec, _), = moves(self.act("open Shop; tap Buy; back"))
        self.assertIn("Yes or No", say)
        self.assertEqual(spec, "tap Buy; back")

    def test_what_has_changed_during_the_question_is_looked_at_and_then_the_step_comes_once_more(self):
        """A small model has forgotten the step by then, so the look names it again. Whether it still is the right one only the AI can judge."""
        for change, tried in ({"partner": "Ben Sample"}, "tap up; wait 1"), ({"notes": "Never"}, "key enter"):
            with self.subTest(change):
                self.iphone.reset()
                self.iphone.below, self.iphone.page, self.iphone.focus, self.iphone.notes = ["Home"], "Chat", True, "Hello"
                self.clock.sleep(1)
                self.answer(lambda change=change: [setattr(self.iphone, name, value) for name, value in change.items()])
                said = self.act(tried)
                self.assertRegex(said, "^CHANGED ")
                self.assertEqual(moves(said), [(None, None, "look with full: true")])
                for _ in range(2):  # it may look at a part first, or once more
                    seen = self.look(full=True)
                    self.assertIn("next: only if the name, the text and the price on this page are still what the person wants, call act with: ", seen)
                    self.assertEqual(moves(seen), [(None, tried, None)])
                self.assertFalse([what for what, _ in self.iphone.log if what == "sent"])
                self.act("wait 1")
                self.assertEqual(moves(self.look(full=True)), [], "it goes on with something else")

    def test_a_private_value(self):
        (say, _, tool), = moves(self.act("open Contacts; tap Birthday; type [mail 1]"))
        self.assertIn("type this yourself", say)
        self.assertEqual(tool, "look")


class NotConnected(Case):
    def test_the_whole_way_from_nothing_to_a_step(self):
        """The AI only does what it is told, the person as well."""
        self.stand.control.connected = False
        self.iphone.publisher.tell(state=frames.WAITING)
        self.iphone.locked = True
        (say, _, tool), = moves(self.look())
        self.assertIn(guide.PAIR, say)
        self.assertIn(guide.MIRROR, say)
        self.assertEqual(tool, "look")
        self.stand.control.connected = True
        (say, _, _), = moves(self.act("status"))
        self.assertEqual(say, guide.MIRROR)
        self.iphone.publisher.tell(state=frames.ASLEEP)
        self.assertEqual(moves(self.act("home")), [(guide.UNLOCK, None, "look")])
        self.iphone.locked = False
        self.iphone.publisher.tell(state=frames.LIVE)
        self.clock.sleep(1)
        self.assertIn("Settings", self.look())
        self.act("open Settings")
        self.assertEqual(self.iphone.page, "Settings")

    def test_without_bluetooth_the_picture_still_comes(self):
        self.stand.control.connected = False
        self.addCleanup(setattr, self.stand.control, "connected", True)
        self.assertIn("Settings", self.look())
        self.assertEqual(moves(self.act("open Settings")), [(guide.PAIR, None, "look")])

    def test_if_mirrorhand_does_not_even_say_how_it_is(self):
        def gone():
            raise PhoneError("NOT_RUNNING", "gone")

        with mock.patch.object(self.session, "_connected", gone):
            self.assertEqual(self.session._missing(), ())


class Helping(Case):
    def test_topics_steps_and_skills(self):
        folder = store.home() / "skills" / "wifi"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text("---\nname: wifi\ndescription: Shows the networks\n---\n\n```act\nopen Settings\ntap Wi-Fi\n```\n", "utf-8")
        self.assertIn("help settings: change a setting", self.act("help"))
        self.assertIn("act: open Settings", self.act("help settings"))
        self.assertTrue(self.act("help tap").startswith("tap: "))
        self.assertIn("wifi: Shows the networks", self.act("help wifi"))
        self.assertEqual(moves(self.act("help nothing")), [(None, "help skills", None)])
        for wrong, right in ("dance", "help tap"), ("set Wi-Fi", "help set"), ("delete the message", "help tap"), ("wait 90", "help wait"):
            said = self.act(wrong)
            self.assertIn("; write: ", said)
            self.assertEqual(moves(said), [(None, right, None)], wrong)  # and never «tap Delete», which only is an example
        self.assertEqual(moves(self.act("home;" * 201)), [(None, "help steps", None)])

    def test_the_recipe_for_a_setting_works_with_other_names(self):
        self.act('open Settings; scroll to Battery; tap Battery; set "Low Power Mode" on')
        self.assertTrue(self.iphone.switches["Low Power Mode"])
        self.assertIn(("tap", "Battery"), self.iphone.log)
        self.assertNotIn(("tap", iphone.GUARDED), self.iphone.log)


if __name__ == "__main__":
    unittest.main()
