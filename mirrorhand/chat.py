# SPDX-License-Identifier: FSL-1.1-MIT
"""The chat in the little window: the person writes, their own Claude Code or Codex does it on the iPhone and answers.

    chat = Chat(print)
    chat.send("turn on dark mode")

The program runs with the login of the person. It gets the three tools of MirrorHand and nothing else of this PC. The conversation
is only in memory: nothing of it goes into a log or a file, neither here nor in the folders of the programs. See docs/adr/0028.
"""

import contextlib
import ctypes
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tomllib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from mirrorhand import ask, steps, store
from mirrorhand.model import PhoneError

NAMES = {"claude": "Claude", "codex": "Codex"}
RULES = Path(__file__).with_name("chat.md")
TOOLS = "look", "act", "zoom"
KEPT = 20  # messages
EVERY = 0.2  # s between two events
IDLE = 300.0  # s; a program that waits for the next prompt costs memory
SILENCE = 300.0  # s without a line from the program; one call with a question to the person may take 100
STARTING = 120  # s for the MCP server; on a PC under full load it has needed 40

log = logging.getLogger("chat")
_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.CreateJobObjectW.argtypes, _k.CreateJobObjectW.restype = (ctypes.c_void_p, ctypes.c_wchar_p), ctypes.c_void_p
_k.SetInformationJobObject.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong
_k.AssignProcessToJobObject.argtypes = ctypes.c_void_p, ctypes.c_void_p
_k.CloseHandle.argtypes = (ctypes.c_void_p,)
SUSPENDED = 0x4
NOTHING = {"step": "", "what": ""}


# ---------- The programs ----------

class Program:
    """A program of the person with everything it starts itself. Windows ends all of it together, even if MirrorHand crashes."""

    stays = False  # open after an answer
    more = {}  # environment

    def __init__(self, command, folder):
        self.command, self.path, self.knows = command, command[0], False  # what has been said before
        self.lines, self.notes = queue.SimpleQueue(), deque(maxlen=20)
        # Suspended until it is in its job: nothing it starts can escape
        self.process = subprocess.Popen(command, cwd=folder, env=ask.environment() | self.more, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW | SUSPENDED)
        self._job = [_job(self.process)]
        self._noting = threading.Thread(target=self._note, daemon=True)
        self._noting.start()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        with contextlib.suppress(OSError), self.process.stdin, self.process.stdout as lines:
            for line in lines:
                self.lines.put(line)
        self.process.wait()
        self.lines.put(None)

    def _note(self):
        with self.process.stderr as notes:
            self.notes.extend(notes)

    def runs(self):
        return bool(self._job) and self.process.poll() is None

    def write(self, data):
        with contextlib.suppress(OSError, ValueError):  # it has ended already; reading tells why
            self.process.stdin.write(data)
            self.process.stdin.flush()

    def end(self):
        """At once. Any thread may call it, and more than once."""
        with contextlib.suppress(IndexError):
            _k.CloseHandle(self._job.pop())  # with the last handle of a job, Windows ends all programs in it

    def last_words(self):
        self.end()  # what it has started may still be there and hold the pipe
        self._noting.join(5)
        return b"".join(self.notes).decode("utf-8", "replace").strip() or f"it ended without an answer, exit code {self.process.poll()}"


def _job(process):
    limits = (ctypes.c_uint32 * 36)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    limits[4] = 0x2000  # KILL_ON_JOB_CLOSE
    job, handle = _k.CreateJobObjectW(None, None), int(process._handle)
    if not (_k.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits)) and _k.AssignProcessToJobObject(job, handle)):
        error = ctypes.WinError(ctypes.get_last_error())
        with process:  # closes its pipes, too
            process.kill()
        raise error
    ctypes.windll.ntdll.NtResumeProcess(ctypes.c_void_p(handle))
    return job


