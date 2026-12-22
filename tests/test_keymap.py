# SPDX-License-Identifier: FSL-1.1-MIT
"""Tastaturberichte pruefen, ohne Bluetooth: keymap.py ist reines Python."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from keymap import CAPSLOCK, LAYOUTS, LETTER_CODES, LETTERS, SHIFT, combo_to_report, text_to_frames, text_to_reports  # noqa: E402

H, I, A = LETTERS["h"], LETTERS["i"], LETTERS["a"]


def keys(frames):
    """Nur die Berichte mit gedrueckter Taste, als (Umschaltbyte, Taste)."""
    return [(m, k[0]) for m, k, _ in frames if k]


UNSHIFTED = {code: ch for ch, (code, m) in LAYOUTS["ch"][0].items() if m == 0}
UMLAUT = dict(zip("aouei", "\u00e4\u00f6\u00fc\u00eb\u00ef"))


def decode(frames, caps=False):
    """iPhone mit Belegung ch nachspielen: Feststelltaste schaltet nur Buchstaben a bis z um, Sondertasten zaehlen nicht."""
    out, pending = [], False
    for _, k, _ in frames:
        if not k:
            continue
        code = k[0]
        if code == CAPSLOCK:
            caps = not caps
            continue
        if code == 0x30:  # Tottaste mit Trema
            pending = True
            continue
        ch = UNSHIFTED[code]
        if pending:
            ch, pending = UMLAUT[ch], False
        if caps and (code in LETTER_CODES):
            ch = ch.upper()
        out.append(ch)
    return "".join(out), caps


class TextToReports(unittest.TestCase):
    def test_reihenfolge_ist_tastencode_dann_umschalttasten(self):
        # Vertauschte Reihenfolge schickte frueher nur Umschaltbytes und keine Taste.
        self.assertEqual(text_to_reports("f", "ch")[0], [(LETTERS["f"], 0)])
        self.assertEqual(text_to_reports("H", "ch")[0], [(H, SHIFT)])

    def test_ch_vertauscht_y_und_z(self):
        self.assertEqual(text_to_reports("z", "ch")[0], [(LETTERS["y"], 0)])

    def test_unbekannte_zeichen_werden_gemeldet(self):
        self.assertEqual(text_to_reports("a\u263a", "ch")[1], ["\u263a"])


class TextToFramesOhneUmschalttasten(unittest.TestCase):
    def test_kein_bericht_traegt_ein_umschaltbyte(self):
        frames, _ = text_to_frames("Hallo Welt", "ch")
        self.assertTrue(all(m == 0 for m, _, _ in frames))

    def test_grossbuchstabe_ueber_feststelltaste(self):
        frames, skipped = text_to_frames("Hi", "ch")
        self.assertEqual(keys(frames), [(0, CAPSLOCK), (0, H), (0, CAPSLOCK), (0, I)])
        self.assertEqual(skipped, [])

    def test_folge_von_grossbuchstaben_schaltet_nur_einmal(self):
        frames, _ = text_to_frames("HI", "ch")
        self.assertEqual(keys(frames), [(0, CAPSLOCK), (0, H), (0, I), (0, CAPSLOCK)])

    def test_feststelltaste_bleibt_nie_eingeschaltet(self):
        for text in ["A", "Ab", "aB", "AB c", "Ä"]:
            frames, _ = text_to_frames(text, "ch")
            self.assertEqual(sum(1 for _, k, _ in frames if k == (CAPSLOCK,)) % 2, 0, text)

    def test_zeichen_mit_umschalttaste_werden_uebersprungen(self):
        frames, skipped = text_to_frames("ja? @", "ch")
        self.assertEqual(skipped, ["?", "@"])
        self.assertEqual(keys(frames)[:2], [(0, LETTERS["j"]), (0, A)])

    def test_jede_taste_wird_wieder_losgelassen(self):
        """Losgelassen ist eine Taste auch, wenn der naechste Bericht eine andere enthaelt; am Ende ist alles los."""
        for text in ("Ab c", "bookkeeper jazz", "\u00c4 \u00ea a"):
            frames, _ = text_to_frames(text, "ch")
            self.assertEqual(frames[-1][:2], (0, ()))
            for (_, a, _), (_, b, _) in zip(frames, frames[1:]):
                self.assertFalse(a and a == b, f"{text}: dieselbe Taste zweimal ohne Loslassen")
                if CAPSLOCK in a:
                    self.assertEqual(b, ())

    def test_fluessig_von_taste_zu_taste(self):
        frames, _ = text_to_frames("hallo", "ch")
        self.assertEqual([len(k) for _, k, _ in frames], [1, 1, 1, 0, 1, 1, 0])  # nur vor dem zweiten l loslassen

    def test_ergebnis_entspricht_dem_text(self):
        for text in ["Ab1C", "A \u00e4", "Hallo Welt", "\u00c4B c", "HALLO WELT", "Guten Morgen zusammen"]:
            for start in (False, True):
                frames, skipped = text_to_frames(text, "ch", caps=start)
                self.assertEqual(skipped, [], text)
                self.assertEqual(decode(frames, start), (text, False), (text, start))

    def test_feststelltaste_nicht_zwischen_tottaste_und_buchstabe(self):
        frames, _ = text_to_frames("\u00c4", "ch")
        self.assertEqual(keys(frames), [(0, CAPSLOCK), (0, 0x30), (0, A), (0, CAPSLOCK)])

    def test_feststelltaste_wird_lange_genug_gehalten(self):
        # Mit 30 ms Haltedauer schrieb das iPhone einen Kleinbuchstaben.
        frames, _ = text_to_frames("Ich", "ch")
        i = next(n for n, (_, k, _) in enumerate(frames) if k == (CAPSLOCK,))
        self.assertGreaterEqual(frames[i][2], 0.12)
        self.assertGreaterEqual(frames[i + 1][2], 0.2)

    def test_pausen_sind_positiv(self):
        frames, _ = text_to_frames("Test", "ch", hold=0.05)
        self.assertTrue(all(p > 0 for *_, p in frames))
        self.assertIn(0.05, [p for *_, p in frames])


class TextToFramesMitUmschalttasten(unittest.TestCase):
    def test_umschalttaste_vor_und_nach_der_taste(self):
        frames, skipped = text_to_frames("?", "ch", modifiers=True)
        q = text_to_reports("?", "ch")[0][0][0]
        self.assertEqual([f[:2] for f in frames], [(SHIFT, ()), (SHIFT, (q,)), (SHIFT, ()), (0, ())])
        self.assertEqual(skipped, [])

    def test_keine_feststelltaste(self):
        frames, _ = text_to_frames("Hi", "ch", modifiers=True)
        self.assertNotIn((CAPSLOCK,), [k for _, k, _ in frames])


class ComboToReport(unittest.TestCase):
    def test_kombination(self):
        self.assertEqual(combo_to_report("cmd+shift+3"), (0x08 | SHIFT, 0x20))

    def test_nur_umschalttaste(self):
        self.assertEqual(combo_to_report("option+"), (0x04, 0))

    def test_unbekannte_taste(self):
        with self.assertRaises(ValueError):
            combo_to_report("hyper")


if __name__ == "__main__":
    unittest.main()
