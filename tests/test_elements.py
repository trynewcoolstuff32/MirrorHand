# SPDX-License-Identifier: FSL-1.1-MIT
import itertools
import re
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import drawn
from drawn import ICONS, SIZES, Page

from mirrorhand import elements

DESIGNS = False, True


def look(page, read=drawn.read):
    return elements.find(page.picture, drawn.words(page.picture), read)[0]


def notes(page, *words):
    return elements.find(page.picture, [*drawn.words(page.picture), *words])[1]


def short(found):
    """[«kind text state»] without the clock."""
    return [" ".join(filter(None, (e.kind, e.text, e.state))) for e in found if e.y > 44]


def plain(text):
    return re.sub(r"[\W_]", "", text).lower()


def lost(words, found):
    """The words of the recognition below the status bar that stand in no element near them, and in no symbol either.

    Single letters do not count: a magnifier is read as Q, a ring as O. For «3°» recognition says 30, and for «H:0°» H:OO.
    """
    def says(e, text):
        number = plain(text)[:-1]
        return plain(text) in plain(e.text) or "°" in e.text and any(n in plain(e.text) for n in (number, number.translate(str.maketrans("oil", "011"))))

    out = []
    for x, y, w, h, text in words:
        x, y = x + w / 2, y + h / 2
        around = {e: 40 if e.kind == "icon" else 12 for e in found}  # the name of an app stands below its icon
        near = [e for e, far in around.items() if abs(e.y - y) < e.h / 2 + far and (e.kind == "switch" or abs(e.x - x) < e.w / 2 + far)]
        inside = [e for e in near if e.kind in ("icon", "switch", "image") and abs(e.x - x) <= e.w / 2 and abs(e.y - y) <= e.h / 2]
        if y > 46 and len(plain(text)) > 1 and not inside and not any(says(e, text) for e in near):
            out.append(text)
    return out


def at(found, x, y, far=16):
    return [e for e in found if abs(e.x - x) < far and abs(e.y - y) < far]


