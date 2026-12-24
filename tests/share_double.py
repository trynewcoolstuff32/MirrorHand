# SPDX-License-Identifier: FSL-1.1-MIT
"""Stands in for the iPhone in the tests of mirrorhand.share: a web client, and a phone with apps, a clipboard and Safari.
Everything it does with the page goes through a real connection to the real server."""

import contextlib
import http.client
import json
import threading

from mirrorhand.model import Element, Outcome, Screen


class Web:
    """Talks to the server like the page does."""

    def __init__(self, url, address="127.0.0.1"):
        self.host, _, rest = url.removeprefix("http://").partition("/")
        self.root, self.address = "/" + rest, address

    def connect(self):
        return http.client.HTTPConnection(self.host, timeout=10, source_address=(self.address, 0))

    def ask(self, method, path, body=None, headers=None):
        """-> (status, headers, content)"""
        c = self.connect()
        try:
            c.request(method, self.root + path, json.dumps(body) if isinstance(body, dict) else body, headers or {})
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    def json(self, path, body=None):
        status, _, content = self.ask("GET" if body is None else "POST", path, body)
        if status != 200:
            raise ConnectionError(f"{path}: {status}")
        return json.loads(content)

    def begin(self, name, size, modified=1, nth=0):
        return self.json("begin", {"name": name, "size": size, "modified": modified, "nth": nth})

    def send(self, name, content, nth=0):
        """One file from start to end. -> the last answer"""
        state = self.begin(name, len(content), nth=nth)
        if "error" in state or state["done"]:
            return state
        status = self.ask("PUT", f"up/{state['id']}/{state['at']}", content[state["at"]:])[0]
        if status != 200:
            raise ConnectionError(f"up: {status}")
        return self.begin(name, len(content), nth=nth)


class Page:
    """An open page of MirrorHand."""

    def __init__(self, url, phone):
        self.web, self.phone, self.focused = Web(url), phone, phone.focus_at_once
        if self.web.ask("GET", "")[0] != 200:
            raise ConnectionError(url)
        self.kind = self.web.json("state")["kind"]
        self.report("ready")

    def report(self, event):
        return self.web.json("event", {"name": event})

    def copy(self):
        self.phone.text, self.phone.files = self.web.json("state")["text"], []
        self.report("copied")

    def paste(self):
        with contextlib.suppress(ConnectionError):
            if self.phone.text:
                self.web.json("paste", {"text": self.phone.text})
            fine = [self.web.send(name, content, nth).get("done") for nth, (name, content) in enumerate(self.phone.files)]
            self.report("pasted" if all(fine) else "failed")

    def tap(self):
        self.focused = True
        if self.kind == "copy":
            self.copy()

    def keys(self, combo):
        if self.focused and self.kind == "copy" and combo == "cmd+c":
            self.copy()
        if self.focused and self.kind == "paste" and combo == "cmd+v" and (self.phone.text or self.phone.files):
            self.report("pasting")  # like in the real page the PC hears about the key at once and about the content later
            threading.Thread(target=self.paste, daemon=True).start()


class Iphone:
    """Apps in the order of their last use. steps: what it was told to do."""

    def __init__(self, front="Notes"):
        self.pages = {"Notes": "Shopping list for tomorrow: milk, bread and apples", "Mail": "Inbox with three unread messages from the library",
                      "Home": "Calendar Photos Camera Maps Weather Clock"}
        self.apps = list(dict.fromkeys([front, "Mail", "Safari"]))
        self.tabs = ["Weather for the weekend: sunshine with some clouds"]  # of Safari: words, or a page of MirrorHand
        self.text, self.files = "", []  # the clipboard
        self.typed = None  # what is in the address field
        self.switcher, self.edge = False, 130  # edge: where the card of the app in front begins
        self.disturbed = 0  # how often a page of the person in Safari was touched
        self.steps, self.hooks = [], {}  # start of a step: what happens just before it
        self.focus_at_once = self.gesture_works = self.switcher_works = self.loads = True

    @property
    def page(self):
        """The page of MirrorHand, if it is in front."""
        return self.tabs[-1] if self.apps[0] == "Safari" and isinstance(self.tabs[-1], Page) else None

    def screen(self):
        """Two words in each line. In the app switcher the page is a card of 0.65 of its size, and left of it one sees a piece of the one before."""
        words = (self.pages.get(self.apps[0]) or (f"MirrorHand page for {self.page.kind}" if self.page else self.tabs[-1])).split()
        lines = [Element("text", 250, 300 + 60 * i, 200, 20, " ".join(words[2 * i:2 * i + 2])) for i in range((len(words) + 1) // 2)]
        if self.switcher:
            lines = [Element("text", self.edge + 0.65 * e.x, 190 + 0.65 * e.y, 0.65 * e.w, 0.65 * e.h, e.text) for e in lines]
            lines.append(Element("text", 30, 400, 50, 13, self.pages.get(self.apps[1], "")[:7]))
        return Screen((Element("text", 60, 40, text="19:41 Provider"), *lines), 1085.0)

    def picture(self):
        raise NotImplementedError

    def do(self, step):
        self.steps.append(step.source)
        for start in [s for s in self.hooks if step.source.startswith(s)]:
            self.hooks[start]()
        getattr(self, f"do_{step.name}")(step)
        return Outcome(step)

    def to_front(self, app):
        if self.page:
            self.page.report("hidden")
        self.apps = [app, *(a for a in self.apps if a != app)]

    def do_open(self, step):
        self.to_front(step.text)

    def do_apps(self, _):
        self.switcher = self.switcher_works

    def do_swipe(self, step):
        x0, y0, x1, y1 = step.numbers
        assert x1 - x0 >= 200 and y0 == y1 > 1060, step.source  # noqa: PT018
        if self.gesture_works:
            self.to_front(self.apps[1])

    def do_tap(self, step):
        if self.switcher:
            self.switcher = False
            if step.target.at[0] < self.edge:
                self.to_front(self.apps[1])
        elif self.page:
            self.page.tap()
        elif self.apps[0] == "Safari":
            self.disturbed += 1

    def do_type(self, step):
        if self.typed is None:
            self.pages[self.apps[0]] += step.text
        else:
            self.typed += step.text

    def do_key(self, step):
        for combo in step.text.split():
            if combo == "cmd+t":
                self.tabs.append("Favourites")
            elif combo == "cmd+l":
                self.typed = ""
            elif combo == "enter":
                self.load(self.typed)
                self.typed = None
            elif combo == "cmd+w":
                self.tabs.pop()
            elif self.page:
                self.page.keys(combo)
            elif combo == "cmd+v":
                self.pages[self.apps[0]] += self.text

    def load(self, url):
        self.tabs[-1] = Page(url, self) if self.loads else "Safari cannot open the page because it could not connect"
