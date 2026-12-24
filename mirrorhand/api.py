# SPDX-License-Identifier: FSL-1.1-MIT
"""The local API for the app window, the studio, the VS Code extension and own programs. docs/API.md explains how to use it.

Port and token are in api.json in the folder of store.home(). Whoever can read that file may do everything, nobody else
gets in. Of all web pages only the studio does, through a door of its own, see studio.py. One connection carries one request:
a new connection costs less than a millisecond, and a second request hidden behind the first is never read.
"""

import contextlib
import dataclasses
import inspect
import io
import json
import logging
import re
import secrets
import select
import socket
import threading
import time
from collections import deque
from concurrent.futures import Future
from http import HTTPStatus
from pathlib import Path
from types import UnionType
from typing import Protocol, get_args, get_origin

from PIL import Image

from mirrorhand import store, studio
from mirrorhand.model import REFUSED, PhoneError, mistake

PORT = 8766
MAX_HEAD, MAX_BODY = 16_384, 1_048_576  # bytes
HEAD_TIME, BODY_TIME, SEND_TIME = 5.0, 10.0, 10.0  # s, each for all of it: sending byte by byte does not extend them
STRANGERS, GUESTS = 64, 64  # connections without and with the right token, each of them one thread
QUIET = 10.0  # s without news, then /v1/events sends a sign of life
KEPT = 100  # notices for a client that comes back
PASSING = {"state", "chat", "share", "media"}  # events of which only the newest counts: each one holds all there is to know
JSON = "application/json; charset=utf-8"
FORMATS = {
    "jpeg": {"format": "JPEG", "quality": 80, "subsampling": 0},  # with the usual subsampling, small coloured text blurs
    "png": {"format": "PNG", "compress_level": 1},  # half the time of the default, 16 % larger
}
REQUEST = re.compile(r"([A-Z]+) (/[!->@-~]*)(?:\?([!-~]*))? HTTP/1\.[01]")
FIELD = re.compile(r"([!#$%&'*+.^_`|~0-9A-Za-z-]+):([\t -~\x80-\xff]*)")  # neither folded lines nor lone line breaks
# Names become files and folders: no way out of the folder, and none of the names that Windows keeps for devices.
NAME = re.compile(r"(?!(?:con|prn|aux|nul|(?:com|lpt)[\d¹²³]) *(?:\.|$))\w(?:[\w .-]{0,253}[\w-])?", re.I)
log = logging.getLogger(__name__)


def _request(line):
    """Marks the function that answers a request. Its parameters are the fields that a client sends."""
    def mark(function):
        function.request = line
        return function
    return mark


