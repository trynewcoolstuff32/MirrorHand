# SPDX-License-Identifier: FSL-1.1-MIT
"""Fenster eines Empfaengers fuer test_window.py: zeigt Bilder auf Zuruf. Laeuft als eigenes Programm.

Ohne Tk: Wird ein Tk-Fenster aufgenommen, zeichnet es sich manchmal endlos neu und antwortet nicht mehr.
Das Fenster ist fast durchsichtig, nimmt keine Klicks an und bekommt nie den Fokus. Ausserhalb des Bildschirms
wuerde Windows es nicht zeichnen.

Befehle ueber die Eingabe, je mit "ok" beantwortet: "show <BMP-Datei>", "shrink".
"""

import ctypes
import ctypes.wintypes as W
import msvcrt
import sys
import time
from pathlib import Path

u, g, k, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32"), ctypes.WinDLL("dwmapi")
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
for f, result, arguments in (
    (u.DefWindowProcW, ctypes.c_ssize_t, (W.HWND, W.UINT, W.WPARAM, W.LPARAM)),
    (u.CreateWindowExW, W.HWND, (W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, *[ctypes.c_int] * 4, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)),
    (u.LoadImageW, W.HANDLE, (W.HINSTANCE, W.LPCWSTR, W.UINT, ctypes.c_int, ctypes.c_int, W.UINT)),
    (u.BeginPaint, W.HDC, (W.HWND, W.LPVOID)),
    (u.EndPaint, W.BOOL, (W.HWND, W.LPVOID)),
    (u.FillRect, ctypes.c_int, (W.HDC, W.LPVOID, W.HBRUSH)),
    (g.GetStockObject, W.HGDIOBJ, (ctypes.c_int,)),
    (g.CreateCompatibleDC, W.HDC, (W.HDC,)),
    (g.SelectObject, W.HGDIOBJ, (W.HDC, W.HGDIOBJ)),
    (g.DeleteDC, W.BOOL, (W.HDC,)),
    (g.BitBlt, W.BOOL, (W.HDC, *[ctypes.c_int] * 4, W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD)),
    (u.RedrawWindow, W.BOOL, (W.HWND, W.LPVOID, W.HANDLE, W.UINT)),
    (u.SetWindowPos, W.BOOL, (W.HWND, W.HWND, *[ctypes.c_int] * 4, W.UINT)),
    (u.SetLayeredWindowAttributes, W.BOOL, (W.HWND, W.DWORD, W.BYTE, W.DWORD)),
    (k.PeekNamedPipe, W.BOOL, (W.HANDLE, W.LPVOID, W.DWORD, W.LPVOID, ctypes.POINTER(W.DWORD), W.LPVOID)),
):
    f.restype, f.argtypes = result, arguments
WIDTH, WM_PAINT = 700, 0x000F
picture = None


@PROC
def window_proc(h, message, wparam, lparam):
    if message != WM_PAINT:
        return u.DefWindowProcW(h, message, wparam, lparam)
    paint = ctypes.create_string_buffer(72)  # PAINTSTRUCT
    target = u.BeginPaint(h, paint)
    area = W.RECT(0, 0, 4000, 4000)
    u.FillRect(target, ctypes.byref(area), g.GetStockObject(4))  # schwarz, wie der Rand von UxPlay
    if picture:
        handle, width, height = picture
        source = g.CreateCompatibleDC(target)
        old = g.SelectObject(source, handle)
        g.BitBlt(target, (WIDTH - width) // 2, 0, width, height, source, 0, 0, 0x00CC0020)  # SRCCOPY
        g.SelectObject(source, old)
        g.DeleteDC(source)
    u.EndPaint(h, paint)
    return 0


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", W.UINT), ("proc", PROC), ("extra", ctypes.c_int * 2), ("instance", W.HINSTANCE), ("icon", W.HANDLE),
                ("cursor", W.HANDLE), ("background", W.HBRUSH), ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]


def waiting():
    """Nur nachfragen: Ein wartendes Fenster laesst sich nicht aufnehmen."""
    n = W.DWORD()
    if not k.PeekNamedPipe(msvcrt.get_osfhandle(0), None, 0, None, ctypes.byref(n), None):
        raise SystemExit  # der Test ist weg
    return n.value


def main():
    global picture
    u.SetProcessDPIAware()
    u.RegisterClassW(ctypes.byref(WNDCLASS(proc=window_proc, name="MirrorHandTest")))
    # LAYERED, TRANSPARENT, NOACTIVATE, TOOLWINDOW; WS_POPUP
    h = u.CreateWindowExW(0x080800A0, "MirrorHandTest", "", 0x80000000, 0, 0, WIDTH, u.GetSystemMetrics(1), None, None, None, None)
    u.SetLayeredWindowAttributes(h, 0, 1, 2)
    u.SetWindowPos(h, 1, 0, 0, 0, 0, 0x0053)  # ganz nach hinten, zeigen ohne Fokus
    message = W.MSG()
    while True:
        while u.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            u.DispatchMessageW(ctypes.byref(message))
        if not waiting():
            time.sleep(0.003)
            continue
        word, _, rest = sys.stdin.readline().strip().partition(" ")
        if word == "show":
            handle = u.LoadImageW(None, rest, 0, 0, 0, 0x0010)  # LR_LOADFROMFILE
            header = Path(rest).read_bytes()[:26]
            picture = handle, *(int.from_bytes(header[i: i + 4], "little") for i in (18, 22))
        elif word == "shrink":
            u.SetWindowPos(h, 1, 0, 0, 5, 5, 0x0010)
        u.RedrawWindow(h, None, None, 0x0101)  # INVALIDATE, UPDATENOW
        dwm.DwmFlush()  # erst antworten, wenn Windows das Bild zusammengesetzt hat
        dwm.DwmFlush()
        print("ok", flush=True)


main()
