# SPDX-License-Identifier: FSL-1.1-MIT
"""Texts and shortcuts as key codes, read back by a keyboard of iOS that knows the layouts from a second source (apple.py)."""

import asyncio
import importlib.util
import random
import sys
import time
import unittest
from functools import wraps
from itertools import groupby, pairwise, product
from pathlib import Path
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import devices, keymap, ocr, spotlight
from mirrorhand.keymap import ALT, CMD, CTRL, SHIFT, can_type, chord, split, typing
from mirrorhand.steps import STEPS
from tests import apple
from tests.iphone import FIRST, H, IPhone

try:
    HAS_WINRT = importlib.util.find_spec("winrt.windows.media.ocr") is not None
except ModuleNotFoundError:
    HAS_WINRT = False

ALPHABETS = {
    "ch": "äöüàéèçÄÖÜ", "ch-fr": "àâäçéèêëîïôöùûüÇÈÉ", "de": "äöüßÄÖÜ", "at": "äöüßÄÖÜ", "fr": "àâæçéèêëîïôœùûüÿÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ",
    "be": "àâçéèêëîïôùûüÀÇÉÈ", "nl": "áéëïíóöúüèÉËÏ", "gb": "éèçïÉ£", "us": "éèçïñÉ", "us-intl": "áéíóúàèñçüÁÉÍÓÚÑÇÜ", "it": "àèéìòùÀÈÉÌÒÙ",
    "es": "áéíñóúüÁÉÍÑÓÚÜ¿¡", "es-419": "áéíñóúüÁÉÍÑÓÚÜ¿¡", "pt": "áâãàçéêíóôõúÁÂÃÀÇÉÊÍÓÔÕÚ", "br": "áâãàçéêíóôõúÁÂÃÀÇÉÊÍÓÔÕÚ",
    "br-abnt2": "áâãàçéêíóôõúÁÂÃÀÇÉÊÍÓÔÕÚ", "dk": "æøåéÆØÅÉ", "no": "æøåéÆØÅÉ", "se": "åäöéÅÄÖÉ", "fi": "åäöÅÄÖ", "is": "áðéíóúýþæöÁÐÉÍÓÚÝÞÆÖ",
    "pl": "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "cz": "áčďéěíňóřšťúůýžÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ", "cz-qwerty": "áčďéěíňóřšťúůýžÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ",
    "sk": "áäčďéíĺľňóôŕšťúýžÁÄČĎÉÍĹĽŇÓÔŔŠŤÚÝŽ", "sk-qwerty": "áäčďéíĺľňóôŕšťúýžÁÄČĎÉÍĹĽŇÓÔŔŠŤÚÝŽ", "hu": "áéíóöőúüűÁÉÍÓÖŐÚÜŰ",
    "ro": "ăâîșțĂÂÎȘȚ", "ro-std": "ăâîșțĂÂÎȘȚ", "hr": "čćđšžČĆĐŠŽ", "si": "čšžČŠŽ", "tr": "çğıöşüÇĞİÖŞÜ",
}
# What people and handbooks say about single characters, apart from the tables: s with Shift, o with Option.
REPORTED = {
    "ch": r"@ oC05 # oE03 € oD03 [ oE05 { oE08 \ soE07 < E00 § B00", "de": r"@ oC09 € oD03 [ oE05 ] oE06 | oE07 { oE08 } oE09 \ soE07 ~ oB06",
    "fr": "@ oD13 # soD13 € oD12 { oE05 [ soE05", "it": "@ oC10 # oC11 € oD03 [ oD11 { soD11", "es": r"@ oE02 # oE03 € oD03 \ oB00 º B00 < E00",
    "es-419": "@ oD01", "pt": "@ oE02 € oE03", "gb": "# oE03 £ sE03 € oE02", "us": "@ sE02 € soE02 £ oE03", "nl": "€ oE02 @ sE02",
    "se": "@ oE02 € sE04 $ oE04", "no": r"@ D13 $ sE04 € oE04 | oE07 \ soE07 ö oC10 ä oC11", "dk": r"\ soE07 { soE08 } soE09", "cz": "@ oE02 $ oE04 € oD04",
    "sk": "@ oE02", "hu": "í E00 0 B00", "ro": "ș B00", "hr": "@ soE02", "tr": "@ oD01 € oD03 # oE03 [ oE08",
}
EMOJIS = [
    "\U0001f600", "\U0001f468\u200d\U0001f469\u200d\U0001f467", "\U0001f1e8\U0001f1ed", "\U0001f44d\U0001f3fd", "\u2764\ufe0f\u200d\U0001f525",
    "1\ufe0f\u20e3", "#\ufe0f\u20e3", "\u00a9\ufe0f", "\u2122\ufe0f", "\U0001f9d1\U0001f3fb\u200d\U0001f4bb",
    "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
]


