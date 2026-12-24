# SPDX-License-Identifier: FSL-1.1-MIT
"""Screens, windows, fingers and keys on this PC. The windows are real, but on a desktop that no monitor shows.
Nothing here ever touches or types: the functions of Windows that would do so are replaced for the whole module, see setUpModule."""

import ctypes
import ctypes.wintypes as W
import math
import os
import secrets
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand import desktop
from mirrorhand.desktop import DOWN, MOVE, PEN, TOUCH, UP, Hands, Source
from mirrorhand.model import PhoneError

SCREEN = Source("screen", 0, "Entire screen", 1000, 500)
BOX = 100, 50, 1000, 500  # where it is, for all tests with fingers


class Windows:
    """Stands in for the parts of Windows that would move something: keeps what it was told."""

    def __init__(self):
        self.frames, self.strokes, self.errors, self.devices = [], [], [], []

    def device(self, kind, most, _):
        self.devices.append((kind, most))
        return 1000 + kind

    def end(self, device):
        """What was down is gone now, without a click."""
        self.frames.append((device - 1000, "taken back"))

    def inject(self, device, contacts, count):
        if self.errors and (error := self.errors.pop(0)):
            ctypes.set_last_error(error)
            return 0
        assert device == 1000 + contacts[0].kind
        frame = []
        for one in contacts[:count]:
            p = one.info.pointer
            more = (one.info.pen.pressure, *one.info.pen.tilt) if one.kind == PEN and one.info.pen.mask == 13 else ()
            frame.append((p.number, p.flags, p.at.x, p.at.y, *more))
        self.frames.append((contacts[0].kind, frame))
        return 1

    def keys(self, count, keys, size):
        assert size == 40
        self.strokes += [(k.code or chr(k.scan), ("up" if k.flags & 2 else "down") + "*" * (k.flags & 1)) for k in keys[:count]]
        return count

    def last(self):
        return self.frames[-1][1]

    def flags(self):
        """Only what happened, in short."""
        names = {DOWN: "down", MOVE: "move", UP: "up"}
        return [frame if isinstance(frame, str) else " ".join(names[flags] for _, flags, *_ in frame) for _, frame in self.frames]


def setUpModule():
    global windows
    for name, fake in (("CreateSyntheticPointerDevice", "device"), ("InjectSyntheticPointerInput", "inject"), ("DestroySyntheticPointerDevice", "end"),
                       ("SendInput", "keys")):
        patch = mock.patch.object(desktop.user32, name, lambda *a, fake=fake: getattr(windows, fake)(*a))
        patch.start()
        unittest.addModuleCleanup(patch.stop)


class Case(unittest.TestCase):
    def setUp(self):
        global windows
        windows = Windows()
        desktop._devices.clear()


