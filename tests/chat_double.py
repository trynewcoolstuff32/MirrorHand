# SPDX-License-Identifier: FSL-1.1-MIT
"""Stands in for Claude Code, for Codex and for the MCP server of MirrorHand, so that no test touches an iPhone or uses up a plan.

    chat_double.py claude|codex|server …

The first two know the options that MirrorHand uses and refuse all others. They start the MCP server they are given and speak to it.
Their lines are those of Claude Code 2.1.355 and Codex 0.172.0, written down while these ran against a model service on this PC.
Every start leaves a file in the folder CHAT_RECORD. The last line of the prompt says what happens, see answer().
"""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import tomllib
import uuid
from pathlib import Path

RECORD = Path(os.environ["CHAT_RECORD"])
START = time.time_ns()
DARK = 'open Settings;\n tap "Display & Brightness"; tap Dark; expect "Dark" t=5; read; tap "Dark"'


def patiently(work):
    """The test may have the same file open at this moment."""
    for _ in range(500):
        with contextlib.suppress(PermissionError):
            return work()
        time.sleep(0.01)
    raise SystemExit("a file is locked")


def record(**what):
    """One file per start, in the order of the starts. A reader never sees half a file."""
    file = RECORD / f"{START}-{role}-{os.getpid()}.json"
    known = json.loads(file.read_text("utf-8")) if file.exists() else {"role": role, "pid": os.getpid()}
    fresh = file.with_suffix(".new")
    fresh.write_text(json.dumps(known | what), "utf-8")
    patiently(lambda: os.replace(fresh, file))


def say(event):
    print(json.dumps(event, ensure_ascii=False, separators=(",", ":")), flush=True)


# ---------- The MCP server ----------

def server():
    tools = [{"name": n, "description": n, "inputSchema": {"type": "object", "properties": {}}} for n in ("look", "act", "zoom")]
    calls = []
    record(env=dict(os.environ), arguments=sys.argv[2:], folder=os.getcwd(), calls=calls)
    if "broken" in sys.argv:
        sys.exit("the server is broken")
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        method, params = message["method"], message.get("params", {})
        if method == "tools/call":
            calls.append(params)
            record(calls=calls)
            while not (RECORD / "seen").exists() and params["arguments"].get("steps") != "jump":  # the test has seen this step in an event
                time.sleep(0.01)
            patiently(lambda: (RECORD / "seen").unlink(missing_ok=True))
            if params["arguments"].get("steps") == "wait 60":
                time.sleep(120)
        result = {
            "initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "mirrorhand", "version": "0"}},
            "tools/list": {"tools": tools}, "tools/call": {"content": [{"type": "text", "text": "Appearance: Light"}], "isError": False}}[method]
        say({"jsonrpc": "2.0", "id": message["id"], "result": result})


class Server:
    """The other end: what both programs do with the MCP server in their settings."""

    def __init__(self, settings, name):
        # Claude Code hands on its whole environment, Codex only a few names
        env = os.environ if name == "claude-code" else {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "CHAT_RECORD")}
        self.process = subprocess.Popen([settings["command"], *settings["args"]], env={**env, **settings["env"]},
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
        self.connected = bool(self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": name, "version": "0"}))
        self.tools = [t["name"] for t in self.ask("tools/list")["tools"]] if self.connected else []
        self.answers = []
        record(tools=self.tools)

    def ask(self, method, **params):
        with contextlib.suppress(OSError, ValueError):
            print(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}), file=self.process.stdin, flush=True)
            return json.loads(self.process.stdout.readline())["result"]

    def call(self, tool, arguments):
        content = self.ask("tools/call", name=tool, arguments=arguments)["content"]
        self.answers.append(content)
        record(answers=self.answers)
        return content


# ---------- What happens for a prompt ----------

