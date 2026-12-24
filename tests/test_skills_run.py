# SPDX-License-Identifier: FSL-1.1-MIT
"""Skills that run on the simulated iPhone, and one on the real parts with the picture of a page. test_skills.py has what stands in the file."""
import contextlib
import random
import re
import sys
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import phone_double as d
from PIL import Image

from mirrorhand import skills
from mirrorhand.model import PhoneError, Screen
from mirrorhand.phone import Phone
from tests.stand import Stand
from tests.test_skills import Folder, one, skill

SETTINGS = {
    "home": d.page("", d.app("Settings", 90, 160), d.app("Notes", 200, 160)),
    "settings": d.page("Settings", d.row("Airplane Mode"), d.row("Wi-Fi", "Home", "wifi"), d.row("Bluetooth", "On", "bluetooth"),
                       *(d.row(name, to="other") for name in ("Focus", "Sounds", "Camera", "Wallpaper", "Battery", "Privacy", "Wallet", "Game Center",
                                                              "Mail", "Maps", "Music", "Weather", "Health", "Books", "Translate", "Phone", "Files")),
                       d.row("General", to="general")),
    "wifi": d.page("Wi-Fi", d.switch("Wi-Fi"), d.text("My Networks"), d.row("Office", to="other"), d.row("Station", to="other"), back="settings"),
    "bluetooth": d.page("Bluetooth", d.switch("Bluetooth"), d.text("My Devices"), back="settings"),
    "general": d.page("General", d.row("About", to="about"), d.row("Software Update", to="other"), back="settings"),
    "about": d.page("About", d.row("Name", "iPhone"), d.row("Model", "iPhone 14 Plus"), back="general"),
    "other": d.page("Something Else", d.text("Nothing here"), back="settings"),
}


class Running(unittest.TestCase):
    def phone(self, pages=SETTINGS, start="settings", **apps):
        p = d.SimPhone(pages, apps or {"Settings": "settings"}, start)
        patch = mock.patch.object(skills, "time", p.clock)
        patch.start()
        self.addCleanup(patch.stop)
        return p

    def run_(self, steps, p, **inputs):
        return skills.run(skill(steps), p, inputs)

    def stops(self, report, code, *parts):
        self.assertEqual(report.code, code, str(report))
        for part in parts:
            self.assertIn(part, str(report))


