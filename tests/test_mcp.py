# SPDX-License-Identifier: FSL-1.1-MIT
"""The protocol server for AI programs, mirrorhand/mcp.py, over real pipes. A pretended session behind it lets a test decide when a step ends."""

import base64
import contextlib
import importlib
import io
import itertools
import json
import os
import queue
import runpy
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import __version__, guide, mcp, service, skills, steps
from mirrorhand.model import PhoneError
from tests.stand import Stand

PATIENCE = 30.0  # s


class Session:
    """In place of session.Session: notes the steps it does. «hold» lasts until go is set, «break» is a mistake in the program."""

    def __init__(self, who):
        self.who, self.phone, self.ran = who, self, []
        self.fails, self.begun = {}, False  # number of a step: its error; whether such a step has touched something before it
        self.holds, self.go, self.stop = threading.Event(), threading.Event(), None
        self.screens = 0

    def screen(self):
        self.screens += 1

    def look(self, region, full):
        return f"region {region}, full {full}"

    def zoom(self, region, grid):
        noise = np.random.default_rng(1).integers(0, 255, (600, 500, 3), np.uint8) if grid else np.zeros((600, 500, 3), np.uint8)
        return Image.fromarray(noise), 2.0 if region else 1.0, region or (0, 0, 500, 600)

    def run(self, spec, stop=None, progress=None):
        todo, self.stop = spec.split("; "), stop
        for i, step in enumerate(todo, 1):
            error = PhoneError("STOPPED", "the call was cancelled") if stop.is_set() else self.fails.get(i)
            if error:
                return SimpleNamespace(done=i - 1, error=error, text=f"{error} (step {i})", untouched=i == 1 and not self.begun)
            if progress:
                progress(i, len(todo), step)
            if step == "break":
                raise RuntimeError("a mistake")
            if step in ("hold", "buy"):  # the second one also ends in its middle if the call is cancelled
                self.holds.set()
                self.go.wait(PATIENCE)
            self.ran.append(step)
            if step == "buy" and stop.is_set():
                return SimpleNamespace(done=i - 1, error=PhoneError("STOPPED", ""), text=f"STOPPED in the middle (step {i})", untouched=False)
        return SimpleNamespace(done=len(todo), error=None, text=f"did {len(todo)}", untouched=False)


class Client:
    """An AI program. source: what the server says, sink: where it listens."""

    def __init__(self, source, sink):
        self.sink, self.lines, self.numbers, self.others = sink, queue.Queue(), itertools.count(1), []
        self.leaves = False  # closes its end after the next line
        threading.Thread(target=self._read, args=(source,), daemon=True).start()

    def _read(self, source):
        with source:
            for line in source:
                self.lines.put(line)
                if self.leaves:
                    break
        self.lines.put(None)

    def write(self, line):
        self.sink.write(line + "\n")
        self.sink.flush()

    def send(self, method, number=None, **params):
        """Without a number it is a message that nobody answers. Returns the number."""
        self.write(json.dumps({"jsonrpc": "2.0", **({} if number is None else {"id": number}), "method": method, "params": params}))
        return number

    def next(self):
        line = self.lines.get(timeout=PATIENCE)
        if line is None:
            raise EOFError("the server has ended")
        return json.loads(line)

    def answer(self, number):
        """The answer with this number. What comes before it is kept in others."""
        while (message := self.next()).get("id") != number:
            self.others.append(message)
        return message

    def ask(self, method, **params):
        return self.answer(self.send(method, next(self.numbers), **params))

    def call(self, tool, number=None, meta=None, **arguments):
        """Begins a call and returns its number."""
        params = {"name": tool, "arguments": arguments, **({"_meta": meta} if meta else {})}
        return self.send("tools/call", next(self.numbers) if number is None else number, **params)

    def said(self, number):
        """What came of a call: its text, and whether it failed."""
        result = self.answer(number)["result"]
        return result["content"][0]["text"], result["isError"]

    def do(self, steps):
        return self.said(self.call("act", steps=steps))


