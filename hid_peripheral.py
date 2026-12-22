# SPDX-License-Identifier: FSL-1.1-MIT
"""Bluetooth-LE-Tastatur, -Maus und -Touchscreen (HID over GATT) auf Windows.

Der Laptop meldet sich beim iPhone als Bluetooth-Tastatur mit Maus und Touchscreen.
Die Maus braucht AssistiveTouch, der Touchscreen "Bedienungshilfen > Zoom".
Der Touchscreen ist noch nicht am Geraet bestaetigt und deshalb nur mit --touch an.
Steuerbefehle kommen als JSON-Zeilen ueber 127.0.0.1:8765 (siehe hid_ctl.py).
"""

import asyncio
import ctypes
import ctypes.wintypes
import hmac
import math
import json
import logging
import secrets
import sys
import uuid
from pathlib import Path

from winrt.windows.devices.bluetooth import BluetoothAdapter
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCharacteristicProperties as P,
    GattLocalCharacteristicParameters,
    GattLocalDescriptorParameters,
    GattProtectionLevel,
    GattServiceProvider,
    GattServiceProviderAdvertisingParameters,
    GattWriteOption,
)
from winrt.windows.storage.streams import DataWriter

from keymap import LAYOUTS, combo_to_report, text_to_frames


class NotConnected(RuntimeError):
    """Kein Abonnent: Das iPhone ist getrennt, ein Loslass-Bericht ist dann ueberfluessig."""


MAX_SEQUENCE = 40.0  # s; der Client wartet hoechstens 60 s auf die Antwort
MAX_MOVE = 5000  # Mauseinheiten pro Befehl; mehr waere eine Endlosschleife unter der Sperre
MAX_REPEAT = 50  # Tasten, Wiederholungen und Mausrad-Schritte pro Befehl


def full_speed():
    """Windows drosselt Programme ohne Fenster im Vordergrund und rundet kurze Pausen auf 16 bis 31 ms auf.
    Eine Zeigerfahrt dauerte dadurch bis dreimal so lang, der erste Befehl nach einer Ruhe 0.1 s."""
    class Throttling(ctypes.Structure):
        _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]

    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    k.SetProcessInformation.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.wintypes.DWORD]
    k.SetPriorityClass.argtypes = [ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD]
    me = k.GetCurrentProcess()
    ctypes.windll.winmm.timeBeginPeriod(1)
    for control in (0x1 | 0x4, 0x1):  # weder langsamer rechnen noch grob takten; Windows 10 kennt nur das Erste
        off = Throttling(1, control, 0)
        if k.SetProcessInformation(me, 4, ctypes.byref(off), ctypes.sizeof(off)):
            break
    k.SetPriorityClass(me, 0x8000)  # etwas ueber normal


def _limit(name, v, hi):
    v = int(v)
    if abs(v) > hi:
        raise ValueError(f"{name} hoechstens {hi}")
    return v


def _clamp_pause(p):
    """Haltezeiten und Pausen auf 0 bis 2 s begrenzen; NaN und unendlich sind Eingabefehler."""
    p = float(p)
    if not math.isfinite(p):
        raise ValueError("Pause muss eine Zahl sein")
    return min(max(p, 0.0), 2.0)


PORT = 8765
TOKEN_FILE = Path(__file__).with_name(".token")
ENC = GattProtectionLevel.ENCRYPTION_REQUIRED

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler("hid.log", encoding="utf-8")],
)
log = logging.getLogger("hid")


def u16(x):
    return uuid.UUID(f"0000{x:04x}-0000-1000-8000-00805f9b34fb")


def buf(data):
    w = DataWriter()
    w.write_bytes(bytes(data))
    return w.detach_buffer()


TOUCH_MAX = 10000  # 0 bis TOUCH_MAX deckt den ganzen Bildschirm ab, in beiden Achsen

# Ein Finger: Beruehrt (1 Bit), Fuellbits, Kennung, X und Y mit je 16 Bit.
_FINGER = [
    0x05, 0x0D, 0x09, 0x22, 0xA1, 0x02,
    0x09, 0x42, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x01, 0x81, 0x02,
    0x75, 0x07, 0x95, 0x01, 0x81, 0x03,
    0x09, 0x51, 0x75, 0x08, 0x95, 0x01, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x81, 0x02,
    0x05, 0x01, 0x09, 0x30, 0x15, 0x00, 0x26, TOUCH_MAX & 0xFF, TOUCH_MAX >> 8, 0x75, 0x10, 0x95, 0x01, 0x81, 0x02,
    0x09, 0x31, 0x81, 0x02,
    0xC0,
]

