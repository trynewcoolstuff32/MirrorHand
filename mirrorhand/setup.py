# SPDX-License-Identifier: FSL-1.1-MIT
"""What MirrorHand changes in Windows outside its own folder: the firewall and the start with Windows.

    firewall()         "open", "closed", "blocked" by a rule, or "public": open, but not in the kind of network this PC is in now
    open_firewall()    Windows asks the person once for administrator rights. True if private networks are open afterwards
    close_firewall()   takes all rules for MirrorHand away, asking only if there are any
    autostart(), set_autostart(on)

The rules name two programs, uxplay.exe and python.exe, and no ports: the pages for files and website tests use random ones. They let in only
devices of the own network. Only the firewall of Windows gets administrator rights, no program of ours does. Reasons: docs/adr/0021-installer.md

The installer calls: python -m mirrorhand.setup firewall, and at the end uninstall [firewall]. Exit code 3 after uninstall:
rules are left, or nobody can tell.
"""

import contextlib
import ctypes
import ctypes.wintypes as W
import os
import sys
import uuid
import winreg
from collections import namedtuple
from ctypes import POINTER, c_long, c_short, c_void_p, pointer
from pathlib import Path

from mirrorhand import airplay, clients

NAME = "MirrorHand"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
SWITCHED_OFF = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # what the person turned off in the Task Manager
PRIVATE, PUBLIC = 2, 4  # kinds of networks; a domain is 1
RULES_LEFT = 3  # exit code; MirrorHand.iss knows it too

# The firewall as Windows offers it to programs, from netfw.h: classes, interfaces, and places in their tables of functions. For the
# values of a rule it is the function that reads; the one that writes comes right after it.
_FIREWALL, _IFIREWALL = "e2b3c97f-6ae1-41ac-817a-f6f92166d7dd", "98325047-c671-4174-8d81-defcd3f03186"
_NETWORKS, _RULES = 7, 18
_ADD, _REMOVE, _ENTRIES = 8, 9, 11
_IENTRIES, _NEXT = "00020404-0000-0000-c000-000000000046", 3
_RULE, _IRULE = "2c5bc43e-3369-4c33-ab0c-be9469677af4", "af230d27-baba-4e42-aced-f524f22cfce2"
_TITLE, _DESCRIPTION, _PROGRAM, _PROTOCOL, _SENDERS, _DIRECTION, _ENABLED, _PROFILES, _ACTION = 7, 9, 11, 15, 23, 27, 33, 37, 41
HERE, ELSEWHERE = 1, 4  # where an object lives: in this process or in another one

_ole, _aut = ctypes.OleDLL("ole32"), ctypes.WinDLL("oleaut32")
_ole.CoGetObject.argtypes = W.LPCWSTR, c_void_p, c_void_p, c_void_p
_aut.SysAllocString.restype = c_void_p
_aut.SysAllocString.argtypes = (W.LPCWSTR,)
_aut.SysFreeString.argtypes = (c_void_p,)

Rule = namedtuple("Rule", "program allow networks")


class _Object:
    """An object of Windows. Calling it calls the function at this place of its table; an error of Windows becomes an OSError."""

    def __init__(self, address):
        self.address = c_void_p(address)

    def __call__(self, place, *values):
        given = [c_void_p(_aut.SysAllocString(v)) if isinstance(v, str) else v.address if isinstance(v, _Object) else v for v in values]
        function = ctypes.cast(self.address, POINTER(POINTER(c_void_p)))[0][place]
        try:
            return ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *map(type, given))(function)(self.address, *given)
        finally:
            for value, text in zip(given, values, strict=True):
                if isinstance(text, str):
                    _aut.SysFreeString(value)

    def __del__(self):
        self(2)  # tells the object that nobody here needs it any more

    def number(self, place, kind=c_long):
        value = kind()
        self(place, pointer(value))
        return value.value

    def object(self, place):
        return _Object(self.number(place, c_void_p))

    def text(self, place):
        address = self.number(place, c_void_p)
        text = ctypes.wstring_at(address) if address else ""
        _aut.SysFreeString(address)
        return text

    def interface(self, name):
        found = c_void_p()
        self(0, pointer(_guid(name)), pointer(found))
        return _Object(found.value)


class _Variant(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint64), ("value", c_void_p), ("rest", c_void_p)]


class _Options(ctypes.Structure):
    _fields_ = [("size", W.DWORD), ("flags", W.DWORD), ("mode", W.DWORD), ("deadline", W.DWORD), ("track", W.DWORD), ("where", W.DWORD),
                ("language", W.DWORD), ("server", c_void_p), ("window", W.HWND)]


def _guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _start():
    with contextlib.suppress(OSError):  # this thread already uses objects of Windows in another way, which works too
        _ole.CoInitializeEx(None, 0)


def _create(kind, interface, where=HERE):
    _start()
    found = c_void_p()
    _ole.CoCreateInstance(_guid(kind), None, where, _guid(interface), ctypes.byref(found))
    return _Object(found.value)


