# SPDX-License-Identifier: FSL-1.1-MIT
"""Befehle des Peripheriegeraets ohne Bluetooth pruefen: Hid.handle mit abgefangenen Berichten."""

import asyncio
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    HAS_WINRT = importlib.util.find_spec("winrt.windows.devices.bluetooth") is not None
except ModuleNotFoundError:
    HAS_WINRT = False


@unittest.skipUnless(HAS_WINRT, "winrt fehlt: mit der venv des Projekts starten")
class Handle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # hid_peripheral schreibt beim Import hid.log ins aktuelle Verzeichnis.
        cls._cwd = os.getcwd()
        cls._tmp = tempfile.TemporaryDirectory()
        os.chdir(cls._tmp.name)
        import hid_peripheral

        cls.mod = hid_peripheral

    @classmethod
    def tearDownClass(cls):
        import logging

        logging.shutdown()
        os.chdir(cls._cwd)
        cls._tmp.cleanup()

    def run_cmd(self, msg, modifiers=False):
        sent = []

        async def go():
            hid = self.mod.Hid()
            hid.modifiers = modifiers
            hid.kbd = "kbd"

            async def fake_notify(char, data):
                sent.append((char, bytes(data)))

            hid._notify = fake_notify
            return await hid.handle(msg)

        res = asyncio.run(go())
        return res, [d for c, d in sent if c == "kbd"]

    def run_failing(self, msg, fail_on, raise_as=RuntimeError, expect=RuntimeError):
        """Die Berichte mit den Nummern in fail_on scheitern; geprueft wird, was danach noch kam."""
        sent = []
        fail_on = {fail_on} if isinstance(fail_on, int) else set(fail_on)

        async def go():
            hid = self.mod.Hid()
            hid.kbd, hid.consumer, hid.mouse, hid.touch = "kbd", "consumer", "mouse", "touch"

            async def fake_notify(char, data):
                sent.append((char, bytes(data)))
                if len(sent) in fail_on:
                    raise raise_as("Zustellung fehlgeschlagen")

            hid._notify = fake_notify
            await hid.handle(msg)

        if expect is None:
            asyncio.run(go())
        else:
            with self.assertRaises(expect):
                asyncio.run(go())
        return sent

    def test_loslassen_wird_wiederholt_und_fehler_gemeldet(self):
        msg = {"cmd": "key", "combo": "backspace", "hold": 0}
        sent = self.run_failing(msg, fail_on=2, expect=None)  # einmal gescheitert, dann geklappt
        self.assertEqual(sent[1:], [("kbd", bytes(8))] * 2)
        sent = self.run_failing(msg, fail_on={2, 3})  # zweimal gescheitert: Fehler kommt beim Aufrufer an
        self.assertEqual(len(sent), 3)

    def test_getrenntes_iphone_braucht_kein_loslassen(self):
        msg = {"cmd": "key", "combo": "a", "hold": 0}
        sent = self.run_failing(msg, fail_on=2, raise_as=self.mod.NotConnected, expect=None)
        self.assertEqual(len(sent), 2)  # keine Wiederholung, kein Fehler

    def test_taste_wird_nach_fehler_losgelassen(self):
        sent = self.run_failing({"cmd": "key", "combo": "backspace", "hold": 0}, fail_on=1)
        self.assertEqual(sent[-1], ("kbd", bytes(8)))

    def test_home_wird_nach_fehler_losgelassen(self):
        sent = self.run_failing({"cmd": "consumer", "usage": "home"}, fail_on=1)
        self.assertEqual(sent[-1], ("consumer", bytes(2)))

    def test_maustaste_wird_nach_fehler_losgelassen(self):
        sent = self.run_failing({"cmd": "click"}, fail_on=1)
        self.assertEqual(sent[-1][0], "mouse")
        self.assertEqual(sent[-1][1][1], 0)  # keine Taste gedrueckt

    def test_haltezeit_begrenzt(self):
        with self.assertRaises(ValueError):
            self.run_cmd({"cmd": "key", "combo": "a", "hold": float("inf")})
        self.assertEqual(self.mod._clamp_pause(99), 2.0)
        self.assertEqual(self.mod._clamp_pause(-1), 0.0)
        with self.assertRaisesRegex(ValueError, "laenger"):
            self.run_cmd({"cmd": "raw", "seq": [[0, [4], 2.0]] * 30})

    def test_type_sendet_tastencodes_an_der_richtigen_stelle(self):
        res, reports = self.run_cmd({"cmd": "type", "text": "fi"})
        pressed = [r for r in reports if any(r[2:])]
        self.assertEqual([r[2] for r in pressed], [0x09, 0x0C])
        self.assertTrue(all(r[0] == 0 for r in reports))
        self.assertEqual(res, {"uebersprungen": []})

    def test_type_meldet_uebersprungene_zeichen(self):
        res, _ = self.run_cmd({"cmd": "type", "text": "a?"})
        self.assertEqual(res, {"uebersprungen": ["?"]})

    def test_type_mit_umschalttasten(self):
        _, reports = self.run_cmd({"cmd": "type", "text": "?"}, modifiers=True)
        self.assertEqual(reports[1][0], 0x02)
        self.assertEqual(reports[-1], bytes(8))

    def test_berichte_sind_acht_bytes_lang(self):
        _, reports = self.run_cmd({"cmd": "type", "text": "Hallo"})
        self.assertTrue(reports)
        self.assertTrue(all(len(r) == 8 for r in reports))

    def test_feststelltaste_der_led_wird_beruecksichtigt(self):
        # Ist die Feststelltaste schon an, darf "a" sie nicht einschalten, sondern muss sie zuerst ausschalten.
        async def go():
            hid = self.mod.Hid()
            hid.kbd, hid.leds, sent = "kbd", 0x02, []

            async def fake_notify(char, data):
                sent.append(bytes(data))

            hid._notify = fake_notify
            await hid.handle({"cmd": "type", "text": "a"})
            return sent

        pressed = [r[2] for r in asyncio.run(go()) if any(r[2:])]
        self.assertEqual(pressed, [0x39, 0x04])

    def test_raw_laesst_am_ende_los_und_begrenzt(self):
        _, reports = self.run_cmd({"cmd": "raw", "seq": [[0, [4], 0.01]]})
        self.assertEqual(reports[-1], bytes(8))
        with self.assertRaisesRegex(ValueError, "500"):
            self.run_cmd({"cmd": "raw", "seq": [[0, [], 0]] * 501})

    def test_raw_lehnt_unendliche_pause_ab(self):
        with self.assertRaises(ValueError):
            self.run_cmd({"cmd": "raw", "seq": [[0, [4], float("inf")]]})

    def test_modifiers_schalter(self):
        res, _ = self.run_cmd({"cmd": "modifiers", "on": True})
        self.assertEqual(res, {"umschalttasten": True})

    def touch_reports(self, msg):
        sent = []

        async def go():
            hid = self.mod.Hid()
            hid.touch = "touch"

            async def fake_notify(char, data):
                sent.append((char, bytes(data)))

            hid._notify = fake_notify
            await hid.handle(msg)

        asyncio.run(go())
        self.assertTrue(all(c == "touch" for c, _ in sent))
        return [d for _, d in sent]

    def parse_map(self):
        """Eingabefelder je Report-ID: (Bitversatz, Bitbreite, Verwendung) mit Verwendung = (Seite, Nummer)."""
        fields, depth, size, count, rid, page, usages, i, m = {}, 0, 0, 0, 0, 0, [], 0, self.mod.REPORT_MAP_TOUCH
        while i < len(m):
            b = m[i]
            n = (0, 1, 2, 4)[b & 3]
            val = int.from_bytes(m[i + 1: i + 1 + n], "little")
            tag = b & 0xFC
            if tag == 0x74:
                size = val
            elif tag == 0x94:
                count = val
            elif tag == 0x84:
                rid = val
            elif tag == 0x04:
                page = val
            elif tag == 0x08:
                usages.append((page, val))
            elif tag == 0x80:
                f = fields.setdefault(rid, [])
                start = sum(w for _, w, _ in f)
                for k in range(count):
                    f.append((start + k * size, size, usages[k] if k < len(usages) else None))
            if tag in (0x80, 0x90, 0xA0):
                usages = []  # lokale Angaben gelten nur fuer das naechste Hauptelement
            if tag == 0xA0:
                depth += 1
            elif b == 0xC0:
                depth -= 1
            i += 1 + n
        self.assertEqual(depth, 0)
        return fields

    def test_berichtsbeschreibung_hat_die_erwarteten_berichtsgroessen(self):
        bits = {rid: sum(w for _, w, _ in f) for rid, f in self.parse_map().items()}
        # Tastatur 8 Bytes, Maus 4, Consumer 2, Touch 13: so lang sind die Berichte, die gesendet werden.
        self.assertEqual(bits, {1: 64, 2: 32, 3: 16, 4: 104})
        # Ohne --touch bleibt die Beschreibung, die das iPhone schon kennt: kein neues Koppeln noetig.
        self.assertTrue(self.mod.REPORT_MAP_TOUCH.startswith(self.mod.REPORT_MAP))
        self.assertNotIn(bytes([0x85, 0x04]), self.mod.REPORT_MAP)

    def test_touch_ist_ohne_schalter_aus(self):
        async def go():
            hid = self.mod.Hid()
            return hid.report_map, hid.touch

        self.assertEqual(asyncio.run(go()), (self.mod.REPORT_MAP, None))
        with self.assertRaisesRegex(ValueError, "Touch ist aus"):
            self.run_cmd({"cmd": "touch", "x": 1, "y": 1})

    def test_touch_felder_liegen_dort_wo_touch_report_schreibt(self):
        named = {(o, w, u) for o, w, u in self.parse_map()[4] if u}
        for finger in (0, 48):
            self.assertIn((finger + 0, 1, (0x0D, 0x42)), named)  # beruehrt
            self.assertIn((finger + 8, 8, (0x0D, 0x51)), named)  # Kennung
            self.assertIn((finger + 16, 16, (0x01, 0x30)), named)  # X
            self.assertIn((finger + 32, 16, (0x01, 0x31)), named)  # Y
        self.assertIn((96, 8, (0x0D, 0x54)), named)  # Anzahl Finger

    def test_touch_bericht(self):
        r = self.mod.touch_report([(1, 5000, 10000, True)])
        self.assertEqual(r, bytes([1, 1, 0x88, 0x13, 0x10, 0x27]) + bytes(6) + bytes([1]))
        self.assertEqual(self.mod.touch_report([(1, 5000, 10000, False)])[0], 0)
        for bad in ([(1, -1, 0, True)], [(1, 0, 10001, True)], [(1, float("nan"), 0, True)], [(1, 0, 0, True)] * 3):
            with self.assertRaises(ValueError):
                self.mod.touch_report(bad)

    def test_tippen_hebt_an_derselben_stelle_ab(self):
        reports = self.touch_reports({"cmd": "touch", "x": 2500, "y": 7500, "hold": 0})
        self.assertEqual(reports, [self.mod.touch_report([(1, 2500, 7500, True)]),
                                   self.mod.touch_report([(1, 2500, 7500, False)]),
                                   self.mod.touch_report([])])

    def test_wischen_folgt_der_strecke_und_hebt_am_ende_ab(self):
        reports = self.touch_reports({"cmd": "swipe", "x1": 5000, "y1": 8000, "x2": 5000, "y2": 2000, "ms": 160})
        ys = [int.from_bytes(r[4:6], "little") for r in reports]
        self.assertEqual(len(reports), 13)  # 160 ms / 16 ms = 10 Abschnitte, 11 Punkte, abheben, leerer Bericht
        self.assertEqual((ys[0], ys[10], ys[11]), (8000, 2000, 2000))
        self.assertEqual(ys[:11], sorted(ys[:11], reverse=True))
        self.assertEqual([r[0] for r in reports], [1] * 11 + [0, 0])
        self.assertEqual(reports[-1], self.mod.touch_report([]))

    def test_touch_eingaben_werden_geprueft(self):
        for msg in ({"cmd": "touch", "x": 10001, "y": 0}, {"cmd": "touch", "x": 0, "y": float("inf")},
                    {"cmd": "swipe", "x1": 0, "y1": 0, "x2": 1, "y2": 1, "ms": float("nan")},
                    {"cmd": "touch", "x": 0, "y": 0, "hold": float("inf")}):
            with self.assertRaises(ValueError):
                self.touch_reports(msg)

    def test_finger_wird_nach_fehler_an_der_letzten_stelle_abgehoben(self):
        sent = self.run_failing({"cmd": "swipe", "x1": 0, "y1": 0, "x2": 0, "y2": 1000, "ms": 64}, fail_on=3)
        self.assertEqual([d for _, d in sent[-2:]], [self.mod.touch_report([(1, 0, 250, False)]), self.mod.touch_report([])])

    def test_grosse_werte_werden_abgelehnt_statt_endlos_zu_laufen(self):
        for msg in ({"cmd": "move", "dx": 769230538, "dy": 0}, {"cmd": "move", "dx": 0, "dy": -5001},
                    {"cmd": "move", "dx": 10, "dy": 10, "step": 0}, {"cmd": "scroll", "amount": 51},
                    {"cmd": "key", "combo": "a", "repeat": 51}, {"cmd": "key", "combo": "a " * 51},
                    {"cmd": "modtap", "mod": "option", "times": 99}):
            with self.assertRaises(ValueError):
                self.run_cmd(msg)

    def test_unbekanntes_layout_wird_abgelehnt(self):
        with self.assertRaisesRegex(ValueError, "Layout"):
            self.run_cmd({"cmd": "layout", "name": "fr"})
        self.assertEqual(self.run_cmd({"cmd": "layout", "name": "us"})[0], {"layout": "us"})


