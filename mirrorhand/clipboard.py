# SPDX-License-Identifier: FSL-1.1-MIT
"""The clipboard of Windows. What has come from the iPhone goes there: Ctrl+V pastes it. Win+V lists it too, but nothing that looks like a password."""

import contextlib
import ctypes
import io
import os
import re
import struct
import time
from ctypes import wintypes

from mirrorhand.model import PhoneError

PATIENCE = 2.0  # s; only one program at a time can open the clipboard
PICTURE, UNICODE_TEXT, FILES = 8, 13, 15  # CF_DIB, CF_UNICODETEXT, CF_HDROP
PNG = "PNG"  # what Office and browsers take first
LOCAL = "CanUploadToCloudClipboard"  # 0: Windows does not send it to the other devices of the person over the internet
SECRET = "CanIncludeInClipboardHistory", "ExcludeClipboardContentFromMonitorProcessing"  # 0: Win+V does not list it, and other programs like it should not
CODE = re.compile(r"\d{4,8}|\d{3}[ -]\d{3}")
PASSWORD, KINDS = range(8, 129), (r"[a-z]", r"[A-Z]", r"\d", r"[^\w\s.,:;!?'’\"()/-]")  # letters, and three of these kinds of signs; not those of a sentence
OPEN = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+|\w+://\S+|www\.\S+")  # addresses have as many kinds of signs, but are no secret
MOVABLE, MESSAGE_ONLY = 2, -3
ALL = 0xFFFFFFFF  # instead of the number of a file: how many there are

_user, _kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
_shell = ctypes.WinDLL("shell32", use_last_error=True)
_shell.DragQueryFileW.argtypes = (wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
_kernel.GlobalAlloc.argtypes, _kernel.GlobalAlloc.restype = (wintypes.UINT, ctypes.c_size_t), wintypes.HGLOBAL
_kernel.GlobalLock.argtypes, _kernel.GlobalLock.restype = (wintypes.HGLOBAL,), ctypes.c_void_p
_kernel.GlobalUnlock.argtypes = _kernel.GlobalFree.argtypes = (wintypes.HGLOBAL,)
_user.SetClipboardData.argtypes, _user.SetClipboardData.restype = (wintypes.UINT, wintypes.HGLOBAL), wintypes.HGLOBAL
_user.GetClipboardData.argtypes, _user.GetClipboardData.restype = (wintypes.UINT,), wintypes.HGLOBAL
_user.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *(ctypes.c_int,) * 4, wintypes.HWND, *(ctypes.c_void_p,) * 3)
_user.CreateWindowExW.restype = wintypes.HWND
_user.OpenClipboard.argtypes = _user.DestroyWindow.argtypes = (wintypes.HWND,)


def is_secret(text):
    """Whether this looks like a password or a code: a single word of mixed signs, or a few digits and nothing else."""
    word = text.strip()
    if CODE.fullmatch(word):
        return True
    return len(word) in PASSWORD and not re.search(r"\s", word) and not OPEN.fullmatch(word) and sum(bool(re.search(kind, word)) for kind in KINDS) >= 3


def put(text="", files=(), picture=None):
    """The text for programs that take text, the files for those that take files, for example Explorer. What was there before is gone."""
    marks = (LOCAL, *SECRET) if is_secret(text) else (LOCAL,)
    content = {_user.RegisterClipboardFormatW(mark): struct.pack("<I", 0) for mark in marks}
    if picture:
        content[_user.RegisterClipboardFormatW(PNG)] = _encoded(picture, "PNG")
        content[PICTURE] = _encoded(picture, "BMP")[14:]  # without the head that only a file has
    if text:
        content[UNICODE_TEXT] = (text.replace("\0", "").replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le", "surrogatepass")
    if files:
        names = "".join(os.path.abspath(f) + "\0" for f in files) + "\0"
        content[FILES] = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le", "surrogatepass")  # DROPFILES with wide characters
    owner = _user.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, MESSAGE_ONLY, None, None, None)  # without one, Windows refuses the data
    try:
        with _opened(owner):
            _user.EmptyClipboard()
            for kind, data in content.items():
                _set(kind, data)
    finally:
        _user.DestroyWindow(owner)


def number():
    """Another one after each change, whichever program has made it."""
    return _user.GetClipboardSequenceNumber()


def text():
    """The text that is there now, empty if there is none."""
    with _opened(None):
        memory = _user.GetClipboardData(UNICODE_TEXT)
        if not memory:
            return ""
        try:
            return ctypes.wstring_at(_kernel.GlobalLock(memory))
        finally:
            _kernel.GlobalUnlock(memory)


def files():
    """The paths of the files that are there now."""
    with _opened(None):
        drop = _user.GetClipboardData(FILES)
        return [_path(drop, i) for i in range(_shell.DragQueryFileW(drop, ALL, None, 0))] if drop else []


def _path(drop, i):
    name = ctypes.create_unicode_buffer(_shell.DragQueryFileW(drop, i, None, 0) + 1)
    _shell.DragQueryFileW(drop, i, name, len(name))
    return name.value


@contextlib.contextmanager
def _opened(owner):
    end = time.monotonic() + PATIENCE
    while not _user.OpenClipboard(owner):
        if time.monotonic() > end:
            raise PhoneError("CLIPBOARD_BUSY", "another program does not let go of the clipboard of Windows")
        time.sleep(0.02)
    try:
        yield
    finally:
        _user.CloseClipboard()


def _encoded(picture, format):
    out = io.BytesIO()
    picture.convert("RGB").save(out, format)
    return out.getvalue()


def _set(kind, data):
    memory = _kernel.GlobalAlloc(MOVABLE, len(data))
    if memory:
        ctypes.memmove(_kernel.GlobalLock(memory), data, len(data))
        _kernel.GlobalUnlock(memory)
        if _user.SetClipboardData(kind, memory):  # now it belongs to Windows
            return
        _kernel.GlobalFree(memory)
    raise PhoneError("CLIPBOARD_BUSY", f"Windows does not take it: {ctypes.FormatError(ctypes.get_last_error()).strip()}")
