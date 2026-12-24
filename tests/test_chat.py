# SPDX-License-Identifier: FSL-1.1-MIT
"""The chat with real processes that speak the protocols of Claude Code and Codex. No test reaches an AI or an iPhone."""

import asyncio
import contextlib
import ctypes
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import chat as module
from mirrorhand.chat import Chat
from mirrorhand.model import PhoneError
from tests.stand import Stand

DOUBLE = Path(__file__).with_name("chat_double.py")
PYTHON = [sys._base_executable, "-I", "-S"]  # not the launcher of the venv: that would be one process more each time
PATIENCE = 60  # s for what takes one on a PC that has nothing else to do
DARK = "Dark mode is on. 👋\u2028Grüezi"
NOTHING = {"step": "", "what": ""}


def runs(pid):
    handle = ctypes.windll.kernel32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    try:
        return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) != 0
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


class Case(unittest.TestCase):
    INSTALLED = "claude", "codex"

    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.here = Path(place.name)
        for name in ("bin", "record", "claude", "codex", "home"):
            (self.here / name).mkdir()
        self.env(PATH=f"{self.here / 'bin'};{os.path.join(os.environ['SYSTEMROOT'], 'System32')}", MIRRORHAND_HOME=str(self.here / "mine"),
                 USERPROFILE=str(self.here / "home"), APPDATA=str(self.here / "home"), LOCALAPPDATA=str(self.here / "home"),
                 CLAUDE_CONFIG_DIR=str(self.here / "claude"), CODEX_HOME=str(self.here / "codex"), CHAT_RECORD=str(self.here / "record"),
                 MIRRORHAND_CONTROL="18765", CLAUDECODE=None)
        self.install(*self.INSTALLED)
        self.events, self.news = [], threading.Condition()
        self.chat = self.open()

    def env(self, **more):
        patch = mock.patch.dict(os.environ, {k: v for k, v in more.items() if v is not None})
        patch.start()
        self.addCleanup(patch.stop)
        for name in (k for k, v in more.items() if v is None):
            os.environ.pop(name, None)

    def install(self, *names):
        for old in (self.here / "bin").iterdir():
            old.unlink()
        for name in names:
            (self.here / "bin" / f"{name}.cmd").write_text(f'@"{PYTHON[0]}" -I -S "{DOUBLE}" {name} %*\n', "utf-8")

    def settings(self, chat):
        (self.here / "mine").mkdir(exist_ok=True)
        (self.here / "mine" / "settings.json").write_text(json.dumps({"language": "de", "chat": chat}), "utf-8")

    def open(self, *more, hear=None):
        chat = Chat(hear or self.hear, server=[*PYTHON, DOUBLE, "server", "it's one", *more])
        self.addCleanup(chat.new)
        return chat

    def hear(self, event):
        (self.here / "record" / "shown").write_text(event["text"].strip(), "utf-8")  # the double waits for both, so nothing is over before it is shown
        if event["step"]:
            (self.here / "record" / "seen").touch()
        with self.news:
            self.events.append((time.monotonic(), event))
            self.news.notify_all()

    def until(self, condition):
        with self.news:
            if not self.news.wait_for(condition, PATIENCE):
                self.fail(f"this never came: {[e for _, e in self.events]}")

    def states(self):
        return [e["state"] for _, e in self.events]

    def last(self):
        """The last event of the running prompt."""
        self.until(lambda: self.events and self.events[-1][1]["state"] in ("done", "failed", "stopped"))
        return self.events[-1][1]

    def ask(self, text, ai="", chat=None):
        self.events.clear()
        (chat or self.chat).send(text, ai)
        return self.last()

    def begin(self, text, step, ai=""):
        """Sends a prompt and waits until the AI is at this step."""
        self.events.clear()
        self.chat.send(text, ai)
        self.until(lambda: any(e["step"] == step for _, e in self.events))

    def held(self):
        """-> a chat whose window does not take the first event until the other one is set"""
        go = threading.Event()
        return self.open(hear=lambda event: go.wait(PATIENCE) and self.hear(event)), go

    def records(self, role):
        """What the doubles have written down, in the order of their starts."""
        found = []
        for file in sorted((self.here / "record").glob(f"*-{role}-*.json")):
            for _ in range(500):
                with contextlib.suppress(PermissionError, FileNotFoundError):  # it is just being replaced
                    found.append(json.loads(file.read_text("utf-8")))
                    break
                time.sleep(0.01)
        return found

    def prompts(self, role):
        return [p for r in self.records(role) for p in r["prompts"]]

    def assertGone(self, *pids):
        end = time.monotonic() + PATIENCE
        while left := [pid for pid in pids if runs(pid)]:
            self.assertLess(time.monotonic(), end, f"still running: {left}")
            time.sleep(0.02)

    def assertRaisesCode(self, code, work, *args):
        with self.assertRaises(PhoneError) as caught:
            work(*args)
        self.assertEqual(caught.exception.code, code)
        return caught.exception.detail