class Services(Protocol):
    """What the API can do. The main program brings the functions. What it leaves out answers with status 501.

    Arguments come by name from the path and the JSON body, checked against the types given here. The answer is a dict,
    which may contain dataclasses, or a text, which becomes {"text": …}. PhoneError becomes status 422.
    Calls come from many threads at once: whatever uses the iPhone has to take turns by itself.
    A function with `stop` may take long. stop is set when the client hangs up: look at it between steps, and write
    stop.wait(seconds) instead of time.sleep(seconds).
    """

    def changes(self, after: int | None, timeout: float) -> tuple[int, list[tuple[str, dict]]]:
        """For /v1/events: the position now, and what is new since `after`: ("state", status()), ("notice", {…}), ("call", {…}), ("received", {"files": […]}),
        ("chat", {…}), ("share", {…}), ("media", {…}), ("message", {…}), ("messages", {…}).
        Waits up to timeout for news. after=None: only the position. Feed does all of this."""

    def frame(self, seen: int, timeout: float) -> int:
        """Number of the newest picture, 0 without one. Waits up to timeout for a number other than `seen`."""

    def picture(self) -> tuple[int, Image.Image]:
        """Number and content (RGB, full size) of the newest picture. Called once per picture, however many clients watch."""

    @_request("GET /v1/status")
    def status(self) -> dict:
        """The state of the control port, with "phone", "recording", "site", "extend", "update", "messages", "contacts" and "version"."""

    @_request("GET /v1/look")
    def look(self, who: str = "API") -> dict:
        """{"text", "elements", "height"}, masked as for an AI: the API cannot know who reads the answer. The numbers count for act() with the same who."""

    @_request("POST /v1/act")
    def act(self, steps: str, who: str = "API", *, stop: threading.Event) -> dict:
        """Runs steps: {"text": what they say, "changed": for each whether the screen has changed, None if it has touched nothing}

        who: the name for the person, never "human"."""

    @_request("POST /v1/pause")
    def pause(self) -> None:
        """Stops the AI until resume()."""

    @_request("POST /v1/resume")
    def resume(self) -> None:
        """Lets the AI go on."""

    @_request("POST /v1/answer")
    def answer(self, id: int | str, yes: bool) -> None:
        """What the human says to the question in status()["ask"]."""

    @_request("POST /v1/messages/<id>/shown")
    def message_shown(self, id: str) -> None:
        """The person has seen the event «message» with this id. Until then, what they have to know comes again."""

    @_request("GET /v1/skills")
    def skills(self) -> dict:
        """{"skills": [{"name", "title", "description", "inputs", "steps", "problem", "draft", "bundled", "does", "checked"}, …]}: steps is their number,
        problem says why a skill cannot run. bundled: it came with MirrorHand. Only then does is «reads» or «writes», and checked says on which iPhone it ran.

        A recorded skill is a draft until its first run by itself has gone well. Only then is it saved."""

    @_request("GET /v1/skills/<name>")
    def skill(self, name: str) -> dict:
        """The same for one skill, with "text", its SKILL.md."""

    @_request("PUT /v1/skills/<name>")
    def save_skill(self, name: str, text: str) -> None:
        """Creates or replaces the SKILL.md."""

    @_request("DELETE /v1/skills/<name>")
    def delete_skill(self, name: str) -> None:
        """Removes a skill."""

    @_request("POST /v1/skills/<name>/run")
    def run_skill(self, name: str, inputs: dict | None = None, *, stop: threading.Event) -> dict:
        """{"done", "text", "step", "of", "code", "detail", "sent"}; if done is false, they say where it stopped, and whether this step may have been done."""

    @_request("POST /v1/record/start")
    def start_recording(self) -> None:
        """From now on, what the human does becomes a skill."""

    @_request("POST /v1/record/stop")
    def stop_recording(self, name: str, description: str = "") -> dict:
        """Saves the skill and returns it like skill()."""

    @_request("POST /v1/record/cancel")
    def cancel_recording(self) -> None:
        """Forgets the recording."""

    @_request("GET /v1/schedule")
    def schedule(self) -> dict:
        """What runs by itself: {"schedule": [{"id", "skill", "inputs", "at", "days", "every", "on", "next", "last"}, …], "history": [last, …]}

        last and each entry of the history: {"time", "id", "skill", "code", "text", "times"}."""

    @_request("POST /v1/schedule")
    def add_schedule(self, skill: str, at: str = "", days: list[str] | None = None, every: int = 0, inputs: dict | None = None) -> dict:
        """Lets a skill run by itself, either at a time of this PC or every so many minutes. Returns schedule()."""

    @_request("PUT /v1/schedule/<id>")
    def change_schedule(self, id: str, body: dict) -> dict:
        """body holds the values to change, everything the client sent. Returns schedule()."""

    @_request("DELETE /v1/schedule/<id>")
    def delete_schedule(self, id: str) -> dict:
        """Returns schedule()."""

    @_request("GET /v1/site")
    def sites(self) -> dict:
        """{"sites": [{"url", "title", "program"}, …]}: the development servers that run on this PC."""

    @_request("POST /v1/site")
    def site(self, url: str = "", checks: list[str] | None = None, *, stop: threading.Event) -> dict:
        """Tests a local website on the iPhone, without url the only one that runs: {"url", "text", "findings", "overview", "since"}

        Meanwhile status()["site"] says which part is being tested. since: what has changed after the last test of the same website."""

    @_request("POST /v1/expect")
    def expect(self) -> None:
        """The person begins to connect: for a minute, MirrorHand may type the PIN of its receiver on the iPhone, once. Only while they really do that."""

    @_request("POST /v1/connect")
    def connect(self, *, stop: threading.Event) -> None:
        """Starts the mirroring from here, if status()["phone"]["connect"] says that it can. Only when the person wants it: they have to unlock the iPhone."""

    @_request("POST /v1/open")
    def open_app(self, app: str, *, stop: threading.Event) -> dict:
        """The person wants to see this app, for example because they have clicked on its notification. Starts the mirroring first if there is no picture.
        {"text": "opened «…»" if the iPhone has only one with a similar name, otherwise empty}"""

    @_request("POST /v1/share")
    def share(self, files: list[str], at: list[float] | None = None, tell: bool = False, *, stop: threading.Event) -> dict:
        """Saves files of this PC on the iPhone, a folder as a ZIP file: {"how": "saved", or "page" if the person has to do that on a page there,
        "text": a sentence for them, "public": whether others in this Wi-Fi could read them}. at: where they have dropped them on its screen.
        tell: they do not see the client, so the event «message» says what became of it."""

    @_request("POST /v1/receive")
    def receive(self, *, stop: threading.Event) -> dict:
        """Lets the person choose photos and files on the iPhone: {"text": a sentence for them, "public"}. These come with the event «received»."""

    @_request("POST /v1/clipboard/to-phone")
    def to_phone(self, text: str = "", files: list[str] | None = None, *, stop: threading.Event) -> dict:
        """A text or files for the app that is open on the iPhone. {"how": "typed", "pasted", "copied", "page" or "saved", "public"}, see docs/API.md"""

    @_request("POST /v1/clipboard/from-phone")
    def from_phone(self, quiet: bool = False, *, stop: threading.Event) -> dict:
        """{"text", "files", "read", "public"}, the clipboard of the iPhone. quiet: right after a text was copied, and only if nothing opens there,
        otherwise NOT_QUIET. read: the text was read from the picture and not copied, so a sign may be wrong. The person has to know that."""

    @_request("POST /v1/clipboard/from-screen")
    def from_screen(self, region: list[float], text: bool = False) -> dict:
        """Puts a part of the mirrored picture into the clipboard of Windows: {"width", "height"} in pixels. region: left, top, right, bottom.
        text: not the picture but the "text" on it, which is read. If there is none it is empty, and the clipboard stays as it was."""

    @_request("POST /v1/ask")
    def ask(self, question: str, region: list[float] | None = None, *, stop: threading.Event) -> str:
        """What the AI says about the screen, or about a region of it: left, top, right, bottom."""

    @_request("POST /v1/helper")
    def helper(self, prompt: str, seconds: float = 60.0, *, stop: threading.Event) -> str:
        """What a small model that runs on the iPhone answers."""

    @_request("GET /v1/chat")
    def chat(self) -> dict:
        """{"ai": names of the programs, "chosen", "messages": [{"who": "you" or "ai", "text"}, …], "now": the last event of a prompt that is running}

        An event is {"state": "thinking", "working", "done", "failed", "stopped" or "new", "ai", "text", "step", "what"}, see chat.py."""

    @_request("POST /v1/chat")
    def send_chat(self, text: str, ai: str = "") -> None:
        """Hands a prompt to the AI program of the person and returns at once. The answer comes as events."""

    @_request("POST /v1/chat/prepare")
    def prepare_chat(self, ai: str = "") -> None:
        """The person is about to write: starts the program, so that the answer comes sooner."""

    @_request("POST /v1/chat/stop")
    def stop_chat(self) -> None:
        """Ends the prompt that is running."""

    @_request("POST /v1/chat/new")
    def new_chat(self) -> None:
        """Forgets the conversation."""

    @_request("POST /v1/messages/read")
    def read_messages(self, id: str = "", who: str = "API", person: bool = False, *, stop: threading.Event) -> dict:
        """{"conversations": [{"id", "name", "numbers", "can_answer", "unread", "messages": [{"time", "text", "name", "mine", "read", "whole", "state"}, …]},
        …]}: each with its last message, or only the one with this id and all it holds.

        person: they see the answer in this program, or have just clicked for this there. Without it, an AI is asking: the person at the PC has to say
        yes first, and what is private comes masked. The same goes for the next three."""

    @_request("POST /v1/messages/send")
    def send_message(self, to: list[str], text: str, who: str = "API", person: bool = False, *, stop: threading.Event) -> dict:
        """{"id": of the conversation, "state": "sent", "delivered", or "taken" if the iPhone has not said more so far}

        to: phone numbers, ids of numbers from contacts(), or the id of one conversation. It goes out once: never repeat it after UNKNOWN_RESULT."""

    @_request("POST /v1/messages/seen")
    def seen_messages(self, id: str, person: bool = False) -> None:
        """Marks a conversation as read, on the iPhone too. Only the person does that."""

    @_request("POST /v1/contacts")
    def contacts(self, query: str = "", who: str = "API", person: bool = False, *, stop: threading.Event) -> dict:
        """{"contacts": [{"name", "numbers": [{"id", "number", "kind"}, …]}, …]}: those that fit, by their name."""

    @_request("GET /v1/extend/sources")
    def extend_sources(self) -> dict:
        """{"sources": [{"id", "kind", "name", "width", "height"}, …]}: what of this PC the iPhone can show. "remembered": whether a device can come
        back without the person at the PC being asked."""

    @_request("POST /v1/extend/start")
    def start_extend(self, source: str = "desktop", by_hand: bool = False, *, stop: threading.Event) -> dict:
        """The iPhone becomes a screen of this PC. Returns what status()["extend"] holds from then on.
        by_hand: the person opens the page there themselves, for example on an iPad. Then "address" and "code" say where it is."""

    @_request("POST /v1/extend/allow")
    def allow_extend(self, control: bool = False) -> dict:
        """The person at this PC says yes to the device that waits. control: its fingers reach the PC. Returns the same."""

    @_request("POST /v1/extend/control")
    def control_extend(self, on: bool) -> dict:
        """Whether the fingers reach the PC from now on. Returns the same."""

    @_request("POST /v1/extend/stop")
    def stop_extend(self) -> None:
        """Back to the iPhone on the PC."""

    @_request("POST /v1/extend/forget")
    def forget_extend(self) -> dict:
        """Ends it, and every device that was allowed once has to be allowed again. Returns the same."""

    @_request("GET /v1/doctor")
    def doctor(self) -> dict:
        """{"checks": [{"id", "ok", "state", "title", "detail", "todo", "fix"}, …]} in the order in which they build on each other."""

    @_request("POST /v1/doctor/<id>/fix")
    def fix(self, id: str, *, stop: threading.Event) -> dict:
        """Repairs what a check has found, or everything with "all". Then the same as doctor(), with "fixed" and "failed"."""

    @_request("POST /v1/doctor/try")
    def try_out(self) -> dict:
        """Tests the connection, which uses the iPhone for about 5 s, and finds out its keyboard layout: {"checks", "done", "causes", "code",
        "delay_ms"}, the checks as in doctor(), the rest as in trial.try_out()."""

    @_request("POST /v1/report")
    def report(self, title: str = "", session: str = "", video: bool = False) -> dict:
        """{"id", "title", "text", "files"}: a draft in Markdown, and the pictures in its folder. session: by default the newest."""

    @_request("POST /v1/report/<id>/show")
    def show_report(self, id: str) -> None:
        """Opens the folder of a report on this PC."""

    @_request("GET /v1/sessions")
    def sessions(self) -> dict:
        """{"sessions": [{"id", "title", "started", "seconds", "who", "steps", "failed", "tokens"}, …]}, newest first."""

    @_request("GET /v1/sessions/<id>")
    def session(self, id: str) -> dict:
        """{"id", …, "steps": [{"t", "who", "step", "ms", "tokens", "delays", "error"}, …]}"""

    @_request("GET /v1/sessions/<id>/replay")
    def replay(self, id: str, reference: str = "") -> Path:
        """The HTML file with the replay, side by side with an earlier session if reference names one. The client gets its content."""

    @_request("GET /v1/devices")
    def devices(self) -> dict:
        """{"devices": [{"id", …}, …], "layouts": [{"id", "name"}, …]}"""

    @_request("PUT /v1/devices/<id>")
    def change_device(self, id: str, body: dict) -> dict:
        """body holds the values to change, everything the client sent. Returns the device."""

    @_request("DELETE /v1/devices/<id>")
    def forget_device(self, id: str) -> None:
        """Removes an iPhone from the list."""

    @_request("GET /v1/connections")
    def connections(self) -> dict:
        """{"connections": [{"id", "device", "name", "model_name", "began", "ended", "seconds"}, …]}: when which iPhone was mirrored, newest first.
        ended is None for the one that is running. device is its id in devices(), empty if it is not known."""

    @_request("DELETE /v1/connections/<id>")
    def forget_connection(self, id: str) -> dict:
        """Returns the same as connections()."""

    @_request("DELETE /v1/connections")
    def forget_connections(self) -> dict:
        """All of them. Returns the same as connections()."""

    @_request("GET /v1/notices/apps")
    def notice_apps(self) -> dict:
        """{"apps": [{"id", "name", "on"}, …], "problem", "silent"}: the apps of the iPhone that have shown a notification so far. on: whether «notice»
        tells of the next one. problem: why none can come. silent: so many of the last ones came without a sound, as with a Focus."""

    @_request("PUT /v1/notices/apps/<id>")
    def switch_notice_app(self, id: str, on: bool) -> dict:
        """Returns the same as notice_apps()."""

    @_request("GET /v1/calls")
    def calls(self) -> dict:
        """{"calls": [{"id", "state": "ringing" or "active", "name", "app", "time", "accept", "decline"}, …], "problem", "note"}, masked as for an AI.
        accept and decline are the labels of the buttons on the iPhone, empty if there is none."""

    @_request("POST /v1/calls/<id>")
    def answer_call(self, id: str, do: str, who: str = "API", *, stop: threading.Event) -> dict:
        """do: accept or decline, which also hangs up. The person is asked first, whoever calls this. Returns the same as calls()."""

    @_request("GET /v1/media")
    def media(self) -> dict:
        """What the iPhone plays: the fields of media.Playing, "problem" if nothing can be known of it, and "note" for an AI that reads the titles."""

    @_request("POST /v1/media")
    def press_media(self, button: str, times: int = 1) -> dict:
        """One of media.BUTTONS, several times only for the volume. Returns the same as media(), but the iPhone may need a moment: see the event."""

    @_request("GET /v1/clients")
    def clients(self) -> dict:
        """{"clients": [{"id", "name", "installed", "connected", "outdated", "problem", "files", "skills", "restart", "note"}, …]}: AI programs of this PC."""

    @_request("POST /v1/clients/<id>/connect")
    def connect_client(self, id: str, *, stop: threading.Event) -> dict:
        """Tells an AI program about MirrorHand. Returns the same as clients()."""

    @_request("POST /v1/clients/<id>/disconnect")
    def disconnect_client(self, id: str, *, stop: threading.Event) -> dict:
        """Takes that back. Returns the same as clients()."""

    @_request("GET /v1/settings")
    def settings(self) -> dict:
        """All settings."""

    @_request("PUT /v1/settings")
    def change_settings(self, body: dict) -> dict:
        """body holds the settings to change; of an object only the parts it names. Returns all of them."""

    @_request("POST /v1/update/check")
    def check_update(self, *, stop: threading.Event) -> dict:
        """{"version", "size"} of a newer version, "version" is empty without one. Only ever called when the human asks for it."""

    @_request("POST /v1/update/install")
    def install_update(self, *, stop: threading.Event) -> None:
        """Fetches and checks the newer version and starts its installer. MirrorHand ends and comes back."""


