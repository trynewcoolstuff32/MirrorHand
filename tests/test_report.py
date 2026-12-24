# SPDX-License-Identifier: FSL-1.1-MIT
"""Replay, bug report, comparisons and overview, made from invented sessions and pages."""

import base64
import contextlib
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from journal_pages import BLUE, GREY, Drawing, alert, page
from PIL import Image, ImageDraw
from test_journal import Case, did

from mirrorhand import __version__, journal, report, store
from mirrorhand.model import Element, PhoneError, Screen
from mirrorhand.steps import STEPS, quote

ROWS = [("Airplane Mode", False), ("Wi-Fi", "Home"), ("Bluetooth", "On"), ("Notifications", ""), ("Focus", "Work"), ("Vibration", True)]


def but(**changed):
    """ROWS with other values: but(Focus="Off")."""
    return [(name, changed.get(name.replace(" ", "_").replace("-", "_"), value)) for name, value in ROWS]


def with_mark(screen, box, colour):
    """The same screen with something in the picture that the text recognition does not mention."""
    picture = screen.picture.copy()
    k = picture.width / 500
    ImageDraw.Draw(picture).rectangle([v * k for v in box], colour)
    return replace(screen, picture=picture)


def encoded(screen, kind, **how):
    out = io.BytesIO()
    screen.picture.save(out, kind, **how)
    return replace(screen, picture=Image.open(out).convert("RGB"))