def answer(text):
    """-> what the program does: ("say", words), ("call", tool, arguments), ("wrong", words), ("end", exit code), ("raw", line), ("sleep", seconds),
    ("until", the text the window must show first)"""
    odd = '{"type": "stream_event", "event": 7}' if role == "claude" else '{"type": "item.completed", "item": 7}'
    return {
        "turn on dark mode": [("say", "I look at the screen."), ("call", "look", {}), ("call", "act", {"steps": DARK}),
                              ("say", "Dark mode is on. 👋\u2028Grüezi\n")],
        "wait": [("say", "I wait."), ("call", "act", {"steps": "wait 60"}), ("say", "never")],
        "sign in": [("call", "act", {"steps": "type my secret; key enter"}), ("call", "act", {"steps": "jump"}), ("say", "I have typed it.")],
        "think": [("sleep", 120)],
        "slowly": [("say", "one"), ("until", "one"), ("sleep", 1.5), ("say", "one two")],
        "chatter": [("say", " ".join(f"word{i}" for i in range(400)))],
        "zoom": [("call", "zoom", {"region": [0, 0, 100, 100]}), ("say", "An icon.")],
        "open wi-fi": [("call", "look", {}), ("call", "act", {"steps": "open Settings; tap Wi-Fi"}), ("say", "Here it is.")],
        "write a story": [("call", "act", {"steps": "open Notes; tap 250 600; type " + "all work and no play " * 400}), ("say", "never")],
        "nothing": [],
        "limit": [("wrong", "You've hit your limit · resets 3pm")],
        "signed out": [("wrong", "Not logged in · Please run /login" if role == "claude" else "unexpected status 401 Unauthorized")],
        "crash": [("say", "I beg"), ("end", 3)],
        "quiet crash": [("end", 0)],
        "strange": [("raw", line) for line in ("a note for people", "[1, 2]", '{"type": "new"}', '{"type": "system", "subtype": "new"}', '{"half": ')]
        + [("say", "All the same.")],
        "other shape": [("raw", odd), ("sleep", 120)],
    }.get(text.rsplit("\n", 1)[-1], [("say", "You said: " + text)])


def options(flags, values=(), **more):
    """Refuses what the real program would not know, and what must be there but is not."""
    known = argparse.ArgumentParser(allow_abbrev=False)
    for flag in flags:
        known.add_argument(flag, action="store_true", required=True)
    for value in values:
        known.add_argument(value)
    for name, how in more.items():
        known.add_argument(name.replace("_", "-"), **how)
    return vars(known.parse_args(sys.argv[2:]))


def wait(kind, what):
    if kind == "sleep":
        time.sleep(what)
    while kind == "until" and (RECORD / "shown").read_text("utf-8") != what:
        time.sleep(0.01)


def ending(code):
    sys.exit(f"something broke\nand this is why {code}" if code else 0)


def claude():
    given = options(("-p", "--verbose", "--strict-mcp-config", "--include-partial-messages", "--disable-slash-commands", "--no-session-persistence"),
                    ("--input-format", "--output-format", "--setting-sources", "--system-prompt-file", "--tools", "--mcp-config", "--allowedTools",
                     "--model", "--effort"))
    settings, session, prompts = json.loads(Path(given["mcp_config"]).read_text("utf-8"))["mcpServers"], str(uuid.uuid4()), []
    system = Path(given["system_prompt_file"]).read_text("utf-8")
    record(options=given, system=system, servers=settings, prompts=prompts, folder=os.getcwd(), env=dict(os.environ))
    box = Server(settings["mirrorhand"], "claude-code")

    def event(**inner):
        say({"type": "stream_event", "event": inner, "session_id": session, "parent_tool_use_id": None, "uuid": str(uuid.uuid4())})

    def message(kind, content, **more):
        say({"type": kind, "message": {"role": kind, "content": [content]}, "session_id": session, **more})

    for line in sys.stdin:
        content = json.loads(line)["message"]["content"]
        prompts.append(content[0]["text"])
        record(prompts=prompts)
        say({"type": "system", "subtype": "init", "cwd": os.getcwd(), "session_id": session, "tools": [f"mcp__mirrorhand__{t}" for t in box.tools],
             "mcp_servers": [{"name": "mirrorhand", "status": "connected" if box.connected else "failed"}], "model": "claude-opus-5-6"})
        result, wrong = "", False
        for kind, what, *more in answer(content[0]["text"]):
            if kind == "raw":
                print(what, flush=True)
            elif kind in ("sleep", "until"):
                wait(kind, what)
            elif kind == "end":
                ending(what)
            elif kind == "call":
                call = {"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:20]}", "name": f"mcp__mirrorhand__{what}", "input": more[0]}
                event(type="content_block_start", index=1, content_block=call | {"input": {}})
                event(type="content_block_delta", index=1, delta={"type": "input_json_delta", "partial_json": json.dumps(more[0])})
                message("assistant", call)
                message("user", {"tool_use_id": call["id"], "type": "tool_result", "content": box.call(what, more[0])})
            else:
                result, wrong = what, kind == "wrong"
                if not wrong:
                    event(type="message_start", message={"role": "assistant", "content": []})
                    event(type="content_block_start", index=0, content_block={"type": "text", "text": ""})
                    for word in what.split(" "):
                        event(type="content_block_delta", index=0, delta={"type": "text_delta", "text": word + " "})
                message("assistant", {"type": "text", "text": what}, **({"error": "unknown"} if wrong else {}))
        say({"type": "result", "subtype": "success", "is_error": wrong, "num_turns": 1, "result": result, "session_id": session, "total_cost_usd": 0})
        say({"type": "system", "subtype": "status", "status": None, "session_id": session})  # some lines come after the answer