class Claude(Program):
    """Stays open between two prompts: that saves its start and that of the MCP server, and it still knows what it has seen."""

    stays = True
    # Otherwise it asks the model without our tools: when it keeps them for a search, or when our server needs more than 30 s
    more = {"ENABLE_TOOL_SEARCH": "false", "MCP_TIMEOUT": f"{STARTING}000"}
    fresh = True  # the next word begins a new text

    @staticmethod
    def options(path, server):
        store.save("chat-tools.json", {"mcpServers": {"mirrorhand": {"type": "stdio", "command": server[0], "args": server[1:], "env": _environment()}}})
        own = _own(Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json", json.loads)
        tools = ",".join(f"mcp__mirrorhand__{t}" for t in TOOLS)
        model, effort = _wish("claude", "model") or own.get("model"), _wish("claude", "effort") or own.get("effortLevel")
        return [path, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--no-session-persistence", "--system-prompt-file", str(RULES), "--setting-sources", "", "--tools", "", "--disable-slash-commands",
                "--strict-mcp-config", "--mcp-config", str(store.home() / "chat-tools.json"), "--allowedTools", tools,
                *(["--model", str(model)] if model else []), *(["--effort", str(effort)] if effort else [])]

    def prompt(self, text):
        # It would run «/clear» itself, and read the file named after an @ and send it along
        text = re.sub(r"(?<!\S)@", "@ ", " " + text if text.startswith("/") else text)
        self.write(json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}).encode() + b"\n")

    def read(self, event, now):
        """Takes in one event and brings «now» up to date. True once the answer is there."""
        kind, inner = event.get("type"), event.get("event") or {}
        if kind == "system" and event.get("subtype") == "init":
            state = {s["name"]: s["status"] for s in event["mcp_servers"]}.get("mirrorhand", "missing")
            if state != "connected":  # it would answer all the same, without the iPhone
                raise PhoneError("AI_FAILED", f"Claude Code has no connection to MirrorHand: {state}")
        elif kind == "stream_event" and inner["type"] == "content_block_start":
            self.fresh = True
        elif kind == "stream_event" and inner["type"] == "content_block_delta" and inner["delta"]["type"] == "text_delta":
            now["text"], self.fresh = ("" if self.fresh else now["text"]) + inner["delta"]["text"], False
        elif kind == "assistant":
            for block in event["message"]["content"]:
                if block["type"] == "tool_use":
                    now.update(state="working", **_doing(block["name"].rsplit("__", 1)[-1], block["input"]))
        elif kind == "user":
            now.update(state="thinking", **NOTHING)
        elif kind == "result" and event.get("is_error"):
            raise ask.failure(self.path, str(event.get("result") or event.get("subtype")))
        elif kind == "result":
            now["text"] = event.get("result") or now["text"]
        return kind == "result"