# Report-IDs stehen nicht im Wert, sondern im Report-Reference-Deskriptor (HOGP).
# Jede Aenderung dieser Beschreibung verlangt neues Koppeln: Das iPhone merkt sich die alte.
REPORT_MAP = bytes(
    [
        # Tastatur, Report-ID 1
        0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x01,
        0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01,
        0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
        0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
        0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01, 0x29, 0x05, 0x91, 0x02,
        0x95, 0x01, 0x75, 0x03, 0x91, 0x01,
        0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65,
        0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,
        0xC0,
        # Maus, Report-ID 2
        0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x02,
        0x09, 0x01, 0xA1, 0x00,
        0x05, 0x09, 0x19, 0x01, 0x29, 0x03, 0x15, 0x00, 0x25, 0x01,
        0x95, 0x03, 0x75, 0x01, 0x81, 0x02,
        0x95, 0x01, 0x75, 0x05, 0x81, 0x01,
        0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38,
        0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03, 0x81, 0x06,
        0xC0, 0xC0,
        # Consumer Control (Home, Lautstaerke), Report-ID 3
        0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x03,
        0x15, 0x00, 0x26, 0xFF, 0x03, 0x19, 0x00, 0x2A, 0xFF, 0x03,
        0x75, 0x10, 0x95, 0x01, 0x81, 0x00,
        0xC0,
    ]
)
# Touchscreen mit zwei Fingern, Report-ID 4. Aufbau nach IceScreen Touch (MIT, siehe THIRD_PARTY.md):
# iOS nimmt absolute Beruehrungen nur an, wenn "Bedienungshilfen > Zoom" eingeschaltet ist.
REPORT_MAP_TOUCH = REPORT_MAP + bytes(
    [
        0x05, 0x0D, 0x09, 0x04, 0xA1, 0x01, 0x85, 0x04,
        *(_FINGER * 2),
        0x05, 0x0D, 0x09, 0x54, 0x15, 0x00, 0x25, 0x02, 0x75, 0x08, 0x95, 0x01, 0x81, 0x02,
        0xC0,
    ]
)



def touch_coord(v):
    """Touch-Koordinate pruefen: 0 bis TOUCH_MAX, ganze Zahl."""
    v = float(v)
    if not math.isfinite(v) or not 0 <= v <= TOUCH_MAX:
        raise ValueError(f"Koordinate ausserhalb 0 bis {TOUCH_MAX}: {v}")
    return round(v)


def touch_report(contacts):
    """Bericht fuer Report-ID 4 aus [(kennung, x, y, beruehrt)], hoechstens zwei Finger."""
    if len(contacts) > 2:
        raise ValueError("Hoechstens zwei Finger")
    out = bytearray(13)
    for i, (cid, x, y, tip) in enumerate(contacts):
        out[i * 6: i * 6 + 6] = bytes([1 if tip else 0, cid]) + touch_coord(x).to_bytes(2, "little") + touch_coord(y).to_bytes(2, "little")
    out[12] = len(contacts)
    return bytes(out)


CONSUMER = {"home": 0x0040, "home2": 0x0223, "volup": 0x00E9, "voldown": 0x00EA, "play": 0x00CD, "lock": 0x0030}
BUTTONS = {"left": 1, "right": 2, "middle": 4}


