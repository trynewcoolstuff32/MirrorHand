# SPDX-License-Identifier: FSL-1.1-MIT
"""What happened on the iPhone, step by step: one folder per session in store.home()/sessions, with steps.jsonl and pictures.

It runs beside every step of an AI. So it never raises, never makes a step wait for the disk, and gives up pictures
before steps and steps before memory. Nothing leaves this PC. mirrorhand.report makes replays and reports from it.
"""

import atexit
import contextlib
import hashlib
import io
import itertools
import json
import math
import queue
import re
import shutil
import threading
import time
from dataclasses import dataclass, replace

from PIL import Image

from mirrorhand import __version__, store
from mirrorhand.model import Element, PhoneError, Screen

KEEP_DAYS = 7
KEEP_BYTES = 500_000_000
PAUSE = 30 * 60  # s; a step after a longer silence begins a new session
LONGEST = 500  # steps in a session; a replay with more pictures is slow to open
BACKLOG = 6  # steps whose pictures may wait for a slow disk; two pictures of an iPhone take 20 MB of memory
KEPT_WIDTH = 750  # px; sharp in a replay on a high resolution display, 50 to 200 kB
STAMP = r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(-\d+)?"
LONE_KEY = re.compile(r"(?<!\S)(?:shift\+)?\S(?!\S)")
WORD = re.compile(r"\w+")


def estimate(text="", size=(0, 0)):
    """About how many tokens a text and a picture cost an AI: one per 3 characters, one per 28 × 28 pixels. Only the AI's maker knows better."""
    return math.ceil(len(text) / 3) + math.ceil(size[0] / 28) * math.ceil(size[1] / 28)


def hider(typed, least=4):
    """A function that replaces typed texts by their length wherever they stand, and also any three words of them in a row.

    Screens wrap and shorten long texts, and text recognition misreads some letters. Texts shorter than least would hit ordinary words.
    """
    whole = sorted({t.strip() for t in typed if len(t.strip()) >= least}, key=len, reverse=True)
    runs = {tuple(w[i:i + n]) for t in whole for w in [WORD.findall(t.lower())] for n in (2, 3) for i in range(len(w) - n + 1)}

    def hide(text):
        text = str(text)
        for t in whole:
            if t.lower() in text.lower():
                text = re.sub(rf"(?<!\w){re.escape(t)}(?!\w)", lambda m: f"({len(m[0])} characters)", text, flags=re.I)
        words, spans = list(WORD.finditer(text)), []
        n = 2 if len(words) == 2 else 3  # the last line of a text may have only two words
        for i in range(len(words) - n + 1):
            if tuple(w[0].lower() for w in words[i:i + n]) in runs:
                start = spans.pop()[0] if spans and words[i].start() < spans[-1][1] else words[i].start()
                spans.append((start, words[i + n - 1].end()))
        for start, end in reversed(spans):
            text = f"{text[:start]}({end - start} characters){text[end:]}"
        return text

    return hide


def _number(value):
    """Short, and valid in JSON for every reader: whole numbers without a point, None for what is no number."""
    if value is None or not math.isfinite(value := float(value)):
        return None
    return int(value) if value.is_integer() else round(value, 1)


def _name(thing):
    """What a person would call it: its text, otherwise its place."""
    if not thing or thing.text:
        return thing.text if thing else ""
    x, y = (thing.x, thing.y) if isinstance(thing, Element) else thing.at or (None, None)
    return f"#{thing.n}" if x is None else f"{x:.0f},{y:.0f}"


def _places(step, target):
    """Where the finger was: one point, or two for a drag."""
    points = [step.numbers[:2], step.numbers[2:]] if step.name == "swipe" else [(target.x, target.y)] if target else [step.target and step.target.at]
    points.append(step.to and step.to.at)
    return [[_number(v) for v in p] for p in points if p]