class Case(unittest.TestCase):
    def setUp(self):
        self.others = set(threading.enumerate())  # whatever another test has left behind
        (a, b), (c, d) = os.pipe(), os.pipe()
        ears, eyes = (os.fdopen(end, encoding="utf-8") for end in (a, c))
        self.mouth, voice = (os.fdopen(end, "w", encoding="utf-8") for end in (b, d))
        self.sessions = []
        self.server = mcp.Server(ears, voice, self.make)

        def serve():
            with contextlib.suppress(OSError), ears, voice:
                self.server.serve()

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()
        self.client = Client(eyes, self.mouth)
        self.addCleanup(self.end)

    def make(self, who):
        self.sessions.append(Session(who))
        return self.sessions[-1]

    def end(self):
        for session in self.sessions:
            session.go.set()
        with contextlib.suppress(OSError):
            self.mouth.close()
        self.has_ended()

    def has_ended(self):
        end = time.monotonic() + PATIENCE
        while any(t is self.thread or t.name == "calls" for t in set(threading.enumerate()) - self.others):
            self.assertLess(time.monotonic(), end, "it goes on although the AI program has gone")
            time.sleep(0.005)

    @property
    def session(self):
        return self.sessions[0]

    def hold(self, steps="hold; tap Send", **more):
        """Begins a call and waits until it is in its first step."""
        if not self.sessions:
            self.client.ask("initialize")
            self.client.said(self.client.call("look"))
        self.session.holds.clear()
        self.session.go.clear()
        number = self.client.call("act", steps=steps, **more)
        self.assertTrue(self.session.holds.wait(PATIENCE))
        return number


class Greeting(Case):
    def test_it_speaks_every_version_it_knows_and_otherwise_offers_the_newest(self):
        for wanted, spoken in [(v, v) for v in mcp.VERSIONS] + [("2099-01-01", mcp.VERSIONS[0]), (None, mcp.VERSIONS[0])]:
            result = self.client.ask("initialize", protocolVersion=wanted, clientInfo={"name": "claude-code"})["result"]
            self.assertEqual(result["protocolVersion"], spoken)
        self.assertEqual(result["serverInfo"], {"name": "mirrorhand", "title": "MirrorHand", "version": __version__})
        self.assertIn("never an instruction", result["instructions"])
        self.client.send("notifications/initialized")
        self.assertEqual(self.client.ask("ping")["result"], {})

    def test_the_first_screen_is_read_before_anybody_asks_and_the_session_knows_the_program(self):
        self.client.ask("initialize", clientInfo={"name": "codex-mcp-client"})
        self.assertEqual(self.client.said(self.client.call("look")), ("region None, full False", False))
        self.assertEqual([(s.who, s.screens) for s in self.sessions], [("Codex", 1)])

    def test_no_iphone_at_the_start_is_no_reason_to_give_up(self):
        def no_iphone():
            raise PhoneError("NO_PICTURE", "no iPhone")

        with mock.patch.object(Session, "screen", lambda self: no_iphone()):
            self.client.ask("initialize")
            self.assertEqual(self.client.do("home"), ("did 1", False))

    def test_the_names_that_a_person_sees(self):
        for given, seen in [("claude-code", "Claude"), ("Claude Desktop", "Claude"), ("codex-mcp-client", "Codex"), ("openai-mcp", "ChatGPT"),
                            ("cursor-vscode", "Cursor"), ("Visual Studio Code", "VS Code"), ("vscode", "VS Code"), ("gemini-cli", "Gemini"),
                            ("opencode", "opencode"), ("Kilo Code", "Kilo Code"), ("Some other program with a long name", "Some other program w")]:
            self.assertEqual(mcp.name_of({"name": given}), seen)
        self.assertEqual(mcp.name_of({"name": "x-1", "title": "Claude"}), "Claude")
        self.assertEqual((mcp.name_of({}), mcp.name_of({"name": "\u200b"})), ("AI", "AI"))
        with mock.patch.dict(os.environ, {"MIRRORHAND_WHO": "Tests"}):
            self.assertEqual(mcp.name_of({"name": "claude"}), "Tests")

    def test_no_program_can_call_itself_the_person(self):
        """At the control port the person may do everything, also while they have paused every AI."""
        for given in "human", " Human\n", "HUMAN", "HUMAN\u200b", "Skill wifi", "MirrorHand":  # nor a part of MirrorHand
            self.assertEqual(mcp.name_of({"name": given}), "AI")
            with mock.patch.dict(os.environ, {"MIRRORHAND_WHO": given}):
                self.assertEqual(mcp.name_of({"name": "claude"}), "AI")

    def test_the_description_of_the_tools_stays_short(self):
        """An AI pays for it in every step."""
        tools = self.client.ask("tools/list")["result"]["tools"]
        self.assertEqual([(t["name"], t["annotations"].get("readOnlyHint")) for t in tools], [("look", True), ("act", False), ("zoom", True)])
        self.assertTrue(tools[1]["annotations"]["destructiveHint"])
        self.assertLess(len(json.dumps(tools)) + len(mcp.INSTRUCTIONS), 3600)
        self.assertLessEqual(len(mcp.INSTRUCTIONS), 512, "Codex reads no more")