class Hid:
    def __init__(self, touch=False):
        self.with_touch = touch
        self.report_map = REPORT_MAP_TOUCH if touch else REPORT_MAP
        self.loop = asyncio.get_running_loop()
        self.providers = []
        self.kbd = self.mouse = self.consumer = self.touch = None
        self.buttons = 0
        self.layout = "ch"
        self.leds = 0
        self.stats = {}
        # iOS ignoriert Shift, Option und Cmd dieser Tastatur; Grossbuchstaben laufen dann ueber die Feststelltaste.
        self.modifiers = False
        # Mehrere Steuerverbindungen duerfen ihre Berichte nicht ineinander schieben.
        self.lock = asyncio.Lock()

    # Ereignisse kommen auf einem WinRT-Thread; Antworten laufen ueber die asyncio-Schleife.
    def _on_read(self, value):
        def handler(sender, args):
            deferral = args.get_deferral()

            async def respond():
                try:
                    req = await args.get_request_async()
                    req.respond_with_value(buf(value() if callable(value) else value))
                finally:
                    deferral.complete()

            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(respond()))

        return handler

    def _on_write(self, name, store=None):
        def handler(sender, args):
            deferral = args.get_deferral()

            async def respond():
                try:
                    req = await args.get_request_async()
                    try:
                        data = bytes(req.value)
                    except Exception:
                        data = b""
                    log.info("Schreibzugriff %s: %s", name, data.hex())
                    if store:
                        store(data)
                    if req.option == GattWriteOption.WRITE_WITH_RESPONSE:
                        req.respond()
                finally:
                    deferral.complete()

            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(respond()))

        return handler

    def _on_subs(self, name):
        def handler(sender, args):
            n = len(list(sender.subscribed_clients))
            log.info("Abonnenten %s: %d", name, n)

        return handler

    async def _char(self, service, uid, props, static=None, read_prot=ENC, write_prot=ENC):
        p = GattLocalCharacteristicParameters()
        p.characteristic_properties = props
        p.read_protection_level = read_prot
        p.write_protection_level = write_prot
        if static is not None:
            p.static_value = buf(static)
        r = await service.create_characteristic_async(u16(uid), p)
        if r.error != 0:
            raise RuntimeError(f"Merkmal {uid:04x}: Fehler {r.error}")
        return r.characteristic

    async def _report_ref(self, char, report_id, kind):
        p = GattLocalDescriptorParameters()
        p.static_value = buf([report_id, kind])
        p.read_protection_level = ENC
        r = await char.create_descriptor_async(u16(0x2908), p)
        if r.error != 0:
            raise RuntimeError(f"Report-Reference {report_id}/{kind}: Fehler {r.error}")

    async def _provider(self, uid):
        r = await GattServiceProvider.create_async(u16(uid))
        if r.error != 0:
            raise RuntimeError(f"Dienst {uid:04x}: Fehler {r.error}")
        prov = r.service_provider
        prov.add_advertisement_status_changed(
            lambda s, a: log.info("Werbung %04x: %s (Fehler %s)", uid, a.status, a.error)
        )
        self.providers.append((uid, prov))
        return prov

    async def setup(self):
        adapter = await BluetoothAdapter.get_default_async()
        # Die Adresse bleibt aus dem Protokoll: hid.log landet sonst mit ihr in Fehlerberichten.
        log.info("Adapter bereit, Peripherie: %s", adapter.is_peripheral_role_supported)

        # Batterie
        bat = await self._provider(0x180F)
        c = await self._char(bat.service, 0x2A19, P.READ | P.NOTIFY, read_prot=GattProtectionLevel.PLAIN)
        c.add_read_requested(self._on_read(bytes([100])))

        # Geraeteinformation: PnP-ID (Quelle USB, frei gewaehlte Hersteller- und Produkt-ID)
        try:
            dis = await self._provider(0x180A)
            await self._char(dis.service, 0x2A50, P.READ, static=[0x02, 0x34, 0x12, 0x01, 0x00, 0x01, 0x00], read_prot=GattProtectionLevel.PLAIN)
            await self._char(dis.service, 0x2A29, P.READ, static=b"Laptop", read_prot=GattProtectionLevel.PLAIN)
        except Exception as e:
            log.warning("Geraeteinformation nicht moeglich: %s", e)

        # HID
        hid = await self._provider(0x1812)
        s = hid.service
        await self._char(s, 0x2A4A, P.READ, static=[0x11, 0x01, 0x00, 0x02])  # HID 1.11, normal verbindbar
        # Fester Wert wie bei IceScreen Touch; Windows beantwortet auch das stueckweise Lesen langer Werte.
        await self._char(s, 0x2A4B, P.READ, static=self.report_map)
        cp = await self._char(s, 0x2A4C, P.WRITE_WITHOUT_RESPONSE)
        cp.add_write_requested(self._on_write("ControlPoint"))
        pm = await self._char(s, 0x2A4E, P.READ | P.WRITE_WITHOUT_RESPONSE)
        pm.add_read_requested(self._on_read(bytes([0x01])))
        pm.add_write_requested(self._on_write("ProtocolMode"))

        self.kbd = await self._char(s, 0x2A4D, P.READ | P.NOTIFY)
        self.kbd.add_read_requested(self._on_read(bytes(8)))
        self.kbd.add_subscribed_clients_changed(self._on_subs("Tastatur"))
        await self._report_ref(self.kbd, 1, 1)

        leds = await self._char(s, 0x2A4D, P.READ | P.WRITE | P.WRITE_WITHOUT_RESPONSE)
        leds.add_read_requested(self._on_read(lambda: bytes([self.leds])))
        leds.add_write_requested(self._on_write("LED", lambda d: setattr(self, "leds", d[0] if d else 0)))
        await self._report_ref(leds, 1, 2)

        self.mouse = await self._char(s, 0x2A4D, P.READ | P.NOTIFY)
        self.mouse.add_read_requested(self._on_read(bytes(4)))
        self.mouse.add_subscribed_clients_changed(self._on_subs("Maus"))
        await self._report_ref(self.mouse, 2, 1)

        self.consumer = await self._char(s, 0x2A4D, P.READ | P.NOTIFY)
        self.consumer.add_read_requested(self._on_read(bytes(2)))
        self.consumer.add_subscribed_clients_changed(self._on_subs("Consumer"))
        await self._report_ref(self.consumer, 3, 1)

        if self.with_touch:
            self.touch = await self._char(s, 0x2A4D, P.READ | P.NOTIFY)
            self.touch.add_read_requested(self._on_read(bytes(13)))
            self.touch.add_subscribed_clients_changed(self._on_subs("Touch"))
            await self._report_ref(self.touch, 4, 1)

        for uid, prov in self.providers:
            ap = GattServiceProviderAdvertisingParameters()
            ap.is_connectable = True
            ap.is_discoverable = uid == 0x1812  # nur HID in die Werbung, sonst passt das Paket nicht
            prov.start_advertising_with_parameters(ap)
        log.info("Dienste veroeffentlicht, Werbung gestartet")

    def connected(self):
        return {
            "tastatur": len(list(self.kbd.subscribed_clients)),
            "maus": len(list(self.mouse.subscribed_clients)),
            "consumer": len(list(self.consumer.subscribed_clients)),
            "touch": len(list(self.touch.subscribed_clients)) if self.touch else "aus",
        }

    async def _notify(self, char, data):
        if not list(char.subscribed_clients):
            if char is self.touch:
                # Tastatur und Maus koennen laufen, wenn das iPhone die alte Beschreibung ohne Touchscreen kennt.
                raise NotConnected("Touch nicht abonniert: iPhone vergessen und neu koppeln, Zoom einschalten")
            raise NotConnected("Kein iPhone verbunden (keine Abonnenten)")
        results = await char.notify_value_async(buf(data))
        # Ohne diese Pruefung meldet ein stiller Zustellfehler trotzdem Erfolg.
        for r in results:
            self.stats[(r.status, r.bytes_sent)] = self.stats.get((r.status, r.bytes_sent), 0) + 1
            if r.status != 0:
                raise RuntimeError(f"Zustellung fehlgeschlagen: Status {r.status}, Protokollfehler {r.protocol_error}")

    async def key_report(self, mods, keys, hold=0.03):
        hold = _clamp_pause(hold)
        try:
            if mods and keys:
                await self._notify(self.kbd, bytes([mods, 0] + [0] * 6))
                await asyncio.sleep(0.03)
            await self._notify(self.kbd, bytes([mods, 0] + (list(keys) + [0] * 6)[:6]))
            await asyncio.sleep(hold)
            if mods and keys:
                await self._notify(self.kbd, bytes([mods, 0] + [0] * 6))
                await asyncio.sleep(0.03)
        finally:
            # Eine gehaltene Ruecktaste loescht weiter; deshalb auch nach einem Fehler loslassen.
            await self._release(self.kbd, 8)
        await asyncio.sleep(0.02)

    async def _release(self, char, size):
        await self._retry_release(lambda: self._notify(char, bytes(size)))

    async def _retry_release(self, send):
        """Loslassen ist wichtiger als Druecken: einmal wiederholen, dann den Fehler melden."""
        try:
            await send()
        except NotConnected:
            return  # iPhone getrennt: es gibt nichts loszulassen
        except RuntimeError:
            await asyncio.sleep(0.05)
            await send()

    async def send_frames(self, frames):
        frames = [(m, k, _clamp_pause(p)) for m, k, p in frames]
        if sum(p for *_, p in frames) > MAX_SEQUENCE:
            raise ValueError(f"Folge dauert laenger als {MAX_SEQUENCE:.0f} s")
        try:
            for mods, keys, pause in frames:
                await self._notify(self.kbd, bytes([int(mods) & 0xFF, 0] + ([int(k) & 0xFF for k in keys] + [0] * 6)[:6]))
                await asyncio.sleep(pause)
        finally:
            # Auch nach einem Fehler keine Taste haengen lassen.
            await self._release(self.kbd, 8)

    async def mouse_report(self, dx=0, dy=0, wheel=0):
        def s8(v):
            return v & 0xFF

        await self._notify(self.mouse, bytes([self.buttons, s8(dx), s8(dy), s8(wheel)]))

    async def move(self, dx, dy, step=12, delay=0.012):
        # Kleine Schritte halten die Zeigerbeschleunigung von iOS gering.
        while dx or dy:
            sx = max(-step, min(step, dx))
            sy = max(-step, min(step, dy))
            await self.mouse_report(sx, sy)
            dx -= sx
            dy -= sy
            await asyncio.sleep(delay)

    async def touch_path(self, points, hold=0.05, interval=0.016):
        """Ein Finger setzt beim ersten Punkt auf, folgt den Punkten und hebt nach hold ab."""
        if self.touch is None:
            raise ValueError("Touch ist aus: hid_peripheral.py --touch starten, dann neu koppeln")
        last = points[0]
        try:
            for i, (x, y) in enumerate(points):
                await self._notify(self.touch, touch_report([(1, x, y, True)]))
                last = (x, y)
                await asyncio.sleep(hold if i == len(points) - 1 else interval)
        finally:
            # Abheben an der letzten Stelle: Mit (0, 0) saehe iOS den Finger vorher in die Ecke springen.
            # Danach ein leerer Bericht ohne Finger, wie bei IceScreen Touch, das auf iOS erprobt ist.
            await self._retry_release(lambda: self._notify(self.touch, touch_report([(1, *last, False)])))
            await self._retry_release(lambda: self._notify(self.touch, touch_report([])))
        await asyncio.sleep(0.02)

    async def handle(self, msg):
        cmd = msg.get("cmd")
        if cmd == "status":
            return {
                "verbunden": self.connected(),
                "werbung": {f"{u:04x}": str(p.advertisement_status) for u, p in self.providers},
                "layout": self.layout,
                "leds": self.leds,
                "umschalttasten": self.modifiers,
                "zustellungen": {f"status={s} bytes={b}": n for (s, b), n in self.stats.items()},
            }
        if cmd == "layout":
            if msg["name"] not in LAYOUTS:
                raise ValueError(f"Layout unbekannt, moeglich: {', '.join(LAYOUTS)}")
            self.layout = msg["name"]
            return {"layout": self.layout}
        if cmd == "key":
            combos = msg["combo"].split()
            _limit("Tasten", len(combos), MAX_REPEAT)
            repeat = _limit("repeat", msg.get("repeat", 1), MAX_REPEAT)
            for combo in combos:
                mods, code = combo_to_report(combo)
                for _ in range(repeat):
                    await self.key_report(mods, [code] if code else [], hold=float(msg.get("hold", 0.03)))
            return {}
        if cmd == "raw":
            # Fuer Versuche: Folge von [Umschaltbyte, [Tastencodes], Pause in s] direkt senden.
            if len(msg["seq"]) > 500:
                raise ValueError("Hoechstens 500 Berichte pro Aufruf")
            await self.send_frames(msg["seq"])
            return {}
        if cmd == "modifiers":
            self.modifiers = bool(msg["on"])
            return {"umschalttasten": self.modifiers}
        if cmd == "modtap":
            mods, _ = combo_to_report(msg["mod"] + "+")
            for _ in range(_limit("times", msg.get("times", 1), MAX_REPEAT)):
                await self.key_report(mods, [], hold=0.05)
                await asyncio.sleep(0.08)
            return {}
        if cmd == "type":
            # Bit 1 (Maske 0x02) der Tastatur-LEDs meldet die Feststelltaste des iPhones.
            frames, skipped = text_to_frames(
                msg["text"], self.layout, self.modifiers, float(msg.get("hold", 0.02)), caps=bool(self.leds & 0x02)
            )
            await self.send_frames(frames)
            return {"uebersprungen": skipped}
        if cmd == "move":
            dx, dy = (_limit(k, msg.get(k, 0), MAX_MOVE) for k in ("dx", "dy"))
            step = _limit("step", msg.get("step", 12), 127)
            if step < 1:
                raise ValueError("step mindestens 1")
            await self.move(dx, dy, step, min(max(float(msg.get("delay", 0.012)), 0.0), 0.05))
            return {}
        if cmd == "corner":
            await self.move(-3000, -3000, step=100, delay=0.008)
            return {}
        if cmd == "click":
            b = BUTTONS[msg.get("button", "left")]
            for _ in range(2 if msg.get("double") else 1):
                self.buttons |= b
                try:
                    await self.mouse_report()
                    await asyncio.sleep(0.06)
                finally:
                    self.buttons &= ~b
                    await self._retry_release(self.mouse_report)
                await asyncio.sleep(0.08)
            return {}
        if cmd in ("down", "up"):
            b = BUTTONS[msg.get("button", "left")]
            self.buttons = self.buttons | b if cmd == "down" else self.buttons & ~b
            await self.mouse_report()
            return {}
        if cmd == "scroll":
            n = _limit("amount", msg["amount"], MAX_REPEAT)
            for _ in range(abs(n)):
                await self.mouse_report(wheel=1 if n > 0 else -1)
                await asyncio.sleep(0.03)
            return {}
        if cmd == "touch":
            # Tippen (hold kurz) oder langes Druecken (hold bis 2 s) an einer festen Stelle.
            x, y = touch_coord(msg["x"]), touch_coord(msg["y"])
            await self.touch_path([(x, y)], hold=_clamp_pause(msg.get("hold", 0.05)))
            return {}
        if cmd == "swipe":
            x1, y1, x2, y2 = (touch_coord(msg[k]) for k in ("x1", "y1", "x2", "y2"))
            ms = float(msg.get("ms", 300))
            if not math.isfinite(ms):
                raise ValueError("ms muss eine Zahl sein")
            n = max(2, round(min(max(ms, 50.0), 3000.0) / 16))
            path = [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)]
            await self.touch_path(path, hold=0.02)
            return {}
        if cmd == "consumer":
            u = msg["usage"]
            u = CONSUMER[u] if isinstance(u, str) else int(u)
            try:
                await self._notify(self.consumer, u.to_bytes(2, "little"))
                await asyncio.sleep(0.05)
            finally:
                # Ein gehaltenes Home ruft Siri.
                await self._release(self.consumer, 2)
            return {}
        raise ValueError(f"Unbekannter Befehl: {cmd}")


