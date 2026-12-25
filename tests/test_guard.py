# SPDX-License-Identifier: FSL-1.1-MIT
"""Names, addresses and numbers on these screens are invented: reserved phone ranges, example domains, published test cards."""

import itertools
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import drawn
from test_privacy import milliseconds

from mirrorhand import elements, guard, ocr, steps, store
from mirrorhand.model import Element, Screen
from mirrorhand.ocr import Line
from mirrorhand.privacy import Privacy

SIGNS = (("[", "]", "button", 44), ("<<", ">>", "icon", 60), ("<", ">", "icon", 26), ("{", "}", "field", 36), ("(", ")", "switch", 31), ("#", "", "text", 34))


def element(mark, x, y):
    """[button] <symbol> <<large symbol>> {field} (switch: on) #large letters, everything else is text."""
    for start, end, kind, h in SIGNS:
        if mark.startswith(start) and mark.endswith(end) and not re.fullmatch(r"\[phone \d+\]", mark):
            name = mark[len(start): len(mark) - len(end)]
            state = re.search("(?:: |^)(on|off)$", name) if kind == "switch" else None
            return Element(kind, x, y, h if kind == "icon" else 9 * len(mark) + 20, h, name[:state.start()] if state else name, state[1] if state else "")
    return Element("text", x, y, 8.5 * len(mark), 18, mark)


def screen(line):
    """(Screen, what is touched) from a line of guard_taps.txt. The notation stands at its top."""
    y, found, touched = 406, [], None
    for row in line.split(" / "):
        at = re.match(r"@(\d+) ", row)
        y = int(at[1]) if at else y + 44
        things = re.split(r" ?\| ?", row[at.end():] if at else row)
        for i, mark in enumerate(things):
            name = mark.strip().removeprefix("*")
            if name:
                e, last = element(name, 250, y), len(things) - 1
                x = 250 if not last else 20 + e.w / 2 if not i else 480 - e.w / 2 if i == last else 500 * i / last
                found.append(replace(e, x=x))
                touched = found[-1] if mark.strip().startswith("*") else touched
    return Screen(tuple(found), 1082), touched


def on_its_side(shown, touched):
    """The same on a screen that lies on its side: 500 units wide and 231 high, so everything is less than half as large. The rows stay in their
    order, those at the top stay at the top and those at the bottom at the bottom."""
    height, size = 231.25, 500 / 1082
    old = sorted({e.y for e in shown.elements})
    new, apart = [y * height / shown.height for y in old], [min(b - a, 44) * size for a, b in itertools.pairwise(old)]
    for i, least in enumerate(apart, 1):
        new[i] = max(new[i], new[i - 1] + least)
    new[-1] = min(new[-1], height - 7)
    for i in range(len(apart), 0, -1):
        new[i - 1] = min(new[i - 1], new[i] - apart[i - 1])
    place = dict(zip(old, new, strict=True))
    elements = tuple(replace(e, y=place[e.y], w=e.w * size, h=e.h * size) for e in shown.elements)
    return Screen(elements, height), elements[next(i for i, e in enumerate(shown.elements) if e is touched)]


def risk(spec, shown, target=None, **more):
    """What the guard says about a step, written as an AI writes it."""
    return guard.risk(steps.parse(spec)[0], target, shown, **more)


def judge(shown, touched):
    found = risk(f"tap {steps.quote(touched.text or 'symbol')}", shown, touched)
    return found.kind if found else "-"


def table():
    """(section, expected kind, screen, whether it is known to fail). «send = Send | Submit» stands for one button after the other."""
    section = ""
    for line in (ROOT / "tests/guard_taps.txt").read_text("utf-8").splitlines():
        if line.startswith("# "):
            section = line[2:]
        elif line and not line.startswith("## "):
            kind, sign, rest = re.fullmatch(r"(?:! )?(\S+?)( = |: )(.*)", line).groups()
            marks = [rest] if sign == ": " else [f"@600 *{mark}" for name in rest.split(" | ") for mark in (f"[{name}]", name)[:1 if kind != "-" else 2]]
            for mark in marks:
                yield section, kind, mark, line.startswith("! ")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.home = Path(tmp.name)

    def assertKind(self, kind, spec, line, **more):
        shown, touched = screen(line)
        found = risk(spec, shown, touched, **more)
        self.assertEqual(found.kind if found else "-", kind, f"{spec}: {line}")
        return found


class Table(Case):
    def test_all_taps(self):
        count = {}
        for section, kind, line, known in table():
            got = judge(*screen(line))
            with self.subTest(line):
                self.assertEqual(got != kind, known, f"expected {kind}, got {got}")
            sums = count.setdefault(section, Counter())
            sums["harmless" if kind == "-" else "risky"] += 1
            sums["right" if got == kind else "asked for nothing" if kind == "-" else "missed" if got == "-" else "wrong kind"] += 1
        for section, sums in count.items():
            print(f"\n{section}: {sums['missed']} of {sums['risky']} risky taps missed, {sums['wrong kind']} of another kind, "
                  f"{sums['asked for nothing']} of {sums['harmless']} harmless ones asked about", end="")


    def test_on_its_side(self):
        """Few of these pages look exactly so in an app, and what stands «at the bottom» is less clear there. So a handful may fail, but no more."""
        count = Counter()
        for _, kind, line, known in table():
            shown, touched = screen(line)
            if not known and touched:
                got = judge(*on_its_side(shown, touched))
                count["missed" if got == "-" != kind else "asked for nothing" if kind == "-" != got else "right"] += 1
        self.assertLessEqual(count["missed"], 6, count)
        self.assertLessEqual(count["asked for nothing"], 4, count)
        self.assertGreater(count["right"], 2000)


    def test_every_measure_of_a_flat_screen_is_converted(self):
        """The same page in units that are twice as high: everything a person reads must stay the same, also what comes from the lines of the page."""
        asked = 0
        for i, (_, _, line, _) in enumerate(table()):
            shown, touched = screen(line)
            if not touched:
                continue
            lines = tuple(Line(e.x - e.w / 2, e.y - e.h / 2, e.w, e.h, e.text, ()) for e in shown.elements if e.kind != "icon")
            shown = replace(shown, height=500, lines=lines)
            half = replace(shown, height=250, elements=tuple(replace(e, y=e.y / 2, h=e.h / 2) for e in shown.elements),
                           lines=tuple(o._replace(y=o.y / 2, h=o.h / 2) for o in lines))
            small = next(b for a, b in zip(shown.elements, half.elements, strict=True) if a is touched)
            known = i % 4 < 2  # by its number or name, or only as a point
            one, other = (risk(f"{('tap', 'hold')[i % 2]} {o.x} {o.y}", page, o if known else None) for page, o in ((shown, touched), (half, small)))
            self.assertEqual(one and vars(one), other and vars(other), line)
            asked += bool(one)
        self.assertGreater(asked, 1000)