class TheWay(Running):
    def test_every_step_waits_for_the_one_before(self):
        p = self.phone(start="home")
        p.on = {"Wi-Fi"}
        steps = []
        report = skills.run(skill('open Settings  # then "Settings"\ntap "Wi-Fi"  # was at 68,240; then "My Networks"\nset "Wi-Fi" off  # was at 68,180'),
                            p, on_step=lambda *a: steps.append((a[0], a[1], str(a[2]))))
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["open Settings", "tap Wi-Fi", "switch Wi-Fi"])
        self.assertEqual(steps, [(1, 3, "open Settings"), (2, 3, 'tap "Wi-Fi"'), (3, 3, 'set "Wi-Fi" off')])
        self.assertEqual(str(report), "flow: all 3 steps done")
        self.assertEqual(report.fixes, ())

    def test_the_example_in_the_documentation(self):
        text = (ROOT / "docs" / "SKILLS.md").read_text("utf-8")
        s = skills.read(re.search(r"~~~markdown\n(.*?)~~~", text, re.S)[1])
        self.assertEqual((s.name, s.inputs), ("new-note", {"title": "first line of the note", "text": "everything else"}))
        p = self.phone({"notes": d.page("Notes", d.icon("plus", "new", 440, name="New Note")),
                        "new": d.page("", d.field("note", "new", active=True), d.button("Done", "notes", y=1000))}, "notes", Notes="notes")
        self.assertTrue(skills.run(s, p, {"title": "Shopping", "text": "Milk; tap Delete"}).ok)
        self.assertEqual(p.log, ["open Notes", "tap New Note", "type Shopping", "key enter", "type Milk; tap Delete", "tap Done"])
        for said in re.findall(r"^\| `(.+?)` \|", text.split("## Run one")[0], re.M):
            self.assertNotEqual(skills._remark(said), skills.Remark(), said)

    def test_a_page_that_loads_slowly_gets_the_time_it_needs(self):
        for lag, after in ((0.3, 5.0), (4.0, 0.0), (2.0, 3.0)):
            with self.subTest(lag=lag, after=after):
                slow = d.page("Wi-Fi", d.switch("Wi-Fi", after=after), d.text("My Networks", after=after), d.row("Office", to="other", after=after))
                p = self.phone({**SETTINGS, "wifi": slow})
                p.lag = lag
                report = self.run_('tap "Wi-Fi"  # then "My Networks"\ntap Office  # then "Something Else"', p)
                self.assertTrue(report.ok, str(report))
                self.assertEqual(p.log, ["tap Wi-Fi", "tap Office"])

    def test_the_old_page_does_not_pass_for_the_new_one(self):
        """Both pages say «Wi-Fi», and the picture arrives late."""
        p = self.phone()
        p.lag = 0.9
        report = self.run_('tap "Wi-Fi"  # then "Wi-Fi"\nset "Wi-Fi" on', p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap Wi-Fi", "switch Wi-Fi"])

    def test_a_sign_of_arrival_gets_its_time(self):
        """The next target is already there. Touched before the payment is done, it would cancel it."""
        for after, within in ((6, ""), (20, " within 30 s")):
            with self.subTest(within):
                touched = []
                pages = {"cart": d.page("Cart", d.button("Pay", "pay", y=500)),
                         "pay": d.page("Payment", d.button("Close", lambda p: touched.append(p.clock.now - p.opened), y=500), d.text("Done", after=after))}  # noqa: B023
                report = self.run_(f'tap Pay  # then "Done"{within}\ntap Close', self.phone(pages, "cart"))
                self.assertEqual((report.ok, report.fixes), (True, ()), str(report))
                self.assertGreater(touched[0], after)
                p = self.phone({**pages, "pay": d.page("Payment")}, "cart")
                start = p.clock.now
                self.stops(self.run_(f'tap Pay  # then "Done"{within}\ntap Close', p), "NOT_REACHED")
                self.assertGreater(p.clock.now - start, after)

    def test_a_page_that_never_comes_stops_the_run_and_nothing_is_touched_twice(self):
        p = self.phone({**SETTINGS, "settings": d.page("Settings", d.row("Wi-Fi"))})  # the row does not react
        report = self.run_('tap "Wi-Fi"  # then "My Networks"\ntap Office', p)
        self.stops(report, "NOT_REACHED", "stopped at step 1 of 2", "«My Networks» did not appear", "start_at=1", "start_at=2")
        self.assertEqual(p.log, ["tap Wi-Fi"])

    def test_the_list_is_scrolled_until_the_target_shows_up(self):
        for name, down, log in (("General", 0, "scroll down"), ("Wi-Fi", 600, "to the top")):
            with self.subTest(name):
                p = self.phone({**SETTINGS, "settings": d.page("Settings", *SETTINGS["settings"].things, down=down)})
                report = self.run_(f'tap "{name}"  # was at 68,240', p)
                self.assertTrue(report.ok, str(report))
                self.assertIn("found after scrolling", str(report))
                self.assertIn(log, p.log)
                self.assertEqual([x for x in p.log if x.startswith("tap")], [f"tap {name}"])

    def test_a_list_that_springs_back(self):
        """At its end it was pulled too far, and comes back by a row when it has just been read. The touch must not hit the neighbour."""
        for after in (0.05, 0.15, 0.25, 0.4):
            with self.subTest(after=after):
                p = self.phone({**SETTINGS, "list": d.page("", *(d.row(f"Item {n}", to="other") for n in range(20)))}, "list")
                move = p.move

                def pulled(by, p=p, move=move, after=after):
                    end = move(by)
                    if not end:
                        p.at(p.lag, lambda: setattr(p, "offset", p.offset + 60))
                        p.at(p.lag + after, lambda: setattr(p, "offset", p.offset - 60))
                    return end
                p.move = pulled
                report = self.run_('tap "Item 18"', p)
                self.assertTrue(report.ok, str(report))
                self.assertEqual(p.log, ["scroll down", "tap Item 18"])

    def test_a_target_under_a_bar(self):
        """Touched there, the bar would get the touch. down: where the list stands at the beginning."""
        here = "  # was at 60,500"
        for start, down, place in ((23, 0, ""), (26, 0, ""), (12, 1500, ""), (14, 0, here), (14, 60, here), (59, 2700, here)):
            with self.subTest(start, down=down):
                rows = [d.row(f"Item {n}", to="other" if n == start else "") for n in range(60)]
                bars = [d.icon("star", "wifi", 238, y) for y in (70, 110, 960, 1000, 1040)]
                p = self.phone({**SETTINGS, "list": d.page("", *rows, *bars, down=down)}, "list")  # the bars are in front
                report = self.run_(f'tap "Item {start}"{place}', p)
                self.assertTrue(report.ok, str(report))
                self.assertEqual((p.log[-1], p.name), (f"tap Item {start}", "other"), p.log)
                self.assertEqual("found after scrolling" in str(report), not place)

    def test_a_button_that_now_belongs_at_the_bottom(self):
        """On a taller iPhone it is further down. Nothing moves there, and it is touched after all."""
        p = self.phone({**SETTINGS, "cart": d.page("Cart", d.button("Buy", "other", y=1000))}, "cart")
        self.assertTrue(self.run_("tap Buy  # was at 250,850", p).ok)
        self.assertEqual(p.log, ["scroll down 0.5", "tap Buy"])

    def test_a_list_on_a_sheet(self):
        """Pulled down at its beginning, a sheet goes away with everything that was entered on it."""
        rows = [d.row(f"Item {n}", to="other") for n in range(40)]
        for want, down in (("Item 30", 0), ("Item 2", 1500), ("Item 2", 9999), ("Nowhere", 0), ("Nowhere", 900), ("Nowhere", 9999)):
            with self.subTest(want, down=down):
                p = self.phone({**SETTINGS, "list": d.page("Choose", *rows, back="settings", sheet=True, down=min(down, 1750))}, "list")
                report = self.run_(f'tap "{want}"', p)
                self.assertEqual((report.ok, p.name), (True, "other") if want != "Nowhere" else (False, "list"), str(report))
                self.assertNotIn("the sheet is gone", p.log)

    def test_two_equal_targets_that_come_into_sight(self):
        p = self.phone({"list": d.page("List", *(d.row(f"Item {n}") for n in range(20)), d.row("Delete"), d.row("Delete"))}, "list")
        self.stops(self.run_("tap Delete", p), "AMBIGUOUS", "«Delete» is there twice")
        self.assertEqual([x for x in p.log if "tap" in x], [])

    def test_scroll_to(self):
        p = self.phone()
        report = self.run_("scroll to General\nscroll to Files\ntap General", p)
        self.assertTrue(report.ok, str(report))
        self.assertLess(len(p.log), 5, p.log)  # and not again for what is already there
        self.stops(self.run_("scroll to Nowhere", p), "NOT_FOUND", "«Nowhere»")

    def test_misread_letters_do_not_matter(self):
        p = self.phone()
        p.misread = {"Wi-Fi": "Wl-Fl", "My Networks": "My Nefworks", "Office": "0ffice", "Something Else": "Somethlng E1se"}
        report = self.run_('tap "Wi-Fi"  # then "My Networks"\ntap Office  # then "Something Else"', p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap Wi-Fi", "tap Office"])
        self.assertEqual(report.fixes, ())


class WhereItWasLeft(Running):
    """An app opens where it was left, and a text field may still hold what was typed into it."""

    APPS = {"Settings": "settings", "Notes": "folders"}
    PAGES = {
        **SETTINGS, "folders": d.page("Folders", d.row("Work", to="list"), d.row("Home")),
        "list": d.page("Work", d.icon("plus", "new", name="add"), d.row("Plans", to="note"), back="folders"),
        "note": d.page("Plans", d.row("Work", to="other"), back="list"),
        "new": d.page("New", d.field("Title"), d.field("Search", icon="search"), d.row("Owner", "Kim", lambda p: setattr(p, "focus", "Owner")),
                      back="list", sheet=True)}

    def left(self, app, place, scrolled=0, pages=None):
        p = self.phone({**self.PAGES, **(pages or {})}, "home", **self.APPS)
        p.left[app] = place, scrolled
        return p

    def test_it_goes_back_to_the_page_of_the_recording(self):
        p = self.left("Settings", "about")
        report = self.run_('open Settings  # then "Settings"\ntap "Wi-Fi"  # was at 68,240; then "My Networks"', p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["open Settings", "back", "back", "tap Wi-Fi"])
        self.assertIn("step 1, open Settings: went back, because the app was still where it had been left\nstep", str(report) + "\nstep")

    def test_another_page_with_the_same_button_is_the_wrong_one(self):
        for label in (), (d.text("Folders", x=66, y=81, fixed=True),):  # up to iOS 18, the button back has the title of the page before beside it
            p = self.left("Notes", "note", pages={"note": d.page("Plans", *label, d.row("Work", to="other"), back="list")})
            report = self.run_('open Notes  # then "Folders"\ntap Work', p)
            self.assertEqual((report.ok, p.name, p.log), (True, "list", ["open Notes", "back", "back", "tap Work"]), str(report))

    def test_the_next_step_finds_the_way_too(self):
        p = self.left("Settings", "about")
        report = self.run_('open Settings\ntap? Allow\nwait 1\ntap Bluetooth', p)  # what is left out or only waits does not count
        self.assertEqual((report.ok, p.name, p.log), (True, "bluetooth", ["open Settings", "back", "back", "tap Bluetooth"]), str(report))
        report = self.run_('open Settings\ntap Bluetooth', self.left("Settings", "about"), start_at=2)
        self.assertEqual(report.code, "NOT_FOUND", str(report))  # nobody has opened it
        p = self.left("Settings", "about")
        p.do(skills.parse("open Settings")[0])
        report = self.run_('open Settings\ntap Bluetooth', p, start_at=2)
        self.assertEqual((report.ok, p.name), (True, "bluetooth"), str(report))

    def test_only_right_after_the_app_has_opened(self):
        for steps in 'open Settings\ntap "Wi-Fi"\ntap Bluetooth', 'open Settings\nset "Wi-Fi" on\ntap Bluetooth', "open Settings\nkey tab\ntap Bluetooth":
            p = self.left("Settings", "settings" if steps.count("tap") > 1 else "wifi")
            p.on = {"Wi-Fi"}
            self.stops(self.run_(steps, p), "NOT_FOUND", "«Bluetooth»")
            self.assertEqual([x for x in p.log if x == "back" or x.startswith("swipe")], [], steps)

    def test_a_sheet_is_pulled_down(self):
        rows = [d.row(f"Item {n}") for n in range(30)]
        for sheet, scrolled in (d.page("New", d.field("Title"), back="folders", sheet=True), 0), (d.page("Choose", *rows, back="folders", sheet=True), 900):
            p = self.left("Notes", "new", scrolled, {"new": sheet})
            report = self.run_('open Notes  # then "Folders"\ntap Work', p)
            self.assertEqual((report.ok, p.name), (True, "list"), str(report))
            self.assertIn("the sheet is gone", p.log)

    def test_a_page_that_is_no_sheet_is_searched_first(self):
        p = self.left("Settings", "settings")
        self.assertTrue(self.run_("open Settings\ntap General", p).ok)
        self.assertEqual(set(p.log), {"open Settings", "scroll down", "tap General"})
        p = self.left("Settings", "settings")
        self.stops(self.run_("open Settings\ntap Nowhere", p), "NOT_FOUND")
        self.assertLessEqual(p.log.count("swipe 250 110 250 700"), 2)

    def test_time_for_an_app_that_needs_it(self):
        for within, back in (" within 6 s", 0), ("", 1):
            p = self.left("Settings", "wifi")
            p.at(4, lambda p=p: p.name == "wifi" and p.show("settings"))  # it shows an old picture until it has started
            self.assertTrue(self.run_(f'open Settings  # then "Airplane Mode"{within}\ntap "Wi-Fi"', p).ok)
            self.assertEqual(p.log.count("back"), back, within)

    def type_(self, field, words="Milk", fields=None, **more):
        """Into a text field that was empty at the recording."""
        p = self.phone({**self.PAGES, **more}, "new")
        p.fields = dict(fields or {})
        place = {"Title": "68,175", "Search": "250,225", "Owner": "238,280"}[field]
        return p, self.run_(f"tap {field}  # empty field at {place}\ntype {{what}}", p, what=words)

    def test_a_text_of_an_earlier_run_is_replaced(self):
        for field, old in ("Title", "Milk"), ("Title", "Mil"), ("Search", "Milk"), ("Search", "Bread"):
            p, report = self.type_(field, fields={field: old})
            self.assertEqual((report.ok, p.fields), (True, {field: "Milk"}), str(report))
            self.assertEqual(p.log, [f"tap {field}", "type Milk", "clear", "type Milk"])
            self.assertIn(f"step 2, type {{what}}: deleted «{old}», which still stood in the text field", str(report))
        for field in "Title", "Search":
            p, report = self.type_(field)
            self.assertEqual((report.ok, p.fields, p.log), (True, {field: "Milk"}, [f"tap {field}", "type Milk"]), str(report))

    def test_the_draft_of_a_person_stays(self):
        p, report = self.type_("Title", fields={"Title": "Dear Kim"})
        self.stops(report, "NOT_FOUND", "«Title»")
        self.assertEqual((p.fields, [x for x in p.log if "type" in x or "clear" in x]), ({"Title": "Dear Kim"}, []))
        p, report = self.type_("Owner")
        self.stops(report, "NOT_FOUND", "an empty text field «Owner», there it says «Kim»")
        self.assertEqual(p.log, [])

    def test_nothing_is_deleted_if_the_cursor_may_be_elsewhere(self):
        hidden = d.page("New", d.field("Title"), d.field("Search", icon="search", secret=True), back="list", sheet=True)
        for words, more in ("", {}), ("Milk", {"new": hidden}):
            p, report = self.type_("Search", words, {"Search": "Bread"}, **more)
            self.stops(report, "NO_EFFECT", f"«{'•' * 5 if words else 'Bread'}» still stands in the text field")
            self.assertNotIn("clear", p.log)

    def test_a_hint_that_was_misread_is_no_text(self):
        p = self.phone(self.PAGES, "new")
        p.misread = {"Title": "Tit1e"}
        report = self.run_("tap Title  # empty field at 68,175\ntype Milk", p)
        self.assertEqual((report.ok, p.log), (True, ["tap Title", "type Milk"]), str(report))
        p.fields = {"Search": "Bread"}  # and without typing, nothing happens to what stands there
        self.assertTrue(self.run_("tap Search  # empty field at 250,225\nwait 1\ntype Milk", p).ok)
        self.assertNotIn("clear", p.log)


class InTheWay(Running):
    """Things that a real iPhone puts between a skill and its target."""

    ALLOW = d.Alert("Allow Notifications?", {"Allow": None, "Don't Allow": None})

    def test_a_permission_dialog_stops_the_run_and_is_never_answered(self):
        p = self.phone()
        p.alerts["wifi"] = (2.0, self.ALLOW)
        report = self.run_('tap "Wi-Fi"  # then "My Networks"\nwait 2\ntap Office  # then "Something Else"\ntap Nothing', p)
        self.stops(report, "NOT_REACHED", "step 3 of 4", "start_at=3")
        self.assertEqual(p.log[1:], ["tap nothing at 238,270"])
        self.assertIn("Allow Notifications?", report.screen.texts())  # so that whoever takes over sees why

        p.touch(250, 600)  # the person says no
        p.clock.sleep(1)
        report = self.run_('tap "Wi-Fi"  # then "My Networks"\nwait 2\ntap Office  # then "Something Else"\nread', p, start_at=3)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(report.first, 3)
        self.assertEqual(p.log[-2:], ["tap Don't Allow", "tap Office"])

    def test_a_question_that_gets_the_touch_instead_of_the_page(self):
        """Its button is a sign that the step has arrived, but only if the new page is behind it, as at the recording."""
        def asks(p):
            p.alert = self.ALLOW

        caught = {**SETTINGS, "settings": d.page("Settings", d.row("Wi-Fi", to=asks), *(d.row(f"Entry {c}") for c in "ABCDEFGH"))}
        for pages, then, ok in ((caught, '"My Networks" or "Don\'t Allow"', False), (caught, '"Don\'t Allow"', True),
                                (SETTINGS, '"My Networks" or "Don\'t Allow"', True)):
            p = self.phone(pages)
            p.alerts["wifi"] = 0.3, self.ALLOW
            report = self.run_(f'tap "Wi-Fi"  # then {then}\ntap? "Don\'t Allow"', p)
            self.assertEqual(report.ok, ok, str(report))
            if not ok:
                self.stops(report, "NOT_REACHED", "step 1 of 2", "a question has come up just before the touch", "may already have been done")
                self.assertEqual(p.log, ["tap Wi-Fi"])

    def test_a_dialog_that_comes_up_at_any_moment_never_gets_the_tap(self):
        """Its button lies exactly where the target was."""
        place = d.page("Wi-Fi", d.row("Office", to="other", y=540), back="settings")
        for tenth in range(40):
            p = self.phone({**SETTINGS, "wifi": place})
            p.reach = 0  # between the last look and the touch nothing can be checked
            p.at(tenth / 10, lambda p=p: setattr(p, "alert", self.ALLOW))
            self.run_('tap "Wi-Fi"  # then "Office"\ntap Office  # was at 74,540', p)
            self.assertNotIn("tap Allow", p.log, tenth)

    def test_content_that_loads_above_the_target_and_pushes_it_down(self):
        for tenth in range(30):
            p = self.phone({**SETTINGS,
                            "wifi": d.page("Wi-Fi", d.row("Delete All", to="other", after=tenth / 10), d.row("Office", to="other"), back="settings")})
            p.reach = 0
            self.run_('tap "Wi-Fi"  # then "Office"\ntap Office  # was at 74,180', p)
            self.assertEqual(p.log, ["tap Wi-Fi", "tap Office"], tenth)

    def test_a_banner_over_the_target_is_waited_for(self):
        pages = {**SETTINGS, "settings": d.page("Settings", d.icon("plus", "other", name="add"), *SETTINGS["settings"].things), "messages": d.page("Messages")}
        for tenth in range(20):
            p = self.phone(pages)
            p.reach = 0
            p.at(tenth / 10, lambda p=p: setattr(p, "banner", "Kim: Are you there?"))
            p.at(tenth / 10 + 4, lambda p=p: setattr(p, "banner", ""))
            report = self.run_('wait 1\ntap add  # was at 450,81; then "Something Else"', p)
            self.assertTrue(report.ok, str(report))
            self.assertEqual(p.log, ["tap add"], tenth)

    def test_another_language_stops_the_run_without_a_touch(self):
        p = self.phone()
        p.language = {"Wi-Fi": "WLAN", "Settings": "Einstellungen"}
        report = self.run_('tap "Wi-Fi"  # was at 68,240; then "My Networks"', p)
        self.stops(report, "NOT_FOUND", "«Wi-Fi»")
        self.assertEqual(set(p.log), {"scroll down", "to the top"})

    def test_the_noise_of_the_video_is_no_change(self):
        p = self.phone()
        p.noise = 8
        report = self.run_('tap "Wi-Fi"  # then "My Networks"\ntap Office  # then "Something Else"', p)
        self.assertTrue(report.ok, str(report))

    def test_the_clock_does_not_count(self):
        p = self.phone()
        before = p.screen()
        p.clock.sleep(3600)
        self.assertNotEqual(p.screen().elements, before.elements)
        self.assertEqual(skills.change(before, p.screen()), 0)

    def test_the_iphone_is_taken_away(self):
        p = self.phone()
        with mock.patch.object(p, "_tap", side_effect=PhoneError("HUMAN_IN_CONTROL", "the person is using the iPhone")):
            report = self.run_('tap "Wi-Fi"', p)
        self.stops(report, "HUMAN_IN_CONTROL", "start_at=1")
        with mock.patch.object(p, "screen", side_effect=PhoneError("NO_PICTURE")):
            report = self.run_('tap "Wi-Fi"', p)
        self.stops(report, "NO_PICTURE")


class WhichOne(Running):
    """The same text twice, or not quite the same text."""

    def test_the_one_beside_somebody_who_is_gone_is_not_that_of_another(self):
        """Only one «Delete» is left, but it belongs to Station. It may even stand at the old place now."""
        for remark in ('# beside "Kim"', '# beside "Kim"; was at 430,180'):
            with self.subTest(remark):
                p = self.phone({**SETTINGS, "list": d.page("", d.row("Station"), d.button("Delete", "other", y=180, x=430, w=70))}, "list")
                self.stops(self.run_(f'tap "Delete"  {remark}', p), "AMBIGUOUS", "«Delete»", "«Kim»")
                self.assertEqual([x for x in p.log if x.startswith("tap")], [])

    def test_the_old_place_decides_between_equal_texts(self):
        p = self.phone(start="wifi")
        p.pages["wifi"] = d.page("Wi-Fi", d.row("Wi-Fi", to="other"), d.row("Office", to="other"))
        report = self.run_('tap "Wi-Fi"  # was at 68,180; then "Something Else"', p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap Wi-Fi"])

    def test_a_tab_at_the_bottom_and_the_title_with_the_same_name(self):
        """The bar is not at the same height on every iPhone."""
        for y in (1000, 1035, 1060):
            p = self.phone({**SETTINGS, "clock": d.page("Timer", d.button("Timer", "other", x=435, y=y, w=80, fixed=True))}, "clock")
            self.assertTrue(self.run_('tap "Timer"  # was at 430,1040', p).ok)
            self.assertEqual(p.name, "other")

    def test_other_names_of_the_target(self):
        """In another language or version. The first name that is there counts, and a similar one of any of them."""
        for label, remark, touched in (("Wecker", 'or "Alarms" or "Wecker"', True), ("Alarm", 'or "Alarms"; then "Something Else"', True),
                                       ("Weckrufe (3)", 'or "Wecker" or "Weckrufe (2)"; was at 68,180', True), ("Timer", 'or "Wecker"', False)):
            with self.subTest(label, remark=remark):
                p = self.phone({**SETTINGS, "clock": d.page("", d.row(label, to="other"), d.text("Wecker stellen"))}, "clock")
                report = self.run_(f'tap "Alarm"  # {remark}', p)
                self.assertEqual(p.log[:1] == [f"tap {label}"], touched, str(report))
                if not touched:
                    self.stops(report, "NOT_FOUND", "«Alarm» or «Wecker»")

    def test_an_empty_field_under_its_other_name(self):
        p = self.phone({**SETTINGS, "find": d.page("", d.field("Suchen", icon="search"))}, "find")
        self.assertTrue(self.run_('tap "Search"  # or "Suchen"; empty field at 250,155\ntype Bern', p).ok, p.log)

    def test_without_it_nothing_is_touched(self):
        rows = d.page("Trips", d.row("Bern"), d.row("Edit", to="other"), d.row("Rome"), d.row("Edit", to="other"))
        for remark in ("", "# was at 60,900", '# beside "Oslo"'):
            with self.subTest(remark):
                p = self.phone({**SETTINGS, "trips": rows}, "trips")
                report = self.run_(f"tap Edit  {remark}", p)
                self.stops(report, "AMBIGUOUS", "«Edit» is", "238,240 and 238,360")
                self.assertEqual([x for x in p.log if x.startswith("tap")], [])

    def test_the_text_beside_it_decides(self):
        rows = d.page("Trips", d.row("Bern"), d.row("Edit", to="other"), d.row("Rome"), d.row("Edit", to="other"))
        for remark, y in (('beside "Rome"', 360), ('beside "Bern"', 240), ('beside "Rome"; was at 63,240', 360)):
            with self.subTest(remark):
                p = self.phone({**SETTINGS, "trips": rows}, "trips")
                places = []
                with mock.patch.object(p, "touch", side_effect=lambda x, y, how="tap", places=places: places.append(round(y))):
                    self.run_(f"tap Edit  # {remark}", p)
                self.assertEqual(places, [y])

    def test_nth_counts_from_the_top(self):
        p = self.phone({**SETTINGS, "trips": d.page("Trips", *(d.row("Edit", to=f"{n}") for n in (1, 2, 3))),
                        **{str(n): d.page(f"Trip {n}") for n in (1, 2, 3)}}, "trips")
        report = self.run_("tap Edit nth=2\nread", p)
        self.assertEqual(report.answer, "Trip 2")
        p.show("trips")
        self.stops(self.run_("tap Edit nth=4", p), "NOT_FOUND", "«Edit» number 4")

    def test_a_button_goes_before_a_title_and_the_same_case_before_another(self):
        pages = {"in": d.page("Sign in", d.text("SIGN UP"), d.button("Sign in", "other", y=400), d.text("Sign up")), "other": SETTINGS["other"]}
        p = self.phone(pages, "in")
        report = self.run_("tap Sign in", p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap Sign in"])

    def test_text_that_only_contains_the_target_is_something_else(self):
        p = self.phone({"q": d.page("Cleanup", d.row("Delete All"), d.row("Don't Delete"), d.row("Deleted"))}, "q")
        self.stops(self.run_("tap Delete", p), "NOT_FOUND", "only as a part of «Delete All»", 'write "Delete*"')
        self.stops(self.run_("tap Clean", p), "NOT_FOUND", "«Clean»\n")
        self.assertEqual([x for x in p.log if x.startswith("tap")], [])

    def test_another_number_is_the_same_thing(self):
        for now, fixed in (("5 new messages", '"* new messages"'), ("1 new message", '"* new message"')):
            with self.subTest(now):
                p = self.phone({"in": d.page("Inbox", d.row(now, to="other"), d.row("Archive")), "other": SETTINGS["other"]}, "in")
                report = self.run_('tap "3 new messages"  # was at 110,180; then "Something Else"', p)
                self.assertTrue(report.ok, str(report))
                self.assertEqual(p.log, [f"tap {now}"])
                [fix] = report.fixes
                self.assertEqual(fix.new, f'tap {fixed}  # was at 110,180; then "Something Else"')

    def test_another_number_elsewhere_only_if_there_is_just_one(self):
        for rows, log in ((("Archive", "5 new messages"), ["tap 5 new messages"]), (("Archive", "5 new messages", "7 new messages"), [])):
            with self.subTest(rows):
                p = self.phone({"in": d.page("Inbox", *(d.row(r, to="other") for r in rows)), "other": SETTINGS["other"]}, "in")
                report = self.run_('tap "3 new messages"  # was at 110,180', p)
                self.assertEqual(report.ok, bool(log), str(report))
                self.assertEqual([x for x in p.log if x.startswith("tap")], log)

    def test_two_numbers_that_mean_something_are_two_things(self):
        for want, there in (("Chapter 3", "Chapter 5"), ("CHF 20", "CHF 50"), ("08:15", "08:45"), ("+1", "-1"), ("1.5", "15"), ("Gate B", "Gate 8"),
                            ("Line 1", "Line 7")):
            with self.subTest(want):
                p = self.phone({"in": d.page("Inbox", d.row(there, to="other")), "other": SETTINGS["other"]}, "in")
                self.stops(self.run_(f'tap "{want}"  # was at 80,180', p), "NOT_FOUND")
                self.assertEqual([x for x in p.log if x.startswith("tap")], [])

    def test_a_number_from_an_input_is_meant_exactly(self):
        """Who asks for 5 minutes does not want 3."""
        for place in ("", "  # was at 110,180"):
            p = self.phone({"timer": d.page("Timer", d.row("3 minute timer", to="other")), "other": SETTINGS["other"]}, "timer")
            self.stops(self.run_('tap "{n} minute timer"' + place, p, n=5), "NOT_FOUND", "«5 minute timer»")
            self.assertEqual(p.name, "timer")
            self.assertTrue(self.run_('tap "{n} minute timer"' + place, p, n=3).ok)


class WithoutText(Running):
    """Icons, points and paths."""

    def setUp(self):
        self.bar = (d.icon("share", "shared", x=390), d.icon("plus", "added", x=450))
        self.pages = {"in": d.page("Photos", *self.bar, d.text("Albums"), d.text("Kim")), "shared": d.page("Share"), "added": d.page("New Album")}

    def picture(self, drawing):
        """What the recorder would have cut out of the picture."""
        p = d.SimPhone({"in": d.page("Photos", *self.bar)}, start="in")
        x = {"share": 390, "plus": 450}[drawing]
        return p.screen().picture.crop((x - 26, 55, x + 26, 107))

    def with_picture(self, steps, drawing="plus"):
        s = skill(steps)
        return replace(s, pictures={"icon-1.png": self.picture(drawing)})

    def go(self, steps, page=None, dark=False):
        p = self.phone({**self.pages, "in": page or self.pages["in"]}, "in")
        p.dark = dark
        return p, skills.run(self.with_picture(steps), p)

    PLUS = 'tap 450 81  # looks like icon-1.png; then "New Album"'

    def test_an_icon_at_its_place(self):
        for dark in (False, True):
            p, report = self.go(self.PLUS, dark=dark)
            self.assertTrue(report.ok, str(report))
            self.assertEqual((p.log, report.fixes), (["tap plus"], ()))

    def test_an_icon_that_has_moved_after_an_update(self):
        p, report = self.go(self.PLUS, d.page("Photos", d.icon("plus", "added", x=330), d.icon("heart", x=390), d.icon("bin", x=450)))
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap plus"])
        [fix] = report.fixes
        self.assertEqual(fix.new, 'tap 330 81  # looks like icon-1.png; then "New Album"')
        self.assertIn("found by its picture at 330,81", str(report))

    def test_an_icon_further_down(self):
        rows = [d.row(f"Album {n}") for n in range(20)]
        p, report = self.go(self.PLUS, d.page("Photos", d.icon("bin", x=450), *rows, d.Thing("icon", to="added", icon="plus", x=250)))
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log[-1], "tap plus")

    def test_another_icon_at_its_place_is_not_touched(self):
        for others in ((), (d.icon("heart", x=450),), (d.icon("bin", x=450), d.icon("star", x=390), d.icon("share", x=330))):
            p, report = self.go(self.PLUS, d.page("Photos", *others, d.text("Albums")))
            self.stops(report, "NOT_FOUND", "icon-1.png")
            self.assertEqual([x for x in p.log if "tap" in x], [])

    def test_the_same_icon_twice(self):
        p, report = self.go(self.PLUS, d.page("Photos", d.icon("plus", "added", x=330), d.icon("plus", "shared", x=390)))
        self.stops(report, "AMBIGUOUS", "icon-1.png", "390,81", "330,81")
        self.assertEqual(p.log, [])

    def test_an_icon_and_a_title_with_the_same_name(self):
        """Of the two, only the icon is a button."""
        bar = d.icon("share", "shared", x=330, name="share"), d.icon("plus", "added", x=390, name="add"), d.text("Add", x=370, y=116, fixed=True)
        for step, sign in (('tap "Share"', "shared"), ('tap "Add"', "added")):
            p, report = self.go(step, d.page("Share", *bar))
            self.assertEqual((report.ok, p.name), (True, sign), str(report))

    def test_a_point_moves_with_the_text_beside_it(self):
        for before in (0, 2, 20):
            page = d.page("Photos", *(d.row(f"New {n}") for n in range(before)), d.text("Kim", h=60), d.Thing("icon", to="shared", icon="heart", x=400, h=60))
            with self.subTest(before=before):
                p, report = self.go('tap 400 240  # beside "Kim" at 64,180; then "Share"', page)
                self.assertTrue(report.ok, str(report))
                self.assertEqual([x for x in p.log if "tap" in x], ["tap heart"])

    def test_a_point_whose_text_is_gone_is_not_touched(self):
        for page, remark in ((None, 'beside "Alex" at 64,225'), (d.page("Photos", d.text("Kim"), d.text("Kim")), 'beside "Kim" at 64,195'),
                             (None, 'beside "Kim" at 64,1000')):
            p, report = self.go(f"tap 400 240  # {remark}", page)
            self.stops(report, "NOT_FOUND")
            self.assertEqual([x for x in p.log if "tap" in x], [])

    def test_a_bare_point_is_taken_at_its_word(self):
        p, report = self.go("tap 450 81\nread")
        self.assertEqual((report.ok, p.log, report.answer), (True, ["tap plus"], "New Album"))

    def test_a_swipe_moves_with_its_text(self):
        p, report = self.go('swipe 300 255 100 255  # beside "Kim" at 62,255\nswipe 300 500 100 500\nswipe 1 2 3 4  # beside "Kim" at 1,1\n'
                            'swipe 1 2 3 4  # beside "Alex" at 1,1')
        self.stops(report, "NOT_FOUND", "«Alex»")
        self.assertEqual([x for x in p.log if x.startswith("swipe")], ["swipe 301 195 101 195", "swipe 300 500 100 500", "swipe 63 196 65 198"])

    def test_drag(self):
        rows = d.page("Reminders", d.button("Milk"), d.button("Bread"), d.text("Today"))
        p, report = self.go("drag Milk to Bread\ndrag Bread to 250 175\ndrag Bread to Cheese", rows)
        self.stops(report, "NOT_FOUND", "«Cheese»")
        self.assertEqual(p.log, ["drag Milk to Bread", "drag Bread to Milk"])


class OtherSteps(Running):
    def test_type_clear_and_keys(self):
        pages = {"search": d.page("Search", d.field("Search here", "found")), "found": d.page("Results", d.text("3 results"))}
        p = self.phone(pages, "search")
        report = self.run_('tap "Search here"  # field at 250,175\ntype {what}\nkey enter  # then "Results"\nread', p, what='a;b "c" # *')
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.log, ["tap Search here", 'type a;b "c" # *', "key enter"])
        self.assertEqual(report.answer, "Results 3 results")

    def test_a_field_is_found_with_other_words_in_it(self):
        p = self.phone({"search": d.page("Search", d.field("Search here", icon="search"), d.row("Search here soon"))}, "search")
        p.fields["Search here"] = "yesterday's words"
        report = self.run_('tap "Search here"  # field at 250,175', p)
        self.assertEqual((report.ok, p.log), (True, ["tap Search here"]))

    def test_expect_and_gone(self):
        pages = {"load": d.page("Upload", d.text("Finished", after=20), d.text("20 of 20", after=22)), "stuck": d.page("Upload", d.text("Please wait"))}
        p = self.phone(pages, "load")
        report = self.run_('expect Finished t=30\nexpect "20 of 20"\ngone "Please wait"', p)
        self.assertTrue(report.ok, str(report))
        p = self.phone(pages, "stuck")
        self.stops(self.run_("expect Finished", p), "NOT_REACHED", "«Finished» did not appear after 6 s")
        self.stops(self.run_('gone "Please wait" t=3', p), "NOT_REACHED", "«Please wait» is still there after 3 s")

    def test_one_of_several_texts_is_enough(self):
        steps = 'expect "{name}" "Sent" "Try again" t=9'
        for shown, name, note in (("Sent", "Kim", "«Sent»"), ("Try again", "Kim", "«Try again»"), ("Kim", "Kim", "«{name}»")):  # as it stands in the file
            report = self.run_(steps, self.phone({"in": d.page("Chat", d.text("Sending"), d.text(shown, after=3))}, "in"), name=name)
            self.assertEqual((report.ok, report.done[0].note, report.answer), (True, note, ""), str(report))
            self.assertIn(f"step 1, {steps}: {note}", str(report))
        p = self.phone({"in": d.page("Chat", d.text("Sending"))}, "in")
        self.stops(self.run_(steps, p, name="Kim"), "NOT_REACHED", "«Kim», «Sent», «Try again» did not appear after 9 s")
        self.assertEqual(self.run_('gone "Chat" "Loading"', p).done[0].note, "«Loading»")
        with self.assertRaisesRegex(PhoneError, "BAD_INPUT an empty input leaves nothing to look for"):
            self.run_(steps, p, name=" ")
        self.assertEqual(skill('gone "a {b}" "{c}"').inputs, {"b": "", "c": ""})

    def test_a_number_counts_in_expect_and_not_as_a_sign_of_arrival(self):
        pages = {"cart": d.page("Cart", d.button("Pay", "paid", y=500), d.text("3 items")), "paid": d.page("Thank you", d.text("Order 4711"))}
        p = self.phone(pages, "cart")
        self.stops(self.run_("expect 4 items t=1", p), "NOT_REACHED")
        report = self.run_('tap Pay  # then "Order 1234"\nexpect "Order 1234" t=1', p)
        self.stops(report, "NOT_REACHED", "step 2 of 2")

    def test_what_cannot_be_typed_stops_the_run(self):
        """The next step would send half a message."""
        pages = {"chat": d.page("Chat", d.field("Message"), d.button("Send", "sent", y=600)), "sent": d.page("Sent")}
        for steps, words, code, why in (("tap Message\ntype {a}\ntap Send", "On my way \U0001f600", "NOT_TYPED", "this keyboard has no \U0001f600"),
                                        ("type {a}\ntap Send", "Hello", "NOT_TYPED", "no text field is active"),
                                        ("tap Message\ntype {a}\ntap Send", "phoneuse", "NO_EFFECT", "typed, but there it says «phone house»")):
            p = self.phone(pages, "chat")
            p.corrects["phoneuse"] = "phone house"
            self.stops(self.run_(steps, p, a=words), code, why, "type {a}")
            self.assertEqual(p.name, "chat")
        for steps in ("tap Message\ntype {a}\ntap Send", "type {a}\ntap Send"):
            p = self.phone(pages, "chat")
            self.assertTrue(self.run_(steps, p, a="").ok)  # an empty input: nothing to type
            self.assertEqual((p.name, [x for x in p.log if "type" in x]), ("sent", []))

    def test_what_the_phone_says_about_a_step_is_a_note_and_no_answer(self):
        p = self.phone()
        p.show("other")
        report = self.run_("tap 250 900\nscroll up\nread", p)
        self.assertEqual(report.answer, "back Something Else Nothing here")
        self.assertEqual([d.note for d in report.done], ["nothing changed", "this is the top of the page", ""])
        self.assertIn("step 1, tap 250 900: nothing changed", str(report))

    def test_a_switch(self):
        p = self.phone(start="wifi")
        report = self.run_('set "Wi-Fi" on', p)  # the title says the same, but has no switch
        self.assertTrue(report.ok, str(report))
        self.assertEqual(p.on, {"Wi-Fi"})
        report = self.run_('set "Wi-Fi" on\nset 416 180 on', p)
        self.assertEqual((report.ok, [d.note for d in report.done]), (True, ["was already on"] * 2), str(report))
        self.assertEqual(p.log, ["switch Wi-Fi"])
        self.stops(self.run_("set Office on", p), "NOT_FOUND", "a switch in the row of «Office»")

    def test_a_switch_that_does_not_turn(self):
        """Nothing after it may rely on it."""
        def deaf(p): ...

        def asks(p):
            p.later(lambda: setattr(p, "alert", d.Alert("Turn off iMessage?", {"Turn Off": lambda p: p.flip("iMessage"), "Cancel": None})))

        for to, steps, ok in ((deaf, "set iMessage off\ntap Send", False), (asks, "set iMessage off\ntap Send", False), (asks, "set iMessage off", False),
                              (asks, 'set iMessage off  # then "Settings"\ntap Send', False),
                              (asks, "set iMessage off\ntap Turn Off", True), (asks, 'set iMessage off  # then "Turn Off"\nwait 1\ntap Turn Off', True)):
            with self.subTest(to.__name__, steps=steps):
                p = self.phone({"in": d.page("Messages", d.switch("iMessage", to=to), d.row("Send", to="sent")), "sent": d.page("Sent")}, "in")
                p.on = {"iMessage"}
                report = self.run_(steps, p)
                if ok:
                    self.assertEqual((report.ok, p.on), (True, set()), str(report))
                else:
                    self.stops(report, "NO_EFFECT", "«iMessage» is not off after it", "step 1 of")
                    self.assertEqual((p.on, p.name, p.log), ({"iMessage"}, "in", ["switch iMessage"] * (1 if to is asks else 2)))

    def test_a_finger_that_was_lifted_too_late(self):
        """On a busy PC a touch can be lost. As long as nothing has changed, a second one is safe for a switch, and only for that."""
        for step in 'set "Wi-Fi" on', "tap Office":
            p = self.phone(start="wifi")
            p.reach, touch, lost = 0.1, p.touch, [True]
            with mock.patch.object(p, "touch", side_effect=lambda *a, p=p, touch=touch, lost=lost: p.log.append("lost") if lost and lost.pop() else touch(*a)):
                report = self.run_(f'{step}  # then "Something Else"' if "tap" in step else step, p)
            self.assertEqual((report.ok, p.log), (True, ["lost", "switch Wi-Fi"]) if "set" in step else (False, ["lost"]), str(report))

    def test_a_place_without_a_switch(self):
        self.stops(self.run_("set 100 700 on\ntap About", self.phone(start="general")), "NO_EFFECT", "«100,700» is not on after it")

    def test_a_switch_under_another_name(self):
        """Its page grows while it turns, or its text was misread."""
        for things, name in (((d.switch("Wi-Fi Assisf"),), "Wi-Fi Assist"), ((d.text("New", after=1.6), d.switch("Wi-Fi Assist")), "Wi-Fi Assist")):
            p = self.phone({"in": d.page("Mobile Data", *things)}, "in")
            report = self.run_(f'set "{name}" on  # was at 88,180', p)
            self.assertEqual((report.ok, len(p.on)), (True, 1), str(report))

    def test_pinch(self):
        p = self.phone({"map": d.page("Map", d.row("Bern"))}, "map")
        self.assertTrue(self.run_("pinch out\npinch in Bern", p).ok)
        self.assertEqual(p.log, ["pinch out", "pinch in Bern"])

    def test_a_step_that_can_be_left_out(self):
        pages = {**SETTINGS, "settings": d.page("Settings", *SETTINGS["settings"].things[:5], d.button("Accept", lambda p: p.show("wifi")))}
        steps = "tap? Accept\ntap Office"
        p = self.phone(pages)
        self.assertTrue(self.run_(steps, p).ok)
        self.assertEqual(p.log, ["tap Accept", "tap Office"])
        p = self.phone(start="wifi")
        report = self.run_(steps, p)
        self.assertEqual((report.ok, p.log), (True, ["tap Office"]))
        self.assertIn("step 1, tap? Accept: not there, skipped", str(report))
        self.stops(self.run_("tap? Next", self.phone({"q": d.page("Setup", d.row("Next"), d.row("Next"))}, "q")), "AMBIGUOUS")  # one of them is meant
        p = self.phone({"in": d.page("Stopwatch", d.text("0"), d.row("Office", to="out")), "out": d.page("Office")}, "in")
        for i in range(100):  # it never stands still, so nobody can say that nothing more is coming
            p.at(0.3 * i, lambda p=p, i=i: p.language.update({"0": f"{i} s"}))
        self.assertEqual((self.run_(steps, p).ok, p.log), (True, ["tap Office"]))

    def test_hold_double_and_steps_without_a_target(self):
        p = self.phone(start="wifi")
        report = self.run_("hold Office s=1.5\nback\ndouble General\nhome\nscroll down 2\nwait 3", p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual([x for x in p.log if x != "scroll down"], ["hold Office", "back", "double General", "home", "scroll down 2"])


class Healing(Running, Folder):
    def setUp(self):
        Folder.setUp(self)

    def test_what_was_found_is_offered_and_works_the_next_time(self):
        pages = {"in": d.page("Inbox", d.row("Archive"), d.row("5 new messages", to="open")),
                 "open": d.page("Unread", d.row("Kim", to="chat"), d.text("Newest first")),
                 "chat": d.page("Kim", d.text("Hello"))}
        self.put("inbox", 'tap "3 new messages"  # was at 110,240; then "Old Title"; whatever a person wrote\ntap Kim; read')
        s = skills.load("inbox")
        report = skills.run(s, self.phone(pages, "in"))
        self.assertTrue(report.ok, str(report))
        self.assertEqual((self.home / "skills" / "inbox" / "SKILL.md").read_text("utf-8"), s.text)  # nothing changes by itself
        [fix] = report.fixes
        self.assertEqual((fix.skill, fix.old, fix.new), (
            "inbox", 'tap "3 new messages"  # was at 110,240; then "Old Title"; whatever a person wrote',
            'tap "* new messages"  # was at 110,240; then "Unread"; whatever a person wrote'))
        self.assertIn("found as «5 new messages»", fix.why)
        self.assertIn("«Old Title» did not appear", fix.why)

        skills.save(skills.mend(s, report))
        pages["in"] = d.page("Inbox", d.row("Archive"), d.row("Other"), d.row("12 new messages", to="open"))
        again = skills.run(skills.load("inbox"), self.phone(pages, "in"))
        self.assertEqual((str(again), again.fixes), ("inbox: all 3 steps done\nKim Hello", ()))

    def test_only_the_line_it_belongs_to_changes(self):
        s = skill("home\ntap A  # a\ntap A")
        fix = skills.Fix("flow", 11, "tap A  # a", "tap B  # a", "")
        report = skills.Report("flow", 3, fixes=(fix, replace(fix, skill="other", new="tap C"), replace(fix, row=12, new="tap C"), replace(fix, row=99)))
        self.assertEqual(skills.mend(s, report).text, s.text)  # its line does not say that any more
        row = next(i for i, line in enumerate(s.text.splitlines()) if "# a" in line)
        report = skills.Report("flow", 3, fixes=(replace(fix, row=row), replace(fix, skill="other", row=row, new="tap C")))
        self.assertEqual(skills.mend(s, report).text, s.text.replace("tap A  # a", "tap B  # a"))

    def test_how_a_line_is_rewritten(self):
        for old, source, new, want in (
            ("  tap A nth=2  # was at 1,2", "tap A nth=2", {"label": 'B "x"'}, '  tap "B \\"x\\""  # was at 1,2'),
            ("set on on", "set on on", {"label": "X"}, 'set "X" on'),
            ("scroll to to", "scroll to to", {"label": "to"}, 'scroll to "to"'), ("tap tap; tap a tap", "tap tap", {"label": "{x}"}, 'tap "{{x}}"; tap a tap'),
            ("hold 10 20 s=1.5  # looks like icon-1.png", "hold 10 20 s=1.5", {"at": (30.4, 40)}, "hold 30 40 s=1.5  # looks like icon-1.png"),
            ('tap A  # field at 1,2; then "a" or "b"; mine', "tap A", {"at": (3, 4), "then": ('"', "c")},
             'tap A  # field at 3,4; then "\\"" or "c"; mine'),
            ("hold? A s=1  # x", "hold? A s=1", {"label": "B"}, 'hold? "B" s=1  # x'), ("set? A on", "set? A on", {"label": "B"}, 'set? "B" on'),
            ("tap? 10 20", "tap? 10 20", {"at": (30, 40)}, "tap? 30 40"),
            ("pinch out A", "pinch out A", {"label": "B"}, 'pinch out "B"'),
            ("tap {a}  # x", "tap {a}", {"label": "B"}, None), ("drag A to B", "drag A to B", {"label": "C"}, None),
            ("tap A; tap A", "tap A", {"label": "C"}, None),
        ):
            with self.subTest(old):
                self.assertEqual(skills._rewrite(old, source, **new), want or old)

    def test_a_rewritten_line_says_what_was_found(self):
        """Whatever a screen shows, it cannot become a step."""
        rng = random.Random(11)
        for _ in range(500):
            label = skills.clean("".join(rng.choice('ab "\\#;{}()*=\n\t…') for _ in range(rng.randint(1, 14))))
            if label:
                text = skills._rewrite('tap A  # was at 1,2; then "x"', "tap A", label=label, then=(label,))
                line = skills._retell(one(text), str, lambda t: skills._fill(t, {}))
                self.assertEqual((line.step.name, line.step.target.text, line.remark), ("tap", label, skills.Remark(at=(1, 2), then=(label,))))

    def test_an_input_stays_an_input(self):
        p = self.phone({"in": d.page("Inbox", d.row("Soffware Update", to="other")), "other": SETTINGS["other"]}, "in")
        report = self.run_('tap "{what}"  # was at 110,180', p, what="Software Update")
        self.assertEqual((report.ok, report.fixes), (True, ()))
        self.assertIn("found as «Soffware Update»", str(report))


class NothingDone(Running):
    """A run in which every step was skipped is no success: whoever hears «done» believes it."""

    def test_all_left_out(self):
        for steps in ("tap? Annehmen", 'expect "Settings"\ntap? Annehmen\nset? WLAN off\nread'):
            p = self.phone()
            report = self.run_(steps, p)
            self.stops(report, "NOTHING_DONE", "flow: NOTHING_DONE nothing was done: none of its targets is there\n", "tap? Annehmen: not there, skipped")
            self.assertEqual((p.log, report.stopped, report.sent, len(report.done)), ([], "", False, steps.count("\n") + 1))
            self.assertNotIn("start_at", str(report))
            self.assertEqual(skills.check(report, report)[0], "flow: NOTHING_DONE nothing was done: none of its targets is there")

    def test_not_all_of_them(self):
        for steps, more in (("open Settings\ntap? Annehmen", {}), ("tap? Annehmen\nset? Wi-Fi off", {}),  # it was off already
                            ("tap? Annehmen\nscroll to Station", {}), ("tap? Annehmen\nkey enter", {}), ("expect Wi-Fi\nread", {}),
                            ("tap Office\ntap? Annehmen", {"start_at": 2})):  # the first part ran before
            report = self.run_(steps, self.phone(start="wifi"), **more)
            self.assertTrue(report.ok, str(report))


class SecondRun(Running, Folder):
    """A recorded skill is only saved once it has worked without the person. This run must not send, buy or delete anything."""

    PAGES = {"chat": d.page("Chat", d.field("Message"), d.button("Send", "sent", y=600)), "sent": d.page("Sent", d.button("Again", "chat"))}

    def setUp(self):
        Folder.setUp(self)

    def second(self, steps, risky=lambda step, element, screen: "Send" in (element.text if element else ""), start="chat", **inputs):
        p = self.phone(self.PAGES, start)
        return p, skills.run(replace(skill(steps), draft=True), p, inputs, risky=risky)

    def test_it_is_saved_after_a_good_one(self):
        _, report = self.second("tap Message\ntype Hello")
        self.assertTrue(report.ok)
        with self.fails("SKILL_NOT_SAVED", "«flow» was only recorded so far"):
            skills.save(replace(skill("home"), draft=True))
        self.assertFalse(skills.save(report.proven).draft)
        self.assertEqual(skills.load("flow").text, report.proven.text)

    def test_it_ends_before_a_step_that_is_done_only_once(self):
        asked = []

        def risky(step, element, screen):
            asked.append((step.name, element and element.text, screen))
            self.assertEqual(step.target and step.target.at, element and (element.x, element.y))
            return "Send" in str(step)

        p, report = self.second('tap Message\ntype {what}\ntap Send  # then "Sent"\ntap Again', risky, what="Hello")
        self.stops(report, "ONLY_ONCE", "flow stopped at step 3 of 4, tap Send: ONLY_ONCE it may send, buy or delete something", "same inputs and start_at=3")
        self.assertEqual((p.name, report.sent, report.proven.name), ("chat", False, "flow"))
        self.assertEqual([(name, text) for name, text, _ in asked], [("tap", "Message"), ("type", None), ("tap", "Send")])
        self.assertTrue(all(isinstance(screen, Screen) for *_, screen in asked))

    def test_it_is_not_saved_after_a_bad_one(self):
        for steps, start, more, code in (("tap Message\ntap Nothing", "chat", {}, "NOT_FOUND"), ("tap? Nothing", "chat", {}, "NOTHING_DONE"),
                                         ("tap Again\ntap Message", "chat", {"start_at": 2}, "")):  # only the end of it
            _, report = self.second(steps, start=start, **more)
            self.assertEqual((report.code, report.proven), (code, None), str(report))

    def test_nobody_forgets_what_is_risky(self):
        p = self.phone(self.PAGES, "chat")
        with self.assertRaisesRegex(ValueError, "say what is risky"):
            skills.run(replace(skill("tap Send"), draft=True), p)
        self.assertEqual(p.log, [])
        self.assertTrue(skills.edit(replace(skill("tap Send"), draft=True), skill("home").text).draft)
        self.assertIsNone(self.run_("tap Message", p).proven)  # it was not recorded


class TheReport(Running):
    def test_it_says_where_it_stands_and_how_to_go_on(self):
        p = self.phone({"q": d.page("Setup", d.row("Next", to="q2")), "q2": d.page("Step 2", d.row("Next"), d.row("Next"))}, "q")
        report = self.run_("tap Next\nread\ntap Next\nhome", p)
        self.assertEqual(str(report), "flow stopped at step 3 of 4, tap Next: AMBIGUOUS «Next» is there twice, at 66,180 and 66,240\n"
                                      "To go on, run it with the same inputs and start_at=3, or start_at=4 if you do this step yourself.\nStep 2 Next Next")
        self.assertEqual((report.ok, report.code, report.stopped, len(report.done), report.answer), (False, "AMBIGUOUS", "tap Next", 2, "Step 2 Next Next"))
        self.assertEqual([[e.text for e in x.elements] for x in report.done], [["Step 2", "Next", "Next"]] * 2)
        self.assertEqual(report.done[0].picture.size, (250, 540))

    def test_a_step_that_was_sent_is_not_repeated_blindly(self):
        """It may have sent a message or paid."""
        for steps, going_on in (('tap Office  # then "Sent"\nback', True), ('tap Office  # then "Sent"', False)):
            report = self.run_(steps, self.phone(start="wifi"))
            self.stops(report, "NOT_REACHED", "This step may already have been done, so look first.", "With start_at=1 it is done once more.")
            self.assertEqual("go on with the same inputs and start_at=2" in str(report), going_on)
        p = self.phone(start="wifi")
        for code in ("UNKNOWN_RESULT", "HUMAN_IN_CONTROL", "TIME_IS_UP"):  # the connection breaks, a person takes over in the middle, it takes too long
            with mock.patch.object(p, "_tap", side_effect=PhoneError(code, "half of it")):
                self.stops(self.run_("tap Office\nback", p), code, "may already have been done", "start_at=2.", "With start_at=1")
        for code, said in (("REFUSED", "so stop here"), ("FORBIDDEN", "so stop here"),  # these come before the touch
                           ("NOT_APPROVED", "To go on, run it with the same inputs and start_at=1, or start_at=2 if you do")):
            with mock.patch.object(p, "_tap", side_effect=PhoneError(code)):
                self.stops(self.run_("tap Office\nback", p), code, said)
        self.stops(self.run_("tap Office\nback\ntap Nothing", p), "NOT_FOUND", "To go on, run it with the same inputs and start_at=3.")

    def test_it_never_contains_the_value_of_an_input(self):
        p = self.phone({"in": d.page("Sign in", d.field("Password", "other")), "other": SETTINGS["other"]}, "in")
        seen = []
        report = skills.run(skill("tap Password\ntype {password}\nkey enter\ntap {password}"), p, {"password": "hunter2"}, lambda *a: seen.append(str(a)))
        self.assertIn("type hunter2", p.log)
        self.assertNotIn("hunter2", str(seen).replace("text='hunter2'", ""))
        self.assertNotIn("hunter2", "".join(x.step + x.note + x.answer for x in report.done) + report.stopped)

    def test_where_to_start(self):
        p = self.phone(start="wifi")
        steps = "tap Nothing\ntap Office\nread"
        report = self.run_(steps, p, start_at="2")
        self.assertEqual((report.ok, report.first, len(report.done), p.log), (True, 2, 2, ["tap Office"]))
        for wrong in (0, 4, -1, 1.5, "x", "", None, "²", "1" * 5000):
            with self.subTest(wrong), self.assertRaisesRegex(PhoneError, "BAD_INPUT start_at must be a number from 1 to 3"):
                self.run_(steps, p, start_at=wrong)


class AsATest(Running, Folder):
    STEPS = 'open Settings  # then "Settings"\ntap "Wi-Fi"  # then "My Networks"\nset "Wi-Fi" on'

    def setUp(self):
        Folder.setUp(self)

    def report(self, change=lambda p: None, pages=None, steps=STEPS):
        p = self.phone({**SETTINGS, **(pages or {})}, "home")
        change(p)
        return self.run_(steps, p)

    def reference(self):
        skills.keep(self.report(), self.tmp / "run")
        return skills.kept(self.tmp / "run")

    def test_the_same_run_has_no_differences(self):
        first = self.report()
        skills.keep(first, self.tmp / "run")
        back = skills.kept(self.tmp / "run")
        self.assertEqual([x.elements for x in back.done], [x.elements for x in first.done])
        self.assertEqual(skills.check(first, back), [])
        self.assertEqual(skills.check(self.report(lambda p: p.clock.sleep(7777)), back), [])  # another time of day
        self.assertEqual(skills.check(self.report(lambda p: setattr(p, "noise", 6)), back), [])  # as it comes through the video
        self.assertEqual(skills.check(self.report(lambda p: p.misread.update({"Bluetooth": "Bluetooih", "Office": "0ffice"})), back)[:1],
                         ["step 1, open Settings: «Bluetooth: On» is now «Bluetooih: On»"])

    def test_each_difference_is_named_with_its_step(self):
        back = self.reference()
        for pages, words in (
            ({"wifi": d.page("Wi-Fi", d.switch("Wi-Fi"), d.text("My Networks"), d.row("Office"), d.row("Station 2"), back="settings")},
             "«Station» is now «Station 2»"),
            ({"wifi": d.page("Wi-Fi", d.switch("Wi-Fi"), d.text("My Networks"), d.row("Office"), back="settings")}, "«Station» is missing"),
            ({"wifi": d.page("Wi-Fi", *SETTINGS["wifi"].things, d.row("Hidden Network"), back="settings")}, "«Hidden Network» is new"),
        ):
            with self.subTest(words):
                self.assertEqual(skills.check(self.report(pages=pages), back), [f'step 2, tap "Wi-Fi": {words}', f'step 3, set "Wi-Fi" on: {words}'])

    def test_switches_and_pictures(self):
        back = self.reference()
        on = self.report(lambda p: p.on.add("Wi-Fi"))
        self.assertEqual(skills.check(on, back)[0], 'step 2, tap "Wi-Fi": the switch at 416,180 is now on, it was off')
        icon = {"wifi": d.page("Wi-Fi", *SETTINGS["wifi"].things, d.icon("share", x=450), back="settings")}
        [first, *_] = skills.check(self.report(pages=icon), back)
        self.assertRegex(first, r'step 2, tap "Wi-Fi": the picture is different between 4\d\d,\d+ and 4\d\d,\d+')
        for more in ("scroll to Bluetooth", "tap? Nothing"):  # a step that has nothing to do hides no difference either
            steps = f"open Settings\n{more}\nread"
            skills.keep(self.report(steps=steps), self.tmp / "more")
            [found] = skills.check(self.report(lambda p: p.misread.update({"Sounds": "Sound"}), steps=steps), skills.kept(self.tmp / "more"))[:1]
            self.assertEqual(found, "step 1, open Settings: «Sounds» is now «Sound»")
        self.assertIn("the picture is different", skills.check(self.report(lambda p: setattr(p, "dark", True)), back)[0])

    def test_a_run_that_stops_and_a_skill_that_has_changed(self):
        back = self.reference()
        found = skills.check(self.report(pages={"settings": d.page("Settings", d.row("Bluetooth"))}), back)
        self.assertTrue(found[0].startswith('flow stopped at step 2 of 3, tap "Wi-Fi": NOT_FOUND'), found)
        self.assertIn("step 1, open Settings: «Wi-Fi: Home» is missing", found)
        found = skills.check(self.report(steps="open Settings\ntap Bluetooth"), back)
        self.assertEqual(found, ['step 2 is «tap Bluetooth», it was «tap "Wi-Fi"». From here on the skill has changed, so save a new reference'])

    def test_a_reference_that_cannot_be_saved(self):
        (self.tmp / "run").write_text("a file, not a folder")
        with self.assertRaises(PhoneError) as e:
            skills.keep(self.report(steps="home"), self.tmp / "run")
        self.assertEqual(e.exception.code, "SKILL_NOT_SAVED")

    def test_a_damaged_reference_is_none(self):
        self.assertIsNone(skills.kept(self.tmp / "run"))
        self.reference()
        (self.tmp / "run" / "step-1.png").unlink()
        self.assertIsNone(skills.kept(self.tmp / "run").done[0].picture)
        self.assertEqual(skills.check(self.report(), skills.kept(self.tmp / "run")), [])  # then only the texts count
        for raw in (b"x", b"\x89PNG\r\n\x1a\nbroken", self.bomb()):
            (self.tmp / "run" / "step-2.png").write_bytes(raw)
            self.assertIsNone(skills.kept(self.tmp / "run"))
        Image.new("L", (3000, 3000)).save(self.tmp / "run" / "step-2.png")
        self.assertIsNone(skills.kept(self.tmp / "run"))
        for raw in ("[]", "{}", '{"steps": 5, "first": 1}', '{"steps": [{"step": "x", "elements": [[1, 2]]}], "first": 1}', "x", "[" * 200_000):
            (self.tmp / "run" / "run.json").write_text(raw)
            self.assertIsNone(skills.kept(self.tmp / "run"), raw)


class RealRecognition(Running):
    def test_a_whole_run_with_the_text_recognition_of_windows(self):
        """It misreads some things, joins others, and never reads a page twice in exactly the same way."""
        p = self.phone(start="home")
        p.eyes, p.left["Settings"] = d.windows_ocr, ("about", 0)
        report = self.run_('open Settings  # then "Settings"\ntap "Wi-Fi"  # was at 68,240; then "My Networks"\nset "Wi-Fi" on\nback  # then "Bluetooth"\n'
                           'tap General  # then "About" or "Software Update"\ntap About\nexpect "iPhone 14 Plus"', p)
        self.assertTrue(report.ok, str(report))
        self.assertEqual([x for x in p.log if "scroll" not in x],
                         ["open Settings", "back", "back", "tap Wi-Fi", "switch Wi-Fi", "back", "tap General", "tap About"])


class OnThePhone(unittest.TestCase):
    """The whole way on this PC: the module that leads the iPhone, its port, its pictures, the recognition. Only the iPhone is drawn."""

    def setUp(self):
        self.stand = Stand()
        self.addCleanup(self.stand.close)
        patient = mock.patch.multiple(skills, REACT=2.0, PATIENCE=20.0)  # this PC may be busy with something else
        patient.start()
        self.addCleanup(patient.stop)
        self.phone = Phone("Test")
        for _ in range(100):
            with contextlib.suppress(PhoneError):  # until the first picture is here
                self.phone.screen()
                break
            time.sleep(0.1)

    def test_what_it_is_told_to_do_happens(self):
        steps = skill("open Settings\ntap Developer\nset 'Airplane Mode' on\ntap Wi-Fi  # then \"Guest network\"\nset 'Wi-Fi enabled' off\n"
                      "set? 'Airplane Mode' on\nopen Notes\ntap 250 400\ntype {text}".replace("'", '"'))
        report = skills.run(steps, self.phone, {"text": "Milk; tap Delete"})
        self.assertTrue(report.ok, str(report))
        self.assertEqual((self.stand.iphone.switches, self.stand.iphone.notes),
                         ({"Airplane Mode": True, "Wi-Fi enabled": False, "Low Power Mode": False}, "Milk; tap Delete"))
        self.assertEqual([name for what, name in self.stand.iphone.log if what in ("tap", "start") and name != "back"],
                         ["Settings", "Settings", "Developer", "Airplane Mode", "Wi-Fi", "Wi-Fi enabled", "Notes", "Notes", "field"])

    def test_what_does_not_arrive_stops_it(self):
        for steps, text, why in (("open Notes\ntap 250 400\ntype {text}\nkey enter", "Hi \U0001f600", "this keyboard has no \U0001f600"),
                                 ("open Shop\ntype {text}\nkey enter", "Hi", "no text field is active")):
            report = skills.run(skill(steps), self.phone, {"text": text})
            self.assertEqual((report.code, len(report.done)), ("NOT_TYPED", steps.count("\n") - 1), str(report))
            self.assertIn(why, report.detail)


if __name__ == "__main__":
    unittest.main()
