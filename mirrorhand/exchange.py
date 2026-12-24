# SPDX-License-Identifier: FSL-1.1-MIT
"""Files and clipboard between this PC and the iPhone, for the local API. The shortcut (bridge.py) does it if the person has set it up,
otherwise a page in Safari (share.py).

    exchange = Exchange(tell)        tell(kind, content) gets the events «share», «received» and «message», see docs/API.md
    exchange.start()                 until exchange.close()
    exchange.near(True)              the iPhone is connected over Bluetooth. False: it is not. May be told again and again

"public" in an answer: whether something went over a Wi-Fi that Windows treats as public. Nothing is encrypted there, so others could read it.
"""

import contextlib
import logging
import threading
import time
from pathlib import Path

from mirrorhand import clipboard, devices, helper, keymap, network, share
from mirrorhand.bridge import Bridge, is_photo
from mirrorhand.link import PERSON, Link, Ours
from mirrorhand.model import PhoneError
from mirrorhand.phone import Phone
from mirrorhand.settings import language
from mirrorhand.share import Clip

NAME = Ours("MirrorHand")  # at the control port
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
}
log = logging.getLogger(__name__)


class Exchange:
    """Calls may come from many threads. stop: an event that ends a call, with STOPPED."""

    def __init__(self, tell, put=clipboard.put, phone=Phone, **more):
        """put(text, files): into the clipboard of Windows. phone(name): the iPhone. more: see Bridge."""
        self._tell, self._put, self._phones = tell, put, phone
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

    # To the iPhone

    def share(self, files, stop=None):
        """-> {"how": «saved», or «page» if the person still has to save them on the page that is open there now, "text": a sentence for them, "public"}"""
        answer, photos = self._send(files, False, stop), {is_photo(file) for file in files}
        where = "page" if answer["how"] == "page" else "both" if len(photos) > 1 else "photos" if photos == {True} else "files"
        return {**answer, "text": _say(where)}

    def to_phone(self, text, files, stop=None):
        """A text or files for the app in front. -> {"how", "public"}. how: «typed», «pasted», «copied» if the person still has to paste it, or what
        became of files that cannot be pasted: «saved», or «page» if the person still has to save them on the page that is open there now"""
        if bool(text) == bool(files):
            raise PhoneError("BAD_REQUEST", "send either «text» or «files»")
        if files:
            return self._send(files, True, stop)
        layout = (devices.active() or {}).get("layout", devices.LAYOUTS[0])

        def can_type(text):
            return keymap.can_type(text, layout)

        public = not share.is_typed(text, can_type) and self._in_public()
        with self.phone(stop) as phone:
            return {"how": self.bridge.text_to_phone(text, phone, can_type=can_type), "public": public}

    def _send(self, files, paste, stop):
        if not files:
            raise PhoneError("BAD_REQUEST", "«files» is empty")
        name, how, page, public = Path(files[-1]).name, "", None, self._in_public()
        try:
            with self.phone(stop) as phone:
                if paste:
                    how, files = self._paste(files, phone)
                if files:
                    page = self.bridge.send_files(files, phone, on_progress=self._goes)
                    how = "page" if page else "saved"
            return {"how": how, "public": public}
        finally:
            if page:
                self._see_off(page, "to_phone", name)
            else:
                self._ended("to_phone", name, bool(how))

    def _paste(self, files, phone):
        """One after the other. -> how the last one has arrived, and what is left because the app does not get it"""
        for n, file in enumerate(files, 1):
            how = self.bridge.paste(file, phone, self._goes)
            if how != "pasted" and (n < len(files) or not how):
                return "", files[n - 1:]
        return how, []

    def _see_off(self, page, way, name=""):
        """The page is open until the person taps «Done» there, or it ends by itself."""

        def work():
            page.wait("done")
            with contextlib.suppress(PhoneError), self.phone() as phone:
                share.finish(page, phone)
            if page.clip == Clip():
                self._ended(way, name, way == "to_phone")
            else:
                self._sent_from_there(page.clip)

        threading.Thread(target=work, daemon=True, name="exchange").start()

    # From the iPhone

    def receive(self, stop=None):
        """Opens a page on which the person chooses photos and files, if they do not have the shortcut in the share sheet.
        -> {"text": a sentence for them, "public"}"""
        public = self._in_public()
        with self.phone(stop) as phone:
            page = share.receive_files(phone, self.bridge.folder, on_progress=self._comes)
        self._see_off(page, "from_phone")
        return {"text": _say("choose"), "public": public}

    def from_phone(self, quiet=False, stop=None):
        """What was copied there last. It is in the clipboard of Windows then. -> {"text", "files": paths, "public"}"""
        if quiet:
            raise PhoneError("NOT_QUIET", "the clipboard of the iPhone comes only through something that opens there for a moment")
        public = self._in_public()
        with self.phone(stop) as phone:
            clip = self.bridge.from_phone(phone)
        self._arrived(clip)
        return {"text": clip.text, "files": [str(file) for file in clip.files], "public": public}

    def _sent_from_there(self, clip):
        """The person has used the shortcut, for example in a share sheet."""
        try:
            self._arrived(clip)
        except PhoneError as e:
            log.warning("what the iPhone has sent is not in the clipboard: %s", e)

    def _arrived(self, clip):
        files = []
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
                self._tell("received", {"files": files, "text": text})

    # A model on the iPhone

    def ask(self, prompt, seconds, stop=None):
        def shortcut(prompt, seconds):
            with self.phone(stop) as phone:
                return self.bridge.ask(prompt, phone, seconds)

        return helper.ask(prompt, seconds, shortcut)

    # What all of them need

    def _in_public(self):
        """Whether others in this Wi-Fi could listen in. Before something goes over it, the person hears of that, until a window has shown it once."""
        net = share.public()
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
    def phone(self, stop=None):
        """The iPhone for something that the person wants now. A touch of theirs ends it, like the work of an AI. If an AI is at work or has to wait
        for the person, this counts as a touch itself: the AI makes way until the person lets it go on."""
        with contextlib.closing(Link(PERSON)) as person:
            # An AI waits a moment after every key of the person, but this has just been wanted with Ctrl+V.
            ready = person("resume", begin=True)["state"] == "ready"
            phone = self._phones(NAME if ready else PERSON)

            def going_on():
                if stop and stop.is_set():
                    phone.meanwhile = lambda: None  # only once: the way back to the app from before must not be cut off as well
                    raise PhoneError("STOPPED", "the call was cancelled")

            phone.meanwhile = going_on
            try:
                yield phone
            finally:
                phone.link.close()
                phone.eyes.frames.close()
                with contextlib.suppress(PhoneError):
                    person("resume", over=NAME)  # if a touch has ended this, nobody else waits for them. A pause that they wanted stays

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


def _say(what):
    return WORDS[what][language() == "de"]
