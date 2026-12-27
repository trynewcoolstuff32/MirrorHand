# SPDX-License-Identifier: FSL-1.1-MIT
"""Stands in for claude and codex: knows their options, speaks their output. The real ones would use up the plan of a person.

What it was given goes to the file ASK_RECORD, ASK_MODE says how it behaves.
"""

import argparse
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import time

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
name, mode = sys.argv[1], os.environ.get("ASK_MODE", "")
options = argparse.ArgumentParser(allow_abbrev=False)
if name == "claude":
    for flag in ("-p", "--verbose", "--strict-mcp-config", "--no-session-persistence"):
        options.add_argument(flag, action="store_true")
    for flag in ("--input-format", "--output-format", "--setting-sources", "--system-prompt"):
        options.add_argument(flag)
    options.add_argument("--tools", nargs="+")
else:
    options.add_argument("command", choices=["exec"])
    options.add_argument("prompt")
    options.add_argument("-i", nargs="+")
    options.add_argument("-c", action="append")
    options.add_argument("-s")
    options.add_argument("--color")
    for flag in ("--json", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--ephemeral"):
        options.add_argument(flag, action="store_true")


def say(**event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


if mode == "old":
    sys.exit(f"error: unknown option '{sys.argv[2]}'")
given = vars(options.parse_args(sys.argv[2:]))
text = sys.stdin.buffer.read().decode()
if name == "claude":
    picture, words = json.loads(text)["message"]["content"]
    text, picture = words["text"], io.BytesIO(base64.b64decode(picture["source"]["data"]))
else:
    picture = given["i"][0]
with Image.open(picture) as image:
    record = {"options": given, "text": text, "size": image.size, "colour": image.getpixel((image.width // 2, image.height // 2)),
              "folder": os.getcwd(), "env": sorted(os.environ), "ids": [os.getpid()]}
if mode == "hangs":  # like the real ones, with a second program below it
    record["ids"].append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]).pid)
with open(f"{os.environ['ASK_RECORD']}.{os.getpid()}", "w", encoding="utf-8") as file:  # two of them may run at once
    json.dump(record, file)
while os.path.exists(file.name):
    with contextlib.suppress(PermissionError):  # a virus scanner still reads what has just been written
        os.replace(file.name, os.environ["ASK_RECORD"])
if mode == "hangs":
    time.sleep(60)
if mode == "lingers":  # a program below it still holds the picture for a moment
    hold = "import time; file = open('picture.jpg'); print('open', flush=True); time.sleep(0.5)"
    subprocess.Popen([sys.executable, "-c", hold], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.readline()

wrong = {"signed out": "Not logged in · Please run /login" if name == "claude" else "unexpected status 401 Unauthorized",
         "limit": "You've hit your limit · resets 3pm"}.get(mode)
answer = "" if mode == "empty" else "Grüezi 👋\u2028再见 {}"
print("a note for people")
print("[1, 2]")
if name == "claude":
    say(type="system", subtype="init")
    say(type="assistant", message={"content": [{"type": "text", "text": wrong or answer}]})
    say(type="result", subtype="success", is_error=bool(wrong), result=wrong or answer)
else:
    say(type="thread.started", thread_id="1")
    if answer:
        say(type="error", message="Reconnecting... 1/5")  # it went on after that
    say(type="item.completed", item={"type": "reasoning", "text": "hm"})
    if wrong:
        say(type="error", message=wrong)
        say(type="turn.failed", error={"message": wrong})
    else:
        say(type="item.completed", item={"type": "agent_message", "text": answer})
        say(type="turn.completed")
sys.exit(bool(wrong))
