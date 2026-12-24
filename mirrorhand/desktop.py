# SPDX-License-Identifier: FSL-1.1-MIT
"""The desktop of this PC for extend.py: its screens and windows, and the fingers, the pen and the keys that come from the iPhone.

Each finger on the iPhone becomes a finger on Windows. So scrolling, zooming and holding behave as on a PC with a touch screen.
Windows keeps all of this away from the lock screen and from programs with more rights than MirrorHand.
"""

import contextlib
import ctypes
import ctypes.wintypes as W
import re
import threading
import time
from dataclasses import dataclass

from mirrorhand.model import PhoneError

# Screens that exist in software only, by the name of their driver. They are the ones that make the desktop larger
VIRTUAL = re.compile(r"virtual|\bidd|usb mobile monitor|spacedesk", re.I)
NOT_SHOWN = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}  # desktop, taskbar, parts of apps
OWN = "MirrorHand"  # our window shows the iPhone, which would show our window

TOUCH, PEN = 2, 3
MOST = {TOUCH: 10, PEN: 1}  # at the same time
DOWN, MOVE, UP = 0x10006, 0x20006, 0x40000  # POINTER_FLAG_…; the first two with INRANGE and INCONTACT
NOT_READY = 21  # two frames within 0.1 ms
SILENCE = 0.7  # s without news until a finger is taken back
REST = 0.15  # s without news until this side tells Windows that a finger is still there
GONE = 0.5  # s without news until Windows lifts a finger by itself, and clicks
QUIETLY = 0x4014  # SWP_…: same place in the pile, not the active window, and no waiting for a program that hangs
LATE = 0.25  # s by which putting down or lifting may be delayed. Windows makes a right click of a finger after 0.5 s, and of the pen after 0.3
MODIFIERS = {"shift": 0x10, "ctrl": 0x11, "alt": 0x12}
KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E, **{f"f{n}": 0x6F + n for n in range(1, 13)}, **MODIFIERS,
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}
ALSO_ON_THE_NUMBER_PAD = range(0x21, 0x2F)  # without a mark Windows takes these for the ones there, and Shift with them for Num Lock


class _Device(ctypes.Structure):  # DISPLAY_DEVICEW
    _fields_ = [("size", W.DWORD), ("name", W.WCHAR * 32), ("text", W.WCHAR * 128), ("flags", W.DWORD), ("id", W.WCHAR * 128), ("key", W.WCHAR * 128)]


class _Monitor(ctypes.Structure):  # MONITORINFOEXW
    _fields_ = [("size", W.DWORD), ("area", W.RECT), ("work", W.RECT), ("flags", W.DWORD), ("name", W.WCHAR * 32)]


class _Placement(ctypes.Structure):  # WINDOWPLACEMENT
    _fields_ = [("size", W.UINT), ("flags", W.UINT), ("show", W.UINT), ("smallest", W.POINT), ("largest", W.POINT), ("normal", W.RECT)]


class _Pointer(ctypes.Structure):  # POINTER_INFO
    _fields_ = [("kind", W.DWORD), ("number", W.UINT), ("frame", W.UINT), ("flags", W.DWORD), ("device", W.HANDLE), ("window", W.HWND),
                ("at", W.POINT), ("himetric", W.POINT), ("raw", W.POINT), ("himetric_raw", W.POINT), ("time", W.DWORD), ("history", W.UINT),
                ("data", ctypes.c_int32), ("keys", W.DWORD), ("counter", ctypes.c_uint64), ("button", ctypes.c_int32)]


class _Finger(ctypes.Structure):  # POINTER_TOUCH_INFO
    _fields_ = [("pointer", _Pointer), ("flags", W.DWORD), ("mask", W.DWORD), ("contact", W.RECT), ("raw", W.RECT), ("turn", W.UINT), ("pressure", W.UINT)]


class _Pen(ctypes.Structure):  # POINTER_PEN_INFO
    _fields_ = [("pointer", _Pointer), ("flags", W.DWORD), ("mask", W.DWORD), ("pressure", W.UINT), ("turn", W.UINT), ("tilt", ctypes.c_int32 * 2)]


class _Either(ctypes.Union):
    _fields_ = [("finger", _Finger), ("pen", _Pen), ("pointer", _Pointer)]