class Comparing(unittest.TestCase):
    def changes(self, before, after):
        return [(c.kind, c.name, c.old, c.new) for c in report.compare(before, after).changes]

    def assertSame(self, before, after):
        for a, b in ((before, after), (after, before)):
            found = report.compare(a, b)
            self.assertEqual((found.changes, found.text), ((), "No difference."))

    def test_the_same_page(self):
        self.assertSame(page(ROWS), page(ROWS))

    def test_clock_and_battery_do_not_count(self):
        self.assertSame(page(ROWS, clock="9:41", battery="80"), page(ROWS, clock="12:05", battery="7"))

    def test_a_cursor_a_scroll_bar_and_the_home_indicator_do_not_count(self):
        for box, colour in (((120, 227, 122, 253), BLUE), ((492, 300, 495, 460), (120, 120, 120)), ((160, 1066, 340, 1071), (0, 0, 0))):
            with self.subTest(box):
                self.assertSame(page(ROWS), with_mark(page(ROWS), box, colour))

    def test_compression_does_not_count(self):
        for dark in (False, True):
            here = page(ROWS, dark=dark, scale=1.5)
            for kind, how in (("WEBP", {"quality": 85}), ("JPEG", {"quality": 50})):
                with self.subTest(kind=kind, dark=dark):
                    self.assertSame(here, encoded(here, kind, **how))

    def test_another_size_of_the_same_picture_does_not_count(self):
        large = page(ROWS, scale=2.58)
        self.assertSame(large, replace(large, picture=large.picture.resize((750, 1623))))

    def test_a_text_read_differently_from_the_same_pixels_does_not_count(self):
        here = page(ROWS)
        read = tuple(replace(e, text=e.text.replace("Wi-Fi", "Wi Fi").replace("Focus", "")) for e in here.elements)
        self.assertSame(here, replace(here, elements=read))

    def test_another_value(self):
        found = report.compare(page(ROWS), page(but(Wi_Fi="Off")))
        [c] = found.changes
        self.assertEqual((c.kind, c.name, c.old, c.new), ("text", "Wi-Fi", "Home", "Off"))
        self.assertEqual(found.text, "Wi-Fi: «Home» is now «Off».")
        for box in (c.before, c.after):
            left, top, right, bottom = box
            self.assertTrue(390 < left < right < 460 and 225 < top < bottom < 255, box)

    def test_a_switch(self):
        self.assertEqual(self.changes(page(ROWS), page(but(Airplane_Mode=True))), [("switch", "Airplane Mode", "off", "on")])

    def test_a_switch_that_has_the_text_of_its_row(self):
        """The recognition of elements puts the two together."""
        def rows(on):
            s = page(but(Bluetooth=on))
            return replace(s, elements=tuple(replace(e, text="Bluetooth") if e.kind == "switch" and abs(e.y - 310) < 9 else e
                                             for e in s.elements if e.text != "Bluetooth"))
        self.assertEqual(report.compare(rows(True), rows(False)).text, "Bluetooth: now off.")

    def test_the_title_right_below_the_status_bar(self):
        self.assertEqual(self.changes(page(ROWS), page(ROWS, title="General")), [("text", "", "Settings", "General")])

    def test_a_new_row_moves_the_others(self):
        after = page([("Update available", "1"), *ROWS])
        self.assertEqual(self.changes(page(ROWS), after), [("new", "", "", "Update available, 1"), ("moved", "Airplane Mode", "", "")])
        self.assertEqual(report.compare(page(ROWS), after).text.splitlines()[-1], "9 texts, from «Airplane Mode» on, moved down by 70.")
        self.assertEqual({c[0] for c in self.changes(after, page(ROWS))}, {"gone", "moved"})

    def test_a_row_that_disappears(self):
        [c] = report.compare(page(ROWS), page(ROWS[:-1])).changes
        self.assertEqual((c.kind, c.old, c.after), ("gone", "Vibration, switch", None))

    def test_a_card_that_appears_with_its_texts(self):
        def drawn(shown):
            d = Drawing()
            for i in range(4):
                d.text(47, 170 + 40 * i, f"Row {i}")
            if shown:
                d.area(24, 420, 476, 520, (255, 214, 10), 20)
                d.text(47, 450, "Voucher")
                d.text(453, 490, "Use", anchor="rm")
            return d.screen()

        for one, two, kind, side in ((drawn(False), drawn(True), "new", "after"), (drawn(True), drawn(False), "gone", "before")):
            [c] = report.compare(one, two).changes
            self.assertEqual((c.kind, c.new or c.old), (kind, "Voucher, Use"))
            self.assertTrue(all(abs(a - b) <= 6 for a, b in zip(getattr(c, side), (24, 420, 476, 520), strict=True)), c)

    def test_a_scrolled_list(self):
        rows = [(f"Contact {i}", "") for i in range(20)]
        before, after = page(rows[:12]), page(rows[4:16], top=131.6)
        self.assertEqual(self.changes(before, after), [("moved", "Contact 4", "", "")]
                         + [("gone", "", f"Contact {i}", "") for i in range(4)] + [("new", "", "", f"Contact {i}") for i in range(12, 16)])

    def test_a_list_in_another_order(self):
        rows = [(f"Contact {i}", "") for i in range(6)]
        found = report.compare(page(rows), page([rows[0], rows[5], *rows[1:5]]))
        self.assertEqual(found.text.splitlines(), ["«Contact 5» moved up by 280.", "4 texts, from «Contact 1» on, moved down by 70."])

    def test_icons_that_disappear_while_scrolling(self):
        rows, icons = [(f"Contact {i}", "") for i in range(12)], [(300, 505, 330, 535), (300, 645, 330, 675)]
        before = page(rows)
        for icon in icons:
            before = with_mark(before, icon, BLUE)
        gone = [c for c in report.compare(before, page(rows, top=100)).changes if c.kind == "look"]
        self.assertEqual([(c.name, c.after) for c in gone], [("Contact 5", None), ("Contact 7", None)])
        for c, icon in zip(gone, icons, strict=True):
            self.assertTrue(all(abs(a - b) <= 6 for a, b in zip(c.before, icon, strict=True)), c.before)

    def test_the_parts_of_a_symbol_are_one_difference(self):
        picture = page(ROWS).picture.copy()
        pen = ImageDraw.Draw(picture)
        pen.ellipse((300, 340, 380, 420), outline=BLUE, width=4)
        pen.ellipse((334, 374, 346, 386), BLUE)
        self.assertEqual([c[0] for c in self.changes(page(ROWS), replace(page(ROWS), picture=picture))], ["look"])

    def test_something_without_a_text(self):
        """An icon or a picture has another colour."""
        before = with_mark(page(ROWS), (300, 365, 330, 395), BLUE)
        after = with_mark(page(ROWS), (300, 365, 330, 395), (255, 149, 0))
        self.assertEqual(self.changes(before, after), [("look", "Notifications", "", "")])
        [c] = report.compare(before, after).changes
        self.assertTrue(all(abs(a - b) <= 6 for a, b in zip(c.after, (300, 365, 330, 395), strict=True)), c.after)
        self.assertEqual(report.compare(page(ROWS), after).text, "Looks different: near «Notifications».")

    def test_light_and_dark(self):
        self.assertEqual(self.changes(page(ROWS), page(ROWS, dark=True)), [("look", "", "", "")])
        self.assertEqual(report.compare(page(ROWS), page(ROWS, dark=True)).text, "Looks different: almost everything.")

    def test_a_message_in_front(self):
        here = page(ROWS)
        kinds = self.changes(here, alert(here, "No Internet", "Try again later."))
        self.assertEqual([c for c in kinds if c[0] == "new"], [("new", "", "", t) for t in ("No Internet", "Try again later.", "OK")])
        self.assertLessEqual(len(kinds), 6, kinds)

    def test_another_page(self):
        other = page([("Name", "iPhone"), ("Software", "26.1"), ("Model", "14 Plus"), ("Storage", "128 GB")], title="About")
        found = report.compare(page(ROWS), other)
        self.assertEqual([(c.kind, c.old, c.new) for c in found.changes], [("page", "Settings", "About")])
        self.assertEqual(found.text, "Another page: «Settings» before, «About» now.")

    def test_two_runs_in_another_resolution(self):
        """The heights in units then differ by a fraction, and are rounded to another number of rows."""
        for heights in ((1082.4, 1082.6), (1082.6, 1082.4)):
            before, same, other = (page(rows, height=h) for rows, h in ((ROWS, heights[0]), (ROWS, heights[1]), ([("Update", "1"), *ROWS], heights[1])))
            with self.subTest(heights=heights):
                self.assertEqual(report.compare(before, same).text, "No difference.")
                self.assertEqual([c.kind for c in report.compare(before, other).changes], ["new", "moved"])

    def test_a_text_in_another_colour(self):
        """A button that cannot be tapped any more turns grey."""
        def save(colour, y=500):
            d = Drawing()
            d.text(250, 300, "Name", anchor="mm")
            d.text(250, y, "Save", 20, colour, "mm")
            return d.screen()
        for before in (None, GREY, BLUE):
            for after in (None, GREY, BLUE):
                with self.subTest(before=before, after=after):
                    expected = "No difference." if before == after else "Looks different: near «Save»."
                    self.assertEqual(report.compare(save(before), save(after)).text, expected)

    def test_another_tab(self):
        """The recognition marks the active tab, and only that one."""
        def tabs(active):
            d = Drawing()
            for i, name in enumerate(("Home", "Search", "Profile")):
                d.text(100 + 150 * i, 1000, name, 17, BLUE if name == active else None, "mm")
                d.found[-1] = replace(d.found[-1], kind="button", state="selected" if name == active else "")
            return d.screen()
        found = report.compare(tabs("Home"), tabs("Search"))
        self.assertEqual(found.text.splitlines(), ["Home: now not selected.", "Search: now selected."])
        self.assertEqual([c.say("de") for c in found.changes], ["Home: jetzt nicht gewählt.", "Search: jetzt gewählt."])

    def test_pages_without_a_title(self):
        """The first page of the home screen has none."""
        apps, shop = page([(f"App {i}", "") for i in range(6)], title=""), page([(f"Mail {i}", "") for i in range(6)], "Inbox")
        apps, other = (replace(s, elements=tuple(e for e in s.elements if e.y > 216)) for s in (apps, page(ROWS)))
        for before, after, en, de in ((apps, shop, "Another page: untitled before, «Inbox» now.", "Andere Seite: vorher ohne Titel, jetzt «Inbox»."),
                                      (apps, other, "Another page.", "Andere Seite."),
                                      (shop, page(ROWS, "Inbox"), "Other content under «Inbox».", "Anderer Inhalt unter «Inbox».")):
            [change] = report.compare(before, after).changes
            self.assertEqual((change.say(), change.say("de")), (en, de))

    def test_another_page_with_the_same_symbols(self):
        """The bars at the top and at the bottom of an app are the same on all of its pages."""
        bar = [Element("icon", 40 + 60 * i, 1000, 24, 24, name) for i, name in enumerate(("home", "search", "", "", "", "more"))]
        before, after = (replace(s, elements=(*s.elements, *bar)) for s in (page(ROWS), page([(f"Mail {i}", "") for i in range(6)], "Inbox")))
        self.assertEqual(self.changes(before, after), [("page", "", "Settings", "Inbox")])

    def test_what_is_only_measured_differently_has_not_moved(self):
        """A symbol lights up, and the recognition puts its frame somewhere else."""
        before = page(ROWS)
        after = with_mark(before, (60, 305, 90, 316), BLUE)
        after = replace(after, elements=tuple(replace(e, y=e.y - 6) if e.text == "Bluetooth" else e for e in after.elements))
        self.assertEqual(self.changes(before, after), [("look", "Bluetooth", "", "")])

    def test_the_title_of_a_page_is_no_symbol(self):
        before, after = page(ROWS), page([(f"Mail {i}", "") for i in range(9)], title="")
        after = replace(after, elements=(Element("icon", 250, 81, 30, 30, "search"), Element("text", 90, 130, 80, 18, "Inbox"), *after.elements))
        self.assertEqual(self.changes(before, after), [("page", "", "Settings", "Inbox")])

    def test_without_pictures_the_texts_are_compared(self):
        before, after = (replace(s, picture=None) for s in (page(ROWS), page(but(Wi_Fi="Off", Airplane_Mode=True))))
        self.assertEqual([c[0] for c in self.changes(before, after)], ["switch", "text"])
        self.assertIsNone(report.compare(before, after).picture())

    def test_another_iphone(self):
        """The texts sit elsewhere and the pictures cannot be laid over each other."""
        self.assertEqual(self.changes(page(ROWS), page(but(Wi_Fi="Off"), height=889)), [("text", "Wi-Fi", "Home", "Off")])

    def test_nothing_at_all(self):
        empty = Drawing().screen()
        self.assertSame(empty, empty)
        self.assertEqual([c[0] for c in self.changes(empty, page(ROWS))], ["page"])

    def test_the_picture_shows_both_with_numbers(self):
        before, after = page(ROWS), page(but(Wi_Fi="Off"))
        picture = report.compare(before, after).picture()
        self.assertEqual(picture.size, (1020, 1082))
        mark = report.MARK
        left, right = picture.crop((0, 0, 500, 1082)), picture.crop((520, 0, 1020, 1082))
        for half, screen in ((left, before), (right, after)):
            self.assertIn(mark, {c for _, c in half.getcolors(1 << 24)})
            rest = half.crop((0, 300, 500, 1082))
            self.assertEqual(rest.tobytes(), screen.picture.crop((0, 300, 500, 1082)).tobytes())


