# SPDX-License-Identifier: FSL-1.1-MIT
"""Files and clipboard between this PC and the iPhone, for the local API. The shortcut (bridge.py) does it if the person has set it up,
otherwise a page in Safari (share.py). A copied text can also be read from the picture (marking.py). The order is in ADR 38: what opens nothing on
the iPhone comes first, and what was read never passes for copied.

    exchange.copies()               the person has copied something on the iPhone with a key: if nothing opens there for it, it comes here by itself

    exchange = Exchange(tell)        tell(kind, content) gets the events «share», «received» and «message», see docs/API.md
    exchange.start()                 until exchange.close()
    exchange.near(True)              the iPhone is connected over Bluetooth. False: it is not. May be told again and again

"public" in an answer: whether something went over a Wi-Fi that Windows treats as public. Nothing is encrypted there, so others could read it.
"""

import contextlib
import difflib
import hashlib
import itertools
import logging
import threading
import time
from pathlib import Path

from mirrorhand import clipboard, devices, helper, keymap, marking, network, pack, share, store
from mirrorhand.bridge import Bridge, is_photo
from mirrorhand.link import PERSON, Link, Ours
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.phone import Phone
from mirrorhand.settings import language
from mirrorhand.share import Clip

NAME = Ours("MirrorHand")  # at the control port
QUICK = 40  # characters; so many are typed in half a second, and the clipboard of the iPhone stays as it was
TRIES, SOON = 3, 0.4  # how often the iPhone is asked what was copied, and s in between: Cmd+C needs a moment there
ALIKE, START = 0.6, 500  # share of the signs that a copied text and the marked one have in common at least, in so many from the beginning
SMALLEST = 4  # units; a smaller part of the screen was a click by mistake
THERE = "typed", "pasted"  # what has reached the app in front. After anything else, an Enter would land in the wrong place
LATE = 1.0  # s after the end in which a page may still tell how far its last file is
WORDS = {  # for the person, in English and German
    "photos": ("Saved in Photos", "In Fotos gesichert"),
    "files": ("Saved in Files", "In Dateien gesichert"),
    "both": ("Saved in Photos and Files", "In Fotos und Dateien gesichert"),
    "page": ("Now save it on the iPhone", "Jetzt auf dem iPhone sichern"),
    "choose": ("Now choose on the iPhone", "Jetzt auf dem iPhone auswählen"),
    "public": ("This Wi-Fi counts as public", "Dieses WLAN gilt als öffentlich"),
    "others": ("Others in it could read what you transfer. If it is your own, choose «Private network» for it in the Windows settings.",
               "Andere darin könnten mitlesen, was du überträgst. Ist es dein eigenes, wähle dafür in den Windows-Einstellungen «Privates Netzwerk»."),
    "several": ("{} files", "{} Dateien"),
    "left_out": ("What you typed meanwhile was left out", "Was du inzwischen getippt hast, wurde weggelassen"),
    "nothing": ("Nothing was pasted on the iPhone, so it would have landed in the wrong place.",
                "Auf dem iPhone wurde nichts eingefügt, es wäre also am falschen Ort gelandet."),
    "late": ("It is pasted now, but that took too long. Please type it again.",
             "Jetzt ist es eingefügt, aber es hat zu lange gedauert. Tippe es bitte nochmals."),
    # Why something was not sent
    "NO_BLUETOOTH": ("Not sent: your iPhone is not connected", "Nicht gesendet: Dein iPhone ist nicht verbunden"),
    "NO_PICTURE": ("Not sent: the iPhone is locked or not mirrored", "Nicht gesendet: Das iPhone ist gesperrt oder wird nicht gespiegelt"),
    "FILE_NOT_READABLE": ("Not sent: a file is gone or still in use", "Nicht gesendet: Eine Datei fehlt oder ist noch in Gebrauch"),
    "TOO_LARGE": ("Not sent: too large, or too little space on this PC", "Nicht gesendet: zu gross, oder zu wenig Platz auf diesem PC"),
    "else": ("Not sent. Unlock the iPhone and try again", "Nicht gesendet. Entsperre das iPhone und versuche es nochmals"),
}
log = logging.getLogger(__name__)


