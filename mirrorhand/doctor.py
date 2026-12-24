# SPDX-License-Identifier: FSL-1.1-MIT
"""Finds out why the iPhone cannot be seen or used, says what to do, and repairs what a program can repair.

    python -m mirrorhand.doctor              every check; exit code 1 if there is a problem
    python -m mirrorhand.doctor --fix        repairs what a program can repair, then the same
    python -m mirrorhand.doctor --hardware   can this PC do it at all? Exit code 0: yes, 1: no, 3: not known as long as Bluetooth is off

The checks are a chain from the bottom to the top. After a problem the later ones are «not checked yet», so there is one
thing to do at a time. Checking changes nothing, needs no administrator and takes less than 5 s: everything is read at
the same time, and nobody waits for what hangs. docs/DOCTOR.md explains every check.
"""

import _thread
import argparse
import collections
import contextlib
import ctypes
import ctypes.wintypes as W
import json
import os
import re
import shutil
import socket
import statistics
import struct
import sys
import threading
import time
import winreg
from concurrent.futures import Future
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

from mirrorhand import bridge, clients, link, network, store
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.network import DOMAIN, PRIVATE, PUBLIC

# Packages are imported where they are needed: a missing one costs one check, not all of them.

LIMIT = 4.0  # s for everything that is read
FIRST = 20.0  # s for the same before the installation, because an antivirus program looks at every new file
REPAIR = 120.0  # s for one repair; Windows may ask the person for permission
RETURN = 20.0  # s after a repair in which the iPhone and the parts of MirrorHand come back by themselves
PATIENCE = 30.0  # s after its start in which MirrorHand need not have the iPhone yet
WATCH = 1.0  # s in which pictures are counted
OVERLAP = 10.0  # s in which a service that starts and the one it replaces may both be there
SLOW = 100  # ms for one key, from where the iPhone visibly lags behind; normal is 2 to 14
BUSY, LITTLE = 90, 2_000_000_000  # percent of the processor and bytes of memory; beyond that we saw 84 to 640 ms, and with 1 GB left programs failed
HIGH = 13  # priority with which a program gets its turn before others, as Windows counts it; the usual one is 8

OK, WARNING, PROBLEM, SKIPPED = "ok", "warning", "problem", "skipped"
WINDOWS_10, WINDOWS_11 = 19041, 22000  # builds
FULL, NEARLY_FULL = 100_000_000, 1_000_000_000  # bytes
WIFI, ETHERNET = 71, 6  # kinds of network adapters
GUESTS = re.compile(r"guest|gast|visitor|besuch|invit|ospit|hotspot|public|hotel|eduroam|campus", re.I)
RIVALS = ("airserver", "reflector", "lonelyscreen", "5kplayer", "xmirage", "letsview", "apowermirror", "airdroidcast", "mirroring360")
FIREWALL = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
ALLOWED_APPS = os.path.expandvars(r"%SYSTEMROOT%\System32\firewall.cpl")
OWN_WIFI = ("Ist es dein eigenes: Windows-Einstellungen > Netzwerk und Internet > Eigenschaften > Netzwerkprofiltyp > Privates Netzwerk.",
            "If it is your own: Windows Settings > Network & internet > Properties > Network profile type > Private network.")
PROFILES = {PUBLIC: ("Public", "PublicProfile"), PRIVATE: ("Private", "StandardProfile"), DOMAIN: ("Domain", "DomainProfile")}  # in rules, in the registry
APPLE, PHONE = 0x4C, 0x0200  # maker and class of a Bluetooth device
RADIO_ON, RADIO_OFF, RADIO_LOCKED = 1, 2, 3
RETURNING = {"api", "visible", "keyboard", "touch", "messages", "receiver", "picture"}  # checks that become right by themselves after a repair

# What a person does, in German and English. The words are those of iOS 26 and Windows 11.
NOT_YET = ("Noch nicht geprüft.", "Not checked yet.")
FROM_SOURCE = (Path(__file__).resolve().parents[1] / "start.cmd").is_file()  # the installer leaves this file out and makes an entry in the Start menu
START = ("Starte MirrorHand mit «start.cmd» in seinem Ordner.", "Start MirrorHand with start.cmd in its folder.") if FROM_SOURCE else \
    ("Starte MirrorHand über das Startmenü.", "Start MirrorHand from the Start menu.")
RESTART = ("Beende MirrorHand und starte es neu.", "Quit MirrorHand and start it again.")
REINSTALL = ("Installiere MirrorHand neu.", "Install MirrorHand again.")
SIGN_OUT = ("Melde dich bei Windows ab und wieder an.", "Sign out of Windows and in again.")
BLUETOOTH_AGAIN = ("Öffne am iPhone Einstellungen > Bluetooth, schalte Bluetooth aus und wieder ein.",
                   "On the iPhone, open Settings > Bluetooth and turn Bluetooth off and on again.")
CONFIRM = ("Bestätige mit «Koppeln», am iPhone und am PC. Steht der Name zweimal da, kopple beide.",
           "Confirm with Pair, on the iPhone and on the PC. If the name is there twice, pair both.")
WI_FI = ("Öffne am iPhone Einstellungen > WLAN: Es muss mit demselben WLAN verbunden sein wie der PC.",
         "On the iPhone, open Settings > Wi-Fi: it must be connected to the same Wi-Fi as the PC.")
KEY_REPEAT = ("Kommen Tasten doppelt an, öffne am iPhone Einstellungen > Bedienungshilfen > Tastaturen & Texteingabe > Tastenwiederholung und schalte sie aus.",
              "If keys arrive twice, open Settings > Accessibility > Keyboards & Typing > Key Repeat on the iPhone and turn it off.")


class Finding(NamedTuple):
    state: str
    detail: tuple[str, str]  # one sentence, in German and English
    todo: tuple[tuple[str, str], ...] = ()  # what a person does, step by step
    fix: str = ""  # which repair helps
    page: str = ""  # page of the Windows settings, for when that repair is not there
    waits: bool = False  # nothing is broken: the person has not got that far yet, or it takes a moment


@dataclass(frozen=True)
class Check:
    id: str
    title: tuple[str, str]
    state: str
    detail: tuple[str, str] = NOT_YET
    todo: tuple[tuple[str, str], ...] = ()
    fix: str = ""  # name of a repair, address of a settings page, or nothing
    waits: bool = False  # as in Finding

    def told(self, language):
        """For the API and the window, in one language. ok is None as long as the check waits for an earlier one."""
        i = 0 if language == "de" else 1

        def plain(text):  # it may contain the name of a stranger's Wi-Fi, which must not steer a terminal
            return "".join(filter(str.isprintable, text[i]))

        return {"id": self.id, "ok": None if self.state == SKIPPED else self.state != PROBLEM, "state": self.state, "title": self.title[i],
                "detail": plain(self.detail), "todo": [plain(step) for step in self.todo], "fix": LABELS.get(self.fix, LABELS["page"])[i] if self.fix else "",
                "waits": self.waits}


LABELS = {"radio": ("Einschalten", "Turn on"), "copies": ("Beenden", "Quit"), "service": ("Starten", "Start"), "receiver": ("Neu starten", "Restart"),
          "firewall": ("Erlauben", "Allow"), "phonelink": ("Smartphone-Link beenden", "Quit Phone Link"), "page": ("Einstellungen öffnen", "Open Settings")}


def _ok(german, english):
    return Finding(OK, (german, english))


def _warning(german, english, *todo, **more):
    return Finding(WARNING, (german, english), todo, **more)


def _problem(german, english, *todo, **more):
    return Finding(PROBLEM, (german, english), todo, **more)


def windows_language():
    german = 0x07
    return "de" if ctypes.WinDLL("kernel32").GetUserDefaultUILanguage() & 0x3FF == german else "en"


# Reading this PC. Nothing here changes anything.

RADIOS, ASYNC = network.guid("5fb6a12e67cb46aeaae965919f86eff4"), network.guid("0000003600000000c000000000000046")


class _Objects(network.Objects):
    """Those that work in the background, and the radios."""

    def finished(self, work, seconds=10):
        """The same work that Windows does in the background, once it is done."""
        info, end, running, done = self.get(work, 0, ASYNC), time.monotonic() + seconds, 0, 1
        while (state := self.number(info, 7)) == running:
            if time.monotonic() > end:
                raise TimeoutError("Windows takes too long")
            time.sleep(0.005)
        if state != done:
            raise OSError("Windows has not done it")
        return work

    def radios(self):
        """(the class of all radios, the Bluetooth radios)"""
        name, text, radio = "Windows.Devices.Radios.Radio", ctypes.c_void_p(), ctypes.c_void_p()
        combase = ctypes.OleDLL("combase")
        combase.WindowsCreateString(ctypes.c_wchar_p(name), len(name), ctypes.byref(text))
        try:
            combase.RoGetActivationFactory(text, RADIOS, ctypes.byref(radio))
        finally:
            combase.WindowsDeleteString(text)
        self.keep(radio)
        found = self.get(self.finished(self.get(radio, 6)), 8)
        every = [self.get(found, 6, i) for i in range(self.number(found, 7))]
        bluetooth = 3
        return radio, [r for r in every if self.number(r, 11) == bluetooth]


