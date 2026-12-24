# SPDX-License-Identifier: FSL-1.1-MIT
"""The shortcut «MirrorHand» on the iPhone: files, clipboard, notifications and a language model, without Safari coming to the front.

    bridge = Bridge(got)                 got(Clip) gets what a person sends from the iPhone
    bridge.start()                       until bridge.close()
    bridge.invite(id)                    -> the text that belongs into the shortcut on this iPhone
    bridge.came(id), bridge.left()       whenever the iPhone connects over Bluetooth and when it goes; came() -> whether that is news
    bridge.send_files(paths, phone)      -> None, or a page as from share.send_files() if the shortcut has not done it
    bridge.text_to_phone(text, phone)    -> «typed», «pasted» or «copied»
    bridge.paste(path, phone)            a file into the app in front -> «pasted», «copied», or None if the shortcut has not done it
    bridge.from_phone(phone)             -> Clip
    bridge.awake()                       whether the shortcut waits for something to do: then all of this shows nothing on the iPhone. With
                                         quiet=True, nothing is done otherwise
    bridge.ask(text, phone)              -> the answer of a model on the iPhone, None without one

The shortcut asks this PC what to do, does it and asks again, which is the receipt. When there is nothing left to do, this PC leaves the
question open for a while instead of ending it. Everything is decided here, so the shortcut never has to change. If it is missing or
silent, the way over Safari is taken: slower, but no error. See docs/SHORTCUT.md.
"""

import argparse
import contextlib
import hashlib
import ipaddress
import logging
import math
import mimetypes
import re
import secrets
import select
import shutil
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from email import message_from_string
from email.utils import encode_rfc2231
from pathlib import Path

from mirrorhand import devices, network, share, store
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError, mistake
from mirrorhand.share import BLOCK, MAX_BYTES, MAX_TEXT, SPARE, Clip
from mirrorhand.steps import parse, quote

NAME = "MirrorHand"  # of the shortcut
PORT = 8767  # stands in the shortcut
FILE = "bridge.json"  # {id of the iPhone: {"key", "works"}}
COMES = 6.0  # s until the shortcut must have asked for the first time
PATIENCE = 20.0  # s without a sign of life from it until this PC goes on without it
LIFE = 120.0  # s until its address ends: a person may take their time to answer a question from iOS
FRESH = 60.0  # s in which the answer to a greeting counts
GREETINGS = 64  # that wait for an answer
EXPECTED = 30.0  # s after a start from here, or after the iPhone has connected, in which it may come without a person having started it
SOON = 3.0  # s that Bluetooth may need longer than the shortcut that the iPhone starts when it connects, or between two starts by one search
QUIET = 600.0  # s an iPhone must have been away for its return to be news
MISSES, REST = 2, 3600.0  # what has failed so often in a row is left alone for so many seconds
LARGE = 100 * 2**20  # bytes; more goes through Safari, which writes to the disk what a shortcut keeps in memory
BUSY = 3.0  # s after a sign of life in which the shortcut counts as running
AWAKE = 600.0  # s after the last thing it has done in which the shortcut stays awake. 0: it never does
HOLD = 15.0  # s for which a question stays open. iOS waits 25 s at least, and this has to be shorter than PATIENCE
PROMPT = 3.0  # s in which a shortcut that was waiting has to come for what it was told, else iOS has ended it, for example with the lock
WAIT = "wait"  # a word that no shortcut knows: it does nothing and asks again
LOOK = 1.0  # s between two looks at the clock and at the own address
AGAIN = 30.0  # s between two questions how Windows rates the network. The answer takes it 0.2 s
SETTLES = 5.0  # s after joining a network until the second question: at first, Windows may not know it yet and call it public
NAMELESS = {"", "text", "clipboard", "zwischenablage"}  # what iOS calls a text that never was a file
WORDS = {  # on the iPhone, in English and German
    "connected": ("Connected to {}", "Mit {} verbunden"),
    "one": ("Saved: {}", "Gesichert: {}"),
    "more": ("{} files saved", "{} Dateien gesichert"),
    "ready": ("Set up: files and clipboard go to {} and back", "Eingerichtet: Dateien und Zwischenablage gehen zu {} und zurück"),
    "wrong": ("The clipboard has not reached {}. Check the shortcut", "Die Zwischenablage kam nicht bei {} an. Prüfe den Kurzbefehl"),
}
CLOSED = ("Windows treats this network as public, so the shortcut cannot reach this PC. Only if it is your own: Windows Settings > Network & internet > "
          "Properties > Network profile type > Private network. To allow the shortcut in this one network as it is: python -m mirrorhand.bridge --public yes")