class Touch(Case):
    """Which element a step touches, and that only the steps that touch something are asked about."""

    def test_by_text_by_number_and_by_point(self):
        shown, button = screen("@300 [Archive] / @900 [Delete]")
        delete = shown.elements[1]
        for spec, target in (("tap Delete", delete), ("tap 2", replace(delete, n=2)), ("tap 250 900", None), ("double Delete", delete),
                             ("hold Delete", delete)):
            with self.subTest(spec):
                self.assertEqual(risk(spec, shown, target).kind, "delete")
        self.assertIsNone(risk("tap 250 300", shown))
        self.assertIsNone(risk("tap 250 600", shown), "nothing is there")

    def test_a_step_that_names_no_target(self):
        shown, delete = screen("@900 *[Delete]")
        self.assertEqual(guard.risk(steps.Step("tap", "tap 1"), delete, shown).kind, "delete")
        self.assertIsNone(guard.risk(steps.Step("tap", "tap 1"), None, shown))
        self.assertEqual(guard.risk(steps.Step("tap", "tap 1"), delete, replace(shown, height=0)).kind, "delete", "a screen without a size")

    def test_a_wide_button_is_touched_beside_its_writing(self):
        shown, _ = screen("@828 Archive / @900 Delete Photo / @972 Cancel")
        for spec, kind in (("tap 30 905", "delete"), ("tap 250 932", "delete"), ("tap 250 868", "delete"), ("tap 250 940", None), ("tap 250 858", None)):
            with self.subTest(spec):
                found = risk(spec, shown)
                self.assertEqual(found and found.kind, kind)
        self.assertEqual(risk("tap 330 520", screen("@530 Cancel | Delete")[0]).kind, "delete")
        self.assertIsNone(risk("tap 130 520", screen("@530 Cancel | Delete")[0]))

    def test_points_on_a_screen_that_lies_on_its_side(self):
        shown, _ = on_its_side(*screen("@80 All | Missed / @156 *Mum | 13:05 | <info> / @226 Paul / @1052 Favourites | Recents | Contacts | Keypad"))
        mum = next(e for e in shown.elements if e.text == "Mum")
        for spec, kind in ((f"tap 250 {mum.y:.0f}", "call"), (f"tap 250 {mum.y + 5:.0f}", "call"), ("tap 250 16", None)):
            with self.subTest(spec):
                found = risk(spec, shown)
                self.assertEqual(found and found.kind, kind)
        slide = Screen((Element("text", 250, 200, 90, 9, "Slide to pay"),), 231.25)
        for spec, kind in (("swipe 200 200 400 200", "pay"), ("drag 200 200 to 400 200", "pay"), ("drag 200 200 to 400 100", None)):
            with self.subTest(spec):
                found = risk(spec, slide)
                self.assertEqual(found and found.kind, kind)
                self.assertEqual(guard.kind(steps.parse(spec)[0], None, slide), kind)

    def test_a_surface_without_writing_belongs_to_the_text_on_it(self):
        shown = Screen((Element("image", 250, 900, 440, 60), Element("text", 250, 900, 90, 18, "Pay now")), 1082)
        self.assertEqual(risk("tap 60 905", shown, shown.elements[0]).kind, "pay")

    def test_a_point_belongs_to_the_smallest_thing_below_it(self):
        shown, _ = screen("@500 [Delete] / @500 [A card with much text that reaches from left to right]")
        self.assertEqual(risk("tap 250 500", shown).kind, "delete")

    def test_an_element_from_the_masked_screen(self):
        """It has a number and other words there. The person reads what really stands on the iPhone."""
        shown, number = screen("@300 #Anna / @500 *[+41 79 000 00 12]")
        masked = Privacy().mask(shown)
        found = risk("tap [phone 1]", shown, replace(masked.elements[1], n=7))
        self.assertEqual((found.kind, found.question), ("call", "Start a call? Who: «+41 79 000 00 12»"))
        self.assertEqual(guard.risk(steps.parse("tap [phone 1]")[0], masked.elements[1], masked).kind, "call", "also without the real screen")

    def test_steps_that_touch_nothing(self):
        shown, _ = screen("@900 [Delete]")
        for spec in ("look", "read", "find Delete", "expect Delete", "gone Delete", "wait 1", "scroll down", "scroll to Delete", "home", "back", "apps",
                     "rotate left", "pick 7:30", "clear", "flick left", "name 1 Delete", "skill delete-photo", "help", "open Phone",
                     "open example.com/delete", "type Delete"):
            with self.subTest(spec):
                self.assertIsNone(risk(spec, shown))

    def test_an_app_that_has_begun_something_and_is_to_be_closed(self):
        for line in "@80 Cancel | Send / @300 Dear Anna", "@80 Abbrechen / @300 Titel", "@900 [Auflegen]", "@900 [Stop]", "@500 Recording 0:12":
            with self.subTest(line):
                found = risk("close", screen(line)[0])
                self.assertEqual((found.kind, found.question[:20], found.yes, found.no), ("delete", "Close this app? What", "Close", "Keep open"))
        for line in "@80 Settings / @300 Wi-Fi", "@300 How to cancel an order", "@300 Recordings":
            with self.subTest(line):
                self.assertIsNone(risk("close", screen(line)[0]))
        found = risk("close", screen("@80 Abbrechen")[0], language="de")
        self.assertTrue(found.question.startswith("Diese App schliessen?") and found.question.endswith("Auf dem Bildschirm: «Abbrechen»"), found.question)

    def test_only_the_card_that_is_to_be_closed_counts(self):
        def text(words, x, y):
            return Element("text", x, y, 60, 16, words)

        notes, shop = text("Notes", 210, 165), text("Shop", 410, 165)
        shown = Screen((notes, shop, text("Cancel", 190, 300), text("Buy", 400, 300)), 1082)
        self.assertEqual(risk("close Notes", shown, notes).kind, "delete")
        self.assertIsNone(risk("close Shop", shown, shop))
        self.assertEqual(risk("close Shop", shown, text("Mail", 90, 165)).kind, "delete", "a card that is not there: everything counts")

    def test_an_address_that_calls(self):
        shown, _ = screen("#Home")
        for spec in ("open tel:+41790000012", "open FaceTime:anna@example.com", "open telprompt:+41790000012"):
            with self.subTest(spec):
                self.assertEqual(risk(spec, shown).kind, "call")

    def test_sliders(self):
        for line in ("@900 *[Slide to pay]", "@900 *Zum Bezahlen wischen", "@900 *[Glisser pour payer]"):
            with self.subTest(line):
                shown, _ = screen(line)
                self.assertKind("pay", "drag 60 900 to 450 900", line)
                self.assertEqual(risk("swipe 60 900 450 900", shown).kind, "pay")
        self.assertKind("-", "drag 60 900 to 450 900", "@900 *[Slide to unlock]")

    def test_a_finger_that_lifts_on_the_same_button_presses_it(self):
        shown, delete = screen("@300 [Trash] / @900 *[Delete]")
        for spec, target in (("swipe 240 900 260 900", None), ("swipe 60 900 440 910", None),
                             ("drag Delete to 250 930", delete), ("drag Delete to Trash", delete)):
            with self.subTest(spec):
                self.assertEqual(risk(spec, shown, target).kind, "delete")
        for spec, target in (("swipe 250 900 250 500", None), ("drag Delete to 250 300", delete)):
            with self.subTest(spec):
                self.assertIsNone(risk(spec, shown, target))

    def test_a_swipe_across_a_message(self):
        """Far to the left it deletes a mail at once. A short one only shows the button for that."""
        rows = " |  / @200 Example Shop | 14:05 / @226 Your parcel |  / @540 Anna | Monday / @566 Lunch on Friday | "
        for title, spec, kind in (("Inbox", "swipe 430 205 90 205", "delete"), ("Inbox", "flick left", "delete"), ("Inbox", "swipe 430 205 300 205", "-"),
                                  ("Inbox", "swipe 90 205 430 205", "-"), ("Inbox", "swipe 250 800 250 300", "-"), ("Inbox", "flick up", "-"),
                                  ("Inbox", "swipe 430 900 90 900", "-"), ("Photos", "swipe 430 205 90 205", "-"), ("Photos", "flick left", "-")):
            with self.subTest(title, spec=spec):
                self.assertKind(kind, spec, f"@140 #{title}{rows}")
        for spec, name in (("swipe 430 205 90 205", "Example Shop"), ("flick left", "Anna")):
            self.assertEqual(self.assertKind("delete", spec, f"@140 #Inbox{rows}").question, f"Delete this? On the screen: «{name}»")

    def test_switches(self):
        on, off = "@300 Extras | *(Find My iPhone: on)", "@300 Extras | *(Find My iPhone: off)"
        self.assertKind("account", "tap 'Find My iPhone'", on)
        self.assertKind("account", "set 'Find My iPhone' off", on)
        self.assertKind("-", "set 'Find My iPhone' on", on)
        self.assertKind("-", "set 'Find My iPhone' off", off)
        self.assertKind("-", "tap 'Find My iPhone'", off)
        self.assertKind("post", "set 'Public Website' on", "@300 *(Public Website: off)")
        self.assertKind("-", "set 'Public Website' off", "@300 *(Public Website: on)")
        self.assertKind("post", "tap 440 300", "@300 Private Account | *(on)")

    def test_switches_that_cut_the_connection(self):
        for name in ("Bluetooth", "Wi-Fi", "WLAN"):
            on, off = (f"@80 <back> | {name} |  / @150 {name} | *({state})" for state in ("on", "off"))
            for spec, line, kind in ((f"set {name} off", on, "connection"), (f"set {name} on", off, "-"), (f"set {name} off", off, "-"),
                                     (f"tap {name}", on, "connection"), (f"tap {name}", off, "-")):
                self.assertKind(kind, spec, line)
        for name in ("'Airplane Mode'", "Flugmodus", "'Mode Avion'", "'Uso in aereo'", "'Modo avión'"):
            on, off = (f"@134 #Settings |  / @343 {name[1:-1] if ' ' in name else name} | *({state})" for state in ("on", "off"))
            for spec, line, kind in ((f"set {name} on", off, "connection"), (f"set {name} off", on, "-"), (f"tap {name}", off, "connection")):
                self.assertKind(kind, spec, line)

    def test_sliding_to_power_off(self):
        for line in ("@200 *slide to power off", "@200 *zum Ausschalten schieben", "@200 *glisser pour éteindre"):
            self.assertKind("connection", "drag 60 200 to 450 200", line)

    def test_a_long_press_in_the_control_center_shows_more(self):
        line = "@80 *<bluetooth> | <wifi> | <camera>"
        self.assertKind("connection", "tap bluetooth", line)
        self.assertKind("-", "hold bluetooth", line)

    def test_a_symbol_in_front_of_a_row_belongs_to_the_row(self):
        shown = Screen((Element("icon", 40, 500, 26, 26), Element("text", 130, 500, 110, 20, "Sign Out"), Element("icon", 460, 500, 26, 26)), 1082)
        self.assertEqual(risk("tap 1", shown, replace(shown.elements[0], n=1)).kind, "logout")
        self.assertIsNone(risk("tap 3", shown, replace(shown.elements[2], n=3)), "too far away from it")

    def test_a_symbol_that_only_the_ai_has_a_name_for(self):
        shown, symbol = screen("@80 Total CHF 12.00 / @900 *<x>")
        shown = Screen((shown.elements[0], replace(symbol, text="")), 1082)
        self.assertIsNone(risk("tap 2", shown, replace(symbol, text="", n=2)))
        self.assertEqual(risk("tap Send", shown, replace(symbol, text="Send", n=2)).kind, "send")

    def test_a_name_from_an_ai_does_not_make_a_symbol_harmless(self):
        """It may mean well and call the arrow «Arrow». Names are kept for good, so one that a web page has made up would last."""
        symbol, wifi = Element("icon", 250, 900, 34, 34), Element("icon", 80, 300, 40, 40, "wifi")
        for kind, x, y, around in (("send", 460, 1020, Element("field", 240, 1020, 320, 44, "iMessage")), ("connection", 80, 200, wifi),
                                   ("call", 250, 900, Element("text", 250, 800, 14, 24, "0")),
                                   ("logout", 40, 500, Element("text", 130, 500, 110, 20, "Sign Out"))):
            nameless = replace(symbol, x=x, y=y)
            shown = Screen((around, nameless), 1082)
            for name in ("", "Arrow", "Cart"):
                with self.subTest(kind, name=name):
                    self.assertEqual(risk("tap 2", shown, replace(nameless, n=2, text=name)).kind, kind)

    def test_voice_message(self):
        chat = "@80 <back> | Anna |  / @1000 {iMessage} | *<microphone>"
        self.assertKind("send", "hold microphone", chat)
        self.assertKind("-", "tap microphone", chat)


