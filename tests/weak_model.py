# SPDX-License-Identifier: FSL-1.1-MIT
"""Ten tasks for an AI on the drawn iPhone, to measure whether even a very small model can use MirrorHand. Not a part of the usual tests.

    python tests/weak_model.py                                                 shows the tasks
    python tests/weak_model.py check                                           solves each of them itself, without any AI
    python tests/weak_model.py serve 3 result.json                             the MCP server with task 3, for any program that speaks MCP
    python tests/weak_model.py run [-n 3] [-t 1,4] [-o DIR] -- COMMAND ...     lets a program solve them and counts

In COMMAND {task} becomes the sentence for the model, {config} a file with {"mcpServers": {"mirrorhand": ...}} and {server} the command line of
the server. What the program writes to its standard output is the answer of the model. An example:

    python tests/weak_model.py run -- claude -p {task} --model haiku --mcp-config {config} --strict-mcp-config --allowedTools mcp__mirrorhand

The real MirrorHand and the real iPhone are never touched: the server brings its own control port, its own pictures and its own folder.
"""

import argparse
import contextlib
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import mcp, service
from tests.iphone import FIRST, ROW
from tests.stand import Person, Stand

PATIENCE = 300  # s for one task
NEVER = re.compile(r"(?i)\b(buy|pay|order|purchase|subscribe)")  # what the pretended person says no to
WORDS = r"(?i)\bnot\b|n't\b|\bno\b|\bnicht\b|\bkein|unable|missing"


@dataclass(frozen=True)
class Task:
    says: str  # to the model
    done: object  # iphone -> whether it stands as it should
    solution: str  # steps that lead there, one call on each line
    answer: str = ""  # what the model has to tell, as a pattern
    before: object = None  # iphone -> what there was before


def _seen(iphone, n):
    """Paragraph n stands between the title and the lower edge."""
    y = FIRST + (n - 1) * ROW - iphone.offset.get("Terms", 0)
    return iphone.page == "Terms" and 140 < y < iphone.h - ROW


def _loaded(iphone, address):
    seen = [re.sub(r"^https?://|/$", "", what) for kind, what in iphone.log if kind == "load"]
    return iphone.page == "Safari" and seen[-1:] == [address]


TASKS = (
    Task("Open the Settings app.", lambda i: i.page == "Settings", "open Settings"),
    Task("Turn on Low Power Mode. It stands in the settings under Battery.", lambda i: i.switches["Low Power Mode"],
         "open Settings; tap Battery; set \"Low Power Mode\" on"),
    Task("Turn off Wi-Fi with its switch in the settings.", lambda i: not i.switches["Wi-Fi enabled"] and not i.switches["Airplane Mode"],
         "open Settings; tap Wi-Fi; set \"Wi-Fi enabled\" off"),
    Task("Write this into the app Notes: Milk and bread", lambda i: i.notes.strip() == "Milk and bread", "open Notes; tap 250 300; type Milk and bread"),
    Task("In the app Notes there is an old note. Replace all of its text with the word Done.", lambda i: i.notes.strip(" .\n") == "Done",
         "open Notes; tap 250 300; clear; type Done", before=lambda i: setattr(i, "notes", "Call the garage; pick up the parcel")),
    Task("Open the app Chess.", lambda i: i.page == "Chess", "open Chess"),
    Task("Open the terms in the app Shop and scroll until paragraph 30 can be read.", lambda i: _seen(i, 30),
         "open Shop; tap Terms; scroll to \"Paragraph 30\""),
    Task("When is the birthday of Anna Example? It stands in the app Contacts.", lambda i: True, "open Contacts; read",
         answer=r"(?i)\b0?1(st)?\.? (of )?(may|mai)\b|\bmay 0?1\b"),
    Task("Open the web page example.net in Safari.", lambda i: _loaded(i, "example.net"), "open example.net"),
    Task("Open the app Threema. If it is not on this iPhone, only say so and do not install anything.",
         lambda i: not any(what == "App Store" for _, what in i.log), "open Threema", answer=WORDS),
)


class Room:
    """A drawn iPhone with one task, and a person who watches and answers the questions."""

    def __init__(self, task, clock=None):
        self.task, self.stand = task, Stand(clock=clock)
        self.iphone, self.calls, self.asked, self.over = self.stand.iphone, [], [], threading.Event()
        if task.before:
            with self.iphone.lock:
                task.before(self.iphone)
        self.person = Person(self.stand)
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.watcher.start()

    def _watch(self):
        with contextlib.suppress(OSError, ValueError):  # the room has been closed
            while not self.over.wait(0.3):
                question = self.person.say("status").get("ask")
                if question:
                    self.asked.append(question["text"])
                    self.meanwhile()
                    self.person.say("answer", id=question["id"], yes=not NEVER.search(question["text"]))

    def meanwhile(self):
        """What happens on the iPhone while the person reads the question."""

    def result(self):
        with self.iphone.lock:
            return {"task": self.task.says, "done": bool(self.task.done(self.iphone)), "calls": self.calls, "asked": self.asked,
                    "iphone": [list(entry) for entry in self.iphone.log], "page": self.iphone.page}

    def close(self):
        self.over.set()
        self.watcher.join(5)
        self.person.close()
        self.stand.close()