def _reply(writer, res):
    writer.write((json.dumps(res, ensure_ascii=False) + "\n").encode())


async def main(touch=False):
    full_speed()
    hid = Hid(touch)
    # Ein Webbrowser kann Text an 127.0.0.1 schicken, aber keine Datei lesen.
    # Der Schluessel in der Datei haelt so Webseiten und fremde Benutzerkonten fern.
    token = secrets.token_urlsafe(32).encode()

    async def client(reader, writer):
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:
                    # Kein JSON, zum Beispiel eine HTTP-Anfrage: sofort trennen.
                    log.warning("Ungueltige Anfrage, Verbindung getrennt")
                    break
                if not hmac.compare_digest(str(msg.pop("token", "")).encode(), token):
                    log.warning("Falscher Schluessel, Verbindung getrennt")
                    _reply(writer, {"ok": False, "fehler": "Falscher Schluessel"})
                    await writer.drain()
                    break
                try:
                    async with hid.lock:
                        res = {"ok": True, **(await hid.handle(msg))}
                except Exception as e:
                    res = {"ok": False, "fehler": str(e)}
                _reply(writer, res)
                await writer.drain()
        except (ValueError, ConnectionError) as e:
            log.warning("Verbindung abgebrochen: %s", e)
        finally:
            writer.close()

    # Zuerst den Anschluss belegen: Eine zweite Instanz bricht so ab, bevor sie Bluetooth anfasst
    # und den Schluessel der laufenden ueberschreibt.
    server = await asyncio.start_server(client, "127.0.0.1", PORT)
    await hid.setup()
    TOKEN_FILE.write_bytes(token)
    log.info("Steuerung auf 127.0.0.1:%d, Schluessel in %s", PORT, TOKEN_FILE.name)
    try:
        async with server:
            await server.serve_forever()
    finally:
        try:
            if TOKEN_FILE.read_bytes() == token:
                TOKEN_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    # --touch aendert die Geraetebeschreibung: Das iPhone muss danach den PC vergessen und neu koppeln.
    asyncio.run(main(touch="--touch" in sys.argv[1:]))