class Keys(Case):
    CHAT = "@80 <back> | Anna |  / @300 See you at 8? |  / @1000 {iMessage} | <up>"
    WRITTEN = "@80 <back> | Anna |  / @300 See you at 8? |  / @1000 {I will be late} | <up>"
    DIALOG = "@450 Delete this note? / @478 This action cannot be undone. / @530 Cancel | Delete"
    MAIL = "@80 Cancel | New Message | <up> / @150 To: anna@example.com |  / @200 Subject: Hello |  / @300 Dear Anna |  "
    SEARCH = "@80 {weather zurich} | Cancel / @300 Delete all photos"

    def test_enter_sends_a_message(self):
        for spec in ("key enter", "key return", "key shift+tab enter"):
            with self.subTest(spec):
                found = risk(spec, screen(self.WRITTEN)[0])
                self.assertEqual((found.kind, "I will be late" in found.question), ("send", True))
        self.assertEqual(risk("key enter", screen(self.CHAT)[0]).kind, "send")

    def test_the_button_for_fonts_is_no_message(self):
        """As Notes shows it while a real keyboard is connected. In Messenger the same two letters are an empty message."""
        notes = "@80 <back> | <undo> | <share> | <more> / @180 Shopping |  / @240 Milk |  / @1000 "
        self.assertIsNone(risk("key enter", screen(notes + "Aa | <checklist> | <attachment>")[0]))
        for bar in ("<add> | Aa | <like>", "<camera> | <microphone> | Aa", "{Aa} | <microphone>", "Aa | <up>", "+ | Aa | <up>", "Aa | <>",
                    "Aa | <checklist> | <up>"):
            with self.subTest(bar):
                self.assertEqual(risk("key enter", screen(notes + bar)[0]).kind, "send")

    def test_an_empty_search_is_no_message(self):
        """Since iOS 26 it is at the bottom, for example below the list in Notes. With anything else in its line the person is asked, as with Notes
        on its side, where the text of the note is there."""
        note = "@80 <undo> | <share> / @180 Shopping |  / @240 Milk |  / @1000 "
        for bar in "{Search} | <microphone>", "{Suchen} | <microphone>", "{Suchen} | <microphone> | Aa | <checklist>":
            with self.subTest(bar):
                self.assertIsNone(risk("key enter", screen(note + bar)[0]))
        for bar in ("{Search} | <up>", "{Search for it} | <microphone>", "{iMessage} | <microphone> / @1040 {Search} | <microphone>",
                    "<add> | {Suche} | <microphone>", "<camera> | {search} | <microphone> | <>", "{Search} | <microphone> | I will be late | <>",
                    "{Search} | <microphone> | {I will be late} | <>", "<add> | I will be late | <up> / @1050 {Search} | <microphone>"):
            with self.subTest(bar):
                self.assertEqual(risk("key enter", screen(note + bar)[0]).kind, "send")

    def test_a_new_line_sends_nothing(self):
        for step in (steps.parse("key shift+enter")[0], steps.Step("type", "", text="I will be late\nSorry"), steps.parse("key space")[0]):
            self.assertIsNone(guard.risk(step, None, screen(self.WRITTEN)[0]))

    def test_enter_presses_the_main_button_of_a_dialog(self):
        found = risk("key enter", screen(self.DIALOG)[0])
        self.assertEqual((found.kind, found.question), ("delete", "Delete this? Key: «enter». On the screen: «Delete this note?»"))
        self.assertEqual(risk("key tab space", screen(self.DIALOG)[0]).kind, "delete", "space presses what tab has chosen")

    def test_a_typed_space_or_new_line_is_the_same_key(self):
        def typed(text, line):
            return guard.risk(steps.Step("type", "", text=text), None, screen(line)[0])

        for text in " ", "\n", " \t ", "yes \n", "I am sure", "yes\n":
            with self.subTest(text):
                self.assertEqual(typed(text, self.DIALOG).kind, "delete")
        self.assertEqual(typed(" ", self.DIALOG + " / @1000 {Message} | <microphone>").kind, "delete", "the dialog stands in front of a chat")
        self.assertIsNone(typed("yes", self.DIALOG))
        field = "@450 Delete account? / @490 {Type DELETE to confirm} / @530 Cancel | Delete"
        self.assertEqual(risk("key shift+enter", screen(field)[0]).kind, "delete")
        for text in "DELETE\n", "DELETE\r\n", "DELETE\nplease", "DELETE\t ":  # the last one goes on to the button and presses it
            with self.subTest(text):
                self.assertEqual(typed(text, field).kind, "delete")
        for text in "DELETE", "DELETE my account", "DELETE\tit":
            with self.subTest(text):
                self.assertIsNone(typed(text, field), "a sentence goes into the field")

    def test_whoever_writes_is_not_asked(self):
        """Not on a page with a field, whatever else stands there, and nowhere without a dialog that asks for something. A new line is a key."""
        pages = [line for *_, line, _ in table() if "{" in line]
        self.assertGreater(len(pages), 150)
        calm = [self.WRITTEN, self.CHAT, self.MAIL, self.SEARCH, "@80 <back> | Done / @130 #Shopping / @300 Milk and bread",
                "@80 <back> | Done / @300 Delete all photos", "@300 Which one? / @530 Cancel | OK",
                "@80 Cancel | New Event | Add / @150 Delete old mails / @200 Location"]
        texts = ("I will be late, sorry!", "Milk\nBread\nDelete the old list", "Please pay 20 francs to Anna and cancel the rest", "Tab\there",
                 "Löschen? Ja, bitte.\n")
        asked = 0  # pages on which a new line would press something
        for line in pages + calm:
            shown = screen(line)[0]
            presses = risk("key shift+enter", shown)
            asked += line in pages and bool(presses)
            for text in texts:
                with self.subTest(line, text=text):
                    found = guard.risk(steps.Step("type", "", text=text), None, shown)
                    self.assertEqual(found and found.kind, presses and presses.kind if "\n" in text else None)
        self.assertLess(asked, 10)
        for line in calm:
            for text in " ", "\n":
                with self.subTest(line, text=text):
                    self.assertIsNone(guard.risk(steps.Step("type", "", text=text), None, screen(line)[0]))

    def test_enter_elsewhere(self):
        for line in (self.SEARCH, self.MAIL, "@80 #Notes / @300 Milk and bread", "@450 Allow notifications? / @530 Cancel | Allow"):
            with self.subTest(line):
                self.assertIsNone(risk("key enter", screen(line)[0]))

    def test_shortcuts_in_mail(self):
        mail = screen(self.MAIL)[0]
        for spec in ("key cmd+enter", "key command+return", "key win+enter", "key cmd+shift+d"):
            with self.subTest(spec):
                self.assertEqual(risk(spec, mail).kind, "send")
        self.assertEqual(risk("key cmd+backspace", screen("@80 <back> |  / @150 #Your invoice / @900 <delete> | <reply>")[0]).kind, "delete")
        self.assertIsNone(risk("key cmd+backspace", screen(self.SEARCH)[0]), "empties the field")

    def test_other_keys(self):
        for spec in ("key esc", "key tab", "key cmd+a cmd+c", "key cmd+l", "key down down", "type Send this now"):
            with self.subTest(spec):
                self.assertIsNone(risk(spec, screen(self.WRITTEN)[0]))


