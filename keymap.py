# SPDX-License-Identifier: FSL-1.1-MIT
"""Zeichen und Tastenkombinationen in HID-Tastatur-Reports umsetzen.

Das iPhone deutet die Tastencodes nach seiner eingestellten Hardware-Tastaturbelegung.
"ch" folgt der Apple-Belegung Schweizerdeutsch, "us" der US-Belegung.
"""

CTRL, SHIFT, ALT, CMD = 0x01, 0x02, 0x04, 0x08
MODS = {"ctrl": CTRL, "shift": SHIFT, "alt": ALT, "option": ALT, "opt": ALT, "cmd": CMD, "gui": CMD, "win": CMD}

NAMED = {
    "enter": 0x28, "return": 0x28, "esc": 0x29, "escape": 0x29, "backspace": 0x2A, "tab": 0x2B,
    "space": 0x2C, "capslock": 0x39, "delete": 0x4C, "home": 0x4A, "end": 0x4D, "pageup": 0x4B,
    "pagedown": 0x4E, "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52,
}
NAMED.update({f"f{i}": 0x3A + i - 1 for i in range(1, 13)})

LETTERS = {chr(ord("a") + i): 0x04 + i for i in range(26)}
DIGITS = {str((i + 1) % 10): 0x1E + i for i in range(10)}


def _base():
    m = {" ": (0x2C, 0), "\n": (0x28, 0), "\t": (0x2B, 0)}
    for d, c in DIGITS.items():
        m[d] = (c, 0)
    return m


def _us():
    m = _base()
    for ch, c in LETTERS.items():
        m[ch] = (c, 0)
        m[ch.upper()] = (c, SHIFT)
    for ch, d in zip("!@#$%^&*()", "1234567890"):
        m[ch] = (DIGITS[d], SHIFT)
    for plain, shifted, code in [
        ("-", "_", 0x2D), ("=", "+", 0x2E), ("[", "{", 0x2F), ("]", "}", 0x30), ("\\", "|", 0x31),
        (";", ":", 0x33), ("'", '"', 0x34), ("`", "~", 0x35), (",", "<", 0x36), (".", ">", 0x37), ("/", "?", 0x38),
    ]:
        m[plain] = (code, 0)
        m[shifted] = (code, SHIFT)
    return m


def _ch():
    m = _base()
    swap = {"y": "z", "z": "y"}
    for ch, c in LETTERS.items():
        code = LETTERS[swap.get(ch, ch)]
        m[ch] = (code, 0)
        m[ch.upper()] = (code, SHIFT)
    for ch, d in zip('+"*ç%&/()=', "1234567890"):
        m[ch] = (DIGITS[d], SHIFT)
    for plain, shifted, code in [
        ("'", "?", 0x2D), ("ü", "è", 0x2F), ("ö", "é", 0x33), ("ä", "à", 0x34), ("$", "£", 0x31),
        ("§", "°", 0x35), ("<", ">", 0x64), (",", ";", 0x36), (".", ":", 0x37), ("-", "_", 0x38),
    ]:
        m[plain] = (code, 0)
        m[shifted] = (code, SHIFT)
    m["!"] = (0x30, SHIFT)
    for ch, key, mods in [
        ("@", "g", ALT), ("#", "3", ALT), ("[", "5", ALT), ("]", "6", ALT), ("|", "7", ALT),
        ("\\", "7", ALT | SHIFT), ("{", "8", ALT), ("}", "9", ALT), ("€", "e", ALT),
    ]:
        m[ch] = ((LETTERS.get(key) or DIGITS[key]), mods)
    return m


# Tottasten: erst die Tottaste, dann ein Leerzeichen oder der Grundbuchstabe.
CH_DEAD = {
    "^": [(0x2E, 0), (0x2C, 0)],
    "`": [(0x2E, SHIFT), (0x2C, 0)],
    "~": [(LETTERS["n"], ALT), (0x2C, 0)],
    "¨": [(0x30, 0), (0x2C, 0)],
}
for _u, _b in zip("ÄÖÜËÏ", "aouei"):
    CH_DEAD[_u] = [(0x30, 0), (LETTERS[_b], SHIFT)]
