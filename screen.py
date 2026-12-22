# SPDX-License-Identifier: FSL-1.1-MIT
"""iPhone ueber das Spiegelbild bedienen: Zeiger finden, gezielt hinfahren, klicken, Text eingeben.

Braucht das laufende hid_peripheral.py (Bluetooth) und uxplay.exe (Spiegelbild).
Alle Koordinaten beziehen sich auf das Spiegelbild, auf 500 px Breite normiert
(beim iPhone 14 Plus entsprechen 500 px 428 Punkten). Ausgaben sind bewusst knapp.

  screen.py look [x0 y0 x1 y1]       Bildschirm als Text: "t x,y Text" (OCR) und "b x,y" (runde dunkle Knoepfe)
  screen.py read x0 y0 x1 y1         nur den Text eines Ausschnitts
  screen.py find "Text"              Mitte der ersten Zeile mit diesem Text
  screen.py tapt "Text"              auf diesen Text klicken
  screen.py where                    Zeiger suchen
  screen.py calib                    Achsen neu einmessen (nach Drehen des iPhones)
  screen.py goto X Y                 hinfahren, ohne Klick
  screen.py tap X Y [X Y ...]        hinfahren und klicken (im Touch-Modus direkt tippen)
  screen.py hold X Y [s]             lange druecken (Standard 0.8 s)
  screen.py swipe X1 Y1 X2 Y2 [ms]   wischen (Maus: mit gedrueckter Taste ziehen; ms nur im Touch-Modus)
  screen.py mode [touch|mouse]       Eingabeart: touch braucht "Bedienungshilfen > Zoom", mouse AssistiveTouch
  screen.py text "Wie geht's? Gut"   tippen; Zeichen mit Sondertaste ueber die Bildschirmtastatur
  screen.py shot DATEI [x0 y0 x1 y1] Spiegelbild (oder Ausschnitt) als PNG speichern
  screen.py expect "Text" [t=5]      warten, bis der Text erscheint (Standard 6 s)
  screen.py key enter                Taste ueber Bluetooth
  screen.py home                     zum Home-Bildschirm (Home-Taste ueber Bluetooth)
  screen.py scroll N                 Mausrad, N < 0 nach unten (hoechstens 20)
  screen.py click                    an der aktuellen Stelle klicken
  screen.py run "tap 438 890; wait 1; text Hallo; read 40 470 460 560"   mehrere Schritte, eine Antwort
"""

import ctypes
import ctypes.wintypes as W
import json
import math
import re
import os
import shlex
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

import numpy as np
from PIL import Image

import hid_ctl

# SCREEN_STATE_DIR lenkt die Zustandsdateien um, damit Tests den echten Zustand nicht ueberschreiben.
_STATE_DIR = Path(os.environ.get("SCREEN_STATE_DIR") or Path(__file__).parent)
STATE_FILE = _STATE_DIR / ".screen_state.json"
CROP_FILE = _STATE_DIR / ".screen_crop.json"
MIRROR = "uxplay.exe"
# Voller Pfad: Windows sucht ein Programm ohne Pfad zuerst im aktuellen Ordner, dort koennte ein fremdes liegen.
SYSTEM32 = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"
WIDTH = 500
PHONE_RATIO = 1284 / 2778  # iPhone 14 Plus im Hochformat: Breite / Hoehe
SCREEN_H = WIDTH / PHONE_RATIO  # Hoehe des ganzen iPhone-Bildschirms im normierten Spiegelbild
TOUCH_MAX = 10000  # wie in hid_peripheral.py
# Zeigerlage im Spiegelbild; measured=False heisst geschaetzt (Ecke, blinder letzter Weg).
Pos = namedtuple("Pos", "x y measured", defaults=(True,))

# Bildschirmtastatur Deutsch (Schweiz) auf dem iPhone 14 Plus, im Hochformat, normierte Koordinaten.
KEY_123 = (33, 958)
SYMBOLS_123 = {
    "-": (25, 830), "/": (70, 830), ":": (115, 830), ";": (160, 830), "(": (205, 830), ")": (250, 830),
    "€": (295, 830), "&": (340, 830), "@": (385, 830), '"': (431, 830),
    ".": (118, 905), ",": (184, 905), "?": (250, 905), "!": (318, 905), "'": (386, 905),
}
# Zwischen Umschalttaste und «Y» liegt nur Hintergrund; auf der Zahlenebene steht dort die Taste «.».
# Verglichen wird mit dem Hintergrund zwischen zwei Tastenreihen, damit es hell und dunkel klappt.
LAYER_PROBE = (90, 898)
LAYER_BACKGROUND = (250, 863)


# ---------- Spiegelbild ----------

_user32 = _gdi32 = None
_hwnd = None