class Talking:
    """What has to be the same with both."""

    NAME = ""

    def setUp(self):
        self.INSTALLED = (self.NAME.lower(),)
        super().setUp()

    def test_does_it_and_answers(self):
        chat, go = self.held()
        with self.assertLogs(level="DEBUG") as log:
            chat.send("turn on dark mode")
            self.assertEqual((self.events, chat.state()["now"]["state"]), ([], "thinking"))  # it waits neither for the program nor for the window
            go.set()
            last = self.last()
        self.assertEqual(last, {"event": "chat", "state": "done", "ai": self.NAME, "text": DARK, **NOTHING})
        seen = [(e["state"], e["step"], e["what"], e["text"].strip()) for _, e in self.events]
        self.assertEqual(seen[0], ("thinking", "", "", ""))
        look, act = ("working", "look", "", "I look at the screen."), ("working", "open", "Settings", "I look at the screen.")  # the first of six steps
        self.assertLess(seen.index(look), seen.index(act))
        self.assertEqual(self.states().count("done"), 1)
        self.assertEqual({e["ai"] for _, e in self.events}, {self.NAME})
        self.assertEqual([c["name"] for c in self.records("server")[0]["calls"]], ["look", "act"])
        self.assertEqual(chat.state(), {"ai": [self.NAME], "chosen": self.NAME, "now": None,
                                        "messages": [{"who": "you", "text": "turn on dark mode"}, {"who": "ai", "text": DARK}]})
        # Only that there was a prompt may be written down
        self.assertIn(f"INFO:chat:a prompt for {self.NAME}", log.output)
        self.assertRegex("\n".join(log.output), rf"INFO:chat:{self.NAME}: done after \d+\.\d s")
        for text in ("dark mode", "Dark mode", "Display", "Settings"):
            self.assertNotIn(text, "\n".join(log.output))
            for file in (f for name in ("mine", "home", "claude", "codex") for f in (self.here / name).rglob("*") if f.is_file()):
                self.assertNotIn(text.encode(), file.read_bytes(), file)

    def test_the_program_gets_our_tools_and_nothing_else(self):
        self.ask("hello")
        program, server = self.records(self.NAME.lower())[0], self.records("server")[0]
        self.assertEqual(program["system"], module.RULES.read_text("utf-8"))
        self.assertEqual(server["arguments"], ["it's one"])
        for record in (program, server):
            self.assertEqual(Path(record["folder"]), self.here / "mine" / "chat")
        self.assertEqual(list((self.here / "mine" / "chat").iterdir()), [])
        self.assertEqual({k: server["env"].get(k) for k in ("PYTHONPATH", "MIRRORHAND_HOME", "MIRRORHAND_CONTROL")},
                         {"PYTHONPATH": str(ROOT), "MIRRORHAND_HOME": str(self.here / "mine"), "MIRRORHAND_CONTROL": "18765"})
        self.only_our_tools(program)

    def test_one_at_a_time_and_stop_ends_everything(self):
        self.begin("wait", "wait")
        now = self.chat.state()["now"]
        self.assertEqual((now["state"], now["step"], now["text"].strip()), ("working", "wait", "I wait."))
        self.assertRaisesCode("BUSY", self.chat.send, "another one")
        self.assertEqual([m["text"] for m in self.chat.state()["messages"]], ["wait"])
        pids = [r["pid"] for role in (self.NAME.lower(), "server") for r in self.records(role)]
        self.assertEqual([runs(pid) for pid in pids], [True, True])
        self.chat.stop()
        self.assertEqual(self.last(), {"event": "chat", "state": "stopped", "ai": self.NAME, "text": "I wait.", **NOTHING})
        self.assertGone(*pids)
        self.chat.stop()  # nothing runs any more
        self.assertEqual(self.states().count("stopped"), 1)
        # It goes on with a new program that knows what was said
        self.assertEqual(self.ask("hello")["state"], "done")
        self.assertEqual(self.prompts(self.NAME.lower())[1],
                         'The conversation so far: [{"person": "wait"}, {"you": "I wait."}]\n\nNow the person writes:\nhello')

    def test_what_can_go_wrong(self):
        for prompt, code, detail, text in (
            ("limit", "AI_FAILED", "You've hit your limit · resets 3pm", ""),
            ("signed out", "AI_SIGNED_OUT", "sign in there", ""),
            ("crash", "AI_FAILED", "and this is why 3", "I beg"),
            ("quiet crash", "AI_FAILED", "", ""),
            ("other shape", "AI_FAILED", f"MirrorHand did not understand {self.NAME}", ""),
        ):
            with self.subTest(prompt=prompt):
                self.chat.new()
                last = self.ask(prompt)
                self.assertEqual((last["state"], last["code"], last["text"], last["step"], last["what"]), ("failed", code, text, "", ""))
                self.assertIn(detail, last["detail"])
                self.assertGone(self.records(self.NAME.lower())[-1]["pid"])
                self.assertIsNone(self.chat.state()["now"])
        self.assertEqual(self.ask("hello")["state"], "done")  # the next prompt has its chance
        self.assertNotIn("code", self.events[-1][1])

    def test_a_server_that_does_not_start(self):
        chat = self.open("broken")
        last = self.ask("hello", chat=chat)
        self.assertEqual((last["state"], last["code"]), ("failed", "AI_FAILED"))
        self.assertRegex(last["detail"], "no connection to MirrorHand: failed|failed to initialize: mirrorhand")

    def test_lines_that_nobody_knows_yet(self):
        self.assertEqual(self.ask("strange")["text"], "All the same.")
        last = self.ask("nothing")
        self.assertEqual((last["state"], last["text"]), ("done", ""))
        self.assertEqual([m["who"] for m in self.chat.state()["messages"]], ["you", "ai", "you"])

    def test_what_is_typed_is_not_shown(self):
        self.assertEqual(self.ask("sign in")["text"], "I have typed it.")
        self.assertIn(("type", "9"), [(e["step"], e["what"]) for _, e in self.events])
        self.assertNotIn("secret", str(self.events))  # the other call has a step that does not exist: nothing to show, and no reason to fail

    def test_no_sign_of_life(self):
        with mock.patch.object(module, "SILENCE", 1.5):
            last = self.ask("think")
        self.assertEqual((last["state"], last["code"], last["detail"]), ("failed", "AI_TIMEOUT", "no sign of life for 1.5 s"))


