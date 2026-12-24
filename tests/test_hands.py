# SPDX-License-Identifier: FSL-1.1-MIT
"""Gestures and keys as reports, checked by a model of the iPhone that reads them as iOS does.

The time is that of tests/clock.py: a slow PC changes no distance between two reports. How the hands fare on a busy PC is said by Busy.
"""

import asyncio
import math
import random
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import hands, keymap
from mirrorhand.hands import BETWEEN, CONSUMER, FAR, NEAR, SEEN, SLOWLY, TOP, TREMBLES, WAITING, Hands
from mirrorhand.model import PhoneError
from tests.clock import Clock, Loop


class Reader:
    """Reads reports like an iPhone: which characters appear, where fingers go down, move and lift."""

    def __init__(self, layout="ch", fail=()):
        table, dead = keymap.LAYOUTS[layout]
        self.chars = {(code, mods): c for c, (code, mods) in table.items()}
        self.dead = {(first, second): c for c, (first, second) in dead.items()}
        self.accents = {first for first, _ in self.dead}
        self.text, self.accent, self.down, self.mods = "", None, (), 0
        self.fingers, self.events, self.log = {}, [], []
        self.fail = dict.fromkeys(fail) if not isinstance(fail, dict) else dict(fail)

    async def send(self, kind, data):
        n = len(self.log)
        self.log.append((kind, bytes(data), time.perf_counter()))
        if n in self.fail:
            raise self.fail[n] or PhoneError("NOT_DELIVERED", "test")
        getattr(self, kind)(data)
        await asyncio.sleep(0)

    def keys(self, data):
        assert len(data) == 8
        codes = tuple(c for c in data[2:] if c)
        for code in [c for c in codes if c not in self.down]:
            self.press(code, data[0])
        self.down, self.mods = codes, data[0]

    def press(self, code, mods):
        if self.accent:
            self.text += self.dead.get((self.accent, (code, mods)), "✗")
            self.accent = None
        elif (code, mods) in self.accents:
            self.accent = code, mods
        else:
            self.text += self.chars.get((code, mods), "✗")

    def touch(self, data):
        assert len(data) == 13
        now = {}
        for i in range(data[12]):
            down, n = data[i * 6], data[i * 6 + 1]
            spot = int.from_bytes(data[i * 6 + 2: i * 6 + 4], "little"), int.from_bytes(data[i * 6 + 4: i * 6 + 6], "little")
            if not down:
                if n in self.fingers:  # else it has been lifted before: nothing happens
                    assert self.fail or self.fingers[n] == spot, "lifted somewhere else: iOS would see a jump"
                    self.events.append(("up", n, *spot))
            else:
                self.events.append(("move" if n in self.fingers else "down", n, *spot))
                now[n] = spot
        self.fingers = now

    def consumer(self, data):
        self.events.append(("consumer", int.from_bytes(data, "little")))


class Busy(Reader):
    """The PC has so much to do that the answers come late. The reports themselves go out at once, apart from the lost ones.
    first: how long the first reports take, if that differs."""

    def __init__(self, delay, lost=(), first=()):
        super().__init__(fail=lost)
        self.delay, self.first, self.waiting, self.most = delay, list(first), 0, 0

    async def send(self, kind, data):
        n = len(self.log)
        self.log.append((kind, bytes(data), time.perf_counter()))
        if n not in self.fail:
            getattr(self, kind)(data)
        self.waiting += 1
        self.most = max(self.most, self.waiting)
        await asyncio.sleep(self.first.pop(0) if self.first else self.delay)
        self.waiting -= 1
        if n in self.fail:
            raise PhoneError("NOT_DELIVERED", "test")

    def gap(self, a, b):
        return self.log[b][2] - self.log[a][2]


class Case(unittest.IsolatedAsyncioTestCase):
    def loop_factory(self):
        self.clock = Clock()
        return Loop(self.clock)

    def setUp(self):
        self.enterContext(self.clock.rules(sys.modules[__name__]))
        self.use(Reader())

    def use(self, phone):
        self.phone, self.hands = phone, Hands(phone.send)
        self.hands.calm = math.inf  # it never looks whether the way is free, so the numbers of the reports are sure

    def failing(self, *numbers, error=None):
        self.use(Reader(fail=dict.fromkeys(numbers, error)))