class _Contact(ctypes.Structure):  # POINTER_TYPE_INFO
    _fields_ = [("kind", W.DWORD), ("info", _Either)]


class _Key(ctypes.Structure):  # INPUT with a KEYBDINPUT; the padding is as long as the longest variant
    _fields_ = [("kind", ctypes.c_uint64), ("code", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t),
                ("rest", ctypes.c_uint64)]


ONE_WINDOW = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
ONE_MONITOR = ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)


def _library():
    u = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("GetWindow", "GetAncestor", "GetForegroundWindow", "WindowFromPoint"):
        getattr(u, name).restype = W.HWND
    u.SetThreadDpiAwarenessContext.restype = u.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
    u.MonitorFromWindow.restype = W.HMONITOR
    u.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
    u.WindowFromPoint.argtypes = (W.POINT,)
    u.InjectSyntheticPointerInput.argtypes = ctypes.c_void_p, ctypes.POINTER(_Contact), W.UINT
    u.DestroySyntheticPointerDevice.argtypes = (ctypes.c_void_p,)
    u.SetWindowPos.argtypes = W.HWND, W.HWND, *(ctypes.c_int,) * 4, W.UINT
    u.MonitorFromWindow.argtypes = W.HWND, W.DWORD
    u.GetMonitorInfoW.argtypes = W.HMONITOR, ctypes.c_void_p
    return u


user32, dwm, kernel32 = _library(), ctypes.WinDLL("dwmapi"), ctypes.WinDLL("kernel32")


@dataclass(frozen=True)
class Source:
    """What the iPhone can show."""

    kind: str  # "screen", "extra" for a screen that exists in software only, or "window"
    number: int  # of the screen in the list Windows has, or the handle of the window
    name: str  # as Edge calls it: the title of the window, «Entire screen», or «Screen 2»
    width: int  # in pixels
    height: int

    @property
    def id(self):
        return f"{self.kind}:{self.number}"


@contextlib.contextmanager
def _pixels():
    """Windows gives rounded coordinates to programs that know nothing of scaling. This thread gets the real ones."""
    before = user32.SetThreadDpiAwarenessContext(-4)
    try:
        yield
    finally:
        user32.SetThreadDpiAwarenessContext(before)


def _box(rect):
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def _screens():
    monitors, found = {}, []

    @ONE_MONITOR
    def one(handle, *_):
        info = _Monitor(size=ctypes.sizeof(_Monitor))
        user32.GetMonitorInfoW(handle, ctypes.byref(info))
        monitors[info.name] = info
        return True

    user32.EnumDisplayMonitors(None, None, one, 0)
    device = _Device(size=ctypes.sizeof(_Device))
    number = 0
    while user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
        if info := monitors.get(device.name):
            found.append((number, device.text, _box(info.area)))
        number += 1
    for place, (number, driver, box) in enumerate(found, 1):
        name = f"Screen {place}" if len(found) > 1 else "Entire screen"
        yield Source("extra" if VIRTUAL.search(driver) else "screen", number, name, *box[2:]), box


def _visible():
    """Handles of the windows that are there for the person, from front to back. One of them may be minimised or have no picture of its own."""
    handles = []
    user32.EnumWindows(ONE_WINDOW(lambda handle, _: handles.append(handle) or True), 0)
    for handle in handles:
        hidden = W.DWORD()
        dwm.DwmGetWindowAttribute(W.HWND(handle), 14, ctypes.byref(hidden), 4)  # DWMWA_CLOAKED: on another virtual desktop, or an app that sleeps
        if user32.IsWindowVisible(W.HWND(handle)) and not hidden.value:
            yield handle


def _windows():
    """From front to back, without what has no picture of its own."""
    for handle in _visible():
        title, kind = _text(user32.GetWindowTextW, handle), _text(user32.GetClassNameW, handle)
        small = user32.GetWindowLongW(W.HWND(handle), -20) & 0x80  # WS_EX_TOOLWINDOW
        if (title and title != OWN and kind not in NOT_SHOWN and not small
                and not user32.GetWindow(W.HWND(handle), 4)):  # GW_OWNER: a dialog belongs to its window
            yield Source("window", handle, title, *_frame(handle)[2:])


