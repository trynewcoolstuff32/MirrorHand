# SPDX-License-Identifier: FSL-1.1-MIT
"""Zeigersuche und Umrechnung an kuenstlichen Bildern pruefen (ohne iPhone und ohne Fenster)."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

HAS_DEPS = all(importlib.util.find_spec(m) for m in ("numpy", "PIL"))

if HAS_DEPS:
    import numpy as np
    from PIL import Image

    import screen


def canvas(h=1000, w=500, value=255):
    return np.full((h, w, 3), value, dtype=np.uint8)


def disc(a, cx, cy, r=8, value=150):
    yy, xx = np.ogrid[: a.shape[0], : a.shape[1]]
    a[(xx - cx) ** 2 + (yy - cy) ** 2 <= r * r] = value
    return a


def img(a):
    return Image.fromarray(a)


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen: pip install -r requirements-screen.txt")
class DiffFind(unittest.TestCase):
    def test_findet_neuen_zeiger(self):
        p = screen.diff_find(img(canvas()), img(disc(canvas(), 120, 300)))
        self.assertAlmostEqual(p[0], 120, delta=1.5)
        self.assertAlmostEqual(p[1], 300, delta=1.5)

    def test_zeiger_auf_dunklem_grund_hellt_auf(self):
        # Home-Bildschirm mit dunklem Hintergrund: Der Zeiger macht ihn heller, nicht dunkler.
        a = disc(canvas(value=25), 300, 500, r=10, value=110)
        b = disc(canvas(value=25), 340, 500, r=10, value=110)
        p = screen.diff_find(img(a), img(b))
        self.assertAlmostEqual(p[0], 340, delta=2)
        self.assertAlmostEqual(p[1], 500, delta=2)

    def test_alte_lage_wird_ignoriert(self):
        p = screen.diff_find(img(disc(canvas(), 120, 300)), img(disc(canvas(), 260, 640)))
        self.assertAlmostEqual(p[0], 260, delta=1.5)
        self.assertAlmostEqual(p[1], 640, delta=1.5)

    def test_kleine_bewegung_wird_genau_gemessen(self):
        p = screen.diff_find(img(disc(canvas(), 200, 500)), img(disc(canvas(), 206, 500)))
        self.assertAlmostEqual(p[0], 206, delta=2.5)

    def test_grosse_flaeche_ist_kein_zeiger(self):
        b = disc(canvas(), 400, 800, r=35, value=120)  # AssistiveTouch-Knopf blendet ein
        self.assertIsNone(screen.diff_find(img(canvas()), img(b)))
        p = screen.diff_find(img(canvas()), img(disc(b, 100, 200)))
        self.assertAlmostEqual(p[0], 100, delta=1.5)

    def test_schreibmarke_ist_kein_zeiger(self):
        b = canvas()
        b[500:522, 300:302] = 0
        self.assertIsNone(screen.diff_find(img(canvas()), img(b)))

    def test_halb_eingeblendeter_knopf_ist_kein_zeiger(self):
        for value in (37, 140, 255):
            for r in (30, 35):
                for change in (30, 45, 60):
                    ring = disc(canvas(value=value), 400, 700, r=r, value=value + (change if value < 200 else -change))
                    ring = disc(ring, 400, 700, r=r - 9, value=value + (15 if value < 200 else -15))
                    ring = disc(ring, 400, 700, r=r - 16, value=value + (change if value < 200 else -change))
                    self.assertIsNone(screen.diff_find(img(canvas(value=value)), img(ring)), (value, r, change))

    def test_zeiger_in_echter_groesse_bei_kurzen_wegen(self):
        # Alte und neue Lage liegen nebeneinander oder ueberlappen; das ist nicht der grosse AssistiveTouch-Knopf.
        for value, pointer in ((37, 84), (255, 150)):
            for way in (14, 18, 21, 30):
                a = disc(canvas(value=value), 300, 500, r=screen.POINTER / 2, value=pointer)
                b = disc(canvas(value=value), 300 + way, 500, r=screen.POINTER / 2, value=pointer)
                p = screen.diff_find(img(a), img(b))
                self.assertIsNotNone(p, (value, way))
                self.assertLess(np.hypot(p[0] - 300 - way, p[1] - 500), 6, (value, way))

    def test_statusleiste_zaehlt_nur_ohne_andere_fundstelle(self):
        clock = disc(canvas(), 100, 30, r=9)
        self.assertLess(np.hypot(*np.subtract(screen.diff_find(img(canvas()), img(clock)), (100, 30))), 3)
        digits = canvas()
        digits[20:40, 60:72] = 0  # neue Uhrzeit, kein grauer Kreis
        self.assertIsNone(screen.diff_find(img(canvas()), img(digits)))
        both = disc(clock, 300, 500)
        self.assertLess(np.hypot(*np.subtract(screen.diff_find(img(canvas()), img(both)), (300, 500))), 3)

    def test_zeiger_am_rand(self):
        p = screen.diff_find(img(canvas()), img(disc(canvas(), 4, 400)))
        self.assertIsNotNone(p)
        self.assertLess(p[0], 10)

    def test_unterschiedliche_bildgroessen(self):
        self.assertIsNone(screen.diff_find(img(canvas(900)), img(canvas(1000))))


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Umrechnung(unittest.TestCase):
    def test_to_units_kehrt_die_matrix_um(self):
        M = [[0.0, -1.3], [1.3, 0.0]]
        ux, uy = screen.to_units(M, 50, -20)
        self.assertAlmostEqual(M[0][0] * ux + M[0][1] * uy, 50)
        self.assertAlmostEqual(M[1][0] * ux + M[1][1] * uy, -20)

    def test_crop_phone_schneidet_schwarze_raender(self):
        a = np.zeros((1200, 700, 3), dtype=np.uint8)
        a[:1000, 100:600] = 255
        self.assertEqual(screen.crop_phone(a).shape[:2], (1000, 500))

    def test_split_text(self):
        self.assertEqual(
            screen.split_text("Wie? Ja!", {"?", "!"}),
            [("tastatur", "Wie"), ("bildschirm", "?"), ("tastatur", " Ja"), ("bildschirm", "!")],
        )

    def test_zahlenebene_erkennen(self):
        a = canvas(value=210)
        self.assertFalse(screen.on_number_layer(img(a)))
        a[880:930, 80:155] = 255
        self.assertTrue(screen.on_number_layer(img(a)))


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class DunklesDesign(unittest.TestCase):
    def test_zeiger_auf_grauen_tasten_nicht_verschoben(self):
        a = canvas(value=43)
        a[760:860, 180:320] = 107  # dunkle Taste
        b = a.copy()
        yy, xx = np.ogrid[:1000, :500]
        m = (xx - 250) ** 2 + (yy - 800) ** 2 <= 64
        b[m] = (b[m] * 0.6).astype(np.uint8)
        p = screen.diff_find(img(a), img(b))
        self.assertAlmostEqual(p[0], 250, delta=3)
        self.assertAlmostEqual(p[1], 800, delta=3)

    def test_zahlenebene_im_dunklen_design(self):
        a = canvas(value=43)
        self.assertFalse(screen.on_number_layer(img(a)))
        a[880:930, 80:155] = 107
        self.assertTrue(screen.on_number_layer(img(a)))

    def test_zuschnitt_wird_gemerkt(self):
        cache = {}
        hell = np.zeros((1200, 700, 3), dtype=np.uint8)
        hell[:1082, 100:600] = 255  # 500 / 1082 entspricht dem Seitenverhaeltnis des iPhones
        self.assertEqual(screen.crop_phone(hell, cache).shape[:2], (1082, 500))
        dunkel = hell.copy()
        dunkel[:, 100:120] = 0  # dunkles Design: Bildrand schwarz
        self.assertEqual(screen.crop_phone(dunkel, cache).shape[:2], (1082, 500))


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Lesen(unittest.TestCase):
    def test_parse_ocr_rechnet_zurueck(self):
        out = "100 200 50 20\tNachricht senden\nKEIN TAB\n10 10 4 4\tx\n"
        lines = screen.parse_ocr(out, scale=2, dx=5, dy=7)
        self.assertEqual(lines[0], (55.0, 107.0, 25.0, 10.0, "Nachricht senden"))
        self.assertEqual(len(lines), 2)

    def test_find_text_ohne_gross_klein(self):
        lines = [(0, 0, 10, 10, "Neue Notiz"), (300, 600, 40, 10, "Nachricht senden")]
        self.assertEqual(screen.find_text("nachricht", lines), (320, 605))
        self.assertIsNone(screen.find_text("fehlt", lines))

    def test_find_text_verzeiht_ocr_fehler(self):
        # Solche Fehler macht die Windows-OCR bei rot unterstrichenen Woertern und am Textcursor.
        lines = [(40, 490, 260, 30, "Gu+en Morg\ufffdn zusamm3n")]
        self.assertIsNotNone(screen.find_text("Guten Morgen zusammen", lines))
        self.assertIsNone(screen.find_text("ganz anderer satz", lines))
        self.assertEqual(screen.similarity("", "x"), 0.0)

    def test_ganze_woerter_vor_teilstrings_und_kurze_nur_exakt(self):
        lines = [(0, 100, 200, 20, "Nachricht senden"), (0, 600, 80, 20, "Senden")]
        self.assertEqual(screen.find_text("Senden", lines), (40, 610))  # ganze Zeile gewinnt
        self.assertEqual(screen.find_text("senden", lines[:1]), (100, 110))  # ganzes Wort
        self.assertIsNone(screen.find_text("Senden", [(0, 0, 80, 20, "Gesendet")]))  # kurz: nicht unscharf

    def test_runder_knopf_wird_gefunden(self):
        a = disc(canvas(), 437, 900, r=27, value=20)
        a[893:905, 431:443] = 255  # helles Herz in der Mitte
        self.assertEqual(len(screen.dark_buttons(img(a))), 1)
        x, y = screen.dark_buttons(img(a))[0]
        self.assertLess(abs(x - 437) + abs(y - 900), 4)

    def test_klick_toleranz_nur_auf_knoepfen(self):
        a = disc(canvas(), 437, 900, r=27, value=20)
        self.assertTrue(screen.near_dark_button(437, 908, img(a)))
        self.assertFalse(screen.near_dark_button(250, 500, img(a)))

    def test_pille_und_dunkles_foto_sind_keine_knoepfe(self):
        a = canvas()
        a[60:95, 150:260] = 20  # dunkle Pille, zu niedrig fuer einen runden Knopf
        a[300:600, 50:450] = 30  # dunkles Foto
        self.assertEqual(screen.dark_buttons(img(a)), [])


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Run(unittest.TestCase):
    def test_schritte_und_fehler(self):
        saved = screen.time.sleep
        screen.time.sleep = lambda s: None
        try:
            self.assertEqual(screen.execute("run", ["wait 0; wait 0"], {}), "")
            with self.assertRaisesRegex(SystemExit, "schritt 2 .gibts"):
                screen.execute("run", ["wait 0; gibts nicht"], {})
        finally:
            screen.time.sleep = saved


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Schritte(unittest.TestCase):
    def setUp(self):
        self.saved = (screen.time.sleep, screen.ocr, screen.send, screen.grab)
        screen.time.sleep = lambda s: None
        screen.grab = lambda full=False: img(canvas())  # nie der echte Bildschirm

    def tearDown(self):
        screen.time.sleep, screen.ocr, screen.send, screen.grab = self.saved

    def test_text_bleibt_unveraendert(self):
        steps = screen.parse_steps("tap 1 2; text Wie geht's?  \\; gut; key enter")
        self.assertEqual(steps, [("tap", ["1", "2"]), ("text", ["Wie geht's?  ; gut"]), ("key", ["enter"])])

    def test_unbekannte_befehle_und_falsche_argumente_vor_dem_ersten_schritt(self):
        for spec, msg in [("tap 1 2; gibts nicht", "schritt 2 .gibts.: UNBEKANNT"),
                          ("tap 1 2; goto 100", "schritt 2 .goto.: ARGUMENTE 1"),
                          ("wait x", "KEINE_ZAHL"), ("tap 1 2 3", "ARGUMENTE 3"), ("text", "ARGUMENTE 0"),
                          ("goto nan nan", "KEINE_ZAHL"), ("wait inf", "KEINE_ZAHL"), ("wait 1e9", "ZU_LANG"),
                          ("expect Da t=999", "ZU_LANG"), ("key gibtsnicht", "TASTE_UNBEKANNT")]:
            with self.assertRaisesRegex(SystemExit, msg):
                screen.parse_steps(spec)

    def test_zeilenumbruch_trennt_schritte(self):
        # Sonst wuerde "expect Gesendet" mitgetippt und der Umbruch als Enter gesendet.
        self.assertEqual(screen.parse_steps("text Hallo\nexpect Gesendet"),
                         [("text", ["Hallo"]), ("expect", ["Gesendet"])])

    def test_alle_schritte_werden_vorher_geprueft(self):
        with self.assertRaisesRegex(SystemExit, "schritt 2 .goto.: EINGABE"):
            screen.parse_steps("wait 0; goto 'offen")
        with self.assertRaisesRegex(SystemExit, "schritt 1 .shot.: GESPERRT"):
            screen.execute("run", ["shot x.png; wait 0"], {}, blocked=frozenset({"shot"}))

    def test_expect_wartet_bis_der_text_stillsteht(self):
        """Eine neue Seite schiebt sich herein: Erst die zweite Lesung an derselben Stelle zaehlt."""
        lagen, saved = iter([300, 120, 5, 5, 5]), (screen.ocr, screen.time.sleep, screen.still)
        try:
            screen.ocr = lambda *a, **k: [(next(lagen), 0, 10, 10, "Senden")]
            screen.still = lambda a, b, box: False
            screen.time.sleep = lambda s: None
            self.assertEqual(screen.execute("expect", ["Senden"], {}), "da 10,5")
        finally:
            screen.ocr, screen.time.sleep, screen.still = saved
        self.assertEqual(len(list(lagen)), 1)

    def test_expect_uebersteht_den_wechsel_zurueck(self):
        """Nach "home" zeigt das Spiegelbild noch kurz das eigene Bild der App."""
        folge, saved = iter(["APP_BILD x", "SPIEGELBILD_SCHWARZ", None, None]), (screen.ocr, screen.time.sleep)

        def ocr(*a, **k):
            fehler = next(folge)
            if fehler:
                raise SystemExit(fehler)
            return [(0, 0, 10, 10, "Suchen")]

        try:
            screen.ocr, screen.time.sleep = ocr, lambda s: None
            self.assertEqual(screen.execute("expect", ["Suchen"], {}), "da 5,5")
            screen.ocr = lambda *a, **k: (_ for _ in ()).throw(SystemExit("KEIN_SPIEGELFENSTER"))
            with self.assertRaisesRegex(SystemExit, "^KEIN_SPIEGELFENSTER"):
                screen.execute("expect", ["Suchen"], {})
        finally:
            screen.ocr, screen.time.sleep = saved

    def test_still_schaut_nur_auf_die_stelle_mit_dem_text(self):
        a = np.full((1000, 500, 3), 30, np.uint8)
        a[195:205, 100:180] = 230
        woanders, verschoben = a.copy(), np.roll(a, 12, axis=1)
        woanders[600:700] = 200  # ein Video weiter unten laeuft weiter
        self.assertTrue(screen.still(img(a), img(woanders), (100, 195, 80, 10)))
        self.assertFalse(screen.still(img(a), img(verschoben), (100, 195, 80, 10)))

    def test_still_bemerkt_auch_kurze_und_verschwundene_texte(self):
        from PIL import ImageDraw, ImageFont

        font = ImageFont.truetype(str(screen.SYSTEM32.parent / "Fonts/segoeui.ttf"), 20)
        for text, fg, bg in (("5", "black", "white"), ("Ja", (10, 132, 255), "black"), ("OK", (140, 140, 140), "white"), ("5", "white", (10, 80, 200))):
            def zeichne(x, t=text):
                i = screen.Image.new("RGB", (500, 200), bg)
                ImageDraw.Draw(i).text((x, 80), t, font=font, fill=fg)
                return i

            a = zeichne(200)
            box = ImageDraw.Draw(a).textbbox((200, 80), text, font=font)
            box = (box[0], box[1], box[2] - box[0], box[3] - box[1])
            self.assertTrue(screen.still(a, zeichne(200), box), text)
            for anders in (zeichne(212), zeichne(188), zeichne(240), zeichne(0, "")):
                self.assertFalse(screen.still(a, anders, box), text)

    def test_expect_liest_ein_unveraendertes_bild_nur_einmal(self):
        gelesen, saved = [], (screen.ocr, screen.time.sleep)
        try:
            screen.ocr = lambda *a, **k: gelesen.append(k["scale"]) or [(0, 0, 10, 10, "Senden")]
            screen.time.sleep = lambda s: None
            self.assertEqual(screen.execute("expect", ["Senden"], {}), "da 5,5")
        finally:
            screen.ocr, screen.time.sleep = saved
        self.assertEqual(gelesen, [screen.QUICK_SCALE])

    def test_expect_mit_zeitgrenze(self):
        screen.ocr = lambda *a, **k: [(0, 0, 10, 10, "Seite 3")]
        self.assertEqual(screen.execute("expect", ["Seite 3"], {}), "da 5,5")  # Zahl gehoert zum Text
        with self.assertRaisesRegex(SystemExit, "NICHT_ERSCHIENEN Fehlt sichtbar: Seite 3"):
            screen.execute("expect", ["Fehlt t=0"], {})

    def test_text_mit_zeichen_bricht_ab_wenn_tastatur_zu(self):
        screen.send = lambda msg: {"layout": "ch"}
        screen.ocr = lambda *a, **k: []
        self.assertFalse(screen.keyboard_open())
        with self.assertRaisesRegex(SystemExit, "TASTATUR_ZU"):
            screen.type_text("Hallo?", {})
        screen.ocr = lambda *a, **k: [(0, 0, 10, 10, "123")]
        self.assertTrue(screen.keyboard_open())


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Touch(unittest.TestCase):
    def setUp(self):
        self.saved = (screen.time.sleep, screen.send, screen.grab)
        self.sent = []
        screen.time.sleep = lambda s: None
        screen.send = lambda msg: self.sent.append(msg) or {"ok": True}

        def no_grab(*a, **k):
            raise AssertionError("Im Touch-Modus wird kein Bild gebraucht")

        screen.grab = no_grab

    def tearDown(self):
        screen.time.sleep, screen.send, screen.grab = self.saved

    def test_umrechnung_deckt_den_ganzen_bildschirm_ab(self):
        self.assertEqual(screen.to_touch(0, 0), (0, 0))
        self.assertEqual(screen.to_touch(screen.WIDTH, screen.SCREEN_H), (10000, 10000))
        self.assertEqual(screen.to_touch(250, screen.SCREEN_H / 2), (5000, 5000))
        self.assertEqual(screen.to_touch(501, -1), (10000, 0))  # knapp daneben wird an den Rand gelegt
        with self.assertRaisesRegex(SystemExit, "AUSSERHALB"):
            screen.to_touch(250, 1200)

    def test_tippen_ohne_zeiger(self):
        st = {"touch": True}
        self.assertEqual(screen.execute("tap", ["250", "541", "100", "100"], st), "tippt 100,100")
        self.assertEqual([m["cmd"] for m in self.sent], ["touch", "touch"])
        self.assertEqual((self.sent[0]["x"], self.sent[0]["y"]), (5000, round(541 / screen.SCREEN_H * 10000)))

    def test_lange_druecken_und_wischen(self):
        st = {"touch": True}
        self.assertEqual(screen.execute("hold", ["250", "541", "1.5"], st), "gehalten 250,541")
        self.assertEqual(self.sent[-1]["hold"], 1.5)
        self.assertEqual(screen.execute("swipe", ["250", "900", "250", "200"], st), "")
        self.assertEqual(self.sent[-1]["cmd"], "swipe")
        self.assertEqual((self.sent[-1]["y1"], self.sent[-1]["ms"]), (round(900 / screen.SCREEN_H * 10000), 300))

    def test_wischen_mit_der_maus_zieht_bei_gedrueckter_taste(self):
        saved = screen.goto
        screen.goto = lambda x, y, st, *a, **k: screen.Pos(x, y)
        try:
            screen.execute("swipe", ["420", "640", "90", "640"], {"M": [[1.0, 0.0], [0.0, 1.0]]})
        finally:
            screen.goto = saved
        self.assertEqual([m["cmd"] for m in self.sent], ["down", "move", "up"])
        self.assertEqual((self.sent[1]["dx"], self.sent[1]["dy"]), (-314, 0))  # 330 px bei 1.05 px je Einheit

    def test_scroll_und_ausschnitt_mit_kommazahlen(self):
        self.assertEqual(screen.execute("scroll", ["-3"], {}), "")
        self.assertEqual(self.sent, [{"cmd": "scroll", "amount": -3}])
        saved = screen.ocr
        screen.ocr = lambda img=None, box=None: [(0, 0, 1, 1, f"box {box}")]
        try:
            self.assertEqual(screen.execute("read", ["1.5", "2", "30", "40"], {}), "box (1, 2, 30, 40)")
        finally:
            screen.ocr = saved

    def test_kommandozeile_prueft_argumente(self):
        with self.assertRaisesRegex(SystemExit, "mode: MODUS"):
            screen.main(["mode", "stift"])
        with self.assertRaisesRegex(SystemExit, "hold: BEREICH"):
            screen.main(["hold", "1", "2", "30"])

    def test_home_ueber_die_home_taste(self):
        self.assertEqual(screen.execute("home", [], {}), "")
        self.assertEqual(self.sent, [{"cmd": "consumer", "usage": "home"}])
        with self.assertRaisesRegex(SystemExit, "ARGUMENTE 1"):
            screen.parse_steps("home jetzt")

    def test_modus_wird_gemerkt(self):
        st = {}
        self.assertEqual(screen.execute("mode", [], st), "mouse")
        self.assertEqual(screen.execute("mode", ["touch"], st), "touch")
        self.assertTrue(st["touch"])
        self.assertEqual(screen.execute("mode", ["mouse"], st), "mouse")

    def test_eingaben_werden_vorher_geprueft(self):
        for spec, msg in [("hold 1 2 9", "BEREICH"), ("swipe 1 2 3 4 9999", "BEREICH"), ("swipe 1 2 3 4 0", "BEREICH"),
                          ("hold 1 2 -1", "BEREICH"), ("goto 1e9 1e9", "AUSSERHALB"), ("tap 100 100 100 5000", "AUSSERHALB"),
                          ("swipe 1 2 3 -400", "AUSSERHALB"), ("scroll 99", "BEREICH"),
                          ("mode stift", "MODUS"), ("swipe 1 2 3", "ARGUMENTE 3"), ("hold 1", "ARGUMENTE 1")]:
            with self.assertRaisesRegex(SystemExit, msg):
                screen.parse_steps(spec)


class FakePhone:
    """Simuliert Zeiger und Spiegelbild: Mauseinheiten wirken ueber die Matrix M_true auf die Lage."""

    def __init__(self, M_true, pos, dark=None):
        self.M, self.pos, self.dark, self.clicks = np.array(M_true, float), np.array(pos, float), dark, []

    def move(self, dx, dy, step=8, delay=0.0):
        self.pos = np.clip(self.pos + self.M @ np.array([dx, dy], float), 0, [499, 999])

    def grab(self, full=False):
        a = canvas()
        if self.dark:
            x0, y0, x1, y1 = self.dark
            a[y0:y1, x0:x1] = 0
        yy, xx = np.ogrid[:1000, :500]
        m = (xx - self.pos[0]) ** 2 + (yy - self.pos[1]) ** 2 <= 110
        a[m] = (a[m] * 0.6).astype(np.uint8)
        return img(a)


class IosPhone(FakePhone):
    """Zeigerbeschleunigung wie am iPhone gemessen: Der Massstab haengt vom Tempo der Schritte ab."""

    looks = 0

    def move(self, dx, dy, step=8, delay=0.0):
        speed = np.hypot(min(abs(dx), step), min(abs(dy), step))
        gain = float(np.interp(speed, [8, 14, 20, 30, 45, 70], [0.87, 0.99, 1.05, 1.33, 1.84, 2.125]))
        super().move(dx * gain, dy * gain)

    def grab(self, full=False):
        self.looks += 1
        return super().grab(full)


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Verzoegerung(unittest.TestCase):
    """Das Spiegelbild hinkt nach: Nach einer Eingabe zeigt ein sofort gelesenes Bild noch den alten Stand."""

    def setUp(self):
        self.saved = (screen.time.sleep, screen.time.time, screen.grab, screen.hid_ctl.send, screen._sent)
        self.now, self.waits = 1000.0, []
        screen.time.time = lambda: self.now
        screen.time.sleep = self.waits.append
        screen.grab = lambda full=False: "bild"
        screen.hid_ctl.send = lambda msg: {"ok": True}
        screen._sent = 0.0

    def tearDown(self):
        screen.time.sleep, screen.time.time, screen.grab, screen.hid_ctl.send, screen._sent = self.saved

    def test_nach_einem_klick_wartet_das_lesen(self):
        screen.click()
        self.now += 0.2
        self.assertEqual(screen.fresh(), "bild")
        self.assertAlmostEqual(self.waits[-1], screen.LAG - 0.2)

    def test_ohne_neue_eingabe_wird_nicht_gewartet(self):
        screen.click()
        self.now += 5
        screen.send({"cmd": "status"})
        screen.fresh()
        self.assertEqual(self.waits[-1], 0.0)


class LagPhone:
    """Wie das echte iPhone: Das Spiegelbild hinkt nach, wechselt zehnmal pro Sekunde, und eine Fahrt braucht Zeit."""

    def __init__(self, pos, lag=0.55, speed=1.0, sideways=False, dark=None, ratio=1.75):
        """ratio: Massstab der grossen Schritte im Verhaeltnis zu dem mit 20 Einheiten; bei anderem Zeigertempo unbekannt."""
        self.now, self.lag, self.speed, self.sideways, self.dark, self.ratio = 1000.0, lag, speed, sideways, dark, ratio
        self.path, self.clicks, self.looks = [(0.0, np.array(pos, float))], [], 0

    @property
    def pos(self):
        return self.path[-1][1]

    def send(self, msg):
        if msg["cmd"] == "move":
            dx, dy, step = msg["dx"], msg["dy"], msg["step"]
            speed = np.hypot(min(abs(dx), step), min(abs(dy), step))
            gain = self.speed * float(np.interp(speed, [8, 14, 20, 45], [0.87, 0.99, 1.05, 1.05 * self.ratio]))
            way = np.array([-dy, dx] if self.sideways else [dx, dy], float) * gain
            start = self.pos
            # Der Befehl ist schnell fertig, das iPhone bekommt die Berichte aber erst nach und nach.
            t, n = max(self.now, self.path[-1][0]), int(np.ceil(max(abs(dx), abs(dy)) / step))
            pause = max(0.016, msg.get("delay", 0.012))
            for k in range(1, n + 1):
                self.path.append((t + k * pause, np.clip(start + way * k / n, 0, [499, 999])))
            self.now += n * (0.003 + msg.get("delay", 0.012))
        elif msg["cmd"] == "click":
            self.clicks.append(self.pos.copy())
        return {"ok": True}

    def sleep(self, s):
        self.now += max(s, 0)

    def grab(self, full=False):
        self.now += 0.045
        self.looks += 1
        t = np.floor((self.now - self.lag) * 10) / 10
        x, y = next(p for when, p in reversed(self.path) if when <= t)
        a = canvas()
        if self.dark:
            x0, y0, x1, y1 = self.dark
            a[y0:y1, x0:x1] = 0
        yy, xx = np.ogrid[:1000, :500]
        m = (xx - x) ** 2 + (yy - y) ** 2 <= 110
        a[m] = (a[m] * 0.6).astype(np.uint8)
        return img(a)


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class MitVerzoegerung(unittest.TestCase):
    """Ganze Ablaeufe ueber execute: Zaehlt, wo der Klick wirklich landet, nicht was die Antwort sagt."""

    def setUp(self):
        self.saved = (screen.time.sleep, screen.time.time, screen.grab, screen.hid_ctl.send, screen._sent)

    def tearDown(self):
        screen.time.sleep, screen.time.time, screen.grab, screen.hid_ctl.send, screen._sent = self.saved

    def run_steps(self, phone, steps, st=None):
        self.stelle_um(phone)
        st = {"M": [[0.87, 0.0], [0.0, 0.87]]} if st is None else st
        return screen.execute("run", [steps], st), st

    def stelle_um(self, phone):
        screen.time.sleep, screen.time.time = phone.sleep, lambda: phone.now
        screen.grab, screen.hid_ctl.send, screen._sent, screen._queue = phone.grab, phone.send, 0.0, 0.0

    def assertHits(self, phone, *want, tol=20):
        self.assertEqual(len(phone.clicks), len(want))
        for got, w in zip(phone.clicks, want, strict=True):
            self.assertLess(np.abs(got - w).max(), tol, f"Klick bei {got}, Ziel {w}")

    def test_klicks_treffen_trotz_verzoegerung(self):
        phone = LagPhone((250, 500))
        self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750; tap 400 300")
        self.assertHits(phone, (100, 200), (350, 600), (120, 750), (400, 300))

    def test_spaetere_klicks_sparen_das_nachmessen(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750; goto 250 500; goto 253 503")
        self.assertTrue(st["_sure_coarse"])
        looks = phone.looks
        screen.tap([(100, 850)], st)
        self.assertLessEqual(phone.looks - looks, 1)  # nur der Blick auf den Knopf, keiner auf den Zeiger
        self.assertLess(np.abs(phone.clicks[-1] - [100, 850]).max(), 13)

    def test_unbekannte_beschleunigung_ueber_mehrere_aufrufe(self):
        """Wie ueber MCP: Zwischen den Aufrufen wird gespeichert und geladen, und ein Wischen ist dabei.
        Eine blosse Schaetzung des Massstabs darf dabei nie zur Gewissheit werden."""
        saved = screen.STATE_FILE
        rng = np.random.default_rng(31)
        with tempfile.TemporaryDirectory() as d:
            try:
                screen.STATE_FILE = Path(d) / "state.json"
                for ratio in (1.0, 1.4, 2.2):
                    for _ in range(2):
                        screen.STATE_FILE.unlink(missing_ok=True)
                        screen._memory.clear()
                        phone, want = LagPhone(rng.integers((60, 100), (440, 900)), ratio=ratio), []
                        for _ in range(3):
                            ziele = rng.integers((40, 90), (460, 900), size=(3, 2))
                            self.stelle_um(phone)
                            st = screen.resume()
                            steps = [f"tap {x} {y}" for x, y in ziele]
                            steps.insert(2, "swipe 250 800 250 400")
                            screen.execute("run", ["; ".join(steps)], st)
                            screen.pause(st)
                            want += [tuple(z) for z in ziele]
                            phone.now += 5
                        for got, w in zip(phone.clicks, want, strict=True):
                            self.assertLess(np.abs(got - w).max(), 16, f"Verhaeltnis {ratio}: Klick bei {got}, Ziel {w}")
            finally:
                screen.STATE_FILE = saved
                screen._memory.clear()

    def test_wischen_nach_einer_pause_prueft_den_start(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "tap 100 200; tap 350 600; goto 200 800")
        phone.now += 60
        phone.path.append((phone.now, np.array([362.0, 300.0])))  # jemand hat die Maus bewegt
        phone.sleep(2.0)
        downs, send = [], phone.send
        screen.hid_ctl.send = lambda msg: (downs.append(phone.pos.copy()) if msg["cmd"] == "down" else None, send(msg))[1]
        screen.execute("run", ["swipe 229 829 229 500"], st)
        self.assertLess(np.abs(downs[0] - [229, 829]).max(), 31)

    def test_naechster_aufruf_kennt_die_lage_noch(self):
        saved, locate = screen.STATE_FILE, screen.locate
        with tempfile.TemporaryDirectory() as d:
            try:
                screen.STATE_FILE = Path(d) / "state.json"
                phone = LagPhone((250, 500))
                self.stelle_um(phone)
                st = screen.resume()
                screen.execute("run", ["tap 100 200; tap 350 600"], st)
                screen.pause(st)
                screen.locate = lambda st: self.fail("neu gesucht")
                phone.now += 5
                screen.execute("run", ["tap 120 300"], screen.resume())
                self.assertLess(np.abs(phone.clicks[-1] - [120, 300]).max(), 13)
            finally:
                screen.STATE_FILE, screen.locate = saved, locate
                screen._memory.clear()

    def test_nach_einer_pause_ohne_neue_suche(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750")
        locate = screen.locate
        try:
            screen.locate = lambda st: self.fail("neu gesucht, obwohl die Lage bekannt ist")
            phone.now += 60  # die KI denkt nach
            screen.tap([(400, 300)], st)
        finally:
            screen.locate = locate
        self.assertLess(np.abs(phone.clicks[-1] - [400, 300]).max(), 13)

    def test_nach_einer_pause_woanders(self):
        """In der Pause hat ein Mensch die Maus bewegt: Die Vermutung ist falsch, der Klick trifft trotzdem."""
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750")
        phone.now += 60
        phone.path.append((phone.now, np.array([300.0, 400.0])))
        phone.sleep(2.0)
        screen.tap([(400, 200)], st)
        self.assertLess(np.abs(phone.clicks[-1] - [400, 200]).max(), 13)

    def test_ankunft_wird_frueh_erkannt(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "goto 100 200; goto 350 600")
        st["_sure"] = st["_sure_coarse"] = False
        start = phone.now
        screen.goto(120, 750, st)
        self.assertLess(phone.now - start, screen.LAG + screen.LAG + 0.35)  # ein Blick vorher, einer nachher

    def test_wischen_merkt_sich_das_ende(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "tap 100 200; goto 400 700; swipe 400 700 120 700")
        self.assertLess(np.abs(np.array(st["_pos"][0][:2]) - phone.pos).max(), 12)
        self.assertGreater(st["_err"], 2.0 + 0.9 * screen.FAST_ERROR * 280)

    def test_langsameres_spiegelbild(self):
        phone = LagPhone((250, 500), lag=0.8)
        self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750; tap 400 300")
        self.assertHits(phone, (100, 200), (350, 600), (120, 750), (400, 300))

    def test_anstossen_am_rand_ist_keine_messung(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "goto 100 500; goto 540 500; goto 100 500; goto 540 500")
        self.assertAlmostEqual(st["coarse"], 1.84, delta=0.05)

    def test_ungemessene_lage_reicht_nicht_fuer_eine_blinde_fahrt(self):
        phone = LagPhone((300, 400))
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "_sure": True}
        st["_pos"], st["_err"] = (screen.Pos(100, 100, False), phone.now), 2.0
        self.run_steps(phone, "tap 250 700", st)
        self.assertHits(phone, (250, 700))

    def test_tippen_korrigiert_ab_der_toleranz(self):
        phone = LagPhone((250, 500))
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "_pos": (screen.Pos(250, 500), phone.now), "_err": 2.0}
        self.run_steps(phone, "tap 250 516", st)
        self.assertHits(phone, (250, 516), tol=8)

    def test_messen_setzt_die_abweichung_zurueck(self):
        phone = LagPhone((250, 500))
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "_pos": (screen.Pos(250, 500), phone.now), "_err": 11.0}
        self.run_steps(phone, "goto 100 250", st)
        self.assertEqual(st["_err"], 2.0)

    def test_texterkennung_nimmt_ein_frisches_bild(self):
        saved, screen.fresh = screen.fresh, lambda: (_ for _ in ()).throw(LookupError)
        try:
            self.assertRaises(LookupError, screen.ocr)
        finally:
            screen.fresh = saved

    def test_where_und_calib_verschieben_die_gemerkte_lage(self):
        for extra in ("where", "calib"):
            phone = LagPhone((250, 500))
            _, st = self.run_steps(phone, f"tap 100 200; tap 350 600; {extra}")
            self.assertLess(np.abs(np.array(st["_pos"][0][:2]) - phone.pos).max(), 3, extra)

    def test_where_in_der_ecke_fuehrt_nicht_zum_fehlklick(self):
        phone = LagPhone((250, 500), dark=(300, 700, 500, 1000))
        self.run_steps(phone, "tap 100 200; tap 400 800; where; tap 250 300")
        self.assertHits(phone, (100, 200), (400, 800), (250, 300))

    def test_anderes_zeigertempo(self):
        for speed in (0.4, 0.5, 1.6):
            phone = LagPhone((250, 500), speed=speed)
            self.run_steps(phone, "tap 100 200; tap 350 600; tap 100 700; tap 300 350")
            self.assertHits(phone, (100, 200), (350, 600), (100, 700), (300, 350))

    def test_schraege_matrix_fuehrt_lange_fahrten_nicht_vorbei(self):
        c, s = 0.87 * np.cos(0.14), 0.87 * np.sin(0.14)  # 8 Grad
        phone = LagPhone((250, 500))
        self.run_steps(phone, "tap 100 200; tap 350 600; tap 100 700", {"M": [[c, -s], [s, c]]})
        self.assertHits(phone, (100, 200), (350, 600), (100, 700))

    def test_ziel_ausserhalb_wird_am_rand_gemerkt(self):
        for steps in ("goto 540 500; tap 250 500", "goto -40 500; tap 250 500", "goto 100 700; swipe 100 700 -40 700; tap 250 500"):
            phone = LagPhone((250, 400))
            self.run_steps(phone, "goto 100 200; goto 350 600; " + steps)
            self.assertHits(phone, (250, 500))

    def test_erster_start_ohne_einmessen(self):
        with tempfile.TemporaryDirectory() as d:
            saved, screen.STATE_FILE = screen.STATE_FILE, Path(d) / "fehlt.json"
            try:
                st = screen.load_state()
            finally:
                screen.STATE_FILE = saved
        self.assertGreater(st["M"][0][0], 0)  # aufrecht
        phone = LagPhone((250, 500))
        self.run_steps(phone, "tap 100 200; tap 350 600", st)
        self.assertHits(phone, (100, 200), (350, 600))

    def test_gedrehtes_iphone_wird_neu_eingemessen(self):
        phone = LagPhone((250, 500), sideways=True)
        _, st = self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 700")
        self.assertHits(phone, (100, 200), (350, 600), (120, 700))
        self.assertGreater(abs(st["M"][1][0]), abs(st["M"][0][0]))

    def test_nie_gesehener_zeiger_steht_in_der_antwort(self):
        for step in ("tap 250 300", "hold 250 300", "where", "swipe 400 700 100 700"):
            phone = LagPhone((250, 500), dark=(0, 0, 500, 1000))
            out, _ = self.run_steps(phone, step)
            self.assertRegex(out, r"geschaetzt$", step)
        phone = LagPhone((250, 500), dark=(0, 0, 500, 560))
        out, _ = self.run_steps(phone, "tap 250 100 250 800")  # erster Punkt nie gesehen, zweiter schon
        self.assertRegex(out, r"geschaetzt$")
        phone = LagPhone((250, 500))
        out, _ = self.run_steps(phone, "tap 250 300")
        self.assertNotIn("geschaetzt", out)

    def test_dunkles_ziel_bekommt_nur_einen_blinden_schubs(self):
        phone = LagPhone((250, 500), dark=(200, 270, 300, 330))
        self.run_steps(phone, "tap 250 300")
        self.assertHits(phone, (250, 300), tol=15)

    def test_eingerastetes_einmessen_wird_abgelehnt(self):
        phone = LagPhone((250, 500))
        send = phone.send

        def slanted(msg):
            r = send(msg)
            if msg["cmd"] == "move" and msg["dy"]:
                phone.path[-1] = (phone.now, phone.path[-1][1] + [14.0, 0.0])
            return r

        phone.send = slanted
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "_pos": (screen.Pos(250, 500), phone.now), "_err": 2.0}
        with self.assertRaisesRegex(SystemExit, "EINMESSEN_FEHLGESCHLAGEN"):
            self.run_steps(phone, "calib", st)
        self.assertEqual(st["M"], [[0.87, 0.0], [0.0, 0.87]])
        self.assertNotIn("_pos", st)  # die Messfahrten haben den Zeiger verschoben

    def test_ungleich_lange_achsen_werden_abgelehnt(self):
        phone = LagPhone((250, 500))
        send = phone.send

        def longer(msg):
            r = send(msg)
            if msg["cmd"] == "move" and msg["dy"]:
                phone.path[-1] = (phone.now, phone.path[-1][1] + [0.0, float(np.sign(msg["dy"])) * 20])
            return r

        phone.send = longer
        with self.assertRaisesRegex(SystemExit, "schief"):
            self.run_steps(phone, "calib")

    def test_einmessen_verwirft_den_alten_massstab(self):
        phone = LagPhone((250, 500))
        _, st = self.run_steps(phone, "calib", {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 2.0, "_sure": True})
        self.assertAlmostEqual(st["fast"], 1.05, delta=0.08)
        self.assertFalse(st["_sure"])

    def test_lesen_nach_einem_klick_nimmt_ein_frisches_bild(self):
        saved, seen = screen.ocr, []
        phone = LagPhone((250, 500))
        try:
            with tempfile.TemporaryDirectory() as d:
                for step in ("look", f"shot {Path(d).as_posix()}/a.png"):
                    screen.ocr = lambda *a, **k: []
                    self.run_steps(phone, "click", {})
                    clicked = phone.now
                    self.run_steps(phone, "wait 0", {})
                    screen._sent = clicked
                    screen.execute(*[(c, a) for c, a in screen.parse_steps(step)][0], {})
                    seen.append(phone.now - clicked)
        finally:
            screen.ocr = saved
        self.assertGreaterEqual(min(seen), screen.LAG)

    def test_massstab_bleibt_gespeichert(self):
        with tempfile.TemporaryDirectory() as d:
            saved, screen.STATE_FILE = screen.STATE_FILE, Path(d) / "s.json"
            try:
                phone = LagPhone((250, 500), speed=1.3)
                _, st = self.run_steps(phone, "tap 100 200; tap 350 600; tap 120 750")
                screen.save_state(st)
                self.assertAlmostEqual(screen.load_state()["coarse"], st["coarse"])
            finally:
                screen.STATE_FILE = saved


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class GemerkterRahmen(unittest.TestCase):
    def test_querformat_wird_gemeldet(self):
        cache = {"900x1082": [200, 700, 1082]}
        quer = np.zeros((1082, 900, 3), np.uint8)
        quer[340:740] = 90
        with self.assertRaisesRegex(SystemExit, "^QUERFORMAT "):
            screen.crop_phone(quer, cache)
        app = np.zeros((1082, 900, 3), np.uint8)
        app[288:794] = 90  # 16:9: eigenes Bild einer App fuer den Fernseher
        with self.assertRaisesRegex(SystemExit, "^APP_BILD "):
            screen.crop_phone(app, cache)
        breit = np.zeros((1351, 3440, 3), np.uint8)  # Fenster maximiert: Das Bild reicht bis oben
        breit[:, 520:2920] = 90
        with self.assertRaisesRegex(SystemExit, "^APP_BILD "):
            screen.crop_phone(breit, {"3440x1351": [1408, 2032, 1351]})
        schmal = np.zeros((1082, 900, 3), np.uint8)  # gemerkter Rahmen etwas zu schmal: kein Fehlalarm
        schmal[340:640, 198:702] = 90
        screen.crop_phone(schmal, cache)
        hoch = np.zeros((1082, 900, 3), np.uint8)
        hoch[340:740, 200:700] = 90  # ein Video im Hochformat, oben und unten schwarz
        self.assertEqual(screen.crop_phone(hoch, cache).shape[:2], (1082, 500))

    def test_inhalt_ausserhalb_ersetzt_den_rahmen(self):
        a = np.zeros((1200, 900, 3), np.uint8)
        small, big = (round(600 * screen.PHONE_RATIO), 600), (round(1100 * screen.PHONE_RATIO), 1100)
        cache = {"900x1200": [100, 100 + small[0], small[1]]}
        a[: small[1], 100: 100 + small[0]] = 200
        self.assertEqual(screen.crop_phone(a, cache).shape[:2], (small[1], small[0]))
        a[: big[1], 50: 50 + big[0]] = 200
        self.assertEqual(screen.crop_phone(a, cache).shape[:2], (big[1], big[0]))


class SnapPhone(FakePhone):
    """Wie iOS bei Knoepfen: Naehert sich der Zeiger dem Knopf, springt er auf dessen Mitte."""

    def __init__(self, M_true, pos, snap):
        super().__init__(M_true, pos)
        self.snap = np.array(snap, float)

    def move(self, dx, dy, step=8, delay=0.0):
        super().move(dx, dy, step)
        if np.hypot(*(self.pos - self.snap)) < 15:
            self.pos = self.snap.copy()


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen")
class Regelung(unittest.TestCase):
    def test_zeiger_auf_knopf_festgehalten_gilt_als_erreicht(self):
        phone = SnapPhone([[1, 0], [0, 1]], (300, 400), snap=(112, 134))
        self.use(phone)
        pos = screen.goto(120, 135, {"M": [[1.0, 0.0], [0.0, 1.0]]}, pos=(300, 400))
        self.assertLess(np.hypot(pos[0] - 112, pos[1] - 134), 3)

    def test_wandernde_hervorhebung_neben_dem_ziel_gilt_als_erreicht(self):
        phone = SnapPhone([[1, 0], [0, 1]], (300, 400), snap=(112, 134))
        flip = [0]

        def move(dx, dy, step=8, delay=0.0):
            SnapPhone.move(phone, dx, dy, step)
            if np.hypot(*(phone.pos - [114, 136])) < 4:
                flip[0] ^= 1
                phone.pos = np.array([112.0, 134.0]) + 5 * flip[0]

        phone.move = move
        self.use(phone)
        pos = screen.goto(120, 135, {"M": [[1.0, 0.0], [0.0, 1.0]]}, pos=(300, 400))
        self.assertLess(np.hypot(pos[0] - 120, pos[1] - 135), screen.SNAP_TOL * 1.5)

    def test_weiter_als_snap_tol_bleibt_ein_fehler(self):
        # Sichtbarer Zeiger, der nie naeher als 30 px herankommt (etwa am Rand eingeklemmt).
        phone = FakePhone([[1, 0], [0, 1]], (300, 400))
        spots = iter([(150, 170), (156, 176), (162, 168)] * 10)
        phone.move = lambda dx, dy, step=8, delay=0.0: setattr(phone, "pos", np.array(next(spots), float))
        self.use(phone)
        with self.assertRaisesRegex(SystemExit, "NICHT_ERREICHT"):
            screen.goto(120, 135, {"M": [[1.0, 0.0], [0.0, 1.0]]}, pos=(300, 400))

    def test_zweites_tippen_sucht_den_zeiger_nicht_neu(self):
        phone = FakePhone([[1, 0], [0, 1]], (300, 400))
        self.use(phone)
        clicks, saved = [], (screen.click, screen.locate, screen.near_dark_button)
        found = []
        screen.click = lambda: clicks.append(phone.pos.copy())
        screen.locate = lambda st: found.append(1) or saved[1](st)
        screen.near_dark_button = lambda *a: False
        try:
            st = {"M": [[1.0, 0.0], [0.0, 1.0]]}
            screen.execute("run", ["tap 100 200; tap 350 600; tap 100 200"], st)
        finally:
            screen.click, screen.locate, screen.near_dark_button = saved
        self.assertEqual(len(found), 1)
        for got, want in zip(clicks, [(100, 200), (350, 600), (100, 200)], strict=True):
            self.assertLessEqual(np.abs(got - want).max(), screen.TAP_TOL)

    def test_eingemessen_faehrt_er_ohne_hinsehen_und_trifft(self):
        phone = IosPhone([[1, 0], [0, 1]], (250, 500))
        self.use(phone)
        st = {"M": [[0.87, 0.0], [0.0, 0.87]]}
        screen.remember(st, (250, 500))
        for x, y in ((80, 800), (400, 300), (100, 350)):
            screen.goto(x, y, st)
        self.assertTrue(st["_sure_coarse"])
        phone.looks = 0
        screen.goto(300, 500, st, tol=20)
        self.assertEqual(phone.looks, 0)
        self.assertLess(np.hypot(*(phone.pos - [300, 500])), 20)

    def test_ohne_hinsehen_nur_solange_die_abweichung_klein_bleibt(self):
        phone = IosPhone([[1, 0], [0, 1]], (250, 500))
        self.use(phone)
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 1.05, "_sure": True}
        screen.remember(st, (250, 500))
        blind = 0
        for x in (100, 400) * 4:
            phone.looks = 0
            screen.goto(x, 500, st, tol=20)
            blind += phone.looks == 0
            self.assertLess(abs(phone.pos[0] - x), 20)
        self.assertTrue(0 < blind < 8, blind)  # die Unsicherheit waechst, dann wird wieder gemessen

    def test_genaues_ziel_wird_immer_nachgemessen(self):
        phone = IosPhone([[1, 0], [0, 1]], (250, 500))
        self.use(phone)
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 1.05, "_sure": True}
        screen.remember(st, (250, 500))
        screen.goto(60, 900, st)
        self.assertGreater(phone.looks, 0)
        self.assertLess(np.hypot(*(phone.pos - [60, 900])), 7)

    def test_ein_fehlgriff_verdirbt_den_massstab_nicht(self):
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 1.05}
        screen.learn_fast(st, 1.6, 300)
        self.assertEqual((st["fast"], st["_sure"]), (1.05, False))
        screen.learn_fast(st, 1.03, 300)
        self.assertAlmostEqual(st["fast"], 1.04)
        self.assertTrue(st["_sure"])

    def test_erst_zwei_ausreisser_schalten_die_blinde_fahrt_ab(self):
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 1.05, "_sure": True}
        screen.learn_fast(st, 1.6, 300)
        self.assertTrue(st["_sure"])
        screen.learn_fast(st, 0.7, 300)
        self.assertEqual((st["fast"], st["_sure"]), (1.05, False))

    def test_anderes_zeigertempo_gilt_nach_zwei_messungen(self):
        st = {"M": [[0.87, 0.0], [0.0, 0.87]]}
        screen.learn_fast(st, 1.70, 300)
        screen.learn_fast(st, 1.72, 300)
        self.assertAlmostEqual(st["fast"], 1.71)
        self.assertTrue(st["_sure"])

    def test_abweichung_bleibt_ohne_messung_bestehen(self):
        phone = IosPhone([[1, 0], [0, 1]], (250, 500))
        self.use(phone)
        st = {"M": [[0.87, 0.0], [0.0, 0.87]], "fast": 1.05, "_sure": True}
        screen.remember(st, (250, 500), 9.0)
        screen.goto(255, 500, st, tol=20)
        self.assertEqual((phone.looks, st["_err"]), (0, 9.0))
        screen.goto(256, 500, st, tol=6)  # genauer als die Lage bekannt ist: erst nachmessen
        self.assertGreater(phone.looks, 0)

    def test_kurze_korrekturen_aendern_die_schnelle_fahrt_nicht(self):
        a = screen.fast_matrix({"M": [[0.6, 0.0], [0.0, 0.6]], "fast": 1.05})
        b = screen.fast_matrix({"M": [[1.3, 0.0], [0.0, 1.3]], "fast": 1.05})
        self.assertTrue(np.allclose(a, b))

    def test_falsch_gemerkte_lage_wird_nachgemessen(self):
        phone = FakePhone([[1, 0], [0, 1]], (300, 400))
        self.use(phone)
        st = {"M": [[1.0, 0.0], [0.0, 1.0]]}
        screen.remember(st, (100, 100))  # stimmt nicht: der Zeiger steht bei 300,400
        screen.goto(250, 700, st)
        self.assertLess(np.hypot(*(phone.pos - [250, 700])), 8)

    def test_alte_lage_verfaellt(self):
        st = {}
        screen.remember(st, (100, 100))
        self.assertEqual(screen.recall(st)[:2], (100, 100))
        st["_pos"] = (st["_pos"][0], st["_pos"][1] - screen.REMEMBER - 1)
        self.assertIsNone(screen.recall(st))
        self.assertIsNone(screen.recall({}))

    def test_lage_kommt_nicht_in_die_zustandsdatei(self):
        with tempfile.TemporaryDirectory() as d:
            saved, screen.STATE_FILE = screen.STATE_FILE, Path(d) / "s.json"
            try:
                st = {"M": [[1.0, 0.0], [0.0, 1.0]]}
                screen.remember(st, (1, 2))
                screen.save_state(st)
                self.assertEqual(screen.load_state(), {"M": [[1.0, 0.0], [0.0, 1.0]]})
            finally:
                screen.STATE_FILE = saved

    def test_ohne_festhalten_bleibt_die_genauigkeit(self):
        phone = FakePhone([[1, 0], [0, 1]], (300, 400))
        self.use(phone)
        pos = screen.goto(120, 135, {"M": [[1.0, 0.0], [0.0, 1.0]]}, pos=(300, 400))
        self.assertLess(np.hypot(pos[0] - 120, pos[1] - 135), 6.5)

    def setUp(self):
        self._saved = (screen.move, screen.grab, screen.time.sleep)
        screen.time.sleep = lambda s: None

    def tearDown(self):
        screen.move, screen.grab, screen.time.sleep = self._saved

    def use(self, phone):
        screen.move, screen.grab = phone.move, phone.grab

    def test_gedrehte_achsen(self):
        phone = FakePhone([[0, -1.2], [1.2, 0]], (100, 300))
        self.use(phone)
        st = {"M": [[0, -1.3], [1.3, 0]]}
        screen.goto(320, 700, st, pos=(100, 300))
        self.assertLess(np.hypot(*(phone.pos - [320, 700])), 7)

    def test_aufrechtes_iphone_wird_neu_eingemessen(self):
        phone = FakePhone([[1.2, 0], [0, 1.2]], (100, 300))
        self.use(phone)
        st = {"M": [[0, -1.3], [1.3, 0]]}  # falsche, gedrehte Annahme
        screen.goto(320, 700, st, pos=(100, 300))
        self.assertLess(np.abs(phone.pos - [320, 700]).max(), 7)  # goto gilt je Achse
        self.assertGreater(st["M"][0][0], 0.8)

    def test_dunkles_ziel_wird_von_der_seite_angefahren(self):
        phone = FakePhone([[0, -1.2], [1.2, 0]], (100, 300), dark=(410, 880, 470, 940))
        self.use(phone)
        screen.goto(437, 910, {"M": [[0, -1.3], [1.3, 0]]}, pos=(100, 300))
        self.assertLess(np.hypot(*(phone.pos - [437, 910])), 8)

    def test_einmessen(self):
        phone = FakePhone([[0.2, -1.4], [1.1, 0.1]], (250, 500))
        self.use(phone)
        st = {"M": [[1, 0], [0, 1]]}
        screen.calibrate(st)
        np.testing.assert_allclose(st["M"], [[0.2, -1.4], [1.1, 0.1]], atol=0.12)


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen: pip install -r requirements-screen.txt")
class Programme(unittest.TestCase):
    """Windows-Programme starten mit vollem Pfad, nie aus dem aktuellen Ordner."""

    def tearDown(self):
        screen.MIRROR, screen._hwnd = "uxplay.exe", None

    def test_ohne_uxplay_kommt_der_code(self):
        screen.MIRROR, screen._hwnd = "gibt-es-nicht.exe", None
        with self.assertRaisesRegex(SystemExit, "^UXPLAY_LAEUFT_NICHT"):
            screen._window()

    def test_programm_ohne_fenster(self):
        p = screen.subprocess.Popen([str(screen.SYSTEM32 / "ping.exe"), "-n", "20", "127.0.0.1"],
                                    stdout=screen.subprocess.DEVNULL, creationflags=screen.subprocess.CREATE_NO_WINDOW)
        try:
            screen.MIRROR, screen._hwnd = "ping.exe", None
            with self.assertRaisesRegex(SystemExit, "^KEIN_SPIEGELFENSTER"):
                screen._window()
        finally:
            p.kill()
            p.wait()

    def test_voller_pfad(self):
        """Ohne winrt-Pakete liest ocr.ps1; PowerShell startet mit vollem Pfad, nie aus dem aktuellen Ordner."""
        from types import SimpleNamespace

        calls, saved = [], (screen.subprocess.run, screen._ocr_engine)
        try:
            screen._ocr_engine = False
            screen.subprocess.run = lambda argv, **kw: calls.append(argv[0]) or SimpleNamespace(stdout="", stderr="", returncode=0)
            screen.ocr(screen.Image.new("RGB", (20, 20)))
        finally:
            screen.subprocess.run, screen._ocr_engine = saved
        self.assertEqual([Path(c).name for c in calls], ["powershell.exe"])
        self.assertTrue(Path(calls[0]).is_absolute() and Path(calls[0]).exists(), calls[0])


@unittest.skipUnless(HAS_DEPS, "numpy und Pillow fehlen: pip install -r requirements-screen.txt")
class Texterkennung(unittest.TestCase):
    def setUp(self):
        if not screen._engine():
            self.skipTest("winrt-Pakete fehlen: pip install -r requirements-screen.txt")

    def bild(self):
        from PIL import ImageDraw, ImageFont

        img = screen.Image.new("RGB", (500, 300), "white")
        font = ImageFont.truetype(str(screen.SYSTEM32.parent / "Fonts/segoeui.ttf"), 24)
        for i, text in enumerate(("Einstellungen", "Hello World", "Suche 123")):
            ImageDraw.Draw(img).text((40, 30 + 80 * i), text, font=font, fill="black")
        return img

    def test_gleiches_ergebnis_wie_ocr_ps1(self):
        img, engine = self.bild(), screen._ocr_engine
        direct = screen.ocr(img, (0, 20, 500, 300))
        try:
            screen._ocr_engine = False
            script = screen.ocr(img, (0, 20, 500, 300))
        finally:
            screen._ocr_engine = engine
        self.assertEqual([t for *_, t in direct], ["Einstellungen", "Hello World", "Suche 123"])
        self.assertEqual(direct, script)

    def test_fehler_haben_einen_code(self):
        with self.assertRaisesRegex(SystemExit, "^OCR_FEHLER "):  # breiter als die Windows-Texterkennung erlaubt
            screen.ocr(screen.Image.new("RGB", (12000, 20), "white"))

    def test_farbig_hinterlegter_text_wird_gelesen(self):
        """Dunkle Seite mit blau markierter Antwort, wie bei Google: Im Farbbild fehlte der ganze Absatz."""
        from PIL import ImageDraw, ImageFont

        img = screen.Image.new("RGB", (500, 420), (32, 33, 36))
        d, font = ImageDraw.Draw(img), ImageFont.truetype(str(screen.SYSTEM32.parent / "Fonts/segoeui.ttf"), 20)
        d.rectangle((177, 108, 330, 136), fill=(25, 57, 160))
        for y, text in ((108, "The Eiffel Tower is 330 meters"), (138, "tall to the tip of its"), (168, "antennas.")):
            d.text((19, y), text, font=font, fill=(232, 234, 237))
        text = " ".join(t for *_, t in screen.ocr(img))
        self.assertIn("330 meters", text)
        self.assertIn("antennas", text)

    def test_kein_bild_im_temp_ordner(self):
        saved = tempfile.mkstemp
        try:
            tempfile.mkstemp = lambda *a, **k: self.fail("Bild im Temp-Ordner")
            self.assertEqual(len(screen.ocr(self.bild())), 3)
        finally:
            tempfile.mkstemp = saved


if __name__ == "__main__":
    unittest.main()