class WithClaude(Talking, Case):
    NAME = "Claude"

    def only_our_tools(self, program):
        given = program["options"]
        self.assertEqual((given["tools"], given["setting_sources"]), ("", ""))
        self.assertEqual(given["allowedTools"], "mcp__mirrorhand__look,mcp__mirrorhand__act,mcp__mirrorhand__zoom")
        self.assertEqual(list(program["servers"]), ["mirrorhand"])
        self.assertEqual(program["env"]["ENABLE_TOOL_SEARCH"], "false")
        self.assertEqual(program["env"]["MCP_TIMEOUT"], "120000")
        self.assertEqual(program["env"]["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")

    def test_stays_open_between_two_prompts(self):
        self.ask("turn on dark mode")
        self.assertEqual(self.ask("zoom")["text"], "An icon.")
        self.assertEqual(self.prompts("claude"), ["turn on dark mode", "zoom"])  # it still knows what was before
        self.assertEqual((len(self.records("claude")), len(self.records("server"))), (1, 1))
        self.settings({"claude": {"model": "sonnet"}})  # now the open one no longer fits
        self.ask("hello")
        first, second = self.records("claude")
        self.assertEqual((first["options"]["model"], second["options"]["model"]), (None, "sonnet"))
        self.assertGone(first["pid"])
        self.assertIn('{"you": "An icon."}]\n\nNow the person writes:\nhello', second["prompts"][0])

    def test_is_ready_before_the_prompt_is_written(self):
        self.chat.prepare()
        end = time.monotonic() + PATIENCE
        while not self.records("server"):
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)
        self.assertEqual((self.events, self.chat.state()["now"]), ([], None))
        self.chat.prepare()  # once is enough
        self.ask("hello")
        self.chat.prepare()
        self.begin("wait", "wait")
        self.chat.prepare()  # must not disturb it
        self.assertEqual(self.prompts("claude"), ["hello", "wait"])
        self.assertEqual(len(self.records("server")), 1)

    def test_a_pause_ends_it(self):
        with mock.patch.object(module, "IDLE", 0.5):
            self.ask("hello")
            self.assertEqual(self.ask("slowly")["text"], "one two")  # longer than the pause, but at work
            self.assertGone(*(r["pid"] for role in ("claude", "server") for r in self.records(role)))
            self.ask("still there?")
        self.assertIn('{"person": "slowly"}, {"you": "one two"}]\n\nNow the person writes:\nstill there?', self.prompts("claude")[-1])
        self.assertEqual(len(self.chat.state()["messages"]), 6)

    def test_an_open_program_that_has_ended_by_itself(self):
        self.ask("hello")
        os.kill(self.records("claude")[0]["pid"], signal.SIGTERM)
        self.chat._program.process.wait(PATIENCE)
        self.assertEqual(self.ask("zoom")["text"], "An icon.")

    def test_shows_the_text_while_it_is_written(self):
        self.ask("slowly")
        texts = [e["text"].strip() for _, e in self.events]
        self.assertEqual(list(dict.fromkeys(texts)), ["", "one", "one two"])
        self.ask("chatter")
        self.assertEqual(self.events[-1][1]["text"], " ".join(f"word{i}" for i in range(400)))
        times = [t for t, _ in self.events]
        self.assertGreater(min(b - a for a, b in zip(times, times[1:], strict=False)), 0.17)  # at most five per second

    def test_nothing_in_a_prompt_is_a_command_for_the_program(self):
        for prompt, sent in (("/clear", " /clear"), ("mail @C:\\secret.txt to @anna", "mail @ C:\\secret.txt to @ anna"), ("@\"C:\\a b\"", "@ \"C:\\a b\""),
                             ("anna@example.com, 1/2, a\nb", "anna@example.com, 1/2, a\nb")):
            self.assertEqual(self.ask(prompt)["state"], "done")
            self.assertEqual(self.prompts("claude")[-1], sent)

    def test_the_model_is_the_one_of_the_person(self):
        own = self.here / "claude" / "settings.json"
        for text, chat, model, effort in (
            ('{"model": "opus", "effortLevel": "low", "hooks": {}}', None, "opus", "low"),
            ('{"model": "opus", "effortLevel": "low"}', {"claude": {"model": "haiku"}}, "haiku", "low"),
            ('{"model": "opus"}', {"claude": {"effort": "high"}}, "opus", "high"),
            ('{"model": ', {"claude": "haiku"}, None, None),
            ("[]", "haiku", None, None),
        ):
            with self.subTest(own=text, chat=chat):
                own.write_text(text, "utf-8")
                self.settings(chat)
                command = module.Claude.options("claude.exe", ["server"])
                given = dict(zip(command, command[1:], strict=False))
                self.assertEqual((given.get("--model"), given.get("--effort")), (model, effort))
        self.assertEqual(self.ask("hello")["state"], "done")


