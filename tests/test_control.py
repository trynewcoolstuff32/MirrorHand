# SPDX-License-Identifier: FSL-1.1-MIT
"""The control port over real sockets: who may move the iPhone, who has to wait, what everybody gets to know."""

import asyncio
import contextlib
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import control, hands, link, store
from mirrorhand.control import Control
from mirrorhand.hands import Hands
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError

TOKEN = "secret"
PATIENCE = 60  # s; on a PC under full load everything takes many times as long


class Clock:
    """Real time plus whatever a test skips. Once stopped, time only passes if the test says so, however slow the PC is."""

    def __init__(self):
        self.extra, self.stopped, self.asked = 0.0, None, 0

    def stop(self):
        self.stopped = self()

    def __call__(self):
        self.asked += 1
        return (time.monotonic() if self.stopped is None else self.stopped) + self.extra


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sent, self.times = [], []  # reports, and when each set out
        self.error, self.delay = None, 0.001  # what the next one raises, and how long it takes
        self.clock = Clock()
        self.hands = Hands(self.send)
        self.control = Control(self.hands, TOKEN, lambda: {"reports": len(self.sent)}, self.clock)
        self.control.connected = True
        self.taken, handle = 0, self.control.handle  # how many commands have arrived

        def takes(client, message):
            self.taken += 1
            return handle(client, message)

        self.control.handle = takes
        self.server = await self.control.serve(0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.watch_task = asyncio.ensure_future(self.control.watch_over(0.02))
        self.writers = []

    async def asyncTearDown(self):
        self.watch_task.cancel()
        for w in self.writers:
            w.close()
        self.server.close()
        await asyncio.sleep(0.01)

    async def send(self, kind, data):
        if self.error:
            raise self.error
        self.sent.append((kind, bytes(data)))
        self.times.append(time.perf_counter())
        await asyncio.sleep(self.delay)

    async def until(self, true):
        """Wait for something that happens on its own."""
        end = time.monotonic() + PATIENCE
        while not true():
            self.assertLess(time.monotonic(), end, "it never happened")
            await asyncio.sleep(0.001)

    async def begins(self, command):
        """This command is sent, and by now it waits for whatever it has to wait for."""
        before, answer = self.taken, asyncio.ensure_future(command)
        await self.until(lambda: self.taken > before)
        return answer

    async def rounds(self):
        """Wait until the watch over the clients has gone round once more. Nobody else asks for the time while nothing is sent."""
        enough = self.clock.asked + 2
        await self.until(lambda: self.clock.asked >= enough)

    async def connect(self, who, token=TOKEN):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.writers.append(writer)

        def ask(cmd, **fields):
            writer.write((json.dumps({"cmd": cmd, "who": who, "token": token, **fields}) + "\n").encode())
            return asyncio.wait_for(reader.readline(), PATIENCE)

        async def call(cmd, **fields):
            return json.loads(await ask(cmd, **fields) or b"null")

        call.reader, call.writer, call.ask = reader, writer, ask
        return call

    def hang_up(self, client, killed):
        if killed:  # then Windows cuts the connection off instead of closing it
            client.writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))
        client.writer.transport.abort()

    def lifted(self):
        return self.sent[-1] == ("touch", bytes(13)) and not self.hands.fingers