TEST = "MirrorHand.txt", "This file came from your PC through the shortcut. You can delete it.\n"
WAY = re.compile(r"/([0-9a-f]{8})(?:/([0-9a-f]{24})/([0-9A-Fa-f]{64})(?:/([0-9]{1,6})/[^/?]*)?)?")
HOST = re.compile(r"[A-Za-z0-9._-]{1,253}:[0-9]{1,5}")

log = logging.getLogger(__name__)


def shut(net, allowed):
    """Whether the shortcut has to stay outside: in a café, the address of this PC is as private as at home. allowed: ids of networks"""
    return not net or net.category == network.PUBLIC and net.id not in allowed


@dataclass(eq=False)
class _Job:
    do: str  # a word that the shortcut knows: «save», «photo», «copy», «text», «notify», «clipboard» or «ask», or WAIT
    content: str | Path | tuple = "ok"  # what the iPhone fetches for it; a tuple is a key of WORDS and what belongs into the gap
    wanted: bool = False  # somebody here waits for what comes back
    patience: float = 0.0  # s without a sign of life from the shortcut; 0: the usual ones
    on_progress: object = None  # see Bridge
    device: str = ""
    until: float = math.inf  # after that there is no point in it
    done: bool = False
    clip: Clip = Clip()  # what has come back


@dataclass(eq=False)
class _Run:
    """The shortcut, from its first request to its last."""

    device: str
    address: str  # of the iPhone in the network
    door: str  # address for everything in this run
    german: bool
    began: float
    script: object = None  # yields one job after the other and gets what the iPhone has sent
    job: _Job | None = None
    do: str = ""  # what the shortcut was told last
    answer: dict = field(default_factory=dict)  # in which words
    number: int = 0
    fetched: bool = True  # whether it has got what belongs to that
    over: bool = False
    seen: float = 0.0
    awake: bool = False  # it may wait for something to do
    useful: float = 0.0  # when it was told to do something last
    asked: int = 0  # how many questions it has asked
    held: bool = False  # the last one is open
    woken: bool = False  # it was told something after a while, and nobody knows yet whether it is still there
    texts: list = field(default_factory=list)  # what has arrived and nobody has got yet
    files: list = field(default_factory=list)

    def moved(self, *progress):
        """A sign of life, for example because a piece of a file has moved."""
        self.seen, self.woken = time.monotonic(), False
        if progress and self.job and self.job.on_progress:
            self.job.on_progress(*progress)

    @property
    def patience(self):
        return PROMPT if self.woken else self.job and self.job.patience or PATIENCE

    def empty(self):
        clip, self.texts, self.files = Clip("\n".join(self.texts), tuple(self.files)), [], []
        return clip


