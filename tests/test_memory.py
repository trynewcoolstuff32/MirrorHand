# SPDX-License-Identifier: FSL-1.1-MIT
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from PIL import Image, ImageEnhance, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import drawn
from drawn import Page

from mirrorhand import elements, memory, store
from mirrorhand.memory import Memory
from mirrorhand.model import Element, PhoneError, Screen


def photo(page):
    """A drawn page as the eyes of MirrorHand deliver it."""
    picture = getattr(page, "picture", page)
    found, notes = elements.find(picture, drawn.words(picture), drawn.read)
    return Screen(found, picture.height * 500 / picture.width, picture, notes=notes)


def text(x, y, words, kind="text", state="", h=17):
    return Element(kind, x, y, 8 * len(words), h, words, state)


def page(title, *things, height=1081):
    return Screen((text(250, 80, title), *things), height)


def table(title, names, top=150, step=52, **more):
    """A page with one text for each row."""
    return page(title, *(text(36 + 4 * len(n), top + i * step, n) for i, n in enumerate(names)), **more)


def numbers(told):
    """{text: number} out of a description. The number of an icon without a name stands under «icon»."""
    return {m[2]: int(m[1]) for m in re.finditer(r"(?:^|\| |: )(\d+) (.+?)(?= \||$)", told, re.M)}


class Home(unittest.TestCase):
    """Every test with its own folder, so that no learned icon gets into another one."""

    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.icons = Path(tmp.name) / memory.ICONS
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def gone(self, m, n, part=""):
        with self.assertRaises(PhoneError) as caught:
            m.element(n)
        self.assertEqual(caught.exception.code, "NUMBER_GONE")
        self.assertIn(part, caught.exception.detail)


