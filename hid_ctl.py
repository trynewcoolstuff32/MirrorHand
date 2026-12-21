# SPDX-License-Identifier: FSL-1.1-MIT
"""Steuerbefehle an hid_peripheral.py senden.

Beispiele:
  hid_ctl.py status
  hid_ctl.py type "Hallo"
  hid_ctl.py key enter left left    (mehrere Tasten mit Leerzeichen trennen)
  hid_ctl.py modtap option 5        (Option-Taste fuenfmal antippen; iOS reagiert nicht darauf)
  hid_ctl.py move 100 -40
  hid_ctl.py corner                 (Zeiger in eine Ecke; oben links nur bei aufrechtem iPhone)
  hid_ctl.py click [left|right] [double]
  hid_ctl.py scroll -3
  hid_ctl.py touch 5000 5000 [0.8]  (Beruehrung, 0 bis 10000 je Achse; Zahl dahinter: so lange halten)
  hid_ctl.py swipe 5000 8000 5000 2000 [300]   (Wischen in 300 ms; Touch braucht "Bedienungshilfen > Zoom")
  hid_ctl.py consumer home
  hid_ctl.py layout us|ch
  hid_ctl.py modifiers on|off       (aus: Grossbuchstaben ueber die Feststelltaste, Standard fuer iOS)
  hid_ctl.py raw '[[0,[4],0.03],[0,[],0.02]]'   (Berichte direkt: Sondertasten-Byte, Tastencodes, Pause)
"""

import json
import socket
import sys
from pathlib import Path

# hid_peripheral.py schreibt bei jedem Start einen neuen Schluessel in diese Datei.
TOKEN_FILE = Path(__file__).with_name(".token")
ADDRESS = ("127.0.0.1", 8765)
NOT_RUNNING = "BLUETOOTH_AUS hid_peripheral.py laeuft nicht, zuerst start.cmd starten"


def send(msg):
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise SystemExit(NOT_RUNNING)
    try:
        s = socket.create_connection(ADDRESS, timeout=60)
    except ConnectionRefusedError:  # Fenster geschlossen, der alte Schluessel liegt noch da
        raise SystemExit(NOT_RUNNING)
    with s:
        s.sendall((json.dumps({**msg, "token": token}) + "\n").encode())
        return json.loads(s.makefile(encoding="utf-8").readline())


NEEDS = {"modtap": 1, "move": 2, "scroll": 1, "consumer": 1, "layout": 1, "raw": 1, "touch": 2, "swipe": 4}


def parse(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, *a = argv
    if len(a) < NEEDS.get(cmd, 0):
        raise SystemExit(f"{cmd} braucht {NEEDS[cmd]} Argumente, siehe hid_ctl.py ohne Argumente")
    if cmd == "type":
        return {"cmd": "type", "text": " ".join(a)}
    if cmd == "key":
        return {"cmd": "key", "combo": " ".join(a)}
    if cmd == "modtap":
        return {"cmd": "modtap", "mod": a[0], "times": int(a[1]) if len(a) > 1 else 1}
    if cmd == "move":
        return {"cmd": "move", "dx": int(a[0]), "dy": int(a[1])}
    if cmd == "click":
        return {"cmd": "click", "button": next((x for x in a if x in ("left", "right", "middle")), "left"), "double": "double" in a}
    if cmd in ("down", "up"):
        return {"cmd": cmd, "button": a[0] if a else "left"}
    if cmd == "touch":
        return {"cmd": "touch", "x": float(a[0]), "y": float(a[1]), "hold": float(a[2]) if len(a) > 2 else 0.05}
    if cmd == "swipe":
        return {"cmd": "swipe", **dict(zip(("x1", "y1", "x2", "y2"), map(float, a[:4]))), "ms": float(a[4]) if len(a) > 4 else 300}
    if cmd == "scroll":
        return {"cmd": "scroll", "amount": int(a[0])}
    if cmd == "consumer":
        return {"cmd": "consumer", "usage": a[0] if not a[0].isdigit() else int(a[0])}
    if cmd == "layout":
        return {"cmd": "layout", "name": a[0]}
    if cmd == "modifiers":
        if not a or a[0] not in ("on", "off"):
            raise SystemExit("modifiers on|off")
        return {"cmd": "modifiers", "on": a[0] == "on"}
    if cmd == "raw":
        return {"cmd": "raw", "seq": json.loads(a[0])}
    return {"cmd": cmd}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(send(parse(sys.argv[1:])), ensure_ascii=False))