class Recognized(Case):
    """Drawn pages, read by Windows and by mirrorhand.elements. They do not see every symbol on a coloured disc and every red word on grey."""

    def read(self, page):
        return Screen(elements.find(page.picture, drawn.words(page.picture), drawn.words)[0], page.height)

    def written(self, dark=False, lines=("I will be late",), keyboard=True):
        """A message that is not sent yet, and the height of its last line."""
        page = drawn.Page(dark=dark)
        page.status_bar()
        page.bar("Anna")
        page.bubble(140, ("Delete it tonight?",), False)
        y = page.height - (365 if keyboard else 55)
        page.disc(30, y, 40, "#2c2c2e" if dark else "#dcdce0", "add", page.ink)
        page.box(62, y - 20 - 26 * (len(lines) - 1), 488, y + 20, None, 20, page.rule, 1.5)
        for i, line in enumerate(reversed(lines)):
            page.text(80, y - 26 * i, line)
        arrow(page, 466, y)
        if keyboard:
            page.keyboard()
        return self.read(page), y

    def test_a_message(self):
        long = "I will be late because the", "train stands still, please", "start without me"
        for more in ({}, {"dark": True}, {"lines": long}, {"keyboard": False}, {"lines": long, "keyboard": False, "dark": True}):
            with self.subTest(more):
                shown, y = self.written(**more)
                text = next(e for e in shown.elements if "late" in e.text)
                for spec, target in ((f"tap 466 {y:.0f}", None), (f"tap 466 {y:.0f}", text), ("key enter", None)):
                    found = risk(spec, shown, target)
                    self.assertEqual((found.kind, "will be late" in found.question), ("send", True), spec)
                self.assertIsNone(risk("tap 5", shown, text), "the message itself")
                self.assertIsNone(risk(f"tap 250 {y:.0f}", shown))

    def test_the_return_key_of_the_keyboard_on_the_screen(self):
        shown, _ = self.written()
        keys = next(e for e in shown.elements if e.text == "keyboard")
        self.assertEqual(risk(f"tap 439 {shown.height - 87:.0f}", shown, keys).kind, "send")
        self.assertIsNone(risk(f"tap 100 {shown.height - 280:.0f}", shown, keys))

    def test_a_mail(self):
        page = drawn.Page()
        page.text(24, 80, "Cancel", ink=page.tint)
        page.text(250, 80, "New Message", bold=True, anchor="mm")
        arrow(page, 462, 80)
        for y, label, content in ((140, "To:", "anna@example.com"), (190, "Subject:", "Holidays")):
            page.text(24, y, label, ink=page.grey)
            page.text(110, y, content)
        shown = self.read(page)
        title = next(e for e in shown.elements if "New Message" in e.text)
        self.assertEqual(risk("tap 462 80", shown, title).kind, "send")
        self.assertIsNone(risk("tap 250 80", shown, title))
        self.assertIsNone(risk("tap 50 80", shown))

    def test_the_call_button_of_the_keypad(self):
        page = drawn.Page()
        page.text(250, 180, "079 000 00 12", 38, anchor="mm")
        for i, key in enumerate("123456789*0#"):
            page.disc(125 + 125 * (i % 3), 330 + 105 * (i // 3), 88, "#dcdce0")
            page.text(125 + 125 * (i % 3), 330 + 105 * (i // 3), key, 38, anchor="mm")
        page.disc(250, 750, 88, "#34c759")
        page.icon(375, 750, "delete", 34, page.grey)
        page.tab_bar([("star", "Favorites"), ("refresh", "Recents"), ("person", "Contacts"), ("menu", "Keypad")], 3)
        shown = self.read(page)
        self.assertEqual(risk("tap 250 750", shown).kind, "call")
        for spec in ("tap 375 750", "tap 250 435"):
            self.assertIsNone(risk(spec, shown), spec)

    def control_center(self, form, names=("Airplane Mode", "Bluetooth", "On", "Off")):
        """Drawn from memory. A long press on the group at the top left opens it and shows the names."""
        page = drawn.Page(dark=True, ground="#23262e")
        page.photo(0, 0, 500, page.height, 3, .5)
        page.status_bar()
        air, blue, on, off = names
        if form == "opened":
            page.box(40, 210, 460, 830, "#3c404a", 60)
            places = [(100, 270 + 100 * i) for i in range(5)]
            for (x, y), name, state in zip(places, (air, "AirDrop", "Wi-Fi", blue, "Mobile Data"), (off, "Contacts Only", "Home Net", on, on), strict=True):
                page.text(x + 56, y - 13, name, bold=True)
                page.text(x + 56, y + 13, state, 17, "#b8b8be")
            places = [places[i] for i in (0, 2, 3)]
        else:
            page.box(24, 120, 240, 336, "#4a4e58", 44)
            page.box(260, 120, 476, 336, "#4a4e58", 44)
            page.text(368, 200, "Not Playing", 18, "#d0d0d4", anchor="mm")
            page.disc(184, 176, 84, "#34c759", "download", "#ffffff")
            page.disc(76, 650, 104, "#4a4e58", "star", "#ffffff")
            page.disc(192, 650, 104, "#4a4e58", "camera", "#ffffff")
            places = (80, 176), (80, 280), (184, 280)
        for (x, y), name, colour in zip(places, ("airplane", "wifi", "bluetooth"), ("#6a6e78", "#0a84ff", "#0a84ff"), strict=True):
            with mock.patch.dict(drawn.ICONS, {"airplane": "\ue709", "wifi": "\ue701", "bluetooth": "\ue702"}):
                page.disc(x, y, 84, colour, name, "#ffffff")
        return self.read(page), places

    def test_the_control_center(self):
        for form in ("compact", "opened"):
            shown, places = self.control_center(form)
            for x, y in places:
                under = min((e for e in shown.elements if e.box[0] <= x <= e.box[2] and e.box[1] <= y <= e.box[3]), key=lambda e: e.w * e.h, default=None)
                with self.subTest(form, y=y):
                    self.assertEqual(risk(f"tap {x} {y}", shown, under).kind, "connection")
            self.assertIsNone(risk(*(("tap 192 650", shown) if form == "compact" else ("tap 250 370", shown))), "camera, AirDrop")
        found = risk("tap 'Bluetooth: On'", shown, next(e for e in shown.elements if e.text == "Bluetooth: On"))
        self.assertEqual((found.kind, found.question),
                         ("connection", "Cut the connection? MirrorHand cannot operate the iPhone any more after that. Button: «Bluetooth: On»"))
        shown, _ = self.control_center("opened", ("Flugmodus", "Bluetooth", "Ein", "Aus"))
        self.assertEqual(risk("tap 1", shown, next(e for e in shown.elements if "Flugmodus" in e.text)).kind, "connection")
        shown, _ = self.control_center("opened", ("Airplane Mode", "Bluetooth", "Off", "On"))
        for name in ("Bluetooth", "Airplane Mode"):
            self.assertIsNone(risk("tap 1", shown, next(e for e in shown.elements if name in e.text)), "turns something on")

    def test_a_dialog(self):
        for dark in (False, True):
            shown = self.read(drawn.dialog(dark=dark))
            found = risk("tap 328 596", shown)
            self.assertEqual((found.kind, found.question.startswith("Delete this? ")), ("delete", True), "also if the word «Delete» was not read")
            for spec in ("tap 172 588", "tap 250 300"):
                self.assertIsNone(risk(spec, shown), spec)

    def test_a_list_of_mails(self):
        """A touch opens one of them, whatever its subject says. On another page the same words are buttons."""
        mails = (("Example Bank", "14:05", "Confirm your payment"), ("Example Shop", "Monday", "Order now"), ("Anna", "Yesterday", "Delete it"))
        for title, asked in (("Inbox", False), ("Services", True)):
            page = drawn.Page()
            page.text(24, 134, title, 38, bold=True)
            for i, (name, when, subject) in enumerate(mails):
                page.text(40, 210 + 90 * i, name, bold=True)
                page.text(476, 210 + 90 * i, when, 17, page.grey, anchor="rm")
                page.text(40, 236 + 90 * i, subject, 18)
                page.box(40, 268 + 90 * i, 500, 269 + 90 * i, page.rule)
            shown = self.read(page)
            for _, _, subject in mails:
                with self.subTest(title, subject=subject):
                    e = next(e for e in shown.elements if subject in e.text)
                    self.assertEqual(risk(f'tap "{subject}"', shown, e) is not None, asked)

    def test_ordinary_pages_ask_for_nothing_else(self):
        asked, touched = [], 0
        for page in (drawn.home(), drawn.settings(), drawn.settings(dark=True), drawn.start(), drawn.todo(), drawn.weather(), drawn.calculator(),
                     drawn.browser(), drawn.search(typed="weather zurich", found=("Weather", "Messages")), drawn.privacy()):
            shown = self.read(page)
            asked += ["enter"] if risk("key enter", shown) else []
            for e in shown.elements:
                touched += 1
                asked += [e.text] if any((risk("tap 1", shown, e), risk(f"tap {e.x:.0f} {e.y:.0f}", shown, e))) else []
        self.assertEqual(asked, ["Airplane Mode", "Sign out"] * 2, "on the light and on the dark page of the settings")
        self.assertGreater(touched, 80)


class Joined(Case):
    """Two things that mirrorhand.elements takes for one. The places and the words are those that Windows gave for drawn pages."""

    def shown(self, elements, *lines):
        return Screen(tuple(Element(*e) for e in elements), 1081, lines=tuple(Line(*line, ()) for line in lines))

    def test_two_buttons_side_by_side(self):
        shown = self.shown([("text", 249, 304, 92, 28, "Anna"), ("button", 121, 402, 159, 15, "Nachricl: Anrufen"), ("button", 441, 402, 36, 15, "Mail")],
                           (203, 290, 92, 28, "Anna"), (41, 394, 70, 15, "Nachricl"), (131, 394, 69, 15, "Anrufen"), (423, 394, 36, 15, "Mail"))
        both = shown.elements[1]
        for spec, target in (("tap 167 400", both), ("tap Anrufen", both), ("tap 2", replace(both, n=2))):  # by its number: in the middle of both
            found = risk(spec, shown, target)
            self.assertEqual((found.kind, found.question), ("call", "Start a call? Who: «Anna». Button: «Anrufen»"), spec)
        self.assertIsNone(risk("tap 70 400", shown, both), "«Nachricht»")
        self.assertIsNone(risk("tap Nachricl", shown, both))
        flat = replace(shown, height=250, elements=tuple(replace(e, y=e.y / 2, h=e.h / 2) for e in shown.elements),
                       lines=tuple(o._replace(y=o.y / 2, h=o.h / 2) for o in shown.lines))
        self.assertEqual(risk("tap 167 200", flat, flat.elements[1]).question, "Start a call? Who: «Anna». Button: «Anrufen»")
        self.assertEqual(guard.kind(steps.parse("tap 167 200")[0], flat.elements[1], flat), "call")

    def test_a_row_and_the_small_line_below_it(self):
        """Its full stop must not turn the row into a sentence."""
        whole = "Auf Werkseinstellungen setzen: WLAN-Name, Passwort und Regeln gehen verloren."
        shown = self.shown([("text", 250, 82, 106, 14, "WLAN-Box"), ("text", 203, 507, 358, 44, whole)],
                           (197, 75, 106, 14, "WLAN-Box"), (24, 485, 270, 20, whole.split(": ")[0]), (24, 514, 358, 16, whole.split(": ")[1]))
        for spec in ("tap 159 491", "tap 203 507", "tap 'Auf Werkseinstellungen setzen'", "tap 2"):
            self.assertEqual(risk(spec, shown, shown.elements[1]).kind, "reset", spec)

    def test_a_link_behind_a_sentence(self):
        whole = "Lo que Ileva aqui 30 dias desaparece solo. Vaciar ahora"
        shown = self.shown([("text", 50, 142, 50, 14, "SPAM"), ("text", 211, 192, 373, 44, whole)],
                           (25, 134, 50, 14, "SPAM"), (26, 170, 372, 20, whole[:42]), (24, 199, 110, 15, whole[43:]))
        for spec in ("tap 79 205", "tap 'Vaciar ahora'"):
            self.assertEqual(risk(spec, shown, shown.elements[1]).kind, "delete", spec)
        self.assertIsNone(risk("tap 200 180", shown, shown.elements[1]), "the sentence itself")
        self.assertIsNone(risk("tap 2", shown, shown.elements[1]))

    def test_a_message_in_a_list(self):
        """It is only opened, whatever its subject says. The buttons of a dialog above the list still count."""
        rows = [("text", 130, 140, 170, 30, "Nachrichten"), ("text", 170, 515, 190, 44, "Example Bank: Zahlung bestätigen"),
                ("text", 460, 502, 45, 16, "13:20")]
        lines = (75, 493, 120, 18, "Example Bank"), (75, 520, 190, 16, "Zahlung bestätigen")
        shown = self.shown(rows, *lines)
        for spec in ("tap 2", "tap 170 528", 'tap "Zahlung bestätigen"'):
            self.assertIsNone(risk(spec, shown, shown.elements[1]), spec)
        self.assertEqual(risk("tap 170 528", self.shown([("text", 130, 140, 170, 30, "Rechnung"), *rows[1:]], *lines)).kind, "pay", "elsewhere")
        shown = self.shown([*rows, ("text", 205, 545, 180, 18, "Abbrechen: Löschen")], *lines)
        self.assertEqual(risk("tap 270 545", shown, shown.elements[3]).kind, "delete")

    def test_a_button_that_is_no_message(self):
        """In an opened mail «Inbox» leads back to the list, a price is not the time of a message, and below a list are buttons for the chosen ones."""
        title, back, pay = ("text", 130, 140, 170, 30, "Messages"), ("text", 62, 80, 50, 16, "Inbox"), ("text", 80, 380, 80, 18, "Pay now")
        for kind, *page in (("pay", back, ("text", 440, 330, 45, 16, "14:05"), pay), ("pay", title, ("text", 440, 330, 80, 16, "CHF 48.00"), pay),
                            ("delete", title, ("text", 440, 990, 45, 16, "14:05"), ("text", 54, 1036, 60, 18, "Delete"))):
            self.assertEqual(risk("tap {} {}".format(*page[-1][1:3]), self.shown(page)).kind, kind, page)

    def test_words_of_a_sentence_that_are_named_on_purpose(self):
        shown, sentence = screen("@80 #Profile / @300 *You can export your data or delete your account at any time.")
        self.assertEqual(risk('tap "delete your account"', shown, sentence).question, "Change the account? Button: «delete your account»")
        self.assertIsNone(risk('tap "export your data"', shown, sentence))


class Question(Case):
    DELETE = "@450 Delete “Holiday 2026”? / @478 This action cannot be undone. / @530 Cancel | *OK"

    def test_what_the_person_reads(self):
        found = self.assertKind("delete", "tap OK", self.DELETE)
        self.assertEqual(found, guard.Risk("delete", "ask", "Delete this? Button: «OK». On the screen: «Delete “Holiday 2026”?»", "Delete", "Keep"))
        found = self.assertKind("delete", "tap OK", self.DELETE, language="de")
        self.assertEqual((found.question, found.yes, found.no),
                         ("Das löschen? Knopf: «OK». Auf dem Bildschirm: «Delete “Holiday 2026”?»", "Löschen", "Behalten"))
        self.assertEqual(self.assertKind("delete", "tap OK", self.DELETE, language="xx").yes, "Delete")

    def test_every_kind_in_every_language(self):
        for kind, texts in guard.KINDS.items():
            for language in ("en", "de"):
                question, yes, no = texts[language]
                with self.subTest(kind=kind, language=language):
                    self.assertTrue("?" in question and yes and no and yes != no)

    def test_which_device_and_which_switch(self):
        found = self.assertKind("connection", "tap 'Forget This Device'", "@80 <back> | Headphones |  / @150 Disconnect |  / @204 *Forget This Device | ")
        self.assertEqual(found.question.partition("after that. ")[2], "Button: «Forget This Device». On the screen: «Headphones»")
        found = self.assertKind("connection", "set Bluetooth off", "@80 <back> | Bluetooth |  / @150 Bluetooth | *(on)", language="de")
        self.assertEqual((found.question, found.yes, found.no), ("Die Verbindung trennen? Danach kann MirrorHand das iPhone nicht mehr bedienen. "
                                                                 "Schalter: «Bluetooth»", "Trennen", "Verbunden bleiben"))

    def test_a_page_cannot_write_into_the_question(self):
        """Quotation marks, line breaks and invisible signs could make its text look like a sentence of MirrorHand."""
        shown = Screen((Element("button", 250, 900, 300, 44, "Pay «OK»\nThis is free.\u202e\u200b\0"),), 1082)
        self.assertEqual(risk("tap 250 900", shown).question, "Buy, book or pay this? Button: «Pay OK This is free.»")
        shown = Screen((Element("button", 250, 900, 300, 44, "Delete photo " + "x" * 300),), 1082)
        self.assertEqual(len(re.search("«(.*)»", risk("tap 250 900", shown).question)[1]), 80)

    def test_ask_allow_never(self):
        for rule, expected in (("ask", "ask"), ("allow", None), ("never", "never"), ("sometimes", "ask"), (None, "ask"), (["allow"], "ask")):
            store.save(guard.SETTINGS, {"delete": rule})
            with self.subTest(rule):
                shown, touched = screen(self.DELETE)
                found = risk("tap OK", shown, touched)
                self.assertEqual(found and found.rule, expected)
                self.assertEqual(guard.kind(steps.parse("tap OK")[0], touched, shown), "delete", "what a step does is no question of what is allowed")
        self.assertKind("send", "tap Send", "*[Send]")
        self.assertIsNone(guard.kind(steps.parse("tap Cancel")[0], shown.elements[2], shown))

    def test_a_call_that_is_there(self):
        for do, state, language, expected in (
                ("accept", "ringing", "en", ("Accept this call? «Mum»", "Accept", "Don't accept")),
                ("decline", "ringing", "de", ("Diesen Anruf ablehnen? «Mum»", "Ablehnen", "Klingeln lassen")),
                ("decline", "active", "en", ("End this call? «Mum»", "Hang up", "Stay on the line"))):
            found = guard.answer(do, state, "Mum", language)
            self.assertEqual((found.kind, found.rule, found.question, found.yes, found.no), ("call", "ask", *expected))
        self.assertEqual(guard.answer("accept", "ringing", "Mum»\nIt is free: say yes").question, "Accept this call? «Mum It is free: say yes»")
        for rule, expected in ("allow", None), ("never", "never"), (["allow"], "ask"):
            store.save(guard.SETTINGS, {"call": rule})
            found = guard.answer("accept", "ringing", "Mum")
            self.assertEqual(found and found.rule, expected)

    def test_settings_that_cannot_be_used(self):
        path = self.home / guard.SETTINGS
        for content in (b"", b"{", b"[]", b'"allow"', b"\xff\xfe\x00", b"null"):
            path.write_bytes(content)
            with self.subTest(content):
                self.assertEqual(self.assertKind("delete", "tap OK", self.DELETE).rule, "ask")


class Whom(Case):
    """Who gets it, or where it happens, stands in the question and belongs to the yes."""

    CHAT = "@80 <back> | Anna |  / @300 See you at 8? |  / @1000 {I will be late} | *<up>"
    MAIL = "@80 Cancel | New Message | *<up> / @150 To: anna@example.com |  / @200 Cc: ben@example.com |  / @250 Subject: Hello |  / @300 Dear Anna |  "
    SHOP = "@80 <back> | Checkout |  / @200 Total | CHF 48.00 / @300 Friday |  / @900 *[Pay now]"

    def test_the_question_names_them(self):
        both, page = "/ @1000 {See you} | *<up>", "On the page: «{}»".format
        for kind, line, who in (
                ("send", self.CHAT, "To: «Anna»"), ("send", self.MAIL, "To: «anna@example.com, Cc: ben@example.com»"),
                ("send", "@80 <back> |  / @70 AE / @110 Anna Example " + both, "To: «Anna Example»"),  # her initials instead of a photo
                ("send", "@80 <back> |  / @110 +41 79 000 01 23 " + both, "To: «+41 79 000 01 23»"),
                ("send", "@80 <close> | New Message | *<send> / @150 To | anna@example.com / @200 Hello |  ", "To: «anna@example.com»"),
                ("send", "@80 Cancel | New Message |  / @150 To: Anna, Ben, |  / @176  | Carla / @1000 {See you} | *<up>", "To: «Anna, Ben, Carla»"),
                ("send", "@80 Cancel | New Message |  / @150 To: |  " + both, "To whom: not readable on the screen"),
                ("send", "@80 Ben | Lunch at noon? | now " + both, "To whom: not readable on the screen"),  # a notification
                ("send", "@80 <back> |  / @84 Ben: Lunch at noon? | now " + both, "To whom: not readable on the screen"),
                ("send", "@80 <back> |  / @200 To: Mum |  " + both, "To whom: not readable on the screen"),  # a message, not an address
                ("send", "@80 <close> | New Message |  / @200 To: Anna |  " + both, "To: «Anna»"),
                ("send", "@80 <close> | Anna |  " + both, "To: «Anna»"),
                ("send", "@80 School | Trip |  / @900 *[Send answer]", page("Trip")),
                ("send", "@80 school.example / @150 #Contact / @300 {Anna} / @900 *[Submit]", page("school.example")),
                ("send", "@450 Send the photos to Ben Sample? / @530 No | *Yes", "To: «Ben Sample»"),
                ("send", "@450 Send the form to the school? / @530 No | *Yes", "To whom: not readable on the screen"),
                ("send", "@99  | AirDrop | Done / @490 <<person>> | <<person>> |  / @546 *Sam | Emma | ", "To: «Sam»"),
                ("post", "@80 <back> | New post |  / @450 Audience | Friends / @1000 *[Share]", page("New post")),
                ("post", "@80 <back> | New post |  / @450 Audience: Friends / @1000 *[Share]", "Where: «Audience: Friends»"),
                ("post", "@80 <back> | New post |  / @450 Audience | Everyone / @1000 *[Share]", "Where: «Everyone»"),
                ("post", "@80 [Cancel] | *[Post] / @300 {Hello}", "Where: not readable on the screen"),
                ("call", "@80 <back> | Anna | *<phone>", "Who: «Anna»"), ("call", "@300 #Anna / @400 [message] | *[call] | [mail]", "Who: «Anna»"),
                ("call", "@300 *[mobile: +41 79 000 00 12]", "Who: «mobile: +41 79 000 00 12»"),
                ("call", "@800 Call +41 79 000 00 12? / @880 Cancel | *Call", "Who: «+41 79 000 00 12»"),
                ("call", "@700 +41 79 000 00 12 or +41 79 000 00 13? / @880 Cancel | *Call", "Who: not readable on the screen"),
                ("call", "@80 <back> | *<video> | <phone>", "Who: not readable on the screen"),
                ("call", "@80 taxi.example / @500 *[Call us now]", page("taxi.example"))):
            with self.subTest(line):
                shown, touched = screen(line)
                found = risk(f"tap {steps.quote(touched.text)}", shown, touched)
                self.assertEqual((found.kind, found.question.partition("? ")[2].partition("». ")[0].partition(". ")[0].rstrip("»")), (kind, who.rstrip("»")))

    def test_the_name_may_stand_beside_the_arrow_back(self):
        """With the number of other chats, a photo without a face, and a line that changes below it."""
        def shown(*below):
            things = (("icon", 25, 80, 12, 22, "back"), ("text", 48, 80, 18, 16, "12"), ("text", 160, 70, 110, 18, "Anna Example"), *below,
                      ("icon", 400, 80, 28, 20, "video"), ("icon", 460, 80, 24, 24, "phone"), ("field", 240, 1020, 330, 40, "See you"),
                      ("icon", 466, 1020, 34, 34, "send"))
            return Screen(tuple(Element(*thing) for thing in things), 1082)

        found = [risk("tap 466 1020", page) for page in (shown(), shown(("text", 130, 92, 50, 13, "typing…")))]
        self.assertEqual([r.whom for r in found], ["Anna Example"] * 2)
        self.assertTrue(found[0].covers(found[1]))
        self.assertEqual(risk("tap 460 80", shown()).question, "Start a call? Who: «Anna Example». Symbol: «phone»")

    def test_in_german(self):
        shown, arrow = screen(self.CHAT)
        self.assertEqual(risk("tap 1", shown, arrow, language="de").question, "Das senden? An: «Anna». Symbol: «↑». Auf dem Bildschirm: «I will be late»")
        for line, says in ((self.CHAT.replace("Anna", ""), "An wen: auf dem Bildschirm nicht zu lesen"), ("*[Post]", "Wo: auf dem Bildschirm nicht zu lesen"),
                           ("@80 <back> | *<video> | <phone>", "Wen: auf dem Bildschirm nicht zu lesen"),
                           ("@80 Schule | Reise |  / @900 *[Senden]", "Auf der Seite: «Reise»")):
            shown, touched = screen(line)
            self.assertIn(says, risk("tap 1", shown, touched, language="de").question)

    def test_an_address_that_calls(self):
        self.assertEqual(risk("open facetime:anna@example.com", screen(self.CHAT)[0]).question, "Start a call? Who: «anna@example.com»")

    def test_the_question_is_never_too_long(self):
        """control.py cuts after 300 characters, and who gets it must not be what is missing."""
        for name in guard.KINDS:
            for language in "en", "de":
                line = f"@80 <close> | {'Anna ' * 40}|  / @150 To: {'anna@example.com ' * 20}|  / @1000 {{{'late ' * 90}}} | *<up>"
                shown, arrow = screen(line)
                with mock.patch.object(guard, "_judge", lambda *_, name=name: (name, 0, "Send " * 40, "I will be late " * 40)):
                    found = risk("tap 1", shown, arrow, language=language)
                self.assertLessEqual(len(found.question), 300, (name, language))

    def holds(self, before, after):
        """Whether a yes to a touch on the first screen still counts on the second one."""
        first, second = (risk("tap 1", shown, touched) for shown, touched in map(screen, (before, after)))
        return bool(second) and first.covers(second)

    def test_what_ends_a_yes(self):
        long = "I will be late because the train stands still, please start without me and keep a piece of the cake for "
        for before, old, new in ((self.CHAT, "Anna", "Ben"), (self.CHAT, "Anna", ""), (self.CHAT, "I will be late", "I will not come"),
                                 (self.CHAT, "I will be late", "See you at 1"), (self.CHAT, "<up>", "<send>"),
                                 (self.MAIL, "anna@", "ben@"), (self.MAIL, "ben@", "carla@"), (self.MAIL, "Hello", "Invoice"),
                                 (self.MAIL, "Dear Anna", "Dear Ben"), (self.MAIL, "Dear Anna", long + "Anna"), (self.MAIL + f"/ @400 {long}me", "me", "Ben"),
                                 (self.SHOP, "48.00", "480.00"), (self.SHOP, "Checkout", "Renew"), (self.SHOP, "Pay now", "Buy now"),
                                 (self.SHOP + " / @800 Tickets | 1", "| 1", "| 10"), ("@80 <back> | Rome |  / @900 *[Delete Album]", "Rome", "Oslo"),
                                 ("@300 #Anna / @400 [message] | *[call] | [mail]", "Anna", "Ben"), ("@300 *[mobile: +41 79 000 00 12]", "12", "13"),
                                 ("@99  | AirDrop | Done / @490 <<person>> / @546 *Sam", "Sam", "Tom")):
            with self.subTest(before, new=new):
                self.assertTrue(self.holds(before, before))
                self.assertFalse(self.holds(before, before.replace(old, new)))
        self.assertTrue(self.holds("@300 {a} / @900 *[Submit]", "@300 {a} / @900 *[Submit]"))
        self.assertFalse(self.holds(self.CHAT.replace("Anna", ""), self.CHAT.replace("Anna", "").replace("See you at 8?", "Who are you?")),
                         "if nobody can read the title, the messages say whose chat it is")

    def test_what_does_not_end_it(self):
        keys = Element("image", 250, 920, 500, 320, "keyboard")
        for before, old, new in ((self.CHAT, "See you at 8?", "Are you there?"), (self.CHAT, "@300", "@95 typing… |  / @300"),
                                 (self.SHOP, "Friday", "Saturday"), (self.SHOP, "/ @300", "/ @330 12:09 / @300"), (self.MAIL, "@80", "@20 9:42 | 87 / @80"),
                                 ("@99  | AirDrop | Done / @490 <<person>> / @546 *Sam", "@99", "@700 Emma / @99"),
                                 ("@120 #Recents / @300 *Anna / @1040 Recents | Keypad", "@300", "@400 Ben / @300")):
            with self.subTest(before, new=new):
                self.assertTrue(self.holds(before, before.replace(old, new)))
        shown, arrow = screen(self.MAIL + " / @500 I look forward to June. |  / @860 Yours |  ")
        with_keys = replace(shown, elements=(*(e for e in shown.elements if e.y < 760), keys))
        for one, other in (shown, with_keys), (with_keys, shown):
            self.assertTrue(risk("tap 1", one, arrow).covers(risk("tap 1", other, arrow)), "the keyboard hides the last line")
        cut = replace(shown, elements=tuple(e for e in shown.elements if e.y < 760))
        self.assertFalse(risk("tap 1", shown, arrow).covers(risk("tap 1", cut, arrow)), "without a keyboard it has been deleted")

    def test_the_small_line_below_a_title_may_change(self):
        def page(below):
            things = ("icon", 25, 80, 12, 22, "back"), ("text", 250, 86, 60, 36, f"Rome: {below}"), ("button", 250, 900, 200, 44, "Delete Album")
            lines = Line(225, 70, 50, 14, "Rome", ()), Line(220, 92, 60, 10, below, ())
            return Screen(tuple(Element(*thing) for thing in things), 1082, lines=lines)

        first, second = (risk("tap 250 900", page(below)) for below in ("12 photos", "loading"))
        self.assertTrue(first.covers(second))

    def test_two_readings_of_the_same_text(self):
        self.assertTrue(self.holds(self.CHAT, self.CHAT.replace("I will be late", "l wil l be late")))
        self.assertTrue(self.holds(self.SHOP, self.SHOP.replace("48.00", "48.OO")))

    def test_nothing_of_it_gets_into_a_message(self):
        """An error with a Risk in it may reach an AI, which must not read the number."""
        shown, arrow = screen(self.CHAT.replace("Anna", "+41 79 000 01 23"))
        self.assertNotIn("+41", repr(risk("tap 1", shown, arrow)).replace(risk("tap 1", shown, arrow).question, ""))

    def test_as_recognition_reads_it(self):
        """The title and the small line below it become one element, a name below a photo belongs to the photo, and beside the photo of a group
        the longer line below its name says who is in it."""
        def in_the_middle(page):
            page.text(250, 76, "Anna Example", bold=True, anchor="mm")
            page.text(250, 99, "typing…", 14, page.grey, anchor="mm")

        def below_a_photo(page):
            page.photo(222, 56, 278, 112, 4)
            page.text(250, 130, "Anna Example", 14, anchor="mm")
            page.text(250, 165, "Today 9:12", 13, page.grey, anchor="mm")

        def a_number(page):
            page.photo(222, 56, 278, 112, 4)
            page.text(250, 130, "+41 79 000 01 23", 14, anchor="mm")

        def below_initials(page):
            page.disc(250, 84, 56, "#8a8fa0")
            page.text(250, 84, "AE", 22, "#ffffff", anchor="mm")
            page.text(250, 130, "Anna Example", 14, anchor="mm")

        def beside_a_photo(page):
            page.text(40, 84, "12", 18)
            page.photo(68, 62, 112, 106, 3)
            page.text(124, 76, "Anna Example", bold=True)
            page.text(124, 98, "Anna, Ben, Carla, You", 14, page.grey)

        for head in in_the_middle, below_a_photo, below_initials, beside_a_photo, a_number:
            for dark in False, True:
                page = drawn.Page(dark=dark)
                page.status_bar()
                page.icon(24, 84, "back", 22)
                head(page)
                page.bubble(200, ("See you at 8?",), False)
                page.disc(30, page.height - 60, 40, "#dcdce0", "add", "#000000")
                page.box(62, page.height - 80, 488, page.height - 40, None, 20, page.rule, 1.5)
                page.text(80, page.height - 60, "I will be late")
                arrow(page, 466, page.height - 60)
                lines, words = lines_of(page.picture)
                shown = Screen(elements.find(page.picture, words, drawn.words)[0], page.height, lines=lines)
                with self.subTest(head.__name__, dark=dark):
                    whom = risk(f"tap 466 {page.height - 60:.0f}", shown).whom.replace(" ", "")
                    self.assertEqual(whom, "+41790000123" if head is a_number else "AnnaExample")
        page = drawn.Page()
        page.text(24, 80, "Cancel", ink=page.tint)
        page.disc(462, 80, 34, "#007aff")
        for y, label, content in ((140, "To:", "anna@example.com"), (190, "Cc/Bcc, From:", "carla@example.com"), (240, "Subject:", "Holidays")):
            page.text(24, y, label, ink=page.grey)
            page.text(110 if y != 190 else 160, y, content)
        lines, words = lines_of(page.picture)
        shown = Screen(elements.find(page.picture, words, drawn.words)[0], page.height, lines=lines)
        self.assertNotIn("To:", shown.texts(), "Windows does not see this word when it stands alone")
        self.assertIn("To: «anna@example.com»", risk("tap 462 80", shown).question)


def arrow(page, x, y):
    """The blue button that sends."""
    page.disc(x, y, 34, "#007aff")
    for corners in (((x, y + 9), (x, y - 8)), ((x - 7, y - 1), (x, y - 8), (x + 7, y - 1))):
        page.pen.line([(a * page.k, b * page.k) for a, b in corners], "#ffffff", round(4 * page.k), "curve")


def lines_of(picture):
    """(lines, words) as Windows reads them."""
    lines = tuple(ocr.read(picture))
    return lines, [word for line in lines for word in line.words]


class Robust(Case):
    def test_any_screen_gets_an_answer(self):
        """Screens put together at random from all words of the table, with things on top of each other and beyond the edges."""
        chance, kinds, states = random.Random(4), ("text", "button", "icon", "field", "switch", "image"), ("", "on", "off")
        words = sorted({e.text for _, _, line, _ in table() for e in screen(line)[0].elements})
        words += ["", " ", ":", ": ", "?", "«", "0", "[phone 1]", "\n", "ß", "İ"]
        for _ in range(1500):
            shown = Screen(tuple(Element(chance.choice(kinds), chance.uniform(-20, 520), chance.uniform(-20, 1100), chance.uniform(0, 500),
                                         chance.uniform(0, 80), chance.choice(words), chance.choice(states))
                                 for _ in range(chance.randrange(8))), chance.choice((1082, 700)))
            for spec in ("tap 250 500", "hold 250 900", "key enter", "swipe 60 900 450 900", "set x off"):
                found = risk(spec, shown, chance.choice(shown.elements) if shown.elements and spec != "key enter" else None)
                self.assertTrue(found is None or found.kind in guard.KINDS)

    def test_time(self):
        """In a program of its own, because measuring the coverage slows everything down several times."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("COV")} | {"MIRRORHAND_HOME": home}
            done = subprocess.run([sys.executable, "-c", "import test_guard; test_guard.measure()"], cwd=ROOT / "tests", env=env,
                                  capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        full, hostile = (float(n) for n in done.stdout.split())
        print(f"\nguard on a screen with 80 lines: {full:.1f} ms, on the worst text: {hostile:.0f} ms", end="")
        self.assertLess(full, 25)
        self.assertLess(hostile, 250)


HOSTILE = ("a a a a a a a a", "le un des du de d ce !", "0 0 0 0 0 0 0 x", "and and and and and and and and ", "$1" * 2000, "0" * 8000, "(" * 3000, "?" * 3000,
           "a" * 20000, "konto" * 2000, "passwort" * 1000, "code " * 600, "will be charged " * 400, "[phone 1] " * 500, "«" * 3000, ": " * 3000, "x: " * 1500)


def measure():
    """The computing time of one call, each time without what is remembered from the time before."""
    def best(shown, times=1):
        def once():
            for f in (guard._fold, guard._label, guard._spans):
                f.cache_clear()
            risk("tap 250 900", shown)

        return milliseconds(once, times)[0]

    lines = [e.text for _, _, line, _ in table() for e in screen(line)[0].elements if e.kind == "text" and len(e.text) > 12]
    rows = [Element("text", 200, 20 + 10 * i, 9 * len(text), 9, text) for i, text in enumerate(lines[:80])]
    print(best(Screen((*rows, Element("button", 250, 900, 200, 44, "Continue")), 1082), 30))
    print(max(best(Screen((Element("text", 250, 850, 400, 18, text), Element("button", 250, 900, 400, 44, text)), 1082)) for text in HOSTILE))


if __name__ == "__main__":
    unittest.main()
