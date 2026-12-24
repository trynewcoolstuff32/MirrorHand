# SPDX-License-Identifier: FSL-1.1-MIT
"""The connection test, on the drawn iPhone and over a real control port."""

import json
import os
import sys
import tempfile
import time
import unittest
import uuid
from functools import partial
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import frames, ocr, trial
from mirrorhand.doctor import OK, PROBLEM, SKIPPED, WARNING, Check
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from tests import iphone as drawn
from tests.doctor_double import connect


class Trial(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        env = {"MIRRORHAND_HOME": home, "MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{uuid.uuid4().hex}"}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(frames, "DEAD", 60),  # on a busy PC, a heartbeat may come late
                      mock.patch.object(trial, "REACT", 1.0), mock.patch.object(drawn, "FADE", 0.1)):
            self.enterContext(patch)

    def connect(self, **more):
        self.phone, iphone, self.control = connect(self, **more)
        return iphone

    def try_out(self, layout=""):
        """The states of all parts. layout: that in MirrorHand. Without one nobody looks for it, which is quicker, and its state is left out."""
        def save(new):
            self.saved.append(new)
            self.control.hands.layout = new  # as the service does it

        self.saved, self.control.hands.layout = [], layout or "ch"
        told = trial.try_out(self.phone, "en", layout, save)
        json.dumps(told)
        self.assertEqual([c["id"] for c in told["checks"]], ["live", "keys", "typing", "tap", "layout", "back"])
        self.delay, self.causes, self.code = told["delay_ms"], told["causes"], told["code"]
        self.found = {c["id"]: c for c in told["checks"]}
        states = [c["state"] for c in told["checks"] if layout or c["id"] != "layout"]
        self.assertEqual(told["done"], PROBLEM not in states)
        self.assertTrue(told["done"] or not self.saved or self.code)
        return states

    def parts(self, *names):
        """The states after these parts of it alone, which is quicker."""
        one = trial._Trial(self.phone, self.phone.eyes.frames, "", None)
        found = {name: Check(name, ("", ""), *one._safely(getattr(one, f"_{name}"))[:4]) for name in names}
        self.found = {name: check.told("en") for name, check in found.items()}
        return [check.state for check in found.values()]

    def said(self, id, words):
        self.assertIn(words, " ".join([self.found[id]["detail"], *self.found[id]["todo"]]))

    def typed(self):
        return [step for step in self.phone.steps if step.startswith("type")]

    def test_all_is_well(self):
        iphone = self.connect()
        self.assertEqual(self.try_out(), [OK] * 5)
        self.assertTrue(80 < self.delay < 5000)
        self.assertEqual((iphone.page, iphone.search, iphone.log), ("Home", None, [("tap", "cross")]))
        self.assertIn(f"follows after {self.delay} ms", self.found["tap"]["detail"])
        self.assertEqual((self.causes, self.code), ([], ""))

    def test_an_open_app_stays_as_it_was(self):
        iphone = self.connect()
        iphone.page, iphone.notes, iphone.focus = "Notes", "my own text", True
        self.assertEqual(self.try_out(), [OK] * 5)
        self.assertEqual((iphone.page, iphone.notes, iphone.search), ("Notes", "my own text", None))

    def test_the_search_may_be_open_or_remember_a_text(self):
        iphone = self.connect()
        iphone.search, iphone.sought = "before", "zylinder 2468 grün"  # from the test before
        self.assertTrue(trial._until(trial._Trial(self.phone, self.phone.eyes.frames, "", None)._query))
        self.assertEqual(self.parts("keys", "typing"), [OK, OK])
        self.assertEqual(self.phone.steps, ["home", "key cmd+space", "clear", 'type "zylinder"', 'type " 2468"', 'type " grün"'])

    def test_assistive_touch_is_on(self):
        self.connect().assistive = True
        self.assertEqual(self.try_out(), [OK, PROBLEM, SKIPPED, SKIPPED, WARNING])
        self.said("keys", "Letters arrive, keys with Cmd do not")
        self.said("keys", "Accessibility > Touch > AssistiveTouch and turn it off")
        self.said("keys", "turn Bluetooth off and on again")
        self.assertNotIn("Full Keyboard Access", " ".join(self.found["keys"]["todo"]))
        self.assertEqual(self.causes, ["assistive_touch"])
        self.assertEqual(self.typed(), ['type "zylinder"'])  # small letters only: digits would need an open search that was seen
        self.said("back", "Go to the home screen")  # it was opened with a finger, and the keys that close it do not arrive

    def no_key(self, top):
        """Full Keyboard Access is on. top: where the field of the search stands."""
        iphone = self.connect()
        iphone.full, iphone.top = True, top
        self.assertEqual(self.try_out(), [OK, PROBLEM, SKIPPED, SKIPPED, WARNING])
        self.said("keys", "Keys do not arrive: Full Keyboard Access is probably on.")
        self.assertIn("Accessibility > Keyboards & Typing > Full Keyboard Access and turn it off", self.found["keys"]["todo"][0])
        self.assertNotIn("AssistiveTouch", " ".join(self.found["keys"]["todo"]))
        self.assertEqual(self.causes, ["full_keyboard_access"])

    def test_full_keyboard_access_is_on(self):
        self.no_key(0)
        self.assertEqual(self.typed(), ['type "zylinder"'])

    def test_full_keyboard_access_and_a_keyboard_on_the_screen(self):
        """Then the field stands above that keyboard, where nobody looks for it. So nothing is typed."""
        self.no_key(640)
        self.assertEqual(self.typed(), [])

    def unclear(self, setting, page="Home", zoom=True):
        """Then both settings are named, and nothing is typed."""
        iphone = self.connect()
        iphone.page, iphone.zoom = page, zoom
        setattr(iphone, setting, True)
        time.sleep(0.5)  # until its picture shows that
        self.assertEqual(self.try_out(), [OK, PROBLEM, SKIPPED, SKIPPED, SKIPPED])
        self.said("keys", "Two settings of the iPhone can be the reason")
        self.assertIn("Full Keyboard Access", self.found["keys"]["todo"][0])
        self.assertIn("AssistiveTouch", self.found["keys"]["todo"][1])
        self.assertEqual(self.causes, ["full_keyboard_access", "assistive_touch"])
        self.assertEqual((self.typed(), iphone.page), ([], page))

    def test_no_finger_swipes_about_in_an_app(self):
        self.unclear("full", "Notes")
        self.assertNotIn("flick down", self.phone.steps)

    def test_neither_keys_nor_touches_arrive(self):
        self.unclear("assistive", zoom=False)
        self.assertIn("flick down", self.phone.steps)

    def test_another_error_while_looking_for_the_reason(self):
        self.connect().full = True
        self.phone.before["type"] = mock.Mock(side_effect=PhoneError("NO_BLUETOOTH"))
        self.assertEqual(self.try_out()[:2], [OK, PROBLEM])
        self.said("keys", "NO_BLUETOOTH")

    def test_an_app_that_keeps_these_keys_for_itself(self):
        self.connect().own = True
        self.assertEqual(self.try_out(), [OK, PROBLEM, SKIPPED, SKIPPED, SKIPPED])
        self.said("keys", "Nothing was typed")
        self.assertEqual(self.typed(), [])

    def test_zoom_is_off(self):
        iphone = self.connect()
        iphone.zoom = False
        self.assertEqual(self.try_out(), [OK, OK, OK, PROBLEM, OK])
        self.said("tap", "Accessibility > Zoom and turn on Zoom")
        self.assertEqual((self.causes, self.code), (["zoom"], ""))
        self.assertEqual((self.delay, iphone.search), (None, None))

    def test_the_cross_is_somewhere_else(self):
        iphone = self.connect()
        iphone.cross = False
        self.assertEqual(self.parts("keys", "typing", "tap"), [OK] * 3)
        self.assertEqual({name for _, name in iphone.log}, {"", "word"})

    def test_a_field_that_is_not_empty_is_emptied_before_the_layout(self):
        self.connect().cross = False
        self.assertEqual(self.try_out("ch"), [OK] * 6)
        self.assertEqual(self.phone.steps[-3:], ["clear", "key backspace", "key cmd+space"])

    def test_no_letter_arrives(self):
        self.connect().lost = "zylinder2468 grün"
        self.assertEqual(self.try_out(), [OK, OK, PROBLEM, SKIPPED, OK])
        self.assertFalse([step for step in self.phone.steps if step.startswith(("tap", "double"))])  # there is nothing to touch

    def test_another_keyboard_layout(self):
        self.connect(layout="us")
        self.assertEqual(self.try_out(), [OK, OK, PROBLEM, OK, OK])
        self.said("typing", "Y and Z have changed places")
        self.said("typing", "Hardware Keyboard")
        self.assertEqual(self.causes, ["keyboard_layout"])
        self.assertEqual(self.typed(), ['type "zylinder"'])

    def test_the_right_layout_is_found_and_then_every_letter_arrives(self):
        iphone = self.connect(layout="us")
        self.assertEqual(self.try_out("ch"), [OK] * 6)
        self.assertEqual((self.saved, self.causes), (["us"], []))
        self.said("layout", "The iPhone has the layout «U.S.». From now on MirrorHand uses it too.")
        self.assertEqual(self.typed(), ['type "zylinder"'] * 2 + ['type " 2468"', 'type " grün"'])
        self.assertEqual((iphone.page, iphone.search, iphone.sought), ("Home", None, ""))  # nothing is left of it

    def test_the_layout_was_right(self):
        """Austrian and German are the same, so nobody changes what the person has chosen."""
        iphone = self.connect(layout="at")
        self.assertEqual(self.try_out("at"), [OK] * 6)
        self.assertEqual((self.saved, len(self.typed()), iphone.sought), ([], 3, ""))
        self.said("layout", "iPhone and MirrorHand have the same layout")

    def test_a_small_difference_that_the_letters_do_not_show(self):
        self.connect(layout="de")
        self.assertEqual(self.try_out("ch"), [OK] * 6)
        self.assertEqual((self.saved, len(self.typed())), (["de"], 3))  # they have arrived already

    def test_a_layout_that_nobody_knows(self):
        self.connect().lost = "ops"  # these letters are in every line that is typed for it
        self.assertEqual(self.try_out("ch"), [OK, OK, OK, OK, WARNING, OK])
        self.said("layout", "MirrorHand keeps «Swiss German»")
        self.said("layout", "Hardware Keyboard")
        self.assertEqual((self.saved, self.causes), ([], []))

    def test_zoom_comes_first_the_layout_is_found_later(self):
        self.connect(layout="us").zoom = False
        self.assertEqual(self.try_out("ch"), [OK, OK, PROBLEM, PROBLEM, SKIPPED, OK])
        self.assertEqual((self.saved, self.causes), ([], ["zoom", "keyboard_layout"]))

    def during(self, happens):
        """This happens after the first line that is typed to find the layout."""
        link, lines = self.phone.link, []

        def call(cmd, *given, **fields):
            answer = link(cmd, *given, **fields)
            if "reports" in fields:
                lines.append(1)
                if len(lines) == 1:
                    happens()
            return answer

        call.close = link.close
        self.phone.link = call
        return lines

    def test_the_person_takes_over_while_the_layout_is_looked_for(self):
        iphone, human = self.connect(layout="us"), Link(PERSON)
        self.addCleanup(human.close)
        self.during(lambda: human("touch", x=5000, y=3000))
        self.assertEqual(self.try_out("ch"), [OK, OK, PROBLEM, OK, PROBLEM, SKIPPED])
        self.assertEqual((self.saved, self.code, iphone.page), ([], "HUMAN_IN_CONTROL", "Home"))
        self.assertIsNotNone(iphone.search)

    def test_the_search_closes_while_the_layout_is_looked_for(self):
        """Whatever is behind it keeps its text."""
        iphone = self.connect()
        iphone.page, iphone.notes, iphone.focus = "Notes", "my own text", True
        query = trial._Trial(self.phone, self.phone.eyes.frames, "", None)._query

        def close():
            trial._until(lambda: iphone.search.endswith("sport"))  # the last letters are still on their way
            with iphone.lock:
                iphone.search = None
            trial._until(lambda: query() is None)

        lines = self.during(close)
        self.assertEqual(self.try_out("ch"), [OK, OK, OK, OK, PROBLEM, SKIPPED])
        self.assertEqual((self.saved, self.code, iphone.notes, len(lines)), ([], "NO_SEARCH", "my own text", 1))

    def test_characters_that_do_not_arrive(self):
        iphone = self.connect()
        self.assertEqual(self.parts("keys"), [OK])
        for lost, state, words, typed in (("ü", WARNING, "the umlaut does not", 3), ("2468", PROBLEM, "digits do not", 2),
                                          ("ilnd", PROBLEM, "does not show what was typed", 1)):
            with self.subTest(lost):
                iphone.lost = lost
                self.phone.steps.clear()
                self.assertEqual(self.parts("typing"), [state])
                self.said("typing", words)
                self.assertEqual(len(self.typed()), typed)  # digits only follow when the letters have arrived

    def test_a_busy_pc_repeats_keys(self):
        """The iPhone repeats a key that stays down for more than half a second. MirrorHand says so with «late»."""
        self.connect().repeated = "yd"
        self.assertEqual(self.parts("keys"), [OK])
        for late, words in (False, "does not show what was typed"), (True, "The PC is very busy, so keys arrive twice"):
            self.phone.after["type"] = lambda late=late: self.phone.answer.update(late=late)
            self.assertEqual(self.parts("typing"), [PROBLEM])
            self.said("typing", words)
        self.said("typing", "Key Repeat on the iPhone and turn it off")

    def test_a_keyboard_that_lacks_a_letter(self):
        """A Phone may then type nothing at all and say so."""
        self.connect()
        self.phone.before['type " grün"'] = mock.Mock(side_effect=PhoneError("NOT_TYPED"))
        self.assertEqual(self.parts("keys", "typing"), [OK, WARNING])
        self.said("typing", "the umlaut does not")

    @staticmethod
    def lock(iphone):
        iphone.locked = True
        time.sleep(0.2)
        iphone.publisher.tell(state=frames.ASLEEP)

    def test_a_locked_iphone_gets_nothing(self):
        self.lock(self.connect())
        self.assertEqual(self.try_out(), [PROBLEM, SKIPPED, SKIPPED, SKIPPED, SKIPPED])
        self.said("live", "Unlock it by hand")
        self.assertEqual((self.phone.steps, self.delay), ([], None))

    def test_it_is_locked_in_the_middle(self):
        for step, typed in ("key cmd+space", 0), ('type "zylinder"', 1):
            with self.subTest(step):
                iphone = self.connect()
                self.phone.after[step] = partial(self.lock, iphone)
                states = self.try_out()
                self.assertIn(PROBLEM, states[1:3])
                self.said("keys" if states[1] == PROBLEM else "typing", "The iPhone is locked")
                self.assertEqual(len(self.typed()), typed)  # no digits: they would count as attempts at the passcode

    def test_the_search_closes_by_itself(self):
        iphone = self.connect()
        query = trial._Trial(self.phone, self.phone.eyes.frames, "", None)._query

        def close():
            with iphone.lock:  # it may be drawing right now
                iphone.search = None
            trial._until(lambda: query() is None)

        self.phone.after['type "zylinder"'] = close
        self.assertEqual(self.try_out(), [OK, OK, PROBLEM, SKIPPED, SKIPPED])
        self.said("typing", "The search has closed")
        self.assertEqual((self.causes, self.code), ([], "NO_SEARCH"))
        self.assertEqual((len(self.typed()), self.phone.steps[-1]), (1, 'type "zylinder"'))

    def test_the_person_takes_over(self):
        iphone, human = self.connect(), Link(PERSON)
        self.addCleanup(human.close)
        self.phone.before["type"] = lambda: human("touch", x=5000, y=3000)
        self.assertEqual(self.try_out(), [OK, OK, PROBLEM, SKIPPED, SKIPPED])
        self.said("typing", "You are using the iPhone")
        self.assertEqual((self.causes, self.code), ([], "HUMAN_IN_CONTROL"))
        self.assertEqual((iphone.search, self.phone.steps[-1]), ("", 'type "zylinder"'))  # not even tidied up

    def test_the_search_stays_open(self):
        iphone = self.connect()
        self.phone.after["key"] = lambda: setattr(iphone, "assistive", True)  # from now on the keys that close it have no effect
        self.assertEqual(self.parts("keys", "back"), [OK, WARNING])
        self.said("back", "Go to the home screen")

    def test_without_bluetooth(self):
        self.connect()
        self.control.connected = False
        self.assertEqual(self.try_out(), [OK, PROBLEM, SKIPPED, SKIPPED, SKIPPED])
        self.said("keys", "The iPhone did not respond (NO_BLUETOOTH)")
        self.assertEqual(self.code, "NO_BLUETOOTH")

    def test_without_text_recognition(self):
        self.connect()
        with mock.patch.object(ocr, "loudest", side_effect=PhoneError("NO_OCR_LANGUAGE")):
            self.assertEqual(self.try_out(), [OK, OK, PROBLEM, SKIPPED, OK])
        self.said("typing", "Windows lacks text recognition")
        self.assertEqual(self.typed(), ['type "zylinder"'])


if __name__ == "__main__":
    unittest.main()