class Feed:
    """Services.changes, ready to use. tell() may be called from any thread.

    Of what is PASSING only the newest counts: a client that was slow or away is up to date again after one event of each kind.
    """

    def __init__(self):
        self._news = threading.Condition()
        self._position = time.time_ns() // 1_000_000  # goes on counting after a restart: clients come back with old positions
        self._newest, self._others = {}, deque(maxlen=KEPT)

    def tell(self, kind, data):
        """data must not change afterwards. What is PASSING and equal to the last one is no news."""
        with self._news:
            if kind in self._newest and data == self._newest[kind][2]:
                return
            self._position += 1
            event = self._position, kind, data
            if kind in PASSING:
                self._newest[kind] = event
            else:
                self._others.append(event)
            self._news.notify_all()

    def changes(self, after, timeout):
        with self._news:
            if after is None:
                return self._position, []
            self._news.wait_for(lambda: self._position > after, timeout)
            news = sorted((e for e in (*self._others, *self._newest.values()) if e[0] > after), key=lambda e: e[0])
            return self._position, [(kind, data) for _, kind, data in news]


def serve(services, port=PORT):
    """Starts the API in the background and writes api.json. Returns an object with .port, .token and .close()."""
    return _Server(services, port)


class _Refused(Exception):
    """An answer with an error status."""

    def __init__(self, status, code, detail, *headers):
        super().__init__(detail)
        self.status, self.code, self.detail, self.headers = status, code, detail, headers