class WithCodex(Talking, Case):
    NAME = "Codex"

    def only_our_tools(self, program):
        s = program["settings"]
        self.assertEqual((s["sandbox_mode"], s["approval_policy"], s["web_search"]), ("read-only", "never", "disabled"))
        self.assertEqual(list(s["mcp_servers"]), ["mirrorhand"])
        self.assertEqual(s["mcp_servers"]["mirrorhand"]["enabled_tools"], ["look", "act", "zoom"])
        self.assertIs(s["mcp_servers"]["mirrorhand"]["required"], True)
        off = {name for name, on in s["features"].items() if on is False}
        self.assertLessEqual({"shell_tool", "unified_exec", "apps", "plugins", "hooks", "computer_use", "view_image"}, off)
        self.assertNotIn("code_mode_host", off)  # without it newer models cannot call a tool
        self.assertEqual((s["project_doc_max_bytes"], s["analytics"]), (0, {"enabled": False}))

    def test_a_new_program_knows_the_conversation(self):
        self.ask("turn on dark mode")
        self.assertEqual(self.ask("zoom")["text"], "An icon.")
        self.assertEqual(self.prompts("codex")[0], "turn on dark mode")
        said = f'[{{"person": "turn on dark mode"}}, {{"you": "{DARK}"}}]'
        self.assertEqual(self.prompts("codex")[1], f"The conversation so far: {said}\n\nNow the person writes:\nzoom")
        self.chat.prepare()  # it reads the prompt first, so there is nothing to prepare
        self.assertEqual(len(self.records("codex")), 2)

    def test_the_model_is_the_one_of_the_person(self):
        own = self.here / "codex" / "config.toml"
        for text, wishes, model, effort in (
            ('model = "gpt-6"\nmodel_reasoning_effort = "low"\nnotify = ["x"]\n[mcp_servers.other]\ncommand = "x"', None, "gpt-6", "low"),
            ('model = "gpt-6"\nmodel_reasoning_effort = "low"', {"model": "gpt-7", "effort": "high"}, "gpt-7", "high"),
            ('model = "llama"\nmodel_provider = "ollama"', {}, None, None),
            ("model = ", {}, None, None),
        ):
            with self.subTest(own=text, wishes=wishes):
                own.write_text(text, "utf-8")
                self.settings({"codex": wishes})
                command = module.Codex.options("codex.exe", ["server"])
                given = dict(value.split("=", 1) for option, value in zip(command, command[1:], strict=False) if option == "-c")
                self.assertEqual((given.get("model"), given.get("model_reasoning_effort")), (model, effort))
                self.assertFalse([key for key in given if key.startswith("mcp_servers.other") or key == "notify"])

    def test_starts_the_program_behind_the_script_of_npm(self):
        script, real = self.here / "bin" / "codex.cmd", self.here / "bin/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x/bin/codex.exe"
        self.assertEqual(module._direct(str(script)), str(script))
        old = self.here / "bin/node_modules/@openai/.codex-4WgB/codex.exe"  # left by an update
        for exe in (old, real):
            exe.parent.mkdir(parents=True)
            exe.touch()
        self.assertEqual(module._direct(str(script)), str(real))
        self.assertEqual(module._direct(str(self.here / "bin" / "codex.exe")), str(self.here / "bin" / "codex.exe"))