class ByNumber(Reader):
    """Takes the new keys of a report in the order of their numbers, as the driver does that Apple has published. Nobody knows which one is the iPhone."""

    def keys(self, data):
        super().keys(data[:2] + bytes(sorted(c for c in data[2:] if c)).ljust(6, b"\0"))


class Together(Case):
    TEXTS = "Hello world, how are you?", "ABBA AbBa aab ba", "Grüsse aus ZÜRICH, 12.50 €", "abcdefghijklmnop", "a", "êë Ê", "x\ny", "((a[b]c))"

    async def test_the_same_text_arrives_in_whatever_order_ios_reads(self):
        rng = random.Random(8)
        chars = [c for part in keymap.LAYOUTS["ch"] for c in part]
        for text in (*self.TEXTS, "".join(rng.choices(chars, k=400))):
            for reader in Reader, ByNumber:
                for together in range(1, 7):
                    self.use(reader())
                    self.assertEqual(await self.hands.type(text, together=together), "")
                    self.assertEqual((self.phone.text, self.phone.down, self.phone.mods), (text, (), 0), (reader, together))

    async def test_it_needs_fewer_reports(self):
        text, used = "Bitte bring die Unterlagen und einen warmen Pullover mit, es wird am Abend ziemlich kalt.", {}
        for together in 0, 1, 2, 6:
            self.use(Reader())
            await self.hands.type(text, together=together)
            used[together] = len(self.phone.log)
        self.assertLess(used[6], 0.65 * used[0])
        self.assertLess(used[2], 0.8 * used[0])

    async def test_never_more_keys_than_a_report_holds(self):
        await self.hands.type("abcdefghijklmnop", together=99)
        self.assertEqual(max(sum(c > 0 for c in data[2:]) for _, data, _ in self.phone.log), 6)

    async def test_nothing_changes_unless_it_is_wanted(self):
        await self.hands.type("abcdef")
        self.assertEqual({sum(c > 0 for c in data[2:]) for _, data, _ in self.phone.log}, {0, 1})


class Typing(Case):
    async def test_every_character_of_two_layouts(self):
        asyncio.get_running_loop().set_debug(False)  # it notes for each of 5000 reports where it came from: that takes half a minute
        for name in ("ch", "us"):  # the others: test_keyboards.py
            with self.subTest(name):
                chars = [c for part in keymap.LAYOUTS[name] for c in part]
                rng = random.Random(4)
                text = "".join(chars) + "".join(rng.choices(chars, k=2000))
                phone = Reader(name)
                self.assertEqual(await Hands(phone.send, name).type(text), "")
                self.assertEqual(phone.text, text)
                self.assertEqual(phone.down, ())

    async def test_equal_characters_in_a_row(self):
        await self.hands.type("aa  AA ``..::")
        self.assertEqual(self.phone.text, "aa  AA ``..::")

    async def test_ordinary_text_needs_about_one_report_per_character(self):
        """And one more after every seventh, so that no key is down while the next ones are on their way."""
        text = "this sentence has only plain letters"
        await self.hands.type(text)
        self.assertLessEqual(len(self.phone.log), len(text) * 8 / 7 + 2)

    async def test_what_the_keyboard_lacks(self):
        self.assertEqual(await self.hands.type("a\U0001f600b\u4e2dc"), "\U0001f600\u4e2d")
        self.assertEqual(self.phone.text, "abc")

    async def test_all_of_a_text_or_nothing(self):
        with self.assertRaises(PhoneError) as caught:
            await self.hands.type("a\U0001f600b\u4e2d\U0001f600c", whole=True)
        self.assertEqual((caught.exception.code, self.phone.log), ("NOT_TYPED", []))
        self.assertIn("no \U0001f600 \u4e2d;", caught.exception.detail)  # each of them once
        self.assertEqual(await self.hands.type("abc", whole=True), "")
        self.assertEqual(self.phone.text, "abc")

    async def test_typographic_characters_become_plain_ones(self):
        await self.hands.type("\u201eA\u201c \u2013 it\u2019s\u2026\r\nx\u00a0y")
        self.assertEqual(self.phone.text, "\"A\" - it's...\nx y")

    async def test_nothing_to_type(self):
        await self.hands.type("")
        self.assertEqual(self.phone.log, [])

    async def test_an_error_in_the_middle_leaves_no_key_down(self):
        self.failing(3)
        with self.assertRaises(PhoneError):
            await self.hands.type("hello")
        self.assertEqual(self.phone.down, ())
        self.assertEqual(self.phone.log[-1][:2], ("keys", bytes(8)))

    async def test_stopping_in_the_middle_leaves_no_key_down(self):
        task = asyncio.ensure_future(self.hands.type("abcdefgh" * 500))
        while len(self.phone.log) < 100:
            await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertLess(len(self.phone.log), 4000)
        self.assertEqual((self.phone.down, self.phone.mods), ((), 0))


