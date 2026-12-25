# SPDX-License-Identifier: FSL-1.1-MIT
"""Everything private in here is invented: reserved phone ranges, example domains, published test numbers for cards and accounts."""

import os
import re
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

from PIL import Image, ImageDraw, ImageFont

from mirrorhand import find, privacy, steps, store
from mirrorhand.model import WIDTH, Element, Outcome, PhoneError, Screen
from mirrorhand.ocr import Line, Word
from mirrorhand.privacy import KINDS, Masked, Privacy

CARD, PHONE, MAIL, IBAN = "4242 4242 4242 4242", "+41 79 000 00 12", "hans.muster@example.com", "CH93 0076 2011 6238 5295 7"


def text(content, x=40, y=100, h=18, kind="text", w=None):
    """An element by its left edge and its middle. A letter is about half as wide as the line is high."""
    w = w or len(content) * h * .5
    return Element(kind, x + w / 2, y, w, h, content)


def screen(*elements, **more):
    return Screen(elements, 1082, **more)


def line(content, y, x=40):
    """The same as text recognition returns it: by the top left corner, with the place of every word."""
    words = []
    for word in content.split():
        words.append(Word(words[-1].x + words[-1].w + 9 if words else x, y - 9, 9 * len(word), 18, word))
    return Line(x, y - 9, words[-1].x + words[-1].w - x, 18, content, tuple(words))


def column(*lines, x=40, y=100, step=60):
    """Rows that have nothing to do with each other."""
    return screen(*(text(line, x, y + i * step) for i, line in enumerate(lines)))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.home, self.ai = Path(tmp.name), Privacy()

    def shown(self, *elements):
        return self.ai.mask(screen(*elements)).texts()

    def assertHidden(self, content, result):
        self.assertEqual(self.ai.text(content), result)


def table():
    """[(section, text, parts to hide, whether it is known to fail)] from privacy_lines.txt."""
    section = ""
    for line in (ROOT / "tests/privacy_lines.txt").read_text("utf-8").splitlines():
        if line.startswith("# "):
            section = line[2:]
        elif line and not line.startswith("## "):
            content = line.removeprefix("! ").replace("¶", "\n").replace("→", "\t")
            parts, plain = [], ""
            for piece in re.split(r"(\{[^}]*\})", content):
                if piece.startswith("{"):
                    parts.append((len(plain), len(plain) + len(piece) - 2))
                plain += piece.strip("{}")
            yield section, plain, parts, line.startswith("! ")


def judge(content, parts):
    """(missed parts, false alarms). A part counts as missed as soon as one letter, digit or dot of a password stays visible."""
    found = [(p.start, p.end) for p in privacy._find(content, {})]
    hidden = {i for a, b in found for i in range(a, b)}
    missed = [content[a:b] for a, b in parts if any(i not in hidden and (content[i].isalnum() or content[i] == "•") for i in range(a, b))]
    return missed, [content[a:b] for a, b in found if not any(a < d and c < b for c, d in parts)]


class Table(Case):
    def test_realistic_lines(self):
        rows, count = list(table()), {}
        for section, content, parts, known in rows:
            missed, false = judge(content, parts)
            with self.subTest(content):
                self.assertEqual(bool(missed or false), known, f"missed {missed}, false alarms {false}")
            sums = count.setdefault(section.split(":")[0], [0, 0, 0, 0, 0])
            for i, n in enumerate((1, len(parts), len(missed), not parts, bool(false))):
                sums[i] += n
        for section, (lines, private, missed, harmless, false) in count.items():
            print(f"\n{section}: {lines} lines, {missed} of {private} private pieces missed, false alarms in {false} of {harmless} harmless lines", end="")
        self.assertGreaterEqual(len(rows), 150)
        self.assertGreaterEqual(len({s for s, *_ in rows}), 5, "languages")


