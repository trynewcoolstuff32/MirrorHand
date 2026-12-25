# SPDX-License-Identifier: FSL-1.1-MIT
"""Real clipboards of Windows, but never the one of the person: every window station has its own, and the tests make an invisible one."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import clipboard

# Runs in a process of its own. Its input is a program that uses put() and read().
STATION = r'''
import ctypes, json, struct, sys, threading, time
from ctypes import wintypes
user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
user.CreateWindowStationW.restype = user.CreateDesktopW.restype = user.GetClipboardData.restype = wintypes.HANDLE
user.SetProcessWindowStation.argtypes = user.SetThreadDesktop.argtypes = kernel.GlobalUnlock.argtypes = (wintypes.HANDLE,)
kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = (wintypes.HANDLE,), ctypes.c_void_p
kernel.GlobalSize.argtypes, kernel.GlobalSize.restype = (wintypes.HANDLE,), ctypes.c_size_t
station = user.CreateWindowStationW(None, 0, 0x37F, None)
assert station and user.SetProcessWindowStation(station), ctypes.WinError(ctypes.get_last_error())
desktop = user.CreateDesktopW("tests", None, None, 0, 0x1FF, None)
assert desktop and user.SetThreadDesktop(desktop), ctypes.WinError(ctypes.get_last_error())

from mirrorhand import clipboard
from mirrorhand.clipboard import put
from mirrorhand.model import PhoneError

def read(kind):
    assert user.OpenClipboard(None), ctypes.WinError(ctypes.get_last_error())
    try:
        memory = user.GetClipboardData(kind)
        if memory:
            data = ctypes.string_at(kernel.GlobalLock(memory), kernel.GlobalSize(memory))
            kernel.GlobalUnlock(memory)
            return data
    finally:
        user.CloseClipboard()

def text():
    data = read(13)
    return data and data.decode("utf-16-le", "surrogatepass").partition("\0")[0]

def files():
    data = read(15)
    return data and data[struct.unpack("<I", data[:4])[0]:].decode("utf-16-le").partition("\0\0")[0].split("\0")
'''


class Clipboard(unittest.TestCase):
    def run_there(self, program):
        """-> what the program prints as JSON"""
        done = subprocess.run([sys.executable, "-c", STATION + program], cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        return json.loads(done.stdout)

    def test_text_and_files(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            names = [str(Path(tmp) / name) for name in ("Übung 1.docx", "日本語 🙂.png")]
            got = self.run_there(f'''
put("Grüsse 🙂\\nzweite\\r\\ndritte\\0 Zeile")
one = text(), files()
put(files={names!r})
two = text(), files()
put("beides", {names!r})
print(json.dumps([one, two, (text(), files())]))
''')
        self.assertEqual(got, [["Grüsse 🙂\r\nzweite\r\ndritte Zeile", None], [None, names], ["beides", names]])

    def test_it_does_not_go_to_the_cloud(self):
        self.assertEqual(self.run_there('put("x"); print(json.dumps(read(user.RegisterClipboardFormatW(clipboard.LOCAL)).hex()))'), "00000000")

    def test_a_password_stays_out_of_the_history_and_a_text_does_not(self):
        got = self.run_there('''
def marks():
    return [bool(read(user.RegisterClipboardFormatW(mark))) for mark in (clipboard.LOCAL, *clipboard.SECRET)]

seen = []
for value in "Bis bald", "qix-Rovna7-dumlek", "Bis bald":
    put(value)
    seen.append([text(), marks()])
print(json.dumps([seen, clipboard.SECRET[0]]))
''')
        self.assertEqual(got, [[["Bis bald", [True, False, False]], ["qix-Rovna7-dumlek", [True] * 3], ["Bis bald", [True, False, False]]],
                               "CanIncludeInClipboardHistory"])

    def test_what_looks_like_a_password(self):
        for text in "qix-Rovna7-dumlek", "Tr0ub4dor&3", "123456", " 4821\n", "482 913", "482-913":
            self.assertTrue(clipboard.is_secret(text), text)
        for text in ("", "Hallo", "Donaudampfschifffahrt", "Wir treffen uns um 18.30 Uhr!", "https://example.com/A1?b=2",
                     "Anna.Muster7@example.com", "www.Example.com/A1", "24.12.2026",
                     "079 555 01 23", "E-Mail-Adresse", "Hallo-Welt!", "A" * 200 + "a1!", "12", "a1!A"):
            self.assertFalse(clipboard.is_secret(text), text)

    def test_what_is_there_and_whether_it_has_changed(self):
        got = self.run_there('''
put(files=["C:/a"])  # the program before may have left a text
numbers = [clipboard.number(), clipboard.number()]
seen = [clipboard.text()]
for value in "Grüsse 🙂\\nzweite", "Grüsse 🙂\\nzweite":
    put(value)
    numbers.append(clipboard.number())
    seen.append(clipboard.text())
nothing = clipboard.files()
put(files=["C:/a", "C:/日本語 🙂.png"])
print(json.dumps([[b > a for a, b in zip(numbers, numbers[1:])], seen, nothing, clipboard.files()]))
''')
        self.assertEqual(got, [[False, True, True], ["", *["Grüsse 🙂\r\nzweite"] * 2], [], [r"C:\a", r"C:\日本語 🙂.png"]])

    def test_a_picture(self):
        got = self.run_there('''
from PIL import Image, ImageGrab
import io
picture = Image.new("RGBA", (3, 2), "red")  # rows are filled up to four bytes
picture.putpixel((0, 0), (0, 0, 255, 255))
put(picture=picture)
size, width, height, _, bits = struct.unpack("<IiiHH", read(8)[:16])
png = Image.open(io.BytesIO(read(user.RegisterClipboardFormatW(clipboard.PNG))))
seen = ImageGrab.grabclipboard().convert("RGB")
print(json.dumps([[size, width, height, bits], [[p.size, p.getpixel((0, 0)), p.getpixel((2, 1))] for p in (png, seen)], text(), files()]))
''')
        self.assertEqual(got, [[40, 3, 2, 24], [[[3, 2], [0, 0, 255], [255, 0, 0]]] * 2, None, None])

    def test_it_waits_for_another_program_but_not_for_ever(self):
        got = self.run_there('''
def hold(seconds, ready):
    assert user.OpenClipboard(None)
    ready.set()
    time.sleep(seconds)
    user.CloseClipboard()

def meanwhile(seconds):
    ready = threading.Event()
    holder = threading.Thread(target=lambda: (user.SetThreadDesktop(desktop), hold(seconds, ready)))
    holder.start()
    ready.wait()
    try:
        put("late")
        return text()
    except PhoneError as e:
        return e.code
    finally:
        holder.join()

first = meanwhile(0.3)
clipboard.PATIENCE = 0.2
print(json.dumps([first, meanwhile(0.8), text()]))
''')
        self.assertEqual(got, ["late", "CLIPBOARD_BUSY", "late"])

    def test_what_windows_does_not_take_is_an_error(self):
        got = self.run_there('''
def wrong(name, value):
    setattr(clipboard, name, value)
    try:
        put("x")
    except PhoneError as e:
        return e.code

print(json.dumps([wrong("UNICODE_TEXT", 0), wrong("MOVABLE", 0xFFFF0000)]))  # a kind and a flag that do not exist
''')
        self.assertEqual(got, ["CLIPBOARD_BUSY"] * 2)


if __name__ == "__main__":
    unittest.main()