def shows(pids):
    """Whether one of these programs has an open window. An app from the Store lies in the frame of another program, and so do the settings of Windows."""
    for handle in _visible():
        if not user32.IsIconic(W.HWND(handle)):
            parts, pid = [handle], W.DWORD()
            user32.EnumChildWindows(W.HWND(handle), ONE_WINDOW(lambda part, _, parts=parts: parts.append(part) or True), 0)
            for part in parts:
                user32.GetWindowThreadProcessId(W.HWND(part), ctypes.byref(pid))
                if pid.value in pids:
                    return True
    return False


def _text(function, handle):
    text = ctypes.create_unicode_buffer(256)
    function(W.HWND(handle), text, 256)
    return text.value


def _frame(handle):
    """The visible edge of a window. The one that Windows calls its rectangle includes a border that nobody sees."""
    rect = W.RECT()
    if dwm.DwmGetWindowAttribute(W.HWND(handle), 9, ctypes.byref(rect), ctypes.sizeof(rect)):  # DWMWA_EXTENDED_FRAME_BOUNDS
        user32.GetWindowRect(W.HWND(handle), ctypes.byref(rect))
    return _box(rect)


def sources():
    """Everything that can be shown: screens, then windows from front to back."""
    with _pixels():
        return [*(source for source, _ in _screens()), *_windows()]


def find(name):
    """«desktop» for the first screen, «extra» for the first that exists in software only, or the id of a source."""
    for source in sources():
        if name in (source.id, source.kind) or (name == "desktop" and source.kind == "screen"):
            return source
    raise PhoneError("SOURCE_GONE", f"{name}: this screen or window is not there")


def area(source):
    """Left, top, width and height in pixels, now."""
    with _pixels():
        if source.kind != "window":
            for screen, box in _screens():
                if screen.number == source.number:
                    return box
        elif user32.IsWindow(W.HWND(source.number)):
            return _frame(source.number)
    raise PhoneError("SOURCE_GONE", "the screen was unplugged or the window was closed")


def _belongs(handle, source):
    """Whether it is the window of this source, or one of its menus and dialogs."""
    return source.kind != "window" or (user32.GetAncestor(W.HWND(handle), 3) or 0) == source.number  # GA_ROOTOWNER


def _reaches(source, x, y):
    """Whether a touch would land in this source. A covered window comes to the front first."""
    if not _belongs(user32.WindowFromPoint(W.POINT(x, y)), source):
        to_front(source)
    return _belongs(user32.WindowFromPoint(W.POINT(x, y)), source)


def to_front(source):
    """A window above the others, without making it the active one. A program that hangs would hold us up."""
    if source.kind == "window" and not user32.IsHungAppWindow(W.HWND(source.number)):
        if user32.IsIconic(W.HWND(source.number)):  # minimised: Edge would not find it
            user32.ShowWindow(W.HWND(source.number), 4)  # SW_SHOWNOACTIVATE
        for place in -1, -2:  # above all others, and then an ordinary window again. That works without the right to change the active window
            user32.SetWindowPos(source.number, place, 0, 0, 0, 0, 0x13)  # without moving, resizing or activating it


_devices = {}


def inject(kind, contacts):
    """Hands fingers or the pen to Windows: (number, flags, x, y) and for the pen (pressure, tilt x, tilt y).
    False if Windows refuses, for example on the lock screen."""
    if kind not in _devices:
        _devices[kind] = user32.CreateSyntheticPointerDevice(kind, MOST[kind], 1)
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)  # of all monitors together. Here Windows counts from there
    frame = (_Contact * len(contacts))()
    for one, (number, flags, x, y, *pen) in zip(frame, contacts, strict=True):
        one.kind = kind
        one.info.pointer.kind, one.info.pointer.number, one.info.pointer.flags, one.info.pointer.at = kind, number, flags, W.POINT(x - left, y - top)
        if pen:
            one.info.pen.mask, one.info.pen.pressure, one.info.pen.tilt[:] = 1 | 4 | 8, pen[0], pen[1:]  # PEN_MASK_PRESSURE, TILT_X, TILT_Y
    for _ in range(5):
        if user32.InjectSyntheticPointerInput(_devices[kind], frame, len(frame)):
            return True
        if ctypes.get_last_error() != NOT_READY:
            break
        time.sleep(0.0003)
    return False


