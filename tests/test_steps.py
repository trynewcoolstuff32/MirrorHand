# SPDX-License-Identifier: FSL-1.1-MIT
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand.model import PhoneError
from mirrorhand.steps import BEGINS, EXAMPLES, MAX_STEPS, STEPS, UNCLEAR, WHOLE, Target, about, blind, describe, parse, quote, shows, split, written


def one(spec):
    steps = parse(spec)
    assert len(steps) == 1, steps
    return steps[0]


class Splitting(unittest.TestCase):
    def test_semicolons_and_lines_separate(self):
        self.assertEqual(split("home; tap A\nwait 1;;\r\n"), ["home", "tap A", "wait 1"])

    def test_a_semicolon_inside_quotes_or_after_a_backslash_belongs_to_the_text(self):
        self.assertEqual(split('tap "a; b"; type x\\; y'), ['tap "a; b"', "type x; y"])

    def test_a_forgotten_quote_does_not_swallow_the_next_lines(self):
        self.assertEqual(split('type "abc\nhome'), ['type "abc', "home"])

    def test_an_inch_sign_is_not_a_quote(self):
        self.assertEqual(split('type 5" tall; home'), ['type 5" tall', "home"])

    def test_comments_are_left_out(self):
        self.assertEqual(split("# open the page\nhome"), ["home"])


class Targets(unittest.TestCase):
    def test_number_point_and_text(self):
        for spec, want in (
            ("tap 7", Target(n=7)),
            ("tap 250 300.5", Target(at=(250.0, 300.5))),
            ("tap Wi-Fi", Target(text="Wi-Fi")),
            ("tap Sign in", Target(text="Sign in")),
            ('tap "7"', Target(text="7")),
            ("tapt 7", Target(text="7")),
            ("tap 0", Target(text="0")),
            ('tap "Edit" nth=2', Target(text="Edit", nth=2)),
            ('tap say "hi" now', Target(text='say "hi" now')),
        ):
            with self.subTest(spec):
                self.assertEqual(one(spec).target, want)

    def test_written_targets_are_read_back_the_same(self):
        for target in (Target(text='5" \\ "x"'), Target(n=3), Target(at=(1.5, 2.0)), Target(text="7", nth=4)):
            with self.subTest(target):
                self.assertEqual(one(f"tap {target}").target, target)

    def test_a_point_beside_the_screen_is_refused(self):
        for spec in ("tap 501 10", "tap -1 10", "tap 10 -5"):
            with self.subTest(spec), self.assertRaises(PhoneError) as e:
                parse(spec)
            self.assertIn("outside", str(e.exception))

    def test_a_drag_has_two_ends(self):
        step = one("drag 10 20 to Trash")
        self.assertEqual((step.target, step.to), (Target(at=(10.0, 20.0)), Target(text="Trash")))


class Texts(unittest.TestCase):
    def test_text_is_typed_as_written(self):
        for spec, want in (
            ("type Hello; world"[:10], "Hello"),
            ("type  two  spaces", "two  spaces"),
            ('type "quoted"', "quoted"),
            ('type he said "no"', 'he said "no"'),
            ("type C:\\\\dir", "C:\\\\dir"),
            ('type "a \\"b\\""', 'a "b"'),
            ("text t=5", "t=5"),
        ):
            with self.subTest(spec):
                self.assertEqual(one(spec).text, want)

    def test_a_new_line_and_a_tab_inside_quotes(self):
        for spec, want in (('type "a\\nb"', "a\nb"), ('type "a\nb"', "a\nb"), ('type "a\\tb"', "a\tb"), ('type "C:\\\\new"', "C:\\new"),
        ("type C:\\new", "C:\\new"),
                           ('paste "a\\n\\nb"', "a\n\nb")):
            with self.subTest(spec):
                self.assertEqual(one(spec).text, want)
        self.assertEqual(split('type "a\nb"; home'), ['type "a\nb"', "home"])
        self.assertEqual(split('type "abc\ntap "x"'), ['type "abc', 'tap "x"'], "the first quote was forgotten")

    def test_a_time_limit_is_not_part_of_the_text(self):
        step = one("expect Sent today t=12")
        self.assertEqual((step.text, step.options), ("Sent today", {"t": 12.0}))
        self.assertEqual(one('expect "t=12"').text, "t=12")

    def test_quote_and_parse_belong_together(self):
        for text in ("a;b", 'x"y', "back\\slash", "  ", "t=5", "a\nb", "a\\nb", "a\tb", "«a»", "'a'"):
            with self.subTest(text):
                self.assertEqual(one("type " + quote(text)).text, text)