class Keys(Case):
    async def test_a_shortcut_presses_the_modifier_first_and_lets_it_go_last(self):
        await self.hands.key("cmd+l")
        self.assertEqual([d[:3] for _, d, _ in self.phone.log], [bytes([8, 0, c]) for c in (0, 15, 0)] + [bytes(3)])

    async def test_shortcuts_follow_the_layout(self):
        self.assertEqual(keymap.chord("cmd+z", "ch"), (8, 0x1C))  # the key that is labelled Z
        self.assertEqual(keymap.chord("cmd+z", "us"), (8, 0x1D))
        self.assertEqual(keymap.chord("cmd++", "ch"), (8 | 2, 0x1E))
        self.assertEqual(keymap.chord("ctrl+shift+tab"), (1 | 2, 0x2B))
        self.assertEqual(keymap.chord("shift"), (2, 0))
        self.assertEqual(keymap.chord("cmd+"), (8, 0))
        self.assertEqual(keymap.chord("?", "us"), (2, 0x38))

    async def test_unknown_keys(self):
        for combo in ("cmd+nope", "hyper+a", "", "a+b", "enter nope"):  # of several, not even the first is pressed
            with self.subTest(combo), self.assertRaises(ValueError):
                await self.hands.key(combo)
        self.assertEqual(self.phone.log, [])

    async def test_several_keys_one_after_the_other(self):
        await self.hands.key("a cmd+l enter", hold=0)
        self.assertEqual([d[2] for _, d, _ in self.phone.log if d[2]], [4, 15, 0x28])

    async def test_repeating(self):
        await self.hands.key("backspace", repeat=3, hold=0)
        self.assertEqual([d[2] for _, d, _ in self.phone.log], [0x2A, 0] * 3)

    async def test_a_lost_release_is_sent_again(self):
        self.failing(1, 2)  # the release gets lost, the second one too, the third arrives
        await self.hands.key("backspace", hold=0)
        self.assertEqual((self.phone.down, len(self.phone.log)), ((), 4))
        self.failing(1, 2, 3)
        with self.assertRaises(PhoneError):
            await self.hands.key("backspace", hold=0)
        self.assertEqual(self.phone.down, (0x2A,))
        await self.hands.key("a", hold=0)  # the next one first lets go of what may still be down
        self.assertEqual([d[2] for _, d, _ in self.phone.log[4:]], [0, 4, 0])

    async def test_without_a_connection_there_is_nothing_to_release(self):
        """But the gesture was cut off: iOS cancels a touch whose screen has gone, so nobody may take it for done."""
        for gesture in (lambda: self.hands.key("a", hold=0), lambda: self.hands.tap(1, 1), lambda: self.hands.consumer("home")):
            self.failing(*range(1, 9), error=PhoneError("NO_BLUETOOTH"))
            with self.assertRaises(PhoneError):
                await gesture()
            self.assertLessEqual(len(self.phone.log), 3)
            self.assertEqual((self.hands.fingers, self.hands.held, self.hands.button), ({}, b"", False))

    async def test_live_keys(self):
        await self.hands.keys(2, [4, 5, 6, 7, 8, 9, 10])
        self.assertEqual(self.phone.log[-1][1], bytes([2, 0, 4, 5, 6, 7, 8, 9]))
        await self.hands.rest()
        self.assertEqual(self.phone.log[-1][1], bytes(8))
        n = len(self.phone.log)
        await self.hands.rest()
        self.assertEqual(len(self.phone.log), n)

    async def test_home_is_released_even_after_an_error(self):
        await self.hands.consumer("home")
        self.assertEqual(self.phone.events, [("consumer", CONSUMER["home"]), ("consumer", 0)])
        self.failing(0)
        with self.assertRaises(PhoneError):
            await self.hands.consumer("home")
        self.assertEqual(self.phone.events, [("consumer", 0)])
        with self.assertRaises(ValueError):
            await self.hands.consumer("nope")

    async def test_the_app_switcher_is_home_pressed_twice(self):
        await self.hands.consumer("apps")
        self.assertEqual(self.phone.events, [("consumer", CONSUMER["home"]), ("consumer", 0)] * 2)
        times = [t for _, _, t in self.phone.log]
        self.assertGreaterEqual(times[2] - times[1], BETWEEN * 0.9)