HOME = page(ROWS)
WIFI = page([("Wi-Fi", True), ("My network", ""), ("Other", "")], title="Wi-Fi")
OFF = page([("Wi-Fi", False), ("My network", ""), ("Other", "")], title="Wi-Fi")
LOST = alert(OFF, "Cannot Connect to Server", "Check your internet connection", "and try again.", buttons=("Cancel", "Retry"))
NAME = Element("text", 70, 240, 47, 15, "Wi-Fi")
SWITCH = Element("switch", 419, 170, 73, 32, state="on")
EVIL = """</script><script>document.title="broken"</script><!--<script> <img src=x onerror=alert(1)> `|` @someone \u2028 \u202e"""


class Recorded(Case):
    def session(self, *steps, title="", about=None, settings=None):
        """steps: (what an AI wrote, the screen before, the screen after, more)"""
        store.save("settings.json", {"journal": settings or {}})
        j = self.journal(lambda: about or {})
        j.begin(title)
        for spec, before, after, *rest in steps:
            more = dict(*rest)
            outcome = did(spec, **{k: more.pop(k) for k in ("text", "target", "ms") if k in more})
            j.step(outcome, more.pop("who", "Claude"), before, after, **more)
            self.assertTrue(j.flush(30))  # with more than a few steps waiting, the journal gives up pictures
        j.close()
        return journal.read()