class _Gone(Exception):
    """The client has hung up, or it does not take what we send."""


class _Server:
    def __init__(self, services, port):
        self.services, self.pictures = services, _Pictures(services)
        self.token, self.door = secrets.token_urlsafe(32), studio.Door()
        self._socket = self._listen(port)
        self.port = self._socket.getsockname()[1]
        self.hosts = f"127.0.0.1:{self.port}", f"localhost:{self.port}"
        self._lock, self._closed = threading.Lock(), False
        self._strangers, self._guests = {}, set()  # strangers in order of arrival
        self._entry = {"port": self.port, "token": self.token}
        store.save("api.json", self._entry)
        threading.Thread(target=self._accept, daemon=True, name="api").start()

    @staticmethod
    def _listen(port):
        """On the wanted port, or on any other if it is taken: clients read the number in api.json."""
        for number in (port, *[0] * 50):
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # else another program could listen here too
            try:
                s.bind(("127.0.0.1", number))
                if s.getsockname()[1] not in REFUSED:  # the pages of MirrorHand are here too
                    s.listen(128)
                    return s
            except OSError:
                pass
            s.close()
        raise OSError("no free port")

    def _accept(self):
        while not self._closed:
            try:
                client = _Client(self, self._socket.accept()[0])
                with self._lock:
                    if len(self._strangers) >= STRANGERS:  # silent connections must not keep others out
                        oldest = next(iter(self._strangers))
                        del self._strangers[oldest]
                        oldest.hang_up()
                    self._strangers[client] = True
                threading.Thread(target=client.serve, daemon=True, name="api").start()
            except (OSError, RuntimeError):
                time.sleep(0.02)  # closed, or no more sockets or threads for the moment

    def welcome(self, client):
        """The client has shown the token. From now on nobody can push it out."""
        with self._lock:
            if self._closed or not self._strangers.pop(client, False):
                raise _Gone
            if len(self._guests) >= GUESTS:
                raise _Refused(503, "TOO_MANY", f"{GUESTS} connections are open already")
            self._guests.add(client)

    def goodbye(self, client):
        with self._lock:
            self._strangers.pop(client, None)
            self._guests.discard(client)

    def close(self):
        """Hangs up on everybody, which also stops long work."""
        with self._lock:
            self._closed = True
            clients = [*self._strangers, *self._guests]
        self._socket.close()
        for client in clients:
            client.hang_up()
        if store.load("api.json") == self._entry:  # a newer MirrorHand may have written its own
            (store.home() / "api.json").unlink(missing_ok=True)


