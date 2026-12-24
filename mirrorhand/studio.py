# SPDX-License-Identifier: FSL-1.1-MIT
"""The studio in the browser: its files, who may come in, and the window that shows it. Its pages are in the folder studio.

A browser cannot keep the token of the API to itself. Other pages, other accounts and containers reach 127.0.0.1 as well, and a
cookie goes to every port of this PC. So a visitor gets two things that only work together: a path that nobody can guess, and a
cookie that the browser sends to this path only. docs/adr/0024-studio.md has the whole story.
"""

import contextlib
import ctypes
import hashlib
import hmac
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from mirrorhand import store

FILES = Path(__file__).with_name("studio")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
KNOWN = {p.relative_to(FILES).as_posix(): p for p in FILES.rglob("*") if p.suffix in TYPES}  # no other name leads to a file
HEADERS = (
    "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'",
    "Cross-Origin-Opener-Policy: same-origin", "Cross-Origin-Resource-Policy: same-origin", "Referrer-Policy: no-referrer", "X-Frame-Options: DENY",
)
VISITS = "studio.json"  # as secret as api.json, and as well protected by the folder
KEY_TIME = 120.0  # s; the browser needs less than 3, but 34 were measured on a PC with all cores busy
PLACES = 16  # visits at the same time; one more ends the oldest
STAY = 30 * 86400  # s without use, then a visit ends
FLAGS = (
    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking",
    "--disable-component-update",
)
SIZE = "--window-size=1160,820"
user32 = ctypes.WinDLL("user32")
user32.FindWindowExW.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.GetWindowThreadProcessId.argtypes = wintypes.HWND, ctypes.c_void_p
user32.GetWindowTextW.argtypes = wintypes.HWND, wintypes.LPWSTR, ctypes.c_int
user32.PostMessageW.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
_known, _one = [], threading.Lock()  # windows of the studio that have been open
log = logging.getLogger(__name__)


class Door:
    """Lets the browser of the person in. A visit survives a restart of MirrorHand: a window that is still open goes on by itself."""

    def __init__(self):
        self._lock, self._keys = threading.Lock(), {}  # key: when it ends
        with contextlib.suppress(TypeError, KeyError, AttributeError):  # a damaged file: nobody is known any more
            self._visits = [{"id": str(v["id"]), "path": str(v["path"]), "cookie": str(v["cookie"]), "used": v["used"] + 0.0} for v in store.load(VISITS, [])]
            return
        self._visits = []

    def key(self):
        """For the address of the window. It opens once."""
        with self._lock:
            now, key = time.monotonic(), secrets.token_urlsafe(32)
            self._keys = {k: end for k, end in self._keys.items() if end > now} | {key: now + KEY_TIME}
            return key

    def enter(self, key: str):
        """A new visit for a key that is still good, otherwise None."""
        with self._lock:
            if self._keys.pop(key, 0.0) <= time.monotonic():
                return None
            visit = {"id": secrets.token_urlsafe(8), "path": f"/studio/{secrets.token_urlsafe(32)}", "cookie": secrets.token_urlsafe(32), "used": 0.0}
            self._visits.append(visit)
            self._use(visit)
            return visit

    def hello(self, id: str, nonce: str, host: str):
        """Proof for the page that this is its MirrorHand and not another program that has taken the port. None for an unknown visit.

        The page asks before it shows its path and its cookie to whoever listens. host belongs to the proof, so that nobody can
        fetch it from the real MirrorHand on another port.
        """
        with self._lock:
            visit = next((v for v in self._current() if v["id"] == id), None)
            if not visit:
                return None
            self._use(visit)
        return hmac.new(visit["path"].encode(), f"{host} {nonce}".encode(), hashlib.sha256).hexdigest()

    def admits(self, path, cookies):
        """Whether the path and one of the cookies belong to the same visit. Other pages of this PC can add cookies of the same name."""
        with self._lock:
            visit = next((v for v in self._current() if hmac.compare_digest(v["path"], path)), None)
        given = re.findall(r"(?:^|; ?)mirrorhand=([^;]*)", cookies)
        return visit is not None and any(hmac.compare_digest(visit["cookie"].encode(), c.encode()) for c in given)

    def _current(self):
        return [v for v in self._visits if time.time() - v["used"] < STAY]

    def _use(self, visit):
        """Saved at most once per hour and visit: every window that comes back to the front says hello."""
        fresh, visit["used"] = time.time() - visit["used"] > 3600, time.time()
        self._visits = sorted(self._current(), key=lambda v: v["used"])[-PLACES:]
        if fresh:
            try:
                store.save(VISITS, self._visits)
            except OSError as e:
                log.warning("%s cannot be written, the studio has to be opened again after a restart: %s", VISITS, type(e).__name__)