class Bridge:
    """folder: for what comes from the iPhone. host: where to listen, else at the address of this PC in its network, unless that is public.
    on_progress(done, total, name): bytes of a file that is moving, called for each piece. Here for what a person sends from the iPhone:
    done is None if the connection has broken."""

    guest = None  # for the web server: every device may knock

    def __init__(self, got, folder=None, host=None, port=PORT, on_progress=lambda *_: None):
        self.folder, self.host, self.port = Path(folder) if folder else share.downloads(), host, port
        self.trouble = ""  # why the shortcut cannot reach this PC
        self._got, self._on_progress = got, on_progress
        self._closed = threading.Event()
        self._address, self._shut, self._again = None, True, -math.inf  # the last address, whether its network is shut(), when to ask again
        self.net = None  # this network, as Windows rated it at most AGAIN ago
        self._change = threading.Condition()  # guards everything from here on
        self._todo, self._greetings, self._runs = [], {}, {}
        self._failed = {}  # {what the shortcut should have done: (how many times in a row it has not, when the last time was)}
        self._here, self._gone, self._expected = False, -math.inf, -math.inf

    # The iPhones that may come in

    def invite(self, device, fresh=False):
        """The text that belongs into the shortcut on this iPhone. fresh: with a new key, the old one is worthless from now on."""
        keys = store.load(FILE, {})
        if fresh or device not in keys:
            keys[device] = {"key": secrets.token_hex(16), "works": False}
            store.save(FILE, keys)
        name = socket.gethostname().lower()
        return f"http://{self.host or (f'{name}.local' if name.isascii() else share.own_address())}:{self.port}/{device}#{keys[device]['key']}"

    @staticmethod
    def works(device):
        """Whether the shortcut on this iPhone has passed its test."""
        return store.load(FILE, {}).get(device, {}).get("works", False)

    def came(self, device):
        """This iPhone has connected over Bluetooth. -> whether that is news, and not the end of a short interruption"""
        now = time.monotonic()
        with self._change:
            if self._here:
                return False
            self._here, self._expected = True, now + EXPECTED
            news = now - self._gone > QUIET
            if news and _wants_notes():  # the iPhone starts the shortcut about now, if it has an automation for that
                self._todo.append(_Job("notify", ("connected", socket.gethostname()), device=device, until=self._expected))
            self._change.notify_all()
            return news

    def left(self):
        with self._change:
            if self._here:
                self._here, self._gone = False, time.monotonic()
            self._rest()

    def _rest(self):
        """Every shortcut that waits may end."""
        for run in self._runs.values():
            run.awake = False
        self._change.notify_all()

    def awake(self):
        """Whether the shortcut on the iPhone in use waits for something to do, or will in a moment."""
        device, soon = (devices.active() or {}).get("id"), time.monotonic() - BUSY
        with self._change:
            return any(run.device == device and run.awake and not run.over and (run.held or run.seen > soon) for run in self._runs.values())

    # What the PC wants. Whatever phone.meanwhile() raises ends the waiting here too: with STOPPED, nothing goes on over Safari either.

    def send_files(self, paths, phone, *, on_progress=None, **more):
        """Pictures and videos land in Photos, everything else in the Files app. -> None, or the page on which the person saves the rest"""
        jobs = [_Job("photo" if is_photo(p) else "save", Path(p), on_progress=on_progress) for p in paths]
        note = _Job("notify", ("one", jobs[0].content.name) if len(jobs) == 1 else ("more", len(jobs)))
        if jobs:
            self._do(jobs, phone, then=[note] if _wants_notes() else [])
        left = [job.content for job in jobs if not job.done]
        return share.send_files(left, phone, on_progress=on_progress, **more) if left else None

    def copy(self, content, phone, on_progress=None, quiet=False):
        """Puts a text or a file into the clipboard of the iPhone. -> whether the app from before is in front again, None if the shortcut has not done it"""
        job = _Job("copy", content, on_progress=on_progress) if isinstance(content, Path) else _Job("text", content.replace("\r\n", "\n"))
        return self._do([job], phone, quiet=quiet)

    def text_to_phone(self, text, phone, **more):
        """Like share.text_to_phone()."""
        return share.text_to_phone(text, phone, copy=lambda text: self.copy(text, phone), **more)

    def paste(self, path, phone, on_progress=None):
        """A picture into a chat, a file into a mail. -> «pasted», «copied» if the app from before did not come back, None if the shortcut has not done it"""
        return self._paste(Path(path), phone, on_progress)

    def paste_quietly(self, text, phone):
        """A text of any length, if nothing shows on the iPhone. -> «pasted», or None"""
        return self._paste(text, phone, quiet=True) if self.awake() else None

    def _paste(self, content, phone, on_progress=None, quiet=False):
        with share.turn:
            there = self.copy(content, phone, on_progress, quiet)
            if there:
                phone.do(parse("key cmd+v")[0])
        return None if there is None else "pasted" if there else "copied"

    def from_phone(self, phone, quiet=False, **more):
        """What was copied on the iPhone last. quiet: None if something would show there"""
        job = _Job("clipboard", wanted=True)
        if self._do([job], phone, quiet=quiet) is None:
            return None if quiet else share.from_phone(phone, self.folder, **more)
        if job.clip == Clip():
            raise PhoneError("CLIPBOARD_FAILED", "nothing was copied on the iPhone, or it did not let the shortcut have it")
        return job.clip

    def ask(self, text, phone, seconds=60.0):
        """What the shortcut «MirrorHand Ask» answers, which belongs to the person. None without an answer within so many seconds"""
        job = _Job("ask", text, wanted=True, patience=seconds)
        self._do([job], phone)
        return job.clip.text or None

    def _do(self, jobs, phone, then=(), quiet=False):
        """Has the shortcut do these, and then more that nobody waits for. -> whether the app from before is in front again,
        None if not all of them were done, because the shortcut is missing, does not answer or cannot carry so much.
        quiet: only if it is awake, because its start shows on the iPhone"""
        device = (devices.active() or {}).get("id")
        size = sum(share.size_of(job.content) for job in jobs if isinstance(job.content, Path))
        if self.trouble or size > LARGE or not self.works(device) or any(self._hopeless(job.do) for job in jobs):
            return None
        with share.turn:
            before = None
            try:
                while True:
                    asked = time.monotonic()
                    self._queue(device, (*jobs, *then))
                    # While it is running it asks for more by itself, and iOS might stop it if it were started again
                    if not self._wait(phone, device, lambda: not self._waiting(jobs), lambda run: BUSY):
                        if quiet:
                            return None
                        before, asked = before or phone.screen(), time.monotonic()
                        with self._change:
                            self._expected = asked + EXPECTED
                        phone.do(parse(f"open {quote(NAME)}")[0])
                    if self._wait(phone, device, lambda: all(job.done for job in jobs), lambda run: run.patience, asked) or not self._ended(device):
                        break
                self._learn(jobs)
            except PhoneError as e:
                if e.code == "STOPPED":
                    raise
                if e.code == "NOT_FOUND":  # there is no such shortcut
                    self._learn(jobs)
                log.info("the shortcut was not started: %s", e.code)
            finally:
                with self._change:
                    self._todo = [job for job in self._todo if job not in jobs and job not in then]
                    if before:
                        self._expected = time.monotonic() + SOON  # what comes later was started by a person
                there = not before or _return(phone, before)
            return there if all(job.done for job in jobs) else None

    def _queue(self, device, jobs):
        """Those that nobody has done yet, in front of all others: a run that was told to do them may have ended before."""
        with self._change:
            for job in jobs:
                job.device = device
            self._todo = [*(job for job in jobs if not job.done), *(job for job in self._todo if job not in jobs)]
            self._change.notify_all()

    def _waiting(self, jobs):
        """Whether nobody has taken any of them yet."""
        return all(job in self._todo for job in jobs if not job.done)

    def _ended(self, device):
        """Whether iOS has ended a shortcut that seemed to be awake, so that what it was told is still to be done. Nobody gets that from it any more."""
        with self._change:
            gone = [run for run in self._runs.values() if run.device == device and run.woken and not run.over]
            for run in gone:
                run.over = True
            return bool(gone)

    def _wait(self, phone, device, ready, silence, start=-math.inf):
        """Until something is ready, or every shortcut that this iPhone has shown since the start is silent for too long, or none has come.
        -> whether it is ready"""
        with self._change:
            while not ready():
                phone.meanwhile()
                runs = [run for run in self._runs.values() if run.device == device and run.seen >= start and not run.over]
                left = max((run.seen + silence(run) for run in runs), default=start + COMES) - time.monotonic()
                if left <= 0:
                    return False
                self._change.wait(min(left, 0.2))
            return True

    def _learn(self, jobs):
        """What keeps failing, for example saving where iOS does not allow it, shall not cost the person 20 s every time."""
        with self._change:
            for job in jobs:
                if not job.done:
                    self._failed[job.do] = self._failed.get(job.do, (0, 0))[0] + 1, time.monotonic()
                    return  # the others have not had their turn
                self._failed.pop(job.do, None)

    def _hopeless(self, do):
        with self._change:
            times, last = self._failed.get(do, (0, 0))
            return times >= MISSES and time.monotonic() - last < REST

    # What the iPhone asks. The web server calls this from many threads.

    @staticmethod
    def _key(device):
        """None for strangers, and as soon as the person has removed this iPhone."""
        return store.load(FILE, {}).get(device, {}).get("key") if device in (d["id"] for d in devices.known()) else None

    def greet(self, device, address, host):
        """The first half of an address, None for strangers. Only a shortcut with the right key can complete it, and the key never leaves the iPhone."""
        if not self._key(device):
            return None
        salt = secrets.token_hex(12)
        with self._change:
            self._greetings[salt] = device, address, host, time.monotonic() + FRESH
            while len(self._greetings) > GREETINGS:
                del self._greetings[next(iter(self._greetings))]
        return f"http://{host}/{device}/{salt}/"

    def enter(self, device, salt, proof, address, host, german):
        """The run that belongs to this proof, None for strangers"""
        with self._change:
            run = self._runs.get(proof)
            if run and run.address != address:  # somebody has listened in
                return None
            if not run and (self._greetings.get(salt, ())[:3] != (device, address, host) or self._greetings.pop(salt)[3] < time.monotonic()):
                return None
            key = self._key(device) or secrets.token_hex(16)  # without one, nothing fits. Asked every time: a new key ends what is running
            right = hashlib.sha256(f"http://{host}/{device}#{key}http://{host}/{device}/{salt}/".encode()).hexdigest()
            if not secrets.compare_digest(right, proof):
                log.warning("a shortcut with a wrong key: its first step needs the text from this PC")
                return None
            if not run:
                run = self._runs[proof] = _Run(device, address, f"http://{host}/{device}/{salt}/{proof}", german, time.monotonic())
                run.script = self._script(run)
                next(run.script)
            run.moved()
            return run

    def next(self, run, there=lambda: True):
        """What the shortcut shall do now. That it asks is the receipt for what it was told last. there: whether it still waits for the answer"""
        with self._change:
            run.asked += 1
            if run.over or not run.fetched:  # our last answer got lost on the way
                return run.answer
            if run.do in ("", "clipboard", "ask"):  # what there is now is still on the iPhone
                run.do = "send"
            else:
                if run.do == WAIT and not self._hold(run, there):
                    return run.answer
                clip = run.empty()
                if run.job:
                    run.job.clip, run.job.done = clip, True
                    self._change.notify_all()
                self._give(run, clip)
                try:
                    run.job = run.script.send(clip)
                except StopIteration:
                    run.over, run.answer = True, {"do": "stop"}
                    return run.answer
                run.do = run.job.do
            run.number, run.fetched = run.number + 1, False
            name = run.job.content.name if run.do in ("save", "photo", "copy") else "text"
            run.answer = {"do": run.do, "url": f"{run.door}/{run.number}/{encode_rfc2231(name, 'utf-8').partition("''")[2]}"}
            return run.answer

    def _hold(self, run, there):
        """Leaves a question open until there is something to do, or for HOLD. -> whether the shortcut still waits for the answer"""
        mine, end, run.held = run.asked, min(time.monotonic() + HOLD, run.useful + AWAKE), True
        while run.asked == mine and (here := there()) and run.awake and time.monotonic() < end and not self._next(run.device):
            run.seen = time.monotonic()
            self._change.wait(LOOK)
        if run.asked != mine:  # it has asked again, over another connection
            return False
        run.held, run.seen = False, time.monotonic()
        if not here:
            log.info("the shortcut was awake and has ended")
            run.over = True
            self._change.notify_all()
        return here

    def content(self, run, number):
        """What belongs to the last answer: a text or the path of a file. None for every other number"""
        with self._change:
            if number != run.number or run.over:
                return None
            content = run.job.content if run.job and run.do == run.job.do else "ok"
            return WORDS[content[0]][run.german].format(content[1]) if isinstance(content, tuple) else content

    def take(self, run, name, kind, stream, size, end):
        """One thing from the iPhone, straight to the disk. end: the bytes that must stand behind it. -> whether it is here, whole and safe"""
        part, whole, kept = self.folder / f"MirrorHand-{secrets.token_hex(4)}.part", size, False
        shown = _named(name, kind) if kind != "text/plain" else ""  # a text is there at once
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if size > shutil.disk_usage(self.folder).free - SPARE:
                log.warning("no room for something from the iPhone")
                return False
            with open(part, "x+b") as file:
                while size and (block := stream.read1(min(size, BLOCK))):
                    file.write(block)
                    size -= len(block)
                    run.moved()
                    if shown:
                        self._on_progress(whole - size, whole, shown)
                at = file.seek(max(file.tell() - len(end) - 2, 0))
                found = file.read().rfind(end)
                if size or found < 0:
                    return False
                file.truncate(at + found)
            self._keep(run, part, name, kind)
            kept = True
        except OSError as e:
            log.warning("something from the iPhone could not be stored: %s", e.strerror or e)
        finally:
            if shown and not kept:
                self._on_progress(None, whole, shown)
            with contextlib.suppress(OSError):  # a virus scanner may be reading it; tidy() removes it next time
                part.unlink(missing_ok=True)
        return kept

    def _keep(self, run, part, name, kind):
        """A text that was copied or marked is a text. A text file is both: pasted into a letter it is the text, into a folder the file."""
        text, stem = None, Path(name).stem.lower()
        if kind == "text/plain" and part.stat().st_size <= MAX_TEXT:
            with contextlib.suppress(UnicodeDecodeError):
                text = part.read_bytes().decode()
        only_text = text is not None and (stem in NAMELESS or run.job is not None)
        if not only_text:
            path = store._patiently(lambda: share.keep(part, _named(name, kind)))  # a virus scanner may still be reading it
        with self._change:
            run.texts += [] if text is None else [text]
            run.files += [] if only_text else [path]

    # What a run is about

    def _script(self, run):
        """One job after the other for this run. After each one comes back what the iPhone has sent, at first what the person has shared."""
        shared = yield
        while job := self._queued(run.device):
            yield job
        if not self.works(run.device):
            yield from self._test(run)
        elif shared == Clip():
            if self._by_hand(run):
                self._failed.clear()  # who starts it may just have repaired it
                yield _Job("clipboard")
            else:
                run.awake, run.useful = _may_wait(), time.monotonic()
        while (job := self._queued(run.device)) or run.awake and time.monotonic() < run.useful + AWAKE:
            if job:  # has come in the meantime
                run.useful, run.woken = time.monotonic(), run.do == WAIT
            yield job or _Job(WAIT)
            run.awake = run.awake and _may_wait()
        run.awake = False

    def _next(self, device):
        """What this iPhone has to do next, None for nothing."""
        now = time.monotonic()
        self._todo = [job for job in self._todo if job.until > now]
        return next((job for job in self._todo if job.device == device), None)

    def _queued(self, device):
        job = self._next(device)
        if job:
            self._todo.remove(job)
            self._change.notify_all()
        return job

    def _test(self, run):
        """A new shortcut shows what it can do. On the way iOS asks the person everything that it asks once."""
        code = f"{NAME} {secrets.randbelow(10**6):06}"
        yield _Job("text", code)
        read = yield _Job("clipboard", wanted=True)
        path = store.home() / TEST[0]
        path.write_text(TEST[1], "utf-8", newline="\n")
        yield _Job("save", path)
        works = read.text.strip() == code
        if works:
            keys = store.load(FILE, {})
            keys[run.device]["works"] = True
            store.save(FILE, keys)
        yield _Job("notify", ("ready" if works else "wrong", socket.gethostname()))

    def _by_hand(self, run):
        """Whether a person has started it. Otherwise it was this PC, or the automation of the iPhone, which may be quicker than Bluetooth here."""
        self._change.wait_for(lambda: self._here or run.began < self._expected, SOON)
        if run.began > self._expected:
            return True
        self._expected = min(self._expected, run.began + SOON)  # it has come: from now on, a person may want something
        return False

    def _give(self, run, clip):
        if clip != Clip() and not (run.job and run.job.wanted):
            threading.Thread(target=self._got, args=(clip,), daemon=True, name="bridge").start()  # the iPhone must not wait for it

    # The web server

    def start(self):
        threading.Thread(target=self._serve, daemon=True, name="bridge").start()

    def close(self):
        self._closed.set()
        with self._change:
            self._rest()

    def _serve(self):
        server, looked = None, -math.inf
        while not self._closed.is_set():
            try:
                if time.monotonic() - looked >= LOOK:
                    looked, server = time.monotonic(), self._at_home(server)
                    self._sweep()
                if server:
                    server.handle_request()  # waits no longer than LOOK
                    continue
            except (OSError, RuntimeError) as e:  # no more sockets or threads for the moment. The iPhone must find this PC again afterwards
                log.error("web server: %s", mistake(e))
            self._closed.wait(LOOK)
        if server:
            server.stop()

    def _at_home(self, server):
        """The web server for the address that this PC has now. None in a public network, and as long as no iPhone has the shortcut: then no
        port is open either."""
        address, now = None, time.monotonic()
        with contextlib.suppress(PhoneError):
            if store.load(FILE, {}):
                address = self.host or share.own_address()
        if address != self._address or now >= self._again:
            self._again = now + (AGAIN if address == self._address else SETTLES)
            self._address, self._shut = address, True  # also if Windows does not answer
            self.net = network.at(address) if address and not self.host else None
            self._shut = bool(address) and not self.host and shut(self.net, network.kept("allowed"))
        if server and server.server_address[0] == address and not self._shut:
            return server
        if server:
            server.stop()
        if not address or not ipaddress.ip_address(address).is_private:  # not where the whole internet can knock
            return None
        if self._shut:
            return self._cannot(CLOSED)
        try:
            server, self.trouble = share.Server(address, self, self.port, _Handler), ""
            server.timeout = LOOK
            share.tidy(self.folder)
            return server
        except OSError as e:
            return self._cannot(f"port {self.port}: {e.strerror}")

    def _cannot(self, why):
        if self.trouble != why:  # once and not every second
            log.warning("the shortcut cannot reach this PC. %s", why)
        self.trouble = why

    def _sweep(self):
        """For shortcuts that have stopped in the middle: what has arrived counts."""
        with self._change:
            for proof, run in [*self._runs.items()]:
                away = time.monotonic() - run.seen
                if away > PATIENCE:
                    self._give(run, run.empty())
                if away > max(LIFE, run.patience):
                    del self._runs[proof]


