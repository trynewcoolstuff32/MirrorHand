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
        with tempfile.TemporaryDirectory() as tmp:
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
