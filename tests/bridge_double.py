# SPDX-License-Identifier: FSL-1.1-MIT
"""Stands in for the Shortcuts app in the tests of mirrorhand.bridge. It reads the table in docs/SHORTCUT.md and carries it out line by line,
over real connections. So a mistake in the guide is a failed test. What nobody has checked on a device yet is marked with «assumed»."""

import copy
import hashlib
import http.client
import json
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from email.message import Message
from pathlib import Path

import share_double

from mirrorhand.model import Element, PhoneError, Screen

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "SHORTCUT.md"
ROW = re.compile(r"^\| (\d+) \| ((?:· )*)([A-Za-z ]+) \|(?: (.*))? \|$", re.M)
REF = re.compile(r"\*\*(\d+)\*\*")


@dataclass(frozen=True)
class Item:
    """A file on its way from one action to the next."""

    name: str
    kind: str
    data: bytes

    def __str__(self):  # what a text field makes of it
        return self.data.decode("utf-8", "replace")


def note(text):
    """assumed: iOS makes a file of a text that is sent as a file, and calls it like this."""
    return Item("Text.txt", "text/plain", text.encode())


class Failed(Exception):
    """iOS ends the shortcut and shows an error."""


class _Stop(Exception):
    pass


class Shortcut:
    """text: for step 1. ask: whether the steps for a model were added as well."""

    def __init__(self, iphone, text, ask=False, address="127.0.0.1"):
        self.iphone, self.text, self.address = iphone, text, address
        rows = [(int(n), dots.count("·"), name, settings or "") for n, dots, name, settings in ROW.findall(GUIDE.read_text("utf-8"))]
        assert [row[0] for row in rows] == list(range(1, 34)), "the table is not complete"
        self.rows = rows if ask else rows[:30]
        self.connection, self.requests = None, []

    def run(self, shared=()):
        """shared: what comes from the share sheet. Raises Failed."""
        self.results, self.variables = {}, {"Shortcut Input": [*shared]}
        try:
            self.block(0, 0)
        except _Stop:
            pass
        except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
            raise Failed(repr(e)) from e
        finally:
            if self.connection:
                self.connection.close()
                self.connection = None

    def block(self, at, depth):
        """The actions from this line on that stand equally deep. Those below an action belong to it."""
        while at < len(self.rows) and self.rows[at][1] >= depth:
            number, _, name, settings = self.rows[at]
            inner = at + 1
            at = next((i for i in range(inner, len(self.rows)) if self.rows[i][1] <= depth), len(self.rows))
            action = getattr(self, "do_" + name.lower().replace(" ", "_"))
            self.results[number] = action(settings, lambda inner=inner: self.block(inner, depth + 1)) if at > inner else action(settings)

    def value(self, settings):
        """The result that a setting names first."""
        return self.results[int(REF.search(settings)[1])]

    # The actions

    def do_text(self, settings):
        return "".join(str(self.results[int(n)]) for n in REF.findall(settings)) or self.text

    def do_generate_hash(self, settings):
        assert settings.startswith("SHA256 of ")
        return hashlib.sha256(str(self.value(settings)).encode()).hexdigest()

    def do_set_variable(self, settings):
        name, source = re.fullmatch(r"`(\w+)` to (.+)", settings).groups()
        value = self.value(source) if REF.match(source) else self.variables[source.strip("`")]
        self.variables[name] = value if isinstance(value, list) else [value]

    def do_repeat(self, settings, inside):
        for _ in range(int(re.fullmatch(r"(\d+) times", settings)[1])):
            inside()

    def do_repeat_with_each(self, settings, inside):
        for item in self.variables[re.fullmatch(r"item in `(\w+)`", settings)[1]]:
            self.variables["Repeat Item"] = item
            inside()

    def do_get_dictionary_value(self, settings):
        return json.loads(str(self.value(settings))).get(re.match(r"value for `(\w+)` in ", settings)[1])

    def do_if(self, settings, inside):
        if str(self.value(settings)) == re.fullmatch(r"\*\*\d+\*\* is `(\w+)`", settings)[1]:
            inside()

    def do_stop_shortcut(self, _):
        raise _Stop

    def do_save_file(self, settings):
        self.iphone.save(self.value(settings))

    def do_save_to_photo_album(self, settings):
        self.iphone.photos.append(self.value(settings))

    def do_copy_to_clipboard(self, settings):
        value = self.value(settings)
        self.iphone.text, self.iphone.files = ("", [(value.name, value.data)]) if isinstance(value, Item) else (value, [])

    def do_get_clipboard(self, _):
        if not self.iphone.lends_clipboard:
            raise ValueError("the clipboard is not for this shortcut")
        files = [Item(name, "image/png" if name.endswith(".png") else "application/octet-stream", data) for name, data in self.iphone.files]
        return files + ([note(self.iphone.text)] if self.iphone.text else [])

    def do_show_notification(self, settings):
        self.iphone.notes.append(str(self.value(settings)))

    def do_run_shortcut(self, settings):
        assert settings.startswith("`MirrorHand Ask`, input ")
        return note(self.iphone.model(str(self.value(settings))))

    def do_get_contents_of_url(self, settings):
        url, form = str(self.value(settings)), None
        if "Under" in settings:
            assert re.search(r"Method `POST`, Request Body `Form`, one field of the type File with the key `file` and the value `Repeat Item`", settings)
            form = self.variables["Repeat Item"]
        return self.fetch(url, form)

    def fetch(self, url, form=None):
        """The status counts for nothing: Shortcuts takes what comes back, whatever it is."""
        host, path = re.fullmatch(r"http://([^/]+)(/[^#]*)(?:#.*)?", url).groups()  # what stands behind # is never sent
        headers, body = {"Host": host, "Accept-Language": self.iphone.language, "User-Agent": "BackgroundShortcutRunner"}, None
        if form:
            edge = f"Boundary-{uuid.uuid4()}"
            headers["Content-Type"] = f"multipart/form-data; boundary={edge}"
            about = f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{form.name}"\r\nContent-Type: {form.kind}\r\n\r\n'
            body = about.encode() + form.data + f"\r\n--{edge}--\r\n".encode()
        self.requests.append(path)
        self.iphone.hook(path, form)
        for again in (False, True):
            fresh = not self.connection
            if fresh:
                port = int(host.rpartition(":")[2])
                self.connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30, source_address=(self.address, 0))
            try:
                self.connection.request("POST" if form else "GET", path, body, headers)
                answer = self.connection.getresponse()
                about, content = Message(), answer.read()
                about["Content-Disposition"] = answer.headers.get("Content-Disposition", "")
                name = about.get_filename(path.rpartition("/")[2] or "file")
                return Item(name, answer.headers.get_content_type(), content)
            except (OSError, http.client.HTTPException):
                self.connection.close()
                self.connection = None
                if fresh or again or form:  # assumed: iOS asks once more if a connection from before was closed in the meantime
                    raise