class Sentences(Recorded):
    def test_every_step_has_one_in_both_languages(self):
        examples = {
            "open": "open Mail", "home": "home", "back": "back", "apps": "apps", "close": "close Mail", "tap": "tap Mail",
            "hold": "hold 10 20 s=1", "double": "double Mail",
            "type": "type hello", "clear": "clear", "key": "key cmd+a", "set": "set Wi-Fi off", "pick": "pick 7:30",
            "scroll": "scroll to Privacy", "flick": "flick left",
            "swipe": "swipe 1 2 3 4.5", "drag": "drag 1 2 to Trash", "expect": 'expect "My {what}" t=5', "gone": "gone Mail", "wait": "wait 1.5",
            "paste": "paste hi 🙂", "pinch": "pinch out Map", "rotate": "rotate upright",
            "look": "look", "read": "read", "find": "find Mail", "name": "name 12 Cart", "skill": "skill login user=anna", "help": "help skills",
            "status": "status", "connect": "connect", "pause": "pause"}
        self.assertEqual(set(examples), set(STEPS))
        s = self.session(*((spec, None, None) for spec in examples.values()))
        en, de = ({x["name"]: report._say(x, language) for x in s.steps} for language in ("en", "de"))
        for x in s.steps:
            self.assertNotIn(x["step"], (en[x["name"]], de[x["name"]]))
        for name, said in (("tap", "Tap «Mail»"), ("hold", "Hold 10,20"), ("type", "Type 5 characters"), ("paste", "Paste 4 characters"),
                           ("pinch", "Zoom in with two fingers"), ("set", "Turn off «Wi-Fi»"), ("pick", "Turn the wheel to «7:30»"),
                           ("scroll", "Scroll to «Privacy»"), ("flick", "Flick left"), ("rotate", "Turn the app upright"),
                           ("swipe", "Swipe from 1,2 to 3,4.5"), ("drag", "Drag 1,2 to «Trash»"),
                           ("expect", "Wait for «My {what}»"), ("wait", "Wait 1.5 s"), ("name", "Name #12 «Cart»")):
            self.assertEqual(en[name], said)
        for name, said in (("tap", "Tippe auf «Mail»"), ("type", "Gib 5 Zeichen ein"), ("set", "Schalte «Wi-Fi» aus"), ("home", "Geh zum Home-Bildschirm")):
            self.assertEqual(de[name], said)

    def test_steps_that_share_a_name(self):
        s = self.session(("key keyboard", None, None), ("key enter", None, None), ("read", None, None), ("read all", None, None),
                         ("close", None, None))
        self.assertEqual([report._say(step, "de") for step in s.steps], ["Blende die Bildschirmtastatur ein oder aus", "Drücke «enter»", "Lies den Bildschirm",
                                                                         "Lies die ganze Seite", "Schliesse die App, die vorne ist"])

    def test_a_step_from_a_later_version(self):
        self.assertEqual(report._say({"name": "shake", "step": "shake hard"}, "en"), "«shake hard»")

    def test_typed_text_only_if_the_journal_has_it(self):
        s = self.session(("type hello", None, None), settings={"typed": True})
        self.assertEqual([report._say(s.steps[0], "en", clear=clear) for clear in (True, False)], ["Type «hello»", "Type 5 characters"])


class Overview(Recorded):
    def test_tokens_and_delays(self):
        s = self.session(*[("tap Send", None, None, {"ms": ms, "tokens": 10, "delays": {"touch": ms / 10}}) for ms in (100, 300, 1200)],
                         ("look", None, None, {"ms": 7, "tokens": 702}),
                         ("tap Gone", None, None, {"error": PhoneError("NOT_FOUND", "Gone"), "tokens": 5}), title="Shop 1.3")
        lines = report.overview(s).splitlines()
        self.assertRegex(lines[0], r"^\S+ «Shop 1\.3»: 5 steps in [\d.]+ s, 1 failed, about 737 tokens \(estimated\)$")
        self.assertEqual(lines[1], "Median: finger touched after 30 ms")
        self.assertEqual([line.split() for line in lines[3:6]], [
            ["step", "count", "failed", "median", "tokens"], ["tap", "4", "1", "200", "ms", "35"], ["look", "1", "0", "7", "ms", "702"]])
        self.assertEqual(lines[6:], ["Slowest: 3 tap Send (1.2 s), 2 tap Send (300 ms), 1 tap Send (100 ms)",
                                     "Most tokens: 4 look (702), 1 tap Send (10), 2 tap Send (10)"])

    def test_without_any_delays(self):
        self.assertNotIn("Median:", report.overview(self.session(("home", None, None))))