def read(reports, layout):
    """What an iPhone with this layout makes of the reports, and its keyboard."""
    keyboard, text, down = apple.Keyboard(layout), "", 0
    for mods, code in reports:
        if code and code != down:
            text = keyboard.write(text, mods, code)
        down = code
    return text + keyboard.waiting, keyboard


def place(name):
    """«soE07» -> the key and the modifiers."""
    return apple.CODES[apple.PLACES.index(name[-3:])], apple.LAYERS[name[:-3]]


def characters(layout):
    return "".join(c for part in keymap.LAYOUTS[layout] for c in part)


def each_layout(test):
    @wraps(test)
    def run(self):
        for name in keymap.LAYOUTS:
            with self.subTest(name):
                test(self, name)
    return run


class Case(unittest.TestCase):
    def arrives(self, text, layout):
        reports, skipped = typing(text, layout)
        seen, keyboard = read(reports, layout)
        self.assertEqual((seen, skipped), (text, []))
        self.assertEqual((keyboard.commands, keyboard.sent), ([], 0))


class Layouts(Case):
    def test_the_same_names_everywhere(self):
        self.assertEqual(set(keymap.LAYOUTS), set(devices.LAYOUTS))
        self.assertEqual(devices.LAYOUTS[0], "ch")
        self.assertEqual(set(keymap.LAYOUTS), set(apple.TABLES))
        self.assertEqual(set(keymap.LAYOUTS), set(ALPHABETS))

    @each_layout
    def test_every_character_arrives(self, name):
        self.arrives(characters(name), name)

    @each_layout
    def test_random_texts_arrive(self, name):
        rng, chars = random.Random(name), characters(name)
        for _ in range(20):
            self.arrives("".join(rng.choices(chars, k=150)), name)

    @each_layout
    def test_nothing_that_a_key_gives_is_missing(self, name):
        """Also what comes from an accent and a letter. Swedish leaves out what the Finnish twin lacks."""
        keyboard = apple.Keyboard(name)
        accents = set(keyboard.accents.values())
        given = accents | {*keyboard.chars.values()} | {char for accent in accents for char in keyboard.made.get(accent, {}).values()}
        self.assertEqual({char for char in given if not can_type(char, name)}, {"se": set("\u00fd\u00dd\u02c7")}.get(name, set()))

    @each_layout
    def test_every_alphabet(self, name):
        self.assertTrue(can_type(ALPHABETS[name], name), [c for c in ALPHABETS[name] if not can_type(c, name)])

    def test_characters_where_people_say_they_are(self):
        """A third source, for the characters that move most. The other tests compare the tables with this keyboard."""
        for name, words in REPORTED.items():
            words, keyboard = words.split(), apple.Keyboard(name)
            for char, key in zip(words[::2], words[1::2], strict=True):
                with self.subTest(name, char=char):
                    self.assertEqual((keyboard.chars | keyboard.accents)[place(key)], char)

    def test_the_ways_measured_on_an_iphone(self):
        """With an accent, also where a sign of its own takes as many keys, such as Ë with Option and Shift."""
        table, dead = keymap.LAYOUTS["ch"]
        for char, accent, key in (("^", "E12", " "), ("`", "sE12", " "), ("~", "oB06", " "), ("¨", "D12", " "),
                                  ("Ä", "D12", "A"), ("Ë", "D12", "E"), ("Ï", "D12", "I"), ("ë", "D12", "e")):
            self.assertEqual(dead[char], [place(accent), table[key]], char)

    def test_countries_that_share_a_layout(self):
        for one, other in (("de", "at"), ("fr", "be"), ("us-intl", "br"), ("se", "fi")):
            self.assertEqual(keymap.LAYOUTS[one], keymap.LAYOUTS[other])


