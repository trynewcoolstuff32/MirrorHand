# SPDX-License-Identifier: FSL-1.1-MIT
"""The services behind the local API: real requests, the real control port, and a drawn iPhone at the end of the way.

Nothing here can reach a MirrorHand that is running on this PC, nor the settings of its AI programs: ports, folders and shared memory are others.
"""

import asyncio
import contextlib
import ctypes
import http.client
import io
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import (
    __version__,
    api,
    backend,
    connect,
    consent,
    desktop,
    devices,
    exchange,
    extend,
    network,
    schedule,
    service,
    settings,
    share,
    site,
    skills,
    store,
    update,
)
from mirrorhand.backend import Backend
from mirrorhand.bridge import Bridge
from mirrorhand.frames import WAITING, Frames
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from mirrorhand.steps import parse
from tests import iphone as drawn
from tests.doctor_double import Sick, healthy
from tests.drawn import marked_page, over_the_air
from tests.known import met
from tests.map_double import ADDRESS, OTHER, known
from tests.map_double import IPhone as Correspondent
from tests.stand import Stand
from tests.test_chat import DOUBLE
from tests.test_exchange import Hand, Iphone, Windows
from tests.test_extend import DESKTOP, Cast, Page
from tests.test_extend import Hands as Fingers
from tests.test_extend import Phone as Safari
from tests.test_share import locked
from tests.test_teach import BUY, SETTINGS, SHOP, WIFI, Person

for name in "service", "mirrorhand.api":  # some tests provoke mistakes
    logging.getLogger(name).addHandler(logging.NullHandler())
PATIENCE = 120.0  # s; a new process takes 0.1 s, on a PC under full load ten


def runs(pid):
    handle = ctypes.windll.kernel32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    alive = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) != 0
    ctypes.windll.kernel32.CloseHandle(handle)
    return alive


def until(true, seconds=PATIENCE):
    """Waits for something that happens by itself."""
    end = time.monotonic() + seconds
    while not (found := true()):
        if time.monotonic() > end:
            raise AssertionError("it never happened")
        time.sleep(0.005)
    return found


@contextlib.contextmanager
def pressed_before(backend, cmd):
    """The person presses Pause just before the first order of this kind."""
    order, todo = backend._order, [cmd]

    def late(cmd, **fields):
        if cmd in todo:
            todo.clear()
            order("pause")
        return order(cmd, **fields)

    with mock.patch.object(backend, "_order", late):
        yield


def iphone():
    """An iPhone comes, and with it the part of MirrorHand that leads to it."""
    stand = Stand()
    stand.iphone.publisher.tell(name="Test phone", model="iPhone14,8")
    return stand


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.user = Path(folder.name)
        away = {"USERPROFILE": "", "APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local", "MIRRORHAND_HOME": ".mirrorhand"}
        patch = mock.patch.dict(os.environ, {**{k: str(self.user / v) for k, v in away.items()}, "MIRRORHAND_CONTROL": "9", "MIRRORHAND_API": "0",
                                             "MIRRORHAND_FRAMES": rf"Local\MirrorHandNobody{os.getpid()}"})
        patch.start()
        self.addCleanup(patch.stop)  # not before the last thread has ended: it would look for the MirrorHand of this PC
        self.addCleanup(self.no_thread_left)

    def no_thread_left(self):
        ours = "api", "backend", "bridge", "connect", "copies", "exchange", "schedule", "share"
        until(lambda: not [t for t in threading.enumerate() if t.name.startswith(ours)])

    def serve(self):
        self.backend = Backend()
        self.server = api.serve(self.backend, 0)
        self.addCleanup(self.backend.close)
        self.addCleanup(self.server.close)
        self.backend.start()

    def connect(self):
        self.stand = iphone()
        self.addCleanup(self.stand.close)

    def begin(self):
        self.connect()
        self.serve()
        self.status(lambda s: s["state"] == "ready" and s["phone"]["picture"])

    def status(self, true):
        """The state as soon as it is like that."""
        return until(lambda: (s := self.call("GET /v1/status")) and true(s) and s)

    def ask(self, request, body=None):
        """The connection, on which the answer comes later. Closing it cancels the request."""
        c = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=PATIENCE)
        self.addCleanup(c.close)
        c.request(*request.split(), None if body is None else json.dumps(body),
                  {"Authorization": f"Bearer {self.server.token}", "Content-Type": "application/json"})
        return c

    def send(self, request, body=None):
        answer = self.ask(request, body).getresponse()
        self.addCleanup(answer.close)
        return answer

    def call(self, request, body=None):
        answer = self.send(request, body)
        content = json.loads(answer.read())
        self.assertEqual(answer.status, 200, content)
        return content

    def refused(self, request, body=None):
        """Status, code and detail."""
        answer = self.send(request, body)
        content = json.loads(answer.read())
        return answer.status, content.get("code"), content.get("detail")

    def listen(self):
        """Every event from now on, as (kind, content)."""
        answer = self.send("GET /v1/events")

        def events():
            while line := answer.readline().decode():
                name, _, value = line.rstrip("\n").partition(": ")
                if name == "event":
                    kind = value
                elif name == "data":
                    yield kind, json.loads(value)

        return events()

    @staticmethod
    def hear(news, kind, true=lambda content: True):
        return next(content for k, content in news if k == kind and true(content))


class Window(Case):
    """What the window, the studio and the extension need all the time."""

    def test_the_state_with_the_iphone(self):
        self.begin()
        status = self.status(lambda s: s["phone"]["fps"])
        fps = status["phone"].pop("fps")
        self.assertTrue(0 < fps < 60, fps)
        self.assertEqual(status, {
            "state": "ready", "who": "", "text": "", "step": "", "what": "", "ask": None, "bluetooth": True, "touch": True,
            "battery": None, "paused": False, "recording": None, "site": None, "extend": None, "update": None, "version": __version__, "ok": True,
            "messages": {"state": "off", "problem": "", "unread": 0}, "contacts": {"state": "off", "problem": "", "count": 0},
            "phone": {"name": "Test phone", "model": "iPhone14,8", "size": [500, 1081], "picture": True, "connect": False}})

    def test_the_person_stops_an_ai_and_lets_it_go_on(self):
        self.begin()
        news = self.listen()
        self.assertEqual(self.hear(news, "state")["state"], "ready")
        self.call("POST /v1/pause")
        self.assertEqual(self.hear(news, "state", lambda s: s["paused"])["state"], "human")
        self.call("POST /v1/resume")
        self.assertEqual(self.hear(news, "state", lambda s: not s["paused"])["state"], "ready")

    def test_the_person_answers_a_question(self):
        self.begin()
        news, ai, said = self.listen(), Link("Claude"), []
        self.addCleanup(ai.close)
        asks = threading.Thread(target=lambda: said.append(ai("ask", text="Send it?", yes="Send", no="Leave it", box=[0, 0, 1, 0.5], seconds=PATIENCE)))
        asks.start()
        state = self.hear(news, "state", lambda s: s["ask"])
        question = {"id": 1, "text": "Send it?", "yes": "Send", "no": "Leave it", "box": [0, 0, 1, 0.5]}
        self.assertEqual((state["state"], state["who"], state["ask"]), ("approval", "Claude", question))
        self.call("POST /v1/answer", {"id": 1, "yes": True})
        asks.join(PATIENCE)
        self.assertEqual(said, [{"answer": "yes"}])
        self.assertEqual(self.refused("POST /v1/answer", {"id": 1, "yes": True}), (422, "TOO_LATE", "this question is no longer open"))

    def test_news_of_the_service(self):
        self.begin()
        news = self.listen()
        self.hear(news, "state")
        self.stand.loop.call_soon_threadsafe(lambda: self.stand.control.tell("notice", title="Mail", text="Zoë"))
        self.assertEqual(self.hear(news, "notice"), {"title": "Mail", "text": "Zoë"})

    def test_the_picture(self):
        self.begin()
        image = np.asarray(Image.open(io.BytesIO(self.send("GET /v1/picture?width=666&format=png").read())).convert("RGB"), int)
        with contextlib.closing(Frames()) as frames:
            seen = frames.read().pixels[:, :, 2::-1].astype(int)
        self.assertLess(abs(image - seen).mean(), 0.5)
        self.assertGreater(abs(image - seen[:, :, ::-1]).mean(), 1)  # red and blue have not changed places

    def test_a_still_iphone_has_no_news(self):
        self.begin()
        number = self.backend.frame(-1, 0)
        self.assertGreater(number, 0)
        self.assertEqual(self.backend.frame(number, 0.3), number)  # new pictures have come, all of them alike
        self.stand.iphone._go("Settings")
        self.assertNotEqual(self.backend.frame(number, PATIENCE), number)


class Missing(Case):
    """MirrorHand itself or the iPhone may be missing, or come later."""

    def test_before_mirrorhand_runs_and_after(self):
        self.serve()
        status = self.call("GET /v1/status")
        self.assertEqual((status["state"], status["bluetooth"], status["touch"], status["phone"]),
                         ("offline", False, False, {"name": "", "model": "", "size": None, "picture": False, "fps": 0, "connect": False}))
        self.assertEqual(self.refused("POST /v1/pause")[:2], (422, "NOT_RUNNING"))
        self.assertEqual(self.refused("GET /v1/picture")[:2], (422, "NO_PICTURE"))
        self.assertEqual(self.call("PUT /v1/settings", {"sound": False})["sound"], False)
        self.assertEqual(self.call("GET /v1/sessions"), {"sessions": [], "ok": True})
        news = self.listen()
        for _ in range(2):  # it comes, goes and comes back
            with contextlib.closing(iphone()):
                self.hear(news, "state", lambda s: s["state"] == "ready" and s["phone"]["picture"])
            self.hear(news, "state", lambda s: s["state"] == "offline" and not s["phone"]["picture"])