def plain(step):
    """Everything about a step but how it was written."""
    return step.name, step.target, step.to, step.text, step.texts, step.numbers, step.options


class SmallModels(unittest.TestCase):
    """They write steps in their own way. What can mean only one thing is done."""

    def same(self, pairs):
        for spec, usual in pairs:
            with self.subTest(spec):
                self.assertEqual([plain(s) for s in parse(spec)], [plain(s) for s in parse(usual)])

    def test_other_names(self):
        self.same((
            ("Tap Wi-Fi", "tap Wi-Fi"), ("TAP 5", "tap 5"), ("click Wi-Fi", "tap Wi-Fi"), ("Click on Wi-Fi", "tap Wi-Fi"), ("press Save", "tap Save"),
            ("tap on Wi-Fi", "tap Wi-Fi"), ("select Wi-Fi", "tap Wi-Fi"), ("Tap? Not now", "tap? Not now"), ("long press Photos", "hold Photos"),
            ("long_press 7", "hold 7"), ("double-tap Map", "double Map"), ("launch Settings", "open Settings"), ("open app Settings", "open Settings"),
            ("open the Settings app", "open Settings"), ("open app store", "open app store"), ("go to example.com", "open example.com"),
            ("Open URL https://a.b/c", "open https://a.b/c"), ("go back", "back"), ("Go to the home screen", "home"), ("press the home button", "home"),
            ("input hello", "type hello"), ("enter hello", "type hello"), ("Write Hello there", "type Hello there"), ("enter", "key enter"),
            ("press Enter", "key enter"), ("press cmd+l", "key cmd+l"), ("press esc", "key esc"), ("key Cmd + A", "key Cmd+A"), ("key cmd-a", "key cmd+a"),
            ("clear the text field", "clear"), ("take a screenshot", "look"), ("zoom in", "pinch out"),
        ))

    def test_other_arguments(self):
        self.same((
            ("tap #12", "tap 12"), ("tap [12]", "tap 12"), ("tap number 12", "tap 12"), ("tap 12.", "tap 12"), ("tap (250, 300)", "tap 250 300"),
            ("tap 250, 300", "tap 250 300"), ("tap x=250 y=300", "tap 250 300"), ("wait 2 seconds", "wait 2"), ("wait for 1.5s", "wait 1.5"),
            ("wait 500 ms", "wait 0.5"), ("pause 2", "wait 2"), ("pause for 2 seconds", "wait 2"), ("sleep 1", "wait 1"),
            ("wait for Sent today t=9", "expect Sent today t=9"),
            ("wait until Wi-Fi is visible", "expect Wi-Fi"),
            ("expect Done timeout=5s", "expect Done t=5"), ("scroll", "scroll down"), ("scroll_down 2", "scroll down 2"),
            ("scroll down 3 times", "scroll down 3"),
            ("scroll to the top", "scroll up 20"), ("scroll down to Privacy", "scroll to Privacy"), ("swipe up", "flick up"), ("Swipe left", "flick left"),
            ("swipe from 1 2 to 3 4", "swipe 1 2 3 4"), ("swipe (1, 2, 3, 4) ms=500", "swipe 1 2 3 4 ms=500"), ("turn on Wi-Fi", "set Wi-Fi on"),
            ("turn Wi-Fi off", "set Wi-Fi off"), ("disable Wi-Fi", "set Wi-Fi off"), ("Enable Dark Mode", "set Dark Mode on"),
            ("set Wi-Fi to OFF", "set Wi-Fi off"),
            ("set Wi-Fi=true", "set Wi-Fi on"), ('drag "A to B" to C', 'drag "A to B" to C'),
        ))
        self.assertEqual(one('drag "A to B" to C').target.text, "A to B")

    def test_calls_objects_and_lists(self):
        self.same((
            ("tap(5)", "tap 5"), ('tap("Wi-Fi")', "tap Wi-Fi"), ('tap(text="Wi-Fi", nth=2)', "tap Wi-Fi nth=2"), ("tap(x=250, y=300)", "tap 250 300"),
            ("home()", "home"), ("go_back()", "back"), ('type("Hello, you; there")', 'type "Hello, you; there"'), ("type_text(Hello, you)", "type Hello, you"),
            ('drag("Milk", "Bread")', "drag Milk to Bread"), ('set("Wi-Fi", "off")', "set Wi-Fi off"), ('turn_on("Wi-Fi")', "set Wi-Fi on"),
            ("swipe(1, 2, 3, 4)", "swipe 1 2 3 4"), ("wait(2)", "wait 2"), ("type: hello", "type hello"), ("Tap: 5", "tap 5"),
            ("- tap Wi-Fi\n- back", "tap Wi-Fi; back"),
            ("1. open Settings\n2. tap Wi-Fi", "open Settings; tap Wi-Fi"), ("```\n`tap Wi-Fi`\n```", "tap Wi-Fi"), ('tap {"text": "Wi-Fi"}', "tap Wi-Fi"),
        ))
        for given, usual in (
            (["open Settings", "tap Wi-Fi"], "open Settings; tap Wi-Fi"), ('["open Settings", "tap Wi-Fi"]', "open Settings; tap Wi-Fi"),
            ('"home; back"', "home; back"),
            ([{"action": "tap", "text": "Wi-Fi"}, {"tap": 5}], "tap Wi-Fi; tap 5"), ({"steps": ["home"]}, "home"),
            ({"action": "tap", "x": 250, "y": 300}, "tap 250 300"),
            ({"type": "a; b"}, 'type "a; b"'), ({"type": "tap", "target": "Wi-Fi"}, "tap Wi-Fi"),
            ({"action": "type", "text": "say \"hi\""}, 'type "say \\"hi\\""'),
            ({"set": {"name": "Wi-Fi", "on": False}}, "set Wi-Fi off"), ({"action": "drag", "from": "A", "to": "B"}, "drag A to B"),
            ({"action": "swipe", "from": [1, 2], "to": [3, 4]}, "swipe 1 2 3 4"), ({"action": "expect", "text": "Done", "timeout": 5}, "expect Done t=5"),
            ({"action": "home", "text": None}, "home"), ({"action": "tap Wi-Fi", "reason": "to see it"}, "tap Wi-Fi"),
            ([{"step": 1, "action": "tap", "target": "Wi-Fi"}], "tap Wi-Fi"), ({"commands": ["home", "back"]}, "home; back"), ({"action": "home"}, "home"),
            ("tap Wi-Fi", "tap Wi-Fi"), ("[not a list", "[not a list"),
        ):
            with self.subTest(given):
                if usual.startswith("["):
                    self.assertEqual(written(given), usual)
                else:
                    self.assertEqual([plain(s) for s in parse(written(given))], [plain(s) for s in parse(usual)])
        for given in (None, 5, {}, [5], {"steps": None}, {"steps": 7}, {"action": True}, {"reason": "x"}):
            with self.subTest(given), self.assertRaises(PhoneError):
                written(given)

    def test_two_steps_that_a_word_joins(self):
        for spec, same in (
                ("open Settings and tap Wi-Fi", "open Settings; tap Wi-Fi"), ("Open the Settings app, then click on Wi-Fi", "open Settings; tap Wi-Fi"),
                ("tap 5 and type Milk and bread", "tap 5; type Milk and bread"), ("open Notes -> tap 3, type Hello", "open Notes; tap 3; type Hello"),
                ("tap 5 and then wait 2", "tap 5; wait 2"), ("launch Shop, scroll to Terms", "open Shop; scroll to Terms")):
            self.assertEqual([plain(s) for s in parse(spec)], [plain(s) for s in parse(same)], spec)
        for spec in ("open Black and White", 'open "Look and tap this"', "tap Cancel and open Settings", "open Seek and Find", "type Go and tap it",
                     "tap 250 300", f"open a{' ' * 20000}b", f"type a{' ' * 20000}b"):
            self.assertEqual(len(parse(spec)), 1, spec)
        self.assertEqual(parse(written([{"open": "Look and tap this"}]))[0].text, "Look and tap this")

    def test_words_that_would_be_typed_as_well_are_no_key(self):
        """A chat would then show «Hello and press enter», and nothing would have been sent."""
        for spec, better in (("type Hello and press enter", "type Hello; key enter"), ("type On my way, then hit return", "type On my way; key enter"),
                             ("write Hello and tap Send", "type Hello; tap Send"), ("type Hello, press the enter key", "type Hello; key enter")):
            with self.subTest(spec), self.assertRaises(PhoneError) as e:
                parse(spec)
            self.assertTrue(e.exception.detail.endswith(f"; write: {better}"), e.exception.detail)
        for text in "Hello and press enter now", "Come and hit the ball", "and press enter":
            self.assertEqual(parse(f"type {text}")[0].text, text)
        self.assertEqual(parse('type "Hello and press enter"')[0].text, "Hello and press enter")

    def test_other_quotes(self):
        for text in "“Allgemein”", "„Allgemein“", "«Allgemein»", "‹Allgemein›", "'Allgemein'", "‘Allgemein’", "`Allgemein`", '"Allgemein"':
            with self.subTest(text):
                self.assertEqual((one(f"tap {text}").target.text, one(f"type {text}").text), ("Allgemein", "Allgemein"))
        self.assertEqual(split("tap 'a; b'; type «c; d»; home"), ["tap 'a; b'", "type «c; d»", "home"])
        self.assertEqual((one("tap 'Don't ask'").target.text, one("type it's Anna's").text), ("Don't ask", "it's Anna's"))
        self.assertEqual(one("expect 'Sent' «Try again»").texts, ("Sent", "Try again"))
        self.assertEqual(one("type “Hello” she said").text, "“Hello” she said")

    def test_a_right_step_never_gets_another_meaning(self):
        for spec, name, text in (
            ("tap On Device", "tap", "On Device"), ("tap Press here", "tap", "Press here"), ("scroll to Top", "scroll", "Top"),
            ('scroll to "top"', "scroll", "top"),
            ("expect 30", "expect", "30"), ("type go back", "type", "go back"), ("type (hello)", "type", "(hello)"), ("type :)", "type", ":)"),
            ('type {"a": 1}', "type", '{"a": 1}'), ("type in Notes", "type", "in Notes"), ("find Enter", "find", "Enter"),
            ("open Cash App", "open", "Cash App"),
            ("tap 12 items", "tap", "12 items"), ("type 1. tap x", "type", "1. tap x"), ("paste turn on Wi-Fi", "paste", "turn on Wi-Fi"),
        ):
            with self.subTest(spec):
                step = one(spec)
                self.assertEqual((step.name, step.target.text if step.target else step.text), (name, text))
        self.assertEqual(parse("press Buy", extra=("press",))[0].name, "press")

    def test_the_words_as_they_were_written_stay(self):
        self.assertEqual(one("Click on Wi-Fi").source, "Click on Wi-Fi")

    def test_no_name_stands_for_two_steps(self):
        phrases = [phrase for table in (WHOLE, BEGINS) for some in table.values() for phrase in some.split("; ")]
        self.assertEqual(len(phrases), len(set(phrases)) + len({"enter"}))  # alone it is the key, with a text behind it is typed