class Typing(Case):
    @each_layout
    def test_a_new_line_does_not_send_the_message(self, name):
        """In a chat Enter sends. Only the step «key enter» presses it alone."""
        for text in ("a\nb", "a\r\nb"):
            reports, _ = typing(text, name)
            self.assertIn((SHIFT, 0x28), reports)
            self.assertNotIn((0, 0x28), reports)
            self.assertEqual(read(reports, name)[0], "a\nb")
        self.assertEqual(chord("enter"), (0, 0x28))

    @each_layout
    def test_no_text_presses_a_shortcut_or_enter(self, name):
        rng, ranges = random.Random(name), ((0, 0x20), (0, 0x250), (0x2000, 0x2300), (0x1F000, 0x1FA00))
        keys = {0, *apple.CODES, apple.SPACE, apple.TAB}
        for _ in range(20):
            text = "".join(chr(rng.randrange(*rng.choice(ranges))) for _ in range(150))
            reports, _ = typing(text, name)
            self.assertFalse([r for r in reports if r[0] & ~(SHIFT | ALT) or r[1] not in keys and r != (SHIFT, apple.ENTER)])

    def test_a_key_is_let_go_before_it_comes_again(self):
        for text in ("bookkeeper jazz", "AAaa", "??  ..", "\u00c4\u00c4 \u00ea", "a@@b"):
            reports, _ = typing(text)
            self.assertEqual(reports[-1], (0, 0))
            for (_, one), (_, two) in pairwise(reports):
                self.assertFalse(one and one == two, text)

    def test_from_key_to_key_without_letting_go(self):
        self.assertEqual([code > 0 for _, code in typing("hallo")[0]], [True, True, True, False, True, True, False])  # only between the two l

    def test_a_modifier_goes_down_first_and_up_last(self):
        code, mods = keymap.LAYOUTS["ch"][0]["?"]
        self.assertEqual(typing("a?a")[0], [(0, 4), (0, 0), (mods, 0), (mods, code), (mods, 0), (0, 0), (0, 4), (0, 0)])

    def test_nothing_to_type(self):
        self.assertEqual(typing(""), ([], []))
        self.assertEqual(typing("\r"), ([], []))

    def test_what_no_key_gives_is_reported_in_order(self):
        reports, skipped = typing("a\u263ab\u4e2dc")
        self.assertEqual((read(reports, "ch")[0], skipped), ("abc", ["\u263a", "\u4e2d"]))

    def test_a_letter_and_its_accent_in_two_code_points(self):
        self.assertEqual(typing("e\u0301"), typing("\u00e9"))

    def test_typographic_signs_arrive_or_become_plain_all_together(self):
        text = "\u201eA\u201c \u2013 it\u2019s\u2026"
        self.assertEqual(read(typing(text, "de")[0], "de")[0], text)
        self.assertEqual(read(typing(text, "ch")[0], "ch")[0], "\"A\" - it's...")  # it lacks the first sign
        self.assertEqual(typing(text, "ch")[1], [])
        self.assertEqual(read(typing("Stra\u00dfe \u201e", "ch")[0], "ch")[0], "Stra\u00dfe \"")

    def test_spaces_and_hyphens_that_only_hold_lines_together(self):
        text = "10\u00a0km\u202f! E\u2011Mail"
        self.assertEqual(read(typing(text)[0], "ch")[0], "10 km ! E-Mail")
        self.assertTrue(can_type(text))