class AtWork(Case):
    """An AI or a program of the person uses the iPhone over the API."""

    def test_it_looks_and_acts(self):
        self.begin()
        news = self.listen()
        seen = self.call("GET /v1/look?who=My%20agent")
        self.assertEqual(self.hear(news, "state", lambda s: s["state"] == "ai")["who"], "My agent")
        self.assertEqual((round(seen["height"]), "Settings" in seen["text"]), (1081, True))
        number = next(e["n"] for e in seen["elements"] if e["text"] == "Settings")
        answer = self.call("POST /v1/act", {"steps": f"tap {number}", "who": "My agent"})
        self.assertIn("Wi-Fi", answer["text"])
        self.assertEqual(self.stand.iphone.page, "Settings")

    def test_what_went_wrong(self):
        self.begin()
        status, code, detail = self.refused("POST /v1/act", {"steps": "open Settings; tap Nonsense"})
        self.assertEqual((status, code), (422, "NOT_FOUND"))
        self.assertTrue(detail.startswith("step 2 of 2 «tap Nonsense»: "), detail)
        self.assertEqual(self.refused("POST /v1/act", {"steps": "fly"})[:2], (422, "BAD_STEP"))

    def test_the_name_of_the_person_is_refused(self):
        """Behind it nobody would ask, hide anything or stop."""
        self.begin()
        for who in "human", " Human\n", "HUMAN", "Skill wifi", "Website test":  # nor a part of MirrorHand
            self.assertEqual(self.refused("POST /v1/act", {"steps": "home", "who": who})[:2], (422, "NOT_ALLOWED"))
        self.assertEqual(self.refused("GET /v1/look?who=human")[:2], (422, "NOT_ALLOWED"))
        self.assertEqual(self.stand.iphone.log, [])

    def test_sessions_are_recorded(self):
        self.begin()
        self.call("POST /v1/act", {"steps": "open Settings; tap Wi-Fi", "who": "My agent"})
        found, = self.call("GET /v1/sessions")["sessions"]
        self.assertEqual((found["who"], found["steps"], found["failed"]), (["My agent"], 2, 0))
        session = self.call(f"GET /v1/sessions/{found['id']}")
        self.assertEqual((session["id"], session["who"], [s["step"] for s in session["steps"]]),
                         (found["id"], ["My agent"], ["open Settings", "tap Wi-Fi"]))
        self.assertEqual((session["started"], session["title"]), (found["started"], found["title"]))
        self.assertAlmostEqual(session["seconds"], found["seconds"], delta=0.2)
        self.assertEqual(self.refused("GET /v1/sessions/nonsense")[:2], (422, "NO_SESSION"))

    def test_sessions_of_programs_that_have_gone_make_room(self):
        self.begin()
        for i in range(7):
            self.call(f"GET /v1/look?who=Agent%20{i}")
        self.assertEqual(list(self.backend._places), [f"Agent {i}" for i in range(3, 7)])
        self.assertEqual(self.backend._places["Agent 6"].users, 0)


class WithPrograms(Case):
    """In place of the AI programs of the person answer doubles. The real ones would use up the plan of a person."""

    def install(self, double, *names):
        self.records, programs = self.user / "record", self.user / "bin"
        for folder in self.records, programs:
            folder.mkdir()
        for name in names:
            (programs / f"{name}.cmd").write_text(f'@"{sys.executable}" "{double}" {name} %*\n', "utf-8")
        patch = mock.patch.dict(os.environ, {"PATH": f"{programs};{os.environ['SYSTEMROOT']}\\System32", "CHAT_RECORD": str(self.records),
                                             "ASK_RECORD": str(self.records / "asked"), "CLAUDE_CONFIG_DIR": str(self.user), "CODEX_HOME": str(self.user)})
        patch.start()
        self.addCleanup(patch.stop)


class Asking(WithPrograms):
    def test_a_question_about_the_screen(self):
        self.install(ROOT / "tests" / "ask_double.py", "claude", "codex")
        self.connect()
        self.stand.iphone._go("Settings")
        time.sleep(1)
        self.serve()
        news = self.listen()
        self.call("PUT /v1/settings", {"chat": {"ai": "codex"}})
        self.assertIn("Grüezi", self.call("POST /v1/ask", {"question": "What is this?", "region": [0, 100, 250, 300]})["text"])
        asked = json.loads((self.records / "asked").read_text("utf-8"))
        self.assertIn("What is this?", asked["text"] + str(asked["options"]))
        self.assertEqual((asked["options"].get("command"), asked["size"]), ("exec", [333, 267]))  # the one the person has chosen gets only this part
        self.call("POST /v1/pause")  # works while the person uses the iPhone, and shows no AI at work
        self.call("POST /v1/ask", {"question": "translate"})
        self.call("POST /v1/resume")
        states = [self.hear(news, "state", lambda s: s["paused"])]
        while states[-1]["paused"]:
            states.append(self.hear(news, "state"))
        self.assertEqual({s["who"] for s in states}, {""})

    def test_a_region_that_is_none(self):
        self.serve()
        self.assertEqual(self.refused("POST /v1/ask", {"question": "translate", "region": [1, 2]})[:2], (422, "BAD_REGION"))

    def test_without_a_program(self):
        self.install("")
        self.begin()
        self.assertEqual(self.refused("POST /v1/ask", {"question": "translate"})[:2], (422, "AI_NOT_INSTALLED"))


class Chatting(WithPrograms):
    """The person writes to their own AI program. In its place answers a double that speaks as Claude Code does, with the real MCP server."""

    def setUp(self):
        super().setUp()
        self.install(DOUBLE, "claude")

    def programs(self):
        """The numbers of the processes that were started."""
        return [json.loads(file.read_text("utf-8"))["pid"] for file in self.records.glob("*-claude-*.json")]

    def test_the_program_sees_the_iphone_and_answers(self):
        self.begin()
        self.assertEqual(self.call("GET /v1/chat"), {"ai": ["Claude"], "chosen": "Claude", "messages": [], "now": None, "ok": True})
        news, watching = self.listen(), self.listen()
        self.call("POST /v1/chat", {"text": "zoom"})
        first = self.hear(news, "chat")
        self.assertEqual(first, {"state": "thinking", "ai": "Claude", "text": "", "step": "", "what": ""})
        self.assertEqual(self.hear(news, "chat", lambda c: c["step"])["step"], "look")
        (self.records / "seen").touch()  # until then the double waits
        self.assertEqual(self.hear(watching, "state", lambda s: s["who"])["who"], "Claude")  # it reached the iPhone, over our MCP server
        done = self.hear(news, "chat", lambda c: c["state"] not in ("thinking", "working"))
        self.assertEqual(done, {"state": "done", "ai": "Claude", "text": "An icon.", "step": "", "what": ""})
        self.assertEqual(self.call("GET /v1/chat")["messages"], [{"who": "you", "text": "zoom"}, {"who": "ai", "text": "An icon."}])
        self.call("POST /v1/chat/new")
        self.assertEqual(self.hear(news, "chat"), {"state": "new", "ai": "", "text": "", "step": "", "what": ""})
        self.assertEqual(self.call("GET /v1/chat")["messages"], [])
        self.assertNotIn("An icon", str(self.backend.feed.__dict__))

    def test_stop_and_the_end(self):
        self.serve()
        news = self.listen()
        self.call("POST /v1/chat/prepare")
        until(self.programs)
        self.call("POST /v1/chat", {"text": "think", "ai": "claude"})
        self.hear(news, "chat", lambda c: c["state"] == "thinking")
        self.assertEqual(self.call("GET /v1/chat")["now"]["state"], "thinking")
        self.assertEqual(self.refused("POST /v1/chat", {"text": "more"})[:2], (422, "BUSY"))
        self.call("POST /v1/chat/stop")
        self.hear(news, "chat", lambda c: c["state"] == "stopped")
        self.assertEqual(self.refused("POST /v1/chat", {"text": "Hello", "ai": "codex"})[:2], (422, "AI_NOT_INSTALLED"))
        self.call("POST /v1/chat", {"text": "think"})
        until(lambda: len(self.programs()) == 2)
        self.backend.close()
        until(lambda: not [pid for pid in self.programs() if runs(pid)])