class _Handler(share.Handler):
    """Answers the shortcut, which takes everything it gets for the content, also the page of an error. So whoever is refused gets no answer
    at all: iOS then ends the shortcut and tells the person."""

    def refuse(self, code):
        self.close_connection = True

    def head(self, code, length, headers=None):
        """One connection for each request. Shortcuts may open a new one every time and leave the old ones open, and a device may have only 16."""
        super().head(code, length, {"Connection": "close", **(headers or {})})

    def dispatch(self):
        bridge, address, host = self.server.share, self.client_address[0], self.headers.get("Host", "")
        way = WAY.fullmatch(self.path)
        if not way or not HOST.fullmatch(host):
            return self.refuse(404)
        device, salt, proof, number = way.groups()
        if not salt:
            hello = bridge.greet(device, address, host)
            return self.say(hello) if hello else self.refuse(404)
        german = self.headers.get("Accept-Language", "").lower().startswith("de")
        self.share = run = bridge.enter(device, salt, proof.lower(), address, host, german)
        if not run:
            return self.refuse(404)
        if self.command == "POST":
            return self.receive(bridge, run)
        if not number:
            return self.reply(bridge.next(run, self.there))
        content = bridge.content(run, int(number))
        if content is None:
            return self.refuse(404)
        if self.deliver(content) if isinstance(content, Path) else self.say(content):
            run.fetched = True

    do_GET = do_POST = do_PUT = dispatch

    def there(self):
        """Whether the other side has kept the connection open. It sends nothing while it waits for the answer."""
        try:
            return not select.select([self.connection], [], [], 0)[0] or self.connection.recv(1, socket.MSG_PEEK) != b""
        except (OSError, ValueError):  # broken, or closed here
            return False

    def say(self, text):
        body = text.encode("utf-8", "replace")
        self.head(200, len(body), {"Content-Type": "text/plain; charset=utf-8"})
        self.wfile.write(body)
        return True

    def receive(self, bridge, run):
        """A form with one file in it: name and kind stand in the lines before it."""
        edge, size = self.headers.get_boundary(), self.headers.get("Content-Length", "")
        if run.do != "send" or not edge or not re.fullmatch("[0-9]{1,12}", size) or int(size) > MAX_BYTES:
            log.warning("the shortcut sends something, but not as the guide says: %s, %s bytes", self.headers.get_content_type(), size or "unknown")
            return self.refuse(400)
        head, size = b"", int(size)
        while not head.endswith(b"\r\n\r\n"):
            line = self.rfile.readline(min(size, 4096))
            if not line or len(head) > 2**14:
                return self.refuse(400)
            head, size = head + line, size - len(line)
        about = message_from_string(head.partition(b"\r\n")[2].decode("utf-8", "replace"))
        end = f"\r\n--{edge}--".encode("latin-1")
        if bridge.take(run, about.get_filename(""), about.get_content_type(), self.rfile, size, end):
            return self.say("ok")
        return self.refuse(507)


