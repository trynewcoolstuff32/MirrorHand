# SPDX-License-Identifier: FSL-1.1-MIT
"""When MirrorHand types the PIN of its receiver, and above all when it does not: on a locked iPhone digits count as its passcode."""

import asyncio
import logging
import math
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import keymap, pin
from mirrorhand.control import Control
from mirrorhand.hands import Hands
from mirrorhand.model import PhoneError
from mirrorhand.pin import Pin

UP = bytes(8)


class Radio:
    """iphones: who is connected. used: which one gets the reports."""

    def __init__(self):
        self.iphones, self.used = ["one"], "one"

    def here(self):
        return self.iphones

    def device(self):
        return self.used


class Receiver:
    pin, asks_pin, shown = "4071", None, None


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sent, self.after = [], lambda n: None  # after: called with the number of reports once each has arrived
        self.radio, self.receiver = Radio(), Receiver()
        self.control = Control(Hands(self.send), "secret")
        self.pin = Pin(self.control, self.radio, self.receiver)
        self.pin.wanted = True
        self.enterContext(mock.patch.object(pin, "DIALOG", 0.05))
        logging.getLogger("pin").setLevel(logging.INFO)

    async def send(self, kind, data):
        self.sent.append(bytes(data))
        self.after(len(self.sent))

    async def asked(self, begin=True):
        """An iPhone asks for the PIN, a moment after the person has begun. What stands in its field in the end."""
        self.receiver.asks_pin = None
        if begin:
            self.pin.expect()
        self.receiver.asks_pin = time.monotonic()
        self.pin.asked()
        await self.pin.task
        return self.typed()

    def typed(self):
        digits = {code: letter for letter in "0123456789" for _, code in keymap.typing(letter, self.control.hands.layout)[0] if code}
        return "".join(digits[code] for code in self.keys())

    def keys(self):
        return [report[2] for report in self.sent if report[2]]


class Typed(Case):
    async def test_the_pin_is_typed_once(self):
        self.assertEqual(await self.asked(), "4071")
        self.assertEqual(self.sent[-1], UP)

    async def test_nothing_but_digits(self):
        """Enter would send what stands in a chat, and on a locked iPhone it would try a passcode with letters."""
        await self.asked()
        self.assertEqual(len(self.keys()), 4)

    async def test_with_the_keyboard_that_the_iphone_expects(self):
        self.control.hands.layout = "fr"
        self.assertEqual(await self.asked(), "4071")
        self.assertEqual({report[0] for report in self.sent if report[2]}, {2})  # there digits need Shift

    async def test_the_question_was_there_before_the_window(self):
        self.receiver.asks_pin = time.monotonic()
        self.pin.asked()
        await self.pin.task
        self.assertEqual(self.sent, [])
        self.pin.expect()
        await self.pin.task
        self.assertEqual(self.typed(), "4071")

    async def test_the_next_iphone_gets_it_once_this_one_has_got_in(self):
        await self.asked()
        self.pin.right()
        self.assertEqual(await self.asked(), "4071" * 2)

    async def test_it_waits_for_a_gesture_that_is_under_way(self):
        self.pin.expect()
        async with self.control.lock:
            self.receiver.asks_pin = time.monotonic()
            self.pin.asked()
            await asyncio.sleep(0.2)
            self.assertEqual(self.sent, [])
        await self.pin.task
        self.assertEqual(self.typed(), "4071")

    async def test_the_log_does_not_say_it(self):
        with self.assertLogs("pin", logging.INFO) as logs:
            await self.asked()
            await self.asked()
        self.assertNotIn("4071", " ".join(logs.output))


class NotTyped(Case):
    async def refused(self, why, **asked):
        with self.assertLogs("pin", logging.INFO) as logs:
            self.assertEqual(await self.asked(**asked), "")
        self.assertIn(why, logs.output[-1])

    async def test_without_the_person(self):
        await self.refused("nobody has begun to connect", begin=False)

    async def test_after_an_iphone_has_got_in(self):
        self.pin.expect()
        self.pin.right()
        await self.refused("nobody has begun to connect", begin=False)

    async def test_a_minute_after_the_person_has_begun(self):
        self.pin.expect()
        self.pin.begun -= pin.BEGUN + 1
        await self.refused("nobody has begun to connect", begin=False)

    async def test_turned_off(self):
        self.pin.wanted = False
        await self.refused("turned off")

    async def test_nobody_or_several_are_connected(self):
        """With two iPhones nobody knows which one asks. The other one may be locked."""
        for iphones, used in ([], None), (["one", "two"], "one"), (["one"], None), (["two"], "one"):
            with self.subTest(iphones):
                self.radio.iphones, self.radio.used = iphones, used
                await self.refused("not exactly one iPhone")

    async def test_while_a_picture_is_there(self):
        self.receiver.shown = "id", "Zoe", "iPhone14,8"
        await self.refused("already")

    async def test_a_question_that_is_old(self):
        """After 30 s without a touch the iPhone locks itself."""
        self.pin.expect()
        self.receiver.asks_pin = time.monotonic() - pin.ASKED - 1
        self.pin.asked()
        await self.pin.task
        self.assertEqual(self.sent, [])

    async def test_never_a_second_time_without_success(self):
        """A stranger in the Wi-Fi could ask again and again while this iPhone is locked. After some wrong ones it stays locked for minutes."""
        await self.asked()
        for _ in range(3):
            self.assertEqual(await self.asked(), "4071")

    async def test_two_questions_at_the_same_moment(self):
        self.pin.expect()
        self.receiver.asks_pin = time.monotonic()
        self.pin.asked()
        first = self.pin.task
        self.pin.asked()
        await asyncio.gather(first, self.pin.task)
        self.assertEqual(self.typed(), "4071")

    async def test_what_changes_before_the_first_digit(self):
        """It has not been tried then, so the next question counts."""
        def gone():
            self.receiver.asks_pin = None

        def turned_off():
            self.pin.wanted = False

        def another():
            self.radio.iphones = ["one", "two"]

        for change in gone, turned_off, another:
            with self.subTest(change.__name__):
                self.radio.iphones, self.pin.wanted = ["one"], True
                asyncio.get_running_loop().call_later(0.01, change)
                self.assertEqual(await self.asked(), "")
        self.radio.iphones = ["one"]
        self.assertEqual(await self.asked(), "4071")

    async def test_what_changes_between_two_digits(self):
        def after(n):
            if self.typed() == "40":
                self.receiver.asks_pin = None

        self.after = after
        self.assertEqual(await self.asked(), "40")
        self.assertEqual(self.sent[-1], UP)
        self.assertEqual(await self.asked(), "40")  # these two were a try

    async def test_bluetooth_breaks_off(self):
        async def broken(kind, data):
            raise PhoneError("NO_BLUETOOTH", "the iPhone has gone")

        self.control.hands = Hands(broken)
        await self.refused("NO_BLUETOOTH")


class Begun(unittest.TestCase):
    def test_nothing_is_expected_at_the_start(self):
        fresh = Pin(None, None, None)
        self.assertEqual((fresh.begun, fresh.tried, fresh.wanted), (-math.inf, False, False))  # wanted: until the settings are read


if __name__ == "__main__":
    unittest.main()