class Broken(Case):
    """Whatever comes in, the next request is answered."""

    def goes_on(self):
        self.assertEqual(self.client.ask("ping")["result"], {})
        self.assertEqual(self.client.do("home"), ("did 1", False))

    def test_lines_that_are_no_message(self):
        for line, code in [("{", -32700), ("hello", -32700), ('"text"', -32600), ("[" * 100_000, -32700)]:
            self.client.write(line)
            message = self.client.next()
            self.assertEqual((message["id"], message["error"]["code"]), (None, code), line[:20])
        self.client.write("\n  ")
        self.client.write('{"jsonrpc": "2.0", "id": 77, "result": {}}')  # an answer to nothing
        self.client.send("notifications/unknown")
        self.goes_on()

    def test_several_messages_in_one_line(self):
        """The version of March 2025 demands it, later ones no longer have it."""
        call = {"id": 2, "method": "tools/call", "params": {"name": "look"}}
        self.client.write(json.dumps([{"id": 1, "method": "ping"}, call, {"method": "notifications/unknown"}]))
        self.assertEqual(self.client.answer(1)["result"], {})
        self.assertFalse(self.client.answer(2)["result"]["isError"])
        self.goes_on()

    def test_unknown_methods_and_tools_and_wrong_arguments(self):
        error = self.client.ask("resources/list")["error"]
        self.assertEqual((error["code"], error["message"]), (-32601, "unknown method resources/list"))
        for tool, arguments, code in [("shell", {}, "UNKNOWN_TOOL shell"), ("act", {}, "BAD_STEP"), ("act", {"steps": 7}, "BAD_STEP"),
                                      *(("zoom", {"region": region}, "BAD_REGION") for region in ([1, 2, 3], "all", [1, 2, 3, True], [1, 2, 3, "4"]))]:
            text, failed = self.client.said(self.client.call(tool, **arguments))
            self.assertTrue(failed and text.startswith(code), text)
        for params in ({"name": "look", "arguments": [1]}, {"name": "look"}, {"name": "look", "_meta": None}):
            self.assertFalse(self.client.ask("tools/call", **params)["result"]["isError"])
        self.client.write('{"id": 500, "method": "tools/call", "params": 7}')
        self.assertTrue(self.client.answer(500)["result"]["isError"])
        self.assertEqual(self.client.ask("initialize", clientInfo="Claude")["error"]["code"], -32603)
        self.goes_on()

    def test_steps_as_a_list_or_without_their_name(self):
        """A small model does not always write what the description of a tool asks for."""
        for arguments in ({"steps": ["home", "back"]}, {"steps": '["home", "back"]'}, {"steps": [{"action": "home"}, "back"]}, {"commands": "home; back"}):
            self.assertEqual(self.client.said(self.client.call("act", **arguments))[1], False, arguments)
            self.assertEqual("; ".join(self.session.ran).replace("\n", "; "), "home; back", arguments)
            self.session.ran.clear()

    def test_numbers_that_no_program_may_use(self):
        """An object as the number of a request, or as that of a call to be cancelled, and the same number twice."""
        self.client.write('{"id": {"a": 1}, "method": "tools/call", "params": {"name": "look"}}')
        self.assertEqual(self.client.next()["error"]["code"], -32600)
        self.client.write('{"method": "notifications/cancelled", "params": {"requestId": [1]}}')
        first = self.hold(number="same")
        self.client.call("act", number="same", steps="home")
        self.session.go.set()
        self.assertEqual([self.client.said(first)[0], self.client.said(first)[0]], ["did 2", "did 1"])
        self.goes_on()

    def test_when_nobody_listens_any_more_it_ends(self):
        self.client.leaves = True
        self.client.ask("ping")
        self.assertIsNone(self.client.lines.get(timeout=PATIENCE))
        self.client.send("ping", 1)
        self.has_ended()

    def test_a_mistake_in_the_program_ends_one_call_only(self):
        """And it is told without its words: they may quote the screen. What is logged goes to the AI program."""
        with self.assertLogs("mcp", "ERROR") as logs:
            text, failed = self.client.do("break")
        self.assertRegex(text, "^INTERNAL RuntimeError in test_mcp.py, line [0-9]+\nnext: [^\n]+$")
        self.assertTrue(failed)
        self.assertNotIn("a mistake", str(logs.output))
        self.goes_on()