def toml(values):
    """The values after -c as Codex reads them: TOML, otherwise the text as it is."""
    tree = {}
    for key, value in (v.split("=", 1) for v in values):
        *path, last = key.split(".")
        place = tree
        for part in path:
            place = place.setdefault(part, {})
        try:
            place[last] = tomllib.loads(f"x = {value}")["x"]
        except tomllib.TOMLDecodeError:
            place[last] = value
    return tree


def codex():
    given = options(("--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"),
                    command={"choices": ["exec"]}, _c={"action": "append"}, prompt={"choices": ["-"]})
    settings, text = toml(given["c"]), sys.stdin.read()
    mine, system = settings["mcp_servers"]["mirrorhand"], Path(settings["model_instructions_file"]).read_text("utf-8")
    record(options=given, settings=settings, system=system, prompts=[text], folder=os.getcwd(), env=dict(os.environ))
    print("WARNING: proceeding, even though something is odd", file=sys.stderr, flush=True)
    if not all(isinstance(v, str) for v in mine["env"].values()):
        sys.exit("Error: invalid type: integer, expected a string")
    box = Server(mine, "codex-mcp-client")
    if not box.connected:  # it is «required»
        sys.exit("Error: thread/start failed: required MCP servers failed to initialize: mirrorhand (code -32603)")
    say({"type": "thread.started", "thread_id": str(uuid.uuid4())})
    say({"type": "turn.started"})
    for n, (kind, what, *more) in enumerate(answer(text)):
        item = {"id": f"item_{n}"}
        if kind == "raw":
            print(what, flush=True)
        elif kind in ("sleep", "until"):
            wait(kind, what)
        elif kind == "end":
            ending(what)
        elif kind == "call":
            item |= {"type": "mcp_tool_call", "server": "mirrorhand", "tool": what, "arguments": more[0], "result": None, "error": None}
            say({"type": "item.started", "item": item | {"status": "in_progress"}})
            result = {"content": box.call(what, more[0]), "structured_content": None}
            say({"type": "item.completed", "item": item | {"result": result, "status": "completed"}})
        elif kind == "wrong":
            say({"type": "error", "message": what})
            say({"type": "turn.failed", "error": {"message": what}})
            sys.exit(1)
        else:
            say({"type": "error", "message": "Reconnecting... 1/5"})  # it went on after that
            say({"type": "item.completed", "item": {"id": f"item_{n}r", "type": "reasoning", "text": "hm"}})
            say({"type": "item.completed", "item": item | {"type": "agent_message", "text": what}})
    say({"type": "turn.completed", "usage": {"input_tokens": 40, "cached_input_tokens": 0, "output_tokens": 20}})


if __name__ == "__main__":
    role = sys.argv[1]
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    {"claude": claude, "codex": codex, "server": server}[role]()