for _u, _b in zip("ëï", "ei"):
    CH_DEAD[_u] = [(0x30, 0), (LETTERS[_b], 0)]

LAYOUTS = {"us": (_us(), {}), "ch": (_ch(), CH_DEAD)}


def text_to_reports(text, layout="ch"):
    table, dead = LAYOUTS[layout]
    out, skipped = [], []
    for ch in text.replace("\r\n", "\n"):
        if ch in table:
            out.append(table[ch])
        elif ch in dead:
            out.extend(dead[ch])
        else:
            skipped.append(ch)
    return out, skipped


def combo_to_report(combo):
    """'cmd+shift+3' -> (Modifikatoren, Tastencode). Ein leerer Tastenteil liefert nur Modifikatoren."""
    parts = combo.lower().split("+")
    *mods, key = parts
    m = 0
    for name in mods:
        m |= MODS[name]
    if key == "":
        return m, 0
    if key in MODS and not mods:
        return MODS[key], 0
    if key in NAMED:
        return m, NAMED[key]
    if key in LETTERS:
        return m, LETTERS[key]
    if key in DIGITS:
        return m, DIGITS[key]
    raise ValueError(f"Unbekannte Taste: {key}")


CAPSLOCK = NAMED["capslock"]
LETTER_CODES = set(LETTERS.values())
# iOS verzoegert die Feststelltaste wie macOS: Ein kurzer Druck (30 ms) bleibt wirkungslos.
CAPS_HOLD, CAPS_GAP = 0.15, 0.25


def _press(mods, code, hold, gap, modifiers):
    if mods and modifiers:
        # Sondertaste vor der Taste druecken und nach ihr loslassen, wie bei einer echten Tastatur.
        return [(mods, (), 0.03), (mods, (code,), hold), (mods, (), 0.03), (0, (), gap)]
    return [(0, (code,), hold), (0, (), gap)]


def text_to_frames(text, layout="ch", modifiers=False, hold=0.02, gap=0.02, caps=False):
    """Text -> Folge von Tastaturberichten (Umschaltbyte, Tastencodes, Pause in s) und uebersprungene Zeichen.

    modifiers=False: Das iPhone ignoriert die Sondertasten dieser Tastatur (gemessen mit iOS 26).
    Grossbuchstaben entstehen dann ueber die Feststelltaste; andere Zeichen mit Shift, Option
    oder Cmd landen in der Liste der uebersprungenen Zeichen, damit der Aufrufer sie anders eingibt.
    caps: Zustand der Feststelltaste beim Start (LED des iPhones). Am Ende ist sie immer aus.

    Zwischen zwei verschiedenen Tasten entfaellt das Loslassen, wie beim fluessigen Tippen: Der naechste
    Bericht enthaelt die alte Taste nicht mehr. Das halbiert die Zahl der Berichte (28 Zeichen: 1.7 statt 2.7 s).
    """
    table, dead = LAYOUTS[layout]
    frames, skipped = [], []
    last = None  # Taste, deren Loslassen noch entfallen darf

    def toggle():
        nonlocal caps, last
        last = None
        frames.extend(_press(0, CAPSLOCK, max(hold, CAPS_HOLD), CAPS_GAP, False))
        caps = not caps

    for ch in text.replace("\r\n", "\n"):
        entries = [table[ch]] if ch in table else dead.get(ch)
        if entries is None or (not modifiers and any(m and not (m == SHIFT and c in LETTER_CODES) for c, m in entries)):
            skipped.append(ch)
            continue
        if modifiers:
            if caps:
                toggle()
            for code, mods in entries:
                frames += _press(mods, code, hold, gap, True)
            continue
        # Feststelltaste pro Zeichen vor dem ersten Bericht setzen: zwischen Tottaste und Buchstabe
        # wuerde sie die Zusammensetzung abbrechen. Leerraum laesst sie stehen, er aendert sich nicht.
        want = any(m == SHIFT for _, m in entries)
        if want != caps and not ch.isspace():
            toggle()
        for code, _ in entries:
            if last not in (None, code):
                frames.pop()
            frames += _press(0, code, hold, gap, False)
            last = code if len(entries) == 1 else None  # Tottasten einzeln druecken
    if caps:
        toggle()
    return frames, skipped