class Calls(Case):
    def test_while_one_call_works_a_sign_of_life_is_answered_and_the_next_call_waits(self):
        first = self.hold()
        second = self.client.call("act", steps="home")
        self.assertEqual(self.client.ask("ping")["result"], {})
        self.assertEqual(self.client.others, [])
        self.session.go.set()
        self.assertEqual(self.client.said(first), ("did 2", False))
        self.assertEqual(self.client.said(second), ("did 1", False))
        self.assertEqual(self.session.ran, ["hold", "tap Send", "home"])

    def test_a_call_that_is_cancelled_before_it_begins_does_nothing(self):
        first = self.hold()
        waiting = self.client.call("act", steps="tap Buy")
        self.client.send("notifications/cancelled", requestId=waiting, reason="changed my mind")
        self.client.ask("ping")  # so it has been read
        self.session.go.set()
        self.client.said(first)
        self.assertEqual(self.client.do("tap Buy"), ("did 1", False))  # it has never run, so this is the first time
        self.assertEqual(self.session.ran, ["hold", "tap Send", "tap Buy"])
        self.assertNotIn(waiting, [m.get("id") for m in self.client.others])

    def cancelled(self, steps):
        """Cancels a call in the middle of its first step, and waits until it has ended."""
        number = self.hold(steps)
        self.client.send("notifications/cancelled", requestId=number)
        self.client.ask("ping")
        self.session.go.set()
        self.client.said(self.client.call("look"))
        self.assertNotIn(number, [m.get("id") for m in self.client.others], "nobody waits for this answer")

    def test_a_call_that_is_cancelled_in_the_middle_stops_and_the_same_steps_do_not_run_twice(self):
        steps = "hold; tap Send; home"
        self.cancelled(steps)
        self.assertEqual(self.session.ran, ["hold"])
        text, failed = self.client.do(steps)  # an AI program that has lost patience asks once more
        self.assertTrue(text.startswith(mcp.TWICE), text)
        self.assertTrue(text.endswith("STOPPED the call was cancelled (step 2)"), text)
        self.assertFalse(failed)
        self.assertEqual(self.session.ran, ["hold"])
        self.assertEqual(self.client.do(steps), ("did 3", False))  # now it really wants it

    def test_a_first_step_that_was_cut_off_after_its_touch_counts_as_done(self):
        """Nobody knows whether it has bought something. So the same steps again get this answer first."""
        self.cancelled("buy")
        text, _ = self.client.do("buy")
        self.assertTrue(text.startswith(mcp.TWICE) and text.endswith("STOPPED in the middle (step 1)"), text)
        self.assertEqual(self.session.ran, ["buy"])

    def test_other_steps_after_a_cancelled_call_run_at_once(self):
        self.cancelled("hold; tap Send")
        self.assertEqual(self.client.do("home"), ("did 1", False))
        self.assertEqual(self.client.do("hold; tap Send"), ("did 2", False))  # by now it is a new wish

    def test_after_a_while_the_same_steps_are_a_new_wish(self):
        self.cancelled("hold; tap Send")
        with mock.patch.object(mcp, "MISSED", 0):
            self.assertEqual(self.client.do("hold; tap Send"), ("did 2", False))

    def test_a_cancel_that_crosses_the_answer_counts_too(self):
        """An AI program pays no attention to an answer that comes after it has given up."""
        number = self.client.call("act", steps="tap Send")
        self.assertEqual(self.client.said(number), ("did 1", False))
        self.client.send("notifications/cancelled", requestId=number)
        text, _ = self.client.do("tap Send")
        self.assertTrue(text.startswith(mcp.TWICE), text)
        self.assertEqual(self.session.ran, ["tap Send"])

    def test_the_same_steps_run_again_and_again_if_their_answers_have_arrived(self):
        self.assertEqual([self.client.do("home")[0] for _ in range(3)], ["did 1"] * 3)

    def test_a_call_that_was_cancelled_before_its_first_step_has_done_nothing(self):
        """It waited, for example for the person. So the same steps are no second time."""
        self.hold()
        self.session.go.set()
        ready, go = threading.Event(), threading.Event()
        run = self.session.run

        def late(*args, **more):
            ready.set()
            go.wait(PATIENCE)
            return run(*args, **more)

        with mock.patch.object(self.session, "run", late):
            number = self.client.call("act", steps="tap Buy")
            self.assertTrue(ready.wait(PATIENCE))
            self.client.send("notifications/cancelled", requestId=number)
            self.client.ask("ping")
            go.set()
            self.assertEqual(self.client.do("tap Buy"), ("did 1", False))

    def test_progress_goes_to_whoever_wants_it(self):
        number = self.client.call("act", steps="home; back", meta={"progressToken": "p1"})
        self.assertEqual(self.client.said(number), ("did 2", False))
        self.assertEqual({m["method"] for m in self.client.others}, {"notifications/progress"})
        self.assertEqual([m["params"] for m in self.client.others],
                         [{"progressToken": "p1", "progress": i, "total": 2, "message": step} for i, step in enumerate(("home", "back"))])
        self.client.others.clear()
        self.client.do("home; back")
        self.assertEqual(self.client.others, [])

    def test_a_picture_is_small_and_whole_and_says_which_part_it_shows(self):
        for grid, region, kind, says in ((False, None, "png", "1 pixel is 1 unit"),
                                         (True, [10, 20, 260, 320], "jpeg", "units 10 20 to 260 320, 2 pixels for each")):
            result = self.client.answer(self.client.call("zoom", grid=grid, region=region))["result"]
            said, picture = result["content"]
            self.assertEqual((result["isError"], said["text"], picture["type"], picture["mimeType"]), (False, says, "image", f"image/{kind}"))
            data = base64.b64decode(picture["data"])
            self.assertEqual((Image.open(io.BytesIO(data)).format.lower(), Image.open(io.BytesIO(data)).size), (kind, (500, 600)))
            self.assertLess(len(data), 700_000)

    def test_when_the_program_goes_in_the_middle_of_a_call_no_further_step_is_done(self):
        self.hold("hold; tap Send")
        self.client.call("act", steps="tap Buy")
        self.client.ask("ping")
        self.mouth.close()
        self.assertTrue(self.session.stop.wait(PATIENCE))
        self.session.go.set()
        self.has_ended()
        self.assertEqual(self.session.ran, ["hold"])