class Pages(unittest.TestCase):
    """Whole pages in both designs, read by the real recognition: nothing missing, nothing invented."""

    maxDiff = None

    def test_an_iphone_with_another_width_shows_the_same_larger(self):
        """iOS lays out in points. What stands at the right edge must still be there in units of the whole width."""
        for points in (440, 390, 375):
            size, larger = (666, 1440, points), 428 / points
            for draw in (drawn.settings, drawn.start, drawn.chat):
                with self.subTest(draw.__name__, points=points):
                    page = draw(size)
                    found, _ = elements.find(page.picture, drawn.words(page.picture), drawn.read, larger)
                    self.assertEqual(short(found), short(look(draw())))
                    self.assertTrue(at(found, 34 * larger, 80 * larger) if draw is not drawn.start else at(found, 500 - 30 * larger, 80 * larger))
            page = drawn.home(size, contrast=.4)
            found, _ = elements.find(page.picture, drawn.words(page.picture), drawn.read, larger)
            icons = [e for e in found if e.kind in ("icon", "frame", "image") and 60 < e.w / larger < 90 and abs(e.w - e.h) < 9]
            self.assertEqual(len(icons), 16, [(e.kind, e.text, round(e.w)) for e in found])

    def test_rows_with_values_and_switches_at_every_size(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    found = look(drawn.settings(size, dark))
                    self.assertEqual(short(found), [
                        "icon back", "text Settings", "button Edit",
                        "switch Airplane Mode off", "button Wi-Fi: Home network", "button Bluetooth: On", "switch Personal Hotspot on",
                        "text Other devices see this phone while the settings are open, and only then.",
                        "button Notifications", "button Battery: 87", "text Sign out"])
                    self.assertTrue(at(found, 250, 208)[0].w > 400, "the row counts, not only its text")
                    self.assertTrue(at(found, 428, 156), "a switch is where one taps")

    def test_tab_bar_with_the_active_tab(self):
        for dark in DESIGNS:
            for active, name in ((0, "Home"), (2, "Alerts")):
                with self.subTest(dark=dark, active=name):
                    found = short(look(drawn.start(dark=dark, selected=active)))
                    self.assertEqual(found[:3], ["text Today", "icon add", "text Good morning: Three things are due before noon today."])
                    self.assertEqual(found[3:], [f"icon {n}" + " selected" * (n == name) for n in ("Home", "Search", "Alerts", "Profile")])

    def test_messages_and_a_field(self):
        for dark in DESIGNS:
            with self.subTest(dark=dark):
                self.assertEqual(short(look(drawn.chat(dark=dark))), [
                    "icon back", "text Anna", "icon camera", "button Are you coming tonight?",
                    "text Yes, I will be there at seven. Shall I bring something to drink?", "icon add", "field Message", "icon microphone"])

    def test_only_the_dialog_counts_and_not_the_page_behind_it(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    self.assertEqual(short(look(drawn.dialog(size, dark))),
                                     ["text Delete this photo?", "text You cannot undo it.", "button Cancel", "button Delete"])

    def test_what_is_not_dimmed_is_not_left_out(self):
        for dark in DESIGNS:
            with self.subTest(dark=dark):
                page = drawn.dialog(dark=dark, dimmed=False)
                self.assertEqual(lost(drawn.words(page.picture), look(page)), [])

    def test_what_is_blurred_under_a_bar_does_not_count(self):
        for size in SIZES:
            for dark in (False, True):
                with self.subTest(size=size, dark=dark):
                    page, under = drawn.scrolled(size, dark)
                    found, _ = elements.find(page.picture, drawn.words(page.picture) + under, drawn.read)
                    self.assertEqual([e.text for e in found if e.y > 44 and e.kind != "icon"], ["Settings", "Bluetooth: On", *drawn.LIST[3:17], "Find"])
                    self.assertEqual([e for e in found if e.kind == "switch" or e.kind == "icon" and e.text != "search"], [])

    def test_what_is_sharp_under_a_bar_counts(self):
        for size in SIZES:
            with self.subTest(size=size):
                page, _ = drawn.scrolled(size, soft=0)
                words = drawn.words(page.picture)
                self.assertIn("Wi-Fi", [w[4] for w in words])
                found = look(page)
                self.assertEqual(lost(words, found), [])
                self.assertEqual([e.state for e in found if e.kind == "switch" and abs(e.y - 64) < 4], ["on"])

    def test_a_picture_that_is_soft_as_a_whole_loses_nothing(self):
        """Then softness says nothing about the edges."""
        for size in SIZES:
            with self.subTest(size=size):
                page, _ = drawn.scrolled(size, soft=0)
                words = drawn.words(page.picture)
                soft = page.picture.filter(ImageFilter.GaussianBlur(1.5 * page.k))
                self.assertEqual(lost(words, elements.find(soft, words)[0]), [])

    BEHIND = ("", .9), ("large title", .6), ("title", .5), ("list", .3), ("photo", .6), ("photo", .3), ("app", .7), ("app", .4), ("bright", .5), ("colours", .5)

    def test_the_round_button_in_the_corner_is_always_back(self):
        """The most important button of all. As soon as a page is scrolled a little, something else lies under its glass."""
        kinds = *((size, 81) for size in SIZES), ((666, 1440, 402), 97), ((640, 1138, 375), 49)  # with a notch, an island, a home button
        for (size, y), dark, (behind, share) in itertools.product(kinds, DESIGNS, self.BEHIND):
            with self.subTest(size=size, dark=dark, behind=behind, share=share):
                larger = 428 / size[2] if len(size) > 2 else 1
                page = drawn.with_corner_button(size, dark, behind, share, y=y)
                found = elements.find(page.picture, drawn.words(page.picture), drawn.read, larger)[0]
                self.assertEqual([(e.kind, e.text) for e in at(found, 49 * larger, y * larger, 9)], [("icon", "back")])

    def test_another_round_button_in_the_corner_is_not_back(self):
        for icon, dark, (behind, share) in itertools.product(("close", "add", "more", "menu", "forward"), DESIGNS, self.BEHIND):
            with self.subTest(icon=icon, dark=dark, behind=behind, share=share):
                page = drawn.with_corner_button(dark=dark, behind=behind, share=share, icon=icon)
                self.assertNotIn("back", [e.text for e in elements.find(page.picture, [])[0]])

    def test_the_field_of_a_chat_on_every_iphone(self):
        """guard.py must know that Enter sends here. On some widths the microphone touches the edge of its field in the cells."""
        for points in (440, 430, 428, 420, 414, 402, 393, 390, 375):
            for dark in DESIGNS:
                for size in SIZES if points == 402 else SIZES[:1]:
                    with self.subTest(points=points, dark=dark, size=size):
                        page = drawn.chat((*size, points), dark)
                        found = short(elements.find(page.picture, drawn.words(page.picture), drawn.read, 428 / points)[0])
                        wanted = ["icon add", "field Message", "icon microphone"]
                        self.assertEqual([f for f in found if f in wanted], wanted)

    def test_a_line_that_a_bar_cuts_off_is_left_out(self):
        """Half a line under the glass of Safari looks like an entry of its own, «24 Entry number»."""
        for size, dark, small in itertools.product(SIZES, DESIGNS, (False, True)):
            for shift in (4, 13, 22, 31, 40, 58):
                with self.subTest(size=size, dark=dark, small=small, shift=shift):
                    page, free, cut = drawn.article(size, dark, shift, small)
                    found, said = elements.find(page.picture, drawn.words(page.picture), drawn.read)
                    texts = [e.text for e in found if e.y > 44]
                    self.assertEqual([t for t in free if t not in texts], [], "what can be read is there")
                    known = [f"{goods} from the corner shop" for goods in drawn.GOODS if f"{goods} from the corner shop" not in cut]
                    self.assertEqual(sorted(t for t in texts if t not in known), ["example.com"] if small else ["back", "example.com", "more"])
                    self.assertIn(said, [(elements.MORE,)] if small else [(elements.MORE,), ()])

    def test_an_address_at_the_lower_edge_of_a_page_covers_nothing(self):
        for dark in DESIGNS:
            page = Page(dark=dark)
            for i, text in enumerate(("Corner shop of the old town", "Open from Monday to Friday", "example.com")):
                page.text(250, page.height - 104 + i * 26, text, 16, anchor="mm")
            self.assertEqual(" ".join(e.text for e in look(page)), "Corner shop of the old town Open from Monday to Friday example.com")
            self.assertEqual(notes(page), ())

    def test_a_card_is_no_dialog(self):
        """Even if it is the brightest thing on the page, or as narrow as a dialog."""
        for size in SIZES:
            for dark in DESIGNS:
                for bright in DESIGNS:
                    for wide in DESIGNS:
                        with self.subTest(size=size, dark=dark, bright=bright, wide=wide):
                            page = drawn.privacy(size, dark, bright, wide)
                            found = look(page)
                            self.assertEqual(lost(drawn.words(page.picture), found), [])
                            self.assertEqual(len(at([e for e in found if e.text == "back" and e.kind == "icon"], 49, 80)), int(bright))

    def test_a_keyboard_is_one_element(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    found = look(drawn.note(size, dark))
                    self.assertEqual(short(found), ["icon back", "text New note", "button Done", "text Milk, bread and apples", "image keyboard"])
                    self.assertAlmostEqual(found[-1].box[1], 750 * size[1] / size[0] * 500 / 1081, delta=12)

    def test_every_photo_of_a_library_can_be_touched(self):
        for size in SIZES:
            for kind in (dict(), dict(dark=True, across=5), dict(picker=True, across=4), dict(picker=True, dark=True, gap=1.3)):
                with self.subTest(size=size, **kind):
                    page, whole = drawn.photos(size, **kind)
                    found = look(page)
                    self.assertEqual([[e.kind for e in at(found, x, y, 6)] for x, y in whole], [["image"]] * len(whole))
                    tabs = [e.text for e in found if e.kind != "image" and e.y > page.height - 110]
                    self.assertEqual(tabs, [] if "picker" in kind else ["Library", "Albums", "Search"])
                    self.assertEqual([e.text for e in found if e.kind == "icon"], [] if "picker" in kind else ["more"])

    def test_buttons_on_a_film(self):
        """The film is restless, and its parts look like symbols. The small button in the corner stands on a disc."""
        for size in SIZES:
            for seed in range(3, 11):
                with self.subTest(size=size, seed=seed):
                    icons = [e.text for e in look(drawn.video(size, seed=seed)) if e.kind == "icon"]
                    self.assertEqual(sorted(icons), ["close", "download", "heart", "play", "share"])

    def test_a_month_is_no_keyboard(self):
        for size in SIZES:
            for step in (50, 58, 62):  # the width of a key is 50
                with self.subTest(size=size, step=step):
                    found = look(drawn.date(size, step=step))
                    self.assertEqual([e for e in found if e.text == "keyboard"], [])
                    for day in range(1, 32):
                        x, y = 250 + ((day + 3) % 7 - 3) * step, size[1] / size[0] * 500 - 336 + (day + 3) // 7 * 56
                        self.assertEqual([e.text for e in at(found, x, y, 14)], [str(day)])

    def test_keys_of_a_calculator(self):
        for size in SIZES:
            with self.subTest(size=size):
                found = [e.text for e in look(drawn.calculator(size)) if e.y > 400]
                self.assertEqual(found, ["C", "±", "%", "÷", "7", "8", "9", "×", "4", "5", "6", "-", "1", "2", "3", "+", "+", "0", ".", "="])

    def test_the_menu_over_a_marked_text(self):
        """Copy, Find Selection, Translate: each one can be touched on its own."""
        for dark in DESIGNS:
            with self.subTest(dark=dark):
                page = Page(dark=dark)
                for y in (140, 174, 208, 330, 364, 398):
                    page.text(36, y, "A line of this text that somebody has marked")
                page.box(60, 244, 440, 288, "#2c2c2e" if dark else "#ffffff", 22)
                for x, text in ((116, "Copy"), (248, "Find Selection"), (378, "Translate")):
                    page.text(x, 266, text, 18, anchor="mm")
                for x in (170, 324):
                    page.box(x, 256, x + 1, 276, page.rule)
                found = [e for e in look(page) if abs(e.y - 266) < 12]
                self.assertEqual([e.text for e in found], ["Copy", "Find Selection", "Translate"])
                self.assertLess(max(abs(e.x - x) for e, x in zip(found, (116, 248, 378), strict=True)), 6)

    def test_an_unknown_key_of_a_calculator_stays_unknown(self):
        """A wrong key is worse than one without a name."""
        page = drawn.calculator()
        page.disc(68, 460, 106, "#a5a5a5")
        page.pen.polygon([(x * page.k, y * page.k) for x, y in ((68, 450), (80, 470), (56, 470))], "#000000")
        self.assertEqual([(e.kind, e.text) for e in look(page) if abs(e.x - 68) < 9 and abs(e.y - 460) < 9], [("icon", "")])

    def test_fields(self):
        for dark in DESIGNS:
            with self.subTest(dark=dark):
                self.assertEqual(short(look(drawn.browser(dark=dark))), [
                    "field Search in all chats", "button Cancel", "icon back", "field example.com", "icon refresh", "icon more"])


    def test_a_link_in_a_longer_text_has_its_own_place(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    found = look(drawn.privacy(size, dark))
                    link = [e for e in found if "More" in e.text]
                    self.assertEqual([(e.kind, e.text[:15]) for e in link], [("button", "More about this")])
                    self.assertTrue(at(link, 235, 385, 20), link)
                    self.assertTrue(any(e.text.startswith("Decide which apps") and e.text.endswith("manage the protections.") for e in found))


    def test_temperatures(self):
        """The recognition overlooks single digits, and takes the small ring behind them for a zero: 30 instead of 3° would be a wrong answer."""
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    found = look(drawn.weather(size, dark))
                    for i, (place, now, *_) in enumerate(drawn.PLACES):
                        self.assertEqual([(e.kind, e.text) for e in at(found, 436, 162 + i * 130, 24)], [("text", f"{now}°")])
                        self.assertEqual([(e.kind, e.text) for e in at(found, 62, 154 + i * 130, 12)], [("text", place)])
                    self.assertEqual(len([e for e in found if e.y > 44]), 2 + 4 * len(drawn.PLACES))
            for now in ("3", "-4", "0", "7", "12", "28", "30"):
                with self.subTest(size=size, now=now):
                    self.assertEqual(short(look(drawn.forecast(size, now))), ["text Bern", f"text {now}°", "text Cloudy"])

    def test_round_numbers_are_no_temperatures(self):
        for size in SIZES:
            p, texts = Page(size), ("10", "20", "50", "100", "2000", "10:30", "20 km", "Room 30")
            for i, text in enumerate(texts):
                p.text(40, 100 + i * 60, text, 18 + i * 2)
            self.assertNotIn("°", " ".join(e.text for e in look(p)))


class Notes(unittest.TestCase):
    """What the elements do not say: something is left out, or goes on below. A note that is wrong costs a step, so it needs proof."""

    MORE = "more below",

    @staticmethod
    def page(size, dark, rows, line=True, under=()):
        """A list with a number of rows, the line that leads home, and texts at places counted from the lower edge."""
        p = Page(size, dark)
        p.status_bar()
        p.bar("Settings")
        p.rows(130, [(name, None) for name in drawn.LIST[:rows]])
        for y, x, words in under:
            p.text(x, p.height - y, words, 17, p.grey)
        if line:
            p.box(158, p.height - 17, 342, p.height - 10, p.ink, 3)
        return p

    @staticmethod
    def floating(p, inset):
        """The tabs of iOS 26 on a bar that leaves the page visible all around it."""
        p.box(inset, p.height - inset - 78, 500 - inset, p.height - inset, "#2c2c2e" if p.dark else "#ffffff", 39)
        for i, (icon, name) in enumerate((("home", "Home"), ("search", "Search"), ("person", "Profile"))):
            p.icon(110 + i * 140, p.height - inset - 48, icon, 28)
            p.text(110 + i * 140, p.height - inset - 17, name, 13, anchor="mm")
        return p

    def test_a_page_that_goes_on(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    self.assertEqual(notes(self.page(size, dark, 19)), self.MORE, "a card that the edge cuts")
                    self.assertEqual(notes(self.page(size, dark, 19, line=False)), self.MORE)
                    self.assertEqual(notes(drawn.scrolled(size, dark)[0]), self.MORE, "a card that runs into the field above it")
                    self.assertEqual(notes(drawn.scrolled(size, dark, 0)[0]), self.MORE)
                    page, under = drawn.scrolled(size, dark)
                    self.assertEqual(notes(page, *under), self.MORE)
                    self.assertEqual(notes(drawn.photos(size, dark)[0]), self.MORE, "photos that the edge cuts")
                    self.assertEqual(notes(drawn.photos(size, dark, 4, picker=True)[0]), self.MORE)

    def test_the_end_of_a_page_and_one_that_shows_nothing_of_the_kind(self):
        for size in SIZES:
            for dark in DESIGNS:
                for draw in (drawn.settings, drawn.start, drawn.chat, drawn.privacy, drawn.weather, drawn.date, drawn.browser, drawn.todo, drawn.search):
                    with self.subTest(size=size, dark=dark, page=draw.__name__):
                        self.assertEqual(notes(draw(size, dark)), ())
                for rows in (5, 16):
                    for line in DESIGNS:
                        with self.subTest(size=size, dark=dark, rows=rows, line=line):
                            self.assertEqual(notes(self.page(size, dark, rows, line)), ())
                for inset in (24, 27, 31):
                    with self.subTest(size=size, dark=dark, inset=inset):
                        self.assertEqual(notes(self.floating(self.page(size, dark, 5), inset)), ())
            for page in (drawn.note(size), drawn.calculator(size), drawn.home(size), drawn.home(size, 5, 0), drawn.video(size), drawn.forecast(size)):
                self.assertEqual(notes(page), ())

    def test_text_below_a_field_at_the_lower_edge(self):
        for size in SIZES:
            for dark in DESIGNS:
                for typed in ("", "wea"):
                    with self.subTest(size=size, dark=dark, typed=typed):
                        page = drawn.search(size, dark, ("Weather",), typed=typed, offer=" — Open")
                        self.assertEqual(notes(page), ())
                        page.text(28, page.height - 32, "Websites", 17, page.grey)
                        page.text(380, page.height - 32, "Show more", 17, page.grey)
                        self.assertEqual(notes(page), self.MORE)

    def test_a_dialog(self):
        for size in SIZES:
            for dark in DESIGNS:
                with self.subTest(size=size, dark=dark):
                    self.assertEqual(notes(drawn.dialog(size, dark)), ("dialog in front; the page behind is left out",))
                    self.assertEqual(notes(drawn.dialog(size, dark, dimmed=False)), ())

    def test_an_iphone_with_a_home_button_and_landscape(self):
        """There the page and its tabs reach down to the edge, and what is cut there cannot be told from what ends there."""
        for size in ((750, 1334), (1440, 666)):
            p = Page(size)
            p.height = 500 * size[1] / size[0]
            p.rows(60, [(name, None) for name in drawn.LIST[:14]], 45)
            self.assertEqual(notes(p), ())


class NothingGetsLost(unittest.TestCase):
    """The worst error is an element that is left out without a word: nobody can know that something is missing."""

    PAGES = (drawn.settings, drawn.start, drawn.chat, drawn.browser, drawn.todo, drawn.privacy, drawn.weather)

    def test_everything_that_was_read_stands_in_an_element(self):
        for draw in self.PAGES:
            for size in SIZES:
                for dark in DESIGNS:
                    with self.subTest(page=draw.__name__, size=size, dark=dark):
                        page = draw(size, dark)
                        self.assertEqual(lost(drawn.words(page.picture), look(page)), [])

    def test_wherever_a_word_stands(self):
        """Words at places where no page would have them: on edges, on symbols, above and next to each other."""
        random = np.random.default_rng(7)
        for draw in self.PAGES:
            page = draw(dark=bool(random.integers(2)))
            for _ in range(6):
                words = []
                for i in range(25):
                    text, high = f"{'Qwertzuiop'[i % 10]}abc{i}", random.uniform(9, 36)
                    words.append((*random.uniform((0, 50), (340, 1030)), len(text) * high * random.uniform(.5, .9), high, text))
                with self.subTest(page=draw.__name__):
                    self.assertEqual(lost(words, elements.find(page.picture, words)[0]), [])


class Choices(unittest.TestCase):
    """What can be ticked, and what is chosen."""

    def test_boxes_and_circles_to_tick(self):
        for size in SIZES:
            for dark in DESIGNS:
                for shape in DESIGNS:
                    with self.subTest(size=size, dark=dark, round=shape):
                        found = look(drawn.todo(size, dark, shape))
                        self.assertEqual(short(found), [
                            "icon back", "text Groceries", "icon add", "icon checkbox off", "text Bread", "icon checkbox on",
                            "text Milk and butter for the cake", "icon checkbox off", "text Six apples", "icon checkbox off", "text Coffee"])
                        self.assertTrue(at(found, 50, 146, 4))

    def test_a_check_mark_says_which_row_is_chosen(self):
        for dark in DESIGNS:
            for behind in DESIGNS:
                with self.subTest(dark=dark, behind=behind):
                    p = Page(dark=dark)
                    p.box(16, 100, 484, 256, p.surface, 12)
                    for i, name in enumerate(("English", "German", "French")):
                        p.text(36 if behind else 70, 126 + i * 52, name)
                    p.icon(456 if behind else 46, 178, "check", 22, p.tint)
                    found = [(e.text, e.state) for e in look(p)]
                    self.assertEqual(found, [("English", ""), ("German", "selected"), ("French", "")])

    def test_the_small_ticks_of_a_message_say_nothing(self):
        p = Page(ground="#ffffff")
        p.box(250, 200, 484, 270, "#0a7cff", 20)
        p.text(266, 224, "See you at seven", 20, "#ffffff")
        p.text(420, 252, "18:04", 13, "#d0e4ff")
        p.icon(464, 252, "check", 12, "#d0e4ff")
        self.assertEqual({e.state for e in look(p)}, {""})


class HomeScreen(unittest.TestCase):
    """Icons on a photo. It hides some of their edges and, if it is a restless one, spoils some of their names."""

    PLACES = [(250 + (i % 4 - 1.5) * 115, 110 + i // 4 * 124) for i in range(12)]

    def test_every_app_with_its_name(self):
        for size, seed, contrast in ((SIZES[0], 1, .3), (SIZES[0], 2, .5), (SIZES[1], 3, .4), (SIZES[2], 4, .4)):
            with self.subTest(size=size, seed=seed, contrast=contrast):
                found = [e for e in look(drawn.home(size, seed, contrast)) if e.y > 44]
                self.assertEqual({e.kind for e in found}, {"icon"})
                self.assertEqual([len(at(found, x, y)) for x, y in self.PLACES], [1] * 12)
                self.assertEqual(len(found), 16, "twelve apps, four in the dock, nothing else")
                self.assertTrue(all(70 < e.w < 90 and 70 < e.h < 90 for e in found), [(e.text, e.w, e.h) for e in found])
                self.assertGreater(len({e.text for e in found} & {name for name, *_ in drawn.APPS}), 9)

    def test_on_a_restless_photo_the_places_are_still_right(self):
        for seed in (5, 6):
            found = [e for e in look(drawn.home(seed=seed, contrast=1.0)) if e.y > 44]
            self.assertEqual([len(at(found, x, y)) for x, y in self.PLACES], [1] * 12)

    def test_free_places_stay_free(self):
        found = [e for e in look(drawn.home(seed=5, contrast=.4, apps=drawn.APPS[:9], dock=3)) if e.y > 44]
        self.assertEqual([len(at(found, x, y)) for x, y in self.PLACES], [1] * 9 + [0] * 3)
        self.assertEqual([len(at(found, x, drawn.home().height - 90)) for x in (135, 250, 365)], [1] * 3)
        self.assertEqual(len(found), 12)


class Switches(unittest.TestCase):
    def test_every_form_design_and_state(self):
        for form in drawn.SWITCHES:
            for dark in DESIGNS:
                for size in SIZES:
                    for card in DESIGNS:  # on a card, and on the plain page
                        with self.subTest(form=form, dark=dark, size=size, card=card):
                            p = Page(size, dark, None if dark or card else "#ffffff")
                            if card:
                                p.box(16, 100, 484, 520, p.surface, 12)
                            for i in range(8):
                                p.text(36, 130 + i * 50, f"Option {'abcdefgh'[i]}{'abcdefgh'[i]}")
                                p.switch(130 + i * 50 + i * 3 % 8 / 8, bool(i % 3), form, 464 - i * 5 % 8 / 8)  # not always on whole pixels
                            found = [e for e in look(p) if e.kind == "switch"]
                            self.assertEqual([e.state for e in found], ["on" if i % 3 else "off" for i in range(8)])
                            self.assertEqual([e.text[:6] for e in found], ["Option"] * 8)

    def test_a_switch_in_the_ring_of_full_keyboard_access(self):
        """The ring lies close around the row. Whoever turns this setting off meets exactly this switch."""
        for (form, high), dark, size, on, line in itertools.product((("iOS 26", 61), ("iOS 18", 52)), DESIGNS, SIZES, (True, False), (2, 3)):
            with self.subTest(form=form, dark=dark, size=size, on=on, line=line):
                p = Page(size, dark)
                for y, name in (150, "Full Keyboard Access"), (150 + high, "Commands"):
                    p.text(40, y, name)
                p.switch(150, on, form, 464)
                p.box(20, 150 - high / 2, 480, 150 + high / 2, None, 24, "#0a7aff", line)
                found = [e for e in look(p) if e.y > 100]
                self.assertEqual([(e.kind, e.text, e.state) for e in found], [("switch", "Full Keyboard Access", "on" if on else "off"),
                                                                              ("text", "Commands", "")])
                self.assertTrue(at(found, 430, 150))

    def test_a_ring_around_something_else_has_no_switch(self):
        for dark, high in itertools.product(DESIGNS, (36, 52, 61, 110)):
            p = Page(dark=dark)
            p.text(40, 150, "Commands")
            p.box(400, 150 - 13, 460, 150 + 13, "#0a7aff", 13)  # a pill without a knob
            p.text(430, 150, "New", 14, "#ffffff", anchor="mm")
            p.box(20, 150 - high / 2, 480, 150 + high / 2, None, 18, "#0a7aff", 3)
            self.assertEqual([e for e in look(p) if e.kind == "switch"], [], (dark, high))

    def test_other_pills_are_no_switches(self):
        p = Page()
        for i, (fill, letters) in enumerate((("#34c759", "On"), ("#e9e9eb", "Off"), ("#007aff", ""), ("#d8d8dc", ""))):
            p.box(200, 100 + i * 80, 274, 134 + i * 80, fill, 17)
            p.text(237, 117 + i * 80, letters, 16, "#ffffff" if i % 2 == 0 else "#000000", anchor="mm")
        p.box(200, 500, 274, 534, "#ffffff", 4)  # a card with a grey half
        p.box(237, 500, 274, 534, "#d8d8dc", 4)
        self.assertEqual([e for e in look(p) if e.kind == "switch"], [])


class Icons(unittest.TestCase):
    def grid(self, page, draw):
        """How many of the 27 icons get their name; a wrong one fails at once."""
        for i, name in enumerate(ICONS):
            draw(70 + i % 5 * 90, 120 + i // 5 * 90, name)
        found, right = look(page), 0
        for i, name in enumerate(ICONS):
            hits = at(found, 70 + i % 5 * 90, 120 + i // 5 * 90)
            self.assertEqual([h.kind for h in hits], ["icon"], name)
            self.assertIn(hits[0].text, (name, ""))
            right += bool(hits[0].text)
        self.assertEqual(len([e for e in found if e.y > 44]), len(ICONS), "nothing invented")
        return right

    def test_names(self):
        for size in SIZES:
            for dark in DESIGNS:
                for high in (22, 26, 32):
                    with self.subTest(size=size, dark=dark, high=high):
                        p = Page(size, dark)
                        self.assertGreaterEqual(self.grid(p, lambda x, y, name, p=p, high=high: p.icon(x, y, name, high)), 23)

    def test_in_circles_and_on_colours(self):
        for dark in DESIGNS:
            for ground, ink in (("#007aff", "#ffffff"), ("#3a3a3c" if dark else "#ffffff", None), ("#ffd60a", "#000000")):
                with self.subTest(dark=dark, ground=ground):
                    p = Page(dark=dark)
                    self.assertGreaterEqual(self.grid(p, lambda x, y, name, p=p, g=ground, i=ink: p.disc(x, y, 52, g, name, i)), 18)

    def test_an_icon_with_a_badge_stays_an_icon(self):
        p = Page(dark=True)
        p.icon(250, 300, "bell", 30)
        p.disc(260, 290, 12, "#ff3b30")
        found = look(p)
        self.assertEqual([e.kind for e in found], ["icon"])
        self.assertIn(found[0].text, ("bell", ""))


class SecondLook(unittest.TestCase):
    """The recognition overlooks single digits. They are read again, but only if there is something to read."""

    def test_nothing_is_read_twice_on_a_page_without_doubt(self):
        def never(sheet):
            self.fail(f"read again: {sheet.size}")

        for page in (drawn.settings(), drawn.start(), drawn.chat(), drawn.browser()):
            look(page, never)

    def test_without_it_the_rest_is_still_found(self):
        found = look(drawn.calculator(), None)
        self.assertTrue({"÷", "close", "add", "%"} <= {e.text for e in found})

    def test_what_the_recognition_says_is_checked(self):
        for answer in ([], [(0, 0, 5, 5, "x")], [(9000, 9000, 5, 5, "777")], [(45, 45, 400, 20, "abc")], [(45, 45, 10, 20, "")]):
            found = [e for e in look(drawn.calculator(), lambda sheet, answer=answer: answer) if e.y > 400]
            self.assertEqual({e.kind for e in found}, {"icon"}, answer)


class Awkward(unittest.TestCase):
    """What must not break it."""

    def test_empty_and_tiny_pictures(self):
        for picture in (Image.new("RGB", (666, 1440)), Image.new("RGB", (500, 1080), "white"), Image.new("L", (500, 1080), 7), Image.new("RGBA", (300, 700)),
                        Image.new("RGB", (40, 90), "red"), Image.new("RGB", (1, 1)), Image.new("RGB", (2000, 30))):
            self.assertEqual(elements.find(picture, [], drawn.read), ((), ()))

    def test_noise_everywhere(self):
        points = np.random.default_rng(1).integers(0, 256, (1440, 666, 3), np.uint8)
        found, notes = elements.find(Image.fromarray(points), [])
        self.assertLess(len(found), 5)
        self.assertEqual(notes, ())

    def test_strange_texts(self):
        picture = drawn.settings().picture
        for text in ("", " ", "\n", "…", "🙂", "\x00", "A" * 5000, "١٢٣", "漢字 かな"):
            for box in ((36, 150, 90, 15), (-50, -50, 20, 20), (490, 1070, 600, 600), (0, 0, 0, 0), (100, 100, .1, 900)):
                for e in elements.find(picture, [(*box, text)])[0]:
                    self.assertTrue(all(np.isfinite(v) for v in e.box))

    def test_landscape(self):
        p = Page((1440, 666), True)
        p.k, p.height = 666 / 500, 500
        p.text(90, 60, "Now playing", 24)
        p.icon(540, 250, "play", 60)
        found = look(p)
        self.assertEqual([(e.kind, e.text) for e in found], [("text", "Now playing"), ("icon", "play")])
        self.assertAlmostEqual(found[1].x, 540 * 666 / 1440, delta=4)
        self.assertAlmostEqual(found[1].y, 250 * 666 / 1440, delta=4)


if __name__ == "__main__":
    unittest.main()