class Steuerung(unittest.TestCase):
    """hid_ctl.py braucht kein winrt."""

    def test_ohne_laufendes_programm_kommt_ein_code(self):
        import socket
        import hid_ctl

        saved = hid_ctl.TOKEN_FILE, hid_ctl.ADDRESS
        with tempfile.TemporaryDirectory() as tmp:
            try:
                hid_ctl.TOKEN_FILE = Path(tmp) / ".token"
                with self.assertRaisesRegex(SystemExit, "^BLUETOOTH_AUS "):
                    hid_ctl.send({"cmd": "status"})
                hid_ctl.TOKEN_FILE.write_text("alt", encoding="utf-8")
                with socket.socket() as s:  # belegt, nimmt aber keine Verbindung an
                    s.bind(("127.0.0.1", 0))
                    hid_ctl.ADDRESS = s.getsockname()
                    with self.assertRaisesRegex(SystemExit, "^BLUETOOTH_AUS "):
                        hid_ctl.send({"cmd": "status"})
            finally:
                hid_ctl.TOKEN_FILE, hid_ctl.ADDRESS = saved

    def test_touch_und_swipe_befehle(self):
        import hid_ctl

        self.assertEqual(hid_ctl.parse(["touch", "10", "20"]), {"cmd": "touch", "x": 10.0, "y": 20.0, "hold": 0.05})
        self.assertEqual(hid_ctl.parse(["touch", "10", "20", "0.8"])["hold"], 0.8)
        self.assertEqual(hid_ctl.parse(["swipe", "1", "2", "3", "4"]),
                         {"cmd": "swipe", "x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0, "ms": 300})

    def test_fehlende_argumente(self):
        import hid_ctl

        for argv in ([], ["swipe", "1", "2"], ["touch", "1"], ["move", "5"]):
            with self.assertRaises(SystemExit):
                hid_ctl.parse(argv)


if __name__ == "__main__":
    unittest.main()