class Iphone(share_double.Iphone):
    """Has the shortcut as well. shortcut: None if it is not installed."""

    def __init__(self, front="Notes"):
        super().__init__(front)
        self.shortcut, self.runs, self.errors, self.running = None, [], [], []
        self.saved, self.photos, self.notes = [], [], []
        self.picture = None  # what the mirroring shows, for whoever looks at it and not at screen()
        self.language, self.lets_save, self.lends_clipboard = "de-CH,de;q=0.9", True, True
        self.search, self.search_stays = False, False  # the search of the iPhone: open now, and still open after a start from it
        self.model = lambda question: f"answer to {question}"
        self.hook = lambda path, form: None  # what happens before a request
        self.meanwhile = lambda: None  # as in mirrorhand.phone: called while something waits

    def save(self, item):
        if not self.lets_save:
            raise ValueError("no folder without the cloud drive")
        self.saved.append(item)

    def start(self, shared=()):
        """Starts it like a tap, a share sheet or an automation does. assumed: also while it is running already"""
        shortcut = copy.copy(self.shortcut)

        def run():
            self.running.append(shortcut)
            try:
                shortcut.run(shared)
            except Failed as e:
                self.errors.append(e)
            finally:
                self.running.remove(shortcut)

        self.runs.append(threading.Thread(target=run, daemon=True))
        self.runs[-1].start()

    def lock(self):
        """iOS ends every shortcut."""
        for shortcut in [*self.running]:
            shortcut.connection.sock.shutdown(socket.SHUT_RDWR)

    def finish(self, seconds=60):
        """Waits until every shortcut has ended."""
        end = time.monotonic() + seconds
        for run in self.runs:
            run.join(max(0, end - time.monotonic()))
            assert not run.is_alive(), "the shortcut is still running"

    def screen(self):
        if self.search:
            return Screen((Element("text", 60, 40, text="19:41 Provider"), Element("text", 250, 900, text="mirrorhand Search the web")), 1085.0)
        return super().screen()

    def do_open(self, step):
        if step.text != "MirrorHand":
            self.search = False
            return super().do_open(step)
        if not self.shortcut:
            raise PhoneError("NOT_FOUND", "no app «MirrorHand»")
        self.search = self.search_stays
        self.start()

    def do_key(self, step):
        if step.text == "cmd+space":
            self.search = not self.search
        elif step.text == "cmd+v" and not self.page and self.files:
            self.pages[self.apps[0]] += "".join(f" [{name}]" for name, _ in self.files)
        elif not self.search:
            super().do_key(step)