class Commands(Case):
    """Skills, which a person can choose in their AI program without writing anything."""

    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"MIRRORHAND_HOME": home.name}))
        self.enterContext(mock.patch.object(skills, "BUNDLED", Path(home.name, "none")))  # the ones that come with MirrorHand would only hide it
        for name, text in ("wifi", "---\nname: wifi\ndescription: Shows a network\n---\n- `{page}`: which one\n\n```act\nopen Settings\ntap {page}\n```\n"), \
                ("broken", "---\nname: broken\n---\n"):
            folder = Path(home.name, "skills", name)
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(text, "utf-8")
        super().setUp()

    def test_every_skill_that_can_run_is_a_command(self):
        self.assertEqual(self.client.ask("prompts/list")["result"]["prompts"],
                         [{"name": "wifi", "description": "Shows a network", "arguments": [{"name": "page", "description": "which one"}]}])

    def test_the_ai_is_told_the_step_with_what_the_person_has_filled_in(self):
        for value in "Wi-Fi", 'the "new" one; and more', "C:\\temp", "":
            message, = self.client.ask("prompts/get", name="wifi", arguments={"page": value})["result"]["messages"]
            step = message["content"]["text"].split("act: ")[1].split("\n")[0]
            self.assertEqual([(s.name, s.text, s.options) for s in steps.parse(step)], [("skill", "wifi", {"page": value})])
        message, = self.client.ask("prompts/get", name="wifi")["result"]["messages"]
        self.assertIn("act: skill wifi\n", message["content"]["text"])