class Shortcuts(Case):
    @each_layout
    def test_the_key_that_carries_the_letter(self, name):
        for letter in "abcdefghijklmnopqrstuvwxyz":
            mods, code = chord(f"cmd+{letter}", name)
            self.assertEqual((mods, read([(0, code)], name)[0]), (CMD, letter))

    def test_letters_that_lie_elsewhere(self):
        for keys, code in {"ch z": 0x1C, "us z": 0x1D, "hu y": 0x1D, "fr a": 0x14, "fr z": 0x1A, "fr m": 0x33, "tr i": 0x34}.items():
            name, letter = keys.split()
            self.assertEqual(chord(f"cmd+{letter}", name), (CMD, code), keys)

    @each_layout
    def test_digits_are_keys_and_not_characters(self, name):
        """The French and Czech digits need Shift. Cmd+3 must not become Cmd+Shift+3, which takes a screenshot."""
        for digit, code in zip("123456789", range(0x1E, 0x27), strict=True):
            self.assertEqual(chord(f"cmd+{digit}", name), (CMD, code))
        self.assertEqual(chord("cmd+shift+3", name), (CMD | SHIFT, 0x20))
        self.assertEqual(chord("3", "fr"), (SHIFT, 0x20))
        self.assertEqual(chord("3", "de"), (0, 0x20))

    def test_names_of_keys(self):
        for keys, want in {
            "cmd+shift+z": (CMD | SHIFT, 0x1C), "Ctrl+Alt+Del": (CTRL | ALT, 0x4C), "shift+tab": (SHIFT, 0x2B), "f12": (0, 0x45),
            "option+": (ALT, 0), "shift": (SHIFT, 0), "+": (SHIFT, 0x1E), "cmd++": (CMD | SHIFT, 0x1E), "cmd+?": (CMD | SHIFT, 0x2D),
        }.items():
            self.assertEqual(chord(keys), want, keys)

    def test_delete_is_the_key_that_apple_calls_so(self):
        """It takes away the character left of the cursor. The other key does nothing at the end of a text, and an AI would press it again and again."""
        for name, code in {"delete": 0x2A, "backspace": 0x2A, "forwarddelete": 0x4C, "forward_delete": 0x4C, "del": 0x4C}.items():
            self.assertEqual(chord(name), (0, code), name)
            self.assertEqual(chord(f"Option+{name}"), (ALT, code), name)
        self.assertEqual(apple.Keyboard("ch").write("Hallo", *chord("delete")), "Hall")
        help_text = STEPS["key"][2]
        self.assertRegex(help_text, r"\bdelete\b.*left.*\bforwarddelete\b.*right")

    def test_unknown_keys(self):
        for keys in ("hyper", "hyper+a", "cmd+\u4e2d", "", "a+b", "cmd+\u00f1"):
            with self.subTest(keys), self.assertRaises(ValueError):
                chord(keys)
        self.assertEqual(chord("cmd+\u00f1", "es"), (CMD, 0x33))


class Splitting(Case):
    def test_parts_in_order(self):
        self.assertEqual(split("Hi \U0001f600, ok"), [("Hi ", True), ("\U0001f600", False), (", ok", True)])
        self.assertEqual(split("only keys"), [("only keys", True)])
        self.assertEqual(split("\u4f60\u597d"), [("\u4f60\u597d", False)])
        self.assertEqual(split(""), [])
        self.assertEqual(split("a\r\nb"), [("a\r\nb", True)])

    def test_the_layout_decides(self):
        self.assertEqual(split("a\u0142", "de"), [("a", True), ("\u0142", False)])
        self.assertEqual(split("a\u0142", "pl"), [("a\u0142", True)])

    def test_an_emoji_stays_whole(self):
        for emoji in EMOJIS:
            with self.subTest(emoji.encode("unicode_escape")):
                self.assertEqual(split(f"a{emoji}b", "us"), [("a", True), (emoji, False), ("b", True)])

    def test_an_accent_stays_with_its_letter(self):
        self.assertEqual(split("cafe\u0301"), [("cafe\u0301", True)])
        self.assertEqual(split("ax\u0301b"), [("a", True), ("x\u0301", False), ("b", True)])

    @each_layout
    def test_random_mixtures(self, name):
        rng = random.Random(3)
        for _ in range(30):
            pieces = [rng.choice(EMOJIS) if rng.random() < 0.2 else rng.choice(characters(name) + "\u4e2d\u05d0") for _ in range(150)]
            text = "".join(pieces)
            parts = split(text, name)
            self.assertEqual("".join(part for part, _ in parts), text)
            self.assertEqual([typed for typed, _ in groupby(typed for _, typed in parts)], [typed for _, typed in parts])  # they alternate
            self.assertTrue(all(can_type(part, name) == typed for part, typed in parts))
            ends, at = set(), 0
            for part, _ in parts:
                at += len(part)
                ends.add(at)
            at = 0
            for piece in pieces:
                self.assertFalse(ends & set(range(at + 1, at + len(piece))), "torn apart")
                at += len(piece)


if __name__ == "__main__":
    unittest.main()


class Field:
    """A text field on an iPhone with this layout. Without a screen in between, reading makes no mistakes."""

    def __init__(self, layout, text=""):
        self.keyboard, self.text, self.reports, self.down = apple.Keyboard(layout), text, [], 0

    async def type_raw(self, reports):
        self.reports += reports
        for mods, code in reports:
            if code and code != self.down:
                self.text = self.keyboard.write(self.text, mods, code)
            self.down = code

    async def read(self):
        return self.text

    def presses(self):
        """[(modifiers, code)] of every key that went down."""
        return [new for old, new in pairwise([(0, 0), *self.reports]) if new[1] and new[1] != old[1]]