def _win32():
    global _user32, _gdi32
    if _user32:
        return _user32, _gdi32
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    u.SetProcessDPIAware()
    for f, res, args in [
        (u.GetDC, ctypes.c_void_p, [W.HWND]),
        (u.ReleaseDC, ctypes.c_int, [W.HWND, ctypes.c_void_p]),
        (u.PrintWindow, W.BOOL, [W.HWND, ctypes.c_void_p, W.UINT]),
        (u.GetClientRect, W.BOOL, [W.HWND, ctypes.POINTER(W.RECT)]),
        (u.IsWindow, W.BOOL, [W.HWND]),
        (g.CreateCompatibleDC, ctypes.c_void_p, [ctypes.c_void_p]),
        (g.CreateCompatibleBitmap, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]),
        (g.SelectObject, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
        (g.DeleteObject, W.BOOL, [ctypes.c_void_p]),
        (g.DeleteDC, W.BOOL, [ctypes.c_void_p]),
        (g.GetDIBits, ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT]),
    ]:
        f.restype, f.argtypes = res, args
    _user32, _gdi32 = u, g
    return u, g


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def _program(pid):
    """Dateiname des Programms zu einer Prozessnummer, klein geschrieben; "" ohne Zugriff (etwa fremdes Konto)."""
    k = ctypes.windll.kernel32
    k.OpenProcess.restype, k.OpenProcess.argtypes = W.HANDLE, [W.DWORD, W.BOOL, W.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    k.CloseHandle.argtypes = [W.HANDLE]
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        return Path(buf.value).name.lower() if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k.CloseHandle(h)


def _running(name):
    pids, used = (W.DWORD * 8192)(), W.DWORD()
    ctypes.windll.kernel32.K32EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(used))
    return any(_program(p) == name for p in pids[: used.value // ctypes.sizeof(W.DWORD)] if p)


def _window():
    global _hwnd
    u, _ = _win32()
    if _hwnd and u.IsWindow(_hwnd):
        return _hwnd
    _hwnd = None  # uxplay wurde neu gestartet: Fenster neu suchen
    best = [0, None]

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(h, _):
        p = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if u.IsWindowVisible(h) and _program(p.value) == MIRROR:
            r = W.RECT()
            u.GetClientRect(h, ctypes.byref(r))
            a = (r.right - r.left) * (r.bottom - r.top)
            if a > best[0]:
                best[:] = [a, h]
        return True

    u.EnumWindows(cb, 0)
    if not best[1]:
        raise SystemExit("KEIN_SPIEGELFENSTER" if _running(MIRROR) else "UXPLAY_LAEUFT_NICHT")
    _hwnd = best[1]
    return _hwnd


def crop_box(a):
    """Rahmen des Bildinhalts: Spalten und Zeilen, in denen irgendein Punkt nicht schwarz ist."""
    lit = a.astype(np.int16).sum(2) > 30
    cols, rows = np.nonzero(lit.any(0))[0], np.nonzero(lit.any(1))[0]
    if len(cols) == 0:
        raise SystemExit("SPIEGELBILD_SCHWARZ")
    return int(cols[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def _lit(a):
    """Irgendwo nicht schwarz? Jeder vierte Punkt genuegt: Bildinhalt ist nie nur 3 px gross."""
    return bool((a[::4, ::4].astype(np.int16).sum(2) > 30).any())


def crop_phone(a, cache=None):
    """Schwarze Raender links, rechts und unten abschneiden; oben bleibt der Bildrand der Nullpunkt.

    Im dunklen Design sind auch Bildraender schwarz und der Rahmen wird zu klein. Ein Rahmen mit
    dem Seitenverhaeltnis des iPhones wird deshalb pro Fenstergroesse gemerkt und sonst wiederverwendet.
    """
    cache = {} if cache is None else cache
    key = f"{a.shape[1]}x{a.shape[0]}"
    if key in cache:
        # Ist ausserhalb des gemerkten Rahmens alles schwarz, gilt er weiter; die volle Suche kostet 45 ms je Bild.
        c0, c1, cy = cache[key]
        beside = _lit(a[:, :c0]) or _lit(a[:, c1:])
        if _lit(a[:cy, c0:c1]) and not (beside or _lit(a[cy:])):
            return a[:cy, c0:c1]
        if beside:
            x0, x1, y1 = crop_box(a)
            y0 = np.nonzero((a.astype(np.int16).sum(2) > 30).any(1))[0][0]
            # Deutlich breiter als der gemerkte Rahmen und breiter als hoch: kein Hochformat.
            if x1 - x0 > 1.1 * (c1 - c0) and x1 - x0 > y1 - y0:
                if (x1 - x0) / (y1 - y0) < 1.95:
                    # 16:9 statt 19.5:9: Manche Apps (etwa Reddit) schicken beim Spiegeln ein eigenes Fernsehbild.
                    raise SystemExit("APP_BILD diese App zeigt beim Spiegeln ein eigenes Bild und laesst sich so nicht bedienen; ihre Website in Safari nutzen")
                raise SystemExit("QUERFORMAT iPhone hochkant halten und die Ausrichtungssperre einschalten")
    x0, x1, y1 = crop_box(a)
    fits = abs((x1 - x0) / y1 / PHONE_RATIO - 1) < 0.015
    if key in cache:
        c0, c1, cy = cache[key]
        # Ein gemerkter Rahmen wird nur durch einen groesseren ersetzt: dunkle Raender verkleinern ihn sonst.
        if fits and x0 <= c0 and x1 >= c1 and y1 >= cy:
            cache[key] = [x0, x1, y1]
        else:
            x0, x1, y1 = c0, c1, cy
    elif fits:
        cache[key] = [x0, x1, y1]
    return a[:y1, x0:x1]


def _load_crop_cache():
    try:
        return json.loads(CROP_FILE.read_text())
    except (OSError, ValueError):
        return {}


_crop_cache = None


def grab(full=False):
    """Spiegelbild ohne den restlichen Bildschirm (PrintWindow), auf 500 px Breite normiert."""
    u, g = _win32()
    h = _window()
    r = W.RECT()
    if not u.GetClientRect(h, ctypes.byref(r)):
        global _hwnd
        _hwnd = None
        raise SystemExit("KEIN_SPIEGELFENSTER")
    w, hh = r.right, r.bottom
    if w < 10 or hh < 10:
        raise SystemExit("SPIEGELFENSTER_MINIMIERT")
    hdc = u.GetDC(h)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, hh)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(h, mdc, 3)
    bi = _BIH(biSize=ctypes.sizeof(_BIH), biWidth=w, biHeight=-hh, biPlanes=1, biBitCount=32)
    buf = ctypes.create_string_buffer(w * hh * 4)
    g.GetDIBits(mdc, bmp, 0, hh, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(h, hdc)
    global _crop_cache
    if _crop_cache is None:
        _crop_cache = _load_crop_cache()
    before = dict(_crop_cache)
    a = crop_phone(np.frombuffer(buf, dtype=np.uint8).reshape(hh, w, 4)[:, :, 2::-1], _crop_cache)
    if _crop_cache != before:
        CROP_FILE.write_text(json.dumps(_crop_cache))
    img = Image.fromarray(np.ascontiguousarray(a))
    if full:
        return img
    return img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.BICUBIC)


# ---------- Zeiger finden ----------

def _boxsum(mask, k):
    ii = np.pad(mask.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    return ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]


STATUS_BAR = 60  # px
POINTER = 21     # px Durchmesser des Zeigers, am iPhone gemessen
BIG = 1000       # Bildpunkte in 81x81; alte und neue Lage des Zeigers zusammen kommen auf rund 700, der grosse Knopf auf 2800


def diff_find(A, B):
    """Neue Zeigerposition zwischen zwei Bildern.

    Der iOS-Zeiger passt seine Farbe dem Hintergrund an: Auf hellem Grund dunkelt er ab, auf
    dunklem Grund (Home-Bildschirm) hellt er auf. Gesucht werden deshalb Flecken, die sich in
    beide Richtungen aendern. Zur neuen Lage gehoeren die Punkte, die in B staerker von ihrer
    Umgebung abweichen als in A; an der alten Lage ist es umgekehrt.
    Eine Bildsuche nach dem Kreis allein scheitert auf Fotos und Tastenbeschriftungen.
    """
    a = np.asarray(A).astype(np.int16)
    b = np.asarray(B).astype(np.int16)
    if a.shape != b.shape:
        return None
    la, lb = a.mean(2), b.mean(2)
    d = np.abs(la - lb) > 22
    # Statusleiste: Uhrzeit und Akku aendern sich. Sie zaehlt nur, wenn sonst nirgends ein Zeiger zu finden ist
    # und dort wirklich ein grauer Kreis steht, nicht bloss eine neue Ziffer.
    top = d.copy()
    d[:STATUS_BAR] = False
    top[STATUS_BAR:] = False
    p = _find_spot(la, lb, b, d)
    if p is None:
        p = _find_spot(la, lb, b, top)
        p = p and _refine(b, p)
    return p


def _find_spot(la, lb, b, d):
    s11 = _boxsum(d, 11)
    cands = []
    for _ in range(8):
        y, x = np.unravel_index(np.argmax(s11), s11.shape)
        if s11[y, x] < 30:  # blinkende Schreibmarke und Rauschen bleiben darunter
            break
        cy, cx = y + 5, x + 5
        if d[max(cy - 40, 0): cy + 41, max(cx - 40, 0): cx + 41].sum() > BIG:
            # Grosse Flaeche: der AssistiveTouch-Knopf blendet ein oder aus. (x, y) liegt an seinem oberen Rand,
            # darum wird weiter als sein Durchmesser geloescht; ein stehengebliebener Rest saehe aus wie der Zeiger.
            s11[max(y - 65, 0): y + 65, max(x - 65, 0): x + 65] = 0
            continue
        y1, x1 = max(cy - 12, 0), max(cx - 12, 0)
        win = (slice(y1, cy + 13), slice(x1, cx + 13))
        # Umgebung: Median eines groesseren Fensters, der Zeiger bedeckt davon nur einen kleinen Teil.
        around = (slice(max(cy - 25, 0), cy + 26), slice(max(cx - 25, 0), cx + 26))
        dev_a = np.abs(la[win] - np.median(la[around]))
        dev_b = np.abs(lb[win] - np.median(lb[around]))
        # Bei kurzen Wegen ueberlappen alte und neue Lage; nur die Punkte der neuen zaehlen.
        new = d[win] & (dev_b > dev_a + 5)
        s11[max(y - 20, 0): y + 20, max(x - 20, 0): x + 20] = 0
        if new.sum() >= 10:
            ys, xs = np.nonzero(new)
            cands.append((int(new.sum()), (x1 + xs.mean(), y1 + ys.mean())))
        if len(cands) == 2:
            break
    if not cands:
        return None
    p = max(cands)[1]
    return _refine(b, p) or p


def _refine(b, p):
    """Grauen Kreis um p genauer suchen: bei kleinen Wegen ueberlappen alte und neue Lage."""
    cx, cy = int(p[0]), int(p[1])
    y0, x0 = max(cy - 18, 0), max(cx - 18, 0)
    w = b[y0: cy + 19, x0: cx + 19]
    if w.shape[0] < 20 or w.shape[1] < 20:
        return None
    mid = ((w.max(2) - w.min(2)) < 12) & (w.mean(2) > 95) & (w.mean(2) < 195)
    if mid.mean() > 0.5:
        return None  # grauer Hintergrund (etwa dunkle Tasten): der Kreis hebt sich nicht ab
    s9 = _boxsum(mid, 9)
    y, x = np.unravel_index(np.argmax(s9), s9.shape)
    if s9[y, x] < 45:
        return None
    ry, rx = max(y + 4 - 10, 0), max(x + 4 - 10, 0)
    ys, xs = np.nonzero(mid[ry: y + 15, rx: x + 15])
    q = (x0 + rx + xs.mean(), y0 + ry + ys.mean())
    return q if np.hypot(q[0] - p[0], q[1] - p[1]) <= 6 else None


# ---------- Lesen ----------

OCR_SCRIPT = Path(__file__).with_name("ocr.ps1")
NO_LANGUAGE = "KEINE_OCR_SPRACHE in Windows eine Sprache mit Texterkennung installieren"
# Vergroesserung vor der Windows-OCR. An 11 Seiten der Google-App gemessen, Anteil der gefundenen Woerter auf der
# schlechtesten Seite: Farbbild zweifach 71 % (ein ganzer Absatz fehlte), Graustufen zweifach 83 %, dreifach 94 %.
OCR_SCALE = 3
QUICK_SCALE = 2  # doppelt so schnell, fuer wiederholtes Lesen in expect


def parse_ocr(out, scale=OCR_SCALE, dx=0, dy=0):
    """Ausgabe von ocr.ps1 -> Liste (x, y, breite, hoehe, text) in normierten Koordinaten."""
    lines = []
    for row in out.splitlines():
        if "\t" not in row:
            continue
        nums, text = row.split("\t", 1)
        x, y, w, h = (float(v) / scale for v in nums.split())
        lines.append((x + dx, y + dy, w, h, text.strip()))
    return lines


_ocr_engine = None
_ocr_side = 10000  # groesste Bildseite in Punkten; aeltere Windows-Versionen erlauben weniger


def _engine():
    """Windows-Texterkennung direkt in Python: 0.1 s statt 1.6 s ueber ocr.ps1, und ohne Bild im Temp-Ordner.

    False, wenn die winrt-Pakete fehlen; dann liest ocr.ps1.
    """
    global _ocr_engine, _ocr_side
    if _ocr_engine is None:
        try:
            import winrt.windows.foundation  # noqa: F401 - Rechtecke der Woerter
            import winrt.windows.foundation.collections  # noqa: F401 - Listen der Zeilen und Woerter
            import winrt.windows.graphics.imaging  # noqa: F401
            import winrt.windows.storage.streams  # noqa: F401 - Bildpunkte uebergeben
            from winrt.windows.media.ocr import OcrEngine
        except ImportError:
            _ocr_engine = False
            print("Langsame Texterkennung: pip install -r requirements-screen.txt macht sie zehnmal schneller", file=sys.stderr)
        else:
            engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                raise SystemExit(NO_LANGUAGE)
            _ocr_engine, _ocr_side = engine, OcrEngine.max_image_dimension
    return _ocr_engine


def _read(engine, img, scale, dx, dy):
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap

    r, g, b = img.convert("RGB").split()
    bmp = SoftwareBitmap(BitmapPixelFormat.BGRA8, img.width, img.height, BitmapAlphaMode.PREMULTIPLIED)
    bmp.copy_from_buffer(Image.merge("RGBA", (b, g, r, Image.new("L", img.size, 255))).tobytes())
    lines = []
    op = engine.recognize_async(bmp)
    if not op.wait(60):
        op.cancel()
        raise SystemExit("OCR_ZEITUEBERSCHREITUNG")
    for line in op.get_results().lines:
        rects = [w.bounding_rect for w in line.words]
        x0, y0 = min(q.x for q in rects), min(q.y for q in rects)
        x1, y1 = max(q.x + q.width for q in rects), max(q.y + q.height for q in rects)
        x, y, w, h = (round(v) / scale for v in (x0, y0, x1 - x0, y1 - y0))
        lines.append((x + dx, y + dy, w, h, line.text.strip()))
    return lines


def ocr(img=None, box=None, scale=OCR_SCALE):
    import os
    import tempfile

    img = img or fresh()
    dx = dy = 0
    if box:
        img, (dx, dy) = img.crop(box), box[:2]
    try:
        engine = _engine()
    except OSError as e:
        raise SystemExit(f"OCR_FEHLER {str(e)[:160]}")
    scale = min(scale, max(1, _ocr_side // max(img.size)))
    # In Graustufen: Farbig hinterlegter Text laesst die Windows-OCR sonst ganze Absaetze auslassen.
    img = img.convert("L").resize((img.width * scale, img.height * scale), Image.BICUBIC)
    try:
        if engine:
            return _read(engine, img, scale, dx, dy)
    except OSError as e:  # Fehler der Windows-Texterkennung
        raise SystemExit(f"OCR_FEHLER {str(e)[:160]}")
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(tmp)
        try:
            res = subprocess.run(
                [str(SYSTEM32 / "WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), tmp],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        except subprocess.TimeoutExpired:
            raise SystemExit("OCR_ZEITUEBERSCHREITUNG")
    finally:
        os.unlink(tmp)
    out = res.stdout
    if "KEINE_OCR_SPRACHE" in out:
        raise SystemExit(NO_LANGUAGE)
    if res.returncode != 0:
        first = (res.stderr.strip().splitlines() or ["ohne Meldung"])[0]
        raise SystemExit(f"OCR_FEHLER {first[:160]}")
    return parse_ocr(out, scale, dx, dy)


def dark_buttons(img, size=31, inner=21, outer=34):
    """Runde dunkle Knoepfe auf hellem Grund, etwa Herz- oder Abspielknoepfe. Liefert Mittelpunkte.

    Rund heisst: Ein Kreis knapp innerhalb des Rands ist dunkel, ein Kreis knapp ausserhalb hell.
    So fallen dunkle Pillen-Knoepfe (zu niedrig) und dunkle Fotos (Umgebung nicht hell) weg.
    Die Ringe werden fuer alle Kandidaten zugleich geprueft; im dunklen Design sind fast alle
    Punkte Kandidaten, eine Schleife darueber dauerte dort ueber 20 s.
    """
    a = np.asarray(img).astype(np.int16).mean(2)
    dark = a < 60
    s = _boxsum(dark, size)
    h, w = a.shape
    ys, xs = np.nonzero(s >= 0.55 * size * size)
    keep = (ys % 3 == 0) & (xs % 3 == 0)  # jedes dritte Raster genuegt bei 27 px Radius
    ys, xs = ys[keep], xs[keep]
    if len(ys) == 0:
        return []
    cx, cy = xs + size // 2, ys + size // 2
    ang = np.linspace(0, 2 * np.pi, 32, endpoint=False)

    def ring(px, py, r):
        qx = np.clip((px[:, None] + r * np.cos(ang)).astype(int), 0, w - 1)
        qy = np.clip((py[:, None] + r * np.sin(ang)).astype(int), 0, h - 1)
        return a[qy, qx]

    ok = ((ring(cx, cy, outer) > 150).mean(1) >= 0.6) & ((ring(cx, cy, inner) < 60).mean(1) >= 0.8)
    found = []
    for i in np.argsort(-s[ys[ok], xs[ok]]):
        x, y = cx[ok][i], cy[ok][i]
        if any(np.hypot(x - fx, y - fy) < 45 for fx, fy in found):
            continue
        y0, x0 = max(y - 30, 0), max(x - 30, 0)
        wy, wx = np.nonzero(dark[y0: y + 31, x0: x + 31])
        found.append((x0 + wx.mean(), y0 + wy.mean()))  # Schwerpunkt der dunklen Flaeche
    return sorted((int(round(x)), int(round(y))) for x, y in found)


def still(a, b, box):
    """Steht der Text im Kasten (x, y, breite, hoehe) in beiden Bildern still? Nur diese Stelle zaehlt: Anderswo darf
    sich etwas bewegen, und noch einmal zu lesen ist langsam und fasst Zeilen manchmal anders zusammen.

    Gemessen an den Punkten der Schrift selbst, sonst fiele ein kurzes Wort neben der leeren Flaeche nicht auf."""
    x, y, w, h = box
    box = (max(int(x) - 3, 0), max(int(y) - 3, 0), min(int(x + w) + 4, a.width), min(int(y + h) + 4, a.height))
    p, q = (np.asarray(i.crop(box)).astype(np.int16) for i in (a, b))
    if p.shape != q.shape or not p.size:
        return False
    ink = (np.abs(p - np.median(p, axis=(0, 1))).max(2) > 25).sum()
    return bool((np.abs(p - q).max(2) > 25).sum() <= 0.1 * ink)


def look(box=None):
    img = fresh()
    rows = [f"t {x + w / 2:.0f},{y + h / 2:.0f} {t}" for x, y, w, h, t in ocr(img, box)]
    sub = img.crop(box) if box else img
    ox, oy = (box[0], box[1]) if box else (0, 0)
    rows += [f"b {x + ox},{y + oy}" for x, y in dark_buttons(sub)]
    return rows


FUZZY_MIN_LEN = 8  # kurze Woerter nur exakt: "Senden" soll nicht "Gesendet" treffen


def similarity(text, line):
    """Wie gut passt text zu line? 3 ganze Zeile, 2 ganzes Wort, 1.5 Teilstring, sonst 0..1 unscharf.

    Die OCR liest rot unterstrichene Woerter und den blinkenden Textcursor oft falsch;
    exakte Teilstrings wuerden dann fehlen, obwohl der Text dasteht.
    """
    from difflib import SequenceMatcher

    t, line = " ".join(text.lower().split()), " ".join(line.lower().split())
    if not t or not line:
        return 0.0  # leerer Suchtext soll nicht die erste Zeile treffen
    if t == line:
        return 3.0
    if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", line):
        return 2.0
    if t in line:
        return 1.5
    n = len(t)
    if n < FUZZY_MIN_LEN:
        return 0.0
    starts = range(0, max(len(line) - n, 0) + 1)
    return max(SequenceMatcher(None, t, line[i: i + n]).ratio() for i in starts)


def find_text(text, lines, min_ratio=0.8):
    """Mitte der am besten passenden Zeile."""
    box = find_box(text, lines, min_ratio)
    return box and (box[0] + box[2] / 2, box[1] + box[3] / 2)


def find_box(text, lines, min_ratio=0.8):
    """Kasten der am besten passenden Zeile; ganze Zeilen und Woerter vor Teilstrings vor unscharfen Treffern."""
    best, where = 0.0, None
    for x, y, w, h, line in lines:
        r = similarity(text, line)
        if r > best:
            best, where = r, (x, y, w, h)
    return where if best >= min_ratio else None


# ---------- Bewegen ----------

def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        # Bildpunkte pro Mauseinheit [[dx/mx, dx/my], [dy/mx, dy/my]]. Liegt das iPhone quer, sind die Achsen gedreht.
        return {"M": [[0.87, 0.0], [0.0, 0.87]]}


_memory = {}
SCALES = ("M", "fast", "coarse", "fast_guess", "touch")


def resume():
    """Zustand fuer den naechsten Aufruf im selben Programm: gespeicherte Werte und was seither bekannt ist.

    Die Lage des Zeigers gilt nur als Vermutung, die erste Fahrt prueft sie. Hat ein anderes Programm die
    Massstaebe geaendert, sind sie nicht mehr bestaetigt."""
    st = load_state()
    if _memory.get("scales") == {k: st.get(k) for k in SCALES}:
        st.update(_memory["st"])
        if "_pos" in st:
            pos, t = st["_pos"]
            st["_pos"] = (pos, min(t, time.time() - REMEMBER))
    return st


def pause(st):
    save_state(st)
    _memory["st"] = {k: v for k, v in st.items() if k.startswith("_")}
    _memory["scales"] = {k: load_state().get(k) for k in SCALES}


def save_state(st):
    # Schluessel mit "_" gelten nur im laufenden Prozess, etwa die Lage des Zeigers.
    STATE_FILE.write_text(json.dumps({k: v for k, v in st.items() if not k.startswith("_")}))


def to_units(M, sx, sy):
    (a, b), (c, d) = M
    det = a * d - b * c
    if abs(det) < 1e-3:
        raise SystemExit("MATRIX_UNGUELTIG .screen_state.json loeschen und screen.py calib")
    return (d * sx - b * sy) / det, (-c * sx + a * sy) / det


LAG = 0.7  # s; so lange zeigt das Spiegelbild nach einer Eingabe noch den alten Stand (gemessen: bis 0.59)
_sent = 0.0
_queue = 0.0  # bis dann ist das iPhone mit den schon gesendeten Mausberichten beschaeftigt


def send(msg):
    """Befehl an hid_peripheral.py; ein Fehler bricht ab, statt still weiterzulaufen."""
    global _sent
    if msg["cmd"] not in ("move", "status") and _queue - time.time() < 5:
        time.sleep(max(0.0, _queue - time.time()))  # sonst kaemen Druecken und Loslassen fast gleichzeitig an
    r = hid_ctl.send(msg)
    if not r.get("ok"):
        raise SystemExit(f"BLUETOOTH_FEHLER {r.get('fehler', '')}")
    if msg["cmd"] != "status":
        _sent = time.time()
    return r


def fresh():
    """Bild, das alle bisherigen Eingaben schon zeigt."""
    time.sleep(max(0.0, _sent + LAG - time.time()))
    return grab()


PACE = 0.016  # s je Bericht: so schnell nimmt das iPhone Mausberichte an (gemessen, Bluetooth-Takt 15 ms)


def move(dx, dy, step=8, delay=0.0):
    """delay: Pause zwischen den Schritten. Der Weg haengt nur von der Schrittweite ab, nicht vom Tempo.

    Ohne Pause ist der Befehl fertig, bevor das iPhone alle Berichte hat; _sent gilt ab dem letzten."""
    global _sent, _queue
    if dx or dy:
        now = time.time()
        start = _queue if now < _queue < now + 5 else now
        send({"cmd": "move", "dx": int(dx), "dy": int(dy), "step": step, "delay": delay})
        _queue = start + math.ceil(max(abs(int(dx)), abs(int(dy))) / step) * PACE
        _sent = max(_sent, _queue)


FAR = 40            # px; darunter lohnt sich die schnelle Fahrt nicht
SLOW = 0.87         # Bildpunkte pro Mauseinheit in kleinen Schritten, bei demselben Zeigertempo wie FAST
FAST = 1.05         # Startwert: Bildpunkte pro Mauseinheit bei schneller Fahrt, haengt vom Zeigertempo in iOS ab
FAST_ERROR = 0.01   # gemessen an 40 Fahrten in alle Richtungen: hoechstens 0.9 %


def fast_matrix(st):
    """Achsen von M mit dem eigenen Massstab der schnellen Fahrt. M selbst folgt den kurzen Korrekturen und
    schwankt neben Knoepfen, an denen iOS den Zeiger festhaelt.

    Die Achsen koennen nur um Vielfache von 90 Grad gedreht sein, je nach Lage des iPhones. Eine schraeg
    gemessene Matrix fuehrte auf langen Wegen weit am Ziel vorbei."""
    (a, b), (c, d) = st["M"]
    if abs(a) + abs(d) >= abs(b) + abs(c):
        axes = [[np.copysign(1, a), 0.0], [0.0, np.copysign(1, d)]]
    else:
        axes = [[0.0, np.copysign(1, b)], [np.copysign(1, c), 0.0]]
    return np.array(axes) * st.get("fast", FAST)


def _off_edge(p, img, margin=20):
    return margin < p[0] < img.width - margin and margin < p[1] < img.height - margin


COARSE = 1.84       # wie FAST, aber mit 45 Einheiten je Schritt: gemessen 1.82 bis 1.85, egal wie weit und wohin
STRAIGHT, DIAGONAL = 45, 32  # Einheiten je Schritt und Achse; schraeg ergibt 32 dasselbe Tempo wie 45 gerade


def coarse_steps(st, ex, ey):
    """Weiter Weg in vollen grossen Schritten: ([(ux, uy, schritt)], Weg in px). Der Rest bleibt fast_move.

    Nur volle Schritte, denn ein angebrochener haette ein anderes Tempo und damit einen anderen Massstab.
    """
    g = st.get("coarse", st.get("fast", FAST) * COARSE / FAST)
    axes = fast_matrix(st) / st.get("fast", FAST)  # nur Lage und Vorzeichen der Achsen
    v = np.linalg.solve(axes, [ex, ey]) / g
    way = np.sign(v) * (np.abs(v).min() // DIAGONAL) * DIAGONAL
    parts, rest = [(way[0], way[1], DIAGONAL)], v - way
    k = int(np.argmax(np.abs(rest)))
    line = np.zeros(2)
    line[k] = np.sign(rest[k]) * (abs(rest[k]) // STRAIGHT) * STRAIGHT
    parts.append((line[0], line[1], STRAIGHT))
    return [(int(x), int(y), s) for x, y, s in parts if x or y], axes @ (way + line) * g


def learn_fast(st, scale, dist, key="fast"):
    """Neuen Massstab erst glauben, wenn er zum bisherigen oder zur vorigen Messung passt; ein einzelner
    Fehlgriff der Bildsuche bliebe sonst haengen und jede weitere Fahrt ginge daneben.

    Erst zwei Ausreisser hintereinander schalten die Fahrt ohne Hinsehen ab (_sure).
    key: "fast" oder "coarse", je nach Schrittweite.
    """
    sure, seen, odd = ("_sure", "_seen_fast", "_odd") if key == "fast" else ("_sure_coarse", "_seen_coarse", "_odd_coarse")
    start = st.get("fast", FAST) * (1.0 if key == "fast" else COARSE / FAST)
    tol = (0.02 + 5 / dist) * scale  # 5 px: Ablesefehler und Einrasten am Ende der Strecke
    for known in (st.get(key, start), st.get(seen, 0.0)):
        if abs(scale - known) < tol:
            st[key], st[sure], st[odd] = float(scale + known) / 2, True, 0
            st["_tol_" + key] = max(FAST_ERROR, 5 / dist)  # eine kurze Messfahrt bestaetigt den Massstab nur grob
            if key == "fast":
                st["fast_guess"] = False
            break
    else:
        st[odd] = st.get(odd, 0) + 1
        st[sure] = st.get(sure, False) and st[odd] < 2
    st[seen] = float(scale)


def doubt(st, jump, rest):
    """Moegliche Abweichung einer Fahrt in px: grosse Schritte und Rest je nach Guete ihrer Messung."""
    return st.get("_tol_coarse", 0.03) * float(np.hypot(*jump)) + st.get("_tol_fast", 0.03) * float(np.hypot(*rest))


def is_sure(st, coarse):
    """Stimmt der Massstab fuer diese Fahrt nachweislich? Auch eine weite Fahrt endet mit einem kurzen Stueck,
    darum muss immer auch der kleine Massstab stimmen. Er gilt als bestaetigt, wenn er selbst gemessen wurde
    oder zum grossen passt wie erwartet; bei anderem Zeigertempo in iOS ist das Verhaeltnis anders."""
    fits = not st.get("fast_guess") and abs(st.get("coarse", 0.0) / (st.get("fast", FAST) * COARSE / FAST) - 1) < 0.03
    small = st.get("_sure") or st.get("_sure_coarse") and fits
    return bool(small and (not coarse or st.get("_sure_coarse")))


def fast_move(ux, uy, delay=0.0):
    """Weite Strecke in grossen Schritten. iOS beschleunigt nach dem Tempo, nicht nach dem Weg: Schraeg mit
    14 und gerade mit 20 Einheiten ergeben fast dasselbe Tempo, also denselben Massstab fuer die ganze Fahrt."""
    d = min(abs(ux), abs(uy))
    dx, dy = int(np.sign(ux)) * d, int(np.sign(uy)) * d
    move(dx, dy, step=14, delay=delay)
    move(ux - dx, uy - dy, step=20, delay=delay)


def drive(far, ux, uy):
    """Zuerst die grossen Schritte, dann der Rest."""
    for dx, dy, step in far:
        move(dx, dy, step=step)
    fast_move(ux, uy)


def click():
    send({"cmd": "click", "button": "left", "double": False})


def _scale_clamped(M, f):
    M = np.array(M) * f
    k = np.sqrt(abs(np.linalg.det(M)))
    if k > 0:
        M *= min(max(k, 0.5), 4.0) / k  # Bildpunkte pro Mauseinheit in vernuenftigen Grenzen halten
    return M.tolist()


class CalibrationError(Exception):
    pass


def calibrate(st, units=40):
    """Achsen messen: je eine Bewegung in Maus-X und Maus-Y, Wirkung im Bild ablesen.

    Steht der Zeiger am Rand, bewegt sich eine Richtung nicht; dann wird die Gegenrichtung gemessen.
    """
    cols, q = [], None
    for vx, vy in ((1, 0), (0, 1)):
        for sign in (1, -1):
            A = fresh()
            move(sign * vx * units, sign * vy * units)
            B = fresh()
            p, q2 = diff_find(B, A), diff_find(A, B)  # alte und neue Lage
            if p is not None and q2 is not None and np.hypot(q2[0] - p[0], q2[1] - p[1]) > 8:
                cols.append(((q2[0] - p[0]) / (sign * units), (q2[1] - p[1]) / (sign * units)))
                q = q2
                break
        else:
            raise CalibrationError("EINMESSEN_FEHLGESCHLAGEN zeiger auf hellen Grund stellen")
    M = [[cols[0][0], cols[1][0]], [cols[0][1], cols[1][1]]]
    if abs(np.linalg.det(M)) < 0.1:
        raise CalibrationError("EINMESSEN_FEHLGESCHLAGEN achsen nicht unterscheidbar")
    (a, b), (la, lb) = cols, (np.hypot(*cols[0]), np.hypot(*cols[1]))
    if abs(np.dot(a, b)) > 0.25 * la * lb or max(la, lb) > 1.4 * min(la, lb):
        # Der Zeiger ist unterwegs auf einem Knopf eingerastet.
        raise CalibrationError("EINMESSEN_FEHLGESCHLAGEN achsen schief, zeiger auf freie Flaeche stellen")
    st["M"] = M
    st["fast"] = float((la + lb) / 2) * FAST / SLOW
    st["_sure"], st["_seen_fast"] = False, 0.0
    st.pop("coarse", None)
    st["_sure_coarse"], st["_seen_coarse"] = False, 0.0
    return q


EARLY = 0.4  # s; frueher zeigt das Spiegelbild die Bewegung nie (gemessen: ab 0.36)


def settle(A, polls=4, want=None, near=4.0):
    """Nach einer Bewegung warten, bis der Zeiger im Spiegelbild steht: (Bild, Lage oder None).

    want: erwartete Lage. Steht der Zeiger hoechstens near daneben 0.12 s still, ist er angekommen, ohne LAG abzuwarten.

    Vorher sagt ein Bild nichts: Der Zeiger scheint unterwegs still zu stehen, weil das Spiegelbild
    nur etwa zehnmal pro Sekunde wechselt. Danach muessen zwei verschiedene Bilder uebereinstimmen.
    """
    if want is not None:
        time.sleep(max(0.0, _sent + EARLY - time.time()))
        since = at = None
        while time.time() < _sent + LAG:
            B = grab()
            p = diff_find(A, B)
            if not p or np.hypot(p[0] - want[0], p[1] - want[1]) > near:
                since = None
            elif since is None or np.hypot(p[0] - at[0], p[1] - at[1]) > 1.5:
                since, at = time.time(), p
            elif time.time() - since >= 0.12:
                return B, p
            time.sleep(0.03)
    B = fresh()
    p = diff_find(A, B)
    for _ in range(polls):
        if p is None:
            break  # der Zeiger ist unsichtbar oder steht
        last = p
        time.sleep(0.12)
        B = grab()
        p = diff_find(A, B)
        if p and np.hypot(p[0] - last[0], p[1] - last[1]) < 2:
            break
    return B, p


REMEMBER = 15.0  # s
FORGET = 900.0    # s; bis dahin ist die alte Lage noch eine gute Vermutung, die eine Fahrt lang geprueft wird


def remember(st, pos, err=2.0):
    """err: moegliche Abweichung in px; ohne Nachmessen waechst sie mit jeder Fahrt.

    Ziele duerfen etwas ausserhalb des Bildes liegen, der Zeiger bleibt aber am Rand stehen."""
    x, y = min(max(float(pos[0]), 0.0), WIDTH - 1.0), min(max(float(pos[1]), 0.0), SCREEN_H - 1.0)
    pos = Pos(x, y, *pos[2:])
    st["_pos"], st["_err"] = (pos, time.time()), float(err)
    return pos


def recall(st, limit=REMEMBER):
    """Letzte Lage des Zeigers aus diesem Prozess. Nur die Maus bewegt ihn, also steht er noch dort."""
    pos, t = st.get("_pos", (None, 0.0))
    return pos if pos and time.time() - t < limit else None


def locate(st):
    """Zeiger kurz anstossen und im Bildvergleich finden; sonst in die Ecke oben links schieben."""
    for sx in (30, -30):  # weiter als POINTER, sonst ueberlappen alte und neue Lage
        A = fresh()
        ux, uy = to_units(st["M"], sx, 0)
        move(round(ux), round(uy))
        _, p = settle(A)
        if p:
            return Pos(*p)
    # Unsichtbar, etwa auf einem dunklen Foto: in der Ecke ist die Lage bekannt.
    ux, uy = to_units(st["M"], -1, -1)
    k = 120 / max(abs(ux), abs(uy))
    for _ in range(12):
        move(round(ux * k), round(uy * k), 120)
        time.sleep(0.05)
    time.sleep(0.4)
    return Pos(4.0, 4.0, False)


SNAP_TOL = 14  # so weit zieht iOS den Zeiger auf die Mitte eines Knopfs


def goto(tx, ty, st, pos=None, tol=6, tries=8, approach=True):
    pos, st["_guess"] = Pos(*pos) if pos else recall(st), False
    if pos:
        err, dist = st.get("_err", 2.0), np.hypot(tx - pos[0], ty - pos[1])
        if dist <= FAR and err > 2.0 and err + dist > tol:
            pos = None  # nach blinden Fahrten zu ungenau fuer ein Ziel gleich daneben
    guess = False
    if pos is None:
        pos = recall(st, FORGET)
        # Nach einer Pause der Lage nicht blind trauen, aber auch nicht neu suchen: Die erste Fahrt zeigt, ob sie stimmt.
        guess = bool(pos and pos.measured and np.hypot(tx - pos[0], ty - pos[1]) > FAR)
        if not guess:
            pos, st["_err"] = locate(st), 2.0
    seen, calibrated, misses, held, A = pos.measured and not guess, False, 0, 0, None
    for _ in range(tries + 1):
        ex, ey = tx - pos[0], ty - pos[1]
        if not guess and abs(ex) <= tol and abs(ey) <= tol:
            break
        dist = np.hypot(ex, ey)
        fast = dist > FAR
        M = fast_matrix(st) if fast else np.array(st["M"])
        # Ist der kleine Massstab nur geschaetzt, faehrt er klein, um ihn zu messen.
        big = fast and not st.get("fast_guess") and (not st.get("_sure_coarse") or is_sure(st, True))
        far, jump = coarse_steps(st, ex, ey) if big else ([], np.zeros(2))
        ux, uy = (round(v) for v in to_units(M.tolist(), ex - jump[0], ey - jump[1]))
        risk = st.get("_err", 99.0) + doubt(st, jump, (ex - jump[0], ey - jump[1]))
        if fast and seen and is_sure(st, far) and risk <= tol:
            # Lage und Massstab sind bekannt: hinfahren, ohne auf das Spiegelbild zu warten. Der Klick danach
            # kommt am iPhone in der richtigen Reihenfolge an.
            drive(far, ux, uy)
            return remember(st, Pos(float(tx), float(ty)), risk)
        if A is None:
            A = fresh()
        if fast:
            drive(far, ux, uy)
        else:
            move(ux, uy)
        st["_err"] = 2.0
        pred = jump + M @ np.array([ux, uy])
        # Das Bild danach ist der Vergleich fuer die naechste Korrektur.
        A, new = settle(A, want=(pos[0] + pred[0], pos[1] + pred[1]) if seen or guess else None, near=max(4.0, FAST_ERROR * dist))
        if guess:
            guess = False
            if new is None:
                pos, A = locate(st), None
                seen = pos.measured
                continue
        near = abs(tx - pos[0]) <= SNAP_TOL and abs(ty - pos[1]) <= SNAP_TOL
        if new is None and seen and near:
            # Kein Unterschied nach einem kurzen Weg neben dem Ziel: Entweder haelt iOS den Zeiger auf dem Knopf
            # oder er ist auf dunklem Grund verschwunden. Noch ein Schubs schoebe ihn dort uebers Ziel hinaus.
            return remember(st, Pos(pos[0], pos[1], False), SNAP_TOL)
        if new is None:
            pos, seen = Pos(pos[0] + pred[0], pos[1] + pred[1], False), False
            continue
        got = np.array([new[0] - pos[0], new[1] - pos[1]])
        want = np.hypot(*pred)
        # iOS haelt den Zeiger auf einem Knopf fest: kurze Wege bewegen ihn dann nicht mehr.
        held = held + 1 if seen and want >= 2 and np.hypot(*got) < 3 else 0
        if seen and want > 30:
            # Falsche Richtung oder kaum Bewegung (Zeiger klemmt am Rand) zaehlt als Fehlgriff.
            cos = float(pred @ got) / (want * np.hypot(*got)) if np.hypot(*got) > 10 else -1.0
            if np.hypot(*got) < 0.5 * want and not _off_edge(new, A):
                cos = -1.0  # am Rand entlang gerutscht: Die Richtung stimmt nur zufaellig
            misses = misses + 1 if cos < 0.7 else 0
            if misses:
                st["_sure"] = st["_sure_coarse"] = False  # Achsen oder Lage stimmen nicht: vorerst jede Fahrt nachmessen
            if misses >= 2 and not calibrated:
                # Zweimal falsche Richtung: Das iPhone wurde wohl gedreht. Achsen neu messen.
                # Ein einzelner Ausreisser (etwa ein Bildwechsel) loest das noch nicht aus.
                calibrated, A = True, None
                try:
                    new = calibrate(st)
                except CalibrationError:
                    pass  # auf Tasten oder Fotos misslingt das Einmessen: mit der alten Matrix weiter
            elif cos >= 0.7:
                # Massstab nachfuehren: iOS beschleunigt je nach Weg unterschiedlich.
                ratio = np.hypot(*got) / want
                f = min(max(ratio, 0.6), 1.6)
                if not fast:
                    st["M"] = _scale_clamped(st["M"], 0.5 + 0.5 * f)
                elif want > 100 and cos > 0.98 and _off_edge(new, A):
                    # Auf kurzen Wegen verfaelscht das Einrasten auf Knoepfen die Messung, am Rand das Anstossen.
                    # Ungekuerzt weitergeben: Zwei gekuerzte Werte saehen aus wie zwei gleiche Messungen.
                    if far:
                        # Nur der Teil in grossen Schritten zaehlt fuer deren Massstab.
                        along, part = float(pred @ got) / want, float(pred @ jump) / want
                        g = st.get("coarse", st.get("fast", FAST) * COARSE / FAST)
                        if st.get("_sure") or abs(ratio - 1) < 0.03:
                            learn_fast(st, g * (along - want + part) / part, part, "coarse")
                        else:
                            # Anderes Zeigertempo in iOS: vorerst beide Massstaebe gleich anpassen. Das ist nur
                            # geschaetzt; die naechsten Fahrten messen zuerst den kleinen allein, dann den grossen.
                            st["coarse"], st["fast"] = float(g * ratio), float(st.get("fast", FAST) * ratio)
                            st["_sure_coarse"], st["fast_guess"] = False, True
                    else:
                        learn_fast(st, st.get("fast", FAST) * ratio, want)
        seen = True
        pos = Pos(new[0], new[1])
        if held >= 2 and abs(tx - pos[0]) <= SNAP_TOL and abs(ty - pos[1]) <= SNAP_TOL:
            break  # Der Zeiger sitzt auf dem Knopf unter dem Ziel; ein Klick trifft ihn.
    else:
        # Naeher als SNAP_TOL heran, aber nicht genauer: iOS zieht den Zeiger auf einen Knopf und
        # zeigt dessen Hervorhebung, die leicht wandert. Ein Klick trifft dann diesen Knopf.
        if abs(tx - pos[0]) > max(tol, SNAP_TOL) or abs(ty - pos[1]) > max(tol, SNAP_TOL):
            raise SystemExit(f"NICHT_ERREICHT ziel={tx:.0f},{ty:.0f} zeiger={pos[0]:.0f},{pos[1]:.0f}")
    if seen or not approach:
        return remember(st, Pos(pos[0], pos[1], seen), st.get("_err", 2.0))
    # Auf dunklen Knoepfen ist der Zeiger unsichtbar und die Lage nur geschaetzt.
    # Daher neben dem Ziel auf hellem Grund pruefen und den letzten kurzen Weg blind fahren.
    ax = tx - 45 if tx > 60 else tx + 45
    pos = goto(ax, ty, st, pos, tol, tries, approach=False)
    st["_guess"] = not pos.measured  # auch daneben nie gesehen: Die Antwort sagt das dem Agenten
    ux, uy = to_units(st["M"], tx - pos[0], ty - pos[1])
    move(round(ux), round(uy))
    time.sleep(0.3)
    return remember(st, Pos(float(tx), float(ty), False))


def report(p, st, word="zeiger"):
    """Antwortzeile mit der Lage; "geschaetzt" heisst, der Zeiger war auf dem Weg nie zu sehen."""
    return f"{word} {p[0]:.0f},{p[1]:.0f}" + (" geschaetzt" if st.get("_guess") else "")


BUTTON_TOL = 16  # runder Knopf hat ~27 px Radius; der Zeiger wird an seinem Rand nach aussen verschoben gesehen


def near_dark_button(x, y, img=None):
    """Liegt (x, y) auf einem runden dunklen Knopf? Dort darf der Klick weiter von der Mitte weg sein."""
    img, r = img or grab(), 80  # nur die Umgebung absuchen: 2 ms statt 150 ms fuer das ganze Bild
    x0, y0 = max(int(x) - r, 0), max(int(y) - r, 0)
    if x0 >= img.width or y0 >= img.height:
        return False
    part = img.crop((x0, y0, min(int(x) + r, img.width), min(int(y) + r, img.height)))
    return any(np.hypot(x0 + bx - x, y0 + by - y) < 12 for bx, by in dark_buttons(part))


def to_touch(x, y):
    """Spiegelbild-Punkt in Touch-Einheiten; der Touchscreen deckt das ganze Bild ab."""
    if not (-2 <= x <= WIDTH + 2 and -2 <= y <= SCREEN_H + 2):
        raise SystemExit(f"AUSSERHALB {x:.0f},{y:.0f} (Bild {WIDTH}x{SCREEN_H:.0f})")
    ux = min(max(x / WIDTH, 0.0), 1.0) * TOUCH_MAX
    uy = min(max(y / SCREEN_H, 0.0), 1.0) * TOUCH_MAX
    return round(ux), round(uy)


def touch(x, y, hold=0.05):
    ux, uy = to_touch(x, y)
    send({"cmd": "touch", "x": ux, "y": uy, "hold": hold})


def hold(x, y, seconds, st):
    st["_guess"] = False
    if st.get("touch"):
        touch(x, y, seconds)
        return Pos(float(x), float(y), False)
    pos = goto(x, y, st)
    send({"cmd": "down", "button": "left"})
    try:
        time.sleep(seconds)
    finally:
        send({"cmd": "up", "button": "left"})
    return pos


def swipe(x1, y1, x2, y2, ms, st):
    if st.get("touch"):
        (a, b), (c, d) = to_touch(x1, y1), to_touch(x2, y2)
        send({"cmd": "swipe", "x1": a, "y1": b, "x2": c, "y2": d, "ms": ms})
    else:
        # Mit AssistiveTouch wirkt Ziehen bei gedrueckter Taste wie ein Finger, der wischt.
        # Der Startpunkt muss nicht genau sein: 30 px Abweichung aendern die Geste nicht.
        start = goto(x1, y1, st, tol=30)
        M = fast_matrix(st)
        ux, uy = (round(v) for v in to_units(M.tolist(), x2 - x1, y2 - y1))
        send({"cmd": "down", "button": "left"})
        try:
            fast_move(ux, uy, delay=0.012)  # das Tempo bestimmt, wie weit iOS nachscrollt
        finally:
            send({"cmd": "up", "button": "left"})
        end = np.array(start[:2]) + M @ np.array([ux, uy])
        remember(st, Pos(float(end[0]), float(end[1]), start.measured),
                 st.get("_err", 2.0) + doubt(st, (0, 0), (x2 - x1, y2 - y1)))
    time.sleep(0.3)  # iOS scrollt nach dem Loslassen noch nach


TAP_TOL = 12  # Knoepfe und Zeilen sind in iOS mindestens 44 pt hoch, also 51 px: 12 px Abweichung trifft sicher


def tap(points, st, pos=None, tol=TAP_TOL):
    if st.get("touch"):
        # Ohne Zeiger kein Suchen und kein Nachregeln: ein Bericht pro Tipp.
        for x, y in points:
            touch(x, y)
            time.sleep(0.25)
        return Pos(float(points[-1][0]), float(points[-1][1]), False)
    guess = False
    for x, y in points:
        t = max(tol, BUTTON_TOL) if near_dark_button(x, y) else tol
        pos = goto(x, y, st, pos, t)
        guess = guess or st["_guess"]
        click()
        time.sleep(0.2)
    st["_guess"] = guess
    return pos


# ---------- Text ----------

def split_text(text, skipped):
    """Text in Stuecke fuer die Bluetooth-Tastatur und einzelne Zeichen fuer die Bildschirmtastatur teilen."""
    parts, cur = [], ""
    for ch in text:
        if ch in skipped:
            if cur:
                parts.append(("tastatur", cur))
                cur = ""
            parts.append(("bildschirm", ch))
        else:
            cur += ch
    if cur:
        parts.append(("tastatur", cur))
    return parts


def on_number_layer(img):
    a = np.asarray(img).astype(np.int16)
    (px, py), (bx, by) = LAYER_PROBE, LAYER_BACKGROUND
    return abs(a[py - 1: py + 2, px - 1: px + 2].mean() - a[by - 1: by + 2, bx - 1: bx + 2].mean()) > 20


KEYBOARD_PROBE_BOX = (0, 930, 140, 990)  # Taste "123" (oder "ABC" auf der Zahlenebene) und Emoji-Taste


def keyboard_open(img=None):
    return any(re.search(r"123|abc", t.lower()) for *_, t in ocr(img, KEYBOARD_PROBE_BOX))


def type_text(text, st):
    from keymap import text_to_frames

    layout = send({"cmd": "status"}).get("layout", "ch")
    _, skipped = text_to_frames(text, layout)
    missing = [c for c in skipped if c not in SYMBOLS_123]
    if missing:
        raise SystemExit(f"NICHT_EINGEBBAR {''.join(missing)!r}")
    pos, checked = None, False
    for kind, part in split_text(text, set(skipped)):
        if kind == "tastatur":
            # In Stuecken senden: jede Feststelltaste kostet 0.4 s, der Client wartet hoechstens 60 s.
            for i in range(0, len(part), 40):
                send({"cmd": "type", "text": part[i: i + 40]})
            continue
        time.sleep(0.4)
        if not checked:
            # Ohne offene Bildschirmtastatur wuerden die Klicks im App-Inhalt landen.
            if not keyboard_open():
                raise SystemExit("TASTATUR_ZU Eingabefeld antippen, dann erneut")
            checked = True
        if not on_number_layer(fresh()):
            pos = tap([KEY_123], st, pos)
            time.sleep(0.3)
            if not on_number_layer(fresh()):
                raise SystemExit("ZAHLENEBENE_NICHT_GEFUNDEN")
        pos = tap([SYMBOLS_123[part]], st, pos)


# ---------- Kommandozeile ----------

MAX_WAIT = 60.0  # s; der MCP-Server hat nur einen Faden, laengeres Warten blockiert ihn
RAW_COMMANDS = {"text", "find", "tapt", "expect", "key"}  # in run: Rest des Schritts unveraendert uebernehmen
# Erlaubte Anzahl Argumente und ob sie Zahlen sind. None: beliebig viele, mindestens eines.
ARGS = {
    "look": ((0, 4), True), "read": ((4,), True), "where": ((0,), True), "calib": ((0,), True),
    "goto": ((2,), True), "wait": ((1,), True), "click": ((0,), True), "shot": ((1, 5), False),
    "find": (None, False), "tapt": (None, False), "expect": (None, False), "text": (None, False),
    "key": (None, False), "mode": ((0, 1), False), "home": ((0,), True), "scroll": ((1,), True), "hold": ((2, 3), True), "swipe": ((4, 5), True),
}
MAX_HOLD, MAX_SWIPE_MS = 2.0, 3000.0  # wie die Grenzen in hid_peripheral.py
MAX_SCROLL = 20
POINT_COMMANDS = {"goto", "tap", "hold", "swipe"}  # Argumente sind Punkte x y im Spiegelbild
MARGIN = 50  # px; etwas ausserhalb ist erlaubt, weit ausserhalb waere ein Tippfehler


def check_args(c, a):
    if c == "tap":
        ok = len(a) >= 2 and len(a) % 2 == 0
        numeric = True
    elif c in ARGS:
        counts, numeric = ARGS[c]
        ok = len(a) >= 1 if counts is None else len(a) in counts
    else:
        return "UNBEKANNT"
    if not ok:
        return f"ARGUMENTE {len(a)}"
    if numeric:
        try:
            nums = [float(v) for v in a]
        except ValueError:
            return "KEINE_ZAHL"
        if not all(math.isfinite(v) for v in nums):
            return "KEINE_ZAHL"
        if c == "wait" and nums[0] > MAX_WAIT:
            return f"ZU_LANG hoechstens {MAX_WAIT:.0f} s"
        if c == "hold" and len(nums) == 3 and not 0 <= nums[2] <= MAX_HOLD:
            return f"BEREICH 0 bis {MAX_HOLD:.0f} s"
        if c == "swipe" and len(nums) == 5 and not 0 < nums[4] <= MAX_SWIPE_MS:
            return f"BEREICH 1 bis {MAX_SWIPE_MS:.0f} ms"
        if c == "scroll" and abs(nums[0]) > MAX_SCROLL:
            return f"BEREICH -{MAX_SCROLL} bis {MAX_SCROLL}"
        if c in POINT_COMMANDS:
            pts = nums[:4] if c == "swipe" else nums[:2] if c == "hold" else nums
            for x, y in zip(pts[::2], pts[1::2]):
                if not (-MARGIN <= x <= WIDTH + MARGIN and -MARGIN <= y <= SCREEN_H + MARGIN):
                    return f"AUSSERHALB {x:.0f},{y:.0f}"
    if c == "mode" and a and a[0] not in ("touch", "mouse"):
        return "MODUS touch oder mouse"
    if c == "expect":
        m = re.search(r"\s+t=(\d+(?:\.\d+)?)$", a[0])
        if m and float(m.group(1)) > MAX_WAIT:
            return f"ZU_LANG hoechstens {MAX_WAIT:.0f} s"
    if c == "key":
        from keymap import combo_to_report

        for combo in a[0].split():
            try:
                combo_to_report(combo)
            except (KeyError, ValueError):
                return f"TASTE_UNBEKANNT {combo}"
    return None


def parse_steps(spec, blocked=frozenset()):
    """'tap 1 2; text Wie geht's?' -> [("tap", ["1", "2"]), ("text", ["Wie geht's?"])].

    Alle Schritte werden geprueft, bevor der erste laeuft: Befehl, Anzahl und Art der Argumente.
    Schritte trennen ";" und Zeilenumbrueche; ein Zeilenumbruch im Text wuerde sonst als Enter
    getippt und in einer Chat-App die Nachricht absenden. Ein Semikolon im Text schreibt sich "\\;".
    """
    steps = []
    for i, raw in enumerate(p for p in re.split(r"(?<!\\);|\r?\n", spec) if p.strip()):
        parts = raw.replace("\\;", ";").strip().split(None, 1)
        c, rest = parts[0], (parts[1] if len(parts) > 1 else "")
        if c in blocked:
            raise SystemExit(f"schritt {i + 1} ({c}): GESPERRT")
        if c in RAW_COMMANDS:
            a = [rest] if rest else []
        else:
            try:
                a = shlex.split(rest)
            except ValueError as e:
                raise SystemExit(f"schritt {i + 1} ({c}): EINGABE {e}")
        problem = check_args(c, a)
        if problem:
            raise SystemExit(f"schritt {i + 1} ({c}): {problem}")
        steps.append((c, a))
    return steps


def execute(cmd, args, st, blocked=frozenset()):
    """Einen Befehl ausfuehren und die einzeilige Antwort liefern."""
    if cmd in blocked:
        raise SystemExit(f"GESPERRT {cmd}")
    if cmd == "look":
        return "\n".join(look(tuple(int(float(v)) for v in args[:4]) if len(args) >= 4 else None)) or "LEER"
    if cmd == "read":
        return " ".join(t for *_, t in ocr(box=tuple(int(float(v)) for v in args[:4]))) or "LEER"
    if cmd in ("find", "tapt"):
        p = find_text(" ".join(args), ocr())
        if p is None:
            raise SystemExit(f"NICHT_GEFUNDEN {' '.join(args)}")
        if cmd == "tapt":
            return report(tap([p], st), st, "").strip()
        return f"{p[0]:.0f},{p[1]:.0f}"
    if cmd == "where":
        p = remember(st, locate(st))
        st["_guess"] = not p.measured
        return report(p, st)
    if cmd == "calib":
        locate(st)
        try:
            p = calibrate(st)
        except CalibrationError as e:
            st.pop("_pos", None)  # die Messfahrten haben den Zeiger verschoben
            raise SystemExit(str(e))
        remember(st, Pos(*p))
        return f"zeiger {p[0]:.0f},{p[1]:.0f} matrix {np.round(st['M'], 2).tolist()}"
    if cmd == "goto":
        return report(goto(float(args[0]), float(args[1]), st), st)
    if cmd == "tap":
        nums = [float(v) for v in args]
        p = tap(list(zip(nums[::2], nums[1::2])), st)
        return f"tippt {p[0]:.0f},{p[1]:.0f}" if st.get("touch") else report(p, st)
    if cmd == "hold":
        nums = [float(v) for v in args]
        p = hold(nums[0], nums[1], nums[2] if len(nums) > 2 else 0.8, st)
        return report(p, st, "gehalten")
    if cmd == "swipe":
        nums = [float(v) for v in args]
        st["_guess"] = False
        swipe(*nums[:4], nums[4] if len(nums) > 4 else 300, st)
        return "start geschaetzt" if st["_guess"] else ""
    if cmd == "mode":
        if args:
            st["touch"] = args[0] == "touch"
        return "touch" if st.get("touch") else "mouse"
    if cmd == "text":
        type_text(" ".join(args), st)
        return "ok"
    if cmd == "wait":
        time.sleep(float(args[0]))
        return ""
    if cmd == "expect":
        # Warten, bis ein Text erscheint. Ersetzt den Kontroll-Screenshot nach einer Aktion.
        text, timeout = " ".join(args), 6.0
        m = re.search(r"\s+t=(\d+(?:\.\d+)?)$", text)
        if m:
            text, timeout = text[: m.start()], float(m.group(1))
        end, last, img, scale = time.time() + timeout, None, None, OCR_SCALE
        while True:
            try:
                old, img = img, fresh()
                if last and still(old, img, box):
                    return f"da {last[0]:.0f},{last[1]:.0f}"
                scale = QUICK_SCALE if scale == OCR_SCALE else OCR_SCALE  # klein verpasst selten Text, dann hilft gross
                lines = ocr(img, scale=scale)
            except SystemExit as e:  # Uebergang, etwa von einer App mit eigenem Bild zur Startseite
                if time.time() >= end or not str(e).startswith(("APP_BILD", "QUERFORMAT", "SPIEGELBILD_SCHWARZ")):
                    raise
                lines = []
            box = find_box(text, lines)
            p = box and (box[0] + box[2] / 2, box[1] + box[3] / 2)
            # Erst wenn der Text stillsteht: Sonst tippt der naechste Schritt mitten in die Animation einer neuen Seite.
            if p and (time.time() >= end or last and math.hypot(p[0] - last[0], p[1] - last[1]) < 4):
                return f"da {p[0]:.0f},{p[1]:.0f}"
            last = p
            if time.time() > end:
                seen = " | ".join(t for *_, t in lines[:6])
                raise SystemExit(f"NICHT_ERSCHIENEN {text} sichtbar: {seen}")
            time.sleep(0.15)
    if cmd == "click":
        # Klick an der aktuellen Stelle, etwa wenn goto knapp neben der Mitte eines grossen Knopfs stehen blieb.
        click()
        return ""
    if cmd == "scroll":
        n = int(float(args[0]))
        if n:
            send({"cmd": "scroll", "amount": n})
        return ""
    if cmd == "home":
        # cmd+h geht nicht, weil iOS die Sondertasten dieser Tastatur ignoriert.
        send({"cmd": "consumer", "usage": "home"})
        time.sleep(0.6)
        return ""
    if cmd == "key":
        send({"cmd": "key", "combo": " ".join(args)})
        return ""
    if cmd == "shot":
        img = fresh()
        if len(args) >= 5:
            img = img.crop(tuple(int(v) for v in args[1:5]))
        img.save(args[0])
        return f"{img.width}x{img.height}"
    if cmd == "run":
        # Mehrere Schritte in einem Aufruf: "tap 438 890; wait 1; text Hallo; read 40 470 460 560".
        # Spart Rundreisen; der erste Fehler bricht ab und nennt den Schritt.
        out = []
        for i, (c, a) in enumerate(parse_steps(" ".join(args), blocked | {"run"})):
            try:
                r = execute(c, a, st, blocked)
            except SystemExit as e:
                raise SystemExit(f"schritt {i + 1} ({c}): {e}")
            if r:
                out.append(r)
        return "\n".join(out)
    raise SystemExit(f"UNBEKANNT {cmd}")


def main(argv):
    if not argv:
        print(__doc__)
        return
    if argv[0] != "run":
        problem = check_args(argv[0], argv[1:])
        if problem:
            raise SystemExit(f"{argv[0]}: {problem}")
    st = load_state()
    try:
        print(execute(argv[0], argv[1:], st))
    finally:
        save_state(st)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