class Codex(Program):
    """Runs once for each prompt."""

    @staticmethod
    def options(path, server):
        own = _own(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml", tomllib.loads)
        if own.get("model_provider", "openai") != "openai":
            own = {}  # a model that only this provider has; the rest of the file does not count here
        off = [f for f in ask.CODEX_OFF if f != "code_mode_host"]  # newer models call tools from scripts; this runs them, without files or network
        mine = {
            "command": _quoted(server[0]), "args": _list(server[1:]), **{f"env.{key}": _quoted(value) for key, value in _environment().items()},
            "enabled_tools": _list(TOOLS), "default_tools_approval_mode": "approve",  # MirrorHand asks the person itself
            "startup_timeout_sec": STARTING, "tool_timeout_sec": round(SILENCE),
            "required": "true",  # otherwise it asks the model before our tools are there
            "omit_tools_from": _list(["deferred"]),  # otherwise the model has to search for them first
        }
        values = {
            **{key: own[key] for key in ("model", "model_reasoning_effort", "service_tier", "cli_auth_credentials_store") if key in own},
            **{key: wish for key, name in (("model", "model"), ("model_reasoning_effort", "effort")) if (wish := _wish("codex", name))},
            **{f"mcp_servers.mirrorhand.{key}": value for key, value in mine.items()},
            "sandbox_mode": "read-only", "approval_policy": "never", "web_search": "disabled", "analytics.enabled": "false",
            "features.multi_agent_v2.enabled": "false", "agents.enabled": "false", **{f"features.{f}": "false" for f in off},
            "model_instructions_file": RULES, "project_doc_max_bytes": 0, "skills.include_instructions": "false",
            **{f"include_{part}_instructions": "false" for part in ("permissions", "apps", "collaboration_mode")},
        }
        return [_direct(path), "exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
                *(a for key, value in values.items() for a in ("-c", f"{key}={value}")), "-"]

    def prompt(self, text):
        self.write(text.encode())
        with contextlib.suppress(OSError):
            self.process.stdin.close()

    def read(self, event, now):
        """Takes in one event and brings «now» up to date. True once the answer is there."""
        kind, item = event.get("type"), event.get("item") or {}
        if kind == "item.started" and item["type"] == "mcp_tool_call":
            now.update(state="working", **_doing(item["tool"], item["arguments"]))
        elif kind == "item.completed" and item["type"] == "mcp_tool_call":
            now.update(state="thinking", **NOTHING)
        elif kind == "item.completed" and item["type"] == "agent_message":
            now["text"] = item["text"]
        elif kind == "turn.failed":
            raise ask.failure(self.path, str(event["error"]["message"]))
        return kind == "turn.completed"


PROGRAMS = {"claude": Claude, "codex": Codex}


def _environment():
    """For the MCP server, which starts in the folder of the chat: where Python finds MirrorHand, and what is set for this one."""
    kept = {k: v for k, v in os.environ.items() if k.startswith("MIRRORHAND_")}
    return dict(kept, PYTHONPATH=str(Path(__file__).resolve().parents[1]), MIRRORHAND_HOME=str(store.home()))


def _own(path, read):
    """What the person has set in their program. A file that is missing or damaged counts as empty."""
    try:
        found = read(path.read_text("utf-8"))
    except (OSError, ValueError):
        found = {}
    return found if isinstance(found, dict) else {}


def _wish(*keys):
    """What the person has set for the chat in MirrorHand, or None. Something of another shape counts as not set."""
    found = store.load("settings.json")
    for key in ("chat", *keys):
        found = found.get(key) if isinstance(found, dict) else None
    return found


def _direct(path):
    """npm puts a script in front of codex.exe, which starts Node first."""
    return next((str(p) for p in Path(path).parent.glob("node_modules/@openai/codex/**/codex.exe") if path.endswith(".cmd")), path)


def _quoted(text):
    """A text for Codex, which would take 8765 for a number. Double quotes only if need be: they would not survive a start through cmd.exe."""
    return f"'{text}'" if "'" not in text else json.dumps(text, ensure_ascii=False)


def _list(texts):
    return "[" + ",".join(map(_quoted, texts)) + "]"


def _doing(tool, arguments):
    """The first step of a call, in the words of the control port: a window shows both in the same way."""
    if tool != "act":
        return {"step": "look", "what": ""}
    with contextlib.suppress(PhoneError, LookupError):  # the server will tell the AI what is wrong with it
        first = steps.parse(str(arguments["steps"]))[0]
        return {"step": first.name, "what": steps.about(first)}
    return NOTHING


def _event(line):
    with contextlib.suppress(ValueError):  # a note for people
        event = json.loads(line)
        if isinstance(event, dict):
            return event
    return {}


# ---------- The conversation ----------

@dataclass
class Turn:
    """One prompt and what has become of it so far."""

    name: str
    messages: deque  # of its conversation, itself included
    now: dict
    told: dict = field(default_factory=dict)  # the last event
    program: Program | None = None
    stopped: bool = False
    thread: threading.Thread | None = None


class Chat:
    """One conversation, one prompt at a time. Any thread may call the methods.

    on_event gets {"event": "chat", "state": "thinking", "working", "done", "failed" or "stopped", "ai": "Claude", "text": the answer so far,
    "step": "tap", "what": "Wi-Fi"}, with "code" and "detail" if it has failed: at most five per second, one after the other. step and what are
    those of the control port, for the first step of a call. Of a text that is typed, what has only the length.
    settings.json may have {"chat": {"ai": "codex", "claude": {"model": "sonnet", "effort": "low"}, "codex": {…}}}. The rest is as set in the program.
    """

    def __init__(self, on_event, folder=None, server=None):
        """folder: empty, so that the programs find no CLAUDE.md or AGENTS.md. server: the command of the MCP server with the tools for the iPhone."""
        self._on_event, self._folder = on_event, Path(folder or store.home() / "chat")
        self._server = [str(part) for part in server or (sys.executable, "-m", "mirrorhand.mcp")]
        self._starting, self._lock = threading.Lock(), threading.Lock()  # the first for the start of a program, the second for what follows
        self._turn = self._last = self._program = self._timer = None
        self._messages, self._chosen = deque(maxlen=KEPT), ""
        self._due = 0.0  # when the next event may go out

    def state(self):
        """{"ai": programs that are installed, "chosen": the one for the next prompt, "messages": the last 20 as {"who": "you" or "ai", "text"},
        "now": the last event of a prompt that is running, otherwise None}"""
        ai, chosen = [NAMES[name] for name in ask.available()], NAMES.get(self._choose(""), "")
        with self._lock:
            return {"ai": ai, "chosen": chosen, "messages": [dict(m) for m in self._messages], "now": dict(self._turn.now) if self._turn else None}

    def prepare(self, ai=""):
        """The person has opened the chat: gets the program ready while they are still writing."""
        name = self._choose(ai)
        if name and PROGRAMS[name].stays:  # the other one reads the prompt before it does anything else
            threading.Thread(target=self._warm, args=(name,), daemon=True).start()

    def send(self, text, ai=""):
        """Passes on what the person has written and returns at once. ai: «Claude» or «Codex»; without it, the last one."""
        text = str(text).encode("utf-8", "replace").decode().strip()  # half an emoji becomes a «?»
        if not text:
            raise PhoneError("BAD_REQUEST", "the prompt is empty")
        name = self._choose(ai)
        if not name:
            raise PhoneError("AI_NOT_INSTALLED", str(ai or " or ".join(NAMES.values())))
        with self._lock:
            if self._turn:
                raise PhoneError("BUSY", "one prompt at a time")
            self._messages.append({"who": "you", "text": text})
            turn = Turn(name, self._messages, {"event": "chat", "state": "thinking", "ai": NAMES[name], "text": "", **NOTHING})
            turn.thread = threading.Thread(target=self._work, args=(turn, self._last), name="chat", daemon=True)
            self._turn, self._last, self._chosen = turn, turn.thread, name
            turn.thread.start()
        log.info("a prompt for %s", NAMES[name])

    def stop(self):
        """Ends the running prompt with everything the program has started. After that the next prompt may come."""
        with self._lock:
            turn, program = self._turn, self._program
            if not turn:
                return
            turn.stopped = True
        if program:
            program.end()
        if turn.thread is not threading.current_thread():
            turn.thread.join(5)

    def new(self):
        """Forgets the conversation and ends what is running. For the end of MirrorHand, too."""
        self.stop()
        with self._starting, self._lock:
            program, self._program = self._program, None
            self._messages = deque(maxlen=KEPT)
        if program:
            program.end()

    def _choose(self, ai):
        """The program for the next prompt, or an empty text."""
        there = ask.available()
        if ai:
            return next((name for name in there if name == str(ai).lower()), "")
        return next((name for name in (self._chosen, str(_wish("ai")).lower(), *there) if name in there), "")

    # ---------- One prompt, in a thread of its own ----------

    def _work(self, turn, before):
        if before:
            before.join()  # its last event comes first
        now, began = turn.now, time.monotonic()
        try:
            self._tell(turn)
            self._answer(turn)
            now.update(state="done", **NOTHING)
            self._leave_open(turn.program)
        except Exception as e:  # also a line of another shape: the programs change often, and the window must not wait for good
            self._end(turn.program)
            e = e if isinstance(e, PhoneError) else PhoneError("AI_FAILED", f"MirrorHand did not understand {now['ai']}: {type(e).__name__}")
            now.update(NOTHING, **({"state": "stopped"} if turn.stopped else {"state": "failed", "code": e.code, "detail": e.detail}))
        now["text"] = now["text"].strip()
        with self._lock:
            if now["text"]:
                turn.messages.append({"who": "ai", "text": now["text"]})
            self._turn = None
        log.info("%s: %s after %.1f s", now["ai"], now.get("code", now["state"]), time.monotonic() - began)
        self._tell(turn)

    def _answer(self, turn):
        program = turn.program = self._ready(turn.name, turn)
        with self._lock:
            *earlier, prompt = turn.messages
        text = prompt["text"]
        if earlier and not program.knows:  # it has just started. As JSON, so that no quoted text can pretend to be a message
            said = json.dumps([{"person" if m["who"] == "you" else "you": m["text"]} for m in earlier], ensure_ascii=False)
            text = f"The conversation so far: {said}\n\nNow the person writes:\n{text}"
        program.prompt(text)
        program.knows = True
        while line := self._next(turn, program):
            if program.read(_event(line), turn.now):
                return
        raise ask.failure(program.path, program.last_words())

    def _next(self, turn, program):
        """The next line, None at the end of the program. Meanwhile tells the window what is new."""
        end = time.monotonic() + SILENCE
        while (now := time.monotonic()) < end:
            news = turn.now != turn.told
            if news and now >= self._due:
                self._tell(turn)
                continue
            with contextlib.suppress(queue.Empty):
                return program.lines.get(timeout=(self._due if news else end) - now)
        raise PhoneError("AI_TIMEOUT", f"no sign of life for {SILENCE:g} s")

    def _tell(self, turn):
        time.sleep(max(0.0, self._due - time.monotonic()))
        turn.told = dict(turn.now)
        try:
            self._on_event(dict(turn.now))
        except Exception as e:
            log.warning("an event did not reach the window: %s", type(e).__name__)  # no more than that: its message may quote the text
        self._due = time.monotonic() + EVERY

    # ---------- The program that is open ----------

    def _ready(self, name, turn=None):
        """The program that is open if it still fits, otherwise a new one."""
        path = ask.find(name)
        if not path:
            raise PhoneError("AI_NOT_INSTALLED", NAMES[name])
        with self._starting:
            try:
                command = PROGRAMS[name].options(path, self._server)
                with self._lock:
                    program = self._program
                    if self._turn is not turn or (turn and turn.stopped):
                        raise PhoneError("AI_STOPPED")
                if program and program.stays and program.command == command and program.runs():
                    return program
                if program:
                    program.end()
                self._folder.mkdir(parents=True, exist_ok=True)
                program = PROGRAMS[name](command, self._folder)
            except OSError as e:
                raise PhoneError("AI_FAILED", f"{path} does not start: {e.strerror}") from None
            with self._lock:
                self._program = program
                if not (turn and turn.stopped):
                    return program
            program.end()
            raise PhoneError("AI_STOPPED")

    def _warm(self, name):
        with contextlib.suppress(PhoneError):  # the prompt will tell
            self._leave_open(self._ready(name))

    def _leave_open(self, program):
        """For the next prompt, but not for good."""
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(IDLE, self._rest, [program])
            self._timer.daemon = True
            self._timer.start()

    def _rest(self, program):
        with self._lock:
            if self._turn or self._program is not program:
                return
            self._program = None
        program.end()

    def _end(self, program):
        with self._lock:
            if self._program is program:
                self._program = None
        if program:
            program.end()