class Journal:
    """The record of one program. Two programs, such as Claude and Codex, write two sessions."""

    def __init__(self, about=dict):
        """about: called at the start of each session, returns at once what is known about the iPhone, such as {"model": "iPhone14,8", "ios": "26.1"}."""
        self.problem = ""  # why the last step is not stored completely
        self._about = about
        self._settings, self._title = {}, ""
        self._typed, self._hide = [], hider([])  # what was typed is only in memory
        self._file, self._unwritten = None, b""
        self._lost = self._told = 0  # steps that could not be noted, and how many of them the file mentions
        self._queue = queue.Queue(1000)
        self._thread = threading.Thread(target=self._work, name="journal", daemon=True)
        self._thread.start()
        atexit.register(self.close)

    def step(self, outcome, who="", before=None, after=None, tokens=None, error=None, delays=None):
        """Note a step and return at once.

        outcome: from phone.do; for a failed step Outcome(step) and the error. who: "Claude", "Codex" or "human".
        before, after: the screens; nobody may draw into their pictures afterwards. tokens: what the step cost the AI, otherwise estimated.
        delays: ms since the start of the step until the finger touched, the picture changed and stood still: {"touch": 64, "change": 180, "still": 380}.
        """
        with contextlib.suppress(Exception):
            if self._queue.qsize() >= BACKLOG:
                before, after = (s and replace(s, picture=None) for s in (before, after))
        try:
            self._queue.put_nowait((time.time(), outcome, who, before, after, tokens, error, delays))
        except (queue.Full, queue.ShutDown):
            self._lost += 1

    def begin(self, title=""):
        """The next step starts a new session, for example one for each version of an app that is tested."""
        with contextlib.suppress(queue.Full, queue.ShutDown):
            self._queue.put_nowait(str(title))

    def flush(self, seconds=3.0):
        """Wait until every step so far is on the disk. False if that did not work in time."""
        done = threading.Event()
        try:
            self._queue.put(done, timeout=seconds)
        except (queue.Full, queue.ShutDown):
            return False
        return done.wait(seconds)

    def close(self, seconds=3.0):
        """Write what is waiting and stop. Happens by itself when the program ends."""
        atexit.unregister(self.close)
        self._queue.shutdown()
        self._thread.join(seconds)

    def _work(self):
        with contextlib.suppress(Exception):
            _prune()
            _webp(Image.new("RGB", (8, 8)))  # Pillow loads its writers when first used, 60 ms that would hold up the first step
        with contextlib.suppress(queue.ShutDown):
            while True:
                try:
                    item = self._queue.get(timeout=1 if self._unwritten else PAUSE)
                except queue.Empty:
                    item = None
                self._handle(item)
        self._push()
        self._end()

    def _handle(self, item):
        """item: a step, the title of the next session, an event to set once everything is written, or None if nothing came for a while."""
        if item is None and not self._unwritten:
            self._end()  # now a person can rename or delete the folder
            _prune()
        elif isinstance(item, str):
            self._push()
            self._end()
            self._title = item
        elif not isinstance(item, threading.Event):
            self.problem = ""
            try:
                if item:
                    self._note(*item)
            except Exception as e:  # whatever it is, the next step gets its chance
                self._lost += 1
                self.problem = f"{type(e).__name__}: {e}"
        self._push()
        if isinstance(item, threading.Event) and not self._unwritten:
            item.set()

    def _note(self, t, outcome, who, before, after, tokens, error, delays):
        self._settings = store.load("settings.json", self._settings)  # each time: the human can switch it off at any moment
        wishes = self._settings.get("journal", {})
        on = isinstance(wishes, dict) and wishes.get("on", True) is True  # what is not clearly a yes counts as a no
        if self._file and (t - self._last > PAUSE or self._steps >= LONGEST or not on):
            self._push()
            self._end()
        if not on:
            return
        if not self._file:
            self._begin(t)
        step, target, lost = outcome.step, outcome.target, self._lost
        source, text, typed = self._words(step)
        own = hider(typed, 1)  # in what the step itself says, even a short text is the typed one
        place = _name(step.target if step.target and step.target.text else target or step.target)
        line = {
            "t": round(t, 3), "who": str(who or ""), "name": step.name, "step": source,
            "typed": typed if wishes.get("typed") is True else [len(v) for v in typed],
            "what": self._hide(place or text or " ".join(f"{n:g}" for n in step.numbers if step.name == "wait")),
            "more": self._hide(_name(step.to) or (text if place else "")),
            "at": _places(step, target), "answer": self._hide(own(outcome.text))[:2000], "ms": _number(outcome.ms),
            "tokens": int(estimate(step.source + outcome.text) if tokens is None else tokens),
            "delays": {k: n for k, v in (delays or {}).items() if (n := _number(v)) is not None},
            "error": error and [getattr(error, "code", type(error).__name__), self._hide(own(getattr(error, "detail", error)))[:2000]],
            "before": before and self._keep(before), "after": after and self._keep(after), "lost": (lost - self._told) or None,
        }
        self._line({k: v for k, v in line.items() if v not in (None, "", [], {})})
        self._last, self._told = t, lost
        self._steps += 1

    def _words(self, step):
        """The step as it may be written down, its text, and what it typed."""
        source, text, typed = step.source, step.text, []
        if step.name in ("type", "paste"):
            source, text, typed = f"{step.name} ({len(text)} characters)", "", [text]
        elif step.name == "skill":
            typed = list(step.options.values())
            source = " ".join(["skill", text, *(f"{k}=({len(v)} characters)" for k, v in step.options.items())])
        elif step.name == "key":  # letters and digits one by one could be a code
            source, text = LONE_KEY.sub("•", source), LONE_KEY.sub("•", text)
        if typed:
            self._typed = [*self._typed, *typed][-100:]
            self._hide = hider(self._typed)
        for part in (text, step.target and step.target.text, step.to and step.to.text):
            if part and (hidden := self._hide(part)) != part:  # a line of a longer text is only recognised when it stands alone
                source = source.replace(part, hidden) if part in source else f"{step.name} {hidden}"
        return self._hide(source), text, typed

    def _keep(self, screen):
        """Store a screen once, however often it comes. Returns its number."""
        height = _number(screen.height)
        elements = [[e.kind, *(_number(v) or 0 for v in (e.x, e.y, e.w, e.h)), self._hide(e.text), e.state] for e in screen.elements]
        content = hashlib.blake2b(json.dumps([elements, height]).encode())
        picture = None
        try:
            picture = screen.picture and _small(screen.picture)
            content.update(picture.tobytes() if picture else b"")
        except Exception as e:  # a picture that cannot be read costs only itself
            self.problem = f"{type(e).__name__}: {e}"
        number = self._screens.setdefault(content.digest(), len(self._screens) + 1)
        if number > self._stored:
            self._stored = number
            path = self._folder / f"{number:04d}.webp"
            try:
                if picture:
                    path.write_bytes(_webp(picture))
            except OSError as e:
                picture = None
                self.problem = f"{type(e).__name__}: {e}"
                with contextlib.suppress(OSError):
                    path.unlink()
            self._line({"screen": number, "height": height, "picture": bool(picture), "elements": elements})
        return number

    def _begin(self, t):
        _prune()
        self._folder = new_folder("sessions", t)
        # Open until the session ends: nobody can lock it away, and no other program cleans up a folder with an open file.
        self._file = io.FileIO(self._folder / "steps.jsonl", "x")
        self._size, self._steps, self._last = 0, 0, t
        self._screens, self._stored = {}, 0
        about, title, self._title = {}, self._title, ""
        with contextlib.suppress(Exception):
            about = dict(self._about())
        self._line({"format": 1, "started": round(t, 3), "title": title, "version": __version__, "about": about})

    def _line(self, value):
        self._unwritten += json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8", "replace") + b"\n"

    def _push(self):
        """What a full disk or a locked file refuses stays in memory and is tried again."""
        if self._unwritten:
            try:
                self._file.seek(self._size)  # a refused attempt may have left a part, which is now written over
                n = self._file.write(self._unwritten)
                self._size, self._unwritten = self._size + n, self._unwritten[n:]
            except OSError as e:
                self.problem = f"{type(e).__name__}: {e}"

    def _end(self):
        file, self._file, self._unwritten = self._file, None, b""
        with contextlib.suppress(OSError):  # a network drive may say only now that it lost something
            if file:
                file.close()