class _Pictures:
    """Every picture is fetched once and encoded once per size and format, however many clients want it."""

    def __init__(self, services):
        self._services, self._lock = services, threading.Lock()
        self._number, self._picture, self._encoded = 0, None, {}

    def get(self, width, format):
        """Number and encoded content of the newest picture."""
        with self._lock:
            newest = self._services.frame(-1, 0)
            if not newest:
                raise PhoneError("NO_PICTURE", "no iPhone is mirrored")
            if newest != self._number:
                self._number, self._picture = self._services.picture()
                self._encoded = {}
            number, picture = self._number, self._picture
            key = min(width, picture.width), format
            mine, encoded = key not in self._encoded, self._encoded.setdefault(key, Future())
        if mine:  # outside the lock: a large PNG takes 60 ms, and the others want their small JPEG meanwhile
            try:
                encoded.set_result(_encode(picture, *key))
            except Exception as e:  # noqa: BLE001 - goes to everybody who waits for it
                encoded.set_exception(e)
        return number, encoded.result()


def _encode(picture, width, format):
    if width < picture.width:
        size = width, max(1, round(picture.height * width / picture.width))
        picture = picture.resize(size, Image.Resampling.BICUBIC, reducing_gap=1.01)  # by a whole number first: 9 instead of 27 ms
    out = io.BytesIO()
    picture.save(out, **FORMATS[format])
    return out.getvalue()