class Others(unittest.TestCase):
    def test_every_kind(self):
        self.assertEqual(one("set Wi-Fi off").text, "off")
        self.assertEqual(one("set 4 on").target, Target(n=4))
        self.assertEqual(one("scroll down").numbers, (1.0,))
        self.assertEqual(one("scroll up 2.5").numbers, (2.5,))
        self.assertEqual(one("scroll to Privacy nth=2").target, Target(text="Privacy", nth=2))
        self.assertEqual(one("flick left").text, "left")
        self.assertEqual([one(f"rotate {way}").text for way in ("left", "Right", "upright", "portrait")], ["left", "right", "upright", "upright"])
        self.assertEqual(one("swipe 1 2 3 4 ms=500").options, {"ms": 500.0})
        self.assertEqual(one("key cmd+a backspace").text, "cmd+a backspace")
        self.assertEqual(one("key Keyboard").text, "keyboard")
        self.assertEqual([one(f"read {what}").text for what in ("all", "everything", "the whole page", "full text")], ["all"] * 4)
        self.assertEqual([one(f"read {what}").text for what in ("all back", "the entire page and go back", "all and back t=9")], ["all back"] * 3)
        self.assertEqual((one("read all t=9").options, one("read 1 2 3 4").numbers, one("read").text), ({"t": 9}, (1, 2, 3, 4), ""))
        self.assertEqual(one("look").numbers, ())
        self.assertEqual(one("read 1 2 30 40").numbers, (1.0, 2.0, 30.0, 40.0))
        self.assertEqual(one("hold 5 s=2").options, {"s": 2.0})
        self.assertEqual((one("name 12 Cart").target, one('name 3 "My icon"').text), (Target(n=12), "My icon"))
        self.assertEqual(one("help").text, "")
        self.assertEqual(one("help skills").text, "skills")

    def test_the_value_of_an_input_may_have_a_semicolon_in_it(self):
        step, after = parse('skill send-note text="Hello; see you \\"soon\\"" to=Anna; home')
        self.assertEqual((step.options, after.name), ({"text": 'Hello; see you "soon"', "to": "Anna"}, "home"))
        self.assertEqual([s.name for s in parse('type size="5; key enter')], ["type", "key"])  # elsewhere an inch sign stays an inch sign

    def test_a_skill_gets_its_inputs(self):
        step = one('skill send-note title="My day" count=3 empty=""')
        self.assertEqual((step.text, step.options), ("send-note", {"title": "My day", "count": "3", "empty": ""}))

    def test_what_is_wrong_is_said_before_anything_runs(self):
        for spec, part in (
            ("fly", "unknown step «fly»"), ("home 1", "numbers"), ("wait", "numbers"), ("wait 61", "between"), ("wait x", "number expected"),
            ("wait nan", "number expected"), ("swipe 1 2 3", "numbers"), ("tap", "needs"), ("type", "text expected"), ('type ""', "text expected"),
            ("key", "needs a key"), ("key hyper+x", "unknown key"),
            ("key keyboard enter", "unknown key «keyboard»"), ("set Wi-Fi", "write: set Wi-Fi on"), ("scroll x", "write: scroll down"),
            ("scroll down 0", "at most"),
            ("scroll to", "write: scroll"), ("flick away", "write: flick left"), ("rotate landscape", "write: rotate left"),
            ("rotate", "left, right or upright"), ("drag 1 2", "write: drag"), ("look 5 5 1 1", "left top right bottom"),
            ("expect x t=99", "between"), ("tap x nth=0", "between"), ("skill", "name of a skill"), ("skill a b", "name=value"), ("skill a b= c", "name=value"),
            ("name Cart", "write: name 12 Cart"), ("name 3 back", "«back» is a step, choose another name; write: name 3 Cart"), ('name 3 " Back"', "is a step"),
        ):
            with self.subTest(spec), self.assertRaises(PhoneError) as e:
                parse(f"home; {spec}")
            self.assertEqual(e.exception.code, "BAD_STEP")
            self.assertIn(part, e.exception.detail)
            self.assertIn("step 2", e.exception.detail)

    def test_every_error_shows_one_right_step_to_copy(self):
        for spec, better in (
            ("tapp Wi-Fi", "tap Wi-Fi"), ("Opne Settings", "open Settings"), ("typ Hello you", "type Hello you"), ("fly away", "tap Wi-Fi"),
            ("wait 90", "wait 60"),
            ("tap 501 10", "tap 250 300"), ("tap 250,300", "tap 250 300"), ("toggle Bluetooth", "set Bluetooth on"), ("go to Settings", "open Settings"),
            ("press home", "home"), ("select all", "key cmd+a"), ("delete the message", "tap Delete"), ("send", "tap Send"), ("scroll right", "flick left"),
            ("set Wi-Fi", "set Wi-Fi on"), ("scroll down 50", "scroll down 3"), ("look 9 9 1 1", "look 0 0 500 300"), ("back to Settings", "back"),
            ("Allgemein", "tap Allgemein"), ("go to", "open Settings"),
        ):
            with self.subTest(spec), self.assertRaises(PhoneError) as e:
                parse(spec)
            shown = e.exception.detail.rpartition("; write: ")[2]
            self.assertEqual(shown, better)
            self.assertEqual(len(parse(shown)), 1)

    def test_whatever_is_shown_to_copy_is_right(self):
        for step in [*EXAMPLES.values(), *(step.format("Wi-Fi") for step in UNCLEAR.values()), *WHOLE]:
            with self.subTest(step):
                self.assertEqual(one(step).source, step)
        alone = {"home", "back", "apps", "clear", "look", "read", "skill", "status", "connect", "pause"}
        self.assertEqual({one(step).name for step in EXAMPLES.values()} | alone, set(STEPS))

    def test_nothing_follows_a_pause(self):
        """Only the person ends it. Who meant «wait a moment» would lock themselves out."""
        self.assertEqual([step.name for step in parse("tap Play; pause")], ["tap", "pause"])
        with self.assertRaises(PhoneError) as e:
            parse("tap Play; pause; tap Next")
        self.assertEqual(e.exception.code, "BAD_STEP")
        self.assertIn("wait 1", e.exception.detail)

    def test_too_many_steps(self):
        with self.assertRaises(PhoneError):
            parse("home;" * (MAX_STEPS + 1))

    def test_callers_can_add_steps(self):
        self.assertEqual(parse("shot a.png", extra=("shot",))[0].text, "a.png")

    def test_the_person_reads_what_a_step_is_about_but_never_what_is_typed(self):
        for spec, what in (("tap Wi-Fi", "Wi-Fi"), ("tap 12", "12"), ("set Dark Mode on", "Dark Mode"), ("open Settings", "Settings"), ("key cmd+l", "cmd+l"),
                           ("expect Off t=5", "Off"), ("home", ""), ("wait 2", ""), ("tap " + "long " * 20, ("long " * 20)[:40]),
                           ("type my secret", "9"), ("paste my secret", "9"), ("read", ""), ("read all back", "all")):
            with self.subTest(spec=spec):
                self.assertEqual(about(one(spec)), what)

    def test_close_means_an_app(self):
        for spec, name in (("close", ""), ("close Notes", "Notes"), ('close "App Store"', "App Store"), ("close the Notes app", "Notes"),
                           ("quit Notes", "Notes"),
                           ("force quit Notes", "Notes"), ("Close app Notes", "Notes"), ("close App Store", "App Store"),
                           ("quit App Store", "App Store"), ("close this app", ""),
                           ("close the current app", ""), ("quit", ""), ("close it", "")):
            with self.subTest(spec):
                step = one(spec)
                self.assertEqual((step.name, step.text, about(step)), ("close", name, name))
        for spec in "close the dialog", "close popup", "close this tab", "close the keyboard", "close the cookie banner":
            with self.subTest(spec), self.assertRaisesRegex(PhoneError, "closes an app, not a part of its page; write: tap Close"):
                parse(spec)

    def test_the_wheels(self):
        for spec, text, which in (("pick 7:30", "7:30", ()), ("pick 15 nth=2", "15", (2,)), ('pick "24 December 2026"', "24 December 2026", ()),
                                  ("pick Finland", "Finland", ())):
            step = one(spec)
            self.assertEqual((step.name, step.text, step.numbers, about(step)), ("pick", text, which, text))
        for spec, better in (("pick", "pick 7:30"), ("set the time to 7:45 pm", "pick 7:45 pm"), ("set 7:45", "pick 7:45")):
            with self.assertRaises(PhoneError) as e:
                parse(spec)
            self.assertTrue(e.exception.detail.endswith(f"write: {better}"), e.exception.detail)
        self.assertEqual(one("set Alarm 7:45 on").name, "set")

    def test_which_steps_press_whatever_is_there(self):
        for spec in ("tap 1 2", "hold 1 2", "double 1 2", "drag 1 2 to A", "drag A to 1 2", "swipe 1 2 3 4", "flick up", "back", "key enter",
                     "key cmd+a backspace", "pinch in", "pinch in 1 2", "close"):
            self.assertTrue(blind(one(spec)), spec)
        for spec in ("tap 1", "tap A", "hold A", "drag A to 2", "pinch in A", "key esc", "key cmd+c", "key keyboard", "type a", "clear", "home", "open A",
                     "apps", "scroll down", "wait 1", "expect A", "look", "set 1 2 on", "rotate left", "close Notes", "pick 7:30"):
            self.assertFalse(blind(one(spec)), spec)

    def test_which_steps_must_change_something(self):
        for spec in "tap A", "back", "key enter", "key tab enter", "scroll down", "paste a", "apps":
            self.assertTrue(shows(one(spec)), spec)
        for spec in "type .", "clear", "home", "open A", "key tab shift+Tab left", "key cmd+C", "key alt+left", "look":
            self.assertFalse(shows(one(spec)), spec)

    def test_every_step_is_described(self):
        self.assertEqual(len(describe().splitlines()), len(STEPS))


if __name__ == "__main__":
    unittest.main()