def new_folder(kind, t):
    """Named after the time. Two programs can want one in the same second."""
    base = store.home() / kind
    base.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(t))
    for n in itertools.count(1):
        folder = base / (stamp if n == 1 else f"{stamp}-{n}")
        with contextlib.suppress(FileExistsError):
            folder.mkdir()
            return folder


def _small(picture):
    """Always a copy: saving leaves marks in the object, and the caller may be using it in another thread."""
    width = min(picture.width, KEPT_WIDTH)
    return picture.resize((width, round(picture.height * width / picture.width)))


def _webp(picture):
    out = io.BytesIO()
    picture.save(out, "WEBP", quality=85, method=2)
    return out.getvalue()


def _folders(pattern):
    """In sessions, those with such a name."""
    base = store.home() / "sessions"
    with contextlib.suppress(OSError):
        return [folder for folder in base.iterdir() if re.fullmatch(pattern, folder.name)]
    return []


def _prune():
    """Delete sessions older than KEEP_DAYS and, from the oldest on, what exceeds KEEP_BYTES. A folder that a person renamed stays."""
    found, total = [], 0
    for folder in _folders(STAMP + r"(\.old)?"):
        with contextlib.suppress(OSError):
            steps = folder / "steps.jsonl"
            found.append(((steps if steps.exists() else folder).stat().st_mtime, folder))
    for last, folder in sorted(found, reverse=True):
        with contextlib.suppress(OSError):
            if folder.suffix != ".old":
                total += sum(f.stat().st_size for f in folder.iterdir())
                if total <= KEEP_BYTES and time.time() - last <= KEEP_DAYS * 86400:
                    continue
                folder = folder.rename(folder.with_name(folder.name + ".old"))  # Windows refuses this while a program has a file in it open
            shutil.rmtree(folder)