class OnTheScreen(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(desktop, "area", return_value=BOX)
        self.area = patch.start()
        self.addCleanup(patch.stop)
        self.hands = Hands(SCREEN)


class Fingers(OnTheScreen):
    def test_every_finger_is_one_on_windows(self):
        self.hands.touch(TOUCH, {901: (0.5, 0.5)})
        self.hands.touch(TOUCH, {901: (0.6, 0.5), 77: (0.0, 1.0)})
        self.hands.touch(TOUCH, {77: (0.1, 0.9)})
        self.hands.touch(TOUCH, {77: (0.1, 0.9), 5: (1, 1)})
        self.hands.touch(TOUCH, {})
        self.assertEqual(windows.frames, [
            (TOUCH, [(0, DOWN, 600, 300)]),
            (TOUCH, [(0, MOVE, 700, 300), (1, DOWN, 100, 549)]),
            (TOUCH, [(0, UP, 700, 300), (1, MOVE, 200, 500)]),  # Windows wants it to leave where it was
            (TOUCH, [(1, MOVE, 200, 500), (0, DOWN, 1099, 549)]),  # the number is free again
            (TOUCH, [(1, UP, 200, 500), (0, UP, 1099, 549)]),
        ])
        self.assertEqual(windows.devices, [(TOUCH, 10)])

    def test_monitors_to_the_left_and_above(self):
        with mock.patch.object(desktop.user32, "GetSystemMetrics", {76: -1920, 77: -200}.get):  # Windows counts from the corner of all of them
            self.hands.touch(TOUCH, {1: (0, 0)})
        self.assertEqual(windows.last(), [(0, DOWN, 2020, 250)])

    def test_nothing_to_do(self):
        self.hands.touch(TOUCH, {})
        self.hands.touch(PEN, {}, math.inf)
        self.hands.hold()
        self.hands.release()
        self.assertEqual(windows.frames, [])

    def test_a_place_outside_is_the_edge(self):
        self.hands.touch(TOUCH, {1: (-3, math.inf)})
        self.assertEqual(windows.last(), [(0, DOWN, 100, 549)])
        with self.assertRaises(ValueError):
            self.hands.touch(TOUCH, {1: (math.nan, 0)})

    def test_more_fingers_than_windows_takes(self):
        self.hands.touch(TOUCH, {n: (n / 20, 0) for n in range(10)})
        self.assertEqual(sorted(n for n, *_ in windows.last()), [*range(10)])
        self.hands.touch(TOUCH, {n: (n / 20, 0) for n in range(11)})
        self.hands.touch(TOUCH, {n: (n / 20, 0) for n in range(5)})
        self.assertEqual(windows.last(), "taken back")
        self.hands.touch(TOUCH, {11: (0, 0)})
        self.assertEqual(windows.last(), [(0, DOWN, 100, 50)])

    def test_two_frames_in_one_moment(self):
        windows.errors = [desktop.NOT_READY, desktop.NOT_READY]
        self.hands.touch(TOUCH, {1: (0, 0)})
        self.assertEqual(windows.flags(), ["down"])
        windows.errors = [desktop.NOT_READY] * 5
        self.hands.touch(TOUCH, {1: (0.1, 0)})
        self.assertEqual(windows.flags(), ["down", "taken back"])

    def test_pencil(self):
        self.hands.touch(PEN, {})
        self.hands.touch(PEN, {8: (0.5, 0.5, 0.25, 30, -100)})
        self.hands.touch(PEN, {8: (0.6, 0.5, 7, 0, 0)})
        self.hands.touch(PEN, {})
        self.assertEqual(windows.frames, [
            (PEN, [(0, DOWN, 600, 300, 256, 30, -90)]), (PEN, [(0, MOVE, 700, 300, 1024, 0, 0)]), (PEN, [(0, UP, 700, 300, 0, 0, 0)]),
        ])
        self.assertEqual(windows.devices, [(PEN, 1)])


class NoClickThatNobodyMade(OnTheScreen):
    """Windows clicks wherever a finger is lifted. It lifts one by itself after 0.5 s without news. Measured with real touches on 2026-12-23."""

    def setUp(self):
        super().setUp()
        self.now = 100.0
        clock = mock.patch.object(desktop.time, "monotonic", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def each(self):
        for kind, spot in (TOUCH, (0.5, 0.5)), (PEN, (0.5, 0.5, 0.5, 0, 0)):
            windows.frames.clear()
            desktop._devices.clear()
            yield kind, spot

    def test_cancelled(self):
        for kind, spot in self.each():
            self.hands.touch(kind, {1: spot})
            self.hands.touch(kind, {}, math.inf)
            self.hands.touch(kind, {})
            self.assertEqual(windows.flags(), ["down", "taken back"])

    def test_one_of_two_is_cancelled(self):
        self.hands.touch(TOUCH, {1: (0, 0), 2: (1, 1)})
        self.hands.touch(TOUCH, {2: (1, 1)}, math.inf)
        self.hands.touch(TOUCH, {2: (0.9, 1)})
        self.hands.touch(TOUCH, {})
        self.assertEqual(windows.flags(), ["down down", "taken back"])

    def test_after_release_it_has_to_be_lifted_first(self):
        for kind, spot in self.each():
            self.hands.touch(kind, {1: spot})
            self.hands.release()
            self.hands.touch(kind, {1: spot})
            self.now += 0.2
            self.hands.hold()
            self.hands.touch(kind, {})
            self.assertEqual(windows.flags(), ["down", "taken back"])
            self.hands.touch(kind, {1: spot})
            self.hands.touch(kind, {})
            self.assertEqual(windows.flags()[2:], ["down", "up"])

    def test_a_finger_that_rests_stays_and_one_without_news_goes(self):
        for kind, spot in self.each():
            self.hands.touch(kind, {1: spot})
            self.now += 0.1
            self.hands.hold()  # a frame between two of the page would take the swing from a finger that is thrown
            self.assertEqual(windows.flags(), ["down"])
            for _ in range(5):
                self.now += 0.1
                self.hands.hold()
            self.assertEqual(windows.flags(), ["down"] + ["move"] * 3)
            self.now += 0.11
            self.hands.hold()
            self.hands.hold()
            self.hands.touch(kind, {1: spot})  # the Wi-Fi is back, and the finger is still there
            self.hands.touch(kind, {})
            self.assertEqual(windows.flags()[4:], ["taken back"])

    def test_this_program_got_no_time(self):
        for kind, spot in self.each():
            for wake in lambda kind=kind, spot=spot: self.hands.touch(kind, {1: spot}), self.hands.hold:
                self.hands.touch(kind, {1: spot})
                self.now += 0.6
                wake()  # by now Windows has lifted the finger, and this would put it down again
                self.hands.touch(kind, {1: spot})
                self.hands.touch(kind, {})
            self.assertEqual(windows.flags(), ["down", "taken back"] * 2)

    def test_what_arrives_late(self):
        """Lifted late, a click becomes a right click. Put down late, it may hit what the person has not seen yet. In between it does no harm."""
        for kind, spot in self.each():
            self.hands.touch(kind, {1: spot})
            self.hands.touch(kind, {1: spot}, 0.6)
            self.hands.touch(kind, {}, 0.2)
            self.assertEqual(windows.flags(), ["down", "move", "up"])
            for late in (0.0, 0.8, 0.0), (0.0, 0.0, 0.3), (0.3, 0.0, 0.0):
                windows.frames.clear()
                for spots, by in zip(({2: spot}, {2: spot}, {}), late, strict=True):
                    self.hands.touch(kind, spots, by)
                self.assertNotIn("up", windows.flags(), late)

    def test_windows_refuses(self):
        self.hands.touch(TOUCH, {1: (0, 0)})
        windows.errors = [5]  # the lock screen
        self.hands.touch(TOUCH, {1: (0.1, 0), 2: (0.2, 0)})
        self.hands.touch(TOUCH, {1: (0.3, 0), 2: (0.3, 0)})
        self.assertEqual(windows.flags(), ["down", "taken back"])
        self.hands.touch(TOUCH, {2: (0.3, 0), 3: (0.5, 0)})
        self.assertEqual(windows.last(), [(0, DOWN, 600, 50)])
        windows.errors = [5]
        self.now += 0.2
        self.hands.hold()
        self.hands.touch(TOUCH, {3: (0.5, 0)})
        self.assertEqual(windows.flags()[2:], ["down", "taken back"])


class Keys(Case):
    def test_text(self):
        Hands(SCREEN).write("ä😀")
        self.assertEqual(windows.strokes, [(c, way) for c in ("ä", "\ud83d", "\ude00") for way in ("down", "up")])

    def test_key_with_modifiers(self):
        Hands(SCREEN).key("z", ["ctrl", "shift"])
        self.assertEqual(windows.strokes, [(0x11, "down"), (0x10, "down"), (0x5A, "down"), (0x5A, "up"), (0x10, "up"), (0x11, "up")])
        windows.strokes = []
        Hands(SCREEN).key("left", ["shift"])  # marked, or Windows would take it for the 4 of the number pad and let go of Shift
        self.assertEqual(windows.strokes, [(0x10, "down"), (0x25, "down*"), (0x25, "up*"), (0x10, "up")])
        for wrong in (("eject",), ("a", ["hyper"])):
            with self.subTest(wrong=wrong), self.assertRaises(KeyError):
                Hands(SCREEN).key(*wrong)

    def test_not_for_another_window(self):
        hands = Hands(Source("window", 4711, "Mine", 10, 10))
        with mock.patch.object(desktop.user32, "GetForegroundWindow", return_value=None):
            hands.write("secret")
            hands.key("enter")
        self.assertEqual(windows.strokes, [])


class Elsewhere(Case):
    """Real windows on a desktop of their own. Everything runs in one thread that belongs to that desktop."""

    PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

    class Kind(ctypes.Structure):  # WNDCLASSW
        pass

    Kind._fields_ = [("style", W.UINT), ("proc", PROC), ("extra", ctypes.c_int * 2), ("instance", W.HINSTANCE), ("handles", W.HANDLE * 3),
                     ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]

    def run(self, result=None):
        """The whole test in that thread. What goes wrong there is raised here."""
        test, failed = getattr(self, self._testMethodName), []
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.CreateDesktopW.restype = W.HANDLE
        desk = W.HANDLE(u.CreateDesktopW(f"mirrorhand-test-{secrets.token_hex(4)}", None, None, 0, 0x10000000, None))

        def there():
            try:
                assert u.SetThreadDesktop(desk), ctypes.get_last_error()
                test()
            except BaseException as e:
                failed.append(e)

        def outer():
            thread = threading.Thread(target=there)
            thread.start()
            thread.join(60)
            u.CloseDesktop(desk)
            if failed:
                raise failed[0]

        with mock.patch.object(self, self._testMethodName, outer):
            return super().run(result)

    def window(self, title, x=100, y=100, wide=600, high=400, style=0x10CF0000, more=0, owner=None):
        """A window with a title bar, visible if the style says so."""
        u = ctypes.WinDLL("user32")
        u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = (W.HWND, W.UINT, W.WPARAM, W.LPARAM), ctypes.c_ssize_t
        u.CreateWindowExW.restype = W.HWND
        u.CreateWindowExW.argtypes = W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, *[ctypes.c_int] * 4, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID
        kind = self.Kind(proc=self.PROC(u.DefWindowProcW), name=f"mirrorhand-test-{secrets.token_hex(4)}")
        self.kinds = [*getattr(self, "kinds", []), kind]  # Windows calls it as long as the window lives
        u.RegisterClassW(ctypes.byref(kind))
        with desktop._pixels():
            handle = u.CreateWindowExW(more, kind.name, title, style, x, y, wide, high, owner, None, None, None)
        self.assertTrue(handle)
        return handle

    def source(self, handle):
        return Source("window", handle, "", 0, 0)

    def pixel(self, handle, x, y):
        left, top, wide, high = desktop.area(self.source(handle))
        return left + int(x * wide), top + int(y * high)

    def test_which_windows_can_be_shown(self):
        first = self.window("Letter")
        self.window("Not visible", style=0x00CF0000)
        self.window("")
        self.window("Tool", more=0x80)
        self.window(desktop.OWN)
        self.window("Dialog", owner=first)
        second = self.window("Übersicht")
        found = [s for s in desktop.sources() if s.kind == "window"]
        self.assertEqual([(s.number, s.name) for s in found], [(second, "Übersicht"), (first, "Letter")])  # the one in front comes first
        self.assertEqual(desktop.find(f"window:{first}").name, "Letter")
        self.assertEqual(desktop.find("desktop").kind, "screen")
        with self.assertRaisesRegex(PhoneError, "SOURCE_GONE"):
            desktop.find("window:1")

    def test_whether_somebody_sees_a_program(self):
        mine, u = {os.getpid()}, ctypes.WinDLL("user32")
        self.window("Not visible", style=0x00CF0000)
        self.assertFalse(desktop.shows(mine))
        handle = self.window("Letter")
        self.assertEqual((desktop.shows(mine), desktop.shows({4}), desktop.shows(set())), (True, False, False))
        u.ShowWindow(W.HWND(handle), 7)  # SW_SHOWMINNOACTIVE
        self.assertFalse(desktop.shows(mine))
        u.ShowWindow(W.HWND(handle), 4)  # SW_SHOWNOACTIVATE
        with mock.patch.object(desktop, "dwm") as dwm:  # what sleeps in the background has a window all the same
            dwm.DwmGetWindowAttribute.side_effect = lambda window, what, place, size: ctypes.memset(place, 2, 1) and 0
            self.assertFalse(desktop.shows(mine))
        self.assertTrue(desktop.shows(mine))

    def test_an_app_in_the_frame_of_another_program(self):
        """So it is with the settings of Windows and with every app from the Store."""
        name, size, u = ctypes.create_unicode_buffer(99), W.DWORD(), ctypes.WinDLL("user32")
        u.GetThreadDesktop.restype = W.HANDLE
        u.GetUserObjectInformationW(W.HANDLE(u.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())), 2, name, 198, ctypes.byref(size))
        app = """
import ctypes, sys
from ctypes import wintypes as W
u = ctypes.WinDLL("user32")
u.OpenDesktopW.restype = u.CreateWindowExW.restype = W.HANDLE
u.CreateWindowExW.argtypes = W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, *[ctypes.c_int] * 4, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID
u.SetThreadDesktop(W.HANDLE(u.OpenDesktopW(sys.argv[1], 0, False, 0x10000000)))
print(u.CreateWindowExW(4, "Static", "", 0x50000000, 0, 0, 50, 50, int(sys.argv[2]), None, None, None), flush=True)
sys.stdin.read()
"""
        frame = self.window("Frame")
        python = getattr(sys, "_base_executable", sys.executable)  # a virtual environment would start the real one as its child
        with subprocess.Popen([python, "-c", app, name.value, str(frame)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            self.assertRegex(process.stdout.readline(), rb"^\d+")
            self.assertTrue(desktop.shows({process.pid}))
            process.stdin.close()
        self.assertFalse(desktop.shows({process.pid}))

    def test_where_a_window_is(self):
        handle = self.window("Letter", 200, 150, 700, 500)
        left, top, wide, high = desktop.area(self.source(handle))
        border = left - 200  # nobody sees it. It is wider on a screen with more pixels, and there is none above
        self.assertTrue(0 < border < 30, border)
        self.assertEqual((top, wide, high), (150, 700 - 2 * border, 500 - border))
        ctypes.WinDLL("user32").DestroyWindow(W.HWND(handle))
        with self.assertRaisesRegex(PhoneError, "SOURCE_GONE"):
            desktop.area(self.source(handle))

    def test_a_covered_window_comes_to_the_front(self):
        mine = self.window("Mine")
        self.window("Above", 100, 100)
        hands = Hands(self.source(mine))
        hands.touch(TOUCH, {1: (0.5, 0.5)})
        self.assertEqual(windows.last(), [(0, DOWN, *self.pixel(mine, 0.5, 0.5))])
        self.assertEqual(ctypes.WinDLL("user32").GetWindowLongW(W.HWND(mine), -20) & 8, 0)  # not above all others for good

    def test_another_window_is_never_touched(self):
        mine = self.window("Mine")
        self.window("Always on top", 100, 100, 300, 400, more=8)
        hands = Hands(self.source(mine))
        hands.touch(PEN, {3: (0.1, 0.5, 1, 0, 0)})
        hands.touch(TOUCH, {1: (0.1, 0.5), 2: (0.9, 0.5)})
        hands.touch(TOUCH, {1: (0.9, 0.5)})  # it slides over: still nothing
        self.assertEqual(windows.frames, [])
        hands.touch(TOUCH, {2: (0.9, 0.5)})
        self.assertEqual(windows.last(), [(0, DOWN, *self.pixel(mine, 0.9, 0.5))])
        hands.touch(TOUCH, {1: (0.1, 0.5), 2: (0.9, 0.5)})  # two fingers zoom. One alone would move something
        hands.touch(TOUCH, {2: (0.8, 0.5)})
        self.assertEqual(windows.last(), "taken back")

    def test_menus_and_dialogs_belong_to_the_window(self):
        mine = self.window("Mine")
        self.window("Menu", 300, 200, 200, 200, style=0x90000000, owner=mine)
        Hands(self.source(mine)).touch(TOUCH, {1: (0.5, 0.5)})
        self.assertEqual(windows.last(), [(0, DOWN, *self.pixel(mine, 0.5, 0.5))])

    def test_the_shape_of_the_iphone_and_back(self):
        handle = self.window("Mine", 40, 60, 900, 700)
        first, before = desktop.area(self.source(handle)), desktop.placement(self.source(handle))
        u, scale = ctypes.WinDLL("user32"), ctypes.WinDLL("user32").GetDpiForWindow(W.HWND(handle)) / 96
        desktop.fit(self.source(handle), 800, 380)
        left, top, wide, high = desktop.area(self.source(handle))
        self.assertAlmostEqual(wide / high, 800 / 380, delta=0.02)
        self.assertLessEqual(wide, round(800 * scale))
        self.assertGreaterEqual(left, 0)
        self.assertGreaterEqual(top, 0)
        desktop.fit(self.source(handle), 380, 9000)  # nobody has such a screen: no higher than this one
        self.assertLessEqual(desktop.area(self.source(handle))[3], desktop.find("desktop").height)
        before[0].normal = W.RECT(0, 0, 300, 200)  # Windows says so of a window that is snapped to one side of the screen: its place from before that
        desktop.restore(self.source(handle), before)
        self.pump()
        self.assertEqual(desktop.area(self.source(handle)), first)
        for how, was in (3, u.IsZoomed), (6, u.IsIconic):  # maximised, minimised
            u.ShowWindow(W.HWND(handle), how)
            before = desktop.placement(self.source(handle))
            desktop.to_front(self.source(handle))
            self.assertFalse(u.IsIconic(W.HWND(handle)))
            desktop.fit(self.source(handle), 800, 380)
            self.assertFalse(was(W.HWND(handle)))
            desktop.restore(self.source(handle), before)
            self.pump()
            self.assertTrue(was(W.HWND(handle)))

    def test_what_keeps_its_shape(self):
        self.assertIsNone(desktop.placement(SCREEN))
        dialog = self.window("Settings", style=0x10C80000)  # nobody can resize it: its content would not follow
        before = desktop.area(self.source(dialog))
        desktop.fit(self.source(dialog), 800, 380)
        self.assertEqual(desktop.area(self.source(dialog)), before)

    def test_a_program_that_hangs(self):
        handle = self.window("Mine", 40, 60, 900, 700)
        before = desktop.area(self.source(handle))
        with mock.patch.object(desktop.user32, "IsHungAppWindow", return_value=1):
            desktop.fit(self.source(handle), 800, 380)
        self.assertEqual(desktop.area(self.source(handle)), before)

    def pump(self):
        message, end = W.MSG(), time.monotonic() + 0.3
        while time.monotonic() < end:
            while desktop.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                desktop.user32.DispatchMessageW(ctypes.byref(message))
            time.sleep(0.01)


class Screens(Case):
    def test_the_real_ones(self):
        """Only what holds on every PC. Windows has rounded nothing: the size is that of the picture Edge records."""
        screen = desktop.find("desktop")
        left, top, wide, high = desktop.area(screen)
        self.assertEqual((wide, high), (screen.width, screen.height))
        self.assertIn(f"screen:{screen.number}", [s.id for s in desktop.sources()])
        hidden = Elsewhere.window(self, "Hidden", style=0x00CF0000)  # on the usual desktop, never shown: Windows knows its visible edge
        self.addCleanup(ctypes.WinDLL("user32").DestroyWindow, W.HWND(hidden))
        self.assertLess(desktop._frame(hidden)[2], 600)

    PROC, Kind = Elsewhere.PROC, Elsewhere.Kind

    def test_several_and_one_that_exists_in_software_only(self):
        there = {"A": ("Graphics", (0, 0, 2880, 1800)), "C": ("Virtual Display Driver", (2880, 0, 5658, 1284))}

        def monitors(_, __, one, ___):
            for name in there:
                one(ord(name), None, None, 0)

        def info(handle, place):
            m = ctypes.cast(place, ctypes.POINTER(desktop._Monitor))[0]
            m.name = chr(handle)
            m.area = W.RECT(*there[m.name][1])

        def devices(_, number, place, __):
            if number > 2:
                return False
            place._obj.name = "ABC"[number]  # B is not in use
            place._obj.text = there.get("ABC"[number], ("Graphics",))[0]
            return True

        with (mock.patch.object(desktop.user32, "EnumDisplayMonitors", monitors), mock.patch.object(desktop.user32, "GetMonitorInfoW", info),
              mock.patch.object(desktop.user32, "EnumDisplayDevicesW", devices)):
            found = [s for s in desktop.sources() if s.kind != "window"]
            self.assertEqual(found, [Source("screen", 0, "Screen 1", 2880, 1800), Source("extra", 2, "Screen 2", 2778, 1284)])
            self.assertEqual(desktop.find("extra").id, "extra:2")
            self.assertEqual(desktop.area(found[1]), (2880, 0, 2778, 1284))
            there.pop("C")
            with self.assertRaisesRegex(PhoneError, "SOURCE_GONE"):
                desktop.area(found[1])


class StopKey(Case):
    def test_calls_and_ends(self):
        pressed = threading.Event()
        key = desktop.Key(pressed.set)
        self.addCleanup(key.close)
        desktop.user32.PostThreadMessageW(key._id, 0x0400, 0, 0)  # some other message
        self.assertFalse(pressed.wait(0.1))
        desktop.user32.PostThreadMessageW(key._id, 0x0312, 1, 0)  # what Windows sends when somebody presses it
        self.assertTrue(pressed.wait(5))
        second = desktop.Key(pressed.set)
        self.assertFalse(second.works)  # only one program can have it
        second.close()
        key.close()
        self.assertFalse(key._thread.is_alive())

    def test_may_be_closed_by_what_it_calls(self):
        done = threading.Event()

        def pressed():
            key.close()
            done.set()

        key = desktop.Key(pressed)
        desktop.user32.PostThreadMessageW(key._id, 0x0312, 1, 0)
        self.assertTrue(done.wait(5))
        key._thread.join(5)
        self.assertFalse(key._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