class TwoRuns(Recorded):
    def test_the_same_twice(self):
        steps = ("open Settings", None, HOME), ("tap Wi-Fi", HOME, WIFI), ("look", WIFI, WIFI)
        runs = report.compare_runs(self.session(*steps), self.session(*steps))
        self.assertEqual(([p.steps for p in runs.pairs], [p.say() for p in runs.pairs]), ([(n, n) for n in range(3)], [[]] * 3))
        self.assertRegex(runs.text, r"^\S+ against \S+: No difference\.$")

    def test_what_is_different(self):
        other = page(but(Wi_Fi="Off"))
        before = self.session(
            ("open Shop", None, HOME, {"ms": 500}), ("tap Cart", HOME, HOME, {"ms": 400}), ("look", HOME, HOME), ("tap Old", None, None),
            ("tap Pay", HOME, HOME, {"ms": 300}), ("back", None, None, {"error": PhoneError("NO_EFFECT")}), title="Shop 1.2")
        after = self.session(
            ("open Shop", None, HOME, {"ms": 700}), ("tap Cart", HOME, other, {"ms": 900}), ("look", other, other), ("tap New", None, None),
            ("tap Pay", HOME, None, {"ms": 6000, "error": PhoneError("NOT_FOUND", "Pay")}), ("back", None, None), title="Shop 1.3")
        runs = report.compare_runs(before, after)
        self.assertEqual([(p.steps, p.say()) for p in runs.pairs], [
            ((0, 0), []),
            ((1, 1), ["Slower: 400 ms → 900 ms", "Wi-Fi: «Home» is now «Off»."]),
            ((2, 2), ["Wi-Fi: «Home» is now «Off»."]),
            ((3, None), ["Only in the earlier run"]),
            ((None, 3), ["Only in the later run"]),
            ((4, 4), ["Fails now: NOT_FOUND Pay"]),
            ((5, 5), ["Works again, before: NO_EFFECT"])])
        self.assertEqual(runs.text.splitlines(), [
            f"{before.name} «Shop 1.2» against {after.name} «Shop 1.3»: slower: 1, missing: 1, added: 1, new errors: 1, fixed: 1, looks different: 2",
            "2 tap Cart: Slower: 400 ms → 900 ms", "2 tap Cart: Wi-Fi: «Home» is now «Off».", "3 look: The same differences as in step 2.",
            "4 tap Old: Only in the earlier run", "4 tap New: Only in the later run", "5 tap Pay: Fails now: NOT_FOUND Pay",
            "6 back: Works again, before: NO_EFFECT"])
        self.assertEqual(runs.summary("de")[:2], ["langsamer: 1", "fehlend: 1"])

    def test_the_same_step_with_another_value_at_another_place(self):
        """An AI taps numbers from look, and the element behind one of them says «Wi-Fi: Home» the first time and «Wi-Fi: Off» the second."""
        def run(network, price, x):
            return self.session(("tap 4", None, None, {"target": Element("button", 250, 240, text=f"Wi-Fi: {network}")}),
                                ("tap 7", None, None, {"target": Element("icon", x, 81)}), ("drag 7 to 1 2", None, None), (f'tap "Pay {price}"', None, None))
        runs = report.compare_runs(run("Home", "6.20", 440), run("Off", "10.40", 441))
        self.assertEqual([p.steps for p in runs.pairs], [(n, n) for n in range(4)])


class Page(Recorded):
    def parts(self, path):
        text = path.read_text("utf-8")
        return text, re.findall(r"<script[^>]*>(.*?)</script>", text, re.S), re.findall(r"<style>(.*?)</style>", text, re.S)

    def test_one_file_that_needs_nothing_else(self):
        s = self.session(("open Settings", None, HOME), ("tap Wi-Fi", HOME, WIFI), ("set Wi-Fi off", WIFI, OFF))
        path = report.replay(s)
        self.assertEqual(path, s.folder / "replay.html")
        text, [data, script], [style] = self.parts(path)
        for tag, part in (("style", style), ("script", script)):
            self.assertIn(f"{tag}-src 'sha256-{base64.b64encode(hashlib.sha256(part.encode()).digest()).decode()}'", text)
        self.assertIn("default-src 'none'", text)
        self.assertEqual(set(re.findall(r"https?://[^\s\"')]+", text)), {"http://www.w3.org/2000/svg"})  # a name, nothing is loaded from there
        self.assertNotRegex(text, r"innerHTML|insertAdjacentHTML|document\.write|eval\(|@import|<link|<iframe")
        [run] = json.loads(data)["runs"]
        pictures = [Image.open(io.BytesIO(base64.b64decode(v["picture"].removeprefix("data:image/webp;base64,")))) for v in run["screens"].values()]
        self.assertEqual([p.size for p in pictures], [(500, 1082)] * 3)

    def test_a_text_from_the_iphone_stays_a_text(self):
        s = self.session((f"tap {quote(EVIL)}", None, None, {"who": EVIL, "text": EVIL, "error": PhoneError("NOT_FOUND", EVIL)}), title=EVIL,
                         about={"model": EVIL})
        text, scripts, _ = self.parts(report.replay(s))
        self.assertEqual((len(scripts), text.count("<script"), text.count("</script"), text.count("<img")), (2, 2, 2, 0))
        self.assertIn('document.title="broken"', json.loads(scripts[0])["runs"][0]["steps"][0]["answer"])

    def test_the_name_of_the_iphone_stays_out(self):
        s = self.session(("home", None, None), about={"name": "iPhone of Somebody", "serial": "X1", "model": "iPhone14,8", "ios": 26.1})
        text, [data, _], _ = self.parts(report.replay(s))
        self.assertEqual(json.loads(data)["runs"][0]["device"], ["iPhone14,8", "iOS 26.1"])
        self.assertNotIn("Somebody", text)

    def test_a_picture_that_is_gone_leaves_the_rest(self):
        s = self.session(("tap Wi-Fi", HOME, WIFI), ("set Wi-Fi off", WIFI, OFF))
        (s.folder / "0002.webp").unlink()
        [run] = json.loads(self.parts(report.replay(s))[1][0])["runs"]
        self.assertEqual({k: bool(v["picture"]) for k, v in run["screens"].items()}, {"1": True, "2": False, "3": True})

    def test_a_page_that_cannot_be_written(self):
        s = self.session(("home", None, None))
        (s.folder / "replay.html").mkdir()
        with self.assertRaises(PhoneError) as e:
            report.replay(s)
        self.assertEqual(e.exception.code, "NOT_WRITTEN")


EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


