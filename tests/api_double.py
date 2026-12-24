# SPDX-License-Identifier: FSL-1.1-MIT
"""The services behind the API with an invented iPhone, for test_api.py.

As a program it serves the examples in docs/API.md and the tests of the VS Code extension: it writes api.json, says
"ready", shows 20 pictures per second and prints whatever would have reached the iPhone. Each line of its input is a JSON
object with changes to the state. It ends with its input.
"""

import json
import sys
import threading
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand import api
from mirrorhand.model import Element, PhoneError
from mirrorhand.steps import parse

SKILL = "---\nname: {0}\ndescription: Shows {0}\ninputs:\n  day: Which day\n---\n```act\nopen Weather\n```\n"


class Double(api.Services):
    def __init__(self):
        self.feed = api.Feed()
        self.changes = self.feed.changes
        self.calls = []  # everything that would have reached the iPhone or another part
        self.texts = {name: SKILL.format(name) for name in ("weather", "endless")}
        self.values = {"language": "en"}
        self.planned = []  # skills that run by themselves
        self.state = {"state": "ready", "who": "", "text": "", "step": "", "what": "", "ask": None, "bluetooth": True, "touch": True,
                      "battery": 80, "paused": False}
        self.size, self.count, self.fetched = (1170, 2532), 0, 0
        self.fresh = threading.Condition()
        self.file = Path(__file__)
        self.set()

    # What the iPhone and the human do

    def set(self, **state):
        self.state = {**self.state, **state}
        self.feed.tell("state", self.status())

    def show(self, count=None):
        """The iPhone sends a new picture."""
        with self.fresh:
            self.count = self.count + 1 if count is None else count
            self.fresh.notify_all()

    def endless(self, what, stop):
        if stop.wait(30):
            self.feed.tell("notice", {"title": "stopped", "text": what})

    # Pictures

    def frame(self, seen, timeout):
        with self.fresh:
            self.fresh.wait_for(lambda: self.count != seen, timeout)
            return self.count

    def picture(self):
        self.fetched += 1
        return self.count, Image.new("RGB", self.size, (self.count * 10 % 256, 90, 200))

    # Requests

    def status(self):
        phone = {"name": "Test phone", "model": "iPhone14,8", "size": [500, 1082], "picture": self.count > 0, "fps": 30, "connect": False}
        return {**self.state, "phone": phone, "recording": None, "version": "test"}

    def look(self, who="API"):
        return {"text": "1 Wi-Fi", "elements": (Element("text", 250, 300, 80, 20, "Wi-Fi", n=1),), "height": 1082.0}

    def act(self, steps, who="API", *, stop):
        done = []
        for step in parse(steps):
            self.calls.append((who, step.source))
            if step.name == "wait":
                stop.wait(step.numbers[0])
            if stop.is_set():
                self.feed.tell("notice", {"title": "stopped", "text": step.source})
                raise PhoneError("STOPPED", step.source)
            if step.target and step.target.text == "Nowhere":
                raise PhoneError("NOT_FOUND", "Nowhere")
            done.append(step.source)
        return {"text": "\n".join(done), "changed": [None if step.startswith("wait") else True for step in done]}

    def pause(self):
        self.set(state="human", paused=True)

    def resume(self):
        self.set(state="ready", paused=False)

    def answer(self, id, yes):
        self.calls.append(("answer", id, yes))
        self.set(state="ready", ask=None)

    def skills(self):
        return {"skills": [{k: v for k, v in self.skill(n).items() if k != "text"} for n in self.texts]}

    def skill(self, name):
        if name not in self.texts:
            raise PhoneError("NO_SKILL", name)
        return {"name": name, "title": name.capitalize(), "description": f"Shows {name}", "inputs": {"day": "Which day"}, "steps": 3, "problem": "",
                "draft": False, "bundled": False, "does": "", "checked": "", "text": self.texts[name]}

    def save_skill(self, name, text):
        self.texts[name] = text

    def delete_skill(self, name):
        del self.texts[self.skill(name)["name"]]

    def run_skill(self, name, inputs=None, *, stop):
        self.calls.append(("skill", name, inputs))
        if name == "endless":
            self.endless(name, stop)
        where = {"step": 2, "of": 3, "code": "NOT_FOUND", "detail": "Wi-Fi", "sent": False} if name == "broken" else {}
        return {"done": name != "broken", "text": f"{name}: {(inputs or {}).get('day', '3 steps')}", **where}

    def start_recording(self):
        self.calls.append("start")

    def stop_recording(self, name, description=""):
        self.save_skill(name, description)
        return self.skill(name)

    def cancel_recording(self):
        self.calls.append("cancel")

    def schedule(self):
        return {"schedule": self.planned, "history": []}

    def add_schedule(self, skill, at="", days=None, every=0, inputs=None):
        self.planned.append({"id": f"p{len(self.planned)}", "skill": skill, "inputs": inputs or {}, "at": at, "days": days or [], "every": every,
                             "on": True, "next": 1798180200, "last": None})
        return self.schedule()

    def change_schedule(self, id, body):
        self.planned = [{**p, **body} if p["id"] == id else p for p in self.planned]
        return self.schedule()

    def delete_schedule(self, id):
        self.planned = [p for p in self.planned if p["id"] != id]
        return self.schedule()

    def sites(self):
        return {"sites": [{"url": "http://localhost:5173/", "title": "My shop", "program": "node.exe"}]}

    def site(self, url="", checks=None, *, stop):
        self.calls.append(("site", url, checks))
        if "endless" in url:
            self.endless(url, stop)
        return {"text": f"# {url}\n\nNothing found.\n", "findings": []}

    def share(self, files, at=None, tell=False, *, stop):
        self.calls.append(("share", files, at, *(["told"] if tell else [])))
        return {"how": "saved", "text": "Saved in Files", "public": False}

    def expect(self):
        self.calls.append("expect")

    def connect(self, *, stop):
        self.calls.append("connect")

    def receive(self, *, stop):
        self.calls.append("receive")
        return {"text": "Now choose on the iPhone", "public": True}

    def to_phone(self, text="", files=None, *, stop):
        self.calls.append(("to phone", files or text))
        return {"how": "pasted" if files else "typed", "public": False}

    def from_phone(self, quiet=False, *, stop):
        if quiet:
            raise PhoneError("NOT_QUIET", "the person would see it")
        return {"text": "from the iPhone", "files": [], "read": False, "public": False}

    def from_screen(self, region, text=False):
        self.calls.append(("from screen", region))
        return {"width": 100, "height": 50, **({"text": "from the picture"} if text else {})}

    def ask(self, question, region=None, *, stop):
        return f"{question} {region}"

    def helper(self, prompt, seconds=60.0, *, stop):
        return f"{prompt} {seconds:g}"

    def chat(self):
        return {"ai": ["claude"], "chosen": "claude", "messages": [], "now": None}

    def send_chat(self, text, ai=""):
        self.calls.append(("chat", text, ai))

    def prepare_chat(self, ai=""):
        self.calls.append(("prepare", ai))

    def stop_chat(self):
        self.calls.append("stop chat")

    def new_chat(self):
        self.calls.append("new chat")

    def read_messages(self, id="", who="API", person=False, *, stop):
        said = {"time": 1798180200.0, "text": "Hello", "name": "Test", "mine": False, "read": True, "whole": True, "state": ""}
        return {"conversations": [{"id": id or "c1", "name": "Test", "numbers": ["117"], "can_answer": True, "unread": 0, "messages": [said]}],
                **({} if person else {"note": who})}

    def send_message(self, to, text, who="API", person=False, *, stop):
        self.calls.append(("message", to, text, who, person))
        if "endless" in text:
            self.endless(text, stop)
        return {"id": "c1", "state": "sent"}

    def seen_messages(self, id, person=False):
        self.calls.append(("seen", id, person))

    def contacts(self, query="", who="API", person=False, *, stop):
        return {"contacts": [{"name": query or "Test", "numbers": [{"id": "n1", "number": "117", "kind": "mobile"}]}]}

    def extend_sources(self):
        return {"sources": [{"id": "screen:0", "kind": "screen", "name": "Entire screen", "width": 2880, "height": 1800}], "remembered": True}

    def start_extend(self, source="desktop", by_hand=False, *, stop):
        return {"source": source}

    def allow_extend(self, control=False):
        return {"step": "connecting", "control": control}

    def control_extend(self, on):
        return {"step": "live", "control": on}

    def stop_extend(self):
        self.calls.append("stop extend")

    def forget_extend(self):
        return {"step": "off"}

    def doctor(self):
        return {"checks": [{"id": "bluetooth", "ok": False, "title": "Bluetooth", "detail": "off"}]}

    def fix(self, id, *, stop):
        return {"checks": [{"id": id, "ok": True, "title": "Bluetooth", "detail": ""}]}

    def try_out(self):
        return {"checks": [], "done": True, "causes": [], "code": "", "delay_ms": 245}

    def report(self, title="", session="", video=False):
        self.calls.append(("report", session, video))
        return {"id": "r1", "title": title or "Bug", "text": f"# {title or 'Bug'}\n\n1. open Settings\n", "files": ["screen.png"]}

    def show_report(self, id):
        self.calls.append(("show report", id))

    def sessions(self):
        return {"sessions": [{"id": "2026-12-22_2210"}]}

    def replay(self, id, reference=""):
        self.calls.append(("replay", id, reference))
        return self.file

    def devices(self):
        return {"devices": [{"id": "a1", "name": "Test phone"}]}

    def change_device(self, id, body):
        return {**body, "id": id}

    def settings(self):
        return self.values

    def change_settings(self, body):
        self.values = {**self.values, **body}
        return self.values


class Printed:
    def append(self, call):
        print(json.dumps(call), flush=True)


def main():
    double = Double()
    double.calls = Printed()
    server = api.serve(double, 0)

    def film():
        while True:
            double.show()
            time.sleep(0.05)

    threading.Thread(target=film, daemon=True).start()
    print("ready", flush=True)
    for line in sys.stdin:
        double.set(**json.loads(line))
    server.close()


if __name__ == "__main__":
    main()