@dataclass(frozen=True)
class Session:
    """A session read back. steps and screens are the lines of steps.jsonl."""

    name: str  # of its folder
    title: str
    started: float
    about: dict
    steps: list[dict]
    screens: dict[int, dict]

    @property
    def folder(self):
        return store.home() / "sessions" / self.name

    def picture(self, number):
        """The stored picture as a WebP file, or None."""
        with contextlib.suppress(OSError):
            return (self.folder / f"{number:04d}.webp").read_bytes() if self.screens.get(number, {}).get("picture") else None

    def screen(self, number):
        """The screen with this number, or None if there is none. Its picture is None if it was not stored or is damaged."""
        if number not in self.screens:
            return None
        found, picture = self.screens[number], None
        with contextlib.suppress(OSError, Image.DecompressionBombError):
            picture = Image.open(io.BytesIO(self.picture(number) or b"")).convert("RGB")
        return Screen(tuple(Element(*e) for e in found["elements"]), found["height"], picture)


def _names():
    """Newest first. A name that a person added to the time belongs to it: «2026-12-22_10-00-00 version 1.2». The local API takes only these characters."""
    return sorted((folder.name for folder in _folders(STAMP + r"( [\w .-]+)?")), reverse=True)


def _last_change(name):
    with contextlib.suppress(OSError):
        return (store.home() / "sessions" / name / "steps.jsonl").stat().st_mtime
    return 0


def _lines(name, skip=None):
    for line in (store.home() / "sessions" / name / "steps.jsonl").read_bytes().split(b"\n"):
        if not (skip and line.startswith(skip)):
            with contextlib.suppress(ValueError):  # torn by a crash or a full disk
                value = json.loads(line)
                if isinstance(value, dict):
                    yield value


def read(name="", screens=True):
    """A session by its name, or the one with the latest step. screens=False leaves out what the steps saw, which is enough for a list."""
    names = _names()
    for found in sorted(names, key=_last_change, reverse=True) if not name else [name] if name in names else []:  # any other name could lead elsewhere
        first, steps, seen = {}, [], {}
        with contextlib.suppress(OSError):
            for line in _lines(found, None if screens else b'{"screen"'):
                if {"screen", "height", "elements"} <= line.keys():
                    seen[line["screen"]] = line
                elif {"t", "name", "step"} <= line.keys():
                    steps.append(line)
                elif "started" in line:
                    first = line
        if steps:
            return Session(found, first.get("title", ""), first.get("started", steps[0]["t"]), first.get("about", {}), steps, seen)
    raise PhoneError("NO_SESSION", name or "nothing has been recorded yet")


def sessions():
    """All sessions, newest first: [{"id", "title", "started", "seconds", "who", "steps", "failed", "tokens"}]. id is the name for read()."""
    out = []
    for name in _names():
        with contextlib.suppress(PhoneError):
            s = read(name, screens=False)
            out.append({
                "id": name, "title": s.title, "started": s.started, "seconds": round(s.steps[-1]["t"] - s.started, 1),
                "who": sorted({x["who"] for x in s.steps if "who" in x}), "steps": len(s.steps),
                "failed": sum("error" in x for x in s.steps), "tokens": sum(x.get("tokens", 0) for x in s.steps)})
    return out
