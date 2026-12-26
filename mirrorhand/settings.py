# SPDX-License-Identifier: FSL-1.1-MIT
"""What the person can set: every setting with its values and what counts without a choice. Three small files hold what was chosen.

    read()                                  all of them, as GET /v1/settings tells them
    change({"journal": {"typed": True}})    only what is named; a mistake changes nothing

Whoever uses a setting reads its file with store.load(), so that every module works alone. This table says which settings there are.
"""

import contextlib
import ctypes
import json
import re
import threading
from pathlib import Path

from mirrorhand import store
from mirrorhand.model import PhoneError

FILE = "settings.json"
OWN = {"approvals": "guard.json", "masking": "privacy.json"}  # those that keep a private thing private have their own files
YES_NO = True, False
MODEL = re.compile(r"[\w.:/\[\]-]{0,80}", re.A)  # its name becomes an argument of a program
KEYS = re.compile(r"|((Ctrl|Alt|Shift|Win)\+)*F([1-9]|1[0-9]|2[0-4])|(Shift\+)?((Ctrl|Alt|Win)\+(Shift\+)?)+([0-9A-Z]|Space)")  # a letter alone stays one
AI = {"model": ("", MODEL), "effort": ("", ("", "minimal", "low", "medium", "high", "xhigh", "max"))}  # empty: as set in the program itself
SETTINGS = {  # name: (what counts without a choice, which values there are), or an object of such
    "language": ("auto", ("auto", "de", "en")),
    "picture": (1440, (1080, 1440, 1800)),  # height in pixels
    "sound": (True, YES_NO),
    "brightness": (None, (None, *range(101))),  # percent; None leaves the iPhone alone
    "auto_connect": (False, YES_NO),
    "type_pin": (True, YES_NO),  # of our own receiver, on the iPhone that asks for it
    "idle_pause": (0, range(24 * 60 + 1)),  # minutes, 0 for never
    "idle_end": (0, (0, 5, 15, 30)),  # minutes until the mirroring ends, 0 for never
    "notices": (False, YES_NO),  # reads the notifications of the iPhone
    "media": (True, YES_NO),  # knows what the iPhone plays, and how full its battery is
    "messages": (False, YES_NO),  # reads and sends its messages
    "contacts": (False, YES_NO),  # reads names and numbers of its contacts
    "notify": {"phone": (True, YES_NO), "pc": (True, YES_NO)},  # where MirrorHand itself reports something
    "ai_frame": (True, YES_NO),  # the window draws an orange frame around the iPhone while an AI works
    "clipboard": {"awake": (True, YES_NO), "read": (True, YES_NO)},  # the shortcut waits on the iPhone; a marked text is read from the picture
    "journal": {"on": (True, YES_NO), "typed": (False, YES_NO)},
    "shortcuts": {name: (keys, KEYS) for name, keys in (
        ("window", "Alt+I"), ("home", "Ctrl+1"), ("apps", "Ctrl+2"), ("search", "Ctrl+3"), ("lock", "F4"), ("quieter", "F5"), ("louder", "F6"))},
    "chat": {"ai": ("", ("", "claude", "codex")), "claude": AI, "codex": AI},
    "approvals": dict.fromkeys(("send", "pay", "delete", "post", "call", "account", "logout", "reset", "limit", "connection"),
                               ("ask", ("ask", "allow", "never"))),
    "masking": dict.fromkeys(("phone", "mail", "card", "iban", "id", "code", "notice"), (True, YES_NO)),
}
PROGRAM = Path(__file__).resolve().parents[1] / "MirrorHand.exe"
GERMAN = 0x07  # primary language of Windows
_turn = threading.Lock()  # the window and the studio may change something at the same time


def language():
    """Of the person in front of the PC: their choice, otherwise that of Windows."""
    chosen = _read(FILE).get("language")
    return chosen if chosen in ("de", "en") else "de" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == GERMAN else "en"