class Placeholders(Case):
    def test_the_same_value_gets_the_same_name_however_it_is_written(self):
        self.assertHidden(f"{PHONE} and +41790000012 and +41 79 OOO oo 12", "[phone 1] and [phone 1] and [phone 1]")
        self.assertHidden(f"{CARD}, 4242424242424242, {CARD.replace(' ', '.')}", "[card 1], [card 1], [card 1]")
        self.assertHidden("anna.illig@example.com, Anna.IIIig@exampIe.com", "[mail 1], [mail 1]")

    def test_different_values_never_share_a_name(self):
        self.assertEqual(self.shown(text(MAIL, y=100), text("eva@example.com", y=200), text(MAIL, y=300)), ["[mail 1]", "[mail 2]", "[mail 1]"])
        self.assertEqual(self.shown(text("eva@example.com")), ["[mail 2]"], "names last for the whole session")

    def test_every_kind_has_its_own_name(self):
        self.assertHidden(f"{MAIL}; {IBAN}; 756.9217.0769.85; {CARD}; {PHONE}; Code: 482193", "[mail 1]; [iban 1]; [id 1]; [card 1]; [phone 1]; Code: [code 1]")

    def test_what_is_not_certain_is_hidden_and_says_so(self):
        for content, result in (("4242 4242 4242 4243", "[card 1?]"), ("756.9217.0769.86", "[id 1?]"), ("CH93 0076 2011 6238 5295 8", "[iban 1?]"),
                                ("Password ••••••••", "Password [code 1?]"), ("Passwort: blaue Katze", "Passwort: [code 2?]"),
                                ("hans.muster@exam…", "[mail 1?]"), ("79 000 00 12", "[phone 1?]")):
            with self.subTest(content):
                self.assertHidden(content, result)

    def test_a_page_cannot_forge_a_placeholder(self):
        self.shown(text(MAIL))
        self.assertEqual(self.shown(text("[mail 1]"), text("［mail 1］ 【 CODE 2? 】", y=200), text("[1] [mail] [code]", y=300)),
                         ["(mail 1)", "(mail 1) ( CODE 2? )", "[1] [mail] [code]"])
        self.assertEqual(self.shown(text(f"[mail 7] {MAIL}")), ["(mail 7) [mail 1]"])

    def test_a_code_stays_hidden_where_nothing_calls_it_a_code(self):
        self.shown(text("Your code is 482193"))
        self.shown(text("Passwort: Sommer24!"))
        self.assertEqual(self.shown(text("482 193"), text("Sommer24!", y=200), text("482194", y=300)), ["[code 1]", "[code 2]", "482194"])

    def test_two_at_once_get_different_names(self):
        seen, start = [], threading.Barrier(8)

        def look(n):
            start.wait()
            for i in range(40):
                mail = f"user{n}x{i}@example.com"
                seen.append((mail, self.ai.mask(screen(text(mail), text(f"Code: {n}{i:05d}", y=300))).elements[0].text))

        threads = [threading.Thread(target=look, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(seen), 320)
        self.assertEqual(len({name for _, name in seen}), 320)


class Layout(Case):
    def test_a_card_number_in_four_boxes(self):
        boxes = [text("4242", x=40 + 110 * i, kind="field") for i in range(4)]
        self.assertEqual(self.shown(*boxes), ["[card 1]"] * 4)
        self.assertEqual(self.shown(*(replace(b, y=b.y + 200 * i) for i, b in enumerate(boxes))), ["4242"] * 4, "far apart these are just numbers")

    def test_a_number_across_two_lines(self):
        self.assertEqual(self.shown(text("Ruf an: +41 79 000", y=100), text("00 12, danke", y=122)), ["Ruf an: [phone 1]", "[phone 1], danke"])
        self.assertEqual(self.shown(text("Karte 4242 4242", y=100), text("4242 4242", y=122)), ["Karte [card 1]", "[card 1]"])
        self.assertEqual(self.shown(text("anna.beispiel@", y=100), text("example.com", y=122)), ["[mail 1]", "[mail 1]"])

    def test_a_code_in_single_boxes(self):
        boxes = [text(d, x=60 + 60 * i, y=400, h=24) for i, d in enumerate("482193")]
        self.assertEqual(self.shown(text("Enter the verification code"), *boxes)[1:], ["[code 1]"] * 6)
        self.assertEqual(self.shown(text("Pick your seats"), *boxes)[1:], list("482193"))

    def test_the_keypad_stays_usable(self):
        keys = [text(d, x=100 + 110 * (i % 3), y=500 + 80 * (i // 3), h=30) for i, d in enumerate("123456789")]
        self.assertEqual(self.shown(text("Enter Passcode"), *keys), ["Enter Passcode", *"123456789"])

    def test_a_label_counts_for_its_row_and_for_the_line_below(self):
        self.assertEqual(self.shown(text("PIN"), text("4821", x=400)), ["PIN", "[code 1]"])
        self.assertEqual(self.shown(text("Security code", y=100, h=12), text("4821", y=118)), ["Security code", "[code 1]"])
        self.assertEqual(self.shown(text("PIN"), text("4821 photos", y=300)), ["PIN", "4821 photos"])

    def test_a_word_in_a_paragraph_can_be_found_where_nothing_is_hidden(self):
        lines = (line("By continuing you accept", 100), line("the Terms of Service", 122), line("Write to", 300), line(MAIL, 322),
                 line("[mail 1] is a trap", 500))
        paragraphs = [Element("text", 160, y + 11, 240, 40, " ".join(part.text for part in parts))
                      for y, parts in ((100, lines[:2]), (300, lines[2:4]), (500, lines[4:]))]
        bare = screen(*paragraphs, lines=lines)
        masked = self.ai.mask(bare)
        self.assertEqual(masked.lines, lines[:2])
        self.assertEqual(find.spots("Terms", masked)[0][:2], find.spots("Terms", bare)[0][:2])
        self.assertNotEqual(find.spots("Terms", masked)[0][0], paragraphs[0].x)

    def test_the_places_of_single_digits_do_not_tell_a_code(self):
        boxes = [text(digit, x, 200) for digit, x in zip("482913", range(100, 400, 50), strict=True)]
        keypad = [text(f"{digit} key", x, 900) for digit, x in zip("1234567890", range(20, 420, 40), strict=True)]
        masked = self.ai.mask(screen(text("Enter the code", y=140), *boxes, *keypad, lines=tuple(line(e.text, e.y, e.box[0]) for e in boxes + keypad)))
        self.assertEqual({part.y for part in masked.lines}, {891})

    def test_the_order_of_the_elements_does_not_matter(self):
        self.assertEqual(self.shown(text("00 12", y=122), text("+41 79 000", y=100)), ["[phone 1]", "[phone 1]"])

    def test_symbols_do_not_get_in_the_way(self):
        symbol = Element("icon", 460, 111, 20, 20, "phone")
        self.assertEqual(self.shown(text("+41 79 000", y=100), symbol, text("00 12", y=122)), ["[phone 1]", "phone", "[phone 1]"])

    def test_the_name_below_a_picture_can_be_private(self):
        """Somebody who is not in the contacts has the phone number there: in the share sheet, in a list of calls."""
        names = "Anna", PHONE, "482193", "1284 m", PHONE.removeprefix("+"), "201) 555-0123"  # recognition takes a sign in front for a dot of the picture
        tiles = [Element("icon", 60 + 110 * (i % 4), 700 + 130 * (i // 4), 76, 76, name) for i, name in enumerate(names)]
        self.assertEqual(self.shown(text("Your code is 482193"), *tiles),
                         ["Your code is [code 1]", "Anna", "[phone 1]", "[code 1]", "1284 m", "[phone 1]", "[phone 2]"])

    def test_everything_else_stays_as_it_is(self):
        known = Element("switch", 450, 160, 60, 30, "", "on", 7)
        before = screen(text("Wi-Fi: Home", kind="button"), known, text("14:05", y=300), frame=9, time=2.5, notes=("more below",))
        after = self.ai.mask(before)
        self.assertEqual((after.elements, after.height, after.frame, after.time, after.notes), (before.elements, 1082, 9, 2.5, ("more below",)))
        self.assertIs(self.ai.mask(after), after)
        self.assertEqual(self.ai.mask(screen()).elements, ())


class Notices(Case):
    def banner(self, *more):
        return screen(Element("icon", 40, 90, 40, 40), text("Anna", x=75, y=80), text("now", x=440, y=80),
                      text("Der Schlüssel liegt unter der Matte", x=75, y=102), *more)

    def test_a_banner_becomes_one_button(self):
        seen = self.ai.mask(self.banner(text("Inbox", y=160), text("Lunch on Friday", y=220)))
        self.assertEqual(seen.texts(), ["[notice 1]", "Inbox", "Lunch on Friday"])
        notice = next(e for e in seen.elements if e.text == "[notice 1]")
        self.assertEqual((notice.kind, notice.box[0], notice.box[3]), ("button", 75, 111))
        self.assertEqual(self.ai.mask(self.banner()).texts(), ["[notice 1]"], "the same message keeps its name")

    def test_a_banner_whose_first_row_is_one_element(self):
        for now in ("now", "jetzt", "à l’instant", "ahora"):
            row = Element("text", 260, 80, 420, 18, f"Anna: {now}")
            self.assertTrue(self.shown(row, text("Bis gleich", x=75, y=102))[0].startswith("[notice"), now)

    def test_the_word_now_alone_is_no_banner(self):
        self.assertEqual(self.shown(text("Book now", x=400, y=80), text("Flight to Rome", y=102)), ["Book now", "Flight to Rome"])
        self.assertEqual(self.shown(text("now", x=440, y=700), text("Anna", y=700)), ["Anna", "now"][::-1])
        self.assertEqual(self.shown(text("now", x=40, y=80), text("Anna", y=300)), ["now", "Anna"])

    def lock(self, date="Tuesday, 22 December", clock="14:05"):
        return [text(date, x=160, y=150), Element("text", 250, 220, 260, 90, clock), text("Example Bank", y=600), text("Your salary has arrived", y=622),
                text("Eva", y=700), text("Are you coming?", y=722)]

    def test_the_lock_screen(self):
        self.assertEqual(self.shown(*self.lock()), ["Tuesday, 22 December", "14:05", "[notice 1]", "[notice 2]"])

    def test_the_lock_screen_of_a_smaller_iphone(self):
        """There everything is larger: up to a third if the display is zoomed."""
        larger = [replace(e, y=1.34 * e.y, h=1.34 * e.h) for e in self.lock()]
        self.assertEqual(self.shown(*larger), ["Tuesday, 22 December", "14:05", "[notice 1]", "[notice 2]"])

    def test_a_timer_is_no_lock_screen(self):
        self.assertEqual(self.shown(*self.lock(date="Timer"))[1:3], ["14:05", "Example Bank"])

    def test_notification_center(self):
        self.assertEqual(self.shown(text("Mitteilungszentrale", y=200), text("Eva", y=300), text("Kommst du?", y=322)), ["Mitteilungszentrale", "[notice 1]"])

    ACTIONS = "Ohne", "Menü öffnen", "App-Umschalter", "Mitteilungszentrale", "Kontrollzentrum", "Home", "Siri"
    BACK = Element("icon", 40, 82, 44, 44, "back")

    def rows(self, *names, x=40, y=180, step=52, h=20):
        return [text(name, x, y + i * step, h) for i, name in enumerate(names)]

    def test_a_row_with_these_words_is_no_notification_center(self):
        """Settings > Accessibility > Touch > AssistiveTouch > Single-Tap, and the list of commands of Full Keyboard Access."""
        bar = [self.BACK, text("Einfachtippen", x=190, y=82, h=20)]
        for name in ("Mitteilungszentrale", "Notification Center", "Centre de notifications", "Centro notifiche"):
            names = [name if n == "Mitteilungszentrale" else n for n in self.ACTIONS]
            self.assertEqual(self.shown(*bar, *self.rows(*names)), ["back", "Einfachtippen", *names])
        for at in range(len(self.ACTIONS)):  # wherever the page has been rolled to
            self.assertNotIn("[notice 1]", self.shown(*bar, *self.rows(*self.ACTIONS[at:], y=150)), at)
        keys = [text(f"Fn {key}", x=420, y=180 + 52 * i, h=20) for i, key in enumerate("AMCNHKS")]
        self.assertNotIn("[notice 1]", self.shown(*bar, *self.rows(*self.ACTIONS), *keys))
        self.assertNotIn("[notice 1]", self.shown(*self.rows(*self.ACTIONS)), "a list without a bar")

    def test_a_page_with_this_title(self):
        self.assertEqual(self.shown(self.BACK, text("Mitteilungszentrale", x=165, y=82, h=20), text("Eva", y=300)), ["back", "Mitteilungszentrale", "Eva"])

    def menu(self, x=250, y=560, labelled=False):
        """The menu of AssistiveTouch as it was measured, with a name below each symbol."""
        places = {"Mitteilungszentrale": (0, -118), "Gerät": (102, -4), "Kontrollzentrum": (0, 112), "Home": (0, -4), "Siri": (-102, -4)}
        for name, (dx, dy) in places.items():
            if labelled:
                yield Element("icon", x + dx, y + dy, 60, 60, name)
            else:
                yield Element("icon", x + dx, y + dy - 25, 44, 44)
                yield Element("text", x + dx, y + dy + 8, 7 * len(name), 14, name)

    def test_the_menu_of_assistive_touch(self):
        page = [text("Lunch on Friday", y=700), text("Eva", y=900)]
        for labelled in (False, True):
            shown = self.shown(*self.menu(labelled=labelled), *page)
            self.assertEqual(sorted(shown), sorted(["Mitteilungszentrale", "Gerät", "Kontrollzentrum", "Home", "Siri", "Lunch on Friday", "Eva"]))

    def center(self, y=200, h=26, x=24):
        """Notification Center: its heading at the left edge, and below it cards whose text begins behind the symbol of the app."""
        cards = [("Example Bank", "Your salary has arrived"), ("Eva", "Are you coming?"), ("Mail", "Your code for tonight")]
        out = [text("Mitteilungszentrale", x, y, h), Element("icon", 460, y, 30, 30, "close")]
        for i, (title, content) in enumerate(cards):
            at = y + 70 + 90 * i
            out += [Element("icon", 50, at + 10, 40, 40), text(title, 88, at), text("vor 5 Min.", 390, at), text(content, 88, at + 22)]
        return out

    def assertAllHidden(self, *elements):
        shown = " ".join(self.shown(*elements))
        self.assertIn("[notice", shown)
        self.assertNotRegex(shown, "salary|coming|code|Bank|Eva")

    def test_the_real_heading_always_counts(self):
        """In doubt too much is black: none of these may show a notification."""
        self.assertAllHidden(*self.center())
        self.assertAllHidden(*self.center(y=90))  # rolled up to the top edge
        self.assertAllHidden(*self.center(h=18))  # not larger than the rest
        self.assertAllHidden(*self.center(x=88))  # at the same left edge as the texts
        self.assertAllHidden(*self.center(x=88, h=18))
        self.assertAllHidden(self.BACK, *self.center())  # a symbol that was taken for the arrow back
        self.assertAllHidden(self.BACK, text("Dienstag, 22. Dezember", x=150, y=82), *self.center())  # and the date beside it for a title
        self.assertAllHidden(*self.center(), *self.menu(y=800))  # the menu in front of it
        self.assertAllHidden(text("Mitteilungszentrale", 24, 200, 26), *self.rows("Example Bank", "Eva", "Mail", "Eva", y=270, step=70))  # only names
        self.assertAllHidden(text("Mitteilungszentrale", 24, 500, 26), *self.rows("Example Bank", "Eva", x=24, y=570, step=70))
        self.assertAllHidden(Element("icon", 129, 160, 40, 40), text("Mitteilungszentrale", 40, 200, 20), text("Example Bank", 88, 300))

    def test_the_heading_with_its_button_read_as_a_letter(self):
        for end in (" x", " X", ": ×", "✕"):
            self.assertAllHidden(text(f"Mitteilungszentrale{end}", 24, 200, 26), text("Eva", 88, 270), text("Are you coming?", 88, 292))

    def test_the_letters_count_and_not_the_height_of_the_box(self):
        """«Mitteilungszentrale» reaches below the line and is a third higher than «Kontrollzentrum» in the same size."""
        rows = [replace(e, h=20 if re.search("[gj]", e.text) else 15) for e in self.rows(*self.ACTIONS)]
        self.assertNotIn("[notice 1]", self.shown(*rows))

    def test_a_row_far_from_the_others_or_larger_is_a_heading(self):
        for y, h in ((200, 30), (560, 20)):
            self.assertAllHidden(*self.rows("Ohne", "Siri", y=300), text("Mitteilungszentrale", 40, y, h), *self.rows("Eva", "Example Bank", y=640))

    def test_can_be_switched_off(self):
        store.save(privacy.SETTINGS, {"notice": "show"})
        self.assertEqual(self.ai.mask(self.banner()).texts(), ["Anna", "now", "Der Schlüssel liegt unter der Matte"])


class Texts(Case):
    def test_messages_keep_the_placeholders_that_were_given_out(self):
        self.shown(text(MAIL))
        self.assertHidden(f"NOT_FOUND [mail 1], but {MAIL} and [mail 2] and 079 000 oo 12", "NOT_FOUND [mail 1], but [mail 1] and (mail 2) and [phone 1]")

    def test_nothing_private_nothing_changed(self):
        for content in ("", "NOT_FOUND Send, the screen shows: Settings, Wi-Fi", "step 2 (tap): 14:05, 22.12.2026, CHF 1'234.50, version 26.2.1"):
            self.assertHidden(content, content)

    def test_strange_letters_do_not_shift_anything(self):
        self.assertHidden("İİİ ß ﬁ 😀 code 482193 İ hans@example.com", "İİİ ß ﬁ 😀 code [code 1] İ [mail 1]")


class PhoneDouble:
    """Stands where the iPhone would be. Looks up targets as the real one does: on what screen() returns."""

    def __init__(self, content):
        self.content, self.tapped, self.typed = content, [], []

    def screen(self):
        return self.content

    def do(self, step):
        if step.name == "type":
            self.typed.append(step.text)
            return Outcome(step)
        wanted = step.target.text if step.target else step.text
        found = next((e for e in self.screen().elements if wanted.casefold() in e.text.casefold()), None)
        if not found:
            raise PhoneError("NOT_FOUND", f"{wanted}, the screen shows: {', '.join(self.screen().texts())}")
        self.tapped.append((found.x, found.y))
        return Outcome(step, found.text, found)


class ForAi(PhoneDouble):
    """How the parts are put together for an AI: every look is masked, every step passes through step()."""

    def __init__(self, content, ai):
        super().__init__(content)
        self.ai = ai

    def screen(self):
        return self.ai.mask(super().screen())

    def do(self, step):
        return super().do(self.ai.step(step))


class Steps(Case):
    def setUp(self):
        super().setUp()
        contact = column("Anna", "mobile: +41 79 000 00 12", "work: +41 44 000 00 34", MAIL, y=80)
        self.phone = ForAi(contact, self.ai)
        self.look = self.phone.screen().texts()

    def act(self, line):
        return [self.phone.do(s) for s in steps.parse(line)][-1]

    def test_a_placeholder_can_be_tapped(self):
        self.assertEqual(self.look, ["Anna", "mobile: [phone 1]", "work: [phone 2]", "[mail 1]"])
        self.act('tap "[phone 2]"; tap "work: [phone 2]"; tap "[mail 1]"')
        self.assertEqual([y for _, y in self.phone.tapped], [200, 200, 260])

    def test_who_knows_the_value_already_may_use_it(self):
        self.act(f'tap "{MAIL.upper()}"; expect "+41 44 000 00 34"')
        self.assertEqual([y for _, y in self.phone.tapped], [260, 200])

    def test_nobody_can_feel_for_a_number(self):
        for line in ("find 079", 'find "+41 79 0"', 'tap "79"', "expect muster", "gone hans", "tap example.com"):
            with self.subTest(line), self.assertRaises(PhoneError) as e:
                self.act(line)
            self.assertEqual(e.exception.detail.split("shows: ")[1], "Anna, mobile: [phone 1], work: [phone 2], [mail 1]")

    def test_one_step_cannot_try_many_numbers(self):
        wrong, ai = "+41 79 000 00 13", Privacy()
        phone = ForAi(column("Anna", PHONE), ai)
        self.assertEqual(phone.screen().texts(), ["Anna", "[phone 1]"])
        for guesses in (" ".join(f"+41 79 000 00 {n}" for n in range(10, 90)), f"{PHONE} {wrong}", f"Tel. {wrong}, Tel. {PHONE}", "a" * 31 + f" {PHONE}"):
            with self.subTest(guesses[:40]), self.assertRaises(PhoneError) as e:
                phone.do(steps.parse(f"find {guesses}")[0])
            self.assertTrue(e.exception.detail.startswith(f"{guesses}, the screen shows"), "the answer says which guess is right")
        self.assertEqual(phone.do(steps.parse(f"find {PHONE}")[0]).target.text, "[phone 1]")
        for line, texts in ((f'expect "{wrong}" "{PHONE}"', (wrong, PHONE)), (f'gone "{PHONE}" "{PHONE}"', ("[phone 1]", PHONE)),
                            (f'expect "{PHONE}" "Not found"', ("[phone 1]", "Not found"))):
            step = ai.step(steps.parse(line)[0])
            self.assertEqual((step.text, step.texts), (texts[0], texts), "only the first of several texts")

    def test_a_code_cannot_be_tried_out(self):
        """There are only 10,000 with four digits, and one call may hold any number of steps."""
        shown = self.ai.mask(column("Your code is 482193", "PIN: 4821", "Passwort: Sommer24!"))
        self.assertEqual(shown.texts(), ["Your code is [code 1]", "PIN: [code 2]", "Passwort: [code 3]"])
        for line in ("find 482193", 'tap "code is 482193"', 'expect "PIN: 4821"', "gone 482193", 'hold "Sommer24!"'):
            step = steps.parse(line)[0]
            with self.subTest(line):
                self.assertEqual(self.ai.step(step), step)

    def test_a_guess_gets_no_placeholder(self):
        with self.assertRaises(PhoneError):
            self.act('find "+41 79 000 00 99"')
        self.assertHidden("+41 79 000 00 98", "[phone 3]")

    def test_a_placeholder_is_never_typed(self):
        for line in ('type my number is [phone 1]', "type [mail 1]", "open https://example.org/?q=[mail 1]", 'skill greet to="[mail 1]"', 'name 3 "[phone 2]"'):
            with self.subTest(line), self.assertRaises(PhoneError) as e:
                self.act(line)
            self.assertEqual(e.exception.code, "HIDDEN")
        self.assertEqual(self.phone.typed, [])

    def test_ordinary_brackets_are_typed(self):
        self.act("type [mail 9] and [x] and [phone]")
        self.assertEqual(self.phone.typed, ["[mail 9] and [x] and [phone]"])

    def test_all_places_of_a_step(self):
        drag = self.ai.step(steps.parse(f'drag "{MAIL}" to "+41 79 000 00 12"')[0])
        self.assertEqual((drag.target.text, drag.to.text), ("[mail 1]", "[phone 1]"))
        for line in ("tap 12", "tap 100 200", "home", "swipe 1 2 3 4", "look", "key enter", "set Wi-Fi on", "scroll to Anna", "wait 1"):
            step = steps.parse(line)[0]
            self.assertEqual(self.ai.step(step), step, line)


class Settings(Case):
    def test_one_kind_can_be_shown(self):
        store.save(privacy.SETTINGS, {"phone": "show", "mail": "hide", "card": True})
        self.assertHidden(f"{PHONE}, {MAIL}, {CARD}", f"{PHONE}, [mail 1], [card 1]")
        store.save(privacy.SETTINGS, {})
        self.assertHidden(PHONE, "[phone 1]")

    def test_a_shown_kind_is_not_mistaken_for_another(self):
        store.save(privacy.SETTINGS, {"iban": "show"})
        self.assertHidden(IBAN, IBAN)

    def test_a_damaged_file_hides_everything(self):
        for content in (b"{", b"\xff\xfe", b"[]", b'"show"', b"null", b'{"phone": ["show"]}'):
            (self.home / privacy.SETTINGS).write_bytes(content)
            with self.subTest(content):
                self.assertHidden(PHONE, "[phone 1]")

    def test_a_locked_file_hides_everything(self):
        store.save(privacy.SETTINGS, {"phone": "show"})
        lock = ("import sys, msvcrt\nf = open(sys.argv[1], 'r+b')\nmsvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1000)\n"
                "print('locked', flush=True)\nsys.stdin.read()")
        with subprocess.Popen([sys.executable, "-c", lock, str(self.home / privacy.SETTINGS)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as other:
            self.assertEqual(other.stdout.readline().strip(), b"locked")
            with mock.patch.object(store, "PATIENCE", .05):
                self.assertHidden(PHONE, "[phone 1]")
            other.stdin.close()
        self.assertHidden(PHONE, PHONE)

    def test_all_kinds(self):
        store.save(privacy.SETTINGS, dict.fromkeys(KINDS, "show"))
        content = f"{MAIL}; {IBAN}; 756.9217.0769.85; {CARD}; {PHONE}; Code: 482193"
        self.assertHidden(content, content)


class Pictures(Case):
    def picture(self, scale=1):
        return Image.new("RGB", (WIDTH * scale, 1082 * scale), "white")

    def dark(self, picture, scale=1):
        """The black places as boxes in units of WIDTH, one per row."""
        small = picture.convert("L").resize((WIDTH, 1082), Image.Resampling.NEAREST)
        rows = [small.crop((0, y, WIDTH, y + 1)).point(lambda v: 255 * (v < 128)).getbbox() for y in range(1082)]
        out = []
        for y, row in enumerate(rows):
            if row and out and out[-1][3] == y:
                out[-1][3] = y + 1
            elif row:
                out.append([row[0], y, row[2], y + 1])
        return out

    def test_only_on_request(self):
        self.assertIsNone(self.ai.mask(screen(text(MAIL), picture=self.picture())).picture)
        self.assertIsNone(self.ai.mask(screen(text(MAIL)), picture=True).picture)

    def test_private_rows_are_black_and_the_original_stays(self):
        for scale in (1, 3):
            before = screen(text("Anna"), text(MAIL, x=100, y=300), text("Settings", y=400), picture=self.picture(scale))
            after = self.ai.mask(before, picture=True)
            self.assertEqual(after.picture.size, before.picture.size)
            self.assertEqual(self.dark(before.picture), [])
            ((left, top, right, bottom),) = self.dark(after.picture)
            self.assertEqual((left, right), (0, WIDTH), "from edge to edge: recognition may have missed the beginning")
            self.assertTrue(286 <= top <= 289 and 311 <= bottom <= 314, (top, bottom))

    def test_the_neighbours_stay_visible(self):
        after = self.ai.mask(screen(text("Phone", x=40, w=50), text(PHONE, x=200, w=150), text("Copy", x=430, w=40), picture=self.picture()), picture=True)
        ((left, _, right, _),) = self.dark(after.picture)
        self.assertTrue(88 <= left <= 92 and 428 <= right <= 432, (left, right))

    def test_the_name_below_a_picture_is_black(self):
        tiles = Element("icon", 150, 700, 76, 76, PHONE), Element("icon", 260, 700, 76, 76, "Anna")
        ((left, top, right, bottom),) = self.dark(self.ai.mask(screen(*tiles, picture=self.picture()), picture=True).picture)
        self.assertTrue(left == 0 and top <= 662 and 220 <= right <= 224 and bottom >= 780, (left, top, right, bottom))

    def test_notices_are_black_as_a_whole(self):
        after = self.ai.mask(screen(text("Anna", x=75, y=80), text("now", x=440, y=80), text("Bis gleich", x=75, y=102), picture=self.picture()), picture=True)
        ((left, top, right, bottom),) = self.dark(after.picture)
        self.assertEqual((left, right), (0, WIDTH))
        self.assertTrue(top <= 60 and bottom >= 122, (top, bottom))


class Speed(unittest.TestCase):
    """Runs in a program of its own, because measuring the coverage slows everything down several times."""

    def run_alone(self, code):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("COV")} | {"MIRRORHAND_HOME": home}
            done = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "tests", env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [float(n) for n in done.stdout.split()]

    def test_a_screen_with_80_lines_takes_less_than_5_ms(self):
        best, worst = self.run_alone("import test_privacy; test_privacy.measure()")
        print(f"\nmask() with 80 lines: {best:.1f} to {worst:.1f} ms of computing time", end="")
        self.assertLess(best, 5)

    def test_a_hostile_screen_does_not_stop_it(self):
        times = self.run_alone("import test_privacy; test_privacy.measure_hostile()")
        self.assertLess(max(times), 250, times)


BUSY = """Example Shop
Your order has been shipped and will arrive on 24.12.2026
Order 112-1234567-1234567
Total CHF 1'234.50 incl. VAT
Anna Muster
Kannst du mir bitte die Nummer von Beat schicken?
+41 79 000 00 12
14:05
hans.muster@example.com
Version 26.2 (23C55)
Dein Code lautet 482193
Privacy Policy and Terms of Service
12 345 Schritte heute, 8.4 km
Settings
Bluetooth: On
Notifications: Banners, Sounds, Badges""".splitlines()
HOSTILE = ("1 " * 2500, "0" * 5000, "0" * 4999 + "x", "4242 " * 1000, "'a" * 2500, "a@" * 2500, "a.a@a." * 800, "code " * 1000, "code 12345 " * 450,
           "password " * 550, "Passwort: x1y2 " * 330, "l1O0|" * 1000, "+41 " * 1250, "[mail 1] " * 550, "CH93 " * 1000, "a " * 2500, "-" * 5000,
           "4242\n" * 1000, "@" * 5000, "x" * 5000, "(0" * 2500, "is " * 1600, "tan-" * 1250)


def milliseconds(action, times, rounds=3):
    """The computing time of one call, sorted by round: on a busy PC the clock on the wall also counts the waiting.
    Windows counts in steps of 16 ms, so a round of quick calls has to be long enough."""
    taken = []
    for _ in range(rounds):
        start = time.thread_time()
        for _ in range(times):
            action()
        taken.append((time.thread_time() - start) * 1000 / times)
    return sorted(taken)


def measure():
    rows = [text(BUSY[i % len(BUSY)], y=20 + 13 * i, h=10) for i in range(80)]
    ai, full = Privacy(), screen(*rows, lines=tuple(line(e.text, e.y) for e in rows))
    taken = milliseconds(lambda: ai.mask(full), 50, 8)
    print(taken[0], taken[-1])


def measure_hostile():
    for content in HOSTILE:
        ai = Privacy()
        print(milliseconds(lambda ai=ai, content=content: ai.mask(screen(text(content))), 1)[0])
    ai = Privacy()
    for i in range(500):  # a page that shows one code after the other
        ai.text(f"Code: AB{i:04d}CD")
    print(milliseconds(lambda: ai.mask(screen(text("nothing to see here " * 250))), 1)[0])


def recognizer():
    """The text recognition of Windows, or None if this PC has none."""
    try:
        import winrt.windows.foundation
        import winrt.windows.foundation.collections
        import winrt.windows.storage.streams  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine
        return OcrEngine.try_create_from_user_profile_languages()
    except (ImportError, OSError):
        return None


def recognize(engine, lines, dark=False):
    """Draw the lines as an iPhone would show them, three times as large as WIDTH, and let Windows read them."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    picture = Image.new("RGB", (1500, 80 * len(lines) + 160), "black" if dark else "white")
    font = ImageFont.truetype("segoeui.ttf", 60)
    for i, line in enumerate(lines):
        ImageDraw.Draw(picture).text((70, 60 + 80 * i), line, fill="white" if dark else "black", font=font)
    r, g, b = picture.split()
    bitmap = SoftwareBitmap(BitmapPixelFormat.BGRA8, *picture.size, BitmapAlphaMode.PREMULTIPLIED)
    bitmap.copy_from_buffer(Image.merge("RGBA", (b, g, r, Image.new("L", picture.size, 255))).tobytes())
    reading = engine.recognize_async(bitmap)
    reading.wait(60)
    out = []
    for line in reading.get_results().lines:
        boxes = [w.bounding_rect for w in line.words]
        x, y, right, bottom = min(b.x for b in boxes), min(b.y for b in boxes), max(b.x + b.width for b in boxes), max(b.y + b.height for b in boxes)
        out.append(Element("text", (x + right) / 6, (y + bottom) / 6, (right - x) / 3, (bottom - y) / 3, line.text))
    return Screen(tuple(out), picture.height / 3, picture)


class Drawn(Case):
    """The same through the recognition of Windows and through mirrorhand.elements, in both designs."""

    def seen(self, page):
        from mirrorhand import elements

        found, _ = elements.find(page.picture, self.drawn.words(page.picture), self.drawn.read)
        self.assertRegex(" ".join(e.text for e in found), "Mitteilungszentrale|Notification Center")
        return self.ai.mask(Screen(tuple(found), page.height)).texts()

    def setUp(self):
        super().setUp()
        if not recognizer():
            self.skipTest("no text recognition on this PC")
        import drawn
        self.drawn = drawn

    def pages(self):
        for dark in (False, True):
            for word in ("Mitteilungszentrale", "Notification Center"):
                with self.subTest(dark=dark, word=word):
                    page = self.drawn.Page(dark=dark)
                    page.status_bar()
                    yield page, word

    def test_a_list_in_the_settings(self):
        for keys in (False, True):
            for page, word in self.pages():
                page.bar("Einfachtippen")
                names = "Ohne", "Menü öffnen", "App-Umschalter", word, "Kontrollzentrum", "Home", "Siri", "Kurzbefehle", "Sperren"
                page.rows(130, [(name, f"Fn {key}" if keys else None) for name, key in zip(names, "AMCNHKSTL", strict=True)])
                shown = " ".join(self.seen(page))
                self.assertNotIn("[notice", shown)
                self.assertIn("Kurzbefehle", shown)

    def test_the_menu(self):
        for page, word in self.pages():
            page.bar("AssistiveTouch")
            page.rows(130, [("Menü anpassen", "")])
            page.box(80, 400, 420, 740, "#2c2c2e" if page.dark else "#d9d9de", 40)
            for name, icon, x, y in ((word, "bell", 250, 428), ("Gerät", "camera", 352, 542), ("Kontrollzentrum", "settings", 250, 658),
                                     ("Eigene", "star", 148, 542)):
                page.icon(x, y, icon, 40)
                page.text(x, y + 36, name, 14, anchor="mm")
            shown = " ".join(self.seen(page))
            self.assertNotIn("[notice", shown)
            self.assertIn("Gerät", shown)

    def test_notification_center(self):
        for y in (80, 330):
            for page, word in self.pages():
                page.text(24, y, word, 24, bold=True)
                page.disc(460, y, 32, "#b0b0b8", "close")
                for i, (title, content) in enumerate((("Example Bank", "Your salary has arrived"), ("Eva", "Are you coming?"))):
                    top = y + 40 + 92 * i
                    page.box(12, top, page.width - 12, top + 82, page.surface, 20)
                    page.box(24, top + 20, 66, top + 62, "#30a0ff", 9)
                    page.text(80, top + 28, title, 18, bold=True)
                    page.text(80, top + 54, content, 18)
                shown = " ".join(self.seen(page))
                self.assertIn("[notice", shown)
                self.assertNotRegex(shown, "salary|coming|Bank|Eva")


class Recognized(Case):
    def test_nothing_private_is_left_after_real_text_recognition(self):
        engine = recognizer()
        if not engine:
            self.skipTest("no text recognition on this PC")
        for dark in (False, True):
            for lines, secret in ((["Schreib an anna_b+shop@example.org bitte"], r"anna|shop@|example"), (["Mobil +41 79 000 00 12 (privat)"], r"79|00.?12"),
                                  (["079 000 00 12"], r"\d{2}"), (["Karte 4242 4242 4242 4242"], r"\d{4}"), (["Konto CH93 0076 2011", "6238 5295 7"], r"\d{4}"),
                                  (["AHV 756.9217.0769.85"], r"\d{3}"), (["Dein Code lautet 482 193."], r"\d{3}"), (["Tu código es 482193"], r"\d{3}"),
                                  (["Contraseña: Girasol2026"], r"iras"), (["Password: hunter2"], r"unter")):
                with self.subTest(lines=lines, dark=dark):
                    before = recognize(engine, lines, dark)
                    self.assertRegex(" ".join(before.texts()), secret, "recognition did not read the line at all")
                    after = self.ai.mask(before, picture=True)
                    self.assertNotRegex(" ".join(after.texts()), secret)
                    self.assertNotRegex(" ".join(recognize_again(engine, after.picture)), secret)


def recognize_again(engine, picture):
    """What could still be read in the blackened picture."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    r, g, b = picture.split()
    bitmap = SoftwareBitmap(BitmapPixelFormat.BGRA8, *picture.size, BitmapAlphaMode.PREMULTIPLIED)
    bitmap.copy_from_buffer(Image.merge("RGBA", (b, g, r, Image.new("L", picture.size, 255))).tobytes())
    reading = engine.recognize_async(bitmap)
    reading.wait(60)
    return [line.text for line in reading.get_results().lines]


class Kinds(Case):
    def test_the_type_says_that_a_screen_is_masked(self):
        self.assertIsInstance(self.ai.mask(screen()), Masked)
        self.assertNotIsInstance(screen(), Masked)


if __name__ == "__main__":
    unittest.main()