@unittest.skipUnless(EDGE.exists(), "needs Edge")
class Browser(Recorded):
    """The page in a real browser: without a window, without network, with a profile of its own."""

    TOOLS = """
        const $ = id => document.getElementById(id), all = q => [...document.querySelectorAll(q)], text = q => all(q).map(e => e.textContent);
        const key = k => dispatchEvent(new KeyboardEvent("keydown", { key: k, cancelable: true }));
        const now = () => [text("#detail p")[0], text("#detail h2")[0], +$("at").value, all("[aria-current]").length, all("#bars .now").length];
        const out = {};
        """

    def run_in(self, path, script):
        """What the script returns at the end of the page. The rules of the page stay in force, only this one script is allowed too."""
        script = f"(async () => {{{self.TOOLS}{script}\nreturn out;}})().catch(String).then(v => console.log('RESULT' + JSON.stringify(v)));"
        allowed = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        text = path.read_text("utf-8").replace("script-src ", f"script-src 'sha256-{allowed}' ").replace("</html>", f"<script>{script}</script></html>")
        copy = path.with_stem(path.stem + " copy")
        copy.write_text(text, "utf-8", newline="\n")
        profile = tempfile.mkdtemp()
        # --dump-dom gives the page 60 s of its own time, which passes faster than ours. The page itself would arrive too late, when Edge has ended.
        p = subprocess.Popen(
            [EDGE, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}", "--host-resolver-rules=MAP * ~NOTFOUND",
             "--accept-lang=en-US", "--virtual-time-budget=60000", "--dump-dom", "--enable-logging=stderr", copy.as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

        def end():
            subprocess.run([r"C:\Windows\System32\taskkill.exe", "/PID", str(p.pid), "/T", "/F"], capture_output=True)

        def tidy():
            p.stderr.close()
            with contextlib.suppress(subprocess.TimeoutExpired):  # on an overloaded PC, an ended Edge needs minutes to disappear
                p.wait(60)
            shutil.rmtree(profile, ignore_errors=True)

        watch = threading.Timer(60, end)
        watch.start()
        found = next((m[1] for line in p.stderr if (m := re.search(r'"RESULT(.*)", source: ', line.decode("utf-8")))), None)
        watch.cancel()
        end()
        threading.Thread(target=tidy).start()  # until the last part of Edge is gone takes 2 s and more; no test waits for that
        if not found:
            self.skipTest("Edge did not answer within 60 s")
        return json.loads(found)

    def test_everything_a_person_can_do(self):
        delays = {"touch": 64, "change": 180, "still": 380}
        steps = [
            ("open Settings", None, HOME, {"ms": 900, "tokens": 20}),
            ("tap Wi-Fi", HOME, WIFI, {"ms": 400, "tokens": 30, "target": NAME, "delays": delays}),
            ("drag 100 200 to 300 400", WIFI, OFF, {"ms": 1300, "tokens": 40})]
        before = self.session(*steps, title="1.2")
        bad = f"tap {quote(EVIL)}", HOME, OFF, {"error": PhoneError("NOT_FOUND", EVIL), "tokens": 700}
        steps[1] = "tap Wi-Fi", HOME, page([("Wi-Fi", True), ("My network", "")], title="Wi-Fi"), {"ms": 800, "tokens": 30, "target": NAME, "delays": delays}
        after = self.session(*steps, bad, title=EVIL)
        one = self.run_in(report.replay(after), """
            out.start = [...now(), text("#steps li").length, document.scripts.length, document.images.length];
            out.title = text("h1")[0];
            key("ArrowRight"); out.right = [...now(), all("circle").map(c => c.getAttribute("cx"))]; out.detail = text("#detail")[0];
            key("ArrowRight"); out.result = now()[0];
            key("ArrowRight"); out.drag = [now()[0], all("line").length, all("circle").map(c => c.getAttribute("cy"))];
            key("End"); out.end = now(); out.bad = text("#detail .bad")[0];
            key("ArrowRight"); out.beyond = now();
            key("Home"); out.home = now();
            all("#steps button")[2].focus(); all("#steps button")[2].click(); out.click = now();
            key("ArrowUp"); out.focus = all("#steps button").indexOf(document.activeElement);
            $("tokens").click(); out.tokens = [text("#sum")[0], all("#bars i").map(b => b.style.height)[3], all("#bars .bad").length];
            $("at").value = 2; $("at").dispatchEvent(new Event("input")); out.slider = now();
            key("Home"); key(" "); out.playing = $("play").getAttribute("aria-label");
            await new Promise(done => setTimeout(done, 20000)); out.played = [...now(), $("play").getAttribute("aria-label")];
            out.pictures = all("#phones image").map(i => i.getAttribute("href").slice(0, 16));""")
        two = self.run_in(report.replay(after, before), """
            out.about = text("#about")[0]; out.captions = text("figcaption").map(t => t.slice(0, 11));
            $("at").value = 1; $("at").dispatchEvent(new Event("input")); out.step = [...now(), all(".box").length]; out.detail = text("#detail")[0];
            key("ArrowLeft"); out.finger = [...now(), all(".box").length, all(".finger").length];
            key("End"); out.end = [now()[1].slice(0, 6), text("#detail .bad")[0].slice(0, 10)];
            await new Promise(done => setTimeout(done, 1000)); out.pictures = all("#phones svg").map(e => e.querySelectorAll("image").length);""")
        self.assertEqual(one["start"], ["Step 1 of 4", "Open «Settings»", 0, 1, 1, 4, 3, 0])
        self.assertIn("<img src=x onerror=alert(1)>", one["title"])
        self.assertEqual(one["right"], ["Step 2 of 4", "Tap «Wi-Fi»", 1, 1, 1, ["70"]])
        for part in ("Finger touched after64 ms", "First change after180 ms", "Still after380 ms", "Tokens (estimated)30", "tap Wi-Fi"):
            self.assertIn(part, one["detail"])
        self.assertEqual((one["result"], one["drag"]), ("Step 2 of 4, afterwards", ["Step 3 of 4", 1, ["400"]]))
        self.assertEqual((one["end"][0], one["end"][2], one["beyond"], one["home"]), ("Step 4 of 4, afterwards", 3, one["end"], one["start"][:5]))
        self.assertTrue(one["bad"].startswith("NOT_FOUND </script>"), one["bad"])
        self.assertEqual((one["click"][0], one["focus"], one["slider"][0]), ("Step 3 of 4", 1, "Step 3 of 4"))
        self.assertEqual(one["tokens"], ["about 790, most 700", "80%", 1])
        self.assertEqual((one["playing"], one["played"][0], one["played"][-1]), ("Pause", "Step 4 of 4, afterwards", "Play"))
        self.assertEqual(one["pictures"], ["data:image/webp;"])  # those of the steps before are gone
        self.assertIn("4 steps · 1 failed · slower: 1 · added: 1 · looks different: 1", two["about"])
        self.assertEqual(two["captions"], ["Before: 1.2", "Now: </scri"])
        self.assertEqual(two["step"], ["Step 2 of 4, afterwards", "Tap «Wi-Fi»", 1, 1, 1, 1])
        self.assertIn("Slower: 400 ms → 800 msGone: «Other».Duration400 ms → 800 msFinger touched after64 ms", two["detail"])
        self.assertEqual(two["finger"], ["Step 2 of 4", "Tap «Wi-Fi»", 1, 1, 1, 0, 2])
        self.assertEqual((two["end"], two["pictures"]), (["Tap «<", "NOT_FOUND "], [0, 1]))  # the earlier run has no such step


class Bug(Recorded):
    ABOUT = {"model": "iPhone 14 Plus", "ios": "26.1", "points": (428, 926), "pixels": [1284, 2778], "app": "Shop 1.3", "name": "iPhone of Somebody"}

    def failing(self, **more):
        return self.session(
            ("open Mail", None, HOME),
            ("open Settings", None, HOME, {"ms": 900}),
            ("look", HOME, HOME, {"text": "a long private list"}),
            ("tap 2", HOME, WIFI, {"target": NAME, "ms": 400}),
            ("tap Nonsense", WIFI, WIFI, {"error": PhoneError("NOT_FOUND", "Nonsense")}),
            ("type my secret words", WIFI, WIFI),
            ("tap 419 170", WIFI, OFF, {"ms": 300}),
            ("tap Join", OFF, LOST, {"error": PhoneError("NO_EFFECT", "Join"), "ms": 2000}), about=self.ABOUT, **more)

    def test_everything_a_developer_needs(self):
        s = self.failing()
        r = report.bug(session=s)
        self.assertEqual((r.title, r.files), ("Cannot Connect to Server", ("screen.png",)))
        self.assertEqual((r.folder / "report.md").read_text("utf-8"), r.text)
        with Image.open(r.folder / "screen.png") as picture:
            self.assertEqual(picture.size, (500, 1082))
        self.assertTrue(r.text.startswith("**Title:** `Cannot Connect to Server`\n\n> **Before you publish this:** look at the pictures and read the texts."))
        self.assertRegex(r.text, r"> - `screen.png`: the screen at \d\d:\d\d:\d\d\n> - texts that were read from the screen")
        for part in (
            "Step 5 failed: Tap `Join`. `NO_EFFECT` `Join`",
            "The screen said:\n\n```text\nCannot Connect to Server\nCheck your internet connection\nand try again.\n```",
            "## Steps to reproduce\n\n1. Open `Settings`\n2. Tap `Wi-Fi`\n3. Type 15 characters\n4. Tap 419,170\n5. Tap `Join`\n",
            '```text\nopen Settings\ntap "Wi-Fi"\ntype (15 characters)\ntap 419 170\ntap Join\n```',
            "| iPhone | `iPhone 14 Plus` |", "| iOS | `26.1` |", "| App | `Shop 1.3` |", "| Screen | `428 × 926 points, 1284 × 2778 pixels` |",
            "| Picture | `500 × 1082` |", f"| MirrorHand | `{__version__}` |", "| `Claude` | `tap Join` | `NO_EFFECT Join` | `2.0 s` |",
        ):
            self.assertIn(part, r.text)
        for private in ("secret", "private list", "Somebody"):
            self.assertNotIn(private, r.text)

    def test_in_german(self):
        text = report.bug(session=self.failing(), language="de").text
        for part in ("**Titel:** `Cannot Connect to Server`", "Bevor du das veröffentlichst", "\n\n1. Öffne `Settings`\n2. Tippe auf `Wi-Fi`\n"):
            self.assertIn(part, text)
        self.assertNotIn("ß", text)

    def test_the_current_screen_and_what_was_typed(self):
        """The screen comes straight from the iPhone. The message on it repeats what was typed, which only the journal knows."""
        def shown(x):
            texts = Element("text", 250, 500, 200, 20, "No account found"), Element("text", 250 + x, 524, 200, 18, "Invalid address me@example.org")
            return Screen(texts, 1082, HOME.picture, time=1e9)

        for settings in ({}, {"typed": True}):
            with self.subTest(settings):
                s = self.session(("open Shop", None, HOME), ("type me@example.org", HOME, shown(0)), settings=settings)
                r = report.bug("Login", shown(2), s)
                self.assertEqual(r.title, "Login")
                self.assertIn("```text\nNo account found\nInvalid address (14 characters)\n```", r.text)
                self.assertNotIn("example.org", r.text)
                self.assertIn(time.strftime("the screen at %H:%M:%S", time.localtime(1e9)), r.text)

    def test_titles(self):
        """What is known, in this order: the message on the screen, the step that failed, the page."""
        s = self.session(("open Shop", None, HOME), ("tap Cart", HOME, HOME, {"error": PhoneError("NO_EFFECT", "Cart")}))
        self.assertEqual(report.bug(session=s).title, "Fails: Tap «Cart»")
        self.assertEqual(report.bug(screen=HOME, session=self.session(("open Shop", None, HOME))).title, "Problem on the page Settings")
        behind = Screen((Element("text", 250, 470, 90, 20, "Oh no"), Element("text", 250, 500, 200, 20, "Something went wrong")), 1082)
        self.assertEqual(report.bug(screen=behind, session=s).title, "Something went wrong")

    def test_only_a_screen(self):
        """The journal is switched off, or the person uses the iPhone by hand."""
        with self.assertRaises(PhoneError) as e:
            report.bug()
        self.assertEqual(e.exception.code, "NO_SESSION")
        r = report.bug(screen=page(ROWS))
        self.assertEqual((r.title, r.files), ("Problem on the page Settings", ("screen.png",)))
        self.assertIn("## What happened\n\n(please describe)", r.text)
        self.assertNotIn("Steps to reproduce", r.text)
        self.assertEqual(report.bug(screen=Screen((), 1082)).title, "Problem on the iPhone")

    def test_an_old_session_has_nothing_to_do_with_the_screen(self):
        self.failing()
        with mock.patch.object(journal, "PAUSE", -1):
            self.assertNotIn("Join", report.bug(screen=page(ROWS)).text)
            self.assertIn("Join", report.bug().text)

    def test_a_film_of_the_steps(self):
        r = report.bug(session=self.failing(), video=True)
        self.assertEqual(r.files, ("screen.png", "steps.gif"))
        self.assertRegex(r.text, r"> - `steps\.gif`: 6 pictures of the steps from \d\d:\d\d:\d\d to \d\d:\d\d:\d\d\n")
        with Image.open(r.folder / "steps.gif") as film:
            self.assertEqual((film.n_frames, film.size), (6, (360, 779)))
            film.seek(1)
            red, green, blue = film.convert("RGB").getpixel((50, 165))  # the finger on Wi-Fi
            self.assertGreater(blue - red, 40)
        self.assertLess((r.folder / "steps.gif").stat().st_size, 2_000_000)
        s = journal.read()
        (s.folder / "0002.webp").unlink()
        self.assertIn("4 pictures of the steps", report.bug(session=s, video=True).text)
        self.assertEqual(report.bug(session=self.session(("home", None, None)), video=True).files, ())

    def test_nothing_from_the_screen_becomes_markdown(self):
        evil = Screen((Element("text", 250, 500, 400, 20, "Error @someone <img src=x> ``` [a](http://b) | # \u202eabc"),), 1082)
        s = self.session((f"tap {quote(EVIL)}", None, evil, {"error": PhoneError("NOT_FOUND", EVIL), "who": "a|b"}), about={"model": EVIL})
        r = report.bug(screen=evil, session=s)
        self.assertNotRegex(r.text, "[\u202e\u2028]")
        plain = re.sub(r"(?ms)^(`{3,})text\n.*?^\1$", "", r.text)
        plain = re.sub(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", "", plain)
        self.assertNotRegex(plain, r"@|<img|<script|http|\[a\]")
        self.assertEqual([line.count("|") for line in r.text.splitlines() if line.startswith("| `")], [6])

    def test_two_reports_in_the_same_second(self):
        self.failing()
        with mock.patch.object(journal.time, "strftime", return_value="2026-01-02_03-04-05"):
            folders = {report.bug().folder.name for _ in range(2)}
        self.assertEqual(folders, {"2026-01-02_03-04-05", "2026-01-02_03-04-05-2"})

    def test_a_report_that_cannot_be_written(self):
        self.failing()
        (self.home / "reports").write_text("a file is in the way")
        with self.assertRaises(PhoneError) as e:
            report.bug()
        self.assertEqual(e.exception.code, "NOT_WRITTEN")

    def test_the_way_to_the_problem(self):
        def way(*specs):
            s = self.session(*((spec.lstrip("!"), None, None, {"error": PhoneError("X")} if spec[0] == "!" else {}) for spec in specs))
            return [x["step"] for x in report._path(s.steps)]

        self.assertEqual(way("tap A", "tap B"), ["tap A", "tap B"])
        self.assertEqual(way("open A", "open B", "tap C", "home", "home"), ["open B", "tap C"])
        self.assertEqual(way("home", "!open A", "tap B", "!tap C"), ["home", "tap B", "tap C"])
        self.assertEqual(way("home"), ["home"])
        self.assertEqual(way("look"), [])
        self.assertEqual(len(way("open A", *["tap B"] * 35)), 30)

    def test_a_message_whose_lines_are_one_text(self):
        """The recognition of elements joins the lines of a paragraph. Its height is no reason to reach for the button below."""
        lines = [("Cannot Send", 470, 18), ("The server did not answer. Check the connection and try again in a few minutes.", 520, 66), ("OK", 604, 16)]
        r = report.bug(screen=Screen(tuple(Element("text", 250, y, 300, h, text) for text, y, h in lines), 1082))
        self.assertIn(f"{lines[0][0]}\n{lines[1][0]}\n```", r.text)
        self.assertEqual(r.title, "Cannot Send")

    def test_error_messages_in_several_languages(self):
        for text in ("Cannot Connect to Server", "Can’t open this page", "HTTP 503", "Etwas ist schiefgelaufen", "Netzwerkfehler", "Keine Verbindung",
                     "Die Seite konnte nicht geladen werden", "Une erreur est survenue", "Impossibile connettersi", "No se pudo cargar"):
            with self.subTest(text):
                self.assertEqual(report._message(Screen((Element("text", 250, 500, 200, 20, text),), 1082)), (text, [text]))
        for text in ("Terror in the night", "Mirror", "Settings", "5 new messages", "Fehlerfrei"):
            with self.subTest(text):
                self.assertIsNone(report._message(Screen((Element("text", 250, 500, 200, 20, text),), 1082)))


if __name__ == "__main__":
    unittest.main()