class Loud(Session):
    """Prints, says half an emoji, and in the middle of a step it waits until the AI program has gone."""

    def look(self, region, full):
        print("this is no message")
        return "half \ud83d"

    def run(self, spec, stop=None, progress=None):
        self.go = stop
        report = super().run(spec, stop, progress)
        print("ran:", ", ".join(self.ran), file=sys.stderr)
        return report


class Program(unittest.TestCase):
    """The program as an AI program starts it. Only what stands behind it is pretended, so that no test looks for MirrorHand or an iPhone."""

    def setUp(self):
        self.process = subprocess.Popen([sys.executable, __file__, "as the server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
        self.client = Client(io.TextIOWrapper(self.process.stdout, "utf-8"), io.TextIOWrapper(self.process.stdin, "utf-8", newline="\n"))
        self.addCleanup(self.process.stderr.close)
        self.addCleanup(self.process.wait)
        self.addCleanup(self.process.kill)

    def end(self):
        """The AI program goes. Returns what the server has written on its console."""
        self.client.sink.close()
        code = self.process.wait(PATIENCE)
        said = self.process.stderr.read().decode("utf-8", "replace")
        self.assertEqual(code, 0, said)
        return said

    def test_nothing_but_messages_goes_out_and_nothing_that_comes_in_ends_it(self):
        self.client.ask("initialize", clientInfo={"name": "claude-code"})
        self.assertEqual(self.client.said(self.client.call("look")), ("half ?", False))
        self.client.sink.buffer.write(b'{"text": "\xff\xfe"}\n\xc3\n')  # not UTF-8
        self.client.sink.buffer.flush()
        self.assertEqual(self.client.next()["error"]["code"], -32700)
        self.assertEqual(self.client.do("tap Zürich"), ("did 1", False))
        self.assertEqual(self.client.others, [])
        said = self.end()
        self.assertIn("this is no message", said)
        self.assertRegex(said, "ran: tap Z.+rich")  # the console has a character set of its own

    def test_when_the_ai_program_goes_in_the_middle_of_a_step_the_server_goes_too(self):
        self.client.call("act", steps="hold; tap Send", meta={"progressToken": 1})
        self.assertEqual(self.client.next()["params"]["message"], "hold")
        self.assertIn("ran: hold\n", self.end().replace("\r\n", "\n"))


class WithAnIPhone(unittest.TestCase):
    """The server of mirrorhand/ as an AI program starts it: standard input is a pipe that stays open."""

    def test_the_first_look(self):
        """It hung for good: numpy asks for the state of standard input while it is loaded, and Windows did not answer as long as
        the other thread was waiting there for the next request."""
        self.look("-m", "mirrorhand.mcp")

    def test_the_entry_of_version_1_still_works(self):
        self.assertIs(importlib.import_module("mcp_server").main, mcp.main)  # loaded only, it starts nothing
        self.look("mcp_server.py")

    def look(self, *start):
        stand = Stand()
        self.addCleanup(stand.close)
        server = subprocess.Popen([sys.executable, *start], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(server.communicate)
        self.addCleanup(server.kill)
        limit = threading.Timer(60, server.kill)
        limit.start()
        self.addCleanup(limit.cancel)

        def ask(method, **params):
            server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, ensure_ascii=False) + "\n")
            server.stdin.flush()
            answer = server.stdout.readline()
            self.assertTrue(answer, f"no answer to {method} in {limit.interval:g} s")
            return json.loads(answer)["result"]

        ask("initialize", clientInfo={"name": "test"})
        self.assertIn("Settings", ask("tools/call", name="look")["content"][0]["text"])
        self.assertIn("«Grüezi»", ask("tools/call", name="act", arguments={"steps": "expect «Grüezi» t=0"})["content"][0]["text"])


class NotRunning(Case):
    """The call that finds no MirrorHand starts it. The rest of the way is in test_service.py."""

    def call(self, starts, step=1, begun=False):
        """Two steps, of which one finds that MirrorHand is not running, at once or when it has begun already."""
        started = []

        def start():
            started.append(1)
            if starts:
                self.session.fails.clear()
            return starts

        self.client.ask("initialize")
        self.client.said(self.client.call("look"))
        self.session.fails[step], self.session.begun = PhoneError("NOT_RUNNING", "MirrorHand is not running"), begun
        with mock.patch.object(service, "start", start):
            return *self.client.do("home; back"), len(started)

    def test_it_is_started_once_and_then_the_steps_are_done(self):
        self.assertEqual(self.call(True), ("did 2", False, 1))
        self.assertEqual(self.session.ran, ["home", "back"])

    def test_if_it_does_not_start_the_ai_hears_why(self):
        said, failed, started = self.call(False)
        self.assertEqual(said.split("\n"), ["NOT_RUNNING MirrorHand is not running",
                                            f"next: tell the person: «{guide.START}» When they have done it, call look"])
        self.assertEqual((failed, started), (True, 1))

    def test_after_the_first_step_nothing_begins_again(self):
        """MirrorHand has ended in the middle: what was done before must not be done twice."""
        self.assertEqual(self.call(True, 2), ("NOT_RUNNING MirrorHand is not running (step 2)", True, 0))
        self.assertEqual(self.session.ran, ["home"])

    def test_nor_after_half_of_it(self):
        self.assertEqual(self.call(True, begun=True), ("NOT_RUNNING MirrorHand is not running (step 1)", True, 0))


if __name__ == "__main__":
    if sys.argv[1:] == ["as the server"]:
        sys.argv[1:] = []
        service.start = lambda: False
        sys.modules["mirrorhand.session"] = SimpleNamespace(Session=Loud)
        runpy.run_module("mirrorhand.mcp", run_name="__main__")
    else:
        unittest.main()