class Fingers(Case):
    async def test_tap(self):
        await self.hands.tap(2500, 7500)
        self.assertEqual(self.phone.events, [("down", 1, 2500, 7500), ("up", 1, 2500, 7500)])
        self.assertEqual(self.phone.log[-1][1], bytes(13))

    async def test_a_double_tap(self):
        await self.hands.tap(2500, 7500, times=2)
        self.assertEqual(self.phone.events, [("down", 1, 2500, 7500), ("up", 1, 2500, 7500)] * 2)
        self.assertTrue(0.05 < self.phone.log[2][2] - self.phone.log[1][2] < 0.3)  # iOS takes two quick taps for one double tap

    async def test_places_outside_are_moved_to_the_edge(self):
        await self.hands.tap(-5, TOP + 700.4)
        self.assertEqual(self.phone.events[0], ("down", 1, 0, TOP))
        with self.assertRaises(ValueError):
            await self.hands.tap(float("nan"), 1)
        self.assertEqual(self.phone.fingers, {})

    async def test_path(self):
        t = time.perf_counter()
        await self.hands.path([(0, 0), (100, 50), (200, 100)], pause=0.02, rest=0.05)
        self.assertGreaterEqual(time.perf_counter() - t, 0.08)
        self.assertEqual([e[0] for e in self.phone.events], ["down", *["move"] * (2 + TREMBLES), "up"])
        n = len(self.phone.log)
        for bad in ([], [(0, 0)] * 5000, [(0, 0), (1, "a")], [(0, 0), (1, float("inf"))]):
            with self.assertRaises(ValueError):
                await self.hands.path(bad)
        self.assertEqual(len(self.phone.log), n)  # not even the first point is touched

    async def test_two_fingers(self):
        h = self.hands
        await h.finger(1, "down", 100, 100)
        await h.finger(2, "down", 900, 900)
        await h.finger(1, "move", 200, 200)
        await h.finger(1, "up")
        self.assertEqual(self.phone.fingers, {2: (900, 900)})
        await h.finger(2, "move", 800, 800)
        await h.rest()
        self.assertEqual(self.phone.events[-1], ("up", 2, 800, 800))
        self.assertEqual(self.phone.fingers, {})

    async def test_a_pinch_moves_two_fingers_apart_or_together(self):
        for out, begin, end in (True, NEAR, FAR), (False, FAR, NEAR):
            with self.subTest(out=out):
                self.phone.events.clear()
                await self.hands.pinch(5000, 4000, out)
                left, right = ([e for e in self.phone.events if e[1] == n] for n in (1, 2))
                self.assertEqual((left[0], left[-1]), (("down", 1, 5000 - begin, 4000), ("up", 1, 5000 - end, 4000)))
                self.assertEqual((right[0], right[-1]), (("down", 2, 5000 + begin, 4000), ("up", 2, 5000 + end, 4000)))
                apart = [b[2] - a[2] for a, b in zip(left, right, strict=True)]
                self.assertEqual(apart, sorted(apart, reverse=not out))
                self.assertEqual((self.phone.fingers, self.phone.log[-1][1]), ({}, bytes(13)))

    async def test_a_pinch_at_the_edge_keeps_both_fingers_on_the_screen(self):
        for x in (0, TOP):
            self.phone.events.clear()
            await self.hands.pinch(x, TOP + 1)
            apart = {n: [e[2] for e in self.phone.events if e[1] == n] for n in (1, 2)}
            self.assertEqual([b - a for a, b in zip(apart[1], apart[2], strict=True)][-1], 2 * FAR)
            self.assertTrue(all(0 <= v <= TOP for v in apart[1] + apart[2]))

    async def test_strange_orders(self):
        h = self.hands
        await h.finger(1, "up")
        await h.finger(1, "move", 5, 5)
        self.assertEqual(self.phone.events, [])
        await h.finger(1, "down", 5, 5)
        await h.finger(1, "down", 6, 6)
        self.assertEqual(self.phone.fingers, {1: (6, 6)})
        for bad in ((3, "down"), (0, "down"), (1, "jump")):
            with self.assertRaises(ValueError):
                await h.finger(*bad, 1, 1)

    async def test_a_gesture_first_lifts_a_forgotten_finger(self):
        await self.hands.finger(2, "down", 9, 9)
        await self.hands.tap(1, 1)
        self.assertEqual([e[:2] for e in self.phone.events], [("down", 2), ("up", 2), ("down", 1), ("up", 1)])

    async def test_an_error_or_a_stop_never_leaves_a_finger_down(self):
        self.failing(2)
        with self.assertRaises(PhoneError):
            await self.hands.path([(0, 0), (10, 10), (20, 20), (30, 30)], pause=0.004)
        self.assertEqual(self.hands.fingers, {})
        self.assertEqual(self.phone.log[-1][1], bytes(13))

        self.failing()
        task = asyncio.ensure_future(self.hands.path([(i, i) for i in range(100)], pause=0.01))
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual((self.phone.fingers, self.phone.events[-1][0]), ({}, "up"))

        self.failing(*range(1, 99), error=PhoneError("NO_BLUETOOTH"))  # nothing is connected any more, so nothing is held
        with self.assertRaises(PhoneError):
            await self.hands.path([(0, 0), (10, 10)])
        self.assertEqual((self.hands.fingers, len(self.phone.log)), ({}, 4))


