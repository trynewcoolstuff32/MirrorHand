# SPDX-License-Identifier: FSL-1.1-MIT
"""The connection test at the end of the setup: does the iPhone show its screen, take keys, and take touches? If not, which setting is wrong?
At the end it finds out by itself which keyboard layout the iPhone has."""

import asyncio
import contextlib
import time
from functools import partial

import numpy as np

from mirrorhand import keymap, spotlight
from mirrorhand.devices import LAYOUT_NAMES
from mirrorhand.doctor import (
    BLUETOOTH_AGAIN,
    KEY_REPEAT,
    NOT_YET,
    OK,
    PROBLEM,
    SKIPPED,
    Check,
    Finding,
    _check_lock,
    _check_mirroring,
    _check_picture,
    _check_text,
    _Facts,
    _ok,
    _problem,
    _warning,
    windows_language,
)
from mirrorhand.find import fold
from mirrorhand.frames import Frames
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.steps import parse, quote

ASSISTIVE_TOUCH = ("Öffne am iPhone Einstellungen > Bedienungshilfen > Tippen > AssistiveTouch und schalte es aus.",
                   "On the iPhone, open Settings > Accessibility > Touch > AssistiveTouch and turn it off.")
FULL_KEYBOARD_ACCESS = (
    "Öffne am iPhone Einstellungen > Bedienungshilfen > Tastaturen & Texteingabe > Tastatursteuerung und schalte sie aus. Fragt iOS nach, tippe auf «Ja».",
    "On the iPhone, open Settings > Accessibility > Keyboards & Typing > Full Keyboard Access and turn it off. If iOS asks, tap Yes.")
ZOOM = ("Öffne am iPhone Einstellungen > Bedienungshilfen > Zoom und schalte Zoom ein.",
        "On the iPhone, open Settings > Accessibility > Zoom and turn on Zoom.")
TRY_AGAIN = ("Geh am iPhone zum Home-Bildschirm, lass es kurz in Ruhe und starte den Test nochmals.",
             "Go to the home screen of the iPhone, leave it alone for a moment and start the test again.")
ZOOMED = ("Wird das Bild dabei vergrössert, tippe doppelt mit drei Fingern darauf.", "If this enlarges the screen, double-tap it with three fingers.")
KEYBOARD_LAYOUT = ("Öffne am iPhone Einstellungen > Allgemein > Tastatur > Hardwaretastatur und wähle dieselbe Belegung wie in MirrorHand.",
                   "On the iPhone, open Settings > General > Keyboard > Hardware Keyboard and choose the same layout as in MirrorHand.")
# These settings of the iPhone by the name that programs get
CAUSES = {ZOOM: "zoom", ASSISTIVE_TOUCH: "assistive_touch", FULL_KEYBOARD_ACCESS: "full_keyboard_access", KEYBOARD_LAYOUT: "keyboard_layout",
          KEY_REPEAT: "key_repeat"}

WORD, MIXED_UP, DIGITS, UMLAUT = "zylinder", "yzlinder", " 2468", " grün"  # y and z change places between keyboards
LARGE, SMALL = 0.2, 0.05  # of the screen; the search covers more than the one, a clock less than the other
CROSS, TYPED, MIDDLE = 437, 107, 72  # units: in its field the button that empties it, and the first word; both so far above the lower edge
DEAF, REACT = 0.3, 2.0  # s after closing the search in which the iPhone ignores the keys that open it, and s for it to show an effect


def try_out(phone, language=None, layout="", save=None):
    """The connection test at the end of the setup. phone: model.Phone, with layout the one of mirrorhand.phone

    Opens the search of the iPhone, types, reads it back from the picture, touches the button that empties the field and closes the search again.
    layout: the one that MirrorHand uses for this iPhone. If the iPhone turns out to have another one, save(its id) is called, and it has to count for
    the next key. Without layout nobody looks for it.
    Returns {"checks": as in Doctor.report(), "done": whether none of them is a problem, "causes": see CAUSES, the first one to look at first,
    "code": the error that has ended the test early, "" if none has, "delay_ms": from the touch until the picture changed, None if it did not}.
    Nothing is typed without a live picture that shows the open search. On the lock screen digits count as attempts at the passcode, so they only
    follow when the letters before them have appeared in the field."""
    with contextlib.closing(Frames()) as frames:
        trial = _Trial(phone, frames, layout, save)
        checks = trial.run()
    problems = [c for c in checks if c.state == PROBLEM]
    problems.sort(key=lambda c: c.id == "typing")  # a wrong layout is put right by itself as soon as touches arrive
    return {"checks": [c.told(language or windows_language()) for c in checks], "done": not problems,
            "causes": [CAUSES[step] for c in problems for step in c.todo if step in CAUSES], "code": trial.code, "delay_ms": trial.delay}