def press(strokes):
    """Hands keys to Windows: (code, scan, flags) with KEYEVENTF_…"""
    keys = (_Key * len(strokes))(*(_Key(kind=1, code=code, scan=scan, flags=flags) for code, scan, flags in strokes))
    user32.SendInput(len(keys), keys, ctypes.sizeof(_Key))


def take_back(kind):
    """Ends the device. The next finger gets a new one. Nothing else takes a finger back without a click: Windows clicks wherever one is
    lifted, also if it is marked as cancelled."""
    if device := _devices.pop(kind, None):
        user32.DestroySyntheticPointerDevice(device)


class _Contacts:
    """The fingers, or the pen, in one source.

    A click that nobody has made must never happen. So whatever is in doubt is taken back, and counts again only once it was lifted:
    a finger that was cancelled, that is late, that has been silent for too long, or that Windows refuses or has lifted by itself.
    """

    def __init__(self, kind, source):
        self._kind, self._source = kind, source
        self._down, self._refused = {}, set()  # down, by the finger on the iPhone: (number for Windows, x, y, …)
        self._heard = self._told = 0.0  # when the iPhone had news, and when Windows did

    def _pixel(self, spot):
        x, y, *more = map(float, spot)
        left, top, width, height = area(self._source)
        if more:  # the pen: pressure and tilt
            more = round(min(max(more[0], 0.0), 1.0) * 1024), *(min(max(int(angle), -90), 90) for angle in more[1:])
        return left + min(int(min(max(x, 0.0), 1.0) * width), width - 1), top + min(int(min(max(y, 0.0), 1.0) * height), height - 1), *more

    @_pixels()
    def now(self, spots, late):
        self._refused &= spots.keys()
        if self._gone() or late > (LATE if self._down.keys() ^ spots.keys() - self._refused else SILENCE):
            return self.release(spots)
        self._heard = time.monotonic()
        # Windows wants a finger to leave where it was last
        frame = [(n, UP, x, y, *(0 for _ in more)) for finger, (n, x, y, *more) in self._down.items() if finger not in spots]
        free, down = sorted({*range(MOST[self._kind])} - {n for n, *_ in self._down.values()}), {}
        for finger, spot in spots.items():
            if finger in self._refused:
                continue
            x, y, *more = self._pixel(spot)
            known = self._down.get(finger)
            if not known and not (free and _reaches(self._source, x, y)):
                return self.release(spots)  # with one finger less it would be another gesture
            down[finger] = known[0] if known else free.pop(0), x, y, *more
            frame.append((down[finger][0], MOVE if known else DOWN, x, y, *more))
        self._down = down
        if frame and not self._tell(frame):
            self.release(spots)

    @_pixels()
    def hold(self):
        now = time.monotonic()
        if self._down and (now - self._heard > SILENCE or self._gone() or (
                now - self._told > REST and not self._tell([(n, MOVE, *spot) for n, *spot in self._down.values()]))):
            self.release()

    def _tell(self, frame):
        self._told = time.monotonic()
        return inject(self._kind, frame)

    def _gone(self):
        """On a PC that is too busy for this program. The next frame would put the finger down again."""
        return self._down and time.monotonic() - self._told > GONE

    def release(self, spots=()):
        """spots: what is still on the glass, if that is known."""
        self._refused |= {*self._down, *spots}
        self._down = {}
        take_back(self._kind)


class Hands:
    """What the person does on the iPhone, done here, within one source."""

    def __init__(self, source):
        self._source, self._contacts = source, {kind: _Contacts(kind, source) for kind in MOST}

    def touch(self, kind, spots, late=0.0):
        """kind: TOUCH or PEN. spots: everything that is on the glass now, {finger: (x, y)} with values from 0 to 1, for the pen
        (x, y, pressure, tilt x, tilt y) with the tilt in degrees. What is missing has been lifted, so a lost message does no harm.
        late: s this news took longer than usual. Infinite if the person did not lift the fingers, but iOS has taken them away."""
        self._contacts[kind].now(spots, late)

    def hold(self):
        """To be called every 0.1 s: without news Windows lifts a finger by itself, and clicks."""
        for contacts in self._contacts.values():
            contacts.hold()

    def release(self):
        """Takes everything back, without a click."""
        for contacts in self._contacts.values():
            contacts.release()

    def _listens(self):
        """Keys go to the active window. If the person at the PC is typing somewhere else, they are not for that."""
        return _belongs(user32.GetForegroundWindow(), self._source)

    def write(self, text):
        if self._listens():
            units = [int.from_bytes(pair) for pair in _pairs(text.encode("utf-16-be", "surrogatepass"))]
            press([(0, unit, 4 | up) for unit in units for up in (0, 2)])  # KEYEVENTF_UNICODE, KEYEVENTF_KEYUP

    def key(self, name, modifiers=()):
        """One key from KEYS, with modifiers held down."""
        codes = [*(MODIFIERS[m] for m in modifiers), KEYS[name]]
        if self._listens():
            marked = [(code, int(code in ALSO_ON_THE_NUMBER_PAD)) for code in codes]  # KEYEVENTF_EXTENDEDKEY
            press([*((code, 0, mark) for code, mark in marked), *((code, 0, 2 | mark) for code, mark in reversed(marked))])