def _administrator():
    """The firewall with administrator rights. Windows asks the person, on top of the window they have just clicked in."""
    _start()
    found, options = c_void_p(), _Options(size=ctypes.sizeof(_Options), where=ELSEWHERE, window=ctypes.windll.user32.GetForegroundWindow())
    _ole.CoGetObject(f"Elevation:Administrator!new:{{{_FIREWALL}}}", ctypes.byref(options), _guid(_IFIREWALL), ctypes.byref(found))
    return _Object(found.value)


def _entries(rules):
    entries, entry = rules.object(_ENTRIES).interface(_IENTRIES), _Variant()
    while entries(_NEXT, c_long(1), pointer(entry), c_void_p()) == 0:
        yield _Object(entry.value).interface(_IRULE)


def _program(rule):
    return os.path.normcase(os.path.expandvars(rule.text(_PROGRAM)))


def _read():
    """The kinds of networks this PC is in, and all rules for incoming connections that are switched on."""
    policy = _create(_FIREWALL, _IFIREWALL)
    return policy.number(_NETWORKS), [Rule(_program(r), r.number(_ACTION) == 1, r.number(_PROFILES)) for r in _entries(policy.object(_RULES))
                                      if r.number(_DIRECTION) == 1 and r.number(_ENABLED, c_short)]


def _programs(receiver=None):
    """If uxplay.exe is gone, for example into the quarantine of a virus scanner, its place in our folder counts: the rules outlive the file."""
    if not receiver:
        try:
            receiver = airplay.find_uxplay()
        except FileNotFoundError:
            receiver = Path(__file__).resolve().parents[1] / "uxplay/bin/uxplay.exe"
    return {os.path.normcase(p) for p in (receiver, sys.executable)}


def firewall(receiver=None):
    programs, (networks, rules) = _programs(receiver), _read()

    def allowed(where):
        return all(any(r.program == p and r.allow and r.networks & where == where for r in rules) for p in programs)

    if any(r.program in programs and not r.allow and r.networks & networks for r in rules):
        return "blocked"
    return "open" if allowed(networks) else "public" if allowed(PRIVATE) else "closed"


def _new(program):
    rule = _create(_RULE, _IRULE)  # a new one is for incoming connections with every protocol and allows them
    for place, value in ((_TITLE, NAME), (_DESCRIPTION, "The iPhone reaches MirrorHand in private networks."), (_PROGRAM, str(program)),
                         (_SENDERS, "LocalSubnet"), (_PROFILES, c_long(PRIVATE)), (_ENABLED, c_short(-1))):
        rule(place + 1, value)
    return rule


def _change(programs, new=()):
    """Replaces the rules for these programs, also those that Windows made when somebody clicked Cancel. The person may say no."""
    with contextlib.suppress(OSError):
        rules = _administrator().object(_RULES)
        for rule in [r for r in _entries(rules) if _program(r) in programs]:
            rule(_TITLE + 1, name := f"{NAME} {uuid.uuid4()}")  # Windows removes by name, and rules of others may have the same one
            rules(_REMOVE, name)
        for program in new:
            rules(_ADD, _new(program))


def open_firewall(receiver=None):
    if firewall(receiver) in ("closed", "blocked"):
        _change(_programs(receiver), _programs(receiver))
    return firewall(receiver) in ("open", "public")


def close_firewall(receiver=None):
    programs = _programs(receiver)
    if any(r.program in programs for r in _read()[1]):
        _change(programs)


def _value(place):
    with contextlib.suppress(FileNotFoundError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, place) as key:
        return winreg.QueryValueEx(key, NAME)[0]
    return b""


def autostart():
    return bool(_value(RUN)) and _value(SWITCHED_OFF)[:1] != b"\x03"


def set_autostart(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as run, winreg.CreateKey(winreg.HKEY_CURRENT_USER, SWITCHED_OFF) as off:
        for key in run, off:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, NAME)
        if on:
            program = Path(__file__).resolve().parents[1] / "MirrorHand.exe"
            winreg.SetValueEx(run, NAME, 0, winreg.REG_SZ, f'"{program}" --background')


def _forget_ai_programs():
    """Entries that lead nowhere would make them report an error at every start. Those of another MirrorHand on this PC, such as one from source, stay."""
    for program in clients.clients():
        with contextlib.suppress(Exception):  # one that is locked or damaged must not stop the others, nor the removal of MirrorHand
            clients.disconnect(program["id"], sys.executable)
        with contextlib.suppress(Exception):
            if program["skills"]:
                clients.share_skills(program["id"], False)
    with contextlib.suppress(OSError):
        clients.tidy()


def _install():
    with contextlib.suppress(OSError):  # what does not work here is found and repaired by the doctor later
        open_firewall()
    return 0


def _uninstall(also=""):
    _forget_ai_programs()
    try:
        if also == "firewall":
            close_firewall()
        left = any(rule.program in _programs() for rule in _read()[1])
    except OSError:  # nobody can tell, for example because the firewall is switched off
        left = True
    return RULES_LEFT if left else 0


def main(argv):
    return {"firewall": _install, "uninstall": _uninstall}[argv[0]](*argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