def _read_radio():
    """State of the Bluetooth radio, None without one."""
    with _Objects() as o:
        states = [o.number(radio, 9) for radio in o.radios()[1]]
    return None if not states else RADIO_ON if RADIO_ON in states else states[0]


def _read_adapter():
    """(knows Low Energy, can be a keyboard), None without a Bluetooth adapter."""
    from winrt.windows.devices.bluetooth import BluetoothAdapter

    adapter = BluetoothAdapter.get_default_async().get()
    return adapter and (adapter.is_low_energy_supported, adapter.is_peripheral_role_supported)


def _read_disk():
    """Free bytes where settings, skills and recordings go."""
    folder = store.home()
    place = next((p for p in (folder, *folder.parents) if p.exists()), None)
    if place is None:
        raise FileNotFoundError(folder)
    return shutil.disk_usage(place).free


def _keys(path):
    """Names below a place in the registry, none if it does not exist."""
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
        return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    return []


def _values(path):
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
        return {name: value for name, value, _ in (winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1]))}
    return {}


def _read_paired():
    """(iPhones paired as a keyboard needs it, whether one of them is connected, whether one is paired only as headphones are)"""
    from winrt.windows.devices.bluetooth import BluetoothConnectionStatus, BluetoothLEDevice

    from mirrorhand import gatt

    iphones, connected = gatt.paired(), False
    for address in iphones:
        device = BluetoothLEDevice.from_bluetooth_address_async(int(address, 16)).get()
        if device:
            connected = connected or device.connection_status == BluetoothConnectionStatus.CONNECTED
            device.close()
    classic = [_values(rf"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\{name[4:]}")  # what a device told Windows about itself
               for name in _keys(r"SYSTEM\CurrentControlSet\Enum\BTHENUM") if name.lower().startswith("dev_")]
    return len(iphones), connected, any(told.get("VID") == APPLE and told.get("COD", 0) & 0x1F00 == PHONE for told in classic)


def _read_firewall():
    """Rules and switches of the Windows firewall, straight from where it keeps them: that takes 8 ms and no administrator."""
    places = FIREWALL, r"SOFTWARE\Policies\Microsoft\WindowsFirewall"  # those of the person, those of a company
    rules = [str(rule) for place in places for rule in _values(rf"{place}\FirewallRules").values()]
    return rules, {category: _values(rf"{FIREWALL}\{key}") for category, (_, key) in PROFILES.items()}


@dataclass(frozen=True)
class Program:
    """A running program. Path and command line are known only for those that could be ours."""

    pid: int
    parent: int
    name: str
    started: float = 0.0  # time.time()
    busy: float = 0.0  # s of processor time so far
    memory: int = 0  # bytes that Windows has promised it, in RAM or page file
    session: int = 1  # 0: runs in the background for all who use this PC, and no person can close it
    priority: int = 8
    path: str = ""
    words: tuple[str, ...] = ()  # the command line

    def after(self, option):
        """The word after an option of the command line."""
        return next((b for a, b in zip(self.words, self.words[1:], strict=False) if a == option), "")


class _Entry(ctypes.Structure):  # SYSTEM_PROCESS_INFORMATION
    _fields_ = [("next", W.ULONG), ("threads", W.ULONG), ("other", ctypes.c_int64 * 3), ("started", ctypes.c_int64), ("user", ctypes.c_int64),
                ("kernel", ctypes.c_int64), ("length", W.USHORT), ("room", W.USHORT), ("name", ctypes.c_void_p), ("priority", W.LONG),
                ("pid", ctypes.c_size_t), ("parent", ctypes.c_size_t), ("handles", W.ULONG), ("session", W.ULONG), ("more", ctypes.c_size_t * 10),
                ("memory", ctypes.c_size_t)]


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = W.HANDLE
    k.QueryFullProcessImageNameW.argtypes = W.HANDLE, W.DWORD, ctypes.c_void_p, ctypes.POINTER(W.DWORD)
    k.TerminateProcess.argtypes = k.WaitForSingleObject.argtypes = W.HANDLE, W.DWORD
    k.CloseHandle.argtypes = (W.HANDLE,)
    k.LocalFree.argtypes = (ctypes.c_void_p,)
    return k


_k, _nt = _kernel(), ctypes.WinDLL("ntdll")
LOOK, END, WAIT = 0x1000, 0x1, 0x100000  # rights to a process