class _Client:
    """One connection: reads one request, answers it, closes."""

    def __init__(self, server, sock):
        self.server, self.sock = server, sock
        self.headers, self.buffer, self.line, self.answered = {}, b"", "?", False
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def serve(self):
        try:
            try:
                self.handle()
            except _Refused as e:
                self.fail(e)
                self.drain()
            except PhoneError as e:
                self.fail(_Refused(400 if e.code == "BAD_REQUEST" else 422, e.code, e.detail))
            except _Gone:
                raise
            except ImportError as e:  # a part that is not there, such as skills.py in «from mirrorhand import skills»
                self.fail(_Refused(501, "NOT_AVAILABLE", f"this MirrorHand comes without «{e.name_from or e.name}»"))
            except Exception as e:  # noqa: BLE001 - a mistake in a service must not end the API
                self.fail(broken(e))
        except _Gone:
            log.debug("%s: hung up", self.line)
        finally:
            self.hang_up()
            self.server.goodbye(self)

    def handle(self):
        method, path, query = self.read_head()
        if self.headers.get("host") not in self.server.hosts:  # another name for this PC: DNS rebinding
            raise _Refused(403, "FORBIDDEN", "wrong Host, use 127.0.0.1")
        known = True
        if path.startswith("/studio/"):
            known, path = self.visit(path)
        elif "origin" in self.headers or "sec-fetch-site" in self.headers:  # only browsers send these
            raise _Refused(403, "FORBIDDEN", "not for web pages")
        elif not secrets.compare_digest(self.headers.get("authorization", "").encode("latin-1"), f"Bearer {self.server.token}".encode()):
            raise _Refused(401, "UNAUTHORIZED", "the token is in api.json, a new one after every start", "WWW-Authenticate: Bearer")
        if known:
            self.server.welcome(self)
        self.line = f"{method} {path}"
        if method == "GET" and path.startswith("/studio/"):
            return self.file(path)
        owner, name, fields, names = _find(method, path)
        function = getattr(self, name) if owner is _Client else self.service(name)
        if query and method != "GET":
            raise _Refused(400, "BAD_REQUEST", f"send the fields of {method} in the body")
        arguments = _checked(fields, names, {**self.read_body(), **_read_query(query)})
        self.answer(self.watched(function, arguments) if "stop" in fields else function(**arguments))

    def visit(self, path):
        """For the studio in a browser: whether it has been let in, and the path behind its door."""
        host, site = self.server.hosts[0], self.headers.get("sec-fetch-site", "none")
        if self.headers["host"] != host or self.headers.get("origin", f"http://{host}") != f"http://{host}" or site not in ("none", "same-origin"):
            raise _Refused(403, "FORBIDDEN", "not for other web pages")
        behind = re.fullmatch(r"(/studio/[\w-]{43})(/v1/.+)", path, re.A)
        if not behind:
            return False, path
        if site != "same-origin" or not self.server.door.admits(behind[1], self.headers.get("cookie", "")):
            raise _Refused(401, "UNAUTHORIZED", "open the studio from MirrorHand again")
        return True, behind[2]

    def file(self, path):
        """Files of the studio are for everybody on this PC. They hold no secrets."""
        name, wish = path.removeprefix("/studio/") or "index.html", ""
        if name == "index.html":
            with contextlib.suppress(Exception):  # the studio has to open even if the settings are broken: it is the place to repair things
                wish = self.service("settings")().get("language")
        found = studio.file(name, wish)
        if not found:
            raise _Refused(404, "BAD_REQUEST", "no such file")
        self.send_whole(200, *found, *studio.HEADERS)

    def service(self, name):
        function = getattr(self.server.services, name, None)
        if getattr(function, "__func__", function) in (None, getattr(Services, name)):  # missing, or only inherited
            raise _Refused(501, "NOT_AVAILABLE", f"this MirrorHand comes without «{name}»")
        return function

    def watched(self, function, arguments):
        """Runs long work and tells it to stop as soon as the client is gone."""
        stop, done = threading.Event(), threading.Event()

        def watch():
            while not done.is_set():
                if self.gone(0.1):
                    return stop.set()

        threading.Thread(target=watch, daemon=True, name="api").start()
        try:
            return function(**arguments, stop=stop)
        finally:
            done.set()

    def answer(self, result):
        if isinstance(result, Path):
            with open(result, "rb") as file:  # so far only the replay. It holds texts from the iPhone, so it must not act as a page of the studio
                self.send_head(200, "text/html; charset=utf-8", "Content-Security-Policy: sandbox allow-scripts")
                while data := file.read(MAX_BODY):
                    self.send(data)
        elif not self.answered:
            result = {"text": result} if isinstance(result, str) else result or {}
            self.send_whole(200, JSON, _json({**result, "ok": True}))

    @_request("POST /v1/studio")
    def open_studio(self, page: str = "", show: bool = True):
        """The address of the studio holds a key that opens it once, within 2 min."""
        if not re.fullmatch(r"[\w/-]*", page, re.A):
            raise _Refused(400, "BAD_REQUEST", "«page» has letters, digits, «-», «_» and «/»")
        url = f"http://{self.server.hosts[0]}/studio/#/{page}?key={self.server.door.key()}"
        if show:
            studio.show(url)
        return {"url": url}

    @_request("POST /studio/enter")
    def enter(self, key: str):
        """The page trades its key for a path and a cookie that work only together."""
        visit = self.server.door.enter(key)
        if not visit:
            raise _Refused(401, "UNAUTHORIZED", "open the studio from MirrorHand again")
        cookie = f"Set-Cookie: mirrorhand={visit['cookie']}; Path={visit['path']}; HttpOnly; SameSite=Strict"
        self.send_whole(200, JSON, _json({"id": visit["id"], "path": visit["path"], "ok": True}), cookie)

    @_request("POST /studio/hello")
    def hello(self, id: str, nonce: str):
        """The page wants to know who listens here before it shows its path and its cookie."""
        proof = self.server.door.hello(id, nonce, self.server.hosts[0])
        if not proof:
            raise _Refused(401, "UNAUTHORIZED", "open the studio from MirrorHand again")
        return {"proof": proof}

    @_request("GET /v1/events")
    def events(self):
        changes, status = self.service("changes"), self.service("status")
        position, known = changes(None, 0)[0], self.headers.get("last-event-id", "")
        if re.fullmatch(r"\d{1,18}", known):
            position = min(position, int(known))  # after the clock was set back, nobody has to wait for the old position
        self.send_head(200, "text/event-stream")
        self.send(b"retry: 1000\n" + _event("state", status()))  # always, so that nobody has to guess after a break
        heard = time.monotonic()
        while not self.gone():
            position, news = changes(position, min(1.0, QUIET))
            if news:
                *others, last = (_event(kind, data) for kind, data in news)
                self.send(b"".join(others) + b"id: %d\n" % position + last)  # only the last: who misses it gets all of them again
            elif time.monotonic() - heard > QUIET:
                self.send(b": still here\n\n")
            else:
                continue
            heard = time.monotonic()

    @_request("GET /v1/picture")
    def picture(self, width: int = 500, format: str = "jpeg"):
        self.service("frame"), self.service("picture")
        if format not in FORMATS:
            raise _Refused(400, "BAD_REQUEST", f"«format» must be {' or '.join(FORMATS)}")
        self.send_whole(200, f"image/{format}", self.server.pictures.get(_within("width", width, 16, 4000), format)[1])

    @_request("GET /v1/stream")
    def stream(self, width: int = 300, fps: float = 10):
        frame, _ = self.service("frame"), self.service("picture")
        width, pause = _within("width", width, 16, 4000), 1 / _within("fps", fps, 0.1, 60)
        self.send_head(200, "multipart/x-mixed-replace; boundary=frame")
        self.send(b"--frame\r\n")
        seen, due = 0, 0.0
        while not self.gone():
            number = frame(seen, 1.0)
            if number in (seen, 0):  # nothing new, or no iPhone at the moment
                seen = number
                continue
            time.sleep(max(0.0, due - time.monotonic()))
            due = max(due + pause, time.monotonic())
            seen, data = self.server.pictures.get(width, "jpeg")
            # The boundary follows at once: browsers show a picture only when they see where it ends.
            self.send(b"Content-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n--frame\r\n" % (len(data), data))

    # Reading

    def read_head(self):
        """Method, path and query. Strict: what could be understood in two ways is refused."""
        end = time.monotonic() + HEAD_TIME
        while b"\r\n\r\n" not in self.buffer:
            if len(self.buffer) > MAX_HEAD:
                raise _Refused(431, "BAD_REQUEST", "the head of the request is too long")
            self.receive(end)
        head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        line, *fields = head.decode("latin-1").split("\r\n")
        request, pairs = REQUEST.fullmatch(line), [FIELD.fullmatch(f) for f in fields]
        if not request or None in pairs or len({p[1].lower() for p in pairs}) < len(pairs):
            raise _Refused(400, "BAD_REQUEST", "this is not proper HTTP")
        self.headers = {p[1].lower(): p[2].strip() for p in pairs}
        return request[1], request[2], request[3] or ""

    def read_body(self):
        size = self.headers.get("content-length", "0")
        if "transfer-encoding" in self.headers or not re.fullmatch(r"[0-9]{1,12}", size):
            raise _Refused(411, "BAD_REQUEST", "send the body in one piece, with Content-Length")
        if (size := int(size)) > MAX_BODY:
            raise _Refused(413, "BAD_REQUEST", f"the body may have at most {MAX_BODY} bytes")
        if not size:
            return {}
        if self.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            raise _Refused(415, "BAD_REQUEST", "send Content-Type: application/json")
        if "expect" in self.headers:
            self.send(b"HTTP/1.1 100 Continue\r\n\r\n")  # some clients wait for it before they send the body
        end = time.monotonic() + BODY_TIME
        while len(self.buffer) < size:
            self.receive(end)
        try:
            given = json.loads(self.buffer[:size].decode("utf-8-sig"))
            json.dumps(given, ensure_ascii=False, allow_nan=False).encode()  # NaN, 1e999 and half characters break others later on
        except (ValueError, RecursionError):
            raise _Refused(400, "BAD_REQUEST", "the body is not valid JSON in UTF-8") from None
        if not isinstance(given, dict):
            raise _Refused(400, "BAD_REQUEST", "the body must be a JSON object")
        return given

    def receive(self, end):
        try:
            self.sock.settimeout(max(0.001, end - time.monotonic()))
            data = self.sock.recv(65_536)
        except TimeoutError:
            raise _Refused(408, "BAD_REQUEST", "the request took too long") from None
        except OSError:
            raise _Gone from None
        if not data:
            raise _Gone
        self.buffer += data

    def gone(self, wait=0.0):
        """Whether the client has hung up. What it still sends is thrown away: one connection, one request."""
        try:
            return bool(select.select([self.sock], [], [], wait)[0]) and not self.sock.recv(65_536)
        except (OSError, ValueError):  # ValueError: we have closed it meanwhile
            return True

    # Writing

    def send(self, data):
        try:
            self.sock.settimeout(SEND_TIME)
            self.sock.sendall(data)
        except OSError:
            raise _Gone from None

    def send_head(self, status, kind, *more, data=b""):
        self.answered = True
        lines = (f"HTTP/1.1 {status} {HTTPStatus(status).phrase}", f"Content-Type: {kind}", *more,
                 "Connection: close", "Cache-Control: no-store", "X-Content-Type-Options: nosniff", "", "")
        log.debug("%s: %d", self.line, status)
        self.send("\r\n".join(lines).encode("latin-1") + data)

    def send_whole(self, status, kind, data, *more):
        self.send_head(status, kind, *more, f"Content-Length: {len(data)}", data=data)

    def fail(self, e):
        if self.answered:
            raise _Gone  # in the middle of a stream there is no room for an error
        self.send_whole(e.status, JSON, _json({"ok": False, "code": e.code, "detail": e.detail}), *e.headers)

    # The end

    def drain(self):
        """Waits up to 1 s for the client to close first: if we close while it still sends, Windows takes back our answer."""
        end = time.monotonic() + 1
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_WR)
            while (left := end - time.monotonic()) > 0:
                self.sock.settimeout(left)
                if not self.sock.recv(65_536):
                    return

    def hang_up(self):
        """Also wakes up the thread of this connection, wherever it waits. On Windows, a mere shutdown() does not."""
        self.sock.close()