class Skilled(Case):
    """Flows that run without an AI, and how a person makes one by doing it."""

    WIFI = "---\nname: wifi\ndescription: Shows the Wi-Fi\n---\n\n# See the Wi-Fi\n\n- `{what}`: a word on the page\n\n```act\n" \
           "open Settings\ntap Wi-Fi\nexpect {what} t=3\n```\n"

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(skills, "BUNDLED", self.user / "starter")  # the ones that come with MirrorHand would only be in the way
        patch.start()
        self.addCleanup(patch.stop)

    def test_what_comes_with_mirrorhand(self):
        with mock.patch.object(skills, "BUNDLED", Path(skills.__file__).with_name("starter")):
            self.serve()
            found = {s["name"]: s for s in self.call("GET /v1/skills")["skills"]}
        self.assertEqual([s["bundled"] and s["does"] in ("reads", "writes") and s["problem"] for s in found.values()], [""] * len(found))
        self.assertEqual((found["weather-today"]["does"], found["new-note"]["does"]), ("reads", "writes"))

    def test_a_skill_from_its_file_to_its_end(self):
        self.begin()
        self.assertEqual(self.call("GET /v1/skills"), {"skills": [], "ok": True})
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI})
        about = {"name": "wifi", "title": "See the Wi-Fi", "description": "Shows the Wi-Fi", "inputs": {"what": "a word on the page"}, "steps": 3,
                 "problem": "", "draft": False, "bundled": False, "does": "", "checked": ""}
        self.assertEqual(self.call("GET /v1/skills")["skills"], [about])
        self.assertEqual(self.call("GET /v1/skills/wifi"), {**about, "text": self.WIFI, "ok": True})
        news = self.listen()
        done = self.call("POST /v1/skills/wifi/run", {"inputs": {"what": "Coffee"}})
        self.assertEqual(done, {"done": True, "text": done["text"], "fixes": [], "ok": True})
        self.assertEqual(self.stand.iphone.page, "Wi-Fi")
        self.assertEqual(self.hear(news, "state", lambda s: s["step"] == "tap")["who"], "Skill wifi")
        self.assertEqual(self.hear(news, "state", lambda s: s["state"] == "ready")["who"], "")  # at once, not after the pause of an AI
        self.assertEqual(self.call("GET /v1/sessions")["sessions"][0]["who"], ["Skill wifi"])
        self.call("DELETE /v1/skills/wifi")
        self.assertEqual(self.refused("GET /v1/skills/wifi")[:2], (422, "NO_SKILL"))

    def test_where_it_stopped(self):
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI})
        stopped = self.call("POST /v1/skills/wifi/run", {"inputs": {"what": "Nonsense", "start_at": "2"}})
        self.assertEqual([stopped[k] for k in ("done", "step", "of", "code", "sent")], [False, 2, 3, "NOT_FOUND", False], stopped)
        self.assertIn("start_at=2", stopped["text"])
        self.assertEqual(self.refused("POST /v1/skills/wifi/run")[:2], (422, "BAD_INPUT"))

    def test_files_that_cannot_run(self):
        self.serve()
        self.assertEqual(self.refused("PUT /v1/skills/new", {"text": self.WIFI.replace("tap Wi-Fi", "fly")})[:2], (422, "BAD_SKILL"))
        file = store.home() / "skills" / "odd" / "SKILL.md"
        file.parent.mkdir(parents=True)
        file.write_text("nothing", "utf-8")
        found, = self.call("GET /v1/skills")["skills"]
        self.assertEqual((found["name"], found["title"], found["steps"], bool(found["problem"])), ("odd", "odd", 0, True))

    def test_the_end_of_the_client_ends_the_run(self):
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI.replace("t=3", "t=60")})
        news = self.listen()
        client = self.ask("POST /v1/skills/wifi/run", {"inputs": {"what": "Nonsense"}})
        self.hear(news, "state", lambda s: s["step"] == "tap")
        self.hear(news, "state", lambda s: s["step"] == "look")
        time.sleep(1)
        began = time.monotonic()
        client.close()
        self.hear(news, "state", lambda s: s["state"] == "ready")
        self.assertLess(time.monotonic() - began, 20)

    def test_a_run_and_an_ai(self):
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI})
        with contextlib.closing(Link("Claude")) as claude:
            claude("activity", step="think")
            self.assertEqual(self.refused("POST /v1/skills/wifi/run", {"inputs": {"what": "Coffee"}})[:2], (422, "BUSY"))  # they would confuse each other
            claude("activity")
            self.stand.control.idle_pause, self.stand.control.used = 3600, -1e9
            with self.assertRaises(PhoneError) as refused:
                claude("activity", step="look")
            self.assertEqual(refused.exception.code, "HUMAN_IN_CONTROL")  # nobody was there for a long time
        self.call("POST /v1/resume")
        self.stand.control.used = -1e9
        self.assertTrue(self.call("POST /v1/skills/wifi/run", {"inputs": {"what": "Coffee"}})["done"])  # but the person has just started this

    def test_a_pause_at_the_moment_it_begins_stays(self):
        """The person presses it after MirrorHand has looked whether the iPhone is free."""
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI})
        with pressed_before(self.backend, "resume"):
            said = self.call("POST /v1/skills/wifi/run", {"inputs": {"what": "Coffee"}})
        self.assertEqual((said["done"], said.get("code")), (False, "HUMAN_IN_CONTROL"))
        self.assertTrue(self.call("GET /v1/status")["paused"])

    def test_a_touch_ends_even_a_run_that_only_waits(self):
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI.replace("t=3", "t=60")})
        news, said = self.listen(), []
        run = threading.Thread(target=lambda: said.append(self.call("POST /v1/skills/wifi/run", {"inputs": {"what": "Nonsense"}})))
        run.start()
        self.hear(news, "state", lambda s: s["step"] == "tap")
        self.hear(news, "state", lambda s: s["step"] == "look")
        time.sleep(1)
        person = Person(self.stand)
        self.addCleanup(person.link.close)
        person.finger("down", 250, 900)
        person.finger("up")
        run.join(PATIENCE)
        self.assertEqual([(s["done"], s["code"], s["step"]) for s in said], [(False, "HUMAN_IN_CONTROL", 3)])
        self.status(lambda s: s["state"] == "ready")  # and nobody waits for the person to let it go on

    def record(self, *places):
        """A person taps on these places, one after the other: [(place, page it leads to)]."""
        person = Person(self.stand)
        self.addCleanup(person.link.close)
        self.call("POST /v1/record/start")
        time.sleep(1)  # it begins with Home
        for place in places:
            person.tap(*place)
            time.sleep(0.7)  # an app shows an empty page at first

    def test_what_a_person_does_becomes_a_skill(self):
        self.begin()
        news = self.listen()
        self.record((SETTINGS, "Settings"), (WIFI, "Wi-Fi"))
        self.assertEqual(self.refused("POST /v1/record/start")[:2], (422, "BUSY"))
        self.assertAlmostEqual(self.hear(news, "state", lambda s: s["recording"])["recording"]["started"], time.time(), delta=60)
        draft = self.call("POST /v1/record/stop", {"name": "See the Wi-Fi", "description": "Shows it"})
        self.assertEqual([draft[k] for k in ("name", "title", "description", "steps", "draft")], ["see-the-wi-fi", "See the Wi-Fi", "Shows it", 2, True])
        self.assertIsNone(self.call("GET /v1/status")["recording"])
        text = draft["text"].replace("Shows it", "Shows the Wi-Fi")
        self.call("PUT /v1/skills/see-the-wi-fi", {"text": text})
        self.assertEqual(self.refused("PUT /v1/skills/see-the-wi-fi", {"text": text.replace("tap", "fly")})[:2], (422, "BAD_SKILL"))
        found, = self.call("GET /v1/skills")["skills"]
        self.assertEqual((found["description"], found["draft"]), ("Shows the Wi-Fi", True))
        self.assertFalse((store.home() / "skills").exists())
        self.assertTrue(self.call("POST /v1/skills/see-the-wi-fi/run")["done"])
        self.hear(news, "state", lambda s: s["who"] == "Skill see-the-wi-fi")
        found, = self.call("GET /v1/skills")["skills"]
        self.assertEqual((found["description"], found["draft"]), ("Shows the Wi-Fi", False))
        self.assertEqual(self.call("GET /v1/skills/see-the-wi-fi")["text"], text)

    def test_what_a_person_has_bought_is_not_bought_once_more(self):
        self.begin()
        self.record((SHOP, "Shop"), (BUY, None))
        self.call("POST /v1/record/stop", {"name": "Order"})
        self.stand.iphone.log.clear()
        stopped = self.call("POST /v1/skills/order/run")
        self.assertEqual((stopped["done"], stopped["code"], stopped["step"], stopped["sent"]), (False, "ONLY_ONCE", 2, False), stopped)
        self.assertNotIn(("tap", "Buy"), self.stand.iphone.log)
        self.assertFalse(self.call("GET /v1/skills/order")["draft"])  # what came before went well

    def test_a_draft_that_does_not_work_a_second_time(self):
        """It is kept: the person can try it again, change it or give up."""
        self.begin()
        self.record((SETTINGS, "Settings"), (WIFI, "Wi-Fi"))
        self.call("POST /v1/record/stop", {"name": "Wi-Fi"})
        self.stand.iphone.dead = True
        self.assertFalse(self.call("POST /v1/skills/wi-fi/run")["done"])
        self.assertTrue(self.call("GET /v1/skills/wi-fi")["draft"])
        self.call("POST /v1/record/start")
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "WI FI"})[:2], (422, "SKILL_EXISTS"))
        self.call("POST /v1/record/cancel")
        self.call("DELETE /v1/skills/wi-fi")
        self.assertEqual(self.refused("GET /v1/skills/wi-fi")[:2], (422, "NO_SKILL"))

    def test_a_recording_that_nobody_wants(self):
        self.begin()
        self.call("PUT /v1/skills/wifi", {"text": self.WIFI})
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "x"})[:2], (400, "BAD_REQUEST"))
        self.call("POST /v1/record/start")
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "WiFi"})[:2], (422, "SKILL_EXISTS"))
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "!"})[:2], (422, "BAD_SKILL"))
        self.assertIsNotNone(self.call("GET /v1/status")["recording"])  # the name was wrong, not the recording
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "Nothing"})[:2], (422, "BAD_SKILL"))
        self.assertIsNone(self.call("GET /v1/status")["recording"])
        self.call("POST /v1/record/start")
        self.call("POST /v1/record/cancel")
        self.call("POST /v1/record/cancel")
        self.assertIsNone(self.call("GET /v1/status")["recording"])

    def test_cancelled_while_its_texts_are_read(self):
        self.begin()
        self.record((SETTINGS, "Settings"))
        lesson = self.backend._lesson
        end = lesson.end
        lesson.end = lambda *name: (end(*name), self.call("POST /v1/record/cancel"))[0]
        self.assertEqual(self.refused("POST /v1/record/stop", {"name": "Wi-Fi"})[:2], (422, "STOPPED"))
        self.assertEqual(self.call("GET /v1/skills")["skills"], [])


