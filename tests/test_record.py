# SPDX-License-Identifier: FSL-1.1-MIT
import math
import os
import re
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import phone_double as d

from mirrorhand import guard, keymap, phone, record, skills
from mirrorhand.model import WIDTH, Element, PhoneError, Screen
from mirrorhand.record import Recorder

LAYOUT = keymap.LAYOUTS["ch"]
APPS = {"Settings": "settings", "Notes": "notes", "Mail": "mail", "Shop": "shop", "Clock": "clock", "Maps": "maps", "Music": "music", "Tools": "tools"}
HOME = d.page("", *(d.app(name, x, y, "tools" * (name == "Tools")) for name, x, y in zip(APPS, (75, 192, 308, 425) * 2, (135,) * 4 + (260,) * 4, strict=True)))


def digit(n):
    def press(phone):
        phone.typed = getattr(phone, "typed", "") + n
        if len(phone.typed) == 4:
            phone.go("vault")
    return press


PAD = [d.button(str(n), digit(str(n)), x=130 + 120 * ((n - 1) % 3), y=400 + 100 * ((n - 1) // 3), size=30) for n in range(1, 10)]
PAGES = {
    "home": HOME,
    "settings": d.page("Settings", d.switch("Airplane Mode"), d.row("Wi-Fi", "Office", "wifi"), d.row("Bluetooth", "On", "bluetooth"),
                       *(d.row(f"Entry {c}") for c in "ABCDEFGHIJKLMNOP"), d.row("General", to="general"), d.row("Privacy", to="privacy")),
    "wifi": d.page("Wi-Fi", d.switch("Wi-Fi"), d.text("My Networks"), d.row("Office"), d.row("Guest", to="join"), back="settings"),
    "join": d.page("Guest", d.field("Password", "wifi", secret=True), d.button("Join", "wifi", y=300), back="wifi"),
    "bluetooth": d.page("Bluetooth", d.switch("Bluetooth"), d.text("My Devices"), d.row("Headphones"), back="settings"),
    "general": d.page("General", d.row("About", to="about"), d.row("Software Update"), back="settings"),
    "about": d.page("About", d.row("Name", "iPhone"), d.row("Model", "15"), back="general"),
    "notes": d.page("Notes", d.icon("plus", "new"), d.row("Shopping", to="note"), d.row("Ideas", to="note")),
    "new": d.page("New Note", d.field("Title", "note"), d.button("Done", "notes", y=900), back="notes"),
    "note": d.page("Shopping", d.text("Milk"), back="notes"),
    "mail": d.page("Inbox", d.row("Kim"), d.row("Alex"), d.row("Robin"), d.icon("star", "", 450, 300)),
    "privacy": d.page("Privacy", d.row("Location")),
    "shop": d.page("Shop", d.field("Search", "results", icon="search")),
    "results": d.page("Results", d.text("milk"), d.row("Oat drink", to="item"), back="shop"),
    "item": d.page("Oat drink", d.button("Add to basket", y=650), d.icon("heart", y=500), d.icon("share", y=560), back="results"),
    "clock": d.page("Clock", d.row("Alarm")),
    "maps": d.page("Maps", d.row("Go home")),
    "music": d.page("Music", d.row("Library")),
    "tools": d.page("", d.text("Tools", x=226, y=300), d.app("Compass", 130, 400, "clock"), d.app("Level", 250, 400, "clock")),
    "lock": d.page("", d.text("Enter Passcode", x=190, y=250), *PAD),
    "vault": d.page("Vault", d.row("Documents")),
}


class Recorded(unittest.TestCase):
    """A person does something on the simulated iPhone, and it is recorded."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for name, value in {"MIRRORHAND_HOME": str(self.folder / "home")}.items():
            patch = mock.patch.dict(os.environ, {name: value})
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, page="home", pages=None, layout="ch"):
        self.phone = d.SimPhone({**PAGES, **(pages or {})}, APPS, page)
        self.recorder = Recorder(keymap.LAYOUTS[layout], keymap.NAMED)
        self.hand = d.Hand(self.phone, self.recorder, layout)
        return self.hand

    def finish(self, name="Try this", **more):
        self.skill = self.recorder.finish(self.phone.screen(), name, **more)
        return self.skill

    def lines(self):
        """What stands in the act block."""
        return self.finish().text.split("```act\n")[1].split("\n```")[0].splitlines()

    def steps(self):
        """The same without remarks."""
        return [line.split("  # ")[0] for line in self.lines()]

    def replay(self, page="home", inputs=None, pages=None, prepare=lambda phone: None):
        """Save it, load it, and run it on another phone."""
        phone = d.SimPhone({**PAGES, **(pages or {})}, APPS, page)
        prepare(phone)
        saved = skills.save(replace(self.finish(), draft=False), replace_other=True)
        with mock.patch.object(skills, "time", phone.clock):
            self.report = skills.run(saved, phone, inputs)
        return phone


class Flows(Recorded):
    def test_done_once_and_repeated_from_somewhere_else(self):
        h = self.start()
        h.home()
        h.tap("Settings")
        h.move(250, 800, 250, 300)
        h.tap("General", dx=80)
        h.tap("About", dx=150, dy=9)
        self.assertEqual(self.lines(), [
            'open "Settings"  # then "Settings"',
            'scroll to "General"',
            'tap "General"  # was at 238,820; then "About" or "Software Update"',
            'tap "About"  # was at 238,180; then "Name" or "Model"'])
        phone = self.replay("about")
        self.assertTrue(self.report.ok, self.report)
        self.assertEqual([x for x in phone.log if "scroll" not in x], ["open Settings", "tap General", "tap About"])
        self.assertEqual(self.report.fixes, ())

        skills.keep(self.report, self.folder / "reference")  # and from now on it is a test
        self.replay()
        self.assertEqual(skills.check(self.report, skills.kept(self.folder / "reference")), [])

    def test_an_icon_is_kept_as_a_picture_and_found_when_it_has_moved(self):
        h = self.start()
        h.home()
        h.tap("Notes")
        h.tap((452, 84))
        h.tap("Title")
        h.write("Milk, Käse & 3 Eier!")
        h.tap("Done")
        lines = self.lines()
        self.assertEqual([re.sub("icon-[0-9a-f]{6}", "icon-X", x) for x in lines], [
            'open "Notes"  # then "Notes"',
            'tap 450 81  # looks like icon-X.png; then "New Note"',
            'tap "Title"  # empty field at 66,175',
            "type Milk, Käse & 3 Eier!",
            'tap "Done"  # was at 250,900; then "Notes"'])
        moved = {"notes": d.page("Notes", d.icon("plus", "new", x=380), d.icon("share", x=450), d.row("Shopping"), d.row("Plans"))}
        phone = self.replay(pages=moved)
        self.assertTrue(self.report.ok, self.report)
        self.assertEqual(phone.log, ["open Notes", "tap plus", "tap Title", "type Milk, Käse & 3 Eier!", "tap Done"])
        self.assertIn("tap 380 8", self.report.fixes[0].new)
        [picture] = (skills.store.home() / "skills" / "try-this").glob("*.png")
        self.assertIn(picture.name, lines[1])

    def test_a_switch_is_set_to_what_it_was_set_to(self):
        h = self.start("wifi")
        h.tap((420, 180))
        h.move(5, 500, 300, 510, 0.3, does="back")
        h.tap("Bluetooth")
        h.tap((416, 180))
        h.tap((416, 180), then=0.6)
        self.assertEqual(self.lines(), [
            'expect "Wi-Fi"  # it begins on this page',
            'set "Wi-Fi" on  # was at 416,180',
            'back  # then "Settings"',
            'tap "Bluetooth"  # was at 238,300; then "My Devices" or "Headphones"',
            'set "Bluetooth" on  # was at 416,180',
            'set "Bluetooth" off  # was at 416,180'])
        phone = self.replay("wifi", prepare=lambda p: p.on.add("Wi-Fi"))
        self.assertTrue(self.report.ok, self.report)
        self.assertEqual(phone.on, {"Wi-Fi"})  # it was on already, and is not turned off

    def test_what_an_agent_does_can_be_recorded_too(self):
        """Its steps arrive as whole gestures."""
        h = self.start()
        h.tell("consumer", usage="home")
        h.wait(1)
        h.tell("touch", x=3840, y=1250)  # Notes
        self.phone.go("notes")
        h.wait(1)
        h.tell("touch", x=1300, y=1667, hold=0.8)  # Shopping
        h.wait(1)
        h.tell("path", points=[[5000, 7000], [5000, 6000], [5000, 5000]], pause=0.2, rest=0.5)
        h.wait(1)
        for name, more in (("shop", {"ms": 100}), ("clock", {})):
            h.tell("swipe", x1=9000, y1=5000, x2=1000, y2=5000, **more)
            self.phone.go(name)
            h.wait(1)
        h.tell("type", text="two words\nand more\t")
        h.wait(2)
        h.tell("key", combo="cmd+a backspace", repeat=2)
        h.tell("consumer", usage="volup")
        self.assertEqual(self.steps(), [
            'open "Notes"', 'hold "Shopping" s=0.8', "scroll down 0.3", "flick left", "flick left", "type {text}", "key enter", "type {text2}", "key tab",
            "key cmd+a cmd+a backspace backspace", "# the button «volup», which no step can press yet"])

    def test_what_it_says_about_itself(self):
        h = self.start("mail")
        h.tap("Kim")
        s = self.finish(" Post von  <Kim> ")
        self.assertEqual((s.name, s.description), ("post-von-kim", 'Post von Kim. On the iPhone: tap "Kim"'))
        self.assertIn("\n# Post von <Kim>\n", s.text)
        self.assertEqual(self.finish(description="Opens\nthe mail").description, "Opens the mail")
        self.assertEqual(self.finish("x" * 80).name, "x" * 64)
        with self.assertRaisesRegex(PhoneError, "BAD_SKILL"):
            self.finish("...")

    def test_nothing_was_done(self):
        self.start()
        for prepare in (lambda: None, lambda: self.hand.tell("consumer", usage="lock"), lambda: self.hand.tell("something new")):
            prepare()
            with self.assertRaisesRegex(PhoneError, "BAD_SKILL nothing was recorded"):
                self.finish()


    def test_a_recording_that_nobody_stops(self):
        """Everything it keeps has a picture with it."""
        h = self.start("mail")
        with mock.patch.object(record, "MOST", 3):
            for what in ("Kim", "Alex", "Robin", "Kim", "Alex"):
                h.tap(what, then=1)
        self.assertEqual(self.steps(), ['expect "Inbox"', 'tap "Kim"', 'tap "Alex"', 'tap "Robin"',
                                        "# left out: everything from here on, because the recording was too long"])


class Reading(Recorded):
    """The texts of a screen take 100 ms and more, the next letter does not wait for them."""

    def test_only_when_something_begins(self):
        def do(h):
            for act in (lambda: h.tap("Title"), lambda: h.write("Milk and bread"), lambda: h.key("enter"), lambda: h.move(250, 800, 250, 300),
                        lambda: h.key("backspace"), lambda: h.key("backspace"), lambda: h.tap((49, 81)), h.home, lambda: h.tap("Settings"),
                        lambda: h.wheel(600)):
                before = len(read)
                act()
                yield len(read) - before

        read = []
        h = self.start("new")
        self.assertEqual(sum(do(h)), 0)
        text = self.finish().text
        h = self.start("new")
        h.tell = lambda cmd, **more: self.recorder.input(
            {"t": self.phone.clock.now, "cmd": cmd, **more}, lambda: read.append(cmd) or self.phone._now())
        times = list(do(h))
        self.assertEqual(times[:9], [1, 1, 1, 1, 1, 0, 1, 1, 1], read)
        self.assertLess(times[9], 6)  # with every new hold of the two fingers
        self.assertEqual(self.finish().text, text)

    def test_an_error_of_the_reader_does_not_pass_for_a_broken_event(self):
        r = Recorder(LAYOUT, keymap.NAMED)
        for error in (IndexError, TypeError("texts")):
            with self.assertRaisesRegex(RuntimeError, "the screen of this moment cannot be read"):
                r.input({"cmd": "touch", "t": 1, "x": 5000, "y": 5000}, mock.Mock(side_effect=error))
        r.input({"cmd": "touch", "t": 1, "x": "a", "y": 5000}, lambda: HOME)  # and this is one
        r.input({"cmd": "finger", "t": 1, "x": 5000, "y": 5000, "phase": "move"}, mock.Mock(side_effect=AssertionError))  # it never came down
        self.assertEqual(r.acts, [])


class RealRecognition(Recorded):
    def test_recorded_and_repeated_with_the_text_recognition_of_windows(self):
        """It misreads some things, joins others, and never reads a page twice in exactly the same way."""
        h = self.start()
        self.phone.eyes = d.windows_ocr
        h.home()
        h.tap((80, 130))  # Settings
        h.tap((300, 245))  # Wi-Fi
        h.tap((420, 183))  # the switch
        h.tap((52, 84))  # back
        h.move(250, 800, 250, 150)
        h.tap((200, next(t.y for t in self.phone.things() if t.text == "General")))
        h.tap((330, 178))  # About
        self.assertEqual([x.replace("WI-FI", "Wi-Fi") for x in self.steps()], [
            'open "Settings"', 'tap "Wi-Fi"', 'set "Wi-Fi" on', "back", 'scroll to "General"', 'tap "General"', 'tap "About"'])

        def eyes(phone):
            phone.eyes = d.windows_ocr
        phone = self.replay("notes", prepare=eyes)
        self.assertEqual((self.report.ok, phone.name, phone.on), (True, "about", {"Wi-Fi"}), self.report)


class Touches(Recorded):
    def test_the_label_counts_and_not_the_value(self):
        for place in ((60, 240), (300, 262), (430, 240), (470, 215)):  # label, empty place, value with an arrow, right end
            with self.subTest(place):
                self.start("settings").tap(place)
                self.assertEqual(self.lines()[1], 'tap "Wi-Fi"  # was at 238,240; then "My Networks" or "Guest"')

    def test_a_tab_with_its_label(self):
        bar = [d.icon("star", "clock", 130, 1000), d.text("Favourites", x=90, y=1035, fixed=True), d.icon("heart", "maps", 370, 1000),
               d.text("Likes", x=350, y=1035, fixed=True)]
        self.start("mail", {"mail": d.page("Inbox", d.row("Kim"), *bar)}).tap((372, 998))
        self.assertEqual(self.steps()[1:], ['tap "Likes"'])

    def test_the_same_text_twice(self):
        rows = [d.text("Home address"), d.button("Edit", "clock", 400, 230), d.text("Work address", y=400), d.button("Edit", "maps", 400, 450)]
        self.start("mail", {"mail": d.page("Kim", *rows)}).tap((400, 450))
        self.assertIn('tap "Edit"  # beside "Work address"; was at 400,450', self.lines()[1])
        above = [d.text("One more line", y=170), d.text("Home address", y=300), d.button("Edit", "clock", 400, 350),
                 d.text("Work address", y=500), d.button("Edit", "maps", 400, 550)]
        phone = self.replay("mail", pages={"mail": d.page("Kim", *above)})
        self.assertEqual((self.report.ok, phone.name), (True, "maps"), self.report)

        same = [d.button("Edit", "clock", 130, 300), d.button("Edit", "maps", 370, 300)]  # only the place tells them apart
        self.start("mail", {"mail": d.page("", *same)}).tap((370, 300))
        self.assertIn('tap "Edit"  # was at 370,300', self.lines()[-1])

    def test_a_link_in_a_paragraph(self):
        words = "By going on you accept our terms and the rest"
        self.start("mail", {"mail": d.page("Welcome", d.text(words, y=600), d.text("All about you", y=560))}).tap((330, 600))
        self.phone.go("clock")
        self.hand.wait(1)
        self.assertRegex(self.lines()[1], r'tap 330 600  # beside "By going on [a-z ]+ rest" at \d+,600')
        long = words + ", which can be found at the end of this page"
        self.start("mail", {"mail": d.page("Welcome", d.text(long, y=600, size=11))}).tap(long)
        self.phone.go("clock")
        self.hand.wait(1)
        self.assertIn('tap "By going on you accept our terms and*"  # was at', self.lines()[1])

    def test_texts_that_look_like_something_else(self):
        for text in ('Say "hi"', "a; tap b", "{x}", "# one", "3", "Total: 12 kg", "A\\B", "50 60"):
            with self.subTest(text):
                self.start("mail", {"mail": d.page("Things", d.row("First"), d.row(text, to="clock"))}).tap((60, 240))
                self.finish()
                line = self.skill.steps[-1]
                self.assertEqual((line.step.name, self.skill.inputs), ("tap", {}))
                phone = self.replay("mail", pages={"mail": d.page("Things", d.row("First"), d.row(text, to="clock"))})
                self.assertEqual((self.report.ok, phone.name), (True, "clock"), self.report)

    def test_a_place_without_any_text(self):
        h = self.start("item")
        h.tap((452, 502), then=0.5)  # heart
        h.tap((250, 300), then=0.5)  # nothing at all
        first, second = self.lines()[1:]
        self.assertRegex(first, r'tap 450 500  # beside "Add to basket" at 250,650; looks like icon-\w+\.png')
        self.assertEqual(second, "tap 250 300  # only a place, there is nothing to recognise it by")
        moved = {"item": d.page("Oat drink", d.button("Add to basket", y=590), d.icon("heart", y=440), d.icon("share", y=500))}
        self.assertEqual(self.replay("item", pages=moved).log[0], "tap heart")

    def test_an_icon_at_the_end_of_a_row_is_not_the_row(self):
        rows = [d.row("Kim", to="note"), d.row("Alex", to="note"), d.row("Robin", to="note"), *(d.icon("star", "clock", 410, 180 + 60 * i) for i in range(3))]
        for place in ((415, 236), (390, 226)):  # beside the drawing too
            self.start("mail", {"mail": d.page("Inbox", *rows)}).tap(place)
            self.assertRegex(self.lines()[1], r'tap 410 240  # beside "Alex" at 238,240; looks like icon-\w+\.png; then "Clock"')
        later = d.page("Inbox", d.row("Pat"), *rows[:3], *(d.icon("star", "clock", 410, 240 + 60 * i) for i in range(3)))
        self.assertEqual(self.replay("mail", pages={"mail": later}).name, "clock")

    def test_icons_that_have_a_name(self):
        self.start("mail", {"mail": d.page("Inbox", d.icon("bin", "clock", name="delete"), d.row("Kim"))}).tap((470, 100))  # beside the drawing
        self.assertRegex(self.lines()[1], r'tap "delete"  # was at 450,81; looks like icon-\w+\.png; then "Clock"')
        later = d.page("Inbox", d.icon("bin", "clock", x=390), d.icon("share", "maps"), d.row("Kim"))  # moved, and today its name is not known
        self.assertEqual(self.replay("mail", pages={"mail": later}).name, "clock")
        self.assertIn('tap "delete"  # was at 390,81', self.report.fixes[0].new)

        tab = d.icon("search", "clock", 380, 1000, name="search"), d.text("Search", x=354, y=1035, fixed=True)
        self.start("mail", {"mail": d.page("Inbox", d.row("Kim"), *tab)}).tap((380, 1000))
        self.assertIn('tap "search"  # was at 380,1000', self.lines()[1])  # a drawing and its label are one thing

    def test_the_surface_under_the_finger_decides(self):
        """At the upper edge of the field, the text above is nearer than its own."""
        for place in ((60, 184), (143, 193), (300, 184)):
            self.start("mail", {"mail": d.page("Kim", d.text("Hello there"), d.field("Message", "clock"))}).tap(place)
            self.assertIn('tap "Message"', self.lines()[1])
        for place in ((469, 259), (30, 222)):  # the line between two rows is not an unknown icon
            self.start("mail", {"mail": d.page("Inbox", d.row("Kim", to="maps"), d.row("Alex", to="clock"), d.row("Robin"))}).tap(place)
            self.assertIn('tap "Alex"', self.lines()[1])

    def test_a_text_that_could_not_be_read(self):
        r = Recorder(LAYOUT, keymap.NAMED)
        page = Element("text", 250, 81, 60, 20, "Title"), Element("text", 250, 540, 200, 20, "…")
        r.input({"cmd": "touch", "t": 1, "x": 5000, "y": 5000}, Screen(page, 1080))
        self.assertIn('\ntap 250 540  # only a place', r.finish(Screen((), 1080), "x").text)

    def test_a_switch_without_a_label(self):
        lone = Element("switch", 416, 200, 72, 36, state="off")
        page = Screen((Element("text", 250, 81, 90, 20, "Title"), lone), 1080, frame=1)
        r = Recorder(LAYOUT, keymap.NAMED)
        r.input({"cmd": "touch", "t": 1, "x": 8320, "y": 1852}, page)
        after = Screen((page.elements[0], Element("switch", 416, 200, 72, 36, state="on")), 1080, frame=2)
        self.assertIn('tap 416 200  # beside "Title" at 250,81', r.finish(after, "x").text)

    def test_only_with_texts_and_without_pictures(self):
        rows = tuple(Element("text", 80, y, 60, 20, t) for t, y in (("One", 200), ("Two", 260)))
        r = Recorder(LAYOUT, keymap.NAMED)
        r.input({"cmd": "touch", "t": 1, "x": 1600, "y": 2407}, Screen(rows, 1080))
        self.assertIn('tap "Two"  # was at 80,260; then "Three"', r.finish(Screen((Element("text", 80, 200, 60, 20, "Three"),), 1080), "x").text)


    def test_the_very_top_of_the_screen(self):
        """There iOS scrolls a list back to its beginning. The clock is not a target."""
        self.start("mail", {"mail": d.page("Inbox", *(d.row(f"Mail {n}") for n in range(40)), down=900)}).tap((60, 30))
        self.assertEqual(self.steps(), ['expect "Inbox"', "tap 60 30"])


class Apps(Recorded):
    def test_from_the_home_screen_without_the_home_button(self):
        for dy in (0, 47):  # the icon, its name
            self.start().tap("Notes", dy=dy)
            self.assertEqual(self.steps(), ['open "Notes"'])

    def test_with_the_search_of_the_iphone(self):
        """A few letters, then Enter or a touch. An app is opened by its name: that also works when the search offers other things first."""
        found = [d.app("Settings", 87, 160), d.app("Set Timer", 199, 160, "clock")]
        weather = {"weather": d.page("Weather", d.row("Bern"))}
        for button, words, things, end, want in (
                (False, "weather", [d.app("Weather", 87, 160, "weather")], "enter", ['open "Weather"']),
                (False, "sett", found, "enter", ['open "Settings"']), (True, "Settings", found, "enter", ['open "Settings"']),
                (True, "set", found, "Settings", ['open "Settings"']), (False, "settings", found[1:], "enter", ["key cmd+space", "type settings", "key enter"]),
                (False, "sett", [d.row("Settings", to="settings")], "Settings", ["key cmd+space", "type sett", 'tap "Settings"'])):
            with self.subTest(words, end=end, button=button):
                field = d.field("Search here", "weather" if "weather" in words else "settings", icon="search", y=1010, active=True)
                h = self.start("home", {**weather, "search": d.page("", field, *things)})
                h.home()
                if button:
                    h.tell("consumer", usage="search")
                else:
                    h.press(keymap.NAMED["space"], 8)
                self.phone.show("search")
                h.wait(0.5)
                h.write(words)
                if end == "enter":
                    h.key("enter")
                    h.wait(1.5)
                else:
                    h.tap(end)
                self.assertEqual([step for step in self.steps() if step != "home"], want)
                if "weather" in words:
                    self.assertEqual(self.lines(), ['open "Weather"  # then "Weather"'])  # although it was typed
                elif len(want) == 1:
                    self.assertEqual(self.replay("mail").name, "settings")

    def test_when_only_the_names_were_recognised(self):
        """And in the middle of the icon a number that is another one tomorrow."""
        names = [Element("text", x, y, 50, 14, name) for (x, y), name in zip([(x, y) for y in (182, 307) for x in (75, 192, 308, 425)], APPS, strict=True)]
        for y in (135, 182):
            r = Recorder(LAYOUT, keymap.NAMED)
            r.input({"cmd": "touch", "t": 1, "x": 192 * 20, "y": round(y * 10_000 / 1080)}, Screen((*names, Element("text", 192, 135, 30, 30, "17")), 1080))
            self.assertIn('\nopen "Notes"\n', r.finish(Screen((), 1080), "x").text)

    def test_over_several_pages_of_the_home_screen(self):
        pages = {"first": d.page("", d.text("Monday", x=60, y=200)), "home": HOME}
        h = self.start("first", pages)
        h.tell("consumer", usage="home")
        h.wait(1)
        self.phone.sides["first", "left"] = "home"
        h.move(400, 500, 80, 510, 0.12, does="flick left")
        h.tap("Clock")
        self.assertEqual(self.steps(), ['open "Clock"'])

    def test_a_folder_is_opened_and_not_searched_for(self):
        h = self.start()
        h.home()
        h.tap("Tools")
        h.tap("Compass")
        self.assertEqual(self.steps()[:2], ["home", 'tap "Tools"'])

    def test_what_only_looks_like_an_app(self):
        """A name in the right column, but a page with a title."""
        names = "Kim", "Alex", "Robin", "Sam", "Toni", "Luca", "Mika", "Noa"
        friends = [d.app(n, x, y, "clock") for n, x, y in zip(names, (75, 192, 308, 425) * 2, (200,) * 4 + (330,) * 4, strict=True)]
        h = self.start("mail", {"mail": d.page("Friends", *friends)})
        h.tap("Kim")
        self.assertEqual(self.steps(), ['expect "Friends"', 'tap "Kim"'])

    def test_home_and_the_open_apps(self):
        h = self.start("mail")
        h.move(250, 1075, 250, 500, 0.15, does="home")
        h.move(250, 1075, 250, 600, 0.5, rest=0.75, does="apps")
        h.tell("consumer", usage="home")
        h.wait(0.3)
        h.tell("consumer", usage="home")
        h.wait(1)
        h.tell("consumer", usage="home")
        h.wait(1)
        h.tell("consumer", usage="apps")
        h.press(keymap.NAMED["space"], 8)
        h.wait(2)
        h.tell("consumer", usage="search")
        h.press(0x0B, 8)  # cmd+h
        self.assertEqual(self.steps(), ["home", "apps", "apps", "home", "apps", "key cmd+space", "key cmd+space", "home"])


class Moves(Recorded):
    def test_pages_and_rows(self):
        h = self.start("mail")
        self.phone.sides["mail", "left"] = "clock"
        self.phone.sides["clock", "right"] = "mail"
        h.move(400, 500, 80, 510, 0.12, does="flick left")
        h.move(80, 500, 400, 510, 0.12, does="flick right")
        h.move(400, 240, 150, 244, 0.6)
        self.phone.pages["mail"] = d.page("Inbox", d.row("Kim"), d.row("Alex"), d.row("Robin"), d.button("Delete", x=430, y=240))
        h.move(400, 300, 150, 304, 0.12)  # fast, but only a row
        self.assertEqual(self.lines(), [
            'expect "Inbox"  # it begins on this page', "flick left", "flick right",
            'swipe 400 240 150 244 ms=600  # beside "Alex" at 64,240', 'swipe 400 300 150 304 ms=120  # beside "Robin" at 71,300'])
        phone = self.replay("mail", pages={"mail": d.page("Inbox", d.row("Pat"), d.row("Kim"), d.row("Alex"), d.row("Robin"))},
                            prepare=lambda p: p.sides.update({("mail", "left"): "clock", ("clock", "right"): "mail"}))
        self.assertEqual(phone.log, ["flick left", "flick right", "swipe 400 300 150 304", "swipe 400 360 150 364"], self.report)

    def test_a_drag_moves_with_what_is_beside_it(self):
        h = self.start("mail")
        h.move(440, 180, 440, 300, 0.5, before=0.75, does="drag 440 180 to 440 300")
        self.assertEqual(self.steps()[1:], ["drag 440 180 to 440 300"])
        phone = self.replay("mail", pages={"mail": d.page("Inbox", d.row("Pat"), d.row("Kim"), d.row("Alex"), d.row("Robin"))})
        self.assertEqual(phone.log, ["drag Kim to Robin"])

    def test_a_window_that_is_pulled_down(self):
        h = self.start("mail")
        h.move(250, 90, 250, 700, 0.3)
        self.assertEqual(self.steps()[1:], ["swipe 250 90 250 700 ms=300"])

    def test_scrolling(self):
        h = self.start("settings")
        h.move(250, 800, 250, 700, 0.5, rest=0.5)
        h.move(250, 700, 250, 800, 0.5, rest=0.5)  # and back
        self.assertRaisesRegex(PhoneError, "BAD_SKILL", self.finish)
        h.move(250, 800, 250, 500, 0.5, rest=0.5)
        h.move(250, 800, 250, 500, 0.5)  # let go in motion, so a real list glides on
        self.assertEqual(self.steps()[1:], ["scroll down 1.4"])
        h.move(250, 300, 250, 900, 0.5, rest=0.5)
        self.assertEqual(self.steps()[1:], ["scroll down 0.5"])
        h.move(250, 300, 250, 900, 0.5, rest=0.5)
        self.assertEqual(self.steps()[1:], ["scroll up 0.5"])
        h.tap("Wi-Fi")  # it had been there from the start
        self.assertEqual(self.steps()[1:], ['tap "Wi-Fi"'])

    def test_one_step_moves_as_far_as_the_phone_takes_it(self):
        self.assertEqual((record.PAGE, d.PAGE), (phone.PAGE, phone.PAGE * d.HEIGHT))
        self.assertEqual(skills.TO_THE_TOP, f"tap {WIDTH * 0.71:g} 10")

    def test_the_wheel_of_the_mouse(self):
        """On a long way the window sets down a second finger before it lifts the first, as with two thumbs that take turns."""
        pages = {"long": d.page("Long", *(d.row(f"Item {i}", to="note" if i == 70 else "") for i in range(90)))}
        for by, y in ((108, 540), (2700, 950), (820, 900)):
            with self.subTest(by, y=y):
                h = self.start("long", pages)
                h.wheel(by, y=y)
                self.assertEqual(self.steps()[1:], [f"scroll down {by / d.PAGE:.1f}"])
                h.wheel(-by, y=y)
                self.assertRaisesRegex(PhoneError, "BAD_SKILL", self.finish)
                self.start("long", pages).wheel(-by, y=y)
                self.assertEqual(self.steps()[1:], [f"scroll up {by / d.PAGE:.1f}"])
        h = self.start("long", pages)
        h.wheel(3700)
        h.tap("Item 70")
        self.assertEqual(self.steps()[1:], ['scroll to "Item 70"', 'tap "Item 70"'])
        self.assertEqual(self.replay("long", pages=pages).name, "note")

    def test_the_second_finger_comes_down_and_nothing_is_left_to_do(self):
        h = self.start("mail")
        h.finger("down", 60, 500)
        for i in range(30):
            h.wait(0.01)
            h.finger("move", 60, 500 - 13 * i)
        h.finger("down", 60, 180, n=2)  # there is «Kim», but this is no tap
        h.wait(0.03)
        h.finger("up")
        h.wait(0.1)
        h.finger("up", n=2)
        self.assertEqual(self.steps(), ['expect "Inbox"', "scroll down 0.6"])
        h = self.start("mail")  # sideways at the edge of the glass, where the first one has hardly any room
        h.finger("down", 450, 500)
        h.wait(0.05)
        h.finger("move", 460, 500)
        h.finger("down", 50, 500, n=2)
        h.wait(0.032)
        h.finger("up")
        for i in range(1, 21):
            h.wait(0.01)
            h.finger("move", 50 + 15 * i, 500, n=2)
        h.wait(0.2)
        h.finger("up", n=2)
        self.assertEqual(self.steps(), ['expect "Inbox"', "swipe 50 500 350 500 ms=432"])

    def test_two_fingers(self):
        for factor, word in ((2.7, "out"), (0.4, "in")):
            h = self.start("maps")
            h.pinch(factor)
            h.finger("move", 1, 1)  # too late
            h.tap("Go home")
            self.assertEqual(self.steps(), ['expect "Maps"', f"pinch {word} 250 540", 'tap "Go home"'])
            phone = self.replay("maps")
            self.assertEqual((self.report.ok, phone.log), (True, [f"pinch {word} 250 540", "tap Go home"]))
        for x, y in ((0, 0), (0, 200)):  # they do nothing, or move side by side
            h = self.start("mail")
            for i in range(21):
                for n in 1, 2:
                    h.finger("move" if i else "down", 100 * n + x * i / 20, 500 - y * i / 20, n)
                h.wait(0.02)
            h.finger("up", n=2)
            h.finger("up")
            h.wait(1)
            h.tap("Kim")
            self.assertEqual(self.steps(), ['expect "Inbox"', "# left out: two fingers at once, which no step can do", 'tap "Kim"'])
        h = self.start("maps")
        h.tell("pinch", x=2000, y=5000, out=False)  # an agent
        h.tell("pinch", x=2000, y=5000)
        self.assertEqual(self.steps(), ['expect "Maps"', "pinch in 100 540", "pinch out 100 540"])

    def test_a_finger_whose_end_was_never_reported(self):
        """The connection was gone, and the control port has lifted it."""
        h = self.start("mail")
        h.finger("down", *(60, 180))
        h.finger("down", 300, 500, n=2)
        h.wait(3)
        h.tap("Alex")
        h.finger("down", *(60, 300))
        h.wait(2)
        h.tap("Kim")
        self.assertEqual(self.steps(), ['expect "Inbox"', "# left out: two fingers at once, which no step can do", 'tap "Alex"',
                                        "# left out: a tap at 60,300, nothing happened", 'tap "Kim"'])


    def test_what_the_control_port_refuses(self):
        """Another program can send anything. It reaches the recorder, but not the iPhone."""
        h = self.start("mail")
        for cmd, more in (("finger", {}), ("finger", {"phase": "down"}), ("finger", {"phase": "down", "x": "a", "y": 1}), ("finger", {"phase": "up"}),
                          ("touch", {}), ("touch", {"x": None, "y": 5}), ("swipe", {"x1": 5}), ("path", {"points": []}), ("path", {"points": [1]}),
                          ("keys", {"down": 5}), ("type", {}), ("type", {"text": 5}), ("key", {"combo": 7}), ("key", {}), ("consumer", {}),
                          ("consumer", {"usage": ["home"]}), ("consumer", {"usage": "a\nhome\n# "}), ("dance", {}), (None, {}),
                          ("touch", {"x": math.nan, "y": 5}), ("touch", {"x": 5000, "y": 5000, "hold": math.nan}), ("pinch", {"x": math.nan, "y": 5}),
                          ("finger", {"id": 3, "phase": "down", "x": 5, "y": 5}), ("finger", {"id": [], "phase": "down", "x": 5, "y": 5}),
                          ("finger", {"phase": "down", "x": math.nan, "y": 5000}), ("finger", {"phase": "up"}),
                          ("finger", {"phase": "down", "x": 5000, "y": 5000, "t": "x"}), ("pinch", {"x": 5, "y": 5, "t": math.inf})):
            h.tell(cmd, **more)
        h.tap("Alex")
        self.assertEqual(self.steps(), ['expect "Inbox"', 'tap "Alex"'])

    def test_what_the_control_port_limits(self):
        h = self.start("mail")
        h.tell("swipe", x1=5000, y1=5000, x2=90_000, y2=5000)  # ends at the edge of the screen
        h.wait(2)
        h.tell("key", combo="tab", repeat=1e9)
        self.assertEqual(self.steps()[1:], ["swipe 250 540 500 540 ms=300", "key" + " tab" * 50])


class LeftOut(Recorded):
    def test_a_tap_that_did_nothing(self):
        h = self.start("privacy")
        h.tap((250, 800), then=3)
        h.tap("Location")
        self.assertEqual(self.lines(), [
            'expect "Privacy"  # it begins on this page', "# left out: a tap at 250,800, nothing happened", 'tap "Location"  # was at 83,180'])

    def test_another_number_beside_a_plus(self):
        """And if the recognition reads the same picture in another way, nothing has happened."""
        def more(p):
            p.later(lambda: p.pages.update(item=page(int(p.pages["item"].things[1].text) + 1)))

        def page(n):
            return d.page("Oat drink", d.icon("plus", more, y=500), d.text(str(n), x=390, y=500), d.button("Add to basket", y=650), back="results")

        h = self.start("item", {"item": page(1)})
        h.tap((450, 500), then=3)
        h.tap((450, 500), then=3)
        self.phone.misread = {"Add to basket": "Add io baskei"}
        h.tap((250, 900), then=3)
        h.tap((49, 81))
        self.assertLess(skills.change(self.recorder.acts[0].before, self.recorder.acts[1].before), record.EFFECT)
        self.assertEqual([re.sub("  # .*", "", x) for x in self.lines()], [
            'expect "Oat drink"', "tap 450 500", "tap 450 500", "# left out: a tap at 250,900, nothing happened", "back"])

    def test_a_small_thing_that_happened_is_something(self):
        """A heart that is now filled, and one word that is another one."""
        def like(p):
            p.later(lambda: p.pages.update(item=d.page("Oat drink", d.button("Add to basket", y=650), d.icon("star", y=500), back="results")))
            p.later(lambda: setattr(p, "seen", None))  # it only looks different

        h = self.start("item", {"item": d.page("Oat drink", d.button("Add to basket", y=650), d.icon("heart", like, y=500), back="results")})
        h.tap((450, 500), then=3)
        self.assertLess(skills.change(self.recorder.acts[0].before, self.phone.screen()), record.EFFECT)
        h.tap("Add to basket", then=3)
        self.phone.language = {"Add to basket": "Go to basket"}
        h.tap((49, 81))
        self.assertEqual(self.steps(), ['expect "Oat drink"', "tap 450 500", 'tap "Add to basket"', "back"])

    def test_the_wrong_page_and_back(self):
        h = self.start("settings")
        h.tap("Wi-Fi", then=1)
        h.tap((49, 81))
        h.tap("Bluetooth")
        h.tap((49, 81))
        h.tap("Wi-Fi", then=6)  # looked at it, so it was meant
        h.tap((49, 81))
        self.assertEqual(self.steps(), ['expect "Settings"', "# left out: a tap into a page and back again", "# left out: a tap into a page and back again",
                                        'tap "Wi-Fi"', "back"])

    def test_a_double_tap(self):
        h = self.start("item")
        h.tap("Add to basket", then=0.15)
        h.tap("Add to basket")
        self.assertEqual(self.steps()[1:], ['double "Add to basket"'])
        h = self.start("item")
        h.tell("touch", x=5000, y=6019, hold=0.02, times=2.0)  # as a program does it
        self.assertEqual(self.steps()[1:], ['double "Add to basket"'])
        h = self.start()
        h.tap("Notes", then=0.15)  # as on a PC
        h.tap((195, 140))
        self.assertEqual(self.steps(), ['open "Notes"'])

    def test_a_page_that_took_long(self):
        self.start("results", {"item": d.page("Oat drink", d.row("Now in stock", after=6))}).tap("Oat drink", then=9)
        self.hand.tap("Now in stock")
        self.assertEqual(self.lines()[1], 'tap "Oat drink"  # was at 238,210; then "Now in stock" within 18 s')
        slower = {"item": d.page("Oat drink", d.row("Now in stock", after=14))}
        self.assertEqual(self.replay("results", pages=slower).log, ["tap Oat drink", "tap Now in stock"], self.report)

    def test_a_pause_makes_the_run_patient_but_not_strict(self):
        """People stop to read, and what they read there can be something else the next time."""
        def pages(offer):
            return {"mail": d.page("Shop", d.row("Offer of the day", to="offer")), "offer": d.page(offer, d.row("Buy", to="item"))}
        h = self.start("mail", pages("Cheese"))
        h.tap("Offer of the day", then=20)
        h.tap("Buy")
        self.assertEqual(self.steps(), ['expect "Shop"', 'tap "Offer of the day"', 'tap "Buy"'])
        self.assertEqual(self.replay("mail", pages=pages("Milk")).name, "item", self.report)
        self.assertIn("«Cheese» did not appear, but the next step fits", str(self.report))


class OnTheSameIPhone(Recorded):
    """It is recorded and at once repeated there: every app is still where it was left, and every text where it was typed."""

    def again(self, draft):
        """The second run, with the real rules for what is done only once."""
        self.phone.log = []
        with mock.patch.object(skills, "time", self.phone.clock):
            self.report = skills.run(draft, self.phone, risky=lambda step, e, screen: bool(guard.kind(step, e, screen)))
        return self.report

    def chat(self, page="home"):
        def send(p):
            p.later(lambda: sent.append(p.fields.pop("Message", "")))

        sent = []
        pages = {"mail": d.page("Chats", d.row("Kim", to="chat"), d.row("Alex", to="other")), "other": d.page("Alex", d.field("Message", y=1030), back="mail"),
                 "chat": d.page("Kim", d.text("Are you there?"), d.field("Message", send, y=1030), d.icon("plus", "", 24, 1030, "add"),
                                d.icon("arrow", send, 440, 1030, "up"), back="mail")}
        return self.start(page, pages), sent

    def test_the_way_back_from_where_an_app_was_left_is_no_step(self):
        h = self.start()
        self.phone.left["Notes"] = "note", 0
        h.home()
        h.tap("Notes")
        h.tap((62, 90))  # beside the drawing of the button
        h.tap((450, 81))
        self.assertEqual([re.sub("icon-[0-9a-f]{6}", "icon-X", x) for x in self.lines()], [
            'open "Notes"  # then "Notes"', 'tap 450 81  # looks like icon-X.png; then "New Note"'])
        h.home()
        h.tap("Clock")
        h.move(5, 500, 300, 510, 0.3, does="back")  # there is no way back
        h.tap("Alarm")
        self.assertEqual(self.lines()[2:], ['open "Clock"  # then "Clock"', 'tap "Alarm"  # was at 70,180'])

    def test_a_touch_on_the_active_tab_stays(self):
        """It says where the flow begins. In the next run the app may open at another tab."""
        r = Recorder(LAYOUT, keymap.NAMED)
        tabs = [Element("button", x, 1000, 60, 20, name, "selected" * (name == "Albums")) for name, x in (("Library", 80), ("Albums", 200), ("Search", 330))]
        page = Screen((Element("text", 250, 81, 60, 20, "Albums"), Element("button", 250, 400, 400, 20, "Summer"), *tabs), 1080)
        for t, y in enumerate((9259, 9259, 3704)):
            r.input({"cmd": "touch", "t": 5 * t, "x": 1600 if t == 1 else 4000, "y": y}, page)
        steps = r.finish(page, "Albums").text.split("```act\n")[1].splitlines()
        self.assertEqual(steps[1:4], ['tap "Albums"  # was at 200,1000', "# left out: a tap at 80,1000, nothing happened", 'tap "Summer"  # was at 250,400'])

    def test_a_message_is_sent_once_and_then_whenever_it_is_wanted(self):
        """The second run ends before it is sent, so the text still stands there in the third one."""
        h, sent = self.chat()
        h.home()
        h.tap("Mail")
        h.tap("Kim")
        h.tap("Message")
        h.write("On my way")
        h.tap("up")
        self.assertEqual([re.sub("icon-[0-9a-f]{6}", "icon-X", x) for x in self.lines()], [
            'open "Mail"  # then "Chats"', 'tap "Kim"  # was at 238,180; then "Are you there?" or "Message"', 'tap "Message"  # empty field at 84,1030',
            "type On my way", 'tap "up"  # was at 440,1030; looks like icon-X.png; sends what was typed; then "Message"'])
        draft = self.skill
        self.again(skills.edit(draft, draft.text.replace("; sends what was typed", "")))  # the rules know it by themselves
        self.assertEqual((self.report.code, sent), ("ONLY_ONCE", ["On my way"]), self.report)
        with mock.patch.object(guard, "kind", return_value=None):  # and without them, what was seen at the recording is enough
            self.again(draft)
        self.assertEqual((self.report.code, sent, self.phone.fields), ("ONLY_ONCE", ["On my way"], {"Message": "On my way"}), self.report)
        saved = skills.save(self.report.proven)
        self.phone.go("home")
        self.phone.clock.sleep(1)
        self.phone.left["Mail"] = "other", 0  # in the chat with somebody else, there is the same text field
        with mock.patch.object(skills, "time", self.phone.clock):
            report = skills.run(saved, self.phone)
        self.phone.clock.sleep(1)
        self.phone.tick()
        self.assertEqual((report.ok, self.phone.name, sent), (True, "chat", ["On my way"] * 2), report)

    def test_what_sends_and_what_does_not(self):
        def last(act):
            h, _ = self.chat("chat")
            h.tap("Message")
            h.write("On my way")
            act(h)
            h.wait(1)
            return "sends what was typed" in self.lines()[-1]

        self.assertTrue(last(lambda h: h.key("enter")))  # on a real keyboard this sends too
        self.assertFalse(last(lambda h: h.tap("add")))  # the text still stands there
        self.assertFalse(last(lambda h: h.tap((49, 81))))  # another page
        h = self.start("shop")
        h.tap("Search")
        h.write("milk")
        h.key("enter")
        self.assertFalse(any("sends" in line for line in self.lines()))

    def test_a_search_and_a_note(self):
        h = self.start()
        h.home()
        h.tap("Shop")
        h.tap("Search")
        h.write("Oat drink")
        h.key("enter")
        h.home()
        h.tap("Notes")
        h.tap((450, 81))
        h.tap("Title")
        h.write("Oat drink")
        self.phone.left["Shop"] = "shop", 0  # a page without a way back would need a touch on a tab
        self.assertTrue(self.again(self.finish()).ok, self.report)
        self.assertEqual((self.phone.name, self.phone.fields), ("new", {"Search": "Oat drink", "Title": "Oat drink"}))
        self.assertFalse(skills.save(self.report.proven).draft)


class Questions(Recorded):
    """iOS asks for a permission once. The next time there is nothing to answer, or something else is asked."""

    CAMERA = "“Shop” would like to use the camera."

    def ask(self, *questions, answers=("Allow", "Don't Allow"), **more):
        """Someone taps on a page that needs permissions, answers the questions, and goes on there."""
        pages = {"item": d.page("Oat drink", d.button("Add to basket", "shop", y=900), back="results"), **more}
        h = self.start("results", pages)
        self.phone.alerts["item"] = 0.2, self.alerts(questions, answers)
        h.tap("Oat drink")
        for _ in questions:
            h.tap(answers[0])
        h.tap("Add to basket")
        return pages

    @staticmethod
    def alerts(questions, answers):
        """Each one comes up when the one before is answered."""
        alert = None
        for question in reversed(questions):
            following = alert and (lambda p, alert=alert: p.at(1, lambda: setattr(p, "alert", alert)))
            alert = d.Alert(question, {answers[0]: following, **dict.fromkeys(answers[1:])})
        return alert

    def test_a_question_that_comes_while_the_list_is_scrolled(self):
        """The button of the question is nothing to scroll to. What the list was scrolled for comes after it."""
        h = self.start("shop", {"shop": d.page("Shop", d.row("Library", to="settings"))})
        self.phone.alerts["settings"] = 1.2, self.alerts([self.CAMERA], ("Allow", "Don't Allow"))
        h.tap("Library", then=1)
        h.wheel(900, then=1)
        h.tap("Allow", then=1)
        h.wheel(300, then=1)
        h.tap("General")
        self.assertEqual([x.split("  # ")[0] for x in self.lines()[1:]], ['tap "Library"', 'tap? "Allow"', 'scroll to "General"', 'tap "General"'])

    def test_the_answer_belongs_to_the_question(self):
        pages = self.ask(self.CAMERA)
        self.assertEqual(self.lines()[1:], [
            'tap "Oat drink"  # was at 238,210; then "Add to basket" or "Don\'t Allow"',
            'tap? "Allow"  # beside "“Shop” would like to use the camera."; was at 250,540',
            'tap "Add to basket"  # was at 250,900; then "Shop"'])
        for asked, log in ((None, ["tap Oat drink", "tap Add to basket"]), (self.CAMERA, ["tap Oat drink", "tap Allow", "tap Add to basket"])):
            alert = asked and self.alerts([asked], ("Allow", "Don't Allow"))
            phone = self.replay("results", pages=pages, prepare=lambda p, alert=alert: p.alerts.update({"item": (0.2, alert)} if alert else {}))
            self.assertEqual((phone.log, self.report.ok, self.report.fixes), (log, True, ()), self.report)
        other = d.Alert("“Shop” would like to use your location.", {"Allow": None, "Don't Allow": None})
        phone = self.replay("results", pages=pages, prepare=lambda p: p.alerts.update({"item": (0.2, other)}))
        self.assertNotIn("tap Allow", phone.log)

    def test_what_comes_after_it_is_not_known(self):
        """A sign of arrival that only stands in the question would stop the next run."""
        self.ask(self.CAMERA, item=d.page("Oat drink", d.button("Add to basket", "shop", y=900), d.text("Add to basket", y=950), back="results"),
                 results=d.page("Results", d.text("Add to basket"), d.row("Oat drink", to="item"), back="shop"))
        self.assertEqual(self.lines()[1], 'tap "Oat drink"  # was at 238,210')
        self.ask()
        self.phone.show("results")
        self.phone.at(1, lambda: setattr(self.phone, "alert", self.alerts([self.CAMERA], ("Allow", "Don't Allow"))))
        self.hand.tap("Oat drink", then=3)
        self.assertEqual(self.lines()[-1], 'tap "Oat drink"  # was at 238,210')
        self.hand.write("x")  # while the question is there
        self.hand.tap("Allow")
        self.hand.tap("Add to basket")
        self.assertEqual([line for line in self.lines() if "Oat drink" in line][-1], 'tap "Oat drink"  # was at 238,210')

    def test_the_recording_begins_with_it(self):
        self.start("item").phone.alert = self.alerts([self.CAMERA], ("Allow", "Don't Allow"))
        self.hand.tap("Allow")
        self.hand.tap("Add to basket")
        self.assertEqual([line.split(";")[0] for line in self.lines()],
                         ['tap? "Allow"  # beside "“Shop” would like to use the camera."', 'tap "Add to basket"  # was at 250,650'])

    def test_two_of_them_in_a_row(self):
        pages = self.ask(self.CAMERA, "“Shop” would like to use the microphone.")
        self.assertEqual([line.split("; was")[0] for line in self.lines()[2:4]], [
            'tap? "Allow"  # beside "“Shop” would like to use the camera."', 'tap? "Allow"  # beside "“Shop” would like to use the microphone."'])
        self.assertEqual(self.lines()[1].split("; ")[1], 'then "Add to basket" or "Don\'t Allow"')
        self.assertEqual(self.replay("results", pages=pages).log, ["tap Oat drink", "tap Add to basket"], self.report)

    def test_in_other_languages(self):
        for yes, no in (("Erlauben", "Nicht erlauben"), ("Autoriser", "Ne pas autoriser"), ("Consenti", "Non consentire"), ("Permitir", "No permitir"),
                        ("Allow", "Ask App Not to Track"), ("Erlauben", "App-Tracking ablehnen")):
            self.ask("«Shop» 1234567890 abcdef", answers=(yes, no))
            self.assertEqual(self.lines()[2], f'tap? "{yes}"  # was at 250,540')  # a text with a number is no good to know it by

    def test_a_row_in_the_settings_is_no_question(self):
        h = self.start("mail", {"mail": d.page("Web Search", d.row("Allow", to="note"), d.row("Don't Allow", to="note"))})
        h.tap("Don't Allow")
        self.assertEqual(self.lines()[1], 'tap "Don\'t Allow"  # was at 238,240; then "Shopping"')

    def test_a_message_that_comes_in_is_no_sign_of_arrival(self):
        h = self.start("mail", {"note": d.page("Shopping", d.text("Milk"), d.row("Bread", to="new"), back="notes"),
                                "mail": d.page("Inbox", d.row("Kim", to="note"), d.row("Alex", to="note"))})
        self.phone.at(0.3, lambda: setattr(self.phone, "banner", "Robin: Are you there?"))
        h.tap("Kim")
        h.tap("Bread")
        self.assertEqual(self.lines()[1], 'tap "Kim"  # was at 238,180; then "Milk" or "Bread"')


class Keys(Recorded):
    def typed(self, do, layout="ch", field="Title"):
        """The steps after touching a text field, without the tap."""
        h = self.start("new", {"new": d.page("New Note", d.field(field, "note"), d.button("Done", "notes", y=900), back="notes")}, layout)
        h.tap(field)
        do(h)
        return self.steps()[2:]

    def test_every_character_of_the_layouts(self):
        for layout, text in (("ch", "Grüezi Zoë, çà & là: 100 % <ok> [a] {b} ~ ^ `x` Ärger ÖÜ @ # | \\ €"), ("us", "Yes; no? {a} \"b\" [c] ~^`")):
            [step] = self.typed(lambda h, text=text: h.write(text), layout)
            self.assertEqual(self.skill.steps[-1].step.text.replace("{{", "{").replace("}}", "}"), text, step)
            self.assertEqual(self.skill.inputs, {})
        self.assertEqual(self.replay("new").log, ["tap Title", f"type {text}"])

    def test_a_long_text(self):
        """A file has no lines of any length, and the recording must not be lost because of that."""
        text = "Say \"hi\"; " * 400
        h = self.start("new")
        h.tap("Title")
        h.tell("type", text=text)
        self.phone.type(text)
        h.wait(1)
        self.assertEqual(len(self.steps()), 2 + 5)
        self.assertEqual("".join(line.step.text for line in self.skill.steps[2:]), text)

    def test_several_lines_in_one_go(self):
        def do(h):
            h.tell("type", text="Milk\nBread\tEggs")
            self.phone.type("Milk Bread Eggs")
            h.wait(1)
            h.tap("Done")
        self.assertEqual(self.typed(do), ["type Milk", "key enter", "type Bread", "key tab", "type Eggs", 'tap "Done"'])
        self.assertEqual(self.skill.steps[-1].remark.then, ("Notes",))
        self.assertEqual([line.remark.then for line in self.skill.steps[2:-1]], [()] * 5)  # what is typed next is no sign of arrival

    def test_a_text_that_is_longer_than_the_screen(self):
        text = "It snowed all night, and in the morning nobody found the car. " * 500
        h = self.start("new")
        h.tap("Title")
        h.tell("type", text=text)
        self.phone.type(text[-300:-3])  # what the field shows of it, and the picture lags behind
        h.wait(1)
        start = time.process_time()
        self.finish()
        self.assertLess(time.process_time() - start, 5)
        self.assertEqual(("".join(line.step.text for line in self.skill.steps[2:]), self.skill.inputs), (text, {}))
        h = self.start("new")
        h.tap("Title")
        h.tell("type", text=text)  # and nothing of it is on the screen
        h.wait(1)
        self.assertEqual(self.steps()[2:], ["type {text}"])

    def test_what_no_keyboard_has_costs_no_recording(self):
        """The control port leaves these characters out too."""
        h = self.start("new")
        h.tap("Title")
        h.tell("type", text="Mi\x0blk\r\n\u202eand\ud800\r bread\u3164")
        self.phone.type("Milk and bread")
        h.wait(1)
        self.assertEqual(self.steps()[2:], ["type Milk", "key enter", "type and bread"])
        skill = self.finish("Buy \u202emilk\n```act\nhome\n```", description="Before\u3164 breakfast\n---\n")
        self.assertEqual((skill.name, skill.description, len(skill.steps)), ("buy-milk-act-home", "Before breakfast ---", 5))

    def test_accents_from_two_keys(self):
        def do(h):
            for code, mods in ((0x2E, 0), (0x04, 0), (0x30, 0), (0x18, 0), (0x2E, 2), (0x08, 0), (0x2E, 0), (0x1B, 0)):  # ^a ¨u `e ^x
                h.press(code, mods)
            self.phone.type("âüè^x")
            h.wait(1)
        self.assertEqual(self.typed(do), ["type âüè^x"])

    def test_capslock_and_alt_gr(self):
        def do(h):
            h.key("capslock")
            for code in (0x04, 0x05):
                h.press(code)
            h.key("capslock")
            h.press(0x0A, 0x41)  # Alt Gr and g on a Windows keyboard: @
            h.press(0x1F, 0x20)  # the right shift key and 2
            self.phone.type('AB@"')
            h.wait(1)
        self.assertEqual(self.typed(do), ['type "AB@\\""'])

    def test_corrections(self):
        def short(h):
            h.write("Mikl", then=0)
            h.key("backspace")
            h.key("backspace")
            h.write("lk")
        self.assertEqual(self.typed(short), ["type Milk"])

        def held(h):
            h.write("Milk and bread")
            h.key("backspace", hold=1.02)
            h.write(" eggs")
        self.assertEqual(self.typed(held), ["type Milk and eggs"])

        def another_speed(h):  # so it is not known what was typed in the end, and the skill asks
            h.write("Milk and bread")
            h.key("backspace", hold=1.07)
            h.write(" eggs")
        self.assertEqual(self.typed(another_speed), ["type {text}"])

        def all_of_it(h):
            h.write("Milk")
            h.key("backspace", hold=2)
            h.write("Eggs")
        self.assertEqual(self.typed(all_of_it), ["clear", "type Eggs"])

        def another_text(h):
            self.phone.fields["Title"] = "from yesterday"
            h.key("backspace", hold=3)
            h.write("Eggs")
        self.assertEqual(self.typed(another_text), ["clear", "type Eggs"])

        def marked(h):
            self.phone.fields["Title"] = "from yesterday"
            h.press(0x04, 8)  # cmd+a
            h.key("backspace")
            self.phone.fields.pop("Title")
            h.write("Eggs")
        self.assertEqual(self.typed(marked), ["clear", "type Eggs"])

        def by_a_program(h):  # it looks whether something is left, and has to do it once more
            for combo in ("cmd+a", "backspace") * 2 + ("cmd+a",):
                h.tell("key", combo=combo)
                h.wait(0.4)
        self.assertEqual(self.typed(by_a_program), ["clear"])

        def one_letter(h):
            h.write("x")
            h.key("backspace")
            h.key("backspace")
            h.key("enter")
        self.assertEqual(self.typed(one_letter), ["key backspace enter"])

    def test_other_keys(self):
        def do(h):
            h.press(0x04, 8)  # cmd+a
            h.press(0x2B, 2)  # shift+tab
            h.wait(2)
            h.press(0x99, 8)
            h.wait(2)
            h.press(0x28)
        self.assertEqual(self.typed(do), ["key cmd+a shift+tab", "# left out: cmd+key-153, a key that no step can press", "key enter"])
        self.assertEqual(self.typed(lambda h: h.press(0x33, 8), "us"), ["# left out: cmd+;, a key that no step can press"])
        self.assertEqual(self.typed(lambda h: h.press(0x99, 4), field="PIN"), ["# left out: a key that no step can press"])


class Secrets(Recorded):
    def nowhere(self, *texts):
        """None of this may be in the file, in its folder, or in what an agent is told."""
        saved = skills.save(replace(self.finish(), draft=False), replace_other=True)
        for file in saved.folder.iterdir():
            for text in texts:
                self.assertNotIn(text.encode(), file.read_bytes())
        for text in texts:
            self.assertNotIn(text, repr(saved))

    def test_a_password(self):
        h = self.start("wifi")
        h.tap("Guest")
        h.tap("Password")
        h.write("Sommer;2026")
        h.tap("Join")
        self.assertEqual(self.steps()[2:], ['tap "Password"', "type {password}", 'tap "Join"'])
        self.assertEqual(self.skill.inputs, {"password": "typed here, but not saved: the page asked for a password"})
        self.nowhere("Sommer", "2026")
        phone = self.replay("wifi", {"password": "Winter 1"})
        self.assertIn("type Winter 1", phone.log)
        with self.assertRaisesRegex(PhoneError, "BAD_INPUT.*password .typed here"):
            self.replay("wifi")

    def test_a_password_that_can_be_read(self):
        """With the eye beside it. The word next to the field is enough, in other languages too."""
        codes = "Bestätigungscode", "PIN", "Passcode", "Código", "코드"
        for word in (*codes, "Password", "Passwort", "WLAN-Kennwort", "Mot de passe", "Contrasena", "Lösenord", "パスワード", "암호", "Пароль"):
            with self.subTest(word):
                h = self.start("mail", {"mail": d.page("Kim", d.text("Name", y=170), d.field("n", y=210), d.text(word, y=290), d.field("p", y=330))})
                h.tap((250, 210))
                h.write("Kim")
                h.tap((250, 330))
                h.write("Sommer")
                name = "code" if word in codes else "password"
                self.assertEqual([x for x in self.steps() if x.startswith("type")], ["type Kim", f"type {{{name}}}"])
                self.nowhere("Sommer")

    def test_a_password_that_is_made_visible(self):
        """It is not only what was typed that can give it away, but also what is touched afterwards."""
        rest = d.text("Office network"), d.button("Go on", "wifi", y=600)

        def show(phone):
            phone.pages["join"] = d.page("Guest", d.field("Password", "wifi"), *rest, back="wifi")
        for misread in ({}, {"Sommer;2026": "Sornmer;2O26"}):
            h = self.start("wifi", {"join": d.page("Guest", d.field("Password", "wifi", secret=True), d.icon("star", show, 200, 176), *rest, back="wifi")})
            self.phone.misread = misread
            h.tap("Guest")
            h.tap((300, 176))
            h.write("Sommer;2026")
            h.tap((205, 180))  # the eye: now everybody can read it
            h.tap((90, 176), then=0.4)
            h.tap((90, 176), hold=0.9)
            h.tap((140, 195), then=0.4)
            h.tap("Go on")
            self.assertEqual(self.steps()[2:4], ['tap "Password"', "type {password}"])
            self.assertEqual(len(self.steps()), 9, self.lines())
            self.nowhere("Sommer", "2026", "Sornmer", "2O26")

    def test_a_code_in_a_message(self):
        for text, step in (("Your code is 482913.", 'tap "Your code is *."'), ("Password: hunter2", 'tap "Password"'), ("PIN: 4711", 'tap "PIN"')):
            self.start("mail", {"mail": d.page("Inbox", d.row(text, to="clock"))}).tap((60, 180))
            self.assertEqual(self.steps()[1:], [step])
            self.assertEqual(self.replay("mail", pages={"mail": d.page("Inbox", d.row(text.replace("482913", "550012"), to="clock"))}).name, "clock")

    def test_a_password_that_nobody_announced(self):
        h = self.start("mail", {"mail": d.page("Hello", d.field("Tajna riječ", "clock", secret=True), d.field("Again", "clock", secret=True))})
        for name in ("Tajna riječ", "Again"):
            h.tap(name)
            h.write("Sommer")
        h.write("x")
        h.key("enter")
        self.assertEqual([x for x in self.steps() if x.startswith("type")], ["type {text}", "type {text2}"])
        h = self.start("mail", {"mail": d.page("Hello", d.field("Tajna riječ", "clock", secret=True), d.field("Again", "clock", secret=True))})
        for name in ("Tajna riječ", "Again"):
            h.tap(name)
            h.write("Sommer")
        self.assertEqual([x for x in self.steps() if x.startswith("type")], ["type {text}"] * 2)  # the same twice, so it is asked for once
        self.nowhere("Sommer")

    def test_a_page_that_asks_as_soon_as_it_opens(self):
        """No field is touched, and what was touched before stands somewhere else."""
        ask = d.page("Office", d.text("Enter the password of this network", y=300), d.field("", y=400))
        h = self.start("mail", {"mail": d.page("Networks", d.row("Office", to="ask")), "ask": ask})
        h.tap("Office")
        self.phone.focus = ""
        h.write("Sommer")
        self.assertEqual(self.steps()[-1], "type {password}")

    def test_what_the_screen_shows_is_no_secret(self):
        h = self.start("shop")
        h.tap("Search")
        h.write("milk", then=0)  # and enter before the picture shows any of it
        h.key("enter")
        h.wait(2)
        h.tap("Oat drink")
        self.assertEqual(self.steps()[1:], ['tap "Search"', "type milk", "key enter", 'tap "Oat drink"'])
        self.assertEqual(self.lines()[3], 'key enter  # then "Results"')

    def test_the_last_letters_may_still_be_missing(self):
        h = self.start("shop")
        h.tap("Search")
        h.write("oat drink")
        self.phone.fields["Search"] = "oat dri"
        h.key("enter")
        h.wait(2)
        self.assertIn("type oat drink", self.steps())

    def test_a_number_pad(self):
        h = self.start("lock")
        for n in "2468":
            h.tap(n, then=2)
        h.tap("Documents")
        self.assertEqual(self.lines(), [
            'expect "Enter Passcode"  # it begins on this page', 'expect "Vault" t=60  # enter it yourself, it was not saved',
            'tap "Documents"  # was at 94,180'])
        for quick in (0.1, 3.0):  # the same key twice, and with a long pause
            h = self.start("lock")
            for n in "2277":
                h.tap(n, then=quick)
            h.wait(2)
            self.assertEqual(len(self.steps()), 2, self.lines())

    def test_a_number_pad_that_cannot_be_read(self):
        title = Element("text", 250, 250, 140, 20, "Code eingeben")
        r = Recorder(LAYOUT, keymap.NAMED)
        for i in range(4):
            r.input({"cmd": "touch", "t": 2 * i, "x": 2600 + 400 * i, "y": 4000}, Screen((title,), 1080, frame=i + 1))
        block = r.finish(Screen((title,), 1080, frame=9), "x").text.split("```act\n")[1]
        self.assertEqual(block, 'expect "Code eingeben"  # it begins on this page\nwait 10  # enter it yourself, it was not saved\n```\n')

    def test_the_keyboard_of_the_iphone(self):
        rows = [d.text(" ".join(r), x=60, y=800 + 60 * i, size=24) for i, r in enumerate(("qwertzuiop", "asdfghjkl", "yxcvbnm"))]
        h = self.start("mail", {"mail": d.page("Hello", *rows)})
        for x in (100, 140, 200):
            h.tap((x, 800))
        self.assertEqual(self.steps()[1:], ["wait 10"])

        keys = Element("image", 250, 900, 500, 360, "keyboard")  # as the recognition reports it, without the letters
        r = Recorder(LAYOUT, keymap.NAMED)
        for i in range(3):
            r.input({"cmd": "touch", "t": i, "x": 1000 + 500 * i, "y": 8000}, Screen((Element("text", 250, 81, 60, 20, "Notes"), keys), 1080, frame=i + 1))
        self.assertIn('\n```act\nexpect "Notes"  # it begins on this page\nwait 10  # enter it', r.finish(Screen((), 1080, frame=9), "x").text)

    def test_other_things_on_a_page_that_asks_for_a_code(self):
        more = d.button("Delete", lambda p: setattr(p, "typed", ""), x=130, y=900), d.button("Cancel", "home", x=370, y=900)
        h = self.start("lock", {"lock": d.page("", *PAGES["lock"].things, *more)})
        h.tap("3")
        h.tap("Delete")  # a slip, and part of what a person does there
        h.tap("Cancel")
        self.assertEqual(self.steps(), ['expect "Enter Passcode" "Delete"', "wait 10", 'tap "Delete"', 'tap "Cancel"'])
        h = self.start("lock", self.phone.pages)
        for key in ("3", "Delete", "2", "4", "6", "8"):
            h.tap(key)
        self.assertEqual(self.steps(), ['expect "Enter Passcode" "Delete"', 'expect "Vault" t=60'])

        h = self.start("mail", {"mail": d.page("Face ID & Passcode", d.switch("Unlock the iPhone"), d.field("", y=400))})
        h.tap((416, 180))
        h.tap((250, 400))
        h.write("abcdef")
        self.assertEqual(self.steps()[1:], ['set "Unlock the iPhone" on', "wait 10"])  # what was typed belongs to it

    def test_what_was_typed_is_no_sign_of_arrival(self):
        """The next time it is another text."""
        h = self.start("new", {"new": d.page("New Note", d.field("Title", lambda p: p.go("saved")), back="notes"),
                               "saved": d.page("", d.text("Milk and bread"), d.text("Saved now"))})
        h.tap("Title")
        h.write("Milk")
        h.key("enter")
        h.wait(1)
        self.assertEqual(self.lines()[-1], 'key enter  # then "Saved now"')


if __name__ == "__main__":
    unittest.main()