def is_photo(path):
    """Whether it belongs into the Photos app, and not into Files."""
    return share.type_of(Path(path)).startswith(("image", "video"))


def _named(name, kind):
    """For a file from the iPhone: harmless, and with an ending."""
    return share.clean_name((name or "file") + ("" if Path(name).suffix else mimetypes.guess_extension(kind) or ""))


def _wants_notes():
    """Whether the person wants to read on the iPhone what has happened."""
    chosen = (store.load("settings.json") or {}).get("notify")
    return not isinstance(chosen, dict) or chosen.get("phone") is not False


def _may_wait():
    """Whether the person lets the shortcut stay awake."""
    chosen = (store.load("settings.json") or {}).get("clipboard")
    return not isinstance(chosen, dict) or chosen.get("awake") is not False


def _return(phone, before):
    """Whether the app from before is in front again. If the search is still open, the keys that have opened it close it."""
    with contextlib.suppress(PhoneError):  # what was exchanged counts
        for _ in range(2):
            if share.alike(before, phone.screen()):
                return True
            phone.do(parse("key cmd+space")[0])
        return share.alike(before, phone.screen())
    return False


def main():
    """The text for the shortcut on the iPhone in use."""
    options = argparse.ArgumentParser(prog="python -m mirrorhand.bridge", description="Shows the text for the first step of the shortcut on your iPhone.")
    options.add_argument("--type", action="store_true", help="type it on the iPhone, where the cursor is")
    options.add_argument("--new", action="store_true", help="with a new key: the old one is worthless from now on")
    options.add_argument("--public", choices=("yes", "no"), help="only this: whether the shortcut may reach this PC in the network it is in now, "
                                                                 "although Windows treats that as public")
    wish, here = options.parse_args(), None
    with contextlib.suppress(PhoneError, OSError):
        here = network.at(share.own_address())
    if wish.public:
        if not here or not here.id:
            raise SystemExit("This PC is in no network that Windows knows.")
        network.keep("allowed", here, wish.public == "yes")
        print(f"MirrorHand knows within {AGAIN:.0f} s that the shortcut may {'' if wish.public == 'yes' else 'not '}come in here if the network is public.")
        return
    device = devices.active()
    if not device:
        raise SystemExit("MirrorHand knows no iPhone yet. Connect it first, see docs/SETUP.md.")
    text = Bridge(None).invite(device["id"], wish.new)
    print(text)
    if here and shut(here, network.kept("allowed")):
        print(CLOSED, file=sys.stderr)
    if wish.type:
        try:
            Link(PERSON)("type", text=text)
        except PhoneError as e:
            raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