def _routes(*owners):
    """[(pattern of the path, {method: (owner, name of the function, its fields)})] from the functions marked with _request."""
    found = {}
    for owner in owners:
        for name, function in vars(owner).items():
            if line := getattr(function, "request", ""):
                method, path = line.split()
                fields = {k: p for k, p in inspect.signature(function).parameters.items() if k != "self"}
                found.setdefault(path, {})[method] = owner, name, fields
    return [(re.compile(re.sub(r"<(\w+)>", r"(?P<\1>[^/]+)", path)), methods) for path, methods in found.items()]


ROUTES = _routes(_Client, Services)


def _find(method, path):
    """Owner, name and fields of the function for a request, and the names in its path."""
    found, methods = next(((m, methods) for pattern, methods in ROUTES if (m := pattern.fullmatch(path))), (None, {}))
    if not found:
        raise _Refused(404, "BAD_REQUEST", "no such path, see docs/API.md")
    if method not in methods:
        raise _Refused(405, "BAD_REQUEST", f"use {' or '.join(methods)}", f"Allow: {', '.join(methods)}")
    names = {key: _decoded(name) for key, name in found.groupdict().items()}
    if not all(NAME.fullmatch(name) for name in names.values()):
        raise _Refused(400, "BAD_REQUEST", "a name in the path has 1 to 255 letters, digits, spaces, «-», «_» or «.»")
    return *methods[method], names