class Misread(Field):
    """One line of the search for the layout is read as if another layout had typed it, or without its signs."""

    def __init__(self, layout, other, line):
        super().__init__(layout)
        self.other, self.line, self.lines = other and Field(other), line, 0

    async def type_raw(self, reports):
        await super().type_raw(reports)
        if self.other:
            await self.other.type_raw(reports)
        self.lines += BACKSPACE not in {code for _, code in reports}

    async def read(self):
        if self.lines != self.line:
            return self.text
        return self.other.text if self.other else self.text and "euro sport"


BACKSPACE = keymap.NAMED["backspace"]
DIFFERENT = [name for name in apple.TABLES if name not in ("at", "be", "br", "fi")]


def found_as(name):
    """Austria is found as Germany: the layouts are the same."""
    return {"at": "de", "be": "fr", "br": "us-intl", "fi": "se"}.get(name, name)


class Finding(Case):
    def find(self, field, patience=0.05):
        with mock.patch.object(keymap, "PATIENCE", patience):
            return asyncio.run(keymap.detect(field.type_raw, field.read))

    @each_layout
    def test_every_layout_is_found(self, name):
        field = Field(name)
        self.assertEqual((self.find(field), field.text), (found_as(name), ""))

    @each_layout
    def test_it_presses_few_keys_and_only_those_with_characters(self, name):
        field = Field(name)
        self.find(field)
        presses = field.presses()
        self.assertLessEqual({mods for mods, _ in field.reports}, {0, SHIFT, ALT, ALT | SHIFT})
        self.assertLessEqual({code for _, code in presses}, {*apple.CODES, BACKSPACE})  # no Enter, no Tab, no space bar
        self.assertLessEqual(sum(code != BACKSPACE for _, code in presses), 54)

    @each_layout
    def test_capitals_and_typographic_quotes_change_nothing(self, name):
        for quotes in "\u201c\u2018", "\u201d\u2019", "\u201e\u201a", "\u00ab\u2039":  # in German, Swiss and others
            field = Field(name)

            async def read(field=field, quotes=quotes):
                return field.text.upper().replace('"', quotes[0]).replace("'", quotes[1])

            field.read = read
            self.assertEqual(self.find(field), found_as(name), quotes)

    def test_one_misread_line_never_makes_another_layout_of_it(self):
        """And one that could not be read at all does not cost the answer."""
        async def run():
            for name, other, line in product(DIFFERENT, [*DIFFERENT, None], range(1, 5)):
                field = Misread(name, other, line)
                found = await keymap.detect(field.type_raw, field.read)
                self.assertIn(found, (name, None) if other else (name,), (name, other, line))
                self.assertEqual(field.text, "")

        with mock.patch.object(keymap, "PATIENCE", 0):
            asyncio.run(run())

    @each_layout
    def test_a_layout_that_is_not_in_the_tables_is_not_guessed(self, name):
        others = {n: table for n, table in keymap.LAYOUTS.items() if found_as(n) != found_as(name)}
        with mock.patch.object(keymap, "LAYOUTS", others):
            field = Field(name)
            found = self.find(field, 0)
        self.assertEqual((found, field.text), ({"hr": "si", "si": "hr"}.get(name), ""))  # these two differ in y, z and two signs

    def test_another_script_or_other_letters(self):
        field = Field("us")
        letters = [key for key, char in field.keyboard.chars.items() if char.isalpha()]
        field.keyboard.chars |= dict(zip(letters, [field.keyboard.chars[key] for key in reversed(letters)], strict=True))
        self.assertEqual((self.find(field, 0), field.text), (None, ""))

    def test_a_field_with_a_text_is_left_alone(self):
        field = Field("ch", "Dear Anna")
        self.assertEqual((self.find(field), field.text, field.reports), (None, "Dear Anna", []))

    def test_nothing_that_can_be_read(self):
        for seen in "", "?", "euro sport":
            field = Field("ch")

            async def read(field=field, seen=seen):
                return field.text and seen

            field.read = read
            self.assertEqual((self.find(field, 0), field.text), (None, ""))

    def test_no_field_at_all(self):
        field = Field("ch")

        async def read():
            return None

        field.read = read
        self.assertEqual((self.find(field, 0), field.reports), (None, []))

    def test_a_picture_that_comes_late(self):
        field = Field("de")
        shown = [(0, "")]

        async def read():
            shown.append((time.monotonic(), field.text))
            return next(text for when, text in reversed(shown) if when <= time.monotonic() - 0.12)

        field.read = read
        self.assertEqual((self.find(field, 1), field.text), ("de", ""))

    def test_text_that_stays_is_deleted_again_and_then_it_gives_up(self):
        for lost, result, lines in (1, "de", 2), (9, None, 1):
            field, deletions = Field("de"), []

            async def type_raw(reports, field=field, deletions=deletions, lost=lost):
                deletions += [1] * (BACKSPACE in {code for _, code in reports})
                if not deletions or len(deletions) > lost or BACKSPACE not in {code for _, code in reports}:
                    await Field.type_raw(field, reports)

            field.type_raw = type_raw
            self.assertEqual(self.find(field), result)
            self.assertEqual(len(deletions), lines + 1)

    def test_a_field_that_disappears(self):
        """The search closes, and the cursor is in a chat with a draft: nothing more may be typed or deleted there."""
        for last in range(1, 5):  # the last keys that still go to the search: a line, its deletion, the next line, its deletion
            search, chat, sent = Field("us"), Field("us", "Dear Anna"), []

            async def type_raw(reports, search=search, chat=chat, sent=sent, last=last):
                sent.append(reports)
                await (search if len(sent) <= last else chat).type_raw(reports)

            async def read(search=search, sent=sent, last=last):
                return search.text if len(sent) < last else None

            field = mock.Mock(type_raw=type_raw, read=read)
            self.assertEqual((self.find(field, 0), chat.text, len(sent)), (None, "Dear Anna", last), last)

    def test_an_error_leaves_an_empty_field(self):
        class Broken(Field):
            async def read(self):
                if self.text and self.broken == "read":
                    raise OSError("no picture")
                return self.text

            async def type_raw(self, reports):
                broken, self.broken = self.broken, self.broken.replace("type", "")
                await super().type_raw(reports[:20] if broken == "type" else reports)
                if broken == "type":
                    raise OSError("no connection")

        for broken, message in ("read", "no picture"), ("type", "no connection"):
            field = Broken("ch")
            field.broken = broken
            with self.assertRaisesRegex(OSError, message):
                self.find(field)
            self.assertEqual(field.text, "")