def read():
    given = {**_read(FILE), **{name: _read(file) for name, file in OWN.items()}}
    given["masking"] = {kind: value != "show" for kind, value in given["masking"].items()}
    setup = installed()
    return {**({"autostart": setup.autostart()} if setup else {}), **_known(SETTINGS, given)}


def change(wishes):
    """Returns all settings. Raises PhoneError before the first change if a name or a value is not in the table."""
    setup, wishes = installed(), dict(wishes)
    _check({"autostart": (False, YES_NO), **SETTINGS} if setup else SETTINGS, wishes)
    autostart = wishes.pop("autostart", None)
    files = {OWN[name]: wishes.pop(name) for name in OWN if name in wishes}
    if "privacy.json" in files:
        files["privacy.json"] = {kind: "hide" if on else "show" for kind, on in files["privacy.json"].items()}
    with _turn:
        try:
            for name, new in {**files, FILE: wishes}.items():
                if new:
                    store.save(name, _with(_read(name, to_change=True), new))
            if autostart is not None:
                name = "autostart"
                setup.set_autostart(autostart)
        except OSError as e:
            raise PhoneError("SETTINGS_BUSY", f"{name} cannot be changed: {e.strerror}") from None
    return read()


def installed():
    """The module setup.py. Only an installed MirrorHand can start with Windows and has rules of its own in the firewall."""
    if PROGRAM.exists():
        with contextlib.suppress(ImportError):
            from mirrorhand import setup

            return setup
    return None


def _read(name, to_change=False):
    """A damaged file counts as empty. One that is only busy must not, if it is about to be replaced: that raises OSError."""
    found = store.load(name)
    if found is None and to_change:
        with contextlib.suppress(FileNotFoundError):
            (store.home() / name).read_bytes()
    return found if isinstance(found, dict) else {}


def _fits(value, values):
    if isinstance(values, re.Pattern):
        return isinstance(value, str) and bool(values.fullmatch(value))
    return type(value) in map(type, values) and value in values  # for Python, True and 1.0 equal 1


def _known(table, given):
    """The table with the given values. One that makes no sense, because somebody has edited the file by hand, counts as not set."""
    given = given if isinstance(given, dict) else {}
    return {name: _known(rule, given.get(name)) if isinstance(rule, dict) else given[name] if name in given and _fits(given[name], rule[1]) else rule[0]
            for name, rule in table.items()}


def _check(table, wishes, above=""):
    for name, value in wishes.items():
        rule = table.get(name)
        if not rule:
            raise PhoneError("BAD_REQUEST", f"there is no setting «{above}{name[:40]}», only {', '.join(table)}")
        if isinstance(rule, dict) and isinstance(value, dict):
            _check(rule, value, f"{above}{name}.")
        elif isinstance(rule, dict) or not _fits(value, rule[1]):
            raise PhoneError("BAD_REQUEST", f"«{above}{name}» must be {_words(rule if isinstance(rule, dict) else rule[1])}")


def _words(values):
    """Which values there are, for the person or the program that has sent another one."""
    if isinstance(values, dict):
        return f"an object with {', '.join(values)}"
    if values is KEYS:
        return "a combination such as Ctrl+Shift+H, a key from F1 to F24, or empty"
    if values is MODEL:
        return "a name of at most 80 letters, digits and signs, or empty"
    numbers = [v for v in values if type(v) is int]
    if len(numbers) > 3 and numbers == [*range(numbers[0], numbers[-1] + 1)]:
        return f"a whole number from {numbers[0]} to {numbers[-1]}" + ", or null" * (None in values)
    return "one of " + ", ".join(json.dumps(v) for v in values)


def _with(old, new):
    """Of an object, too, only the named parts change."""
    old = old if isinstance(old, dict) else {}
    return {**old, **{name: _with(old.get(name), value) if isinstance(value, dict) else value for name, value in new.items()}}