def _decoded(name):
    """«Zo%C3%AB» -> «Zoë», once and no more. What is not UTF-8 becomes a character that no name may have."""
    return re.sub(rb"%([0-9A-Fa-f]{2})", lambda code: bytes([int(code[1], 16)]), name.encode()).decode("utf-8", "replace")


def _read_query(query):
    """«width=300&fps=2.5» -> {"width": 300, "fps": 2.5}"""
    given = dict(pair.partition("=")[::2] for pair in query.split("&") if pair)
    return {k: int(v) if re.fullmatch(r"[0-9]{1,9}", v) else float(v) if re.fullmatch(r"[0-9]{1,9}\.[0-9]{1,9}", v) else _decoded(v) for k, v in given.items()}


def _checked(fields, names, given):
    """The arguments for a function, or a hint for the client that says which field is wrong. names come from the path and win."""
    if "body" in fields:
        return {**names, "body": given}
    fields = {k: f for k, f in fields.items() if k != "stop" and k not in names}
    for name in given:
        if name not in fields:
            raise _Refused(400, "BAD_REQUEST", f"unknown field «{name[:40]}», possible: {', '.join(fields) or 'none'}")
    for name, field in fields.items():
        if name not in given and field.default is field.empty:
            raise _Refused(400, "BAD_REQUEST", f"«{name}» is missing")
        if name in given and not _fits(given[name], field.annotation):
            raise _Refused(400, "BAD_REQUEST", f"«{name}» must be {getattr(field.annotation, '__name__', field.annotation)}")
    return {**names, **given}


def _fits(value, kind):
    if isinstance(kind, UnionType):
        return any(_fits(value, k) for k in get_args(kind))
    if get_origin(kind) is list:
        return isinstance(value, list) and all(_fits(v, *get_args(kind)) for v in value)
    return type(value) is kind or (kind is float and type(value) is int)  # exactly: for Python, True is a number too


def _within(name, value, low, high):
    if not low <= value <= high:
        raise _Refused(400, "BAD_REQUEST", f"«{name}» must be between {low:g} and {high:g}")
    return value


def broken(e):
    detail = mistake(e)
    log.error("mistake in a service: %s", detail)
    return _Refused(500, "INTERNAL", detail)


def _event(kind, data):
    return b"event: %s\ndata: %s\n\n" % (kind.encode(), _json(data))


def _json(value):
    """Without NaN, where other languages stop reading. Half a character, cut off by the text recognition, becomes «?»."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=dataclasses.asdict).encode("utf-8", "replace")