def file(name, language):
    """Type and content of a file of the studio, None if there is none. language: the wish of the person, «de», «en» or anything else."""
    if name not in KNOWN:
        return None
    path = KNOWN[name]
    content = path.read_bytes()
    if name == "index.html":  # so that the very first words are in the right language
        content = content.replace(b"{language}", _tag(language).encode())
    return TYPES[path.suffix], content


def _tag(wish):
    """«de-CH»: the words are in German or English, dates and numbers as in the region of Windows."""
    language, name = _windows()
    if wish not in ("de", "en"):
        wish = "de" if language & 0x3FF == 0x07 else "en"  # the lower bits are the language, the others its country
    region = re.search(r"-([A-Z]{2}|\d{3})$", name)
    return wish + (region[0] if region else "")


def _windows():
    """The language of Windows as a number and its region as a name, such as «de-CH». They differ often: few languages exist for every country."""
    name = ctypes.create_unicode_buffer(85)
    ctypes.windll.kernel32.GetUserDefaultLocaleName(name, len(name))
    return ctypes.windll.kernel32.GetUserDefaultUILanguage(), name.value


def edge():
    """The program file of Microsoft Edge, None without it."""
    places = [Path(os.environ[root]) for root in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData") if os.environ.get(root)]
    return next((p for place in places if (p := place / "Microsoft/Edge/Application/msedge.exe").is_file()), None)


def command(program, url):
    """Edge with a profile of its own. There, neither extensions nor other pages see the picture of the iPhone."""
    profile = store.home() / "browser"
    size = [] if profile.exists() else [SIZE]  # later, Edge remembers how large the person wants it
    return [str(program), f"--app={url}", f"--user-data-dir={profile}", *FLAGS, *size]


def show(url):
    """Opens the studio in a window without an address bar, or in the usual browser. A window from before makes room for it."""
    if program := edge():
        profile = str(store.home() / "browser")
        with _one:
            _known[:] = _open_windows(profile)
        user32.AllowSetForegroundWindow(-1)  # if the program that asked lets us come to the front, Edge may do so
        with contextlib.suppress(OSError):
            subprocess.Popen(command(program, url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            threading.Thread(target=_make_room, args=(profile,), daemon=True).start()
            return
    webbrowser.open(url)


def _make_room(profile):
    """Closes the windows from before as soon as the new one shows its page. Edge itself would open one more every time."""
    end = time.monotonic() + KEY_TIME
    while time.monotonic() < end:
        with _one:
            if new := [w for w in _open_windows(profile) if w not in _known]:
                for window in (*_known, *new[1:]):  # several new ones: the person was impatient and has asked twice
                    user32.PostMessageW(window, 0x10, 0, 0)  # WM_CLOSE: a page with something unfinished can still ask
                _known.extend(new)
                return
        time.sleep(0.1)


def _open_windows(profile):
    """The windows of the Edge with our profile that show a page. A hidden window with the name of the profile leads to it, as Edge does it."""
    ours, found = wintypes.DWORD(), []
    user32.GetWindowThreadProcessId(user32.FindWindowExW(wintypes.HWND(-3), None, "Chrome_MessageWindow", profile), ctypes.byref(ours))

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        its, title = wintypes.DWORD(), ctypes.create_unicode_buffer(300)
        user32.GetWindowThreadProcessId(window, ctypes.byref(its))
        if its.value == ours.value and user32.IsWindowVisible(window) and user32.GetWindowTextW(window, title, 300) and "MirrorHand" in title.value:
            found.append(window)
        return True

    if ours.value:
        user32.EnumWindows(look, 0)
    return found