class Everything(Case):
    def test_from_one_to_the_other(self):
        self.assertEqual(self.chat.state(), {"ai": ["Claude", "Codex"], "chosen": "Claude", "messages": [], "now": None})
        self.ask("one")
        claude = self.records("claude")[0]["pid"]
        self.assertEqual(self.ask("two", "CODEX")["ai"], "Codex")
        self.assertGone(claude)  # only one of them is open
        self.assertEqual(self.chat.state()["chosen"], "Codex")
        self.assertEqual(self.ask("three")["ai"], "Codex")  # the last one again
        self.assertEqual(self.ask("four", "Claude")["ai"], "Claude")
        said = json.loads(self.prompts("claude")[-1].splitlines()[0].removeprefix("The conversation so far: "))
        self.assertEqual([list(m) for m in said], [["person"], ["you"]] * 3)
        self.assertEqual([m["person"] for m in said if "person" in m], ["one", "two", "three"])

    def test_which_one_without_a_choice(self):
        self.settings({"ai": "Codex"})
        self.assertEqual(self.chat.state()["chosen"], "Codex")
        self.settings({"ai": "somebody"})
        self.assertEqual(self.chat.state()["chosen"], "Claude")
        self.install("codex")
        self.assertEqual((self.chat.state()["ai"], self.chat.state()["chosen"]), (["Codex"], "Codex"))
        self.install()
        self.assertEqual((self.chat.state()["ai"], self.chat.state()["chosen"]), ([], ""))

    def test_prompts_that_do_not_start(self):
        self.install("codex")
        self.assertEqual(self.assertRaisesCode("AI_NOT_INSTALLED", self.chat.send, "hello", "Claude"), "Claude")
        self.assertRaisesCode("AI_NOT_INSTALLED", self.chat.send, "hello", "cmd")
        self.assertRaisesCode("AI_NOT_INSTALLED", self.chat.send, "hello", 7)
        self.assertRaisesCode("BAD_REQUEST", self.chat.send, " \n")
        self.install()
        self.assertEqual(self.assertRaisesCode("AI_NOT_INSTALLED", self.chat.send, "hello"), "Claude or Codex")
        self.chat.prepare()
        self.assertEqual((self.events, self.chat.state()["messages"]), ([], []))

    def test_a_program_that_cannot_be_started(self):
        self.install()
        (self.here / "bin" / "claude.exe").write_bytes(b"not a program")
        self.chat.prepare()
        last = self.ask("hello")
        self.assertEqual((last["state"], last["code"]), ("failed", "AI_FAILED"))
        self.assertIn("claude.exe does not start: ", last["detail"])
        self.install("claude")
        with mock.patch.object(module._k, "AssignProcessToJobObject", return_value=0):  # then nobody could end what it starts
            last = self.ask("hello")
        self.assertEqual((last["state"], last["code"], self.records("claude")), ("failed", "AI_FAILED", []))
        with mock.patch.object(module.ask, "find", return_value=""), mock.patch.object(module.ask, "available", return_value=("claude",)):
            self.assertEqual(self.ask("hello")["code"], "AI_NOT_INSTALLED")  # removed a moment ago

    def test_only_the_last_twenty_are_kept(self):
        with mock.patch.object(module, "KEPT", 4):
            chat = self.open()
            for text in ("1", "2", "3"):
                self.ask(text, chat=chat)
        self.assertEqual([m["text"] for m in chat.state()["messages"]], ["2", "You said: 2", "3", "You said: 3"])
        self.assertEqual(module.KEPT, 20)

    def test_half_an_emoji(self):
        self.assertEqual(self.ask("nice \ud83d")["text"], "You said: nice ?")

    def test_new_forgets_the_conversation(self):
        self.ask("hello")
        pid = self.records("claude")[0]["pid"]
        self.chat.new()
        self.assertGone(pid)
        self.assertEqual(self.chat.state()["messages"], [])
        self.begin("wait", "wait")
        self.assertEqual(self.prompts("claude")[-1], "wait")
        self.chat.new()  # in the middle of it
        self.assertEqual(self.last()["state"], "stopped")
        self.assertEqual((self.chat.state()["messages"], self.chat.state()["now"]), ([], None))
        self.assertEqual(self.ask("again")["text"], "You said: again")

    def test_stop_while_the_program_starts(self):
        class Late(module.Claude):
            def __init__(me, *args):
                super().__init__(*args)
                threading.Thread(target=self.chat.stop).start()
                while not self.chat._turn.stopped:
                    time.sleep(0.01)
                me.started.append(me)
            started = []

        with mock.patch.dict(module.PROGRAMS, claude=Late):
            self.assertEqual(self.ask("hello")["state"], "stopped")
        self.assertGone(Late.started[0].process.pid)
        self.events.clear()
        self.chat.send("hello")
        self.chat.stop()  # even earlier
        self.assertEqual(self.last()["state"], "stopped")
        self.assertEqual(self.ask("hello")["state"], "done")

    def test_a_window_that_does_strange_things(self):
        def hear(event):
            self.hear(event)
            if event["step"] == "wait":
                chat.stop()  # from inside of an event
            raise RuntimeError(f"no window for {event['text']}")

        chat = self.open(hear=hear)
        with self.assertLogs("chat", "WARNING") as log:
            self.assertEqual(self.ask("wait", chat=chat)["state"], "stopped")
        self.assertIn("RuntimeError", log.output[0])
        self.assertNotIn("I wait", "".join(log.output))
        self.assertEqual(self.ask("hello", chat=chat)["state"], "done")

    def test_two_people_at_once(self):
        """Many threads want the same moment: exactly one of them gets it."""
        got, ready, (chat, go) = [], threading.Barrier(8), self.held()

        def send(n):
            ready.wait()
            try:
                chat.send(f"prompt {n}")
                got.append(n)
            except PhoneError as e:
                got.append(e.code)

        threads = [threading.Thread(target=send, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        go.set()
        self.assertEqual(got.count("BUSY"), 7)
        winner = next(n for n in got if n != "BUSY")
        self.assertEqual(self.last()["text"], f"You said: prompt {winner}")

    def test_nothing_survives_mirrorhand(self):
        """Even if it is killed: Windows then ends the program and its server."""
        code = ("import json, sys, time\nsys.path.insert(0, sys.argv[1])\nfrom mirrorhand.chat import Chat\n"
                "chat = Chat(lambda e: print(e['step'], flush=True), server=json.loads(sys.argv[2]))\nchat.send('wait')\ntime.sleep(600)")
        window = subprocess.Popen([sys.executable, "-c", code, str(ROOT), json.dumps([*PYTHON, str(DOUBLE), "server"])], stdout=subprocess.PIPE, text=True)
        self.addCleanup(window.stdout.close)
        self.addCleanup(window.kill)
        while window.stdout.readline().strip() != "wait":
            self.assertIsNone(window.poll())
        pids = [r["pid"] for role in ("claude", "server") for r in self.records(role)]
        self.assertEqual([runs(pid) for pid in pids], [True, True])
        window.kill()
        self.assertGone(*pids)


class TheWholeWay(Case):
    """Everything is real except the AI and the iPhone: the chat, its own MCP server, the control port, the hands, the reading of the screen."""

    def setUp(self):
        super().setUp()
        self.stand = Stand()
        self.addCleanup(self.stand.close)
        asyncio.run_coroutine_threadsafe(self.stand.control.watch_over(), self.stand.loop)  # as in the service
        self.chat = Chat(self.hear)
        self.addCleanup(self.chat.new)

    def wait(self, condition):
        end = time.monotonic() + PATIENCE
        while not condition():
            self.assertLess(time.monotonic(), end, self.stand.iphone.log)
            time.sleep(0.02)

    def test_from_the_prompt_to_the_finger(self):
        for n, name in enumerate(("claude", "codex"), 1):
            with self.subTest(name):
                self.begin("open wi-fi", "open", name)
                self.assertEqual(self.last()["text"], "Here it is.")
                program = self.records(name)[0]
                self.assertEqual(program["tools"], list(module.TOOLS))
                self.assertIn("Guest network", str(program["answers"]))
                self.assertEqual(self.stand.iphone.log.count(("tap", "Wi-Fi")), n)

    def test_stop_ends_the_typing(self):
        """The control port carries out what it has accepted. It has to notice that nobody waits for the rest of the text any more."""
        hands, iphone = self.stand.control.hands, self.stand.iphone

        async def slowly(kind, data, send=hands._send):
            await asyncio.sleep(0.05)
            await send(kind, data)

        self.begin("write a story", "open")
        self.wait(lambda: iphone.focus)
        hands._send = slowly  # about as fast as a real iPhone takes it
        self.wait(lambda: len(iphone.notes) > 20)
        self.chat.stop()
        self.wait(lambda: not self.stand.control.lock.locked())
        self.assertLess(len(iphone.notes), 8000)
        self.wait(lambda: not iphone.down)


if __name__ == "__main__":
    unittest.main()