class Commands(Case):
    async def test_every_command_moves_the_iphone(self):
        ai = await self.connect("Claude")
        for fields in (
            {"cmd": "touch", "x": 100, "y": 200, "hold": 0}, {"cmd": "path", "points": [[0, 0], [9, 9]], "pause": 0.004, "rest": 0.01},
            {"cmd": "swipe", "x1": 0, "y1": 0, "x2": 100, "y2": 0, "ms": 50}, {"cmd": "key", "combo": "cmd+l enter"}, {"cmd": "pinch", "x": 5000, "y": 5000},
            {"cmd": "consumer", "usage": "home"}, {"cmd": "keys", "mods": 2, "down": [4]}, {"cmd": "keys"},
            {"cmd": "finger", "id": 1, "phase": "down", "x": 1, "y": 1}, {"cmd": "finger", "id": 1, "phase": "up"},
        ):
            with self.subTest(fields["cmd"]):
                n = len(self.sent)
                answer = await ai(**fields)
                answer.pop("late", None)  # on a busy PC that is true
                presses = "down" in fields or fields.get("phase", "down") == "down" and fields["cmd"] != "keys"  # letting go has no effect of its own
                self.assertEqual(((answer.pop("landed") or 0) > 0, answer), (presses, {"ok": True}))
                self.assertGreater(len(self.sent), n)
        self.assertEqual((await ai("type", text="ab\u4e2d"))["skipped"], "\u4e2d")

    async def test_keys_by_their_place(self):
        """For whoever does not know yet which characters they make. No key stays down, even if they forget to say so."""
        ai = await self.connect("Claude")
        self.assertTrue((await ai("type", reports=[[0, 4], [2, 5]]))["landed"])
        self.assertEqual([data for _, data in self.sent if any(data)], [bytes([0, 0, 4, 0, 0, 0, 0, 0]), bytes([2, 0, 5, 0, 0, 0, 0, 0])])
        self.assertEqual(self.sent[-1], ("keys", bytes(8)))

    async def test_the_answer_says_since_when_the_iphone_may_have_moved(self):
        """That is when the first report set out, on the clock that all programs of this PC share: the AI compares it with the times of the pictures."""
        ai, person = await self.connect("Claude"), await self.connect("human")
        for _ in range(2):  # for each command anew
            n, begin = len(self.times), time.perf_counter()
            landed = (await ai("path", points=[[0, 0], [5, 5], [9, 9]]))["landed"]
            first = next(i for i in range(n, len(self.sent)) if self.sent[i][1] != bytes(13))  # on a busy PC empty ones go ahead until it is calm
            self.assertTrue(begin <= landed <= self.times[first])
        self.assertEqual(await ai("type", text="\u4e2d"), {"ok": True, "skipped": "\u4e2d", "landed": None})  # nothing went out
        self.assertEqual(await person("touch", x=1, y=1), {"ok": True})  # a person sees it themselves

    async def test_the_answer_says_if_a_key_may_have_counted_twice(self):
        ai = await self.connect("ai")
        pc = SimpleNamespace(now=1000.0, perf_counter=lambda: pc.now)  # its time goes on only while a report is on its way

        async def send(kind, data):
            pc.now += self.delay

        self.hands.calm = pc.now
        with mock.patch.object(hands, "time", pc), mock.patch.object(self.hands, "_send", send):
            self.assertNotIn("late", await ai("key", combo="a"))
            self.delay = 0.45  # a busy PC
            self.assertIs((await ai("key", combo="a"))["late"], True)
            self.assertNotIn("late", await ai("touch", x=1, y=1, hold=0.5))  # a finger may stay

    async def test_wrong_input_is_explained_and_nothing_moves(self):
        ai = await self.connect("Claude")
        for cmd, fields in (
            ("jump", {}), ("touch", {"x": 1}), ("touch", {"x": "a", "y": 1}), ("touch", {"x": 1, "y": 1, "hold": 99}), ("path", {"points": []}),
            ("path", {"points": [1, 2]}), ("path", {"points": [[1, 1], [2, 2], ["a", 3]]}), ("swipe", {"x1": 0, "y1": 0, "x2": 1, "y2": None}),
            ("key", {"combo": "nope"}), ("key", {"combo": "enter nope"}), ("key", {"combo": " "}), ("touch", {"x": 10**400, "y": 1}),
            ("key", {"combo": "a", "repeat": 10**9}), ("consumer", {"usage": "reset"}), ("finger", {"id": 9, "phase": "down", "x": 1, "y": 1}),
            ("keys", {"mods": True}), ("keys", {"down": ["a"]}), ("type", {}),
            *(("type", {"reports": reports}) for reports in (None, 5, [5], ["ab"], [[0, 4], [0, 256]], [[0, 4, 5]], [[0, 4.5]], [[0, None]])),
        ):
            with self.subTest(cmd=cmd, **fields):
                answer = await ai(cmd, **fields)
                self.assertEqual((answer["ok"], answer["code"]), (False, "BAD_COMMAND"))
                self.assertTrue(answer["detail"])
        self.assertEqual([s for s in self.sent if any(s[1])], [])

    async def test_a_strange_number_of_a_finger_does_not_break_the_next_gesture(self):
        ai = await self.connect("Claude")
        await ai("finger", id=1.0, phase="down", x=5, y=5)  # JSON of other languages writes 1 like this
        self.assertTrue((await ai("touch", x=1, y=1))["ok"])
        self.assertTrue(self.lifted())

    async def test_half_an_emoji_in_a_text_of_an_ai_disturbs_nobody(self):
        ai, window, person = await self.connect("Claude"), await self.connect("human"), await self.connect("human")
        await window.ask("watch")
        self.assertEqual(await ai("activity", step="tap", what="\ud83d"), {"ok": True})  # a program has cut a text in the middle of it
        self.assertEqual(json.loads(await window.reader.readline())["what"], "?")
        self.assertTrue((await ai("type", text="a\ud83d"))["skipped"])
        self.assertEqual(await person("touch", x=1, y=1), {"ok": True})

    async def test_without_an_iphone(self):
        self.control.set_connected(False)
        ai = await self.connect("Claude")
        answer = await ai("touch", x=1, y=1)
        self.assertEqual((answer["code"], answer["detail"]), ("NO_BLUETOOTH", "the iPhone is not connected: check Bluetooth on the iPhone"))
        self.control.set_connected(False, "only another one is")
        self.assertEqual((await ai("touch", x=1, y=1))["detail"], "only another one is")
        self.assertEqual((await ai("status"))["state"], "offline")

    async def test_nothing_goes_on_at_another_iphone(self):
        for who in "Claude", "human":
            with self.subTest(who):
                writer, person = await self.connect(who), await self.connect("human")
                if who == "human":
                    await person("finger", id=1, phase="down", x=5, y=5)
                n = len(self.sent)
                answer = asyncio.ensure_future(writer("type", text="a long text " * 500))
                await self.until(lambda n=n: len(self.sent) > n + 20)
                self.error = PhoneError("NO_BLUETOOTH", "nobody is in use")  # as bluetooth.py says it by then
                await asyncio.wait_for(self.control.other_iphone(), PATIENCE)
                self.error, n = None, len(self.sent)
                self.assertEqual((await answer)["code"], "UNKNOWN_RESULT")
                self.assertEqual((self.hands.fingers, self.hands.held, [c.fingers for c in self.control.clients if c.fingers]), ({}, b"", []))
                await person("finger", id=1, phase="move", x=6, y=6)  # the finger that is still on the window's screen
                self.assertEqual(len(self.sent), n, "it was put down on the other one")
                self.assertTrue((await person("touch", x=1, y=1))["ok"])
                await person("resume")

    async def test_what_waits_for_its_turn_does_not_go_to_another_iphone(self):
        ai, person, other = await self.connect("Claude"), await self.connect("human"), await self.connect("human")
        self.clock.stop()
        await person("touch", x=1, y=1)  # so the AI waits a moment
        n = len(self.sent)
        touch = await self.begins(ai("touch", x=5000, y=5000))
        async with self.control.lock:  # as if a gesture were running
            waits = await self.begins(other("touch", x=5000, y=5000))
            changes = asyncio.ensure_future(self.control.other_iphone())
            await asyncio.sleep(0)
        await changes
        self.clock.extra += control.YIELD
        self.assertEqual((await touch)["code"], "CHANGED")
        answer = await waits
        self.assertEqual(answer["code"], "UNKNOWN_RESULT")
        self.assertIn("another iPhone came into use before «touch» was over", answer["detail"])
        self.assertEqual(len(self.sent), n)
        self.assertTrue((await person("touch", x=1, y=1))["ok"])

    async def test_after_a_change_every_ai_has_to_look_before_it_goes_on(self):
        """What it wants to touch was on the iPhone before."""
        one, two, console, person = [await self.connect(who) for who in ("Claude", "Claude", "Console", "human")]
        for ai in one, two, console:
            await ai("activity", step="look", anew=True)
            self.assertTrue((await ai("touch", x=1, y=1))["ok"])
        await self.control.other_iphone()
        n = len(self.sent)
        for ai in one, two, await self.connect("Console"):  # a new line is still the same program
            for cmd, fields in ("type", {"text": "a"}), ("key", {"combo": "enter"}), ("activity", {"step": "tap"}), ("activity", {"step": "look"}):
                answer = await ai(cmd, **fields)
                self.assertEqual((answer["code"], len(self.sent)), ("CHANGED", n), (cmd, fields))
                self.assertIn("another iPhone", answer["detail"])
        self.assertTrue((await one("activity", step="look", anew=True))["ok"])
        self.assertTrue((await one("key", combo="a"))["ok"])
        self.assertEqual((await two("key", combo="a"))["code"], "CHANGED", "it was another one that has looked")
        self.assertTrue((await person("touch", x=1, y=1))["ok"], "a person sees it")

    async def test_whoever_begins_after_a_change_need_not_look(self):
        await self.control.other_iphone()
        skill = await self.connect("Skill wifi")
        self.assertTrue((await skill("touch", x=1, y=1))["ok"])
        await self.control.other_iphone()
        self.assertEqual((await skill("touch", x=1, y=1))["code"], "CHANGED", "in the middle of it")
        await skill("activity")  # it has ended
        self.assertTrue((await skill("touch", x=1, y=1))["ok"], "the person has started it once more")

    async def test_a_question_about_the_iphone_before_disappears(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        asked = asyncio.ensure_future(ai("ask", text="Send?"))
        await self.until(lambda: self.control.question)
        await self.control.other_iphone()
        self.assertEqual((await asked)["code"], "CHANGED")
        self.assertIsNone((await person("status"))["ask"])

    async def test_nothing_goes_out_while_it_is_being_found_out_who_is_in_the_picture(self):
        person, n = await self.connect("human"), len(self.sent)
        for another in False, True:
            with self.subTest(another=another):
                self.control.sure.clear()
                touch = await self.begins(person("touch", x=1, y=1))
                self.assertEqual(len(self.sent), n)
                if another:
                    await self.control.other_iphone()
                self.control.sure.set()
                self.assertEqual((await touch).get("code"), "UNKNOWN_RESULT" if another else None)
                self.assertEqual(len(self.sent) == n, another)
                n = len(self.sent)

    async def test_an_old_error_is_not_told_at_the_next_iphone(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        writes = asyncio.ensure_future(ai("type", text="a long text " * 500))
        await self.until(lambda: len(self.sent) > 20)
        self.error = PhoneError("NO_BLUETOOTH", "nobody is in use")
        await self.control.other_iphone()
        self.error = None
        await writes
        for phase in "down", "up":
            self.assertTrue((await person("finger", id=1, phase=phase, x=5, y=5))["ok"])

    async def test_errors_of_the_radio(self):
        ai = await self.connect("Claude")
        for error, code in ((PhoneError("NOT_DELIVERED", "x"), "NOT_DELIVERED"), (OSError("gone"), "NO_BLUETOOTH")):
            self.error = error
            self.assertEqual((await ai("touch", x=1, y=1))["code"], code)
            self.error = None

    async def test_if_the_radio_fails_in_the_middle_of_a_gesture_nobody_knows_its_result(self):
        ai = await self.connect("Claude")
        for error in (PhoneError("NOT_DELIVERED", "x"), PhoneError("NO_BLUETOOTH", "x"), OSError("gone")):
            with self.subTest(error):
                self.sent.clear()
                path = asyncio.ensure_future(ai("path", points=[[i, i] for i in range(500)], pause=0.004))
                await self.until(lambda: sum(data != bytes(13) for _, data in self.sent) > 2)
                self.error = error
                answer = await path
                self.error = None
                self.assertEqual(answer["code"], "UNKNOWN_RESULT")
                self.assertIn("«path»", answer["detail"])

    async def test_status_holds_the_diagnosis_too(self):
        ai = await self.connect("Claude")
        status = await ai("status")
        self.assertEqual((status["ok"], status["state"], status["reports"], status["who"]), (True, "ready", 0, ""))


class Doors(Case):
    async def test_a_wrong_token_and_web_pages_are_cut_off(self):
        for line in (b'{"cmd":"status","token":"wrong"}\n', b'{"cmd":"status"}\n', b"GET / HTTP/1.1\r\n", b"[1]\n", b'"x"\n', b"\xff\xfe\n"):
            with self.subTest(line), self.assertLogs("control", "WARNING") as logs:
                reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
                self.writers.append(writer)
                writer.write(line)
                self.assertEqual(await asyncio.wait_for(reader.read(), PATIENCE), b"")
            self.assertNotIn("wrong", logs.output[0].replace("without the right token", ""))

    async def test_a_line_without_end_closes_only_this_connection(self):
        ai = await self.connect("Claude")
        with mock.patch.object(control, "MAX_LINE", 1000):
            server = await self.control.serve(0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            self.writers.append(writer)
            writer.write(b"x" * 5000)
            self.assertEqual(await asyncio.wait_for(reader.read(), PATIENCE), b"")
            server.close()
        self.assertTrue((await ai("status"))["ok"])

    async def test_a_line_that_does_not_get_ready_closes_only_if_nobody_knows_who_it_is(self):
        ai = await self.connect("Claude")
        await ai("status")
        with mock.patch.object(control, "KNOCK", 0.2):
            stranger, there = await asyncio.open_connection("127.0.0.1", self.port)
            self.writers.append(there)
            there.write(b"{")
            ai.writer.write(b'{"cmd": "status", ')
            self.assertEqual(await asyncio.wait_for(stranger.read(), PATIENCE), b"")
            ai.writer.write(f'"token": "{TOKEN}"}}\n'.encode())
            self.assertTrue(json.loads(await asyncio.wait_for(ai.reader.readline(), PATIENCE))["ok"])

    async def test_the_window_may_be_silent_until_the_first_touch(self):
        with mock.patch.object(control, "KNOCK", 0.05):
            window = await self.connect("human")
            await asyncio.sleep(0.3)
            self.assertTrue((await window("status"))["ok"])

    async def test_many_strangers_push_each_other_out_and_nobody_else(self):
        ai = await self.connect("Claude")
        await ai("status")
        strangers = [await self.connect("") for _ in range(control.STRANGERS + 5)]
        await self.until(lambda: len(self.control.clients) == control.STRANGERS + 1)
        self.assertEqual([await asyncio.wait_for(s.reader.read(), PATIENCE) for s in strangers[:5]], [b""] * 5)
        self.assertTrue((await strangers[5]("status"))["ok"])
        self.assertTrue((await ai("status"))["ok"])
        self.assertTrue((await (await self.connect("Codex"))("status"))["ok"])  # there is room for one more now

    async def test_the_port_cannot_be_taken_twice(self):
        with self.assertRaises(OSError):
            await self.control.serve(self.port)


class ThePerson(Case):
    async def test_they_take_over_in_the_middle_of_a_gesture(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        self.clock.stop()  # otherwise the finger could be silent for too long
        typing = asyncio.ensure_future(ai("type", text="a b" * 3000))
        await self.until(lambda: len(self.sent) > 20)
        n = len(self.sent)
        self.assertEqual(await person("finger", id=1, phase="down", x=5, y=5), {"ok": True})
        self.assertLess(len(self.sent), n + 20)  # of 18000: at once
        self.assertEqual((await typing)["code"], "HUMAN_IN_CONTROL")
        self.assertIn(("keys", bytes(8)), self.sent[-3:])  # no key stays down
        self.assertEqual(self.hands.fingers, {1: (5, 5)})
        self.assertEqual((await ai("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")
        state = await person("status")
        self.assertEqual((state["state"], state["who"], state["paused"]), ("human", "Claude", True))
        self.clock.extra += 1000  # the AI is waiting, so this does not end by itself
        self.assertEqual((await ai("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")
        self.assertEqual((await ai("resume"))["code"], "NOT_ALLOWED")
        self.assertTrue((await person("resume"))["ok"])
        self.assertTrue((await ai("touch", x=1, y=1))["ok"])

    async def test_they_also_stop_a_text_that_has_been_typed_for_a_long_time(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        typing = asyncio.ensure_future(ai("type", text="a b" * 3000))
        await self.until(lambda: len(self.sent) > 20)
        self.clock.extra += control.AT_WORK + 1
        self.assertEqual((await person("status"))["state"], "ai")
        await person("touch", x=1, y=1)
        self.assertEqual((await typing)["code"], "HUMAN_IN_CONTROL")
        self.assertEqual((await ai("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")

    async def test_taking_over_twice_does_not_keep_the_finger_of_the_ai_from_being_lifted(self):
        ai, window, other = await self.connect("Claude"), await self.connect("human"), await self.connect("human")
        path = asyncio.ensure_future(ai("path", points=[[i, i] for i in range(500)]))
        await self.until(lambda: len(self.sent) > 3)
        self.delay = 0.05  # now each report takes its time
        first = asyncio.ensure_future(window("pause"))
        await self.until(lambda: self.sent[-1][1][0] == 0)  # the finger is being lifted
        self.assertTrue((await other("pause"))["ok"])
        self.assertTrue((await first)["ok"])
        self.assertEqual((await path)["code"], "HUMAN_IN_CONTROL")
        self.assertTrue(self.lifted())

    async def test_a_person_without_any_ai_is_just_using_their_iphone(self):
        person, ai = await self.connect("human"), await self.connect("Claude")
        t = time.monotonic()
        await person("touch", x=1, y=1)
        state = await person("status")
        self.assertEqual((state["state"], state["who"]), ("ready", ""))
        with mock.patch.object(control, "YIELD", 0.3):
            self.assertTrue((await ai("touch", x=1, y=1))["ok"])  # begins once the person has let go
        self.assertGreaterEqual(time.monotonic() - t, 0.3)

    async def test_the_block_ends_by_itself_if_no_ai_is_waiting(self):
        person, ai = await self.connect("human"), await self.connect("Claude")
        await ai("touch", x=1, y=1)
        await person("touch", x=1, y=1)
        self.assertEqual((await person("status"))["state"], "human")
        self.clock.extra += control.FORGET + 1
        await self.until(lambda: not self.control.blocked)
        self.assertEqual((await person("status"))["state"], "ready")
        self.assertTrue((await ai("touch", x=1, y=1))["ok"])

    async def test_an_ai_that_comes_first_after_the_time_is_not_refused(self):
        self.watch_task.cancel()
        person, ai = await self.connect("human"), await self.connect("Claude")
        await ai("touch", x=1, y=1)
        await person("touch", x=1, y=1)
        self.clock.extra += control.FORGET + 1
        self.assertTrue((await ai("touch", x=1, y=1))["ok"])

    async def test_pause(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        typing = asyncio.ensure_future(ai("type", text="a b" * 3000))
        await self.until(lambda: len(self.sent) > 20)
        await person("pause")
        self.assertEqual((await typing)["code"], "HUMAN_IN_CONTROL")
        self.clock.extra += 1000
        self.assertEqual((await ai("key", combo="a"))["code"], "HUMAN_IN_CONTROL")
        await person("resume")
        self.assertTrue((await ai("key", combo="a"))["ok"])
        await person("pause")  # with nothing running
        self.assertEqual((await person("status"))["state"], "human")

    async def test_a_skill_that_they_have_stopped_does_not_wait_for_them(self):
        skill, person = await self.connect("Skill wifi"), await self.connect("human")
        for stops, over, state in ((True, "Claude", "human"), (False, "Skill wifi", "human"), (True, "Skill wifi", "ready")):
            await person("resume")
            await skill("touch", x=1, y=1)
            await (person("touch", x=1, y=1) if stops else person("pause"))
            self.assertEqual((await skill("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")
            await person("resume", over=over)
            await skill("activity")
            self.assertEqual((await person("status"))["state"], state, (stops, over))
        t = time.monotonic()
        with mock.patch.object(control, "YIELD", 0.3):
            await person("touch", x=1, y=1)
            await person("resume", over="Skill wifi")
            self.assertTrue((await skill("touch", x=1, y=1))["ok"])  # whoever comes next waits until they have let go
        self.assertGreaterEqual(time.monotonic() - t, 0.3)

    async def test_without_a_picture_no_ai_is_at_work_but_one_that_waits_goes_on_waiting(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        for touched, state in (False, "ready"), (True, "human"):
            await person("resume")
            await ai("touch", x=1, y=1)
            if touched:
                await person("touch", x=1, y=1)
            await person("resume", idle=True)
            self.assertEqual((await person("status"))["state"], state)
        self.assertEqual((await ai("resume", idle=True))["code"], "NOT_ALLOWED")

    async def test_what_they_have_just_started_need_not_wait_but_lifts_no_pause(self):
        """«begin» looks and lets in at once: between two commands they could press Pause."""
        skill, ai, person = await self.connect("Skill wifi"), await self.connect("Claude"), await self.connect("human")
        self.control.idle_pause, self.control.used = 60, self.clock() - 100
        await person("pause")
        self.assertEqual((await person("resume", begin=True))["state"], "human")
        self.assertEqual((await skill("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")
        await person("resume")
        await ai("activity", step="think")
        answer = await person("resume", begin=True)
        self.assertEqual((answer["state"], answer["who"]), ("ai", "Claude"))
        await ai("activity")
        self.control.used = self.clock() - 100
        await person("touch", x=1, y=1)
        self.control.used = self.clock() - 100
        t = time.monotonic()
        with mock.patch.object(control, "YIELD", 30):
            self.assertEqual((await person("resume", begin=True))["state"], "ready")
            self.assertTrue((await skill("touch", x=1, y=1))["ok"])
        self.assertLess(time.monotonic() - t, 20)

    def keys(self):
        """What the keyboard of the iPhone has got: (modifiers, key)"""
        return [(data[0], data[2]) for kind, data in self.sent if kind == "keys"]

    async def paste(self, **more):
        """-> (what types for the person, their connection for it, the window with their keys)"""
        paster, person, window = await self.connect("MirrorHand"), await self.connect("human"), await self.connect("human")
        self.assertEqual((await person("resume", begin=True, keys=True, **more))["state"], "ready")
        return paster, person, window

    async def test_keys_after_a_paste_wait_until_it_is_over(self):
        paster, person, window = await self.paste()
        typing = asyncio.ensure_future(paster("type", text="ab" * 200))
        await self.until(lambda: len(self.sent) > 20)
        for cmd, fields in (("keys", {"mods": 0, "down": [40]}), ("keys", {}), ("type", {"text": "c"}), ("keys", {"mods": "wrong"}), ("key", {"combo": "tab"})):
            self.assertEqual(await window(cmd, **fields), {"ok": True})  # at once
        self.assertFalse(typing.done())
        self.assertTrue((await typing)["ok"])
        self.assertNotIn((0, 40), self.keys())
        await person("resume", over="MirrorHand")
        self.assertEqual([key for key in self.keys()[-6:] if key[1]], [(0, 40), (0, 6), (0, 43)])
        self.assertEqual((await window("status"))["state"], "ready")
        await window("keys", mods=0, down=[41])  # from now on nothing waits
        self.assertEqual(self.keys()[-1], (0, 41))

    async def test_a_touch_ends_the_paste_and_what_was_typed_after_it(self):
        paster, person, window = await self.paste()
        typing = asyncio.ensure_future(paster("type", text="ab" * 2000))
        await self.until(lambda: len(self.sent) > 20)
        await window("keys", mods=0, down=[40])
        await window("touch", x=1, y=1)
        self.assertEqual((await typing)["code"], "HUMAN_IN_CONTROL")
        await window("keys", mods=0, down=[5])
        self.assertEqual(self.keys()[-1], (0, 5))
        await person("resume", over="MirrorHand", keys=False)
        self.assertNotIn((0, 40), self.keys())

    async def test_keys_are_forgotten_if_the_paste_fails_or_goes_away(self):
        for ends in (lambda person: person("resume", over="MirrorHand", keys=False), lambda person: person.writer.close()):
            _, person, window = await self.paste()
            await window("keys", mods=0, down=[40])
            await self.until(lambda: self.control.behind)
            if waits := ends(person):
                await waits
            await self.until(lambda: self.control.paster is None)
            await window("keys", mods=0, down=[5])
            self.assertEqual(self.keys()[-1], (0, 5))
        self.assertNotIn((0, 40), self.keys())

    async def test_nobody_waits_for_ever(self):
        paster, person, window = await self.paste()
        await paster("key", combo="a")
        await window("keys", mods=0, down=[40])
        self.clock.extra += control.KEEPS
        await window("keys", mods=0, down=[5])
        self.assertEqual((self.keys()[-1], (0, 40) in self.keys()), ((0, 5), False))
        self.assertEqual((await paster("key", combo="b"))["code"], "HUMAN_IN_CONTROL")

    async def test_only_one_paste_at_a_time_and_none_after_a_pause(self):
        _, person, window = await self.paste()
        other = await self.connect("human")
        await other("resume", begin=True, keys=True)
        await other("resume", over="MirrorHand")
        await window("keys", mods=0, down=[40])
        self.assertEqual(self.keys(), [])  # still the first one
        await person("resume", over="MirrorHand")
        await person("pause")
        await person("resume", begin=True, keys=True)
        await window("keys", mods=0, down=[5])
        self.assertEqual(self.keys()[-1], (0, 5))

    async def test_who_holds_a_key_lets_go_of_it_first(self):
        window = await self.connect("human")
        await window("keys", mods=0, down=[4])
        _, person, _ = await self.paste()
        self.assertEqual(self.keys()[-1], (0, 0))
        await window("keys", mods=0, down=[])
        await person("resume", over="MirrorHand")
        self.assertEqual(self.keys()[-1], (0, 0))

    async def test_another_iphone_gets_none_of_these_keys(self):
        _, person, window = await self.paste()
        await window("keys", mods=0, down=[40])
        await self.control.other_iphone()
        await person("resume", over="MirrorHand")
        self.assertEqual(self.keys(), [])

    async def test_a_window_that_has_gone(self):
        _, person, window = await self.paste()
        await window("keys", mods=0, down=[40])
        self.hang_up(window, True)
        await self.until(lambda: len(self.control.clients) == 2)
        await person("resume", over="MirrorHand")
        self.assertEqual(self.keys(), [])

    async def test_what_they_copy_is_told(self):
        watcher, ai, window = await self.connect("human"), await self.connect("Claude"), await self.connect("human")
        await watcher.ask("watch")
        for mods, down in ((8, [6]), (0, []), (0x80, [27]), (0, [6]), (8, []), (0x0A, [6]), (1, [6]), (8, [25])):
            await window("keys", mods=mods, down=down)
        self.assertTrue((await window("key", combo="cmd+c"))["ok"])
        await window("pause")
        await window("resume")
        await ai("keys", mods=8, down=[6])
        await ai("activity", text="that was all")
        heard = []
        while "that was all" not in str(heard[-1:]):
            heard.append(json.loads(await watcher.reader.readline()))
        self.assertEqual([m for m in heard if m["event"] != "state"], [{"event": "copies"}] * 2)

    async def test_a_part_that_keeps_the_ai_out_takes_back_only_its_own_pause(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        screen, touch, pause, resume = partial(person, "pause", by="Extra screen"), partial(person, "touch", x=1, y=1), partial(person, "pause"), partial(
            person, "resume")
        for before, state in (((screen,), "ready"), ((screen, screen), "ready"), ((pause, screen), "human"), ((screen, pause), "human"),
                              ((screen, resume, pause), "human"), ((screen, resume, screen), "ready"),
                              ((partial(ai, "touch", x=1, y=1), touch, screen), "human")):  # this one waits for them anyway
            with self.subTest(before):
                await resume()
                for step in before:
                    await step()
                self.assertEqual((await ai("key", combo="a"))["code"], "HUMAN_IN_CONTROL")
                await person("resume", over="Extra screen")
                self.assertEqual((await person("status"))["state"], state)

    async def test_after_the_pause_of_a_part_a_touch_counts_as_everywhere_else(self):
        """It blocks for a while and not until «Resume», unless an AI waits for the person."""
        ai, person = await self.connect("Claude"), await self.connect("human")
        for later, waits, states in (0, False, ("human", "ready")), (control.FORGET + 1, False, ("ready", "ready")), (0, True, ("human", "human")):
            with self.subTest(later=later, waits=waits):
                await person("resume")
                await ai("touch", x=1, y=1)
                await person("touch", x=1, y=1)
                await person("pause", by="Extra screen")
                self.clock.extra += later
                await self.rounds()
                self.assertEqual((await person("status"))["state"], "human", "as long as that part runs, no time ends its pause")
                if waits:
                    self.assertEqual((await ai("touch", x=1, y=1))["code"], "HUMAN_IN_CONTROL")
                await person("resume", over="Extra screen")
                before = (await person("status"))["state"]
                self.clock.extra += control.FORGET + 1
                await self.rounds()
                self.assertEqual((before, (await person("status"))["state"]), states)

    async def test_the_person_reads_a_name_without_anything_invisible(self):
        person = await self.connect("human")
        for given, seen in ("Clau\u200bde", "Claude"), ("\u202eedualC\u3164 \u2800", "edualC"), ("Ｃｏｄｅｘ\n\n5", "Codex 5"), ("\u200b", "AI"):
            await (await self.connect(given))("activity", step="think")
            self.assertEqual((await person("status"))["who"], seen)
        for given in "HUMAN\u200b", "ｈｕｍａｎ", "hu\u00adman", " Human":
            self.assertEqual((await (await self.connect(given))("activity", step="think"))["code"], "NOT_ALLOWED")

    async def test_an_ai_that_waited_for_another_one_is_stopped_too(self):
        a, b, person = await self.connect("Claude"), await self.connect("Codex"), await self.connect("human")
        first = asyncio.ensure_future(a("type", text="a b" * 3000))
        await self.until(lambda: len(self.sent) > 5)
        second = await self.begins(b("touch", x=77, y=77))
        await person("touch", x=1, y=1)
        self.assertEqual({(await first)["code"], (await second)["code"]}, {"HUMAN_IN_CONTROL"})
        self.assertNotIn((77).to_bytes(2, "little"), [d[2:4] for k, d in self.sent if k == "touch"])

    async def test_a_gesture_ends_with_the_program_that_wanted_it(self):
        """Who stops an AI ends its program. The rest of a long text must not go on without it for half a minute."""
        for who, killed in ("Claude", False), ("Claude", True), ("human", True):
            with self.subTest(who=who, killed=killed):
                client, before = await self.connect(who), len(self.sent)
                typing = asyncio.ensure_future(client("type", text="a b" * 3000))
                await self.until(lambda n=before: len(self.sent) > n + 20)
                self.hang_up(client, killed)
                await self.until(lambda: not self.hands.held and not self.control.lock.locked())
                sent = len(self.sent)
                self.assertLess(sent, before + 9000)  # of 18000
                self.assertEqual(self.sent[-1], ("keys", bytes(8)))  # no key stays down
                await self.rounds()
                self.assertEqual(len(self.sent), sent)
                await asyncio.gather(typing, return_exceptions=True)
        self.assertTrue((await (await self.connect("human"))("touch", x=1, y=1))["ok"])

    async def test_what_waits_for_its_turn_is_not_done_for_a_program_that_has_gone(self):
        a, b = await self.connect("Claude"), await self.connect("Codex")
        first = asyncio.ensure_future(a("type", text="a b" * 100))
        await self.until(lambda: len(self.sent) > 5)
        second = asyncio.ensure_future(b("touch", x=77, y=77))
        await self.until(lambda: len(self.control.lock._waiters or ()) == 1)
        self.hang_up(b, True)
        self.assertTrue((await first)["ok"])
        await self.until(lambda: len(self.control.clients) == 1)
        self.assertFalse([d for k, d in self.sent if k == "touch"])
        await asyncio.gather(second, return_exceptions=True)

    async def test_a_program_may_go_while_the_person_takes_over(self):
        """Whoever presses Stop does both at once. A second interruption would keep the finger from being lifted."""
        ai, window = await self.connect("Claude"), await self.connect("human")
        path = asyncio.ensure_future(ai("path", points=[[i, i] for i in range(500)]))
        await self.until(lambda: len(self.sent) > 3)
        self.delay = 0.05  # now each report takes its time
        pause = asyncio.ensure_future(window("pause"))
        await self.until(lambda: self.sent[-1][1][0] == 0)  # the finger is being lifted
        self.hang_up(ai, True)
        self.assertTrue((await pause)["ok"])
        await self.until(lambda: len(self.control.clients) == 1)
        self.assertTrue(self.lifted())
        await asyncio.gather(path, return_exceptions=True)

    async def test_a_program_that_only_reads_late_has_not_gone(self):
        ai = await self.connect("Claude")
        answer = ai.ask("type", text="a b" * 50)  # sent, but nobody reads yet
        await self.until(lambda: len(self.sent) > 100 and not self.control.lock.locked())
        await self.rounds()
        self.assertTrue(json.loads(await answer)["ok"])

    async def test_a_crashed_window_lifts_its_fingers_and_keys(self):
        person = await self.connect("human")
        await person("finger", id=1, phase="down", x=5, y=5)
        await person("finger", id=2, phase="down", x=9, y=9)
        await person("keys", mods=8, down=[4])
        person.writer.transport.abort()
        await self.until(lambda: not self.hands.fingers and not self.hands.held)
        self.assertIn(("keys", bytes(8)), self.sent[-3:])

    async def test_a_silent_finger_is_lifted_a_resting_one_is_not(self):
        person = await self.connect("human")
        self.clock.stop()
        await person("finger", id=1, phase="down", x=5, y=5)
        for _ in range(3):  # the window repeats where it rests
            self.clock.extra += control.SILENT_FINGER - 0.2
            await self.rounds()
            self.assertEqual(self.hands.fingers, {1: (5, 5)})
            await person("finger", id=1, phase="move", x=5, y=5)
        self.clock.extra += control.SILENT_FINGER + 0.2
        await self.until(self.lifted)
        self.assertEqual(await person("finger", id=1, phase="up"), {"ok": True})


class Rest(Case):
    """An AI that somebody has forgotten: after a while without anybody on the iPhone, the person has to let it in again."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.ai, self.person = await self.connect("Claude"), await self.connect("human")
        self.clock.stop()

    async def may(self):
        return (await self.ai("key", combo="a")).get("code", "yes")

    async def test_without_the_setting_nothing_happens(self):
        self.clock.extra += 1e6
        self.assertEqual(await self.may(), "yes")

    async def test_after_a_long_pause_the_person_decides(self):
        self.control.idle_pause = 600
        for _ in range(3):  # as long as it goes on working
            self.clock.extra += 599
            self.assertEqual(await self.may(), "yes")
        self.clock.extra += 601
        answer = await self.ai("activity", step="look")  # not even that
        self.assertEqual((answer["code"], answer["detail"]),
                         ("HUMAN_IN_CONTROL", "it has rested for 10 min, so the person decides; go on after they press Resume"))
        state = await self.person("status")
        self.assertEqual((state["state"], state["who"], state["paused"]), ("human", "Claude", True))
        self.clock.extra += 1000
        await self.rounds()
        self.assertEqual(await self.may(), "HUMAN_IN_CONTROL")
        await self.person("resume")
        self.assertEqual(await self.may(), "yes")

    async def test_what_the_person_does_counts(self):
        self.control.idle_pause = 600
        self.clock.extra += 500
        await self.person("touch", x=1, y=1)
        self.clock.extra += 500
        self.assertEqual(await self.may(), "yes")

    async def test_a_question_counts_only_with_an_answer(self):
        """Otherwise an AI could let itself in by asking something."""
        self.control.idle_pause = 600
        self.clock.extra += 601
        self.assertEqual((await self.ai("ask", text="?", seconds=1))["answer"], "nobody")
        self.assertEqual(await self.may(), "HUMAN_IN_CONTROL")
        await self.person("resume")
        self.clock.extra += 500
        asks = asyncio.ensure_future(self.ai("ask", text="?"))
        await self.until(lambda: self.control.question)
        await self.person("answer", id=self.control.question["id"], yes=False)
        self.assertEqual((await asks)["answer"], "no")
        self.clock.extra += 500
        self.assertEqual(await self.may(), "yes")


class Questions(Case):
    async def ask(self, ai, **more):
        task = asyncio.ensure_future(ai("ask", text="Send the message?", yes="Send", no="Cancel", **more))
        await self.until(lambda: self.control.question)
        return task

    async def test_yes_no_and_nobody(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        for yes, word in ((True, "yes"), (False, "no"), ("true", "no")):
            task = await self.ask(ai)
            state = await person("status")
            self.assertEqual((state["state"], state["ask"]["text"], state["ask"]["yes"]), ("approval", "Send the message?", "Send"))
            self.assertTrue((await person("answer", id=state["ask"]["id"], yes=yes))["ok"])
            self.assertEqual((await task)["answer"], word)
        self.assertIsNone((await person("status"))["ask"])
        with mock.patch.object(control.asyncio, "wait_for", side_effect=TimeoutError):
            self.assertEqual((await self.control.handle(control.Client(None, None), {"cmd": "ask", "text": "x"}))["answer"], "nobody")

    async def test_an_ai_cannot_answer_itself(self):
        ai, other = await self.connect("Claude"), await self.connect("Codex")
        task = await self.ask(ai)
        self.assertEqual((await other("answer", id=1, yes=True))["code"], "NOT_ALLOWED")
        self.assertEqual((await other("ask", text="me too"))["code"], "BUSY")
        task.cancel()

    async def test_an_ai_that_got_its_answer_is_at_work_however_long_that_took(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        task = await self.ask(ai)
        self.clock.extra += control.AT_WORK + 5
        await person("answer", id=1, yes=True)
        await task
        self.assertEqual((await person("status"))["state"], "ai")

    async def test_what_a_question_is_about_can_be_marked_on_the_screen(self):
        ai, person = await self.connect("Claude"), await self.connect("human")
        for box in ([0.1, 0.2, 0.3], [0.5, 0.2, 0.3, 0.4], [0, 0, 1, 1.5], ["a", 0, 1, 1]):
            self.assertEqual((await ai("ask", text="Send?", box=box))["code"], "BAD_COMMAND")
        task = await self.ask(ai, box=[0.1, 0.2, 0.3, 0.4])
        self.assertEqual((await person("status"))["ask"]["box"], [0.1, 0.2, 0.3, 0.4])
        await person("answer", id=1, yes=True)
        await task

    async def test_what_has_to_be_read_to_its_end_needs_a_window_that_shows_it(self):
        """The person must not say yes to the beginning of a message."""
        ai, old, new = await self.connect("Claude"), await self.connect("human"), await self.connect("human")
        long = "x" * control.WHOLE
        await old.ask("watch")
        self.assertEqual((await ai("ask", text=long, whole=True))["code"], "NOT_SHOWN")
        await new.ask("watch", whole=True)
        self.assertEqual((await ai("ask", text=long + "x", whole=True))["code"], "BAD_COMMAND")
        person = await self.connect("human")
        for n, (answers, word) in enumerate(((({"yes": True, "whole": True},), "yes"), (({"yes": True}, {"yes": True, "whole": 1}, {"yes": False}), "no")), 1):
            task = asyncio.ensure_future(ai("ask", text=long, whole=True))
            await self.until(lambda: self.control.question)
            ask = (await person("status"))["ask"]
            self.assertEqual((ask["text"], ask["whole"]), (long, True))
            for answer in answers[:-1]:
                self.assertEqual((await person("answer", id=n, **answer))["code"], "NOT_SHOWN")
            self.assertTrue((await person("answer", id=n, **answers[-1]))["ok"])
            self.assertEqual((await task)["answer"], word)
        self.assertEqual((await ai("ask", text="short", body=long + "x", whole=True))["code"], "BAD_COMMAND")
        for n, whole in enumerate((True, False), 3):
            task = asyncio.ensure_future(ai("ask", text="Send it to Anna: Hi", to="Anna", body="Hi", whole=whole))
            await self.until(lambda: self.control.question)
            ask = (await person("status"))["ask"]
            self.assertEqual((ask.get("whole"), ask.get("to"), ask.get("body")), (True, "Anna", "Hi") if whole else (None, None, None))
            await person("answer", id=n, yes=False)
            await task
        task = await self.ask(ai)
        self.assertNotIn("whole", (await person("status"))["ask"])
        await person("answer", id=5, yes=True)
        self.assertEqual((await task)["answer"], "yes")
        self.hang_up(new, killed=False)
        await self.until(lambda: not any(c.whole for c in self.control.clients))
        self.assertEqual((await ai("ask", text=long, whole=True))["code"], "NOT_SHOWN")

    async def test_a_question_disappears_with_the_ai_that_asked_it(self):
        """Otherwise the person allows something that nobody does any more."""
        person = await self.connect("human")
        for n, killed in enumerate((False, True), 1):
            with self.subTest(killed=killed):
                ai = await self.connect("Claude")
                task = await self.ask(ai)
                self.hang_up(ai, killed)
                await self.until(lambda: not self.control.question)
                self.assertEqual((await person("answer", id=n, yes=True))["code"], "TOO_LATE")
                await asyncio.gather(task, return_exceptions=True)

    async def test_an_old_question_cannot_be_answered(self):
        person = await self.connect("human")
        self.assertEqual((await person("answer", id=1, yes=True))["code"], "TOO_LATE")
        ai = await self.connect("Claude")
        task = await self.ask(ai)
        self.assertEqual((await person("answer", id=99, yes=True))["code"], "TOO_LATE")
        await person("answer", id=1, yes=True)
        await task


class Watching(Case):
    async def test_changes_arrive_at_once_and_only_once(self):
        window, ai = await self.connect("human"), await self.connect("Claude")
        self.watch_task.cancel()  # so nobody comes round later and tells it
        first = json.loads(await window.ask("watch"))
        self.assertEqual((first["event"], first["state"]), ("state", "ready"))
        await ai("activity", text="opens Safari")
        change = json.loads(await asyncio.wait_for(window.reader.readline(), PATIENCE))
        self.assertEqual((change["state"], change["who"], change["text"]), ("ai", "Claude", "opens Safari"))
        await ai("activity", text="opens Safari")
        await ai("activity", text="")
        self.assertEqual(json.loads(await window.reader.readline())["text"], "")

    async def test_an_ai_counts_as_at_work_while_it_thinks_about_the_next_step(self):
        window, ai = await self.connect("human"), await self.connect("Claude")
        self.clock.stop()
        await ai("activity", step="tap", what="Wi-Fi")
        await ai("touch", x=1, y=1)
        self.clock.extra += control.AT_WORK - 1
        state = await window("status")
        self.assertEqual([state[k] for k in ("state", "who", "step", "what", "text")], ["ai", "Claude", "tap", "Wi-Fi", ""])
        self.clock.extra += 2
        state = await window("status")
        self.assertEqual([state[k] for k in ("state", "who", "step", "what", "text")], ["ready", "", "", "", ""])

    async def test_what_a_person_does_is_no_activity_of_an_ai(self):
        person = await self.connect("human")
        self.assertEqual(await person("activity", step="tap", what="Wi-Fi"), {"ok": True})
        self.assertEqual((await person("status"))["state"], "ready")

    async def test_the_activity_ends_with_the_connection(self):
        window, ai = await self.connect("human"), await self.connect("Claude")
        await window.ask("watch")
        await ai("activity", text="types")
        await window.reader.readline()
        ai.writer.close()
        self.assertEqual(json.loads(await asyncio.wait_for(window.reader.readline(), PATIENCE))["text"], "")

    async def test_bluetooth_comes_and_goes(self):
        window = await self.connect("human")
        await window.ask("watch")
        self.control.set_connected(False)
        self.assertEqual(json.loads(await window.reader.readline())["state"], "offline")

    async def test_the_touch_screen_may_come_later_than_the_keyboard(self):
        window, knows = await self.connect("human"), []
        self.control.touch = lambda: bool(knows)
        await window.ask("watch")
        self.assertFalse(self.control.state()["touch"])
        knows.append("it")
        self.assertEqual(json.loads(await asyncio.wait_for(window.reader.readline(), PATIENCE))["touch"], True)  # nobody has to ask
        self.control.set_connected(False)
        self.assertEqual(json.loads(await window.reader.readline())["touch"], False)

    async def test_the_recorder_sees_what_was_pressed_the_window_does_not(self):
        recorder, window, person = await self.connect("human"), await self.connect("human"), await self.connect("human")
        await recorder.ask("watch", inputs=True)
        await window.ask("watch")
        await person("touch", x=11, y=22, hold=0)
        event = json.loads(await recorder.reader.readline())
        self.assertEqual({k: event[k] for k in ("event", "who", "cmd", "x", "y")}, {"event": "input", "who": "human", "cmd": "touch", "x": 11, "y": 22})
        self.assertNotIn("token", event)
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(window.reader.readline(), 0.05)

    async def test_what_was_refused_is_not_recorded(self):
        recorder, ai, person = await self.connect("human"), await self.connect("Claude"), await self.connect("human")
        await recorder.ask("watch", inputs=True)
        await person("pause")
        await recorder.reader.readline()
        await ai("touch", x=1, y=1)
        line = await asyncio.wait_for(recorder.reader.readline(), PATIENCE)
        self.assertEqual(json.loads(line)["event"], "state")

    async def test_somebody_who_stops_reading_is_dropped(self):
        window, ai = await self.connect("human"), await self.connect("Claude")
        await window.ask("watch")
        client = next(c for c in self.control.clients if c.watching)
        with mock.patch.object(control.Client, "slow", return_value=True):
            await ai("activity", text="x")
        await self.until(lambda: client not in self.control.clients)
        self.assertFalse(client.slow())


class OtherParts(Case):
    """What the rest of the program does through the control port."""

    async def test_what_only_the_person_may_do_runs_beside_the_gestures(self):
        """«quit» and «disconnect» belong to other parts and may take a while."""
        go, seen = threading.Event(), []

        def slow(message):
            seen.append(message)
            go.wait(PATIENCE)
            return {"done": 1}

        self.control.more = {"slow": slow, "quick": lambda message: None}
        ai, person = await self.connect("Claude"), await self.connect("human")
        answer = person.ask("slow", how="well")
        self.assertTrue((await ai("touch", x=1, y=1))["ok"])
        go.set()
        self.assertEqual(json.loads(await answer), {"ok": True, "done": 1})
        self.assertEqual((seen, await person("quick")), ([{"how": "well"}], {"ok": True}))
        self.assertEqual((await ai("quick"))["code"], "NOT_ALLOWED")
        self.assertEqual((await person("nonsense"))["detail"], "unknown command: nonsense")

    async def test_news_reach_whoever_watches_and_nobody_else(self):
        window, other = await self.connect("human"), await self.connect("human")
        await window.ask("watch")
        self.control.tell("battery", level=50)
        self.assertEqual(json.loads(await window.reader.readline()), {"event": "battery", "level": 50})
        self.assertTrue((await other("status"))["ok"])

    async def end(self):
        """The watch over the clients is over by then: it may even be the part that has failed."""
        self.watch_task.cancel()
        await asyncio.wait_for(self.control.close(), PATIENCE)
        self.assertEqual((self.control.clients, self.hands.fingers, self.hands.held), (set(), {}, b""))
        n = len(self.sent)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.sent), n, "nobody goes on")

    async def test_at_the_end_long_gestures_stop_whoever_made_them_and_nothing_stays_held(self):
        long = "a long letter " * 5000  # takes minutes
        for who in "Claude", "human":
            with self.subTest(who):
                self.sent.clear()
                first, second, third = [await self.connect(who) for _ in range(3)]
                await first("finger", id=1, phase="down", x=1, y=1)
                texts = [client.ask("type", text=long) for client in (second, third)]  # the last one waits for its turn
                await self.until(lambda: len(self.sent) > 50)
                await self.end()
                self.assertEqual([await text for text in texts], [b"", b""])
                self.assertIn(("touch", bytes(13)), self.sent)

    async def test_at_the_end_a_finger_is_lifted_that_the_watch_was_about_to_lift(self):
        window, ai = await self.connect("human"), await self.connect("Claude")
        self.clock.stop()  # otherwise the finger could be silent for too long before the text has begun
        await window("finger", id=1, phase="down", x=1, y=1)
        with mock.patch.object(control, "YIELD", 0):
            text = ai.ask("type", text="a long letter " * 5000)
            await self.until(lambda: len(self.sent) > 50)
        self.clock.extra, asked = 2 * control.SILENT_FINGER, self.clock.asked  # the window has crashed, but the text has its turn
        await self.until(lambda: self.clock.asked > asked)  # the watch does not get further than this round: it waits for its turn
        await asyncio.sleep(0.05)
        self.assertEqual(list(self.hands.fingers), [1])
        await self.end()
        self.assertEqual(await text, b"")
        self.assertEqual((self.hands.fingers, ("touch", bytes(13)) in self.sent), ({}, True))

    async def test_at_the_end_a_finger_is_lifted_that_was_just_being_lifted(self):
        """The person takes over, and in this moment MirrorHand ends."""
        ai, person = await self.connect("Claude"), await self.connect("human")
        answers = [ai.ask("path", points=[[1, 1], [2, 2]], pause=1)]
        await self.until(lambda: self.hands.fingers)
        self.delay = 0.1
        answers.append(person.ask("finger", id=2, phase="down", x=1, y=1))
        await self.until(lambda: self.control.blocked)
        await self.end()
        self.assertTrue(self.lifted())
        await asyncio.gather(*answers)


class Dying:
    """A service that dies while it answers. Each command gets the next answer: what is still sent, and how the connection ends."""

    STAYS, ENDS, KILLED = range(3)

    def __init__(self, *answers):
        self.heard, self.answers = [], list(answers)
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            try:
                client, _ = self.socket.accept()
            except OSError:  # the test is over
                return
            with contextlib.suppress(OSError), client, client.makefile("rb") as lines:
                for line in lines:
                    self.heard.append(json.loads(line)["cmd"])
                    text, end = self.answers.pop(0)
                    client.sendall(text)
                    if end == self.KILLED:
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))
                    if end != self.STAYS:
                        break

    def close(self):
        self.socket.close()
        self.thread.join(5)


class FromOutside(unittest.TestCase):
    """The client other programs use, with the server in a thread of its own."""

    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": home.name, "MIRRORHAND_CONTROL": "1"})  # never the real service
        patch.start()
        self.addCleanup(patch.stop)
        self.sent = []

    def service(self, token="one", port=0):
        ready, stop, box = threading.Event(), None, {}

        async def main():
            nonlocal stop
            loop, end = asyncio.get_running_loop(), asyncio.Event()
            stop = partial(loop.call_soon_threadsafe, end.set)

            async def send(kind, data):
                self.sent.append((kind, bytes(data)))

            c = Control(Hands(send), token)
            c.connected = True
            server = await c.serve(port)
            box["port"] = server.sockets[0].getsockname()[1]
            ready.set()
            await end.wait()
            server.close()
            for client in list(c.clients):
                client.writer.transport.abort()
            await asyncio.sleep(0.02)

        t = threading.Thread(target=lambda: asyncio.run(main()))
        t.start()
        self.assertTrue(ready.wait(PATIENCE))
        (store.home() / "token").write_text(token, "ascii")
        os.environ["MIRRORHAND_CONTROL"] = str(box["port"])

        def end():
            if t.is_alive():
                stop()
                t.join(PATIENCE)

        self.addCleanup(end)
        return box["port"], end

    def test_no_name_makes_a_program_the_person(self):
        for name in "human", " Human\n", "HUMAN", "HUMAN\u200b", "ｈｕｍａｎ", "h\u2060uman", "\u3164human":
            with self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                Link(name)
        self.service()
        with contextlib.closing(Link(PERSON)) as person, contextlib.closing(Link("Claude")) as ai:
            person("pause")
            with self.assertRaisesRegex(PhoneError, "HUMAN_IN_CONTROL"):
                ai("touch", x=1, y=1)
            person("touch", x=1, y=1)

    def test_a_long_name_holds_nobody_up(self):
        """Unicode makes 18 letters out of one of these. 300,000 of them kept the gate busy for 42 s, and every gesture with it."""
        lengths = []
        with mock.patch.object(link.unicodedata, "normalize", lambda form, text: lengths.append(len(text)) or text):
            self.assertEqual(link.shown("\ufdfa" * 300_000), "\ufdfa" * 40)
        self.assertLessEqual(lengths[0], 200)

    def test_no_name_makes_a_program_a_part_of_mirrorhand(self):
        """Their end lets an AI of the same name go on that the person has stopped."""
        for name in "Skill wifi", " skill\u200b  wifi", "SKILL x", "Website test", "Extra screen", "MirrorHand":
            with self.assertRaisesRegex(PhoneError, "NOT_ALLOWED"):
                Link(name)
            self.assertEqual(Link(link.Ours(name)).who, link.program(link.Ours(name)))
        self.assertEqual([link.program(name) for name in ("Skillful", "Skill", "Extra")], ["Skillful", "Skill", "Extra"])

    def test_commands_and_errors(self):
        self.service()
        link = Link("Claude")
        self.addCleanup(link.close)
        before = time.perf_counter()
        self.assertTrue(before < link("touch", x=1, y=1, hold=0)["landed"] < time.perf_counter())
        self.assertEqual(link("status")["state"], "ai")
        with self.assertRaises(PhoneError) as e:
            link("touch")
        self.assertEqual(e.exception.code, "BAD_COMMAND")

    def test_nothing_is_running(self):
        for prepare in (lambda: None, lambda: (store.home() / "token").write_text("x")):
            prepare()
            with self.assertRaises(PhoneError) as e:
                Link("Claude")("status")
            self.assertEqual(e.exception.code, "NOT_RUNNING")

    def test_it_finds_a_restarted_service(self):
        port, end = self.service("one")
        link = Link("Claude")
        self.addCleanup(link.close)
        link("status")
        end()
        self.service("two", port)
        self.assertEqual(link("status")["state"], "ready")

    def test_after_a_restart_an_action_reaches_the_new_service(self):
        port, end = self.service("one")
        link = Link("Claude")
        self.addCleanup(link.close)
        link("touch", x=1, y=1, hold=0)
        end()
        self.service("two", port)
        link("touch", x=2, y=2, hold=0)  # nothing went out on the dead connection, so this is certain
        self.assertEqual([d[2] for _, d in self.sent if d[0]], [1, 2])

    def dying(self, *answers):
        service = Dying(*answers)
        self.addCleanup(service.close)
        (store.home() / "token").write_text("one", "ascii")
        os.environ["MIRRORHAND_CONTROL"] = str(service.socket.getsockname()[1])
        link = Link("Claude")
        self.addCleanup(link.close)
        return service, link

    def test_if_the_service_dies_an_action_is_not_repeated_but_a_question_is(self):
        fine = b'{"ok": true}\n', Dying.STAYS
        for broken in (b"", Dying.ENDS), (b'{"ok": tr', Dying.ENDS), (b"", Dying.KILLED):
            with self.subTest(broken):
                service, link = self.dying(fine, broken, fine)
                link("status")
                with self.assertRaises(PhoneError) as e:
                    link("touch", wait=5, x=1, y=1)
                self.assertEqual((e.exception.code, service.heard), ("UNKNOWN_RESULT", ["status", "touch"]))
                self.assertIn("look at the screen", e.exception.detail)

                service, link = self.dying(fine, broken, fine)
                link("status")
                self.assertEqual((link("status", wait=5), service.heard), ({}, ["status"] * 3))

    def test_a_watcher_ends_with_the_service_however_that_ends(self):
        for rest, end in (b"", Dying.ENDS), (b'{"event": "sta', Dying.ENDS), (b"", Dying.KILLED):
            with self.subTest(rest=rest, end=end):
                _, link = self.dying((b'{"event": "state"}\n' + rest, end))
                seen = [e["event"] for e in link.watch()]
                self.assertIn(seen, [["state"], []] if end == Dying.KILLED else [["state"]])  # Windows throws away what a killed process has sent
                link.close()  # twice does no harm
                self.assertIsNone(link.socket)

    def test_a_service_that_hangs_up_every_time(self):
        self.service("one")
        (store.home() / "token").write_text("wrong", "ascii")
        with self.assertRaises(PhoneError) as e, self.assertLogs("control", "WARNING"):
            Link("Claude")("status")
        self.assertEqual(e.exception.code, "NOT_RUNNING")

    def test_an_action_without_an_answer_in_time_is_not_sent_again(self):
        """Nobody knows whether it was done, and a second time it might buy twice. A question may be asked again."""
        silent, late = (b"", Dying.STAYS), (b'{"ok": true, "state": "late"}\n', Dying.STAYS)
        service, link = self.dying(silent, silent, late)
        for cmd, fields, code in ("touch", {"x": 1, "y": 1}, "UNKNOWN_RESULT"), ("ask", {"text": "Send?"}, "NO_ANSWER"):
            with self.subTest(cmd), self.assertRaises(PhoneError) as e:
                link(cmd, wait=0.05, **fields)
            self.assertEqual((e.exception.code, link.socket), (code, None))  # a late answer must not count for the next command
        self.assertEqual((link("status"), service.heard), ({"state": "late"}, ["touch", "ask", "status"]))

    def test_watching(self):
        _, end = self.service()
        events = Link(PERSON).watch(inputs=True)
        self.assertEqual(next(events)["state"], "ready")
        link = Link("Claude")
        link("activity", text="reads")
        self.assertEqual(next(events)["text"], "reads")
        link("touch", x=3, y=4, hold=0)
        self.assertEqual(next(events)["cmd"], "touch")
        link.close()
        end()
        self.assertTrue(all(e["event"] == "state" for e in events))


if __name__ == "__main__":
    unittest.main()