class OnABusyPC(Case):
    """Answers that took 300 ms once held every tap for so long that iOS opened the menu of an icon."""

    def busy(self, delay, *lost):
        self.use(Busy(delay, lost))

    async def test_a_tap_stays_a_tap_and_a_key_is_not_held(self):
        self.busy(0.3)
        t = time.perf_counter()
        await self.hands.tap(5, 5)
        self.assertLess(self.phone.gap(0, 1), 0.15)
        self.assertGreater(time.perf_counter() - t, 0.3)  # it returns once all of it has arrived
        self.busy(0.3)
        await self.hands.key("a")
        self.assertLess(self.phone.gap(0, 1), 0.15)
        self.busy(0.3)
        await self.hands.consumer("home")
        self.assertLess(self.phone.gap(0, 1), 0.2)

    async def test_a_finger_keeps_its_pace(self):
        self.busy(0.2)
        await self.hands.path([(i, i) for i in range(30)], pause=0.01)
        self.assertLess(self.phone.gap(0, -2), 3)  # 0.3 s on a free PC; one after the other they would take 6 s
        way = [e[2] for e in self.phone.events if e[0] != "up"]
        self.assertEqual((way, way[0], way[-1]), (sorted(way), 0, 29))  # it left out some places, but never the first and the last
        self.assertTrue(3 < len(way) < 20, way)
        self.busy(0.2)
        await self.hands.pinch(TOP / 2, 5000)
        apart = [spots[2][2] - spots[1][2] for spots in self.fingers_over_time()]
        self.assertEqual((apart[0], apart[-1]), (2 * NEAR, 2 * FAR))
        self.assertTrue(3 < len(apart) < 20, apart)

    def fingers_over_time(self):
        """After each report with two fingers down: {finger: its event}"""
        moves = [e for e in self.phone.events if e[0] != "up"]
        return [{1: a, 2: b} for a, b in zip(moves[::2], moves[1::2], strict=True)]

    async def test_a_page_stops_where_the_finger_stops(self):
        """A finger that jumps to its last place and lifts has thrown the page. And for iOS one that says nothing goes on as fast as it came."""
        self.busy(0.2)
        await self.hands.path([(i, i) for i in range(40)], pause=0.005, rest=0.04)
        way = [x for kind, _, x, _ in self.phone.events if kind != "up"]
        self.assertLess(len(way), 40, "on the way it leaves out places")
        self.assertEqual(way[-SLOWLY - TREMBLES:], [*range(40 - SLOWLY, 40), *[38, 39] * (TREMBLES // 2)])
        self.assertGreater(self.phone.gap(-3, -2), 0.19)  # it lifts only when the last of them has arrived
        self.busy(0.2)
        await self.hands.path([(0, 0), (9, 9)], pause=0.01)
        self.assertLess(self.phone.gap(1, 2), 0.15)  # a flick does not rest

    async def test_a_finger_waits_for_its_first_move_but_not_for_long(self):
        for delay, least, most in (0.05, 0.045, 0.12), (0.4, SEEN - 0.02, 0.25):
            self.busy(delay)
            await self.hands.path([(0, 0), (20, 0), (400, 0), (800, 0)], pause=0.01)
            self.assertTrue(least < self.phone.gap(1, 2) < most, (delay, self.phone.gap(1, 2)))

    async def test_while_the_next_letters_are_on_their_way_no_key_is_down(self):
        """iOS would repeat it: «f17bb1////»."""
        for careful in False, True:
            self.busy(0.1)
            await self.hands.type("Zwölf Boxkämpfer: 12 // 4 = 3", careful=careful)
            self.assertEqual(self.phone.text, "Zwölf Boxkämpfer: 12 // 4 = 3")
            waits = [i for i in range(len(self.phone.log) - 1) if self.phone.gap(i, i + 1) > 0.05]
            self.assertTrue(waits)
            self.assertEqual({self.phone.log[i][1] for i in waits}, {bytes(8)})

    async def test_a_key_that_ios_may_have_repeated_is_noted(self):
        for delay, late in (0.01, False), (0.5, True):
            for press in lambda: self.hands.key("a"), lambda: self.hands.type("ab"), lambda: self.hands.keys(0, [4]):
                self.busy(delay)
                await press()
                await self.hands.keys(0, [])
                self.assertIs(self.hands.late, late)
                self.hands.begin()
                self.assertIs(self.hands.late, False)
        await self.hands.key("shift")  # a modifier does not repeat
        self.assertIs(self.hands.late, False)

    async def test_a_tap_that_may_have_become_a_long_press_is_noted(self):
        for delay, hold, late in (0.01, 0.02, False), (0.5, 0.02, True), (0.5, 0.45, False):  # the last one was meant to be long
            self.busy(delay)
            await self.hands.tap(5, 5, hold)
            self.assertIs(self.hands.late, late, (delay, hold))
        self.busy(0.5)
        await self.hands.consumer("home")  # Siri may have come
        self.assertIs(self.hands.late, True)

    async def test_typing_does_not_wait_for_every_answer_but_does_not_pile_up_either(self):
        self.busy(0.05)
        text = "reports on their way, one after the other"
        t = time.perf_counter()
        await self.hands.type(text)
        self.assertLess(time.perf_counter() - t, 0.05 * len(text) / 2)
        self.assertEqual((self.phone.text, self.phone.down), (text, ()))
        self.assertTrue(2 < self.phone.most <= WAITING + 1, self.phone.most)

    async def test_what_got_lost_is_noticed_at_the_latest_at_the_end(self):
        for lost, gesture in (0, lambda: self.hands.tap(1, 1)), (2, lambda: self.hands.path([(0, 0), (1, 1), (2, 2)], pause=0.004)), \
                (3, lambda: self.hands.type("abcdef")), (0, lambda: self.hands.key("a")), (0, lambda: self.hands.consumer("home")):
            self.busy(0.03, lost)
            with self.assertRaises(PhoneError):
                await gesture()
            self.assertEqual((self.phone.fingers, self.phone.down, self.phone.waiting), ({}, (), 0))
            await self.hands.tap(1, 1)  # and the next one knows nothing of it

    async def test_a_live_finger_hears_of_it_when_it_is_lifted(self):
        self.busy(0.02, 0)
        await self.hands.finger(1, "down", 5, 5)
        await self.hands.finger(1, "move", 6, 6)
        with self.assertRaises(PhoneError):
            await self.hands.finger(1, "up")
        self.assertEqual(self.hands.fingers, {})
        self.busy(0.02, 0)
        await self.hands.keys(0, [4])
        with self.assertRaises(PhoneError):
            await self.hands.keys(0, [])
        self.assertEqual(self.hands.held, b"")

    async def test_a_stop_does_not_call_back_the_lifting(self):
        self.busy(0.2)
        task = asyncio.ensure_future(self.hands.tap(7, 7))
        while len(self.phone.log) < 2:
            await asyncio.sleep(0.005)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.phone.fingers, {})
        await self.hands.tap(8, 8)
        self.assertEqual([e[:3] for e in self.phone.events if e[0] == "down"], [("down", 1, 7), ("down", 1, 8)])
        self.assertEqual((self.phone.fingers, self.hands.fingers), ({}, {}))


class BeforeAGesture(Case):
    """On a busy PC a single report takes up to a second, but not every one. So it first sends some that say nothing."""

    def last_quick(self, seconds_ago, *first, delay=0.0):
        self.use(Busy(delay, first=first))
        self.hands.calm = time.perf_counter() - seconds_ago

    async def test_it_waits_until_one_is_quick(self):
        for gesture, kind in (lambda: self.hands.tap(5, 5), "touch"), (lambda: self.hands.key("a"), "keys"), (lambda: self.hands.consumer("home"), "consumer"):
            self.last_quick(60, 0.2, 0.1)
            await gesture()
            self.assertEqual([(k, any(data)) for k, data, _ in self.phone.log[:4]], [(kind, False)] * 3 + [(kind, True)])
            self.assertIs(self.hands.late, False)
        self.assertEqual(self.phone.events, [("consumer", 0)] * 3 + [("consumer", CONSUMER["home"]), ("consumer", 0)])

    async def test_right_after_a_quick_one_it_begins_at_once(self):
        self.last_quick(0)
        await self.hands.tap(5, 5)
        self.assertTrue(any(self.phone.log[0][1]))

    async def test_it_does_not_wait_for_ever(self):
        self.last_quick(60, delay=0.15)
        with mock.patch.object(hands, "PATIENCE", 0.4):
            await self.hands.tap(5, 5)
        first = [any(data) for _, data, _ in self.phone.log].index(True)
        self.assertIn(first, (1, 2, 3))  # so many empty reports fit into 0.4 s; then the finger went down

    async def test_without_a_connection_the_gesture_says_so(self):
        self.failing(*range(9), error=PhoneError("NO_BLUETOOTH", "test"))
        self.hands.calm = -math.inf
        with self.assertRaises(PhoneError) as caught:
            await self.hands.tap(5, 5)
        self.assertEqual((caught.exception.code, [any(data) for _, data, _ in self.phone.log[:2]]), ("NO_BLUETOOTH", [False, True]))


class Counting(Case):
    """After a failure only this tells whether the iPhone may have noticed anything."""

    async def test_it_notes_how_many_reports_went_out_and_when_the_first_set_out(self):
        """The news that it has arrived may come a second later, and by then the page has moved."""
        send = self.phone.send
        self.hands._send = lambda *report: asyncio.gather(send(*report), asyncio.sleep(0.03))
        for _ in range(2):  # for every command anew
            n = len(self.phone.log)
            self.hands.begin()
            self.assertEqual((self.hands.gone_out, self.hands.landed), (0, None))
            begin = time.perf_counter()
            await self.hands.path([(0, 0), (5, 5)])
            times = [t for _, _, t in self.phone.log[n:]]
            self.assertEqual((self.hands.gone_out, len(times)), (2, 4))  # lifting the finger has no effect of its own
            self.assertTrue(begin <= self.hands.landed <= times[0])

    async def test_a_report_that_was_not_delivered_does_not_count(self):
        self.failing(0)
        with self.assertRaises(PhoneError):
            await self.hands.key("a", hold=0)
        self.assertEqual((self.hands.gone_out, self.hands.landed), (0, None))  # although the release arrived


if __name__ == "__main__":
    unittest.main()