def _difference(a, b):
    """Which share of the screen differs between two pictures, from 0 to 1."""
    a, b = (np.asarray(p.convert("L").resize((100, 216)), np.int16) for p in (a, b))
    return float((np.abs(a - b) > 20).mean())


def _until(check):
    """What check returns as soon as that is something, or in the end. On a busy PC one look takes long, so there are at least 5."""
    end, looks = time.monotonic() + REACT, 1
    while not (found := check()) and (looks < 5 or time.monotonic() < end):
        time.sleep(0.1)
        looks += 1
    return found


class _Trial:
    TITLES = {"live": ("Bild", "Picture"), "keys": ("Tasten", "Keys"), "typing": ("Schreiben", "Typing"), "tap": ("Berühren", "Touching"),
              "layout": ("Tastatur", "Keyboard"), "back": ("Zurück", "Back")}

    def __init__(self, phone, frames, layout, save):
        self.phone, self.frames, self.layout, self.save, self.delay = phone, frames, layout, save, None
        self.start = self.search = None  # the screen just before the search has opened, and just after
        self.code = ""  # of an error that the next steps would only run into again
        self.changed = False  # whether another layout counts now

    def run(self):
        found = {}
        for id in ("live", "keys", "typing", "tap", "layout"):
            found[id] = self._safely(getattr(self, f"_{id}"))
            if self.code or found[id].state in (PROBLEM, SKIPPED) and id != "typing":  # wrong letters say nothing about touching
                break
        if self.changed and found["typing"].state != OK:
            found["typing"] = self._safely(self._again)
        if self.search:
            found["back"] = self._safely(self._back)
        return [Check(id, title, *found.get(id, Finding(SKIPPED, NOT_YET))[:4]) for id, title in self.TITLES.items()]

    def _safely(self, work):
        try:
            return work()
        except PhoneError as e:
            self.code = e.code
            if e.code == "NO_SEARCH":
                self.search = None
                return self._wrong() or _problem("Die Suche hat sich geschlossen, darum hat der Test aufgehört.",
                                                 "The search has closed, so the test has stopped.", TRY_AGAIN)
            if e.code == "HUMAN_IN_CONTROL":
                self.search = None  # now the iPhone belongs to the person, so nothing is tidied up either
                return _problem("Du benutzt das iPhone gerade selbst, darum hat der Test aufgehört.", "You are using the iPhone, so the test has stopped.",
                                TRY_AGAIN)
            return self._wrong(e.code) or _problem(f"Das iPhone hat nicht reagiert ({e.code}).", f"The iPhone did not respond ({e.code}).", BLUETOOTH_AGAIN)

    def _wrong(self, code=""):
        """What the checks above say about the picture and the text recognition, None if they are fine."""
        facts = _Facts({"picture": {"state": self.frames.info()["state"]}, "text": code if code in ("NO_OCR_LANGUAGE", "OCR_FAILED") else ""})
        found = [judge(facts) for judge in (_check_mirroring, _check_lock, _check_picture, _check_text)]
        return next((x for x in found if x.state == PROBLEM), None)

    def _do(self, step):
        return self.phone.do(parse(step)[0])

    def _query(self):
        """What stands in the search field of the iPhone, None if the search is not open."""
        there = spotlight.find(self.phone.picture(), self.phone.eyes.height, self.phone.eyes.sizes)
        return there.text if there else None

    def _live(self):
        return self._wrong() or _ok("Das Bild des iPhones ist da.", "The picture of the iPhone is here.")

    def _keys(self):
        """Cmd+Space opens the search, and a second time closes it."""
        if self._query() is not None:  # it is open already, or an app has a field at the same place
            self._do("home")
            time.sleep(DEAF)
        moved = 0.0
        for _ in range(2):
            self.start = self.phone.picture()
            self._do("key cmd+space")
            self.search = _until(self._opened)
            if self.search:
                return _ok("Die Tasten Cmd+Leertaste öffnen die Suche.", "The keys Cmd+Space open the search.")
            moved = max(moved, _difference(self.start, self.phone.picture()))
        if moved > SMALL:
            return _problem("Nach Cmd+Leertaste ist kein Suchfeld zu erkennen. Geschrieben wurde nichts.",
                            "After Cmd+Space no search field can be recognised. Nothing was typed.", TRY_AGAIN)
        return self._without_keys()

    def _without_keys(self):
        """Which setting keeps the keys away. With AssistiveTouch on, only those with Cmd, Option and Shift get lost. With Full Keyboard Access on,
        no key arrives. So a finger opens the search, which works on the home screen only, and a word in small letters shows which one it is."""
        opened = False
        if self.phone.at_home():
            self.start = self.phone.picture()
            self._do("flick down")
            opened = _until(self._opened)
            now = opened or self.phone.picture()
            self.search = now if _difference(self.start, now) > LARGE else None  # with a keyboard of its own on the screen, its field stands higher
        if not self.search:
            return _problem("Tasten kommen nicht an. Zwei Einstellungen am iPhone können der Grund sein.",
                            "Keys do not arrive. Two settings of the iPhone can be the reason.",
                            FULL_KEYBOARD_ACCESS, ASSISTIVE_TOUCH, BLUETOOTH_AGAIN, TRY_AGAIN)
        if opened and self._arrives(WORD):
            return _problem("Buchstaben kommen an, Tasten mit Cmd nicht: AssistiveTouch ist ein.",
                            "Letters arrive, keys with Cmd do not: AssistiveTouch is on.", ASSISTIVE_TOUCH, BLUETOOTH_AGAIN, TRY_AGAIN)
        return _problem("Tasten kommen nicht an: Wahrscheinlich ist die Tastatursteuerung (Full Keyboard Access) ein.",
                        "Keys do not arrive: Full Keyboard Access is probably on.", FULL_KEYBOARD_ACCESS, TRY_AGAIN, BLUETOOTH_AGAIN)

    def _arrives(self, text):
        self._field()
        try:
            self._do(f"type {quote(text)}")
        except PhoneError as e:
            if e.code != "NOT_TYPED":
                raise
            return False
        return bool(_until(partial(self._reads, text, MIXED_UP)))

    def _opened(self):
        """The screen, if it now shows the search."""
        now = self.phone.picture()
        return now if _difference(self.start, now) > LARGE and self._query() is not None else None

    def _field(self):
        """What stands in the search field. Asked before everything that must not land anywhere else."""
        text = self._query() if self.frames.info()["state"] == "live" else None
        if text is None:
            raise PhoneError("NO_SEARCH", "the search has closed")
        return text

    def _reads(self, *texts):
        """Which of the texts stands in the search field, None if none does."""
        seen = fold(self._query() or "").replace(" ", "")
        return next((t for t in texts if fold(t).replace(" ", "") in seen), None)

    def _typing(self):
        if self._field():  # it opens with the last text, which could be that of an earlier test
            self._do("clear")
        busy = _problem("Der PC ist sehr beschäftigt, darum kommen Tasten doppelt an.", "The PC is very busy, so keys arrive twice.",
                        ("Schliesse grosse Programme.", "Close large programs."), KEY_REPEAT)
        for text, wrong in (
            (WORD, _problem(f"Im Suchfeld steht nicht, was geschrieben wurde: «{WORD}».", f"The search field does not show what was typed: «{WORD}».",
                            KEYBOARD_LAYOUT, BLUETOOTH_AGAIN)),
            (DIGITS, _problem("Buchstaben kommen an, Ziffern nicht.", "Letters arrive, digits do not.", KEYBOARD_LAYOUT)),
            (UMLAUT, _warning("Buchstaben und Ziffern kommen an, der Umlaut nicht.", "Letters and digits arrive, the umlaut does not.", KEYBOARD_LAYOUT)),
        ):
            self._field()
            try:
                self._do(f"type {quote(text)}")
            except PhoneError as e:
                if e.code != "NOT_TYPED":  # no effect, or a sign that this keyboard does not have: the field shows it
                    raise
            seen = _until(partial(self._reads, text, MIXED_UP))  # only the new text: iOS may correct the word before it
            self._field()
            if seen == MIXED_UP:
                return _problem("Y und Z sind vertauscht: iPhone und MirrorHand rechnen mit verschiedenen Tastaturen.",
                                "Y and Z have changed places: iPhone and MirrorHand expect different keyboards.", KEYBOARD_LAYOUT)
            if not seen:  # MirrorHand calls it «late» when a key may have stayed down for so long that the iPhone has repeated it
                return busy if getattr(self.phone, "answer", {}).get("late") else wrong
        return _ok("Buchstaben, Ziffern und Umlaut kommen richtig an.", "Letters, digits and an umlaut arrive correctly.")

    def _touch(self, step):
        """ms from the command until something moved, None if nothing did. The real Phone has measured it, any other only says whether."""
        outcome = self._do(step)
        return getattr(self.phone, "delays", {} if outcome.text else {"change": round(outcome.ms)}).get("change")

    def _tap(self):
        """The cross in the search field empties it. If it does not, a double tap has to select the word."""
        picture, written = self.phone.picture(), self._field()
        if not written:  # no letter has arrived, so nothing would change; in an empty field a microphone is at the place of the cross
            return Finding(SKIPPED, NOT_YET)
        y, began = picture.height * WIDTH / picture.width - MIDDLE, time.perf_counter()
        self.delay = self._touch(f"tap {CROSS} {y:.0f}")
        if _until(lambda: len(self._field()) < len(written) / 2):  # not only «is different»: the same letters can be read in two ways
            self.delay = self.delay or round((time.perf_counter() - began) * 1000)  # on a busy PC that is later than a Phone waits for it
        else:
            self.delay = self._touch(f"double {TYPED} {y:.0f}")
        if self.delay is None:
            return _problem("Tasten wirken, Berührungen nicht.", "Keys work, touches do not.", ZOOM, ZOOMED)
        return _ok(f"Berührungen kommen an. Das Bild folgt nach {self.delay} ms.", f"Touches arrive. The picture follows after {self.delay} ms.")

    def _layout(self):
        """Which layout the iPhone has. By now letters have been seen in this field, so digits do no harm."""
        if not self.layout:
            return Finding(SKIPPED, NOT_YET)
        if self._field():
            self._do("clear")
        if self._field():  # the double tap has marked all of it already, so to clear() it seemed that there was nothing to mark
            self._do("key backspace")

        async def press(reports):
            self.phone.link("type", reports=reports)

        async def read():
            return self._query() if self.frames.info()["state"] == "live" else None

        found = asyncio.run(keymap.detect(press, read))
        self._field()  # if the search has closed, nothing was found out
        english, german = LAYOUT_NAMES[found or self.layout]
        if not found:
            return _warning(f"Die Tastaturbelegung des iPhones liess sich nicht sicher erkennen. MirrorHand bleibt bei «{german}».",
                            f"The keyboard layout of the iPhone could not be recognised for sure. MirrorHand keeps «{english}».", KEYBOARD_LAYOUT)
        if keymap.LAYOUTS[found] == keymap.LAYOUTS[self.layout]:
            return _ok("iPhone und MirrorHand haben dieselbe Tastaturbelegung.", "iPhone and MirrorHand have the same layout.")
        self.save(found)
        self.changed = True
        return _ok(f"Das iPhone hat die Tastaturbelegung «{german}». Ab jetzt benutzt MirrorHand sie auch.",
                   f"The iPhone has the layout «{english}». From now on MirrorHand uses it too.")

    def _again(self):
        """Typing with the right layout. The field is left empty: the search remembers its last text."""
        found = self._typing()
        self._do("clear")
        return found

    def _gone(self):
        """The screen looks more like before the search than like the search."""
        now = self.phone.picture()
        return _difference(self.start, now) < _difference(self.search, now)

    def _back(self):
        for _ in range(2):
            if not self._gone():
                self._do("key cmd+space")
                _until(self._gone)
        if self._gone():
            return _ok("Die Suche ist wieder geschlossen.", "The search is closed again.")
        return _warning("Die Suche am iPhone liess sich nicht schliessen.", "The search on the iPhone could not be closed.",
                        ("Geh am iPhone zum Home-Bildschirm.", "Go to the home screen on the iPhone."))