class FilesAndClipboard(Case):
    """What a person wants of them, as the window asks for it. tests/test_exchange.py has all the rest."""

    def test_a_text_for_the_app_in_front(self):
        self.begin()
        self.stand.iphone._go("Notes")
        self.stand.iphone._focus()
        self.assertEqual(self.call("POST /v1/clipboard/to-phone", {"text": "milk"})["how"], "typed")
        self.assertEqual(self.stand.iphone.notes, "milk")
        self.status(lambda s: s["state"] == "ready")  # it does not count as an AI at work
        self.stand.iphone.focus = False
        self.assertEqual(self.refused("POST /v1/clipboard/to-phone", {"text": "bread"})[:2], (422, "NOT_TYPED"))  # no field is active

    def test_files_and_what_was_copied_there(self):
        self.begin()
        iphone, clipboard, file, other = Iphone(), [], self.user / "a.txt", self.user / "b.pdf"
        file.write_text("content"), other.write_text("content")
        self.backend.exchange._phones, self.backend.exchange.bridge.folder = lambda who: Hand(iphone, who), self.user / "Downloads"
        self.backend.exchange._put, self.backend.exchange._here = lambda *content: clipboard.append(content), Windows(clipboard)  # not that of this PC
        here = mock.patch.object(network, "at", return_value=network.Net("Wi-Fi", 0, category=network.PRIVATE))  # not the one of this PC
        with here, mock.patch.multiple(share, own_address=lambda: "127.0.0.1", LINGER=0.3), mock.patch.object(exchange, "language", return_value="de"):
            news = self.listen()
            self.hear(news, "state")
            self.assertEqual(self.call("POST /v1/share", {"files": [str(file)], "at": [250, 500]})["text"], "Jetzt auf dem iPhone sichern")
            self.assertEqual(iphone.page.web.ask("GET", "file/0")[2], b"content")
            self.assertEqual(self.hear(news, "share"), {"state": "running", "way": "to_phone", "done": 1, "name": "a.txt"})
            iphone.page.report("done")
            self.assertEqual(self.hear(news, "share")["state"], "done")
            self.assertEqual(self.call("POST /v1/clipboard/to-phone", {"files": [str(other)]})["how"], "page")
            iphone.page.report("done")
            self.assertEqual(self.hear(news, "share"), {"state": "done", "way": "to_phone", "done": 1, "name": "b.pdf"})
            iphone.text = "Grüsse"
            self.assertEqual(self.call("POST /v1/clipboard/from-phone", {}), {"text": "Grüsse", "files": [], "read": False, "public": False, "ok": True})
            self.assertEqual(self.hear(news, "received"), {"files": [], "text": True, "read": False})
            iphone.files = [("Bild.png", b"\x89PNG")]
            found, = self.call("POST /v1/clipboard/from-phone", {})["files"]
            self.assertEqual((Path(found).read_bytes(), clipboard), (b"\x89PNG", [("Grüsse", ()), ("Grüsse", (Path(found),))]))
        self.assertEqual(self.refused("POST /v1/clipboard/from-phone", {"quiet": True})[:2], (422, "NOT_QUIET"))
        self.assertEqual(self.refused("POST /v1/clipboard/to-phone", {})[:2], (400, "BAD_REQUEST"))
        self.assertEqual(self.refused("POST /v1/helper", {"prompt": "sweet?"})[:2], (422, "NO_HELPER"))
        self.backend.exchange._put = lambda *content: clipboard.append(content)
        width = self.stand.iphone.size[0]
        self.assertEqual(self.call("POST /v1/clipboard/from-screen", {"region": [0, 0, 250, 100]}), {"width": width // 2, "height": width // 5, "ok": True})
        self.assertEqual(clipboard[-1][2].size, (width // 2, width // 5))
        self.assertIn("text", self.call("POST /v1/clipboard/from-screen", {"region": [0, 0, 250, 100], "text": True}))
        self.assertEqual(self.refused("POST /v1/clipboard/from-screen", {"region": [0, 0, 1, 1]})[:2], (400, "BAD_REQUEST"))

    def test_cmd_c_on_the_iphone_is_enough(self):
        """The window sends only the keys, and the text is in the clipboard of this PC."""
        self.begin()
        iphone, clipboard = Iphone(), []
        page, text = marked_page(["Wir treffen uns beim grossen Baum neben der Kirche"], 0, 8)
        iphone.picture = over_the_air(page.picture)
        self.backend.exchange._phones = lambda who: Hand(iphone, who)
        self.backend.exchange._put, self.backend.exchange._here = lambda *content: clipboard.append(content), Windows(clipboard)
        news = self.listen()
        self.hear(news, "state")
        with contextlib.closing(Link(PERSON)) as window:
            window("keys", mods=8, down=[6])
            window("keys", mods=0, down=[])
        self.assertEqual(self.hear(news, "received"), {"files": [], "text": False, "read": True})
        self.assertEqual((clipboard, iphone.steps), ([(text, ())], []))

    def test_a_switch_without_any_effect_is_not_shown(self):
        self.serve()
        met("bluetooth", "a")
        self.assertEqual(self.call("GET /v1/settings")["notify"], {"pc": True})
        with mock.patch.object(Bridge, "works", staticmethod(lambda device: True)):
            self.assertEqual(self.call("PUT /v1/settings", {"notify": {"pc": False}})["notify"], {"phone": True, "pc": False})

    def test_a_button_starts_the_mirroring(self):
        """What it does then is a matter of test_connect.py."""
        self.begin()
        expected = []
        self.stand.control.more["expect"] = lambda _: expected.append(1)
        self.assertEqual(self.refused("POST /v1/connect")[:2], (200, None))  # the picture is there already
        self.assertEqual(self.refused("POST /v1/expect")[:2], (200, None))
        self.assertEqual(len(expected), 2)
        self.stand.iphone.locked = True  # sends nothing more
        time.sleep(0.2)
        self.stand.iphone.publisher.tell(state=WAITING)
        self.assertEqual(self.refused("POST /v1/connect")[:2], (422, "CONNECT_FAILED"))
        store.save("settings.json", {"auto_connect": True})  # otherwise what was learned is thrown away
        connect._note(met("bluetooth", "a")["id"], "somewhere", {"tile": [1, 1]})
        self.status(lambda s: s["phone"]["connect"])

    def test_an_ai_gets_the_picture_back_with_one_click_of_the_person(self):
        self.begin()
        iphone, by, answers = self.stand.iphone, [], []
        self.assertIn("mirrored already", self.call("POST /v1/act", {"steps": "connect", "who": "Claude"})["text"])

        def go(id, last, stop):
            with self.backend.connector._phone(stop) as phone:
                by.append(phone.link.who)
            iphone.locked = False
            self.status(lambda s: s["phone"]["picture"])
            return "", False

        def act(steps):
            answers.append(self.refused("POST /v1/act", {"steps": steps, "who": "Claude"}))

        def answered(yes):
            thread = threading.Thread(target=act, args=["connect"])
            thread.start()
            question = self.status(lambda s: s["ask"])["ask"]
            self.call("POST /v1/answer", {"id": question["id"], "yes": yes})
            thread.join(PATIENCE)
            return question

        self.call("POST /v1/act", {"steps": "home", "who": "Claude"})  # it has just been at work, so the iPhone still counts as taken
        iphone.locked = True
        time.sleep(0.2)
        iphone.publisher.tell(state=WAITING)
        status, code, detail = self.refused("POST /v1/act", {"steps": "connect", "who": "Claude"})
        self.assertEqual((status, code), (422, "CONNECT_FAILED"), "nothing has been learned, so nobody is asked")
        store.save("settings.json", {"auto_connect": True, "language": "en"})
        connect._note(met("bluetooth", "a")["id"], "somewhere", {"tile": [1, 1]})
        self.status(lambda s: s["phone"]["connect"])
        self.call("POST /v1/pause")
        text = self.call("POST /v1/act", {"steps": "status", "who": "Claude"})["text"]
        self.assertIn("Resume", text)
        self.assertNotIn("with: connect", text, "whoever has paused the AI is not asked")
        self.call("POST /v1/resume")
        with mock.patch.object(self.backend.connector, "_go", side_effect=go):
            self.assertIn("next: call act with: connect", self.call("POST /v1/act", {"steps": "status", "who": "Claude"})["text"])
            self.assertEqual(answered(False)["yes"], "Connect")
            self.assertEqual((answers.pop()[1], by), ("REFUSED", []))
            self.assertIn("Claude needs the picture", answered(True)["text"])
        self.assertEqual((answers.pop()[0], by), (200, ["MirrorHand"]))
        self.assertIsNone(self.call("GET /v1/status")["ask"])
        act("home")
        self.assertEqual(answers.pop()[0], 200, "nobody has to press Resume after that")

    def test_a_click_on_a_notification_opens_its_app(self):
        self.begin()
        news = self.listen()
        self.assertEqual(self.call("POST /v1/open", {"app": "Settings"}), {"text": "", "ok": True})
        self.assertEqual(self.stand.iphone.page, "Settings")
        self.assertEqual(self.hear(news, "state", lambda s: s["step"] == "open")["who"], "MirrorHand")
        self.status(lambda s: s["state"] == "ready")
        with mock.patch.object(drawn, "MORE", [*drawn.MORE, "tutti.ch"]):  # this name could be an address too
            self.call("POST /v1/open", {"app": "tutti.ch"})
            self.assertEqual(self.stand.iphone.page, "tutti.ch")
        self.assertEqual(self.refused("POST /v1/open", {"app": "Nowhere"})[:2], (422, "NOT_FOUND"))
        for nonsense in "", "x" * 101:
            self.assertEqual(self.refused("POST /v1/open", {"app": nonsense})[:2], (400, "BAD_REQUEST"))

    def test_an_ai_makes_way_for_that_click(self):
        self.begin()
        self.call("POST /v1/act", {"steps": "open Notes", "who": "Claude"})
        self.assertEqual(self.refused("POST /v1/open", {"app": 'Shop"; open "Clock'})[:2], (422, "NOT_FOUND"))  # a name, whatever stands in it
        self.call("POST /v1/open", {"app": "Shop"})
        self.assertEqual(self.stand.iphone.page, "Shop")
        self.status(lambda s: s["paused"] and s["state"] == "human")  # until the person lets it go on
        self.call("POST /v1/resume")
        self.call("POST /v1/act", {"steps": "home", "who": "Claude"})

    def test_without_a_picture_that_click_starts_the_mirroring_first(self):
        self.begin()
        order = []
        with mock.patch.object(self.backend.connector, "connect", side_effect=lambda stop: order.append(self.stand.iphone.page)):
            self.call("POST /v1/open", {"app": "Settings"})
        self.assertEqual((order, self.stand.iphone.page), (["Home"], "Settings"))
        with mock.patch.object(self.backend.connector, "connect", side_effect=PhoneError("CONNECT_FAILED", "it is locked")):
            self.assertEqual(self.refused("POST /v1/open", {"app": "Notes"})[:2], (422, "CONNECT_FAILED"))
        self.assertEqual(self.stand.iphone.page, "Settings")

    def test_the_iphone_comes_home(self):
        """When that is, is a matter of test_connect.py."""
        self.begin()
        news = self.listen()
        self.hear(news, "state")
        words = ("en", True, "Your iPhone is here", "Connect"), ("en", False, "", ""), ("de", True, "Dein iPhone ist da", "Verbinden")
        for language, on, title, button in words:
            store.save("settings.json", {"language": language, "notify": {"pc": on}})
            self.backend.connector._greet()
            if on:
                told = self.hear(news, "message")
                self.assertEqual((told["tag"], told["title"], told["button"], told["does"]), ("connected", title, button, "connect"))
                self.assertEqual(self.call(f"POST /v1/messages/{told['id']}/shown"), {"ok": True})

    def test_a_message_counts_as_told_when_a_window_has_shown_it(self):
        self.begin()
        news, wifi = self.listen(), network.Net("Wi-Fi", 0, category=network.PUBLIC, id="6f1c2d3e-0000-4000-8000-000000000001")
        with mock.patch.object(network, "at", return_value=wifi):
            self.backend.exchange._in_public()
        told = self.hear(news, "message")
        self.assertEqual((told["tag"], network.kept("told")), ("public", []))
        self.assertEqual(self.call(f"POST /v1/messages/{told['id']}/shown"), {"ok": True})
        self.assertEqual(network.kept("told"), [wifi.id])

    def test_who_connects_it_again_hears_that_it_comes_and_goes(self):
        self.begin()
        until(lambda: self.backend.connector._here)
        self.stand.loop.call_soon_threadsafe(self.stand.control.set_connected, False)
        until(lambda: not self.backend.connector._here)

    def test_the_shortcut_hears_of_the_iphone_that_is_near(self):
        self.connect()
        device, came = met("bluetooth", "a"), []
        with mock.patch.object(Bridge, "came", lambda bridge, id: came.append(id)):
            self.serve()
            until(lambda: came)
        self.assertEqual(set(came), {device["id"]})
        gone = threading.Event()
        with mock.patch.object(Bridge, "left", lambda bridge: gone.set()):
            self.stand.loop.call_soon_threadsafe(self.stand.control.set_connected, False)
            self.assertTrue(gone.wait(PATIENCE))


class Planned(Case):
    """Skills that run by themselves. tests/test_schedule.py has the clock and the file."""

    def plan(self, **more):
        self.call("PUT /v1/skills/wifi", {"text": Skilled.WIFI})
        return self.call("POST /v1/schedule", {"skill": "wifi", "inputs": {"what": "Wi-Fi"}, "every": 60, **more})["schedule"][-1]

    def past(self, true):
        """The newest line of the history as soon as it is like that."""
        return until(lambda: (lines := self.call("GET /v1/schedule")["history"]) and true(lines[0]) and lines[0])

    @staticmethod
    def due():
        """As if the hour was over."""
        plan = store.load("schedule.json")
        for entry in plan["entries"]:
            entry["since"] -= 3600
        store.save("schedule.json", plan)

    def test_it_begins_when_nobody_uses_the_iphone(self):
        with mock.patch.object(schedule, "LOOK", 0.1), mock.patch.object(backend, "STILL", 0.5):
            self.begin()
            entry = self.plan()
            self.assertEqual((entry["skill"], entry["on"], entry["last"]), ("wifi", True, None))
            self.assertAlmostEqual(entry["next"], time.time() + 3600, delta=60)
            self.call("POST /v1/pause")
            self.due()
            time.sleep(1)
            self.assertEqual((self.call("GET /v1/schedule")["history"], self.stand.iphone.page), ([], "Home"))
            self.call("POST /v1/resume")
            line = self.past(lambda line: line["code"] != "RUNNING")
        self.assertEqual((line["code"], line["skill"], line["times"], self.stand.iphone.page), ("", "wifi", 1, "Wi-Fi"), line)
        self.assertEqual(self.call("GET /v1/schedule")["schedule"][0]["last"], line)

    def test_why_it_does_not_begin(self):
        self.serve()
        self.assertEqual(self.backend._in_use(), "no iPhone is connected")
        self.connect()
        self.status(lambda s: s["phone"]["picture"] and s["bluetooth"])
        self.assertIn("something is moving", self.backend._in_use())
        with mock.patch.object(backend, "STILL", 0):
            self.assertEqual(self.backend._in_use(), "")
            for news, why in (({"state": "ai", "who": "Claude"}, "Claude is using it"), ({"state": "human", "paused": True}, "it is paused"),
                              ({"recording": {"started": 1}}, "a recording is running"),
                              ({"extend": {"step": "live"}, "paused": True}, "it is a screen of this PC now"), ({"extend": {"step": "live"}}, ""),  # an iPad is
                              ({"extend": {"step": "off", "problem": "gone"}}, ""), ({"phone": {"picture": False}}, "no iPhone is mirrored, or it is locked")):
                with mock.patch.object(self.backend, "_now", {**self.backend._now, **news}):
                    self.assertEqual(self.backend._in_use(), why)

    def test_the_plan(self):
        self.serve()
        entry = self.plan(days=["fri", "mon"])
        self.assertEqual((entry["days"], entry["at"], entry["every"]), (["mon", "fri"], "", 60))
        self.assertNotIn("since", entry)
        path = f"/v1/schedule/{entry['id']}"
        changed, = self.call(f"PUT {path}", {"at": "07:30", "every": 0})["schedule"]
        self.assertEqual((changed["at"], changed["every"], changed["days"], changed["inputs"]), ("07:30", 0, ["mon", "fri"], {"what": "Wi-Fi"}))
        self.assertIsNone(self.call(f"PUT {path}", {"on": False})["schedule"][0]["next"])
        self.assertEqual(self.refused(f"PUT {path}", {"since": 0})[:2], (400, "BAD_REQUEST"))
        self.assertEqual(self.refused(f"PUT {path}", {"at": "25:00"})[:2], (422, "BAD_SCHEDULE"))
        self.assertEqual(self.refused("PUT /v1/schedule/other", {"on": True})[:2], (422, "NO_SCHEDULE"))
        self.assertEqual(self.refused("POST /v1/schedule", {"skill": "none", "at": "07:30"})[:2], (422, "NO_SKILL"))
        self.assertEqual(self.call(f"DELETE {path}")["schedule"], [])
        self.plan()
        self.call("DELETE /v1/skills/wifi")
        self.assertEqual(self.call("GET /v1/schedule")["schedule"], [])


class Tested(Case):
    """A website, the connection, and what goes into a report."""

    def test_a_website_twice(self):
        """How a page is tested is a matter of test_site.py. Here: what the client gets, and what the person sees meanwhile."""
        self.begin()
        news, wrong = self.listen(), [site.Finding("target", "header", "#menu", "20 × 20 px"), site.Finding("contrast", "footer", "a", "2.8 «Imprint»")]

        def check(url, phone, checks, say, language):
            say("The page opens")
            phone.do(parse("home")[0])
            return site.Findings(url or "http://localhost:1/", tuple(wrong), areas={("/", "light"): {}}, size=(390, 664))

        with mock.patch.object(site, "check", check):
            first = self.call("POST /v1/site", {"url": "http://localhost:1/", "checks": ["layout"]})
            self.assertEqual(self.hear(news, "state", lambda s: s["site"])["site"], {"url": "http://localhost:1/", "text": "The page opens"})
            self.assertEqual(self.hear(news, "state", lambda s: s["who"])["who"], "Website test")
            self.hear(news, "state", lambda s: not s["site"])
            self.assertEqual([(f["kind"], f["selector"]) for f in first["findings"]], [("target", "#menu"), ("contrast", "a")])
            self.assertEqual((first["url"], first["since"], first["overview"]["footer"]), ("http://localhost:1/", None, "hard to read"))
            self.assertIn("#menu", first["text"])
            wrong.pop()
            self.assertIsNone(self.call("POST /v1/site", {"url": "http://localhost:2/"})["since"])  # another one
            again = self.call("POST /v1/site")
            for port in range(3, 7):
                self.call("POST /v1/site", {"url": f"http://localhost:{port}/"})
        self.assertEqual([[f["kind"] for f in again["since"][k]] for k in ("fixed", "new", "left", "untested")], [["contrast"], [], ["target"], []])
        self.assertNotIn("http://localhost:1/", self.backend._tests)  # each holds many pictures

    def test_nobody_waits_for_the_website_any_more(self):
        self.begin()
        news, ended = self.listen(), []

        def check(url, phone, checks, say, language):
            try:
                while True:  # in a part without steps on the iPhone
                    say("Measures the page")
                    time.sleep(0.02)
            except PhoneError as e:
                ended.append(e.code)
                raise

        with mock.patch.object(site, "check", check):
            client = self.ask("POST /v1/site", {"url": "http://localhost:1/"})
            self.hear(news, "state", lambda s: s["site"])
            client.close()
            self.hear(news, "state", lambda s: not s["site"])
        self.assertEqual(ended, ["STOPPED"])

    def test_a_website_that_cannot_be_tested(self):
        self.begin()
        self.assertEqual(self.refused("POST /v1/site", {"url": "http://localhost:1/", "checks": ["taste"]})[:2], (422, "BAD_STEP"))
        self.assertIsNone(self.call("GET /v1/status")["site"])
        with mock.patch.object(site, "servers", return_value=[site.Server("http://localhost:5173/", "Shop", "node.exe")]):
            self.assertEqual(self.call("GET /v1/site")["sites"], [{"url": "http://localhost:5173/", "title": "Shop", "program": "node.exe"}])

    def test_the_doctor(self):
        self.begin()
        hung_up, read = [], {**healthy(), "service": {**healthy()["service"], "receiver": "it hangs"}}
        self.stand.control.more["disconnect"] = lambda _: hung_up.append(1)
        self.backend._doctor._readers = {name: (lambda value=value: value) for name, value in read.items()}
        found = {c["id"]: c for c in self.call("GET /v1/doctor")["checks"]}
        self.assertEqual((found["windows"]["ok"], found["windows"]["state"]), (True, "ok"))
        for language, title in ("de", "Empfänger"), ("en", "Receiver"):
            self.call("PUT /v1/settings", {"language": language})
            self.assertEqual({c["id"]: c["title"] for c in self.call("GET /v1/doctor")["checks"]}["receiver"], title)
        self.assertEqual(self.refused("POST /v1/doctor/nonsense/fix")[:2], (422, "NO_CHECK"))
        done = self.call("POST /v1/doctor/windows/fix")
        self.assertEqual((done["fixed"], done["failed"]), ([], ""))
        self.backend._doctor._repairs["receiver"](None)
        self.assertEqual(hung_up, [1])

    def test_the_connection(self):
        with mock.patch("tests.stand.IPhone", Sick):  # it is not sick here, but it has the button that empties the search
            self.begin()
        found = self.call("POST /v1/doctor/try")
        self.assertEqual([(c["id"], c["state"]) for c in found["checks"] if c["state"] != "ok"], [("layout", "skipped")], found)  # it is not in the list
        self.assertGreater(found["delay_ms"], 0)
        self.assertEqual((found["done"], found["causes"], found["code"]), (True, [], ""))
        self.status(lambda s: s["state"] == "ready")
        self.call("POST /v1/pause")  # the person tests, and an AI that waits must not go on meanwhile
        id, control = met("bluetooth", "a")["id"], self.stand.control
        self.call(f"PUT /v1/devices/{id}", {"layout": "de"})
        control.more["settings"] = lambda _: setattr(control.hands, "layout", devices.active()["layout"])  # as the service does it
        self.assertEqual({c["state"] for c in self.call("POST /v1/doctor/try")["checks"]}, {"ok"})
        self.assertEqual([(d["id"], d["layout"]) for d in self.call("GET /v1/devices")["devices"]], [(id, "ch")])  # it has found that out
        self.assertEqual(control.hands.layout, "ch")
        self.assertTrue(self.call("GET /v1/status")["paused"])

    def test_a_report_and_a_replay(self):
        self.begin()
        self.call("POST /v1/act", {"steps": "open Settings; tap Wi-Fi", "who": "Claude"})
        made = self.call("POST /v1/report", {"title": "Oops"})
        self.assertEqual((made["title"], made["files"]), ("Oops", ["screen.png"]))
        self.assertIn("Oops", made["text"])
        folder = store.home() / "reports" / made["id"]
        self.assertEqual((folder / "report.md").read_text("utf-8"), made["text"])
        with mock.patch.object(os, "startfile") as show:
            self.call(f"POST /v1/report/{made['id']}/show")
            self.assertEqual(self.refused("POST /v1/report/other/show")[:2], (400, "BAD_REQUEST"))
        show.assert_called_once_with(folder)
        session = self.call("GET /v1/sessions")["sessions"][0]["id"]
        self.stand.iphone.publisher.tell(state=0)  # gone: then the report is about what the journal has
        self.assertEqual(self.call("POST /v1/report", {"session": session})["files"], ["screen.png"])
        self.assertEqual(self.call("POST /v1/report")["files"], ["screen.png"])
        for request in f"GET /v1/sessions/{session}/replay", f"GET /v1/sessions/{session}/replay?reference={session}":
            answer = self.send(request)
            self.assertEqual((answer.status, answer.headers["Content-Type"]), (200, "text/html; charset=utf-8"))
            self.assertIn(b"Wi-Fi", answer.read())
        self.assertEqual(self.refused("GET /v1/sessions/none/replay")[:2], (422, "NO_SESSION"))


class Updated(Case):
    """What the person sees, and what must not happen. tests/test_update.py has the way from GitHub to the installer."""

    NEW = update.Release("9.9.9", 20_000_000, "0" * 64)

    def setUp(self):
        super().setUp()
        self.serve()
        self.started, self.news = [], self.listen()
        for patch in (mock.patch.multiple(update, look=lambda: self.NEW, start=lambda *given: self.started.append(given)),
                      mock.patch.object(settings, "installed", return_value=mock.Mock())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_loads_and_starts(self):
        def fetch(release, progress):
            progress(0.504)
            self.hear(self.news, "state", lambda s: s["update"] == 0.5)
            self.assertEqual(self.refused("POST /v1/update/install")[:2], (422, "BUSY"))
            return Path("setup.exe")

        self.assertEqual(self.refused("POST /v1/update/install")[:2], (422, "UPDATE_FAILED"))  # the person has not seen any yet
        self.assertEqual(self.call("POST /v1/update/check"), {"version": "9.9.9", "size": 20_000_000, "ok": True})
        with mock.patch.object(update, "fetch", fetch):
            self.call("POST /v1/update/install")
        self.hear(self.news, "state", lambda s: s["update"] is None)
        self.assertEqual(self.started, [(Path("setup.exe"), self.NEW)])

    def test_cancelled(self):
        def fetch(release, progress):
            while True:
                progress(0.1)
                time.sleep(0.02)

        self.call("POST /v1/update/check")
        with mock.patch.object(update, "fetch", fetch):
            client = self.ask("POST /v1/update/install")
            self.hear(self.news, "state", lambda s: s["update"])
            client.close()
            self.hear(self.news, "state", lambda s: s["update"] is None)
        self.assertEqual(self.started, [])

    def test_nothing_to_install(self):
        self.call("POST /v1/update/check")
        with mock.patch.object(settings, "installed", return_value=None):  # it runs from its source code
            self.assertEqual(self.refused("POST /v1/update/install")[:2], (422, "UPDATE_FAILED"))
        with mock.patch.object(update, "look", return_value=None):
            self.assertEqual(self.call("POST /v1/update/check"), {"version": "", "size": 0, "ok": True})
        self.assertEqual(self.refused("POST /v1/update/install")[:2], (422, "UPDATE_FAILED"))


class PcOnTheIphone(Case):
    """What an AI may do meanwhile. tests/test_extend.py has the page, Edge and the desktop, for which doubles stand here."""

    def setUp(self):
        super().setUp()
        self.begin()
        self.phone, Cast.all, Cast.problem = Safari(), [], None
        for what, names in ((desktop, {"sources": lambda: [DESKTOP], "placement": lambda source: None, "to_front": lambda source: None,
                                       "Key": lambda stop: mock.Mock(NAME="Ctrl+Alt+Esc", works=True)}),
                            (share, {"OPEN_TIME": 0.3}), (extend, {"TICK": 0.01, "LINGER": 0.05}), (backend, {"OFFERED": True})):
            patch = mock.patch.multiple(what, **names)
            patch.start()
            self.addCleanup(patch.stop)
        self.backend._extend = extend.Extend(self.with_phone, self.backend._extended, host="127.0.0.1", cast=Cast, hands=Fingers)
        self.addCleanup(self.backend._extend.stop)

    @contextlib.contextmanager
    def with_phone(self, stop=None):
        yield self.phone

    def ai(self):
        """What an AI gets to hear that wants to press a key."""
        with contextlib.closing(Link("Claude")) as link:
            try:
                link("key", combo="a")
            except PhoneError as e:
                return e.code
            return ""

    def test_no_ai_touches_the_iphone_while_its_fingers_reach_this_pc(self):
        self.assertEqual([s["name"] for s in self.call("GET /v1/extend/sources")["sources"]], ["Entire screen"])
        self.assertEqual(self.ai(), "")
        self.assertEqual(self.call("POST /v1/extend/start")["step"], "asks")
        self.assertEqual((self.ai(), self.backend._in_use()), ("HUMAN_IN_CONTROL", "it is a screen of this PC now"))
        self.assertTrue(self.call("POST /v1/extend/allow", {"control": True})["control"])
        self.assertTrue(self.call("GET /v1/status")["extend"]["control"])
        self.call("POST /v1/resume")  # the person lets it go on all the same
        self.status(lambda s: not s["extend"]["control"])
        self.assertEqual(self.ai(), "")
        self.assertTrue(self.call("POST /v1/extend/control", {"on": True})["control"])
        self.assertEqual(self.ai(), "HUMAN_IN_CONTROL")
        self.call("POST /v1/extend/stop")
        self.status(lambda s: s["extend"]["step"] == "off" and not s["paused"])
        self.assertEqual(self.ai(), "")

    def test_an_ipad_is_in_the_way_only_with_its_fingers(self):
        opened = self.call("POST /v1/extend/start", {"by_hand": True})
        self.assertEqual((opened["step"], len(opened["code"])), ("opening", 37))
        Page(opened["address"], None)  # the person opens it there
        self.status(lambda s: s["extend"]["step"] == "asks")
        self.assertEqual(self.ai(), "")
        self.call("POST /v1/extend/allow", {"control": True})
        self.assertEqual(self.ai(), "HUMAN_IN_CONTROL")
        self.call("POST /v1/extend/stop")
        self.assertEqual(self.ai(), "")

    def test_the_ai_goes_on_at_the_same_moment(self):
        self.call("POST /v1/extend/start")
        self.call("POST /v1/extend/allow")
        control = self.backend._extend.control
        with mock.patch.object(self.backend._extend, "control", lambda on: (on and self.backend.resume(), control(on))):
            self.assertFalse(self.call("POST /v1/extend/control", {"on": True})["control"])

    def test_nobody_can_keep_the_ai_out(self):
        with mock.patch.object(self.backend, "_order", side_effect=PhoneError("NOT_RUNNING", "MirrorHand is not running")):
            self.assertEqual(self.refused("POST /v1/extend/start")[:2], (422, "NOT_RUNNING"))
        self.assertEqual(self.call("GET /v1/status")["extend"]["step"], "off")

    def test_no_window_offers_it_before_it_has_worked_on_an_iphone(self):
        with mock.patch.object(backend, "OFFERED", False):
            self.assertIsNone(self.call("GET /v1/status")["extend"])
            self.assertEqual(self.call("POST /v1/extend/start")["step"], "asks")
            self.assertEqual(self.call("GET /v1/status")["extend"]["step"], "asks")
            self.call("POST /v1/extend/stop")
            self.assertIsNone(self.call("GET /v1/status")["extend"])

    def test_who_was_paused_before_stays_paused(self):
        self.call("POST /v1/pause")
        self.call("POST /v1/extend/start")
        self.call("POST /v1/extend/allow")
        self.phone.page.say("leave")  # the person ends it on the iPhone
        self.status(lambda s: s["extend"]["step"] == "off")
        self.assertEqual(self.ai(), "HUMAN_IN_CONTROL")

    def test_the_devices_are_forgotten(self):
        self.call("POST /v1/extend/start")
        self.call("POST /v1/extend/allow")
        self.assertTrue(self.call("GET /v1/extend/sources")["remembered"])
        self.assertEqual(self.call("POST /v1/extend/forget")["step"], "off")
        self.assertFalse(self.call("GET /v1/extend/sources")["remembered"])
        self.assertEqual(self.ai(), "")

    def test_a_pause_of_the_person_stays_whenever_it_comes(self):
        with pressed_before(self.backend, "pause"):  # just before it begins
            self.call("POST /v1/extend/start")
        self.call("POST /v1/extend/stop")
        self.assertEqual(self.ai(), "HUMAN_IN_CONTROL")
        self.call("POST /v1/resume")
        self.call("POST /v1/extend/start")
        self.call("POST /v1/resume")
        self.assertEqual(self.ai(), "")
        self.call("POST /v1/pause")  # while it runs
        self.call("POST /v1/extend/stop")
        self.assertEqual(self.ai(), "HUMAN_IN_CONTROL")

    def test_it_does_not_come_or_is_over(self):
        self.phone.loads = False
        self.assertEqual(self.refused("POST /v1/extend/start")[:2], (422, "PAGE_NOT_OPENED"))
        for request, body in ("allow", {"control": True}), ("control", {"on": True}):
            self.assertEqual(self.refused(f"POST /v1/extend/{request}", body)[:2], (422, "EXTEND_OFF"))
        self.assertEqual(self.ai(), "")


class Settled(Case):
    """Settings, iPhones and AI programs of this PC. No iPhone has to be there."""

    def test_settings(self):
        self.serve()
        now = self.call("GET /v1/settings")
        self.assertEqual((now["picture"], "brightness" in now), (1440, False))  # a switch without effect would be a lie
        found = self.call("PUT /v1/settings", {"picture": 1080, "approvals": {"pay": "never"}})
        self.assertEqual((found["picture"], found["approvals"]["pay"]), (1080, "never"))
        self.assertEqual(self.refused("PUT /v1/settings", {"picture": 1}), (400, "BAD_REQUEST", "«picture» must be one of 1080, 1440, 1800"))
        self.assertEqual(self.call("GET /v1/settings"), found)

    def test_the_service_learns_about_a_change(self):
        heard = threading.Event()
        self.connect()
        self.stand.control.more["settings"] = lambda msg: heard.set()
        self.serve()
        self.call("PUT /v1/settings", {"idle_pause": 10})
        self.assertTrue(heard.is_set())
        heard.clear()
        id = met("bluetooth", "a")["id"]
        self.call(f"PUT /v1/devices/{id}", {"layout": "de"})
        self.assertTrue(heard.is_set())

    def test_iphones(self):
        self.serve()
        self.call("PUT /v1/settings", {"language": "en"})
        first, second = met("airplay", "a", "One", "iPhone14,8"), met("airplay", "b", "Two")
        self.call(f"PUT /v1/devices/{first['id']}", {"active": True})
        found = self.call("GET /v1/devices")
        self.assertEqual(([d["name"] for d in found["devices"]], [d["active"] for d in found["devices"]]), (["One", "Two"], [True, False]))
        self.assertEqual((found["layouts"][0], len(found["layouts"])), ({"id": "ch", "name": "Swiss German"}, len(devices.LAYOUTS)))
        self.assertEqual(self.call(f"PUT /v1/devices/{second['id']}", {"layout": "us", "active": True})["layout"], "us")
        self.assertEqual(self.refused(f"PUT /v1/devices/{second['id']}", {"layout": "xx"})[:2], (422, "BAD_DEVICE"))
        self.call(f"DELETE /v1/devices/{first['id']}")
        self.call("PUT /v1/settings", {"language": "de"})
        found = self.call("GET /v1/devices")
        self.assertEqual(([d["name"] for d in found["devices"]], found["layouts"][0]["name"]), (["Two"], "Deutsch (Schweiz)"))
        until(lambda: self.call("GET /v1/status")["phone"]["name"] == "Two")

    def test_ai_programs(self):
        file = self.user / ".codex" / "config.toml"
        file.parent.mkdir()
        file.write_text("# mine\n", "utf-8")
        self.serve()

        def codex(content):
            found = next(c for c in content["clients"] if c["id"] == "codex")
            return found["installed"], found["connected"], found["outdated"], found["problem"]

        self.assertEqual(codex(self.call("GET /v1/clients")), (True, False, False, ""))
        self.assertEqual(codex(self.call("POST /v1/clients/codex/connect")), (True, True, False, ""))
        self.assertIn("mcp_server.py", file.read_text("utf-8"))
        self.assertEqual(codex(self.call("POST /v1/clients/codex/disconnect")), (True, False, False, ""))
        self.assertEqual(file.read_text("utf-8").strip(), "# mine")
        self.assertEqual(self.refused("POST /v1/clients/nonsense/connect")[:2], (422, "NO_CLIENT"))


class Written(Case):
    """Messages and contacts. The iPhone that gives them is tests/map_double.py, and nothing here opens Bluetooth."""

    def setUp(self):
        super().setUp()
        self.other = Correspondent()
        self.addCleanup(self.other.leave)
        for patch in (mock.patch.object(backend, "Consent", lambda *given: consent.Consent(*given, self.other)),
                      mock.patch("mirrorhand.contacts.POLL", 0.02), mock.patch("mirrorhand.messages.POLL", 0.02)):
            patch.start()
            self.addCleanup(patch.stop)

    def begin(self):
        super().begin()
        asyncio.run_coroutine_threadsafe(self.stand.control.watch_over(), self.stand.loop)  # as in the service: it takes back forgotten questions
        met("bluetooth", OTHER)  # as a keyboard it has another address than for messages
        known(self, ("BTHLE", OTHER, "{00000001-1111-2222-3333-00805f9b34fb}"), ("BTHENUM", ADDRESS, "{00000001-1111-2222-3333-00805f9b34fb}"))
        self.call(f"PUT /v1/devices/{devices.known()[-1]['id']}", {"active": True})
        self.call("PUT /v1/settings", {"messages": True, "language": "en"})
        self.status(lambda s: s["messages"]["state"] == "ready")

    def test_off_until_the_person_wants_it(self):
        super().begin()
        off = {"state": "off", "problem": ""}
        state = self.call("GET /v1/status")
        self.assertEqual((state["messages"], state["contacts"]), ({**off, "unread": 0}, {**off, "count": 0}))
        for request, body in ("messages/read", {}), ("messages/send", {"to": ["117"], "text": "x"}), ("contacts", {}):
            self.assertEqual(self.refused(f"POST /v1/{request}", {**body, "person": True})[:2], (422, "SWITCHED_OFF"))
        self.assertEqual(self.other.asked, [])

    def test_the_person_reads_and_answers(self):
        self.begin()
        news = self.listen()
        until(lambda: self.other.news)
        self.other.put("Zoë", "+41790000003", "Are you there?")
        told = self.hear(news, "messages", lambda m: m["change"] == "new")
        self.assertEqual(self.hear(news, "state", lambda s: s["messages"]["unread"])["messages"], {"state": "ready", "problem": "", "unread": 1})
        talk = until(lambda: (t := self.call("POST /v1/messages/read", {"id": told["id"], "person": True})["conversations"][0])["messages"][0]["whole"] and t)
        self.assertEqual((talk["name"], talk["numbers"], talk["messages"][0]["text"]), ("Zoë", ["+41790000003"], "Are you there?"))
        sent = self.call("POST /v1/messages/send", {"to": [talk["id"]], "text": "Yes", "person": True})
        self.assertEqual(sent, {"id": talk["id"], "state": "sent", "ok": True})
        self.call("POST /v1/messages/seen", {"id": talk["id"], "person": True})
        self.status(lambda s: not s["messages"]["unread"])
        self.call("PUT /v1/settings", {"messages": False})
        self.assertEqual(self.call("GET /v1/status")["messages"]["state"], "off")  # at once

    def test_the_person_decides_what_an_ai_gets(self):
        self.begin()
        self.other.put("Zoë", "+41790000003", "Are you there?")
        self.status(lambda s: s["messages"]["unread"])
        for yes in True, False:
            asks = self.ask("POST /v1/messages/read", {"who": "Claude"})
            question = self.status(lambda s: s["ask"])["ask"]
            self.assertIn("Claude wants to read", question["text"])
            self.call("POST /v1/answer", {"id": question["id"], "yes": yes})
            answer = json.loads(asks.getresponse().read())
            self.assertEqual("conversations" in answer, yes)
            self.assertNotIn("0000003", json.dumps(answer))
        self.assertEqual(answer["code"], "REFUSED")
        self.assertEqual(self.refused("POST /v1/messages/send", {"to": ["117"], "text": "x"})[1], "NOT_SHOWN")  # no window here shows all of it
        asks = self.ask("POST /v1/contacts", {"who": "Claude"})
        self.assertEqual(json.loads(asks.getresponse().read())["code"], "SWITCHED_OFF")
        asks = self.ask("POST /v1/messages/read", {"who": "Claude"})
        self.status(lambda s: s["ask"])
        asks.close()
        start = time.monotonic()
        self.status(lambda s: not s["ask"])
        self.assertLess(time.monotonic() - start, 30)  # not only after the 60 s that the person has
        self.assertEqual(self.other.sent, [])


class Process(Case):
    """As the service starts it."""

    def test_it_answers_and_ends_with_its_input(self):
        patience = mock.patch.object(service, "GOODBYE", PATIENCE)  # on a busy PC the end takes longer than a person would wait
        patience.start()
        self.addCleanup(patience.stop)
        self.connect()
        helper = service.Backend()
        self.addCleanup(helper.stop)
        helper.start()
        entry = until(lambda: helper.process and (store.load("api.json") or helper.process.poll() is not None))
        self.assertIsInstance(entry, dict, helper.problem)
        self.server = types.SimpleNamespace(port=entry["port"], token=entry["token"])
        self.assertEqual(self.status(lambda s: s["phone"]["picture"])["phone"]["name"], "Test phone")
        self.assertEqual(helper.problem, "")
        news = self.listen()
        self.hear(news, "state")
        helper.stop()
        self.assertEqual(helper.process.returncode, 0)
        self.assertIsNone(store.load("api.json"))
        self.assertEqual(list(news), [])

    def test_a_mistake_is_noted_without_its_words(self):
        code = ("import threading; from mirrorhand import backend\n"
                "def secret(): raise ValueError('the password is 1234')\n"
                "def start(self): threading.Thread(target=secret).start(); secret()\n"
                "backend.Backend.start = start; backend.main()")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=PATIENCE)
        log = (store.home() / "backend.log").read_text("utf-8")
        self.assertEqual((done.returncode, log.count("ValueError")), (1, 2), done)
        self.assertRegex(done.stdout + done.stderr, r"^ValueError in <string>, line 2\s*$")
        self.assertNotIn("1234", done.stdout + done.stderr + log)


class Life(unittest.TestCase):
    """The part of the service that starts, watches and ends the process, with small programs in place of the API."""

    WAITS = "print('ready', flush=True); sys.stdin.buffer.read(); open(note, 'a').write('bye ')"

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.note = Path(folder.name) / "note"
        self.addCleanup(setattr, service, "GOODBYE", service.GOODBYE)

    def start(self, code):
        backend = service.Backend()
        backend.command = [sys.executable, "-c", f"import sys, time; note = {str(self.note)!r}; open(note, 'a').write('hello '); {code}"]
        self.addCleanup(backend.thread.join, PATIENCE)
        self.addCleanup(backend.stop)
        backend.start()
        return backend

    def said(self, text):
        return self.note.exists() and self.note.read_text() == text

    def test_it_ends_by_itself_when_its_input_closes(self):
        backend = self.start(self.WAITS)
        until(lambda: self.said("hello "))
        backend.stop()
        self.assertEqual((self.note.read_text(), backend.process.returncode, backend.thread.is_alive()), ("hello bye ", 0, False))

    def test_the_end_may_come_during_the_start(self):
        backend = self.start(self.WAITS)
        backend.stop()
        backend.thread.join(PATIENCE)  # stop() itself waits only as long as a person would
        self.assertFalse(backend.thread.is_alive())
        self.assertIn(self.note.read_text() if self.note.exists() else "", ("", "hello bye "))

    def test_one_that_does_not_listen_is_ended_anyway(self):
        service.GOODBYE = 0.3
        backend = self.start("time.sleep(60)")
        until(lambda: self.said("hello "))
        began = time.monotonic()
        backend.stop()
        backend.thread.join(PATIENCE)
        self.assertLess(time.monotonic() - began, 20)
        self.assertFalse(runs(backend.process.pid))

    def test_after_a_crash_it_starts_again_and_status_says_why(self):
        with self.assertLogs("service", logging.WARNING) as logs:
            backend = self.start("sys.exit('no more memory') if open(note).read() == 'hello ' else print('ready', flush=True); sys.stdin.buffer.read()")
            until(lambda: backend.problem == "it ended with code 1: no more memory")
            until(lambda: not backend.problem)
        self.assertEqual(self.note.read_text(), "hello hello ")
        self.assertEqual([r.getMessage() for r in logs.records], ["local API: it ended with code 1: no more memory"])

    def test_the_pauses_between_two_attempts_grow(self):
        backend, pauses = service.Backend(), []
        backend.command = [str(self.note.with_suffix(".exe"))]  # there is no such program

        def wait(seconds):
            pauses.append(seconds)
            if len(pauses) == 7:
                backend.stopping.set()

        backend.stopping.wait = wait
        with self.assertLogs("service", logging.WARNING):
            backend.start()
            backend.thread.join(PATIENCE)
        self.assertEqual(pauses, [1, 2, 4, 8, 16, 30, 30])
        self.assertRegex(backend.problem, "^it does not start: .+")
        backend.stop()  # there has never been a process that it could end

    def test_a_crash_of_the_service_ends_it_but_not_what_it_has_opened(self):
        """The window of the studio stays open, and the installer of an update must survive the end of MirrorHand."""
        opens = "import subprocess; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); open(note, 'a').write(f'{p.pid} ')"
        code = f"import sys, time; note = {str(self.note)!r}; {opens}; print('ready', flush=True); time.sleep(60)"
        parent = (f"import os, sys, time; sys.path.insert(0, {str(ROOT)!r}); from mirrorhand import service; b = service.Backend()\n"
                  f"b.command = [sys.executable, '-c', {code!r}]; b.start()\n"
                  f"while not (os.path.exists({str(self.note)!r}) and open({str(self.note)!r}).read().endswith(' ')): time.sleep(0.01)\n"
                  "print(b.process.pid, flush=True); os._exit(3)")
        backend = int(subprocess.run([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True, timeout=PATIENCE).stdout)
        opened = int(self.note.read_text())
        until(lambda: not runs(backend))
        self.assertTrue(runs(opened))
        subprocess.run(["taskkill", "/f", "/pid", str(opened)], stdout=subprocess.DEVNULL, check=True)


class Served(Case):
    """What the service knows, on its way to a client of the API."""

    @contextlib.contextmanager
    def running(self, listeners=None, **receiver):
        """The service with these notifications and this receiver, and the API beside it."""
        def connects(changed):
            asyncio.get_running_loop().call_soon(changed)
            return radio

        radio, parts = mock.Mock(models={}), mock.Mock(**{"problem": "", "shown": None, "began": 0.0, **receiver})
        for name, value in {"touch": True, "device": "phone", "here": ["phone"], "status": {}, "works": True}.items():
            getattr(radio, name).return_value = value
        with socket.create_server(("127.0.0.1", 0)) as free:
            os.environ["MIRRORHAND_CONTROL"] = str(free.getsockname()[1])
        store.home().mkdir(parents=True, exist_ok=True)
        running = threading.Thread(target=lambda: asyncio.run(service.Service(connects, lambda: parts, lambda: parts, listeners).run()))
        with mock.patch.object(service, "AGAIN", 0.05):
            running.start()
            try:
                self.serve()
                self.status(lambda s: s["bluetooth"])
                yield parts
            finally:
                with contextlib.closing(Link(PERSON)) as person:
                    person("quit")
                running.join(PATIENCE)


class Connected(Served):
    def test_the_history_of_the_mirrorings(self):
        def past():
            return self.call("GET /v1/connections")["connections"]

        store.save("connections.json", [{"id": f"0{n}", "device": "", "name": "iPhone", "model_name": "", "began": n, "ended": n + 60.0} for n in range(3)])
        with self.running(shown=("an id", "Test phone", "iPhone14,8"), began=time.time()) as receiver:
            until(lambda: len(past()) == 4)
            self.assertEqual([(line["id"], line["ended"], line["seconds"]) for line in past()[1:]], [("02", 62.0, 60), ("01", 61.0, 60), ("00", 60.0, 60)])
            self.assertEqual((past()[0]["name"], past()[0]["ended"]), ("Test phone", None))
            receiver.shown, receiver.began = None, 0.0
            until(lambda: past()[0]["ended"])
            self.assertEqual(self.call("DELETE /v1/connections/01")["connections"], past())
            self.assertEqual([line["id"] for line in past()[1:]], ["02", "00"])
            self.assertEqual(self.refused("DELETE /v1/connections/01")[:2], (400, "BAD_REQUEST"))
            self.assertEqual(self.call("DELETE /v1/connections"), {"connections": [], "ok": True})

    def test_an_idle_mirroring_ends_but_not_during_a_question(self):
        mirrored = self.running(shown=("an id", "Test phone", "iPhone14,8"), began=time.time())
        with mock.patch.object(service, "MINUTE", 0.2), mirrored as receiver, contextlib.closing(Link("Claude")) as ai:
            events = self.listen()
            asked = threading.Thread(target=lambda: ai("ask", text="Send?", seconds=60, wait=PATIENCE))
            asked.start()
            question = next(e["ask"] for kind, e in events if kind == "state" and e["ask"])
            self.call("PUT /v1/settings", {"idle_end": 5})
            time.sleep(3)
            receiver.hang_up.assert_not_called()
            self.call("POST /v1/answer", {"id": question["id"], "yes": False})
            asked.join(PATIENCE)
            self.assertEqual(next(e for e in events if e[0] == "ended"), ("ended", {"why": "idle", "minutes": 5}))
            until(lambda: receiver.hang_up.called)

    def test_who_records_no_sessions_gets_no_history_either(self):
        store.save("settings.json", {"journal": {"on": False}})
        with self.running(shown=("an id", "Test phone", "iPhone14,8"), began=time.time()):
            time.sleep(1.5)
            self.assertEqual(self.call("GET /v1/connections")["connections"], [])

    def test_a_busy_file_does_not_end_the_service(self):
        store.save("connections.json", [])
        mirrored = self.running(shown=("an id", "Test phone", "iPhone14,8"), began=time.time())
        with mock.patch.object(store, "PATIENCE", 0.0), locked(store.home() / "connections.json"), mirrored:
            time.sleep(1.5)
            self.assertEqual(self.refused("GET /v1/connections")[:2], (422, "SETTINGS_BUSY"))
            self.status(lambda s: s["bluetooth"])


if __name__ == "__main__":
    unittest.main()