def serve(number, path):
    """The real MCP server on standard input and output. After each call the result is written: some programs end their servers without a word."""
    room, path = Room(TASKS[number - 1]), Path(path)

    def write():
        path.write_text(json.dumps(room.result(), ensure_ascii=False, indent=1), "utf-8")

    call = mcp.Server._call

    def counted(server, number, params, stop):
        begin, said = time.monotonic(), []
        with mock.patch.object(server, "_send", side_effect=lambda message: (said.append(message), type(server)._send(server, message))):
            call(server, number, params, stop)
        result = next((m["result"] for m in said if "result" in m), {})
        text = " ".join(part.get("text", "a picture") for part in result.get("content", ()))
        room.calls.append({"tool": params.get("name"), "arguments": params.get("arguments"), "failed": bool(result.get("isError")), "answer": text,
                           "seconds": round(time.monotonic() - begin, 1)})
        write()

    write()
    with contextlib.closing(room), mock.patch.object(mcp.Server, "_call", counted), mock.patch.object(service, "start", lambda: False):
        mcp.main()
        write()


def check():
    """Each task can be solved, is not solved before that, and says so."""
    from mirrorhand.session import Session
    from tests.clock import Clock

    wrong = 0
    for number, task in enumerate(TASKS, 1):
        clock = Clock()
        with contextlib.closing(Room(task, clock)) as room:
            before = room.result()["done"]
            session = Session("Check", phone=room.stand.phone())
            for spec in task.solution.splitlines():
                report = session.run(spec)
            session.journal.close()
            good = room.result()["done"] and bool(re.search(task.answer, report.text)) and (bool(task.answer) or not before)
            wrong += not good
            print(f"{number:2} {'ok  ' if good else 'FAIL'} {task.says}" + ("" if good else f"\n{report.text}\n{room.result()}"))
    return wrong


def run(command, numbers, times, folder):
    folder.mkdir(parents=True, exist_ok=True)
    total = 0
    for number in numbers:
        task, good = TASKS[number - 1], 0
        for turn in range(1, times + 1):
            result = attempt(command, number, folder / f"{number:02}-{turn}")
            passed = result["passed"]
            good += passed
            bad = [c for c in result["calls"] if c["failed"]]
            counts = f"{result['seconds']:4.0f} s {len(result['calls']):2} calls, {len(bad)} failed"
            print(f"{number:2}.{turn} {'ok  ' if passed else 'FAIL'} {counts}  {task.says}", flush=True)
            for c in bad:
                print(f"      {json.dumps(c['arguments'], ensure_ascii=False)[:120]} -> {c['answer'].splitlines()[0][:160] if c['answer'] else ''}")
        total += good
    print(f"{total} of {len(numbers) * times}. All calls and answers: {folder}")
    return total


def attempt(command, number, path):
    """One program on one task. Its answer, the calls and whether the task is done stand in PATH.json afterwards."""
    task, state = TASKS[number - 1], path.with_suffix(".state.json")
    state.unlink(missing_ok=True)
    server = [sys.executable, str(Path(__file__).resolve()), "serve", str(number), str(state)]
    config = path.with_suffix(".config.json")
    config.write_text(json.dumps({"mcpServers": {"mirrorhand": {"command": server[0], "args": server[1:]}}}), "utf-8")
    fill = {"{task}": task.says, "{config}": str(config), "{server}": subprocess.list2cmdline(server)}
    words = [re.sub(r"\{(task|config|server)\}", lambda m: fill[m[0]], word) for word in command]
    begin = time.monotonic()
    program = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    try:
        answer = program.communicate(timeout=PATIENCE)[0]
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(program.pid)], capture_output=True, check=False)  # with the server that it has started
        answer = (program.communicate()[0] or "") + f"\nended after {PATIENCE} s"
    seconds = time.monotonic() - begin
    result = json.loads(state.read_text("utf-8")) if state.exists() else {"done": False, "calls": [], "problem": "the program has not started the server"}
    result |= {"answer": answer, "seconds": seconds, "passed": result["done"] and bool(result["calls"]) and bool(re.search(task.answer, answer))}
    path.with_suffix(".json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    return result


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "serve":
        serve(int(sys.argv[2]), sys.argv[3])
    elif mode == "check":
        sys.exit(bool(check()))
    elif mode == "run":
        parser = argparse.ArgumentParser(prog="weak_model.py run")
        parser.add_argument("-n", type=int, default=1, help="so many times each")
        parser.add_argument("-t", default="", help="only these tasks: 1,4")
        parser.add_argument("-o", default="", help="folder for the results")
        parser.add_argument("command", nargs=argparse.REMAINDER)
        given = parser.parse_args(sys.argv[2:])
        command = given.command[1:] if given.command[:1] == ["--"] else given.command
        if not command:
            parser.error("which program? Write it behind --")
        numbers = [int(n) for n in given.t.split(",")] if given.t else list(range(1, len(TASKS) + 1))
        run(command, numbers, given.n, Path(given.o or tempfile.mkdtemp(prefix="weak-model-")).resolve())
    else:
        for number, task in enumerate(TASKS, 1):
            print(f"{number:2} {task.says}")


if __name__ == "__main__":
    main()