class Telling(Home):
    """What an agent reads."""

    def test_the_first_look_tells_everything(self):
        self.assertEqual(Memory().describe(photo(drawn.settings())), "\n".join((
            "1 back | 2 Settings | 3 Edit", "4 Airplane Mode [off]", "5 Wi-Fi: Home network", "6 Bluetooth: On", "7 Personal Hotspot [on]",
            "8 Other devices see this phone while the settings…", "9 Notifications", "10 Battery: 87", "11 Sign out")))
        self.assertEqual(Memory().describe(photo(drawn.todo())), "\n".join((
            "1 back | 2 Groceries | 3 add", "4 checkbox [off] | 5 Bread", "6 checkbox [on] | 7 Milk and butter for the cake",
            "8 checkbox [off] | 9 Six apples", "10 checkbox [off] | 11 Coffee")))
        self.assertEqual(Memory().describe(photo(drawn.start())), "\n".join((
            "1 Today | 2 add", "3 Good morning: Three things are due before noon today.", "4 Home [selected] | 5 Search | 6 Alerts | 7 Profile")))

    def test_every_later_look_tells_only_the_news(self):
        m = Memory()
        m.describe(photo(drawn.settings()))
        self.assertEqual(m.describe(photo(drawn.settings())), "no change")
        self.assertEqual(m.describe(photo(drawn.settings(hotspot=False))), "changed: 7 Personal Hotspot [off]")
        first = m.describe(photo(drawn.start()))
        self.assertTrue(first.startswith("12 Today | 13 add\n"), first)
        self.assertEqual(m.describe(photo(drawn.start(selected=2))), "changed: 15 Home | 17 Alerts [selected]")
        self.assertEqual(m.describe(photo(drawn.settings(hotspot=False))), "Settings again: 1-11")

    def test_what_comes_and_what_goes(self):
        m = Memory()
        m.describe(table("Inbox", ["First mail", "Second mail", "Third mail", "Fourth mail"]))
        self.assertEqual(m.describe(table("Inbox", ["First mail", "Third mail", "Fourth mail", "Fifth mail"])), "gone: 3\nnew: 6 Fifth mail")
        self.assertEqual(m.describe(table("Inbox", ["First mail", "Third mail"])), "gone: 5-6")

    def test_it_is_much_shorter_than_every_text_with_its_place(self):
        before = after = 0
        for draw in (drawn.settings, drawn.start, drawn.chat, drawn.note, drawn.browser, drawn.dialog):
            screen = photo(draw())
            before += sum(len(f"t {e.x:.0f},{e.y:.0f} {e.text}\n") for e in screen.elements if e.text)
            m = Memory()
            after += len(m.describe(screen)) + len(m.describe(photo(draw())))
        self.assertLess(after, .8 * before, "two looks together cost less than one did")

    def test_how_a_line_looks(self):
        long = "word " * 80
        for thing, line in (
                (text(100, 200, "87 messages"), '2 "87 messages"'), (text(100, 200, "two\nlines  here"), "2 two lines here"),
                (text(100, 200, "Name", "field"), "2 Name [field]"), (text(100, 200, "", "field"), "2 [field]"),
                (text(100, 200, "", "icon"), "2 icon"), (text(100, 200, "keyboard", "image"), "2 keyboard"),
                (Element("text", 250, 200, 450, 200, long), "2 " + ("word " * 40).strip() + "…"), (text(100, 200, "x" * 210), "2 " + "x" * 210)):
            self.assertEqual(Memory().describe(page("A title", thing)).split("\n")[1], line)

    def test_pictures_without_a_name_share_their_word(self):
        def library(photos):
            images = [Element("image", 60 + 120 * (i % 3), 200 + 120 * (i // 3), 118, 118) for i in range(photos)]
            return page("Library", *images, Element("icon", 40, 500, 20, 20), Element("icon", 90, 500, 20, 20, "add"))

        m = Memory()
        self.assertEqual(m.describe(library(4)), "1 Library\n2-4 images\n5 image\n6 icon | 7 add")
        self.assertEqual(m.describe(library(6)), "new: 8-9 images")
        self.assertEqual(m.element(9).x, 300)

    def test_a_part_of_the_screen(self):
        m, screen = Memory(), photo(drawn.settings())
        self.assertEqual(m.describe(screen, region=(0, 120, 500, 240)), "4 Airplane Mode [off]\n5 Wi-Fi: Home network")
        self.gone(m, 6, "look again")  # nobody has told what 6 is
        self.assertEqual(m.describe(screen, region=(0, 900, 500, 950)), "nothing recognised")
        self.assertEqual(m.describe(screen).count("\n"), 8, "the first whole look tells everything")
        self.assertEqual(m.describe(screen), "no change")

    def test_everything_again_on_request_or_after_a_lot_of_other_text(self):
        m, screen = Memory(), photo(drawn.settings())
        first = m.describe(screen)
        self.assertEqual(m.describe(screen, full=True), first)
        with mock.patch.object(memory, "FORGET", 100):
            for i in range(3):
                m.describe(table(f"Page {'abc'[i] * 5}", ["Something long to read here", f"and more {'xyz'[i] * 9}"]))
            self.assertEqual(m.describe(screen), first)

    def test_the_status_bar_is_not_told(self):
        clock, network = text(70, 28, "9:41"), text(440, 28, "87")
        self.assertEqual(Memory().describe(Screen((clock, network, text(250, 80, "Mail")), 1081)), "1 Mail")
        self.assertEqual(Memory().describe(Screen((clock, text(100, 100, "Mail")), 231)), '1 "9:41"\n2 Mail')  # landscape has none

    def test_nothing_there(self):
        m = Memory()
        self.assertEqual(m.describe(Screen((), 1081)), "nothing recognised")
        self.assertEqual(m.describe(page("Mail")), "1 Mail")
        self.assertIn(m.describe(Screen((), 1081)), ("nothing recognised", "gone: 1"))


class Notes(Home):
    """What the list itself does not say."""

    MORE = "more below",

    @staticmethod
    def view(first, notes=()):
        names = ("Accounts", "Airport", "Balance", "Calendar", "Display", "Emergency", "Family", "General", "Keyboard", "Language", "Medical", "Network")
        return replace(table("Settings", names[first: first + 6]), notes=notes)

    def test_they_stand_at_the_end_and_are_told_once(self):
        m = Memory()
        self.assertEqual(m.describe(self.view(0, self.MORE)).split("\n")[-2:], ["7 Emergency", "more below"])
        self.assertEqual(m.describe(self.view(0, self.MORE)), "no change")
        self.assertEqual(m.describe(self.view(0, self.MORE), full=True).split("\n")[-2:], ["7 Emergency", "more below"])
        self.assertNotIn("more", m.describe(self.view(0, self.MORE), region=(0, 0, 500, 1081)))

    def test_one_that_comes_later_is_news_and_one_that_goes_is_not(self):
        m = Memory()
        m.describe(self.view(0))
        self.assertEqual(m.describe(self.view(0, self.MORE)), "more below")
        self.assertEqual(m.describe(self.view(0)), "no change", "nobody can see that a page has come to its end")
        self.assertEqual(m.describe(self.view(0, self.MORE)), "more below")

    def test_more_below_is_said_again_after_scrolling(self):
        m = Memory()
        m.describe(self.view(0, self.MORE))
        self.assertEqual(m.describe(self.view(2, self.MORE)), "gone: 2-3\nnew: 8 Family\n9 General\nmore below")
        self.assertEqual(m.describe(self.view(4)), "gone: 4-5\nnew: 10 Keyboard\n11 Language")

    def test_a_dialog_says_what_is_behind_it(self):
        m = Memory()
        m.describe(photo(drawn.settings()))
        told = m.describe(photo(drawn.dialog()))
        self.assertEqual(told.split("\n")[-1], "dialog in front; the page behind is left out")
        self.assertEqual(m.describe(photo(drawn.settings())), "Settings again: 1-11")

    def test_an_empty_screen_may_have_one(self):
        self.assertEqual(Memory().describe(Screen((), 1081, notes=self.MORE)), "nothing recognised\nmore below")


class Numbers(Home):
    """A number never points to something else."""

    @staticmethod
    def mails(*names):
        """Rows with a name and the same two buttons."""
        p = Page()
        p.status_bar()
        p.bar("Inbox")
        for i, name in enumerate(names):
            y = 150 + i * 60
            p.text(36, y, name)
            p.icon(380, y, "delete", 24)
            p.icon(440, y, "heart", 24)
        return photo(p)

    def test_the_button_of_a_deleted_row_dies_with_it(self):
        m = Memory()
        told = m.describe(self.mails("Anna", "Bruno", "Clara"))
        self.assertEqual(told, "1 back | 2 Inbox\n3 Anna | 4 delete | 5 heart\n6 Bruno | 7 delete | 8 heart\n9 Clara | 10 delete | 11 heart")
        self.assertEqual(m.describe(self.mails("Bruno", "Clara")), "gone: 3-5")
        self.gone(m, 4)
        self.assertEqual((m.element(7).text, round(m.element(7).y / 10)), ("delete", 15), "it has moved up with its row")
        self.assertEqual(round(m.element(10).y / 10), 21)

    def test_rows_in_another_order_keep_their_numbers(self):
        m = Memory()
        m.describe(self.mails("Anna", "Bruno", "Clara"))
        self.assertEqual(m.describe(self.mails("Clara", "Anna", "Bruno")), "no change")
        self.assertEqual([round(m.element(n).y / 10) for n in (4, 7, 10)], [21, 27, 15])

    def test_a_new_row_gets_new_numbers(self):
        m = Memory()
        m.describe(self.mails("Anna", "Bruno"))
        self.assertEqual(m.describe(self.mails("Anna", "Zora", "Bruno")), "new: 9 Zora | 10 delete | 11 heart")

    def test_the_same_page_of_somebody_else_is_another_page(self):
        m = Memory()
        anna = numbers(m.describe(photo(drawn.chat())))
        talk = ((("Where are you now?",), ("Still at the station,", "the train is late again")),)
        bruno = numbers(m.describe(photo(drawn.chat(name="Bruno", talk=talk))))
        self.assertEqual(set(anna.values()) & set(bruno.values()), set())
        self.gone(m, anna["back"])
        self.assertEqual(m.describe(photo(drawn.chat())), f"Anna again: 1-{len(anna)}")

    def test_scrolling_and_back(self):
        names = ["Accounts", "Airport", "Balance", "Calendar", "Display", "Emergency", "Family", "General", "Keyboard", "Language",
                 "Medical", "Network", "Passwords", "Privacy", "Screen time", "Storage", "Wallpaper", "Weather"]
        for title in ("Settings", ""):
            with self.subTest(title=title):
                def view(first, title=title):
                    things = [text(36 + 4 * len(n), 150 + (i - first) * 52, n, "button") for i, n in enumerate(names) if 0 <= i - first < 12]
                    return Screen((*([text(250, 80, title)] * bool(title)), *things), 1081)

                m = Memory()
                known = numbers(m.describe(view(0)))
                down = m.describe(view(4))
                self.assertEqual([line.split()[0] for line in down.splitlines()], ["gone:", "new:", *(str(len(known) + i) for i in (2, 3, 4))])
                self.assertEqual({k: v for k, v in numbers(m.describe(view(4), full=True)).items() if k in names[:12]}, {k: known[k] for k in names[4:12]})
                again = numbers(m.describe(view(0), full=True))
                self.assertEqual(again, known, "above the visible part everything still has its number")

    def test_a_number_nobody_was_told_is_unknown(self):
        m = Memory()
        m.see(page("Mail", text(100, 200, "Inbox")))
        self.gone(m, 1, "look again")
        self.gone(m, 77, "look again")
        m.describe(page("Mail", text(100, 200, "Inbox")))
        self.assertEqual(m.element(2).text, "Inbox")

    def test_the_error_says_what_it_was_and_what_is_there_now(self):
        m = Memory()
        m.describe(table("Mail", ["Inbox", "Sent", "Drafts"]))
        m.see(table("Mail", ["Inbox", "Sent"]))
        self.gone(m, 4, "4 Drafts, not on the screen any more")
        m = Memory()
        m.describe(page("Timer", text(100, 200, "10:00"), text(100, 300, "Start")))
        m.see(page("Timer", text(100, 200, "9:59"), text(100, 300, "Start")))
        self.gone(m, 2, "it is now")

    def test_a_value_may_change(self):
        m = Memory()
        m.describe(photo(drawn.settings()))
        others = [e for e in photo(drawn.settings()).elements if e.kind != "text" and "Wi-Fi" not in e.text]
        m.see(page("Settings", text(100, 200, "Wi-Fi: Office", "button"), *others))
        self.assertEqual(m.element(5).text, "Wi-Fi: Office")
        self.assertEqual(m.element(7).state, "on")

    def test_misread_letters_are_no_news_but_short_words_are(self):
        m = Memory()
        m.describe(table("Settings", ["Bluetooth", "Notifications are on", "Costs 25 francs"]))
        self.assertEqual(m.describe(table("Settings", ["Bluetoath", "Notifications are on", "Costs 25 francs"])), "no change")
        self.assertEqual(m.describe(table("Settings", ["B1uetooth", "Notificati0ns are on", "Costs 25 francs"])), "no change")
        self.assertIn("Notifications are no", m.describe(table("Settings", ["Bluetooth", "Notifications are no", "Costs 25 francs"])))
        self.assertIn("Costs 26 francs", m.describe(table("Settings", ["Bluetooth", "Notifications are no", "Costs 26 francs"])))

    def test_keys_with_the_same_letters_everywhere(self):
        m = Memory()
        first = m.describe(photo(drawn.calculator(result="0")))
        self.assertIn("7 | ", first.replace('"', ""))
        self.assertEqual(m.describe(photo(drawn.calculator(result="0"))), "no change")
        news = m.describe(photo(drawn.calculator(result="7")))
        self.assertRegex(news, r'^(changed|gone).*"7"$')
        self.assertEqual(len(news.replace("\n", " | ").split(" | ")), 1 + news.startswith("gone"), news)

    def test_photos_side_by_side(self):
        def album(*seeds):
            p = Page(dark=True)
            p.bar("Album")
            for i, seed in enumerate(seeds):
                one = Page((188, 188))
                one.photo(0, 0, 500, 500, seed, .6)
                p.picture.paste(one.picture, (round((20 + i % 3 * 160) * p.k), round((150 + i // 3 * 160) * p.k)))
            return photo(p)

        m = Memory()
        told = m.describe(album(1, 2, 3, 4, 5))
        self.assertEqual(told.split("\n")[1:], ["3-5 images", "6-7 images"])
        self.assertEqual(m.describe(album(1, 3, 4, 5)), "gone: 4")
        self.assertEqual([round(m.element(n).x / 10) for n in (3, 5, 6, 7)], [9, 25, 41, 9], "the others have moved up")

    def test_more_than_999_things_and_50_pages(self):
        m = Memory()
        for i in range(70):
            word = "".join(chr(97 + int(c)) for c in f"{i:03}")
            told = m.describe(table(f"Page {word * 2}", [f"{word}{'abcdefghijklmnopqrst'[j] * 4}" for j in range(20)]))
            here = [int(n) for n in re.findall(r"^\d+", told, re.M)]
            self.assertEqual(len(set(here)), 21)
            self.assertTrue(all(0 < n <= 999 and m.element(n).n == n for n in here))
        self.assertLessEqual(len(m._pages), memory.PAGES)
        self.gone(m, min(set(range(1, 1000)) - set(here)))

    def test_two_calls_at_once(self):
        m, pages, wrong = Memory(), [photo(drawn.settings()), photo(drawn.start()), photo(drawn.todo())], []

        def work(i):
            for j in range(15):
                try:
                    told = m.describe(pages[(i + j) % 3], full=True)
                    known = [int(n) for n in re.findall(r"^\d+", told, re.M)]
                    if len(set(known)) != len(known):
                        wrong.append(told)
                    m.name(known[0], f"Name {i}")
                except PhoneError as e:
                    if e.code not in ("NO_ICON", "NUMBER_GONE"):
                        wrong.append(e)
                except Exception as e:
                    wrong.append(e)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(wrong, [])


class Names(Home):
    """An icon that somebody has given a name."""

    @staticmethod
    def shop(dark=False, dx=0, size=drawn.SIZES[0], icon="cart", high=26):
        p = Page(size, dark, None if dark else "#ffffff")
        p.status_bar()
        p.text(24, 90, "Shop", 30, bold=True)
        p.icon(440 + dx, 90, icon, high)
        p.disc(60, 200, 44, "#ff9500")  # says nothing to MirrorHand
        p.pen.polygon([(v * p.k) for v in (50, 212, 60, 188, 70, 212, 64, 212, 60, 200, 56, 212)], "#ffffff")
        p.text(110, 200, "Open until seven")
        return p

    def unknown(self, m, page):
        """The number of the only icon without a name."""
        found = re.findall(r"(\d+) icon(?= \||$)", m.describe(photo(page), full=True), re.M)
        self.assertEqual(len(found), 1, m.describe(photo(page), full=True))
        return int(found[0])

    def lonely(self, **more):
        """A page with one icon that has no name."""
        p = Page(more.get("size", drawn.SIZES[0]), more.get("dark", False), None if more.get("dark") else "#ffffff")
        x, y = 250 + more.get("dx", 0), 300 + more.get("dy", 0)
        p.pen.line([v * p.k for v in (x - 14, y + 12, x - 4, y - 14, x + 2, y + 4, x + 8, y - 6, x + 14, y + 12)], p.ink, round(3.4 * p.k), "curve")
        p.text(30, 150, "Something to read", 24, bold=True)
        return p

    def test_a_name_stays_in_later_sessions(self):
        m = Memory()
        n = self.unknown(m, self.lonely())
        m.name(n, "Mountain")
        self.assertIn(f"{n} Mountain", m.describe(photo(self.lonely()), full=True))
        self.assertEqual(m.element(n).text, "Mountain")
        for later in (self.lonely(), self.lonely(dark=True), self.lonely(dx=7, dy=-3), self.lonely(size=(832, 1800)),
                      ImageEnhance.Brightness(self.lonely().picture).enhance(.6), ImageOps.invert(self.lonely().picture)):
            self.assertIn(" Mountain", Memory().describe(photo(later)))
        seen = Memory().see(photo(self.lonely()))
        self.assertIn("Mountain", seen.texts(), "steps find it by its name")

    def test_other_icons_do_not_get_it(self):
        m = Memory()
        m.name(self.unknown(m, self.lonely()), "Mountain")
        for i, name in enumerate(drawn.ICONS):
            p = Page(ground="#ffffff")
            p.text(30, 150, "Something to read", 24, bold=True)
            p.icon(250, 300, name, 24 + i % 9)
            self.assertNotIn("Mountain", Memory().describe(photo(p)), name)
        big = self.lonely().picture.resize((1998, 4320)).crop((700, 0, 1366, 1440))
        self.assertNotIn("Mountain", Memory().describe(photo(big)), "three times as large it is something else")

    def test_a_new_name_replaces_the_old_one(self):
        for name in ("Hill", "Mountain"):
            m = Memory()
            told = m.describe(photo(self.lonely()))
            m.name(int(re.search(r"(\d+) (icon|Hill)$", told)[1]), name)
        self.assertIn(" Mountain", Memory().describe(photo(self.lonely())))
        self.assertEqual([icon["name"] for icon in json.loads(self.icons.read_text("utf-8"))], ["Mountain"])

    def test_also_a_known_icon_can_get_another_name(self):
        p = Page(ground="#ffffff")
        p.text(30, 150, "Something to read", 24, bold=True)
        p.icon(250, 300, "heart", 30)
        m = Memory()
        m.name(numbers(m.describe(photo(p)))["heart"], "Favourites")
        self.assertIn(" Favourites", Memory().describe(photo(p)))
        screen = photo(p)
        labelled = tuple(replace(e, text="Loved") if e.text == "heart" else e for e in screen.elements)
        self.assertIn(" Loved", Memory().describe(replace(screen, elements=labelled)), "a label on the screen counts more than what was learned")

    def test_only_icons_can_be_named(self):
        m = Memory()
        told = numbers(m.describe(photo(drawn.settings())))
        for n in (told["Settings"], 500):
            with self.assertRaises(PhoneError) as caught:
                m.name(n, "x")
            self.assertEqual(caught.exception.code, "NO_ICON")
        self.assertFalse(self.icons.exists())

    def test_another_session_learns_it_at_once(self):
        a, b = Memory(), Memory()
        b.describe(photo(self.lonely()))
        a.name(self.unknown(a, self.lonely()), "Mountain")
        self.assertRegex(b.describe(photo(self.lonely())), r"^changed: \d+ Mountain$")

    def test_a_damaged_file(self):
        m = Memory()
        m.name(self.unknown(m, self.lonely()), "Mountain")
        good = json.loads(self.icons.read_text("utf-8"))[0]
        entries = [5, None, {}, {"name": "x"}, *({"name": "x", "size": 9, "look": look} for look in (7, "~", "", None)), {**good, "size": "?"}]
        for bad in ("{", "5", "{}", "null", '"abc"', json.dumps(entries)):
            self.icons.write_text(bad, "utf-8")
            self.assertIn("icon", Memory().describe(photo(self.lonely())), bad)
        self.icons.write_text(json.dumps([{"name": "x"}, good]), "utf-8")
        self.assertIn(" Mountain", Memory().describe(photo(self.lonely())), "the others still count")
        self.assertIn(" Mountain", m.describe(photo(self.lonely()), full=True))
        self.icons.write_text("{", "utf-8")
        self.assertIn(" Mountain", m.describe(photo(self.lonely()), full=True), "what this session knows does not get lost")
        self.icons.unlink()
        self.assertNotIn(" Mountain", Memory().describe(photo(self.lonely())))

    def test_many_names(self):
        m = Memory()
        n = self.unknown(m, self.lonely())
        other = {"name": "x", "was": "", "size": 500, "look": memory._pack(m._numbers[n].look)}
        store.save(memory.ICONS, [other] * (memory.MOST_ICONS + 20))
        m.name(n, "Mountain")
        self.assertEqual(len(json.loads(self.icons.read_text("utf-8"))), memory.MOST_ICONS)
        self.assertIn(" Mountain", Memory().describe(photo(self.lonely())))

    def test_a_screen_without_a_picture(self):
        m, icon = Memory(), Element("icon", 250, 300, 24, 24)
        told = m.describe(Screen((text(100, 100, "Mail"), icon), 1081))
        self.assertEqual(told, "1 Mail\n2 icon")
        with self.assertRaises(PhoneError):
            m.name(2, "x")
        even = Image.new("RGB", (666, 1440), "white")
        self.assertEqual(Memory().describe(Screen((icon, Element("icon", 499, 500, 2, 2)), 1081, even)), "1 icon\n2 icon")


if __name__ == "__main__":
    unittest.main()