def _programs():
    """Every running program. One question to Windows takes 8 ms, asking each program 100."""
    size, table, too_small = W.ULONG(), None, 0xC0000004
    while (error := _nt.NtQuerySystemInformation(5, table, len(table or b""), ctypes.byref(size)) & 0xFFFFFFFF) == too_small:
        table = ctypes.create_string_buffer(size.value + 65_536)  # more may start meanwhile
    if error:
        raise OSError(f"Windows does not list the programs: {error:#x}")
    place, out = ctypes.addressof(table), []
    while True:
        p = _Entry.from_address(place)
        name, since_1601 = ctypes.wstring_at(p.name, p.length // 2) if p.name else "", 11_644_473_600
        out.append(Program(p.pid, p.parent, name, p.started / 1e7 - since_1601, (p.user + p.kernel) / 1e7, p.memory, p.session, p.priority))
        if not p.next:
            return out
        place += p.next


def _most(used):
    """(name, whether a person can close it) of the program that uses most. used: [(program, how much)]; those with the same name count together"""
    sums = collections.Counter()
    for p, much in used:
        sums[p.name, p.session > 0] += much
    return sums.most_common(1)[0][0]


def _busiest(before, after):
    """(how busy the processor was between two lists of programs in percent, *_most()), without this one, which works only while it checks"""
    then, free = {(p.pid, p.started): p.busy for p in before}, (0, os.getpid())  # number 0 stands for the time nobody used
    used = [(p, p.busy - then.get((p.pid, p.started), 0.0)) for p in after]
    idle = sum(much for p, much in used if p.pid in free)
    return 100 * (1 - idle / sum(much for _, much in used)), *_most((p, much) for p, much in used if p.pid not in free)


def _read_processor():
    time.sleep(WATCH / 2)  # by then most other readings are done and need no more of it
    before = _programs()
    time.sleep(WATCH / 2)
    return _busiest(before, _programs())


def _read_memory():
    """(bytes that programs can still get, *_most()). Not the free RAM: that is small on every PC, and the page file helps out."""
    status = (ctypes.c_uint64 * 8)(64)  # MEMORYSTATUSEX, its first number is its size
    if not _k.GlobalMemoryStatusEx(status):
        raise ctypes.WinError(ctypes.get_last_error())
    return status[4], *_most((p, p.memory) for p in _programs())


def _words(process):
    """The command line, split as the program itself sees it."""
    text, size = ctypes.create_string_buffer(70_000), W.ULONG()
    error = _nt.NtQueryInformationProcess(process, 60, text, len(text), ctypes.byref(size))
    length, place = struct.unpack_from("<HxxxxxxQ", text)
    if error or not length:
        return ()
    split, count = ctypes.WinDLL("shell32").CommandLineToArgvW, ctypes.c_int()
    split.restype = ctypes.POINTER(W.LPWSTR)
    words = split(ctypes.c_wchar_p(ctypes.wstring_at(place, length // 2)), ctypes.byref(count))
    try:
        return tuple(words[: count.value])
    finally:
        _k.LocalFree(words)


def _look(program):
    """The same with path and command line."""
    process = _k.OpenProcess(LOOK, False, program.pid)
    if not process:  # ended meanwhile, or started by an administrator
        return program
    try:
        path, size = ctypes.create_unicode_buffer(32_768), W.DWORD(32_768)
        _k.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        return replace(program, path=path.value, words=_words(process))
    finally:
        _k.CloseHandle(process)


def _read_programs():
    return [_look(p) if p.name.lower().startswith(("python", "uxplay", "mirrorhand")) else p for p in _programs()]


def _read_ports():
    """{port of this PC on which a program listens: its pid}"""
    listeners_with_pid = 3
    table = network.table(ctypes.WinDLL("iphlpapi").GetExtendedTcpTable, False, socket.AF_INET, listeners_with_pid, 0).raw
    rows = struct.iter_unpack("<6I", table[4: 4 + 24 * int.from_bytes(table[:4], "little")])
    return {socket.ntohs(port & 0xFFFF): pid for _, _, port, _, _, pid in rows}


def _read_settings(name="systemsettings.exe"):
    """Whether the settings of Windows are open. Once closed, they sleep in the background for a while."""
    from mirrorhand import desktop

    return desktop.shows({p.pid for p in _programs() if p.name.lower() == name})


def _read_service():
    """What the running MirrorHand says about itself, "off" or "silent"."""
    if link.port() not in _read_ports():  # knocking at a closed port takes 2 s
        return "off"
    with contextlib.closing(link.Link("doctor")) as line, contextlib.suppress(PhoneError):
        return line("status", wait=2)
    return "silent"


def _read_delay():
    """ms until the iPhone has confirmed a key, None unless MirrorHand is «ready»: it counts as a touch of the person and would stop an AI."""
    time.sleep(WATCH)  # by then the other readings no longer take the processor away
    if link.port() not in _read_ports():
        return None
    took = []
    with contextlib.closing(link.Link(link.PERSON)) as line:  # an AI would have to wait until the last touch of the person is 1.5 s ago
        while len(took) < 5 and sum(took) < 0.5:
            if line("status", wait=1)["state"] != "ready":
                return None
            try:
                for down in [1], []:  # 1 is no key but stands for «too many at once»: the iPhone ignores it, and MirrorHand has something to let go
                    time.sleep(0.05)
                    began = time.perf_counter()
                    line("keys", wait=1, down=down)
            except PhoneError as e:
                if e.code != "UNKNOWN_RESULT":  # no answer in this time, so it takes even longer
                    raise
            took.append(time.perf_counter() - began)
    return statistics.median(took) * 1000


def _read_api():
    """Whether the local API answers."""
    entry = store.load("api.json")
    port, token = (entry.get("port"), entry.get("token")) if isinstance(entry, dict) else (None, None)
    if port not in _read_ports():
        return False
    with contextlib.suppress(OSError, IndexError), socket.create_connection(("127.0.0.1", port), 2) as s:
        s.settimeout(2)
        s.sendall(f"GET /v1/status HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\n\r\n".encode())
        with s.makefile("rb") as answer:
            return answer.readline(100).split()[1] == b"200"
    return False


def _read_receiver():
    """Path of the receiver program, None without it."""
    from mirrorhand import airplay

    with contextlib.suppress(FileNotFoundError):
        return airplay.find_uxplay()
    return None


def _read_decoder():
    from mirrorhand import airplay

    exe = airplay.find_uxplay()
    if not os.path.exists(airplay.environment(exe)["GST_REGISTRY_1_0"]):
        raise FileNotFoundError("GStreamer still makes the list of its plugins")  # to ask now would begin a second one, which takes minutes
    return airplay.has_fast_decoder(exe)


def _read_picture():
    """{"state"}, while the iPhone is mirrored also {"fps", "age"}: new pictures in the last second, s since the newest one."""
    from mirrorhand.frames import Frames

    with contextlib.closing(Frames()) as frames:
        before = frames.count()
        if before:
            time.sleep(WATCH)
            with contextlib.suppress(PhoneError):  # it may end meanwhile
                now, arrived, _ = frames.latest()
                return {"state": "live", "fps": max(0, now - before) / WATCH, "age": max(0.0, time.perf_counter() - arrived)}
        return {"state": frames.info()["state"]}


def _read_text():
    """Whether Windows reads a drawn word: "" if so, else the error code or "unread"."""
    from PIL import Image, ImageDraw, ImageFont

    from mirrorhand import ocr

    picture = Image.new("RGB", (WIDTH, 120), "white")
    ImageDraw.Draw(picture).text((40, 30), "MirrorHand", "black", ImageFont.load_default(48))
    try:
        return "" if any("mirrorhand" in line.text.casefold().replace(" ", "") for line in ocr.read(picture)) else "unread"
    except PhoneError as e:
        return e.code


def _read_wanted():
    """What the person has switched on that comes from the iPhone over connections of its own."""
    chosen = store.load("settings.json", {})
    return [name for name in ("notices", "messages", "contacts") if isinstance(chosen, dict) and chosen.get(name) is True]


READERS = {
    "windows": lambda: sys.getwindowsversion().build, "disk": _read_disk, "memory": _read_memory, "processor": _read_processor, "radio": _read_radio,
    "adapter": _read_adapter, "paired": _read_paired, "networks": network.read, "firewall": _read_firewall, "programs": _read_programs,
    "settings": _read_settings, "ports": _read_ports, "service": _read_service, "delay": _read_delay, "api": _read_api, "receiver": _read_receiver,
    "decoder": _read_decoder,
    "receiver_port": lambda: store.load("receiver.json", {}).get("port", 0),  # the first of three; airplay.ports() would choose new ones if they are taken
    "picture": _read_picture, "text": _read_text, "clients": clients.clients,
    "wanted": _read_wanted,
    "allowed": lambda: network.kept("allowed") if store.load(bridge.FILE, {}) else None,  # None: nobody uses the shortcut
}


class Unknown(Exception):
    """A value could not be read."""


class _Facts:
    """What has been read. A value that is missing raises Unknown as soon as a check needs it."""

    def __init__(self, values):
        self.values = values

    def __getattr__(self, name):
        value = self.values.get(name, Unknown())
        if isinstance(value, Exception):
            raise Unknown from value
        return value

    def maybe(self, name, default):
        """For what a check can do without."""
        try:
            return getattr(self, name)
        except Unknown:
            return default

    @property
    def mirror(self):
        return self.maybe("picture", {}).get("state", "")

    @property
    def reached(self):
        """A picture has come through, so network and firewall are fine."""
        return self.mirror in ("live", "lost", "asleep")

    @property
    def lans(self):
        """Where the iPhone could be."""
        return [n for n in self.networks if n.gateway and not n.vpn]

    @property
    def owner(self):
        """The program at the control port."""
        pid = self.ports.get(link.port())
        return next((p for p in self.programs if p.pid == pid), None)

    @property
    def receivers(self):
        return [p for p in self.programs if p.name.lower().startswith("uxplay")]

    def parent(self, program):
        """None if it has ended. Windows gives a pid to a new program again, so what is younger is not the parent."""
        return next((p for p in self.programs if p.pid == program.parent and p.started <= program.started), None)


# Judging. Every function gets the facts and says what a person has to know.

def _check_windows(f):
    build = f.windows
    if build < WINDOWS_10:
        return _problem(f"Dieses Windows ist zu alt, Build {build}. Nötig ist Windows 10 Version 2004 oder neuer.",
                        f"This Windows is too old, build {build}. Windows 10 version 2004 or later is needed.",
                        ("Installiere alle Updates: Windows-Einstellungen > Windows Update.", "Install all updates: Windows Settings > Windows Update."),
                        page="ms-settings:windowsupdate")
    if build < WINDOWS_11:
        return _warning(f"Windows 10, Build {build}. Getestet ist nur Windows 11.", f"Windows 10, build {build}. Only Windows 11 is tested.")
    return _ok(f"Windows 11, Build {build}.", f"Windows 11, build {build}.")


def _gigabytes(n):
    text = f"{n / 1e9:.1f} GB"
    return text.replace(".", ","), text


def _check_disk(f):
    german, english = _gigabytes(f.disk)
    if f.disk >= NEARLY_FULL:
        return _ok(f"{german} sind frei.", f"{english} are free.")
    kind = _problem if f.disk < FULL else _warning
    return kind(f"Das Laufwerk ist fast voll, frei sind {german}.", f"The drive is almost full, {english} are free.",
                ("Schaffe Platz: Windows-Einstellungen > System > Speicher.", "Make room: Windows Settings > System > Storage."),
                page="ms-settings:storagesense")


def _close(german, english, name, closable):
    if closable:
        return (f"Schliesse Programme, die du gerade nicht brauchst. Am meisten {german} braucht {name}.",
                f"Close programs you do not need right now. {name} uses the most {english}.")
    return (f"Am meisten {german} braucht {name}, ein Dienst im Hintergrund. Warte, bis er fertig ist, sonst starte den PC neu.",
            f"{name} uses the most {english}, a service in the background. Wait until it has finished, otherwise restart the PC.")


def _check_memory(f):
    free, *most = f.memory
    german, english = _gigabytes(free)
    if free >= LITTLE:
        return _ok(f"Für Programme sind noch {german} Speicher da.", f"There are {english} of memory left for programs.")
    return _warning(f"Für Programme sind nur noch {german} Speicher da. Dann reagiert das iPhone spät, und Programme stürzen ab.",
                    f"There are only {english} of memory left for programs. Then the iPhone reacts late, and programs crash.",
                    _close("Speicher", "memory", *most))


def _check_processor(f):
    """Bluetooth gets its turn too late then. If the iPhone answers quickly all the same, there is nothing to worry about."""
    (load, *most), delay = f.processor, f.maybe("delay", None)
    if load < BUSY or delay is not None and delay <= SLOW:
        return _ok(f"Der Prozessor ist zu {load:.0f} % belegt.", f"The processor is at {load:.0f} %.")
    return _warning(f"Der PC ist sehr beschäftigt, der Prozessor zu {load:.0f} % belegt. Dann reagiert das iPhone spät, und Tasten wiederholen sich.",
                    f"The PC is very busy, its processor is at {load:.0f} %. Then the iPhone reacts late, and keys repeat.",
                    _close("Rechenzeit", "processor time", *most), KEY_REPEAT)


def _check_bluetooth(f):
    if f.maybe("radio", None) or f.adapter:
        return _ok("Dieser PC hat Bluetooth.", "This PC has Bluetooth.")
    return _problem("Dieser PC hat kein Bluetooth, oder der Adapter ist deaktiviert.", "This PC has no Bluetooth, or the adapter is disabled.",
                    ("Such ihn im Geräte-Manager unter Bluetooth und aktiviere ihn.", "Look for it in Device Manager under Bluetooth and enable it."),
                    ("Fehlt er, hilft ein Bluetooth-5-Adapter für USB.", "If there is none, a Bluetooth 5 adapter for USB helps."))


def _check_radio(f):
    if f.radio == RADIO_ON or (not f.radio and f.adapter):  # Windows does not always know the state of a radio
        return _ok("Bluetooth ist eingeschaltet.", "Bluetooth is on.")
    if f.radio == RADIO_LOCKED:
        return _problem("Ein Schalter am PC oder der Flugzeugmodus sperrt Bluetooth.", "A switch on the PC or airplane mode keeps Bluetooth off.",
                        ("Schalte den Flugzeugmodus aus oder such am PC den Funkschalter.", "Turn off airplane mode or look for a wireless switch on the PC."))
    return _problem("Bluetooth ist ausgeschaltet.", "Bluetooth is off.",
                    ("Schalte es ein: Windows-Einstellungen > Bluetooth und Geräte.", "Turn it on: Windows Settings > Bluetooth & devices."),
                    fix="radio", page="ms-settings:bluetooth")


def _check_role(f):
    if f.adapter is None:
        return _warning("Das zeigt sich erst mit eingeschaltetem Bluetooth.", "This is only known once Bluetooth is on.")
    if all(f.adapter):
        return _ok("Dieser PC kann für das iPhone eine Tastatur sein.", "This PC can be a keyboard for the iPhone.")
    return _problem("Der Bluetooth-Adapter dieses PC kann keine Tastatur sein.", "The Bluetooth adapter of this PC cannot be a keyboard.",
                    ("Installiere den neuesten Treiber des Adapters und prüfe nochmals.", "Install the newest driver of the adapter and check again."),
                    ("Hilft das nicht, braucht der PC einen anderen Adapter. Nicht jeder mit Bluetooth 5 kann es.",
                     "If that does not help, the PC needs another adapter. Not every one with Bluetooth 5 can do it."))


def _check_wifi(f):
    if any(n.kind == WIFI for n in f.networks):
        return _ok("Dieser PC hat WLAN.", "This PC has Wi-Fi.")
    if any(n.kind == ETHERNET and not re.search("virtual|bluetooth", n.name, re.I) for n in f.networks):
        return _ok("Kein WLAN, aber ein Kabel zum selben Router genügt auch.", "No Wi-Fi, but a cable to the same router is enough too.")
    return _problem("Dieser PC hat weder WLAN noch einen Netzwerkanschluss.", "This PC has neither Wi-Fi nor a network port.",
                    ("Aktiviere das WLAN im Geräte-Manager unter Netzwerkadapter.", "Enable Wi-Fi in Device Manager under Network adapters."))


def _is_old(program):
    """Version 1: Python with hid_peripheral.py, or with a mirror.py from the same folder. Its virtual environment lies there too."""
    script = Path(next((w for w in program.words[1:] if not w.startswith("-") or w in ("-m", "-c")), ""))  # an editor or a test may only name the file
    folders = [script.parent] * script.is_absolute() + list(Path(program.path).parents[2:3])
    return script.name == "hid_peripheral.py" or script.name == "mirror.py" and any((folder / "hid_peripheral.py").exists() for folder in folders)


def _is_service(program):
    return program.after("-m") == "mirrorhand"


def _strays(f):
    """Programs of ours that are in the way: version 1, a second service, a receiver without its service, and what these have started."""
    services = [p for p in f.programs if _is_service(p)]
    keep = f.owner if f.owner in services else max(services, key=lambda p: p.started, default=None)
    # A virtual environment starts each Python twice, one below the other, and both have the same command line.
    mine = {os.getpid(), os.getppid(), *((keep.pid, keep.parent) if keep else ())}
    strays = []
    for p in sorted((p for p in f.programs if p.words and p.pid not in mine), key=lambda p: p.started):  # what was started comes after its parent
        parent = f.parent(p)
        second = _is_service(p) and time.time() - p.started > OVERLAP
        alone = parent is None and p.name.lower().startswith("uxplay") and p.after("-n") == "MirrorHand"
        if second or alone or _is_old(p) or parent in strays:
            strays.append(p)
    return strays


def _check_copies(f):
    strays = _strays(f)
    if not strays:
        return _ok("Kein zweites MirrorHand ist im Weg.", "No second MirrorHand is in the way.")
    if any(map(_is_old, strays)):
        return _problem("Die alte Version 1 von MirrorHand läuft noch.", "The old version 1 of MirrorHand is still running.",
                        ("Schliesse die Fenster «MirrorHand keyboard and mouse» und «MirrorHand mirror».",
                         "Close the windows «MirrorHand keyboard and mouse» and «MirrorHand mirror»."), fix="copies")
    if any(map(_is_service, strays)):
        return _problem("MirrorHand läuft zweimal.", "MirrorHand is running twice.", SIGN_OUT, fix="copies")
    return _problem("Ein Empfänger von früher läuft noch.", "A receiver from earlier is still running.", SIGN_OUT, fix="copies")


def _check_service(f):
    if isinstance(f.service, dict):
        return _ok("MirrorHand läuft.", "MirrorHand is running.")
    if f.service == "off":
        return _problem("MirrorHand läuft nicht.", "MirrorHand is not running.", START, fix="service")
    owner, port = f.maybe("owner", None), link.port()
    if owner and owner.session not in {0, next((p.session for p in f.programs if p.pid == os.getpid()), owner.session)}:
        return _problem("MirrorHand läuft bei einem anderen Benutzer dieses PCs.", "MirrorHand is running for another user of this PC.",
                        ("Nur einer kann es benutzen: Beende es dort, dann startet es hier.", "Only one can use it: quit it there, then it starts here."))
    if owner and not _is_service(owner):
        return _problem(f"{owner.name} belegt den Anschluss {port} von MirrorHand.", f"{owner.name} has taken port {port} of MirrorHand.",
                        ("Beende dieses Programm und starte dann MirrorHand.", "Quit that program, then start MirrorHand."))
    return _problem("MirrorHand läuft, antwortet aber nicht.", "MirrorHand is running but does not answer.", RESTART, fix="service")


def _check_api(f):
    if f.api:
        return _ok("Die lokale Schnittstelle antwortet.", "The local interface answers.")
    why = _reason(f.service.get("api"))
    return _warning(f"Die lokale Schnittstelle antwortet nicht{why}. Einstellungen, Chat, Dateien und eigene Skripte gehen so nicht.",
                    f"The local interface does not answer{why}. Settings, chat, files and your own scripts do not work without it.", RESTART, fix="service")


def _reason(text):
    """In the words of MirrorHand or Windows, for whoever helps the person."""
    return f" ({text.rstrip('.')[:200]})" if text else ""


def _check_visible(f):
    announced = f.service.get("advertising", ["STARTED"])
    if f.service.get("keyboard") or announced and all(name.startswith("STARTED") for name in announced):
        return _ok("Das iPhone kann diesen PC als Tastatur finden.", "The iPhone can find this PC as a keyboard.")
    why = _reason(f.service.get("trouble"))
    return _problem(f"Das iPhone kann diesen PC nicht als Tastatur finden{why}.", f"The iPhone cannot find this PC as a keyboard{why}.", RESTART,
                    ("Hilft das nicht, starte den PC neu.", "If that does not help, restart the PC."), fix="service")


def _check_settings(f):
    if f.service.get("keyboard") or not f.settings:
        return _ok("Die Windows-Einstellungen sind nicht im Weg.", "Windows Settings are not in the way.")
    return _warning("Die Windows-Einstellungen sind offen. Dann verbindet sich das iPhone manchmal falsch.",
                    "Windows Settings are open. The iPhone may then connect the wrong way.",
                    ("Schliesse am PC die Windows-Einstellungen, bevor du koppelst.", "On the PC, close Windows Settings before you pair."))


def _pair():
    pc = socket.gethostname()
    return (("Schliesse am PC die Windows-Einstellungen: Offen stören sie.", "On the PC, close Windows Settings: while open they get in the way."),
            (f"Öffne am iPhone Einstellungen > Bluetooth und tippe unter «Andere Geräte» auf {pc}.",
             f"On the iPhone, open Settings > Bluetooth and tap {pc} under Other Devices."), CONFIRM)


def _pair_anew():
    """Only a person forgets a pairing: it takes both sides, and only they know what else needs it."""
    return (("Öffne am PC Windows-Einstellungen > Bluetooth und Geräte > Geräte und wähle bei jedem Eintrag dieses iPhones «Gerät entfernen».",
             "On the PC, open Windows Settings > Bluetooth & devices > Devices and choose Remove device for every entry of this iPhone."),
            ("Öffne am iPhone Einstellungen > Bluetooth, tippe beim PC auf (i) und dann auf «Dieses Gerät ignorieren».",
             "On the iPhone, open Settings > Bluetooth, tap (i) next to the PC, then Forget This Device."), *_pair())


def _check_pairing(f):
    iphones, _, classic = (1, 1, 0) if f.service.get("keyboard") else f.paired
    if iphones:
        return _ok("Ein iPhone ist gekoppelt.", "An iPhone is paired.")
    if classic:
        return _problem("Das iPhone ist nur wie ein Kopfhörer gekoppelt. Die Tastatur kennt es nicht.",
                        "The iPhone is paired only the way headphones are. It does not know the keyboard.", *_pair_anew())
    return _problem("Noch ist kein iPhone mit diesem PC gekoppelt.", "No iPhone is paired with this PC yet.", *_pair(), waits=True)


def _check_keyboard(f):
    if f.service.get("why_not") == "unclear":
        return _problem("Mehrere iPhones sind verbunden, und es ist nicht klar, welches im Bild ist.",
                        "Several iPhones are connected, and it is not clear which one is in the picture.",
                        ("Schalte an den anderen iPhones Bluetooth für eine Minute aus. Danach ist es für immer klar.",
                         "On the other iPhones, turn Bluetooth off for a minute. After that it is clear for good."))
    if f.service.get("why_not") == "another":
        return _problem("Verbunden ist nur ein anderes iPhone, nicht das ausgewählte.", "Only another iPhone is connected, not the chosen one.",
                        ("Schalte am ausgewählten iPhone Bluetooth aus und wieder ein.", "On the chosen iPhone, turn Bluetooth off and on again."),
                        ("Oder wähle das andere: in MirrorHand unter «Geräte», oder indem du dort die Bildschirmsynchronisierung startest.",
                         "Or choose the other one: in MirrorHand under Devices, or by starting Screen Mirroring there."))
    if f.service.get("keyboard"):
        if f.service.get("media", 1):
            return _ok("Das iPhone hört auf Tastatur und Medientasten.", "The iPhone listens to the keyboard and the media keys.")
        return _problem("Das iPhone hört nicht auf die Medientasten.", "The iPhone does not listen to the media keys.", BLUETOOTH_AGAIN)
    owner = f.maybe("owner", None)
    age = time.time() - owner.started if owner else PATIENCE
    if age < PATIENCE:
        return _problem(f"MirrorHand läuft erst seit {age:.0f} s, das iPhone verbindet sich noch.",
                        f"MirrorHand started {age:.0f} s ago, the iPhone is still connecting.",
                        ("Warte eine halbe Minute und prüfe nochmals.", "Wait half a minute and check again."), waits=True)
    if f.paired[1]:
        return _problem("Die Koppelung ist veraltet: Das iPhone ist verbunden, hört aber nicht auf die Tastatur.",
                        "The pairing is stale: the iPhone is connected but does not listen to the keyboard.", *_pair_anew())
    pc = socket.gethostname()
    return _problem("Das iPhone ist gekoppelt, aber gerade nicht verbunden.", "The iPhone is paired but not connected right now.",
                    ("Entsperre das iPhone und leg es in die Nähe des PC.", "Unlock the iPhone and put it near the PC."),
                    (f"Öffne am iPhone Einstellungen > Bluetooth und tippe auf {pc}.", f"On the iPhone, open Settings > Bluetooth and tap {pc}."),
                    ("Hilft das nicht, schalte dort Bluetooth aus und wieder ein.", "If that does not help, turn Bluetooth off and on again there."))


def _check_touch(f):
    if f.service.get("touch"):
        return _ok("Das iPhone hört auf den Touchscreen.", "The iPhone listens to the touch screen.")
    return _problem("Das iPhone kennt den Touchscreen noch nicht.", "The iPhone does not know the touch screen yet.",
                    BLUETOOTH_AGAIN, ("Hilft das nicht, kopple neu:", "If that does not help, pair anew:"), *_pair_anew())


def _check_delay(f):
    if f.delay is None:
        return Finding(SKIPPED, ("Gerade nicht gemessen: Jemand benutzt das iPhone.", "Not measured now: somebody is using the iPhone."))
    if f.delay <= SLOW:
        return _ok(f"Das iPhone bestätigt jede Taste nach {f.delay:.0f} ms.", f"The iPhone confirms every key after {f.delay:.0f} ms.")
    load = f.maybe("processor", None)
    german, english = (f" Der Prozessor ist zu {load[0]:.0f} % belegt.", f" The processor is at {load[0]:.0f} %.") if load else ("", "")
    closer = "Leg das iPhone näher an den PC und prüfe nochmals.", "Put the iPhone closer to the PC and check again."
    causes = _judge(_check_processor, f).todo[:1] + _judge(_check_memory, f).todo or [closer]
    return _warning(f"Bluetooth ist langsam, {f.delay:.0f} ms für jede Taste. Normal sind 2 bis 14 ms.{german}",
                    f"Bluetooth is slow, {f.delay:.0f} ms for each key. Normal is 2 to 14 ms.{english}", *causes, KEY_REPEAT)


def _phone_links(f):
    """Phone Link by Microsoft, as far as it runs for the person who uses MirrorHand."""
    mine = next((p.session for p in f.programs if p.pid == os.getpid()), None)
    return [p for p in f.programs if p.name.lower() == "phoneexperiencehost.exe" and mine in (None, p.session)]


def _check_messages(f):
    """Always a warning: the iPhone can be seen and used without them. Phone Link runs on many PCs without being in the way, so running is not enough."""
    if not f.wanted:
        return _ok("Nachrichten, Kontakte und Mitteilungen sind ausgeschaltet.", "Messages, contacts and notifications are switched off.")
    state = f.maybe("messages", None)  # None: only the running MirrorHand knows
    problems = {part["problem"] for part in (state or {}).values()} - {""}
    missing = "notices" in f.wanted and f.service.get("notices")
    held = "PHONE_LINK" in problems
    if _phone_links(f) and (held or missing or state is None and set(f.wanted) != {"contacts"}):
        return _warning("Smartphone-Link von Microsoft läuft. Es belegt am iPhone die Verbindung für Nachrichten und Mitteilungen.",
                        "Phone Link by Microsoft is running. It holds the connection of the iPhone for messages and notifications.",
                        ("Beende Smartphone-Link. Es zeigt das iPhone dann nicht mehr, bis du es wieder öffnest.",
                         "Quit Phone Link. It no longer shows the iPhone then, until you open it again."),
                        ("Startet es von selbst wieder: Windows-Einstellungen > Apps > Installierte Apps > Smartphone-Link > Erweiterte Optionen > "
                         "Berechtigungen für Hintergrund-Apps > Nie.",
                         "If it comes back by itself: Windows Settings > Apps > Installed apps > Phone Link > Advanced options > "
                         "Background app permissions > Never."), fix="phonelink")
    if held:
        return _warning("Ein anderes Programm belegt die Verbindung für Nachrichten.", "Another program holds the connection for messages.",
                        ("Beende andere Programme, die Nachrichten des iPhone zeigen.", "Quit other programs that show messages of the iPhone."))
    for code, german, english in (("NO_MESSAGES", "Mitteilungen anzeigen", "Show Notifications"), ("NO_CONTACTS", "Kontakte synchronisieren", "Sync Contacts")):
        if code in problems:
            return _warning(f"Das iPhone erlaubt es diesem PC nicht ({code}).", f"The iPhone does not allow this PC to do that ({code}).",
                            (f"Öffne am iPhone Einstellungen > Bluetooth, tippe neben diesem PC auf (i) und schalte «{german}» ein.",
                             f"On the iPhone, open Settings > Bluetooth, tap (i) next to this PC and switch on {english}."))
    if problems or missing:
        why = _reason(", ".join(sorted(problems)) or missing)
        return _warning(f"Nachrichten, Kontakte oder Mitteilungen kommen gerade nicht an{why}.", f"Messages, contacts or notifications do not arrive now{why}.",
                        BLUETOOTH_AGAIN)
    return _ok("Nichts ist den Nachrichten, Kontakten und Mitteilungen im Weg.", "Nothing is in the way of messages, contacts and notifications.")


def _check_network(f):
    if f.reached:
        return _ok("iPhone und PC sind im selben Netzwerk.", "iPhone and PC are in the same network.")
    if not f.lans:
        return _problem("Dieser PC ist mit keinem Netzwerk verbunden.", "This PC is not connected to any network.",
                        ("Verbinde ihn mit dem WLAN des iPhones.", "Connect it to the Wi-Fi of the iPhone."), page="ms-settings:network-wifi")
    if all("virtual" in n.name.lower() for n in f.lans):
        return _warning(f"Dieser PC ist nur über einen virtuellen Adapter im Netzwerk: {f.lans[0].name}. Dort meldet sich der Empfänger vielleicht nicht an.",
                        f"This PC is in the network only through a virtual adapter: {f.lans[0].name}. The receiver may not announce itself there.",
                        ("Verbinde den PC direkt mit dem WLAN.", "Connect the PC to the Wi-Fi directly."), page="ms-settings:network-wifi")
    guest = next((n.network for n in f.lans if GUESTS.search(n.network)), "")
    if guest:
        return _warning(f"«{guest}» sieht nach einem Gastnetz aus. Dort sehen Geräte einander oft nicht.",
                        f"«{guest}» looks like a guest network. There, devices often cannot see each other.",
                        ("Findet das iPhone MirrorHand nicht, nimm für beide ein eigenes WLAN.",
                         "If the iPhone does not find MirrorHand, use a Wi-Fi of your own for both."), page="ms-settings:network-wifi")
    return _ok("Dieser PC ist mit einem Netzwerk verbunden.", "This PC is connected to a network.")


def _check_vpn(f):
    active = [n.name for n in f.networks if n.vpn]
    if f.reached or not active:
        return _ok("Kein VPN ist im Weg.", "No VPN is in the way.")
    return _warning(f"Ein VPN ist eingeschaltet: {active[0]}.", f"A VPN is on: {active[0]}.",
                    ("Findet das iPhone MirrorHand nicht, schalte das VPN aus oder erlaube darin das lokale Netzwerk.",
                     "If the iPhone does not find MirrorHand, turn off the VPN or allow the local network in it."), page="ms-settings:network-vpn")


def _check_receiver(f):
    from mirrorhand import airplay

    if f.receiver is None:
        return _problem("Das Programm für das Bild fehlt: uxplay.exe.", "The program for the picture is missing: uxplay.exe.", REINSTALL)
    if f.service.get("receiver") == airplay.PREPARES:
        return _problem("Das Bild wird vorbereitet. Das dauert beim ersten Start bis zu drei Minuten.",
                        "The picture is being prepared. At the first start, this takes up to three minutes.",
                        ("Warte kurz. Tasten und Berührungen gehen schon.", "Wait a moment. Keys and touches work already."), waits=True)
    if f.picture["state"] == "off" or not f.receivers:
        why = _reason(f.service.get("receiver"))
        return _problem(f"Der Empfänger für das Bild läuft nicht{why}.", f"The receiver for the picture is not running{why}.", RESTART, fix="receiver")
    if not {p.pid for p in f.receivers} & set(f.ports.values()):
        return _problem("Der Empfänger nimmt keine Verbindung an.", "The receiver accepts no connection.", RESTART, fix="receiver")
    ours = {"MirrorHand": f.owner, **{p.name: p for p in f.receivers if f.owner and p.parent == f.owner.pid}}
    slow = next((name for name, p in ours.items() if p and p.priority < HIGH), "")
    if slow:  # an iPhone that gets no answer for some seconds hangs up
        kind = _problem if f.mirror == "lost" else _warning
        return kind(f"{slow} läuft ohne Vorrang. Ist der PC beschäftigt, antwortet es zu spät, und das Bild bricht ab.",
                    f"{slow} runs without high priority. On a busy PC it answers too late, and the picture breaks off.", RESTART,
                    fix="service" if slow == "MirrorHand" else "receiver")
    if f.maybe("decoder", True):
        return _ok("Der Empfänger für das Bild läuft.", "The receiver for the picture is running.")
    return _warning("Der Empfänger läuft ohne den schnellen Decoder. Das Bild kommt etwa 0,2 s später.",
                    "The receiver runs without the fast decoder. The picture comes about 0.2 s later.",
                    ("Installiere den neuesten Treiber der Grafikkarte.", "Install the newest driver of the graphics card."))


def _check_rivals(f):
    foreign = [p for p in f.receivers if f.owner and p.parent != f.owner.pid]
    named = [p for p in f.programs if re.sub("[^a-z0-9]", "", p.name.lower()).startswith(RIVALS)]
    holders = {f.ports.get(f.maybe("receiver_port", 0) + i) for i in range(3)} - {p.pid for p in f.receivers}
    rivals = [p.name for p in foreign + named + [p for p in f.programs if p.pid in holders]]
    if f.reached or not rivals:
        return _ok("Kein anderes AirPlay-Programm ist im Weg.", "No other AirPlay program is in the way.")
    return _warning(f"{rivals[0]} empfängt auch AirPlay oder belegt den Anschluss dafür.", f"{rivals[0]} receives AirPlay too, or has taken the port for it.",
                    ("Findet das iPhone MirrorHand nicht, beende dieses Programm.", "If the iPhone does not find MirrorHand, quit that program."))


def _verdict(rules, program, profile, protocols):
    """"allowed", "blocked" or "missing": may others connect to this program? Every protocol needs a rule, and one that blocks wins."""
    def place(path):
        return os.path.normcase(os.path.realpath(os.path.expandvars(path)))

    found = {protocol: set() for protocol in protocols}
    for text in rules:
        if program.name.lower() not in text.lower():
            continue
        rule = collections.defaultdict(list)
        for part in text.split("|"):
            key, _, value = part.partition("=")
            rule[key].append(value)
        active = rule["Active"] == ["TRUE"] and rule["Dir"] == ["In"] and profile in (rule["Profile"] or [profile])
        if active and place((rule["App"] or [""])[0]) == place(program):
            for protocol in rule["Protocol"] or found:
                found.get(protocol, set()).update(rule["Action"])
    if any("Block" in actions for actions in found.values()):
        return "blocked"
    return "allowed" if all("Allow" in actions for actions in found.values()) else "missing"


def _shut_out(f, program, *protocols):
    """Why the firewall does not let the iPhone through to this program, None if it does."""
    rules, switches = f.firewall
    verdicts = {}
    for category in {n.category for n in f.lans} or {PUBLIC}:
        on, shut = (switches.get(category, {}).get(key, default) for key, default in (("EnableFirewall", 1), ("DoNotAllowExceptions", 0)))
        verdicts[category] = "allowed" if not on else "shut" if shut else _verdict(rules, program, PROFILES[category][0], protocols)
    found = set(verdicts.values())
    allow = (("Öffne Systemsteuerung > Windows Defender Firewall > Eine App oder ein Feature durch die Windows Defender Firewall zulassen.",
              "Open Control Panel > Windows Defender Firewall > Allow an app or feature through Windows Defender Firewall."),
             (f"Klicke auf «Einstellungen ändern». Fehlt {program.stem} in der Liste, füge es mit «Andere App zulassen» hinzu: «{program}».",
              f"Click Change settings. If {program.stem} is not in the list, add it with Allow another app: «{program}»."),
             (f"Setze bei {program.stem} den Haken bei «Privat», nicht bei «Öffentlich», und schliesse mit OK.",
              f"Tick Private next to {program.stem}, not Public, and close with OK."))
    if PUBLIC in verdicts:
        allow += (("Windows stuft dieses Netzwerk als öffentlich ein, dort hilft der Haken nicht. " + OWN_WIFI[0],
                   "Windows treats this network as public, where the tick does not help. " + OWN_WIFI[1]),)
    if "shut" in found:
        return _problem("Die Firewall blockiert alle eingehenden Verbindungen, auch die des iPhones.",
                        "The firewall blocks all incoming connections, the iPhone's too.",
                        ("Öffne Windows-Sicherheit > Firewall- und Netzwerkschutz > dein Netzwerk und nimm den Haken bei «Eingehende Verbindungen» weg.",
                         "Open Windows Security > Firewall & network protection > your network and clear the box under Incoming connections."),
                        page="windowsdefender://network/")
    if "blocked" in found:  # somebody decided that, so no program changes it back
        return _problem(f"Eine Regel der Firewall sperrt {program.name}. Sie entsteht, wenn jemand die Frage von Windows abbricht.",
                        f"A rule of the firewall blocks {program.name}. It appears when somebody cancels the question of Windows.", *allow, page=ALLOWED_APPS)
    if "missing" not in found:
        return None
    if verdicts.get(PUBLIC) == "missing" and _verdict(rules, program, "Private", protocols) == "allowed":
        return _problem("Dieses Netzwerk gilt als öffentlich. Dort lässt die Firewall das iPhone nicht durch.",
                        "This network is marked as public. There, the firewall does not let the iPhone through.",
                        OWN_WIFI, page="ms-settings:network")
    return _problem(f"Die Firewall lässt das iPhone nicht zu {program.name} durch.", f"The firewall does not let the iPhone through to {program.name}.",
                    *allow, fix="firewall", page=ALLOWED_APPS)


def _check_firewall(f):
    """The receiver needs TCP and UDP. Python itself serves files, the clipboard and the shortcut over TCP. Picture and touch work without that."""
    found = None if f.reached else _shut_out(f, f.receiver, "6", "17")
    files = None if found else _shut_out(f, Path(getattr(f.maybe("owner", None), "path", "") or sys.executable), "6")
    if files:
        return files._replace(state=WARNING, detail=(f"Dateien und Zwischenablage gehen nicht. {files.detail[0]}",
                                                     f"Files and the clipboard do not work. {files.detail[1]}"))
    allowed, lans = f.maybe("allowed", None), f.maybe("lans", ())
    if not found and allowed is not None and lans and all(bridge.shut(n, allowed) for n in lans):
        return _warning("Der Kurzbefehl am iPhone erreicht diesen PC nicht, weil Windows dieses Netzwerk als öffentlich einstuft. Dateien gehen über Safari.",
                        "The shortcut on the iPhone cannot reach this PC, because Windows treats this network as public. Files go through Safari.",
                        OWN_WIFI, page="ms-settings:network")
    return found or _ok("Die Firewall lässt das iPhone durch.", "The firewall lets the iPhone through.")


def _check_mirroring(f):
    if f.reached or f.picture["state"] == "connecting":
        return _ok("Das iPhone hat MirrorHand gewählt.", "The iPhone has chosen MirrorHand.")
    name = next((n.network for n in f.maybe("lans", ()) if n.network), "")
    where = (f" Der PC ist in «{name}».", f" The PC is in «{name}».") if name else ("", "")
    return _problem("Das iPhone zeigt sein Bild noch nicht hier.", "The iPhone does not show its screen here yet.",
                    ("Wische am iPhone von oben rechts nach unten ins Kontrollzentrum.", "On the iPhone, swipe down from the top right to Control Center."),
                    ("Tippe auf Bildschirmsynchronisierung und dann auf MirrorHand.", "Tap Screen Mirroring, then MirrorHand."),
                    ("Fragt das iPhone nach einem Code: Er steht im Fenster von MirrorHand.", "If the iPhone asks for a code: it is in the MirrorHand window."),
                    (f"Fehlt MirrorHand in der Liste, ist das iPhone in einem anderen WLAN.{where[0]}",
                     f"If MirrorHand is not in the list, the iPhone is in another Wi-Fi.{where[1]}"), waits=True)


def _check_lock(f):
    if f.picture["state"] != "asleep":
        return _ok("Das iPhone ist entsperrt.", "The iPhone is unlocked.")
    return _problem("Das iPhone ist gesperrt.", "The iPhone is locked.",
                    ("Entsperre es von Hand. MirrorHand gibt nie einen Code ein.", "Unlock it by hand. MirrorHand never enters a passcode."),
                    ("Soll es wach bleiben: Einstellungen > Anzeige & Helligkeit > Automatische Sperre > Nie.",
                     "To keep it awake: Settings > Display & Brightness > Auto-Lock > Never."))


def _check_picture(f):
    """A still iPhone sends no pictures for up to a minute, so only the state counts."""
    state, fps, age = (f.picture.get(key, 0) for key in ("state", "fps", "age"))
    if state == "live" and fps:
        return _ok(f"Das Bild kommt an, {fps:.0f} Bilder in der letzten Sekunde.", f"The picture arrives, {fps:.0f} pictures in the last second.")
    if state == "live":
        return _ok(f"Das Bild ist da und steht still. Das letzte kam vor {age:.0f} s, das ist normal.",
                   f"The picture is here and holds still. The last one came {age:.0f} s ago, which is normal.")
    if state == "connecting":
        return _problem("Das iPhone verbindet sich gerade, es kam noch kein Bild.", "The iPhone is connecting, no picture has come yet.",
                        ("Gib am iPhone den Code ein, der im Fenster von MirrorHand steht.", "On the iPhone, enter the code from the MirrorHand window."))
    return _problem("Vom iPhone kommt kein Bild mehr.", "No picture comes from the iPhone any more.", WI_FI,
                    ("Öffne das Kontrollzentrum, tippe auf Bildschirmsynchronisierung, beende sie und wähle MirrorHand nochmals.",
                     "Open Control Center, tap Screen Mirroring, stop it and choose MirrorHand again."))


def _check_text(f):
    if not f.text:
        return _ok("Windows liest den Text auf dem Bild.", "Windows reads the text in the picture.")
    lacks = f.text == "NO_OCR_LANGUAGE"
    return _problem("Windows fehlt die Texterkennung, die KI sieht keinen Text." if lacks else "Die Texterkennung von Windows liest nicht richtig.",
                    "Windows lacks text recognition, the AI sees no text." if lacks else "The text recognition of Windows does not read correctly.",
                    ("Öffne Windows-Einstellungen > Zeit und Sprache > Sprache und Region und füge Deutsch oder Englisch hinzu.",
                     "Open Windows Settings > Time & language > Language & region and add English or German."), page="ms-settings:regionlanguage")


def _check_ai(f):
    names = ", ".join(c["name"] for c in f.clients if c["connected"])
    old = next((c["name"] for c in f.clients if c["outdated"]), "")
    if old:
        return _warning(f"Der Eintrag von MirrorHand in {old} ist veraltet oder ausgeschaltet.", f"The entry of MirrorHand in {old} is outdated or off.",
                        ("Verbinde dieses Programm in den Einstellungen von MirrorHand neu.", "Connect that program again in the settings of MirrorHand."))
    if names:
        return _ok(f"Verbunden: {names}.", f"Connected: {names}.")
    why = _reason(next((c["problem"] for c in f.clients if c["problem"]), ""))
    return _warning(f"Noch ist kein KI-Programm mit MirrorHand verbunden{why}.", f"No AI program is connected with MirrorHand yet{why}.",
                    ("Verbinde eines in den Einstellungen von MirrorHand.", "Connect one in the settings of MirrorHand."))


# The chain, from the bottom to the top. id: title in German and English, judge
CHECKS = {
    "windows": ("Windows", "Windows", _check_windows),
    "disk": ("Speicherplatz", "Disk space", _check_disk),
    "memory": ("Arbeitsspeicher", "Memory", _check_memory),
    "processor": ("Prozessor", "Processor", _check_processor),
    "bluetooth": ("Bluetooth-Adapter", "Bluetooth adapter", _check_bluetooth),
    "radio": ("Bluetooth eingeschaltet", "Bluetooth is on", _check_radio),
    "role": ("PC als Tastatur", "PC as a keyboard", _check_role),
    "wifi": ("WLAN-Adapter", "Wi-Fi adapter", _check_wifi),
    "copies": ("Nur ein MirrorHand", "Only one MirrorHand", _check_copies),
    "service": ("MirrorHand läuft", "MirrorHand is running", _check_service),
    "api": ("Schnittstelle", "Local API", _check_api),
    "visible": ("Sichtbar für das iPhone", "Visible to the iPhone", _check_visible),
    "settings": ("Windows-Einstellungen", "Windows Settings", _check_settings),
    "pairing": ("iPhone gekoppelt", "iPhone paired", _check_pairing),
    "keyboard": ("Tastatur", "Keyboard", _check_keyboard),
    "touch": ("Touchscreen", "Touch screen", _check_touch),
    "delay": ("Bluetooth-Verzögerung", "Bluetooth delay", _check_delay),
    "messages": ("Nachrichten", "Messages", _check_messages),
    "network": ("Netzwerk", "Network", _check_network),
    "vpn": ("VPN", "VPN", _check_vpn),
    "receiver": ("Empfänger", "Receiver", _check_receiver),
    "rivals": ("Andere AirPlay-Programme", "Other AirPlay programs", _check_rivals),
    "firewall": ("Firewall", "Firewall", _check_firewall),
    "mirroring": ("Bildschirmsynchronisierung", "Screen Mirroring", _check_mirroring),
    "lock": ("iPhone entsperrt", "iPhone unlocked", _check_lock),
    "picture": ("Bild", "Picture", _check_picture),
    "text": ("Texterkennung", "Text recognition", _check_text),
    "ai": ("KI-Programme", "AI programs", _check_ai),
}


def _judge(judge, facts):
    try:
        return judge(facts)
    except Exception as e:  # one odd value must not hide all other checks
        why = getattr(e.__cause__ or e, "code", None) or type(e.__cause__ or e).__name__
        if why == "TimeoutError":
            return _warning("Das liess sich nicht prüfen: Windows antwortet nicht.", "This could not be checked: Windows does not answer.")
        return _warning(f"Das liess sich nicht prüfen ({why}).", f"This could not be checked ({why}).")


# Repairing

def switch_on_bluetooth():
    """Turns on the Bluetooth radio, without an administrator. Not yet tried on a PC whose Bluetooth was off."""
    with _Objects() as o:
        every, bluetooth = o.radios()
        allowed = 1
        if o.number(o.finished(o.get(every, 9)), 8) != allowed:
            raise PermissionError("Windows does not let programs switch radios: Settings > Privacy & security > Radios")
        for radio in bluetooth:
            if o.number(radio, 9) != RADIO_ON and o.number(o.finished(o.get(radio, 6, RADIO_ON)), 8) != allowed:
                raise PermissionError("Windows does not let programs switch on Bluetooth")


def end_program(program):
    """Ends exactly this program. By now its number could belong to another one, but not any more while we hold it."""
    process = _k.OpenProcess(END | WAIT, False, program.pid)
    if not process:
        error, gone = ctypes.get_last_error(), 87
        if error == gone:
            return
        raise ctypes.WinError(error)
    try:
        if any((p.pid, p.started) == (program.pid, program.started) for p in _programs()):
            done, error = _k.TerminateProcess(process, 1), ctypes.get_last_error()
            if _k.WaitForSingleObject(process, 20_000 if done else 0):  # what has ended by itself cannot be ended, and that is fine
                raise TimeoutError(f"{program.name} does not end") if done else ctypes.WinError(error)
    finally:
        _k.CloseHandle(process)


def _run(work, function, *given):
    try:
        work.set_result(function(*given))
    except Exception as e:  # whatever goes wrong there belongs to whoever waits for it
        work.set_exception(e)


class Doctor:
    """Checks and repairs. All methods may be called from several threads.

    What changes this PC comes in from outside, so that tests can see what would happen:
    restart_receiver(), restart_service()   without them, these repairs are left to the person
    allow_receiver(path)   lets this program and Python through the firewall, with one command as administrator. Without it, a page opens.
                           A rule that blocks was the decision of a person, so that is only explained.
    switch_on(), end(program), show(address of a settings page)
    facts   {name: function} instead of those in READERS"""

    def __init__(self, *, restart_receiver=None, restart_service=None, allow_receiver=None, switch_on=switch_on_bluetooth, end=end_program,
                 show=os.startfile, facts=None, language=None):
        self.language = language or windows_language()
        self._readers, self._show = {**READERS, **(facts or {})}, show
        self._repairs = {
            "radio": lambda f: switch_on(), "copies": lambda f: [end(p) for p in _strays(f)],
            "phonelink": lambda f: [end(p) for p in _phone_links(f)],  # behind a warning, so only a click on this very button gets here
            "service": restart_service and (lambda f: restart_service()), "receiver": restart_receiver and (lambda f: restart_receiver()),
            "firewall": allow_receiver and (lambda f: allow_receiver(f.receiver)),
        }
        self._work, self._lock, self._turn = {}, threading.Lock(), threading.Lock()

    def report(self):
        """Every check, from the bottom to the top: {"checks": [{"id", "ok", "state", "title", "detail", "todo", "fix", "waits"}, …]}"""
        return self._told(self._examine()[1])

    def hardware(self):
        """Whether this PC can do it at all: {"able": True, False, or None if that is not known yet, "checks": as in report()}"""
        facts, checks = self._read(("windows", "disk", "radio", "adapter", "networks"), FIRST), {}
        for id in ("windows", "disk", "bluetooth", "radio", "role", "wifi"):
            without = id in ("radio", "role") and checks["bluetooth"].state == PROBLEM
            checks[id] = self._check(id, Finding(SKIPPED, NOT_YET) if without else _judge(CHECKS[id][-1], facts))
        lacks = any(c.state == PROBLEM for id, c in checks.items() if id != "radio")  # that can be switched on
        return self._told(checks.values(), able=False if lacks else checks["role"].state == OK or None)

    def _told(self, checks, **more):
        return {"checks": [c.told(self.language) for c in checks], **more}

    def _check(self, id, found):
        return Check(id, CHECKS[id][:2], found.state, found.detail, found.todo, found.fix if self._repairs.get(found.fix) else found.page, found.waits)

    def _examine(self):
        facts, out, waits = self._read(self._readers, LIMIT), [], False
        for id, (*_, judge) in CHECKS.items():
            check = self._check(id, Finding(SKIPPED, NOT_YET) if waits else _judge(judge, facts))
            waits = waits or check.state == PROBLEM
            out.append(check)
        return facts, out

    def _read(self, names, seconds):
        end, values = time.monotonic() + seconds, {}
        work = {name: self._start(name, self._readers[name]) for name in names}
        for name, one in work.items():
            try:
                values[name] = one.result(max(0.0, end - time.monotonic()))
            except Exception as e:  # whatever goes wrong in one place, the other checks go on
                values[name] = e
        return _Facts(values)

    def _start(self, name, function, *given):
        """Runs function in a thread of its own. If the last one still hangs, we wait for that one: nothing piles up."""
        with self._lock:
            work = self._work.get(name)
            if work is None or work.done():
                work = self._work[name] = Future()
                try:  # threading.Thread would wait until it runs, and none can begin as long as another one is loading a DLL. We saw 9 s.
                    _thread.start_new_thread(_run, (work, function, *given))
                except RuntimeError as e:  # no memory left for one more
                    work.set_exception(e)
            return work

    def fix_all(self, stop=None):
        """The button «Fix problem»: works through the chain, checks again after every repair, and stops where it is the person's turn. The first
        check with state «problem» then says what to do. "fixed": what a repair has made right, "failed": why one did not work. stop: threading.Event"""
        return self._fix(None, stop or threading.Event())

    def fix(self, id, *, stop=None):
        """Repairs what one check has found, «all» stands for fix_all(). Everything is checked again afterwards."""
        if id != "all" and id not in CHECKS:
            raise PhoneError("NO_CHECK", f"there is no check «{id}»")
        return self._fix(None if id == "all" else id, stop or threading.Event())

    def _fix(self, id, stop):
        repaired, used, failed, back = {}, set(), "", 0.0  # what the repaired checks said before
        with self._turn:  # two clicks do not repair twice
            while True:
                facts, checks = self._examine()
                bad = next((c for c in checks if c.state == PROBLEM or c.id == id), None)  # after a problem nothing is known yet
                if bad is None or bad.state not in (PROBLEM, WARNING) or stop.is_set():
                    break
                if (bad.id in RETURNING or bad.fix in used) and time.monotonic() < back:
                    stop.wait(0.2)
                    continue
                if not bad.fix or bad.fix in used or id not in (None, bad.id):
                    if repaired.get(bad.id) == bad.detail:  # the person may have said no when Windows asked
                        failed = ("Die Reparatur hat nichts geändert.", "The repair has changed nothing.")[self.language != "de"]
                    break
                try:
                    if not self._repair(bad.fix, facts, stop):
                        break
                except Exception as e:  # these functions come from outside, and the person has to know why nothing has changed
                    failed = getattr(e, "strerror", None) or str(e) or type(e).__name__
                    break
                repaired[bad.id] = bad.detail
                used.add(bad.fix)
                back = time.monotonic() + RETURN
        fixed = [c.id for c in checks if c.state in (OK, WARNING) and repaired.get(c.id, c.detail) != c.detail]
        return self._told(checks, fixed=fixed, failed=failed)

    def _repair(self, name, facts, stop):
        """True once it is done; False if it is the person's turn on a page of the settings, or if stop came first."""
        if name not in self._repairs:
            self._show(name)
            return False
        work, end = self._start(f"repair {name}", self._repairs[name], facts), time.monotonic() + REPAIR
        while not work.done() and not stop.wait(0.05):
            if time.monotonic() > end:
                raise TimeoutError("this takes too long, look for a question of Windows")
        if work.done():
            work.result()
        return work.done()


# Command line

def _print(checks):
    marks = {OK: "ok", WARNING: "!", PROBLEM: "X", SKIPPED: "-"}
    for c in checks:
        print(f"  {marks[c['state']]:<4}{c['title']:<28}{c['detail']}")
        for i, step in enumerate(c["todo"], 1):
            print(f"{'':<34}{i}. {step}")


def main(argv=None, doctor=None):
    parser = argparse.ArgumentParser(prog="python -m mirrorhand.doctor", description="Finds out why the iPhone cannot be seen or used.")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--fix", action="store_true", help="repair what a program can repair, then say what is left; without this, nothing changes")
    what.add_argument("--hardware", action="store_true", help="only whether this PC can do it at all; exit code 0: yes, 1: no, 3: not known yet")
    parser.add_argument("--json", action="store_true", help="for programs")
    parser.add_argument("--language", choices=("de", "en"), help="German or English, otherwise that of Windows")
    options = parser.parse_args(argv)
    doctor = doctor or Doctor(language=options.language)
    if options.hardware:
        told = doctor.hardware()
        code, words = {
            True: (0, ("Dieser PC kann MirrorHand benutzen.", "This PC can use MirrorHand.")),
            False: (1, ("Dieser PC kann MirrorHand so nicht benutzen.", "This PC cannot use MirrorHand as it is.")),
            None: (3, ("Das steht noch nicht fest. Prüfe nochmals, sobald Bluetooth eingeschaltet ist.", "Not known yet. Check again once Bluetooth is on.")),
        }[told["able"]]
    else:
        told = doctor.fix_all() if options.fix else doctor.report()
        code = int(any(c["ok"] is False for c in told["checks"]))
        words = ("Oben steht, was zu tun ist.", "What to do is above.") if code else ("Alles in Ordnung.", "Everything is fine.")
    if options.json:
        print(json.dumps(told, ensure_ascii=False, indent=1))
    else:
        _print(told["checks"])
        print(told.get("failed") or words[doctor.language != "de"])
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    code = main()
    sys.stdout.flush()
    _k.TerminateProcess(-1, code)  # this program itself: a normal end waits for every reading that still hangs, and we saw 45 s