class Exchange:
    """Calls may come from many threads. stop: an event that ends a call, with STOPPED."""

    def __init__(self, tell, put=clipboard.put, phone=Phone, here=clipboard, **more):
        """put(text, files, picture): into the clipboard of Windows. phone(name): the iPhone. here: number() and text() of the clipboard of Windows.
        more: see Bridge."""
        self._tell, self._put, self._phones, self._here = tell, put, phone, here
        self._level = None  # the number of the clipboard of Windows from which on that of the iPhone has the same or something newer
        self._turns, self._turn = itertools.count(1), 0  # of what the person has wanted last: what came before it no longer counts
        self._last = _print(Clip())  # of what was in the clipboard of the iPhone when this PC knew it last
        self._told = 0.0  # when the last event about a file on its way was sent
        self._unheard = {}  # id of a message that no window has shown yet -> the network it is about
        self.bridge = Bridge(self._sent_from_there, on_progress=self._comes, **more)
        self.start, self.close = self.bridge.start, self.bridge.close

    def near(self, connected):
        device = devices.active()
        if connected and device:
            self.bridge.came(device["id"])
        else:
            self.bridge.left()
            self._level = None  # perhaps another iPhone comes next

    # To the iPhone

    def share(self, files, stop=None, tell=False):
        """Files, and folders as ZIP files. tell: the person does not see who asks for this, for example the Explorer. Windows tells them what became of it.
        -> {"how": «saved», or «page» if the person still has to save them on the page that is open there now, "text": a sentence for them, "public"}"""
        said = "else"
        try:
            answer = self._share(files, stop)
            said = answer["text"]
            return answer
        except PhoneError as e:
            said = _say(e.code if e.code in WORDS else "else")
            raise
        finally:
            if tell and files:
                title = Path(files[0]).name if len(files) == 1 else _say("several").format(len(files))
                self._tell("message", {"tag": "sent", "title": title, "text": said, "button": "", "does": ""})

    def _share(self, files, stop):
        photos = {is_photo(file) and not Path(file).is_dir() for file in files}
        answer = self._send(files, False, stop)
        where = "page" if answer["how"] == "page" else "both" if len(photos) > 1 else "photos" if photos == {True} else "files"
        return {**answer, "text": _say(where)}

    def to_phone(self, text, files, stop=None):
        """A text or files for the app in front. -> {"how", "public"}. how: «typed», «pasted», «copied» if the person still has to paste it, or what
        became of files that cannot be pasted: «saved», or «page» if the person still has to save them on the page that is open there now"""
        if bool(text) == bool(files):
            raise PhoneError("BAD_REQUEST", "send either «text» or «files»")
        if self._has(text, files):
            self._turn = next(self._turns)
            with contextlib.closing(Link(PERSON)) as person:
                person("key", combo="cmd+v")  # like the key itself: nobody waits for the picture, and what they press next comes after it
            return {"how": "pasted", "public": False}
        if files:
            return self._send(files, True, stop)
        self._turn = next(self._turns)
        layout = (devices.active() or {}).get("layout", devices.LAYOUTS[0])

        def can_type(text):
            return keymap.can_type(text, layout)

        line, how, public = text.rstrip("\r\n"), None, False  # a cell of a table and a whole line end with a line break that nobody means
        typed = bool(line) and share.is_typed(line, can_type)
        with self.phone(stop, keys=True) as phone:
            if self.bridge.awake() and not (typed and len(line) <= QUICK):
                public = self._in_public(self.bridge.net)
                how = self.bridge.paste_quietly(text, phone)
            if not how:
                public = not typed and self._in_public()
                how = self.bridge.text_to_phone(line if typed else text, phone, can_type=can_type)
            phone.there = how in THERE
        if how != "typed":
            self._last = _print(Clip(text))
            self._agree(text)
        return {"how": how, "public": public}

    def _agree(self, text, files=()):
        """The iPhone has this in its clipboard now."""
        now = self._here.number()
        self._level = now if self._is_here(text, files) else None

    def _has(self, text, files):
        """Whether the iPhone has this in its clipboard already, or something that was copied there later. It comes from the clipboard of Windows
        then, and nothing has been copied here since: whoever copies in an app of the iPhone and pastes in another one means that."""
        return self._level == self._here.number() and self._is_here(text, files)

    def _is_here(self, text, files):
        """Whether Windows has this in its clipboard, and it was not only dropped, for example."""
        try:
            return [Path(f) for f in self._here.files()] == [Path(f) for f in files] if files else _same(self._here.text(), text)
        except PhoneError:  # another program holds it. That is no reason to fail: the text has been handed over
            return False

    def _send(self, files, paste, stop):
        if not files:
            raise PhoneError("BAD_REQUEST", "«files» is empty")
        self._turn = next(self._turns)
        given, name, how, page, parcel, public = files, Path(files[-1]).name, "", None, None, self._in_public()
        try:
            if any(Path(file).is_dir() for file in files):
                self._moves("to_phone", 0, 1, name)  # to pack it can take a while
            if not paste:
                parcel = pack.Parcel(files, lambda: _go_on(stop))
            with self.phone(stop, keys=True) as phone:
                if paste:  # only now: what they type while it is being packed has to come after it
                    parcel = pack.Parcel(files, phone.meanwhile)
                files, name = parcel.files, parcel.files[-1].name
                if paste:
                    how, files = self._paste(files, phone)
                    if how == "pasted" and len(given) == 1:
                        self._agree("", given)
                if files:
                    page = self.bridge.send_files(files, phone, on_progress=self._goes)
                    how = "page" if page else "saved"
                phone.there = how in THERE
            return {"how": how, "public": public}
        finally:
            if page:
                self._see_off(page, "to_phone", name, parcel)
            else:
                self._ended("to_phone", name, bool(how))
                if parcel:
                    parcel.remove()

    def _paste(self, files, phone):
        """One after the other. -> how the last one has arrived, and what is left because the app does not get it"""
        for n, file in enumerate(files, 1):
            how = self.bridge.paste(file, phone, self._goes)
            if how:
                self._last = _print(Clip("", (Path(file),)))
            if how != "pasted" and (n < len(files) or not how):
                return "", files[n - 1:]
        return how, []

    def _see_off(self, page, way, name="", parcel=None):
        """The page is open until the person taps «Done» there, or it ends by itself."""

        def work():
            page.wait("done")
            with contextlib.suppress(PhoneError), self.phone(keys=True) as phone:
                share.finish(page, phone)
            if parcel:
                parcel.remove()
            if page.clip == Clip():
                self._ended(way, name, way == "to_phone")
            else:
                self._sent_from_there(page.clip)

        threading.Thread(target=work, daemon=True, name="exchange").start()

    # From the iPhone

    def receive(self, stop=None):
        """Opens a page on which the person chooses photos and files, if they do not have the shortcut in the share sheet.
        -> {"text": a sentence for them, "public"}"""
        self._turn, public = next(self._turns), self._in_public()
        with self.phone(stop, keys=True) as phone:
            page = share.receive_files(phone, self.bridge.folder, on_progress=self._comes)
        self._see_off(page, "from_phone")
        return {"text": _say("choose"), "public": public}

    def from_phone(self, quiet=False, stop=None):
        """What was copied there last. It is in the clipboard of Windows then. -> {"text", "files": paths, "read", "public"}
        quiet: only what works without anything opening there, right after a text was copied. read: that text comes from the picture, so it is not
        copied, and a sign may be wrong. Raises NOT_QUIET if there is no such way or any doubt about what was read."""
        self._turn = turn = next(self._turns)
        awake = self.bridge.awake()
        public = (awake or not quiet) and self._in_public(self.bridge.net if awake else None)
        with self._looks(stop and stop.is_set) if quiet else self.phone(stop, keys=True) as phone:
            clip, read = self._quietly(phone) if quiet else (awake and self.bridge.from_phone(phone, quiet=True), False)
            phone.there = bool(clip)  # nothing has opened, so the same app is still in front
            clip = clip or self.bridge.from_phone(phone)
        self._keep(clip, read, turn)
        return {"text": clip.text, "files": [str(file) for file in clip.files], "read": read, "public": public and not read}

    def copies(self):
        """The person has just pressed Cmd+C or Cmd+X on the iPhone. This PC gets it too, as far as nothing has to open there. Returns at once."""
        self._level, self._turn = self._here.number(), next(self._turns)
        threading.Thread(target=self._follow, args=(self._turn, self._level), daemon=True, name="copies").start()

    def _follow(self, turn, number):
        """Like from_phone(quiet=True), until the person wants something else. number: of the clipboard of Windows when they pressed the keys."""
        try:
            with self._looks(lambda: self._turn != turn) as phone:
                if self.bridge.awake():
                    self._in_public(self.bridge.net)
                clip, read = self._quietly(phone, just_now=True)
                phone.meanwhile()
            if self._here.number() != number:  # what they have copied here meanwhile is newer
                raise PhoneError("STOPPED", "something newer is in the clipboard of Windows")
            self._keep(clip, read, turn)
        except PhoneError as e:
            log.info("copied on the iPhone, but not here: %s", e.code)

    def _keep(self, clip, read, turn):
        self._arrived(clip, read)
        if self._turn == turn:
            self._level = self._here.number()

    def _quietly(self, phone, just_now=False):
        """-> (Clip, whether it was read). just_now: the keys have only gone out"""
        chosen, seen, awake = (store.load("settings.json") or {}).get("clipboard"), None, self.bridge.awake()
        if not isinstance(chosen, dict) or chosen.get("read") is not False:
            with contextlib.suppress(PhoneError):  # there is no picture
                seen = marking.marked(phone.eyes.picture())
        if awake and just_now and not (seen and seen.text):
            time.sleep(SOON)  # nothing would show that the clipboard there is still the one from before
        clip = self._just_copied(phone, seen)
        if clip:
            return clip, False
        if not seen or seen.doubt:
            if awake and not seen:
                self._level = None  # those keys have copied nothing
            why = "nothing new is in the clipboard of the iPhone" if awake else "the shortcut is not awake on the iPhone"
            read = f"the marked text was read, but {seen.doubt}" if seen else "no text is marked, or not all of it can be seen"
            raise PhoneError("NOT_QUIET", f"{why}, and {read}")
        return Clip(seen.text), True

    def _just_copied(self, phone, seen):
        """What the shortcut finds in the clipboard of the iPhone, None if it is not awake or nothing new is there. What was there before may look
        almost like the marked text, for example a message with another time in it. So only what is new and the same comes at once."""
        text, before = seen.text if seen else "", None
        for n in range(TRIES):
            if n:
                time.sleep(SOON)
                phone.meanwhile()
            try:
                clip = self.bridge.from_phone(phone, quiet=True)
            except PhoneError as e:
                if e.code != "CLIPBOARD_FAILED":
                    raise
                clip = Clip()
            if clip is None:
                return None
            now, same, last = _print(clip), clip.text.split() == text.split(), n == TRIES - 1
            if now in (_print(Clip()), self._last):
                if last and same and text:  # they have copied the same once more
                    return clip
            elif same or not text or last or now == before and _alike(clip.text, text):  # what is marked may have been read with a mistake, and at
                return clip  # the end they may have copied something else
            before = now
            self._drop(clip)
        return None

    def _drop(self, clip):
        """Files that have come over although nobody needs them."""
        for path in clip.files:
            with contextlib.suppress(OSError):
                path.unlink()
        if clip.files:
            self._ended("from_phone", clip.files[-1].name)

    def from_screen(self, picture, region, text=False):
        """A part of the mirrored picture goes into the clipboard of Windows, or the text on it. region: two opposite corners in units of the screen.
        -> its size in pixels, and the text. Without any text the clipboard stays as it was."""
        k = picture.width / WIDTH
        if len(region) != 4:
            raise PhoneError("BAD_REQUEST", "«region» needs four numbers: left, top, right, bottom")
        (x0, x1), (y0, y1) = sorted(region[::2]), sorted(region[1::2])
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, WIDTH), min(y1, picture.height / k)
        if x1 - x0 < SMALLEST or y1 - y0 < SMALLEST:
            raise PhoneError("BAD_REQUEST", "«region» is too small or lies beside the screen")
        part = picture.crop([round(v * k) for v in (x0, y0, x1, y1)])
        size = {"width": part.width, "height": part.height}
        if not text:
            self._put("", (), part)
            return size
        read = marking.inside(picture, (x0, y0, x1, y1))
        if read:
            self._put(read, ())
        return {**size, "text": read}

    def _sent_from_there(self, clip):
        """The person has used the shortcut, for example in a share sheet."""
        try:
            self._arrived(clip)
        except PhoneError as e:
            log.warning("what the iPhone has sent is not in the clipboard: %s", e)

    def _arrived(self, clip, read=False):
        files = []
        if not read:
            self._last = _print(clip)
        for path in clip.files:
            with contextlib.suppress(OSError):  # a virus scanner has taken it away already
                files.append({"path": str(path), "name": path.name, "size": path.stat().st_size})
        if clip.files:
            self._ended("from_phone", clip.files[-1].name, bool(files))
        text = False
        try:
            self._put(clip.text, clip.files)
            text = bool(clip.text)
        finally:
            if files or text:
                self._tell("received", {"files": files, "text": text and not read, "read": text and read})

    # A model on the iPhone

    def ask(self, prompt, seconds, stop=None):
        def shortcut(prompt, seconds):
            with self.phone(stop) as phone:
                return self.bridge.ask(prompt, phone, seconds)

        return helper.ask(prompt, seconds, shortcut)

    # What all of them need

    def _in_public(self, known=None):
        """Whether others in this Wi-Fi could listen in. Before something goes over it, the person hears of that, until a window has
        shown it once.
        known: this network, if Windows has told a moment ago. To ask it again takes longer than what an awake shortcut does."""
        net = (known if known.category == network.PUBLIC else None) if known else share.public()
        if net and net.id not in network.kept("told"):
            if net.id:
                self._unheard[net.id] = net
            self._tell("message", {"id": net.id or "unknown", "tag": "public", "title": _say("public"), "text": _say("others"), "button": "", "does": ""})
        return bool(net)

    def heard(self, message):
        """A window has shown the message with this id. The event alone proves nothing: perhaps no window is open."""
        if net := self._unheard.pop(message, None):
            network.keep("told", net)

    @contextlib.contextmanager
    def phone(self, stop=None, keys=False):
        """The iPhone for something that the person wants now. A touch of theirs ends it, like the work of an AI. If an AI is at work or has to wait
        for the person, this counts as a touch itself: the AI makes way until the person lets it go on.
        keys: what the person types meanwhile waits. Ctrl+V and Enter in a chat belong together, in this order. They follow if phone.there is set, which
        means that the app in front has got what it should. Otherwise they are forgotten, and the person hears of that."""
        with contextlib.closing(Link(PERSON)) as person:
            # An AI waits a moment after every key of the person, but this has just been wanted with Ctrl+V.
            ready, there = person("resume", begin=True, keys=keys)["state"] == "ready", False
            try:
                with self._looks(stop and stop.is_set, NAME if ready else PERSON) as phone:
                    yield phone
                there = phone.there
            finally:
                with contextlib.suppress(PhoneError):
                    # If a touch has ended this, nobody else waits for them. A pause that they wanted stays
                    if person("resume", over=NAME, keys=there)["forgotten"]:
                        why = _say("late" if there else "nothing")
                        self._tell("message", {"tag": "keys", "title": _say("left_out"), "text": why, "button": "", "does": ""})

    @contextlib.contextmanager
    def _looks(self, stopped=None, who=PERSON):
        """The iPhone. For somebody who only looks, a touch of the person is no reason to stop. stopped(): whether nobody waits for this any more"""
        phone = self._phones(who)

        def going_on():
            if stopped and stopped():
                phone.meanwhile = lambda: None  # only once: the way back to the app from before must not be cut off as well
                raise PhoneError("STOPPED", "the call was cancelled")

        phone.meanwhile, phone.there = going_on, False
        try:
            yield phone
        finally:
            phone.link.close()
            phone.eyes.frames.close()

    def _goes(self, done, total, name):
        self._moves("to_phone", done, total, name)

    def _comes(self, done, total, name):
        if done is None:
            self._ended("from_phone", name, False)
        else:
            self._moves("from_phone", done, total, name)

    def _moves(self, way, done, total, name):
        """What comes too soon after the last one is left out: the end is always told."""
        if time.monotonic() >= self._told + share.EVERY:
            self._told = time.monotonic()
            self._tell("share", {"state": "running", "way": way, "done": round(done / total, 3), "name": name})

    def _ended(self, way, name, well=True):
        """Nothing about this may come after it: the window waits for the end."""
        self._told = time.monotonic() + LATE
        self._tell("share", {"state": "done" if well else "failed", "way": way, "done": int(well), "name": name})


def _go_on(stop):
    if stop and stop.is_set():
        raise PhoneError("STOPPED", "the call was cancelled")


def _print(clip):
    """What tells one content of a clipboard from another. A file may come back under another name."""
    prints = []
    for path in clip.files:
        with contextlib.suppress(OSError), open(path, "rb") as file:
            prints.append(hashlib.file_digest(file, "sha256").digest())
    return clip.text.replace("\r\n", "\n"), tuple(prints)


def _same(one, two):
    return one.replace("\r\n", "\n") == two.replace("\r\n", "\n")


def _alike(copied, seen):
    """Whether a copied text is the one that was read, which may have mistakes."""
    one, two = ("".join(c for c in text.lower() if c.isalnum())[:START] for text in (copied, seen))
    return difflib.SequenceMatcher(None, one, two, False).ratio() >= ALIKE


def _say(what):
    return WORDS[what][language() == "de"]