def _pairs(data):
    return [data[i:i + 2] for i in range(0, len(data), 2)]


def placement(source):
    """Where a window is now, for restore(). None for a screen."""
    if source.kind != "window":
        return None
    before, rect = _Placement(size=ctypes.sizeof(_Placement)), W.RECT()
    with _pixels():
        user32.GetWindowPlacement(W.HWND(source.number), ctypes.byref(before))
        user32.GetWindowRect(W.HWND(source.number), ctypes.byref(rect))
    return before, _box(rect)


def fit(source, width, height):
    """Gives a window the shape of the iPhone. width and height: of its screen, in its own points, so that text is as large there as here.
    Not if the person could not resize it either, or if the program hangs: that would hold us up."""
    window = W.HWND(source.number)
    if user32.IsHungAppWindow(window) or not user32.GetWindowLongW(window, -16) & 0x40000:  # WS_SIZEBOX
        return
    with _pixels():
        user32.ShowWindow(window, 4)  # SW_SHOWNOACTIVATE: neither maximised nor minimised any more
        monitor, rect = _Monitor(size=ctypes.sizeof(_Monitor)), W.RECT()
        user32.GetMonitorInfoW(user32.MonitorFromWindow(window, 2), ctypes.byref(monitor))
        user32.GetWindowRect(window, ctypes.byref(rect))
        (left, top, most_wide, most_high), (x, y, outer_wide, outer_high), (_, _, wide, high) = _box(monitor.work), _box(rect), _frame(source.number)
        scale = user32.GetDpiForWindow(window) / 96
        scale = min(scale, most_wide / width, most_high / height)
        width, height = round(width * scale), round(height * scale)
        x, y = min(max(x, left), left + most_wide - width), min(max(y, top), top + most_high - height)
        user32.SetWindowPos(window, None, x, y, width + outer_wide - wide, height + outer_high - high, QUIETLY)


def restore(source, before):
    """The window as it was when placement() has looked."""
    place, box = before
    place.flags = 4  # WPF_ASYNCWINDOWPLACEMENT: a program that hangs does not hold us up
    with _pixels():
        user32.SetWindowPlacement(W.HWND(source.number), ctypes.byref(place))
        if place.show == 1:  # neither maximised nor minimised. If it was snapped to one side of the screen, Windows only knows its place from before that
            user32.SetWindowPos(source.number, None, *box, QUIETLY)


class Key:
    """Ctrl+Alt+Esc, wherever the person at the PC is. Calls the function once per press, from a thread of its own."""

    NAME = "Ctrl+Alt+Esc"

    def __init__(self, pressed):
        self.works, self._pressed, ready = False, pressed, threading.Event()
        self._thread = threading.Thread(target=self._listen, args=(ready,), daemon=True, name="stop key")
        self._thread.start()
        ready.wait()

    def _listen(self, ready):
        message = W.MSG()
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # only now this thread can receive messages
        self._id = kernel32.GetCurrentThreadId()
        self.works = bool(user32.RegisterHotKey(None, 1, 0x4003, 0x1B))  # False if another program has taken it
        ready.set()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:  # WM_HOTKEY
                self._pressed()
        user32.UnregisterHotKey(None, 1)

    def close(self):
        user32.PostThreadMessageW(self._id, 0x0012, 0, 0)  # WM_QUIT
        if threading.current_thread() is not self._thread:
            self._thread.join(2)
