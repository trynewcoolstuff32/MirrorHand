# SPDX-License-Identifier: FSL-1.1-MIT
"""Puts what has come from the iPhone into the clipboard of Windows: Ctrl+V pastes it."""

import ctypes
import os
import struct
import time
from ctypes import wintypes

from mirrorhand.model import PhoneError

PATIENCE = 2.0  # s; only one program at a time can open the clipboard
UNICODE_TEXT, FILES = 13, 15  # CF_UNICODETEXT, CF_HDROP
LOCAL = "CanUploadToCloudClipboard"  # 0: Windows does not send it to the other devices of the person over the internet
MOVABLE, MESSAGE_ONLY = 2, -3

_user, _kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.GlobalAlloc.argtypes, _kernel.GlobalAlloc.restype = (wintypes.UINT, ctypes.c_size_t), wintypes.HGLOBAL
_kernel.GlobalLock.argtypes, _kernel.GlobalLock.restype = (wintypes.HGLOBAL,), ctypes.c_void_p
_kernel.GlobalUnlock.argtypes = _kernel.GlobalFree.argtypes = (wintypes.HGLOBAL,)
_user.SetClipboardData.argtypes, _user.SetClipboardData.restype = (wintypes.UINT, wintypes.HGLOBAL), wintypes.HGLOBAL
_user.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *(ctypes.c_int,) * 4, wintypes.HWND, *(ctypes.c_void_p,) * 3)
_user.CreateWindowExW.restype = wintypes.HWND
_user.OpenClipboard.argtypes = _user.DestroyWindow.argtypes = (wintypes.HWND,)


def put(text="", files=()):
    """The text for programs that take text, the files for those that take files, for example Explorer. What was there before is gone."""
    content = {_user.RegisterClipboardFormatW(LOCAL): struct.pack("<I", 0)}
    if text:
        content[UNICODE_TEXT] = (text.replace("\0", "").replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le", "surrogatepass")
    if files:
        names = "".join(os.path.abspath(f) + "\0" for f in files) + "\0"
        content[FILES] = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le", "surrogatepass")  # DROPFILES with wide characters
    owner = _user.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, MESSAGE_ONLY, None, None, None)  # without one, Windows refuses the data
    try:
        end = time.monotonic() + PATIENCE
        while not _user.OpenClipboard(owner):
            if time.monotonic() > end:
                raise PhoneError("CLIPBOARD_BUSY", "another program does not let go of the clipboard of Windows")
            time.sleep(0.02)
        try:
            _user.EmptyClipboard()
            for kind, data in content.items():
                _set(kind, data)
        finally:
            _user.CloseClipboard()
    finally:
        _user.DestroyWindow(owner)


def _set(kind, data):
    memory = _kernel.GlobalAlloc(MOVABLE, len(data))
    if memory:
        ctypes.memmove(_kernel.GlobalLock(memory), data, len(data))
        _kernel.GlobalUnlock(memory)
        if _user.SetClipboardData(kind, memory):  # now it belongs to Windows
            return
        _kernel.GlobalFree(memory)
    raise PhoneError("CLIPBOARD_BUSY", f"Windows does not take it: {ctypes.FormatError(ctypes.get_last_error()).strip()}")