class Phone(IPhone):
    """The drawn iPhone with the layouts of apple.py. It is only drawn when somebody looks."""

    def __init__(self, layout, search):
        self.keyboard = apple.Keyboard(layout)
        super().__init__(fps=200)
        self.page, self.focus, self.search = "Notes", True, "" if search else None

    def _press(self, mods, code):
        if self.search is None:
            self.notes = self.keyboard.write(self.notes, mods, code)
        else:
            self.search = self.keyboard.write(self.search, mods, code)

    def _frame(self):
        return None

    def _publish(self, picture):
        """Nobody looks at every picture."""

    async def type_raw(self, reports):
        for mods, code in reports:
            await self.send("keys", bytes([mods, 0, code, 0, 0, 0, 0, 0]))

    async def read(self):
        with self.lock:
            picture = Image.fromarray(self._draw())
        if self.search is not None:
            return spotlight.find(picture, H).text
        return " ".join(line.text for line in ocr.read(picture, (20, FIRST, 480, FIRST + 60)))


@unittest.skipUnless(HAS_WINRT, "winrt is missing: run the tests with the project's own Python")
class OnTheScreen(Case):
    """With the recognition of Windows. It may be unsure now and then, but never wrong."""

    def unsure(self, names, search):
        out = []
        for name in names:
            phone = Phone(name, search)
            try:
                found = asyncio.run(keymap.detect(phone.type_raw, phone.read))
            finally:
                phone.close()
            self.assertIn(found, (found_as(name), None), name)
            self.assertFalse(phone.search or phone.notes, name)
            out += [name] * (found is None)
        return out

    def test_every_layout_in_the_search_of_the_iphone(self):
        self.assertLessEqual(len(self.unsure(DIFFERENT, True)), 3)

    def test_some_layouts_in_a_note(self):
        self.assertLessEqual(len(self.unsure(DIFFERENT[::4], False)), 1)
