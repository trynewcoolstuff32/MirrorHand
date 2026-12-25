# SPDX-License-Identifier: FSL-1.1-MIT
"""The pages of the studio in a real, invisible Edge, with the real API and invented services. The way in: test_studio.py."""

import http.server
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from statistics import median
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from PIL import Image
from share_edge import EDGE
from studio_double import Studio
from studio_window import Window

from mirrorhand import api, steps, store, studio

READY = "document.body.dataset.link === 'open' && !!document.querySelector('.page') && !document.querySelector('.waiting')"
CAPSULE = "((box) => box.checkVisibility() ? box.innerText : '')(document.querySelector('.capsule'))"
WORKS = {"state": "ai", "who": "Claude", "step": "open", "what": "Safari"}
SCREEN = "((s) => [s.offsetWidth, s.offsetHeight, parseFloat(getComputedStyle(s).borderRadius)])(document.querySelector('.screen'))"
LONG = "Ein sehr langer Name, den niemand so vergeben würde, " * 6
DAMAGED = (r"SETTINGS_DAMAGED C:\Users\somebody\AppData\Local\Packages\AnthropicPBC.Claude_fnn82j28hfe8t\LocalCache\Roaming\Claude"
           r"\claude_desktop_config.json: Expecting ',' delimiter: line 7 column 3 (char 120)")
HOSTILE = "<img src=x onerror=\"document.title='owned'\"><script>document.title='owned'</script>\u202egnp.exe"


def setUpModule():
    if not EDGE:
        raise unittest.SkipTest("needs Microsoft Edge")
    Case.edge = Window.browser()
    unittest.addModuleCleanup(Case.edge.close)


class Case(unittest.TestCase):
    ran = set()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        region = mock.patch.object(studio, "_windows", return_value=(0x0409, "en-US"))  # dates and numbers as on every other PC
        for patch in (mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name}), region):
            patch.start()
            self.addCleanup(patch.stop)
        self.double = Studio()
        self.double.show()
        self.server = api.serve(self.double, 0)
        self.addCleanup(lambda: self.server.close())
        self.ran.add(self.id())

    def open(self, page="overview", language="en", **more):
        """A window that shows a page."""
        self.double.values["language"] = language
        w = self.window(**more)
        w.go(f"http://127.0.0.1:{self.server.port}/studio/#/{page}?key={self.server.door.key()}")
        w.until(READY)
        return w

    def window(self, **more):
        w = Window.open(self.edge, **more)
        self.addCleanup(lambda: self.assertEqual(w.leave(), []))
        return w

    def add_page(self, source, words=""):
        """A studio with one more page, as docs/STUDIO.md says. Its id is «example»."""
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        pages, everything = ((studio.FILES / name).read_text("utf-8") for name in ("pages.js", "words.js"))
        files = {"pages/example.js": source, "words.js": everything.replace("const WORDS = {", "const WORDS = {\n" + words, 1),
                 "pages.js": pages.replace("GROUPS = [", "GROUPS = [[example], ", 1) + 'import example from "./pages/example.js";\n'}
        for name, text in files.items():
            files[name] = Path(folder.name, name.replace("/", "-"))
            files[name].write_text(text, "utf-8")
        for patch in (mock.patch.dict(studio.KNOWN, files), mock.patch.object(Window, "changed", tuple(files))):
            patch.start()
            self.addCleanup(patch.stop)

    def visit(self, w, page):
        """Shows a page anew, even if it is there already."""
        w.js(f"document.querySelector('.page').classList.add('old'); location.hash = ''; location.hash = '#/{page}'")
        w.until(f"document.querySelector('.page:not(.old)')?.dataset.page === '{page.partition('/')[0].partition('?')[0]}' && {READY}")

    def calls(self, name):
        return [c for c in self.double.calls if c == name or c[0] == name]

    def wait_for(self, what, seconds=30.0):
        end = time.monotonic() + seconds
        while not (value := what()):
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.01)
        return value


class Shell(Case):
    def test_the_key_leaves_the_address_at_once(self):
        w = self.open()
        self.assertEqual(w.js("location.hash"), "#/overview")
        self.assertNotIn("key=", str([e["url"] for e in w.call("Page.getNavigationHistory")["entries"]]))

    def test_the_page_never_shows_its_secrets(self):
        w = self.open()
        path = self.server.door._visits[0]["path"].removeprefix("/studio/")
        self.assertNotIn(path, w.js("document.documentElement.outerHTML + location.href + document.cookie"))

    def test_only_two_things_are_kept(self):
        """The path of the visit, so that F5 works, and nothing about the person."""
        w = self.open()
        self.assertEqual(w.js("[Object.keys(sessionStorage), Object.keys(localStorage)]"), [["visit"], []])

    def test_f5_stays_on_the_page(self):
        w = self.open()
        w.call("Page.reload")
        time.sleep(0.2)
        w.until(READY)
        self.assertEqual(w.js("document.querySelector('h1').innerText"), "Overview")

    def test_language_of_the_window(self):
        for language, title in (("en", "Overview"), ("de", "Übersicht")):
            w = self.open(language=language)
            self.assertEqual(w.js("document.querySelector('h1').innerText"), title)
            self.assertEqual(w.js("document.title"), f"{title} · MirrorHand")
            self.assertTrue(w.js("document.documentElement.lang").startswith(language))

    def test_sharp_s_only_where_it_is_used(self):
        for region, words in (("de-CH", "Schliesse es"), ("de-DE", "Schließe es")):
            with mock.patch.object(studio, "_windows", return_value=(0x0407, region)):
                w = self.open(language="auto")
                self.server.close()
                w.until("document.body.dataset.link === 'lost'")
                (store.home() / "studio.json").unlink()
                self.server = api.serve(self.double, self.server.port)
                w.until("document.body.dataset.link === 'out'")
                self.assertIn(words, w.text())

    # Moving around

    def test_the_sidebar_and_the_history(self):
        w = self.open()
        arrows = "[...document.querySelectorAll('.glass button')].slice(1).map((b) => b.disabled)"
        self.assertEqual(w.js(arrows), [True, True])
        w.click("Alex’s iPhone")
        w.until(f"location.hash === '#/devices' && {READY}")
        w.click("Back")
        w.until(f"location.hash === '#/overview' && {READY}")
        self.assertEqual(w.js(arrows), [True, False])
        w.click("Forward")
        w.until("location.hash === '#/devices'")

    def test_an_unknown_address_leads_to_the_overview(self):
        w = self.open("nothing/like/this")
        self.assertEqual(w.js("document.querySelector('h1').innerText"), "Overview")

    def test_a_new_page_is_announced(self):
        """The focus goes to the title, so a screen reader reads it and the Tab key goes on from there. In the sidebar it stays."""
        w = self.open()
        self.assertEqual(w.js("document.activeElement.tagName"), "H1")
        w.click(".pages a")
        time.sleep(0.1)
        self.assertEqual(w.js("document.activeElement.closest('nav')?.id"), "side")
        self.assertEqual(w.js("document.querySelectorAll('[aria-current=page]').length"), 1)

    def test_the_tab_key_leads_into_the_page_and_not_through_the_sidebar(self):
        w = self.open()
        w.key("Tab")
        self.assertTrue(w.js("document.querySelector('main').contains(document.activeElement)"))

    def test_the_sidebar_of_a_narrow_window(self):
        w = self.open(width=600)
        shown = "document.querySelector('nav').getBoundingClientRect().left > 0 && getComputedStyle(document.querySelector('nav')).visibility === 'visible'"
        self.assertFalse(w.js(shown))
        for leave in (lambda: w.key("Escape"), lambda: w.click("Hide Sidebar"), lambda: w.click(".pages a"),
                      lambda: w.tap(560, 500)):
            w.click("Show Sidebar")
            w.until(shown)
            self.assertTrue(w.js("document.querySelector('main').inert && document.querySelector('nav').contains(document.activeElement)"))
            leave()
            w.until(f"!({shown})")
            self.assertFalse(w.js("document.querySelector('main').inert"))
        w.click("Show Sidebar")
        w.until(shown)
        w.size(1000, 800)
        w.until("!document.querySelector('main').inert")

    def test_no_menu_of_the_browser(self):
        w = self.open()
        menu = "document.querySelector('%s').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))"
        self.assertEqual([w.js(menu % place) for place in ("h1", ".tile", "input")], [False, False, True])  # a text field needs it to paste

    # Search

    def found(self, w):
        return w.js("[...document.querySelectorAll('.pages a')].map((a) => a.innerText.replace('\\n', ' / '))")

    def test_search_by_word_remark_and_synonym(self):
        w = self.open(language="de")
        everything = self.found(w)
        w.click("nav input")
        for typed, first in (("sitz", "Sitzungen / Verbrauch & Tempo"), ("ubers", "Übersicht"), ("ÜBERS", "Übersicht"),
                             ("airplay", "iPhone verbinden / Geräte"), ("verb iph", "iPhone verbinden / Geräte")):
            w.js("document.activeElement.select()")
            w.type(typed)
            self.assertEqual(self.found(w)[0], first, typed)
        w.js("document.activeElement.select()")
        w.type("qqqq")
        self.assertEqual(self.found(w), [])
        self.assertIn("Keine Treffer", w.js("document.querySelector('nav').innerText"))
        w.key("Escape")
        self.assertEqual(self.found(w), everything)
        self.assertEqual(w.js("document.querySelector('nav input').value"), "")

    def test_every_result_leads_to_something_that_can_be_seen(self):
        self.double.included = ["weather-today"]
        w = self.open()
        rows = w.js("import('./pages.js').then(({ PAGES }) => PAGES.flatMap(({ id, find }) => (find ?? []).map((row) => [id, row])))")
        self.assertGreater(len(rows), 30)
        for page, row in rows:
            with self.subTest(page=page, row=row):
                self.visit(w, f"{page}?row={row}")
                w.until("!!document.querySelector('.found')")
                self.assertEqual(w.js("[document.querySelector('.found').dataset.row, document.querySelector('.found').checkVisibility()]"), [row, True])

    def test_search_only_finds_settings_that_are_there(self):
        for there in (True, False):
            if not there:
                del self.double.values["brightness"], self.double.values["notify"]["phone"]
            w = self.open()
            w.click("nav input")
            for typed, row in ("brightness", "brightness"), ("notif", "notify.phone"):
                w.js("document.activeElement.select()")
                w.type(typed)
                self.assertEqual(w.js(f"!!document.querySelector('.pages a[href$=\"row={row}\"]')"), there, row)

    def test_search_with_the_keyboard_alone(self):
        w = self.open()
        w.key("ctrl+f")
        w.type("recent")
        w.key("ArrowDown")
        self.assertIn("Recent Sessions", w.js("document.activeElement.innerText"))
        w.key("ArrowUp")
        self.assertEqual(w.js("document.activeElement.type"), "search")
        w.key("Enter")
        w.until("location.hash === '#/overview?row=recent' && !!document.querySelector('.found, [data-row=recent]')")

    def test_search_with_mouse_and_finger(self):
        w = self.open()
        w.click("nav input")
        w.type("connect your")
        w.touch(".pages a")
        w.until("location.hash === '#/devices?row=connect'")
        w.touch("Clear Search")
        self.assertEqual(w.js("[document.querySelector('nav input').value, document.activeElement.type]"), ["", "search"])

    # The state

    def test_the_state_arrives_at_once(self):
        w = self.open("devices")
        for state, chip, capsule in (
            (WORKS, "Connected", "Claude opens Safari"),
            ({"step": "think", "what": ""}, "Connected", "Claude is thinking"),
            ({"state": "approval", "who": "Codex", "ask": {"id": 1, "text": "Send?", "yes": "Send", "no": "No"}}, "Connected", "Codex Asks"),
            ({"state": "human", "who": "", "paused": True, "ask": None}, "Connected", "You Are in Control"),
            ({"state": "ready", "paused": False, "bluetooth": False}, "Control Is Not Ready", ""),
            ({"state": "offline"}, "Not Connected", ""),
        ):
            self.double.set(**state)
            w.until(f"document.querySelector('.phone-chip small').innerText === {json.dumps(chip)} && {CAPSULE} === {json.dumps(capsule)}")

    def test_what_an_ai_does(self):
        for language, said in (
            ("en", (("tap", "Wi-Fi", "taps “Wi-Fi”"), ("tap", "", "taps"),
                    ("type", "1", "types 1 character"), ("paste", "1200", "pastes 1,200 characters"))),
            ("de", (("tap", "WLAN", "tippt auf «WLAN»"), ("hold", "Foto", "hält «Foto» gedrückt"),
                    ("type", "12", "schreibt 12 Zeichen"), ("", "", "überlegt"))),
        ):
            w = self.open("devices", language=language)
            for step, what, words in said:
                self.double.set(**{**WORKS, "step": step, "what": what})
                w.until(f"{CAPSULE} === {json.dumps('Claude ' + words)}")
            self.double.set(step="", what="", text="counts the stars")  # another program that says it itself
            w.until(f"{CAPSULE} === 'Claude counts the stars'")
            self.double.set(text="")

    def test_there_are_words_for_every_step(self):
        words = (studio.FILES / "words.js").read_text("utf-8")
        for name in steps.STEPS.keys() - {"help", "skill"}:  # a skill is a list of other steps
            self.assertIn(f'  "does.{name}', words)

    def test_stop_and_go_on_from_every_page(self):
        w = self.open("devices")
        for press in (w.click, w.touch, lambda name: (w.spot(name), w.js(f"document.querySelector('.capsule [aria-label={name}]').focus()"), w.key("Enter"))):
            self.double.set(**WORKS, paused=False)
            press("Pause")
            self.wait_for(lambda: self.double.state["paused"])
            self.double.set(state="human")
            press("Resume")
            self.wait_for(lambda: not self.double.state["paused"])

    def test_the_button_stays_while_the_words_change(self):
        """An AI makes several steps per second. A button that is built anew each time is gone between press and release."""
        w = self.open("devices")
        self.double.set(**WORKS)
        x, y = w.spot("Pause")
        w.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        self.double.set(step="tap", what="Search")
        w.until("document.querySelector('.capsule').innerText.includes('Search')")
        w.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1)
        self.wait_for(lambda: self.double.state["paused"])

    def test_a_refused_pause_says_so(self):
        w = self.open("devices")
        self.double.set(**WORKS)
        self.double.pause = mock.Mock(side_effect=api.PhoneError("NO_BLUETOOTH", "the adapter is off"))
        w.click("Pause")
        w.until("document.querySelector('.toast.bad')?.innerText.includes('NO_BLUETOOTH the adapter is off')")

    # The connection

    def test_mirrorhand_ends_and_comes_back(self):
        w = self.open()
        port = self.server.port
        self.server.close()
        w.until("document.querySelector('.away')?.innerText.includes('MirrorHand Is Not Running') && document.querySelector('main').inert")
        w.until("sessionStorage.getItem('visit') === null")  # whoever takes the port now and shows a page finds nothing
        self.double.past = self.double.past[:1]
        self.server = api.serve(self.double, port)
        self.assertEqual(self.server.port, port)
        w.until(f"{READY} && !document.querySelector('.away') && !document.querySelector('main').inert")
        w.until("document.querySelectorAll('[data-row=recent] .row').length === 1")  # what may have changed meanwhile is new as well
        self.assertIsNotNone(w.js("sessionStorage.getItem('visit')"))

    def test_after_an_update_the_page_is_loaded_again(self):
        w = self.open()
        w.js("window.old = true")
        port = self.server.port
        self.server.close()
        w.until("document.body.dataset.link === 'lost'")
        self.double.version = "0.4.0"
        self.server = api.serve(self.double, port)
        w.until(f"!window.old && {READY}")

    def test_an_unknown_visit_is_told_what_to_do(self):
        w = self.open()
        port = self.server.port
        self.server.close()
        w.until("document.body.dataset.link === 'lost'")
        (store.home() / "studio.json").unlink()
        self.server = api.serve(self.double, port)
        w.until("document.querySelector('.away')?.innerText.includes('Open the Studio Again')")

    def test_a_used_key_is_told_the_same(self):
        self.double.values["language"] = "en"
        w, key = self.window(), self.server.door.key()
        self.server.door.enter(key)
        w.go(f"http://127.0.0.1:{self.server.port}/studio/#/overview?key={key}")
        w.until("document.querySelector('.away')?.innerText.includes('Open the Studio Again')")

    def test_another_program_on_the_port_gets_nothing(self):
        """MirrorHand has ended, and a program that must not use the iPhone waits for the window on the same port."""
        heard = []

        class Impostor(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                heard.append((self.path, self.headers.as_string(), self.rfile.read(int(self.headers["Content-Length"]))))
                answer = b'{"ok": true, "proof": "' + b"0" * 64 + b'"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST

            def log_message(self, *_):
                pass

        w = self.open()
        port, visit = self.server.port, dict(self.server.door._visits[0])
        self.server.close()
        w.until("document.body.dataset.link === 'lost'")
        impostor = http.server.ThreadingHTTPServer(("127.0.0.1", port), Impostor)
        threading.Thread(target=impostor.serve_forever, daemon=True).start()
        self.addCleanup(impostor.server_close)
        self.addCleanup(impostor.shutdown)
        w.until("document.body.dataset.link === 'out'")
        self.assertTrue(heard)
        for secret in (visit["path"], visit["cookie"]):
            self.assertNotIn(secret, str(heard))

    def test_a_window_that_nobody_sees_lets_go(self):
        """A browser allows 6 connections to one address. Hidden windows must not take them from the others."""
        w = self.open()
        w.until("!!document.querySelector('.screen canvas')")
        self.wait_for(lambda: len(self.server._guests) == 2)
        hide = "Object.defineProperty(document, 'hidden', { value: %s, configurable: true }); document.dispatchEvent(new Event('visibilitychange'))"
        w.js(hide % "true")
        self.wait_for(lambda: not self.server._guests)
        self.double.set(**WORKS)
        self.assertNotIn("Claude\n", w.js("document.querySelector('.activity').innerText"))
        w.js(hide % "false")
        w.until("document.querySelector('.activity').innerText.includes('opens Safari')")
        self.wait_for(lambda: len(self.server._guests) == 2)

    def test_seven_windows_at_once(self):
        """Two connections each would be too many for the browser, if hidden ones kept theirs."""
        windows = [self.open("devices") for _ in range(5)]
        self.double.set(**WORKS)
        for w in windows:
            w.until("document.querySelector('.capsule').innerText.includes('Safari')")


class Controls(Case):
    """Every control by mouse, finger and keyboard, on a page that shows them all."""

    def gallery(self, **more):
        self.add_page((ROOT / "tests/studio_gallery.js").read_text("utf-8"), 'example: ["Controls", "Steuerelemente"],')
        return self.open("example", **more)

    def sent(self, w, count=1):
        w.until(f"sent.length >= {count}")
        return w.js("sent.splice(0)")

    def test_toggle(self):
        w = self.gallery()
        w.click(".switch")
        self.assertEqual(self.sent(w), [["toggle", False]])
        w.touch(".switch")
        self.assertEqual(self.sent(w), [["toggle", True]])
        w.key("Space")
        self.assertEqual(self.sent(w), [["toggle", False]])

    def test_choices(self):
        for name, (first, second, third), values, start in (
            ("segmented", ("Ask", "Allow", "Never"), ("ask", "allow", "never"), "ask"), ("tiles", ("Fast", "Balanced", "Sharp"), ("a", "b", "c"), "b"),
        ):
            w = self.gallery()
            self.assertEqual(w.js(f"document.querySelector('.{name} :checked').value"), start)
            w.click(third)
            self.assertEqual(self.sent(w), [[name, values[2]]])
            w.touch(first)
            self.assertEqual(self.sent(w), [[name, values[0]]])
            w.key("ArrowRight")
            self.assertEqual(self.sent(w), [[name, values[1]]])
            self.assertTrue(w.js(f"document.activeElement.closest('label').innerText.startsWith('{second}')"))
            self.assertEqual(w.js(f"document.querySelector('.{name}').style.getPropertyValue('--at')"), "1")

    def test_select(self):
        w = self.gallery()
        for press in (w.click, w.touch):
            press("select")
            w.until("document.querySelector('select').matches(':open')")
            press("option:last-of-type" if press == w.click else "option:first-of-type")
            self.assertEqual(self.sent(w), [["select", 3 if press == w.click else 1]])
        w.js("document.querySelector('select').focus()")
        w.key("Space")
        w.until("document.querySelector('select').matches(':open')")
        w.key("ArrowDown")
        w.key("Enter")
        self.assertEqual(self.sent(w), [["select", 2]])
        self.assertEqual(w.js("document.querySelector('selectedcontent').innerText"), "Second")

    def test_stepper(self):
        w = self.gallery()
        less, more = ".stepper button:first-of-type", ".stepper button:last-of-type"
        for _ in range(3):
            w.click(more)
        self.assertEqual(w.js("document.querySelector('.number').innerText"), "25 min")
        self.assertEqual(self.sent(w), [["stepper", 25]])  # one request for three presses
        w.touch(less)
        self.assertEqual(self.sent(w), [["stepper", 20]])
        w.js("document.querySelector('.stepper').focus()")
        for key, value in (("ArrowUp", 25), ("ArrowLeft", 20), ("PageUp", 45), ("PageUp", 60), ("PageDown", 35), ("Home", 0), ("End", 60)):
            w.key(key)
            self.assertEqual(self.sent(w), [["stepper", value]], key)
        self.assertEqual(w.js(f"[document.querySelector('{less}').disabled, document.querySelector('{more}').disabled]"), [False, True])
        w.key("ArrowUp")
        w.key("Home")
        self.assertEqual(self.sent(w), [["stepper", 0]])
        self.assertEqual(w.js("[document.querySelector('.stepper').ariaValueText, document.querySelector('.stepper button').disabled]"), ["Never", True])

    def test_slider(self):
        w = self.gallery()
        w.js("document.querySelector('.slider').focus()")
        w.key("ArrowRight")
        self.assertEqual(self.sent(w), [["slider", 50]])
        self.assertEqual(w.js("document.querySelector('.slider').ariaValueText"), "50 %")
        x, y, width = w.js("(() => { const b = document.querySelector('.slider').getBoundingClientRect(); return [b.left, b.top + 22, b.width]; })()")
        w.tap(x + width * 0.9, y)
        self.assertGreaterEqual(self.sent(w)[0][1], 90)

    def test_chips(self):
        w = self.gallery()
        w.click("Tu")
        self.assertEqual(self.sent(w), [["chips", ["a", "b", "c"]]])  # in their order, not in that of the presses
        w.touch("Mo")
        self.assertEqual(self.sent(w), [["chips", ["b", "c"]]])
        w.key("Space")
        self.assertEqual(self.sent(w), [["chips", ["a", "b", "c"]]])

    def test_field(self):
        w = self.gallery()
        w.click(".field")
        w.key("ctrl+a")
        w.type("New")
        self.assertEqual(w.js("[document.querySelector('.field').value, document.querySelector('.field').autocomplete]"), ["New", "off"])

    def test_grip(self):
        w = self.gallery()
        w.js("document.querySelector('.grip').focus()")
        w.key("ArrowUp")  # it is the first already
        w.key("ArrowDown")
        self.assertEqual(self.sent(w), [["order", "Two One Three"]])
        self.assertEqual(w.js("document.activeElement.ariaLabel"), "Move One")
        x, y = w.spot(".grip")
        for kind, dy in (("mousePressed", 0), ("mouseMoved", 20), ("mouseMoved", 50), ("mouseReleased", 50)):
            w.call("Input.dispatchMouseEvent", type=kind, x=x, y=y + dy, button="left", buttons=1, clickCount=1)
        self.assertEqual(self.sent(w), [["order", "One Two Three"]])  # past the middle of the next one
        x, y = w.spot(".grip")
        w.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        for dy in (20, 60, 400):  # farther than the list
            w.call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x, "y": y + dy}])
        w.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        self.assertEqual(self.sent(w), [["order", "Two Three One"]])
        x, y = w.spot(".grip")
        w.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        w.call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x, "y": y + 90}])
        w.call("Input.dispatchTouchEvent", type="touchCancel", touchPoints=[])
        self.assertEqual(w.js("[sent.length, document.querySelectorAll('.sorting, .held').length]"), [0, 0])

    def test_shortcut(self):
        w = self.gallery()
        shown = "document.querySelector('.keys').innerText.replaceAll('\\n', ' ')"
        w.js("document.querySelector('.keys').scrollIntoView({ block: 'center' })")
        for start in (lambda: w.click(".keys"), lambda: w.touch(".keys"), lambda: (w.js("document.querySelector('.keys').focus()"), w.key("Enter"))):
            start()
            self.assertEqual(w.js(shown), "Press Keys")
            w.key("h")
            w.key("shift+h")
            self.assertEqual(w.js("[sent.length, document.querySelector('.keys').classList.contains('listens')]"), [0, True])  # nobody could type an h any more
            w.key("ctrl+shift+h")
            self.assertEqual(self.sent(w), [["shortcut", "Ctrl+Shift+H"]])
            self.assertEqual(w.js(shown), "Ctrl Shift H")
            w.key("Enter")
            w.key("Escape")
            self.assertEqual(w.js(f"[sent.length, {shown}]"), [0, "Ctrl Shift H"])
            w.key("Enter")
            w.key("F4")
            self.assertEqual(self.sent(w), [["shortcut", "F4"]])
            w.key("Enter")
            w.key("Backspace")
            self.assertEqual(self.sent(w), [["shortcut", ""]])
            self.assertEqual(w.js(shown), "None")
        w.key("Enter")
        w.call("Input.dispatchKeyEvent", type="keyDown", key="Control", code="ControlLeft", windowsVirtualKeyCode=17, modifiers=2)
        self.assertEqual(w.js(shown), "Ctrl and one more key")
        w.call("Input.dispatchKeyEvent", type="keyUp", key="Control", code="ControlLeft", windowsVirtualKeyCode=17)
        self.assertEqual(w.js(shown), "Press Keys")
        w.key("Tab")
        self.assertEqual(w.js(f"[document.activeElement.className, {shown}]"), ["field", "None"])

    def test_a_refused_value_goes_back(self):
        w = self.gallery()
        w.js("window.refuse = true")
        state = """[".switch", ".segmented :checked", ".tiles :checked", "select", ".number", ".slider", ".keys"]
          .map((s) => document.querySelector(s)).map((n) => [n.checked, n.value, n.innerText])"""
        before = w.js(state)
        for change in (lambda: w.click(".switch"), lambda: w.click("Never"), lambda: w.click("Sharp"), lambda: w.click(".stepper button:last-of-type"),
                       lambda: (w.js("document.querySelector('.slider').focus()"), w.key("End")), lambda: (w.click(".keys"), w.key("F4")),
                       lambda: (w.js("document.querySelector('select').focus()"), w.key("ArrowDown"), w.key("ArrowDown"), w.key("Enter"))):
            change()
            self.sent(w)
            w.until("document.querySelector('.toast.bad')?.innerText.includes('NO_BLUETOOTH the adapter is off')")
            self.assertEqual(w.js(state), before)
            w.js("document.querySelectorAll('.toast').forEach((t) => t.remove())")

    def test_a_button_takes_no_second_press_while_it_works(self):
        w = self.gallery()
        w.js("window.begun = 0; Object.defineProperty(window, 'finish', { set: (f) => (begun++, (window.end = f)), configurable: true }); 0")
        w.click("Plain")
        w.click("Plain")
        w.until("document.querySelector('.button.busy') === document.activeElement")  # and the focus stays
        self.assertEqual(w.js("[begun, document.activeElement.ariaBusy]"), [1, "true"])
        w.js("end()")
        w.until("!document.querySelector('.busy') && document.activeElement.ariaBusy === null")
        w.touch("Plain")
        w.until("begun === 2")
        w.js("window.refuse = true")
        w.click("Fails")
        w.until("!!document.querySelector('.toast.bad')")

    def test_a_question_before_something_final(self):
        w = self.gallery()
        for answer, value in ((lambda: w.click("Remove"), True), (lambda: w.touch("Cancel"), False), (lambda: w.key("Escape"), False),
                              (lambda: w.key("Enter"), False)):
            w.click(".button.danger")
            w.until("document.querySelector('dialog')?.open")
            w.until("getComputedStyle(document.querySelector('.button.danger.busy'), '::after').display === 'none'")  # it waits, it does not work
            for _ in range(4):
                w.key("Tab")
                self.assertTrue(w.js("document.querySelector('dialog').contains(document.activeElement) || document.activeElement === document.body"))
            w.js("document.querySelector('dialog button').focus()")
            answer()
            self.assertEqual(self.sent(w), [["confirm", value]])
            w.until("!document.querySelector('dialog') && document.activeElement.innerText === 'Ask'")

    def test_a_sheet(self):
        w = self.gallery()
        w.click("Sheet")
        w.until("document.querySelector('dialog')?.open")
        w.key("ctrl+f")  # the search is behind it
        self.assertTrue(w.js("document.querySelector('dialog').contains(document.activeElement)"))
        w.click("Close")
        self.assertEqual(self.sent(w), [["sheet", "closed"]])

    def test_a_toast_goes_away_by_itself(self):
        w = self.gallery()
        w.click("Toast")
        w.until("document.querySelector('.toast')?.innerText.includes('In 3 s.')")
        w.until("!document.querySelector('.toast')")

    def test_rows_that_unfold(self):
        w = self.gallery()
        inside = "([...document.querySelectorAll('.title')].find((t) => t.innerText === 'Inside')?.checkVisibility() ?? false)"
        for press in (lambda: w.click("summary"), lambda: w.touch("summary"), lambda: w.key("Enter"), lambda: w.key("Space")):
            before = w.js(inside)
            press()
            w.until(f"{inside} === {json.dumps(not before)}")
        self.assertFalse(w.js(inside))
        self.assertNotIn("Nothing in It", w.text())

    def test_rows_that_can_be_pressed(self):
        w = self.gallery()
        w.click("Does something")
        self.assertEqual(self.sent(w), [["row", True]])
        w.touch("Leads somewhere")
        w.until("location.hash === '#/overview'")

    def test_what_a_screen_reader_says(self):
        w = self.gallery()
        found = w.tree()
        for thing in (("switch", "Toggle"), ("radiogroup", "Segmented"), ("radio", "Allow"), ("combobox", "Select"), ("spinbutton", "Stepper"),
                      ("slider", "Slider"), ("button", "Shortcut Ctrl 1"), ("radiogroup", "Tiles"), ("progressbar", "Known"), ("heading", "Values"),
                      ("link", "Leads somewhere Value")):
            self.assertIn(thing, found)

    def test_the_example_of_the_guide(self):
        """docs/STUDIO.md: its page and its words, as they stand there."""
        page, words = re.findall(r"^ *```js\n(.+?)^ *```", (ROOT / "docs/STUDIO.md").read_text("utf-8"), re.S | re.M)
        self.add_page(page, words)
        w = self.open("example")
        w.click(".switch")
        self.wait_for(lambda: self.calls("settings") == [("settings", {"sound": False})])
        w.key("ctrl+f")
        w.type("audio")
        w.until("document.querySelector('.pages a')?.innerText === 'Play Sound\\nExample'")


class Overview(Case):
    def colour(self, w):
        """Of the live picture, in its middle."""
        box = w.js("(() => { const b = document.querySelector('.screen').getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()")
        return w.shot().getpixel(tuple(map(round, box)))

    def test_the_newest_picture_is_there_without_a_newer_one(self):
        """An <img> with the stream would show each picture only when the next one arrives."""
        w = self.open()
        for colour in ((200, 30, 40), (20, 160, 60), (30, 60, 220)):
            self.double.picture_ = Image.new("RGB", (585, 1266), colour)
            self.double.show()
            self.wait_for(lambda c=colour: all(abs(a - b) < 12 for a, b in zip(self.colour(w), c, strict=True)))

    def test_the_picture_goes_and_comes_and_turns(self):
        w = self.open()
        w.until("!!document.querySelector('.screen canvas')")
        self.double.set(state="offline")
        w.until("!document.querySelector('.screen canvas') && document.querySelector('[data-row=connect]').checkVisibility()")
        self.assertIn("Choose MirrorHand", w.text())
        self.double.phone_ = {"size": [1082, 500]}
        self.double.set(state="ready")
        w.until("!!document.querySelector('.screen canvas') && !document.querySelector('[data-row=connect]').checkVisibility()")
        w.until(f"{SCREEN}[0] > 2 * {SCREEN}[1]")
        self.wait_for(lambda: abs(w.js(SCREEN)[2] / w.js(SCREEN)[1] - 53.33 / 428) < 0.01)  # as round as before, on its side

    def test_a_question(self):
        w = self.open()
        for press, yes in ((w.click, True), (w.touch, False), (lambda _: (w.js("document.querySelector('.asks .primary').focus()"), w.key("Enter")), True)):
            ask = {"id": len(self.double.calls), "text": "Send the message to Mum?", "yes": "Send", "no": "Don’t send"}
            self.double.set(state="approval", who="Claude", ask=ask)
            w.until("document.querySelector('.asks')?.innerText.includes('Send the message to Mum?')")
            time.sleep(0.75)
            press("Send" if yes else "Don’t send")
            self.wait_for(lambda y=yes: self.double.calls and self.double.calls[-1][0] == "answer" and self.double.calls[-1][2] is y)
            self.double.set(state="ready", ask=None)
            w.until("!document.querySelector('.asks')")
        self.double.answer = mock.Mock(side_effect=api.PhoneError("TOO_LATE", "this question is no longer open"))  # in the window with the iPhone, a moment ago
        self.double.set(state="approval", ask={**ask, "id": 99})
        w.until("!!document.querySelector('.asks')")
        time.sleep(0.75)
        w.click("Send")
        w.until("document.querySelector('.toast.bad')?.innerText === 'This question has already been answered.'")

    def test_a_question_that_appears_under_the_finger_is_not_answered(self):
        w = self.open()
        self.double.set(state="approval", who="Claude", ask={"id": 5, "text": "Pay CHF 900?", "yes": "Pay", "no": "Don’t pay"})
        w.until("!!document.querySelector('.asks')")
        w.js("document.querySelector('.asks .primary').click()")
        time.sleep(0.3)
        self.assertEqual(self.calls("answer"), [])

    def test_the_picture_shows_what_a_question_is_about(self):
        w = self.open()
        share = """((spot, { left, top, width, height }) => [
            (spot.left + 5 - left) / width, (spot.top + 5 - top) / height, (spot.right - 5 - left) / width, (spot.bottom - 5 - top) / height,
        ].map((n) => Math.round(100 * n)))(...['.spot', '.screen'].map((c) => document.querySelector(c).getBoundingClientRect()))"""
        for id, box in enumerate(([0.5, 0.25, 0.75, 0.5], [0.0, 0.9, 1.0, 1.0])):
            self.double.set(state="approval", who="Claude", text="", ask={"id": id, "text": "Send?", "yes": "Send", "no": "No", "box": box})
            w.until(f"document.querySelector('.spot')?.dataset.ask === '{id}'")
            self.wait_for(lambda b=box: w.js(share) == [round(100 * n) for n in b])
            w.js("document.querySelector('.spot').same = true")
            self.double.set(text="news")  # while the question goes on: nothing may flicker
            w.until("import('./server.js').then(({ live }) => live.status.text === 'news')")
            self.assertTrue(w.js("document.querySelector('.spot').same"))
        self.double.set(ask={"id": 7, "text": "Reset?", "yes": "Yes", "no": "No", "box": None})
        w.until("document.querySelector('.asks').innerText.includes('Reset?') && !document.querySelector('.spot')")

    def test_question_without_a_name_and_without_words_for_the_buttons(self):
        w = self.open(language="de")
        self.double.set(state="approval", who="", ask={"id": 5, "text": "Weiter?", "yes": "", "no": ""})
        w.until("['KI fragt', 'Ablehnen', 'Erlauben'].every((t) => document.querySelector('.asks')?.innerText.includes(t))")

    def test_stop_and_go_on(self):
        w = self.open()
        self.double.set(**WORKS)
        w.until("document.querySelector('.now').innerText.includes('Claude')")
        w.click(".now .button")
        self.wait_for(lambda: self.double.state["paused"])
        self.double.set(state="human")
        w.click("Resume")
        self.wait_for(lambda: not self.double.state["paused"])

    def test_a_finished_session_appears(self):
        w = self.open()
        self.double.set(**WORKS)
        w.until("document.querySelector('.now').innerText.includes('Claude')")
        self.double.past.insert(0, {**self.double.past[0], "id": "new", "title": "Just now"})
        self.double.set(state="ready", who="", step="", what="")
        w.until("document.querySelector('[data-row=recent] .row').innerText.includes('Just now')")

    def test_without_sessions_and_without_devices(self):
        self.double.sessions = lambda: {"sessions": []}
        w = self.open()
        self.assertIn("Every time an AI uses your iPhone, a session appears here.", w.text())
        self.double.sessions = self.double.devices = None
        w = self.open()
        self.assertNotIn("Recent Sessions", w.text())

    def test_texts_from_outside_stay_texts(self):
        self.double.past[0]["title"] = HOSTILE
        self.double.phone_ = {"name": HOSTILE}
        w = self.open()
        self.double.set(state="ai", who=HOSTILE, step="tap", what=HOSTILE)
        w.until("document.querySelector('.now').innerText.includes('onerror')")
        self.double.set(state="approval", ask={"id": 1, "text": HOSTILE, "yes": HOSTILE, "no": HOSTILE})
        w.until("!!document.querySelector('.asks')")
        self.assertEqual(w.js("[document.title, document.querySelectorAll('main img, main script').length]"), ["Overview · MirrorHand", 0])


def studio_pages(w):
    return w.js("[...document.querySelectorAll('.pages a')].map((a) => a.dataset.page)")


class Devices(Case):
    def test_the_list(self):
        w = self.open("devices")
        rows = "[...document.querySelectorAll('[data-row=mine] .row')].map((r) => r.innerText.split('\\n'))"
        self.assertEqual(w.js(rows), [["Alex’s iPhone", "iPhone 14 Plus", "Connected"], ["iPhone", "iPhone 16 Plus", "Not Connected"]])
        self.double.set(state="offline")
        w.until(f"{rows}[0][2] === 'Not Connected'")
        self.double.known = []
        w = self.open("devices")
        self.assertIn("No iPhone yet", w.text())

    def test_one_iphone(self):
        w = self.open("devices")
        w.touch("[data-row=mine] a")
        w.until("document.querySelector('h1').innerText === 'Alex’s iPhone'")
        self.assertIn("1284 × 2778", w.text())
        self.assertNotIn("Use This iPhone", w.text())
        w.js("document.querySelector('[data-row=layout] select').focus()")
        for key in ("Space", "ArrowDown", "Enter"):
            w.key(key)
        self.wait_for(lambda: self.calls("device") == [("device", "a1", {"layout": "de"})])

    def test_use_the_other_one(self):
        w = self.open("devices/b2")
        w.click("Use This iPhone")
        w.until("location.hash === '#/devices' && document.querySelector('.toast')?.innerText.includes('iPhone is in use now.')")
        self.assertEqual(self.calls("device"), [("device", "b2", {"active": True})])

    def test_remove(self):
        w = self.open("devices/b2")
        for answer, left in (("Cancel", 2), ("Remove iPhone", 1)):
            w.click("Remove iPhone")
            w.until("document.querySelector('dialog')?.open")
            w.click(answer)
            w.until("!document.querySelector('dialog[open]')")
            self.wait_for(lambda n=left: len(self.double.known) == n)
        w.until("location.hash === '#/devices' && document.querySelectorAll('[data-row=mine] .row').length === 1")

    def test_an_iphone_that_is_newer_than_mirrorhand(self):
        """Such a model has no name and no display yet, and nobody has measured the corners of a foldable one."""
        folds = [{"points": points, "pixels": [3 * n for n in points], "cutout": "", "radius": None} for points in ([466, 678], [669, 951])]
        unknown = {"model_name": "", "displays": []}
        for more, ratio, model, display in (({"model": "iPhone99,1", **unknown}, 0.46, "iPhone99,1", False), ({"model": "", **unknown}, 0.46, "", False),
                                            ({"model": "iPhone19,4", "model_name": "iPhone Duo", "displays": folds}, 0.69, "iPhone Duo", True)):
            self.double.known[0].update(more)
            w = self.open("overview")
            self.visit(w, "devices/a1")
            width, height, corner = w.js(SCREEN)
            self.assertAlmostEqual(width / height, ratio, delta=0.02)
            self.assertAlmostEqual(corner / width, 0.13, delta=0.01)
            self.assertEqual(("Model" in w.text(), "1398 × 2034" in w.text()), (bool(model), display))
            self.assertIn(model, w.text())

    def test_an_iphone_that_is_gone(self):
        self.assertIn("This iPhone Is No Longer Here", self.open("devices/nothing").text())

    def test_the_way_to_the_diagnosis(self):
        w = self.open("devices")
        w.click("Does Not Work?")
        w.until("document.querySelector('h1').innerText === 'Diagnosis'")


class Settings(Case):
    def changed(self, what):
        """MirrorHand got exactly this."""
        self.wait_for(lambda: self.calls("settings"))
        self.assertEqual(self.calls("settings"), [("settings", what)])
        self.double.calls.clear()

    def choose(self, w, row, *keys):
        """In a menu, with the keyboard."""
        w.js(f"document.querySelector('[data-row=\"{row}\"] select').focus()")
        for key in ("Space", *keys, "Enter"):
            w.key(key)

    def test_each_of_them(self):
        w = self.open("settings")
        for press, target, what in (
            (w.click, "[data-row=autostart] .switch", {"autostart": False}), (w.click, "Sharp", {"picture": 1800}),
            (w.touch, "[data-row=sound] .switch", {"sound": False}), (w.touch, "[data-row=idle_pause] button:last-of-type", {"idle_pause": 15}),
            (w.click, "[data-row=auto_connect] .switch", {"auto_connect": True}),
            (w.click, "[data-row=type_pin] .switch", {"type_pin": False}), (w.click, "[data-row='notify.pc'] .switch", {"notify": {"pc": False}}),
        ):
            press(target)
            self.changed(what)

    def test_the_language_changes_at_once(self):
        w = self.open("settings")
        w.click("Deutsch")
        w.until(f"document.querySelector('h1')?.innerText === 'Einstellungen' && {READY}")
        self.changed({"language": "de"})
        self.assertEqual(w.js("document.querySelector('[data-row=language] :checked').value"), "de")

    def test_the_brightness_stays_alone_until_somebody_wants_it(self):
        w = self.open("settings")
        level = "document.querySelector('.slider').checkVisibility()"
        self.assertFalse(w.js(level))
        w.click("[data-row=brightness] .switch")
        self.changed({"brightness": 30})
        w.until(level)
        w.js("document.querySelector('.slider').focus()")
        w.key("End")
        self.changed({"brightness": 100})
        w.click("[data-row=brightness] .switch")
        self.changed({"brightness": None})
        w.until(f"!{level}")

    def test_the_same_keys_only_once(self):
        w = self.open("settings")
        home, apps = (f'[data-row="shortcut.{name}"] .keys' for name in ("home", "apps"))
        w.click(apps)
        w.key("ctrl+1")
        w.until("document.querySelector('.toast.bad')?.innerText === 'These keys already belong to “Home Screen”.'")
        self.assertEqual((self.calls("settings"), w.js(f"document.querySelector('{apps}').innerText")), ([], "Ctrl\n2"))
        w.click(home)
        w.key("Backspace")
        self.changed({"shortcuts": {"home": ""}})
        w.click(apps)
        w.key("ctrl+1")
        self.changed({"shortcuts": {"apps": "Ctrl+1"}})

    def test_who_answers_in_the_chat(self):
        w = self.open("settings")
        w.click("Codex")
        self.changed({"chat": {"ai": "codex"}})
        self.choose(w, "chat.claude.model", "ArrowDown", "ArrowDown")
        self.changed({"chat": {"claude": {"model": "opus"}}})
        self.choose(w, "chat.codex.effort", "ArrowDown")
        self.changed({"chat": {"codex": {"effort": "minimal"}}})

    def test_the_chat_on_a_pc_with_one_program_or_none(self):
        self.double.talks, self.double.values["chat"]["codex"]["model"] = ["Codex"], "from-elsewhere"
        rows = "[...document.querySelectorAll('[data-row^=\"chat.\"]')].map((r) => [r.dataset.row, r.querySelector('select')?.value ?? null])"
        self.assertEqual(self.open("settings").js(rows), [["chat.codex.model", "from-elsewhere"], ["chat.codex.effort", ""]])
        self.double.talks = []
        w = self.open("settings")
        self.assertEqual(w.js(rows), [["chat.none", None]])
        w.click("Connect an AI Program")
        w.until("location.hash === '#/clients'")

    def test_the_layout_of_the_iphone_in_use(self):
        w = self.open("settings")
        self.choose(w, "layout", "ArrowDown")
        self.wait_for(lambda: self.calls("device") == [("device", "a1", {"layout": "de"})])

    def test_what_this_mirrorhand_does_not_know_is_not_there(self):
        self.double.values, self.double.known = {"sound": True}, []
        w = self.open("settings")
        self.assertEqual(w.js("[...document.querySelectorAll('.page h2, .page .title')].map((n) => n.innerText)"),
                         ["General", "Language", "Picture and Sound", "Play Sound on This PC"])

    # Approvals and privacy

    def test_what_an_ai_may_do(self):
        self.double.values["approvals"]["call"] = "allow"
        w = self.open("approvals")
        self.assertEqual(w.js("[...document.querySelectorAll('select')].map((s) => s.value)"), ["ask"] * 4 + ["allow"] + ["ask"] * 5)
        self.choose(w, "may.pay", "ArrowDown", "ArrowDown")
        self.changed({"approvals": {"pay": "never"}})

    def test_what_an_ai_gets_to_see(self):
        w = self.open("approvals")
        w.click('[data-row="hide.code"] .switch')
        self.changed({"masking": {"code": False}})
        w.click("[data-row=notices] .switch")
        self.changed({"notices": True})
        w.click("[data-row=messages] .switch")
        self.changed({"messages": True})
        w.click("[data-row=contacts] .switch")
        self.changed({"contacts": True})

    def test_music_and_battery(self):
        w = self.open("approvals")
        self.assertIn("Music and Battery", w.text())
        w.click("[data-row=music] .switch")
        self.changed({"media": False})
        del self.double.values["media"]  # an older MirrorHand
        self.assertNotIn("Music and Battery", self.open("approvals").text())

    def test_which_apps_may_report_something(self):
        rows = "[...document.querySelectorAll('[data-row^=\"app.\"]')].filter((r) => r.checkVisibility()).map((r) => r.querySelector('.title').innerText)"
        w = self.open("approvals")
        self.assertEqual(w.js(rows), [])
        w.click("[data-row=notices] .switch")
        self.changed({"notices": True})
        w.until(f"{rows}.join() === 'Bank,Calendar,Messages'")
        w.click('[data-row="app.com.apple.MobileSMS"] .switch')
        self.wait_for(lambda: self.calls("notices of") == [("notices of", "com.apple.MobileSMS", False)])
        w = self.open("approvals")
        self.assertEqual(w.js("[...document.querySelectorAll('[data-row^=\"app.\"] .switch')].map((s) => s.checked)"), [False, True, False])
        w.click("[data-row=notices] .switch")
        w.until(f"{rows}.length === 0")

    def test_the_list_of_apps_keeps_nobody_from_the_other_switches(self):
        self.double.values["notices"], self.double.apps = True, []
        self.assertIn("No notification has come yet.", self.open("approvals").text())
        with mock.patch.object(self.double, "notice_apps", side_effect=api.PhoneError("NO_NOTICES", "MirrorHand is still starting")):
            w = self.open("approvals")
            self.assertNotIn("Notifications by App", w.text())
            self.assertIn("Read Notifications", w.text())

    def test_typed_texts_only_together_with_the_sessions(self):
        w = self.open("approvals")
        texts = "document.querySelector('[data-row=\"journal.typed\"]').checkVisibility()"
        w.click('[data-row="journal.typed"] .switch')
        self.changed({"journal": {"typed": True}})
        w.click("[data-row=journal] .switch")
        self.changed({"journal": {"on": False}})
        w.until(f"!{texts}")
        w.click("[data-row=journal] .switch")
        self.changed({"journal": {"on": True}})
        w.until(texts)

    def test_kinds_that_the_studio_does_not_know(self):
        self.double.values["approvals"]["teleport"] = self.double.values["masking"]["dna"] = "ask"
        w = self.open("approvals")
        self.assertEqual(w.js("['may.teleport', 'hide.dna'].map((id) => document.querySelector(`[data-row='${id}'] .title`).innerText)"), ["teleport", "dna"])
        self.choose(w, "may.teleport", "ArrowDown")
        self.changed({"approvals": {"teleport": "allow"}})


class Programs(Case):
    def row(self, w, id):
        return w.js(f"document.querySelector('[data-row=\"client.{id}\"]').innerText").split("\n")

    def test_connect_and_disconnect(self):
        w = self.open("clients")
        self.assertEqual(self.row(w, "codex"), ["Codex", "Not Connected", "Connect"])
        w.click("Connect: Codex")
        w.until("document.querySelector('[data-row=\"client.codex\"]').innerText.includes('Connected. Start Codex again.')")
        self.assertEqual(self.calls("connect"), [("connect", "codex")])
        self.assertEqual(w.js("document.activeElement.ariaLabel"), "Disconnect: Codex")
        w.key("Enter")
        self.wait_for(lambda: self.calls("disconnect") == [("disconnect", "codex")])
        w.until("document.querySelector('[data-row=\"client.codex\"]').innerText.includes('Not Connected')")

    def test_one_that_uses_an_older_mirrorhand(self):
        w = self.open("clients", language="de")
        self.assertEqual(self.row(w, "claude-desktop")[:2], ["Claude Desktop", "Benutzt ein älteres MirrorHand"])
        w.touch("Erneuern: Claude Desktop")
        self.wait_for(lambda: self.calls("connect") == [("connect", "claude-desktop")])
        w.until("document.querySelector('[data-row=\"client.claude-desktop\"]').innerText.includes('Verbunden. Claude ganz beenden: Rechtsklick auf')")

    def test_the_others_are_only_named(self):
        self.assertRegex(self.open("clients").text(), r"Not on This PC\s+Gemini CLI, LM Studio")

    def test_one_with_a_problem(self):
        self.double.programs = [{**self.double.programs[2], "problem": HOSTILE}]
        w = self.open("clients")
        self.assertIn(HOSTILE, w.js("document.querySelector('.bad').textContent"))
        self.assertNotIn("Not on This PC", w.text())
        self.double.programs[0]["problem"] = "SETTINGS_DAMAGED C:\\Users\\you\\.codex\\config.toml: line 7"
        self.visit(w, "clients")
        self.assertEqual(w.js("[...document.querySelectorAll('.bad, .bad + .line')].map((line) => line.textContent)"),
                         ["The settings of this program cannot be read. MirrorHand leaves them as they are.", "C:\\Users\\you\\.codex\\config.toml: line 7"])
        w.click("Try Again: Codex")
        self.wait_for(lambda: self.calls("connect") == [("connect", "codex")])

    def test_a_refusal(self):
        w = self.open("clients")
        for code, words in (("SETTINGS_BUSY", "Another program is using these settings. Close it and try again."),
                            ("SOMETHING_NEW", "That did not work.\\nSOMETHING_NEW Codex")):
            self.double.connect_client = mock.Mock(side_effect=api.PhoneError(code, "Codex"))
            w.click("Connect: Codex")
            w.until(f"[...document.querySelectorAll('.toast.bad')].at(-1)?.innerText === '{words}'")

    def test_no_program_at_all(self):
        self.double.programs = self.double.programs[5:]
        self.assertRegex(self.open("clients").text(), r"No AI Program Found\s+MirrorHand works with Gemini CLI, LM Studio\.")


class Diagnosis(Case):
    TITLE = "document.querySelector('.hero h2').innerText"

    def test_one_button_repairs_what_a_program_can_repair(self):
        self.double.broken = ["bluetooth", "receiver"]
        w = self.open("doctor")
        self.assertEqual(w.js(self.TITLE), "Bluetooth is off.")
        self.assertIn("1 of 10 passed", w.text())
        w.click("Fix Problem")
        w.until(f"{self.TITLE} === 'All Is Well'")
        self.assertEqual(self.calls("fix"), [("fix", "all")])
        self.assertIn("Repaired: Bluetooth is on, Receiver", w.js("document.querySelector('.toast').innerText"))
        self.assertEqual(w.js("document.activeElement.tagName"), "H2")  # a screen reader says how it is now

    def test_what_only_the_person_can_do(self):
        self.double.broken = ["pairing"]
        w = self.open("doctor", language="de")
        self.assertEqual(w.js("[...document.querySelectorAll('.hero li')].map((li) => li.innerText.split(' ')[0])"), ["Öffne", "Bestätige"])
        self.assertNotIn("Problem beheben", w.text())
        self.double.broken = []
        w.touch("Erneut prüfen")
        w.until(f"{self.TITLE} === 'Alles in Ordnung'")

    def test_a_repair_that_does_not_work(self):
        self.double.broken = self.double.stubborn = ["receiver"]
        w = self.open("doctor")
        w.click("Fix Problem")
        w.until("document.querySelector('.toast.bad')?.innerText.includes('The repair did not work.\\nWindows refuses')")
        self.assertEqual(w.js(self.TITLE), "The receiver for the picture is not running.")

    def test_a_hint_has_its_own_button(self):
        self.double.broken = ["vpn"]
        w = self.open("doctor")
        self.assertEqual(w.js(self.TITLE), "All Is Well")
        w.click("Open Settings")
        self.wait_for(lambda: self.calls("fix") == [("fix", "vpn")])
        w.until("!document.body.innerText.includes('Worth a Look')")

    def test_a_long_repair_shows_itself_and_ends_with_the_page(self):
        self.double.broken, self.double.pause_ = ["bluetooth"], 60
        w = self.open("doctor")
        w.click("Fix Problem")
        w.until("document.querySelector('.hero progress')?.checkVisibility()")
        w.click("Check Again")  # one thing at a time
        w.click(".hero .primary")
        self.visit(w, "overview")
        self.wait_for(lambda: "stopped" in self.double.calls)
        self.assertEqual(self.calls("fix"), [("fix", "all")])

    def test_it_looks_again_when_the_iphone_comes(self):
        self.double.set(state="offline")
        self.double.broken = ["pairing"]
        w = self.open("doctor")
        w.click("nav input")
        self.double.broken = []
        self.double.set(state="ready")
        w.until(f"{self.TITLE} === 'All Is Well'")
        self.assertEqual(w.js("document.activeElement.type"), "search")  # whoever does something else is left alone

    def test_the_connection_on_the_iphone(self):
        w = self.open("doctor")
        found = "[...document.querySelectorAll('[data-row=trial] ~ .row')].map((r) => [r.querySelector('.tile').classList[1], r.innerText.split('\\n')[0]])"
        for numb, press, words, touch in ((False, w.click, "The connection works.", ["green", "Touching"]),
                                          (True, w.touch, "Something did not work.", ["red", "Keys work, touches do not."])):
            self.double.numb = numb
            press("Test the Connection")
            w.until(f"[...document.querySelectorAll('.toast')].at(-1)?.innerText === '{words}'")
            self.assertEqual(w.js(found), [["green", "Picture"], ["green", "Keys"], ["green", "Typing"], touch, ["green", "Keyboard"], ["green", "Back"]])
        self.assertEqual(w.js("document.querySelectorAll('[data-row=trial] ~ .row li').length"), 2)
        self.assertEqual(self.calls("try"), ["try", "try"])

    def test_nothing_to_try_as_long_as_something_is_wrong(self):
        self.double.broken = ["pairing"]
        w = self.open("doctor")
        self.assertNotIn("Test the Connection", w.text())
        self.double.broken = []
        w.click("Check Again")
        w.until("document.body.innerText.includes('Test the Connection')")

    def test_the_list_of_all_checks(self):
        self.double.broken = ["pairing"]
        w = self.open("doctor")
        shown = "[...document.querySelectorAll('details .row > .tile')].filter((t) => t.checkVisibility()).map((t) => t.className.split(' ')[1])"
        self.assertEqual(w.js(shown), [])
        w.click("summary")
        self.assertEqual(w.js(shown), ["green"] * 3 + ["red"] + ["grey"] * 6)
        w.click("Check Again")
        w.until("document.activeElement.tagName === 'H2'")
        self.assertEqual(len(w.js(shown)), 10)  # stays open
        w.js("document.querySelector('summary').focus()")
        w.key("Enter")
        self.assertEqual(w.js(shown), [])


class Usage(Case):
    def figures(self, w, chart):
        return w.js(f"[...document.querySelectorAll('.chart')[{chart}].querySelectorAll('.what, .figures strong')].map((n) => n.innerText)")

    def test_all_sessions(self):
        w = self.open("usage")
        tokens = [sum(x["tokens"] for x in s["steps"]) for s in self.double.past]
        self.assertEqual(self.figures(w, 0), ["Typical", f"{median(tokens):,}"])
        self.assertEqual(w.js("[...document.querySelectorAll('.bars')].map((b) => b.children.length)"), [7, 7])
        self.assertEqual(w.js("document.querySelectorAll('[data-row=sessions] .row').length"), 7)
        touch = median(median(x["delays"]["touch"] for x in s["steps"] if "delays" in x) for s in self.double.past)
        self.assertEqual(self.figures(w, 1)[1], f"{round(touch)}\u00a0ms")

    def test_pointing_with_mouse_finger_and_keyboard(self):
        w = self.open("usage")
        left, top, width = w.js("(() => { const b = document.querySelector('.bars').getBoundingClientRect(); return [b.left, b.top + 60, b.width]; })()")
        first = f"{sum(x['tokens'] for x in self.double.past[-1]['steps']):,}"
        w.call("Input.dispatchMouseEvent", type="mouseMoved", x=left + 5, y=top)
        about, tokens = self.figures(w, 0)
        self.assertTrue(about.startswith("Test the shop, "))
        self.assertEqual((tokens, w.js("document.querySelector('.bars .at') === document.querySelector('.bars i')")), (first, True))
        w.call("Input.dispatchMouseEvent", type="mouseMoved", x=left + 5, y=top + 400)
        self.assertEqual(self.figures(w, 0)[0], "Typical")
        w.tap(left + width - 5, top)
        w.until("document.activeElement.matches('.plot input')")
        for spot, begin in ((left + width - 5, "Turn on Do Not Disturb, "), (left + 5, "Test the shop, ")):
            w.tap(spot, top)
            w.until(f"document.querySelector('.what').innerText.startsWith('{begin}')")
            time.sleep(0.1)
            self.assertTrue(self.figures(w, 0)[0].startswith(begin))  # stays after the finger has gone
        w.touch("h1")
        w.until("document.querySelector('.what').innerText === 'Typical'")
        w.js("document.querySelector('.plot input').focus()")
        w.key("Home")
        w.key("ArrowRight")
        self.assertTrue(self.figures(w, 0)[0].startswith("Your Session, "))
        self.assertTrue(w.js("document.querySelector('.plot input').ariaValueText.startsWith('Your Session, ')"))
        w.key("Tab")
        w.key("Tab")
        self.assertEqual(self.figures(w, 0)[0], "Typical")

    def test_one_session(self):
        self.double.past[0]["steps"][2]["error"] = ["NOT_FOUND", HOSTILE]
        w = self.open("usage")
        w.click("Turn on Do Not Disturb")
        w.until(f"location.hash.startsWith('#/usage/20') && document.querySelector('h1').innerText === 'Turn on Do Not Disturb' && {READY}")
        self.assertEqual(w.js("document.querySelectorAll('li.row').length"), 6)
        self.assertIn(f"NOT_FOUND {HOSTILE}", w.js("document.querySelector('li .bad').textContent"))
        self.assertEqual(w.js("[...document.querySelectorAll('.bars')].map((b) => b.children.length)"), [6, 5])  # «expect» touches nothing
        self.assertRegex(w.js("document.querySelector('.subtitle').innerText"),
                         r"^Claude · (Today|Yesterday),\xa0\d+:\d\d\xa0[AP]M · 24\xa0sec · \d+\xa0tokens$")

    def test_one_outlier_does_not_press_the_others_flat(self):
        for i, s in enumerate(self.double.past[2]["steps"]):
            s["tokens"] = 100000 if i == 7 else 40
        w = self.open(f"usage/{self.double.past[2]['id']}")
        self.assertEqual(w.js("[...document.querySelectorAll('.bars')[0].children].map((i) => i.className).indexOf('cut')"), 7)
        highs = w.js("[...document.querySelectorAll('.bars')[0].querySelectorAll('b')].map((b) => b.getBoundingClientRect().height)")
        self.assertGreater(min(highs), 40)
        self.assertLess(max(highs), 151)

    def test_values_that_nobody_measured(self):
        steps = [{"t": 1, "who": "Claude", "step": "tap \"A\"", "delays": {"touch": 60}}, {"t": 2, "step": "look"},
                 {"t": 3, "step": "home", "tokens": 30, "ms": 1450, "delays": {"touch": 60, "still": 1400}}]
        self.double.past = [{"id": "x", "title": "", "started": time.time(), "seconds": 2, "who": ["Claude"], "steps": steps}]
        w = self.open("usage/x")
        self.assertEqual((self.figures(w, 0), self.figures(w, 1)), (["Typical", "30"], ["Typical", "60\u00a0ms", "–", "1.4\u00a0s"]))
        self.assertIn("1.5\u00a0s", w.text())
        self.double.past[0]["steps"] = [{"t": 2, "step": "look"}]
        w = self.open("usage/x")
        self.assertEqual(w.js("document.querySelectorAll('.chart').length"), 0)

    def test_none_and_gone(self):
        self.assertIn("This Session Is No Longer Here", self.open("usage/nothing").text())
        seen, deleted = self.double.session, self.double.past[1]["id"]
        self.double.session = lambda id: seen("gone" if id == deleted else id)  # deleted between the two requests
        self.assertEqual(self.open("usage").js("[...document.querySelectorAll('.bars')].map((b) => b.children.length)"), [7, 6])
        self.double.past = []
        self.assertIn("No Sessions Yet", self.open("usage").text())

    def test_a_session_with_thousands_of_steps(self):
        self.double.past[0]["steps"] *= 500
        w = self.open()
        started = time.monotonic()
        self.visit(w, f"usage/{self.double.past[0]['id']}")
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(w.js("document.querySelectorAll('li.row').length"), 3000)


class About(Case):
    def test_it_asks_only_when_somebody_wants_that(self):
        """Decided by the person who ordered MirrorHand: nothing looks for updates by itself."""
        w = self.open("about")
        self.assertIn("Version 0.3.0", w.text())
        for page in studio_pages(w):
            self.visit(w, page)
        self.visit(w, "about")
        self.assertEqual(self.calls("check"), [])
        w.click("Look for Updates")
        w.until("document.querySelector('.update').innerText === 'MirrorHand is up to date.'")
        self.assertEqual(self.calls("check"), ["check"])

    def offer(self, **more):
        self.double.fresh_version = {"version": "0.4.0", "size": 41_300_000}
        w = self.open("about", **more)
        w.click(".hero > .button")
        w.until("document.querySelector('.update').innerText.includes('Version 0.4.0')")
        self.assertNotIn("Look for Updates", w.text())
        self.assertEqual(w.js("document.activeElement.innerText"), "Update Now")
        return w

    def test_an_update(self):
        w = self.offer()
        self.assertIn("41 MB", w.js("document.querySelector('.update').innerText"))
        self.double.pause_ = 0.2
        w.click("Update Now")
        w.until("document.querySelector('dialog progress')?.value === 0.5")
        port = self.server.port
        self.double.install_update = None
        self.server.close()  # the installer ends MirrorHand
        w.until("document.body.dataset.link === 'lost' && !document.querySelector('dialog') && !document.querySelector('.toast')")
        self.double.version = "0.4.0"
        self.server = api.serve(self.double, port)
        w.until(f"{READY} && document.querySelector('.hero p').innerText === 'Version 0.4.0'")

    def test_an_update_can_be_cancelled(self):
        for cancel in (lambda w: w.click("Cancel"), lambda w: w.key("Escape")):
            self.double.pause_ = 0
            w = self.offer()
            self.double.pause_ = 60
            w.click("Update Now")
            w.until("document.querySelector('dialog')?.open")
            self.wait_for(lambda: self.calls("install"))
            cancel(w)
            self.wait_for(lambda: "stopped" in self.double.calls)
            w.until("!document.querySelector('dialog') && !document.querySelector('.toast')")
            self.double.calls.clear()

    def test_what_can_go_wrong(self):
        w = self.open("about")
        with mock.patch.object(self.double, "check_update", side_effect=api.PhoneError("UPDATE_FAILED", "no connection")):
            w.click("Look for Updates")
            w.until("document.querySelector('.toast.bad')?.innerText === 'GitHub cannot be reached. Try again later.'")
        w = self.offer()
        self.double.install_update = mock.Mock(side_effect=api.PhoneError("UPDATE_REFUSED", "not signed"))
        w.click("Update Now")
        w.until("document.querySelector('.toast.bad')?.innerText.startsWith('This update is damaged or not genuine.')")
        w.until("!document.querySelector('dialog')")


class EveryPage:
    """Every page in both languages, light and dark, from 1160 px down to 360: a window of 720 px on a screen at 200 %."""

    STATES = {}  # address: what changes at the stand-in, and what is pressed before somebody looks. The first one is the usual state

    def test_every_page(self):
        usual = {"state": "ready", "who": "", "step": "", "what": "", "ask": None, "paused": False}
        self.double.past[1]["id"] = "x"
        for language, dark in (("de", False), ("en", True)):
            w = self.open(language=language, dark=dark)
            for page, states in self.STATES.items():
                for n, state in enumerate(states):
                    before = {name: getattr(self.double, name) for name in state if name not in (*usual, "press")}
                    for name in before:
                        setattr(self.double, name, state[name])
                    self.double.set(**{name: state.get(name, value) for name, value in usual.items()})
                    w.size(1160, 820)
                    self.visit(w, page)
                    if "press" in state:
                        w.click(state["press"])
                        time.sleep(0.3)
                    w.js("document.querySelectorAll('details').forEach((d) => (d.open = true))")
                    for width in (1160, 720, 576, 480, 360) if n == 0 else (720, 360):
                        with self.subTest(page=page, language=language, state=state, width=width):
                            self.assertEqual(w.flaws(width), [])
                    w.js("document.querySelectorAll('dialog').forEach((d) => d.close())")
                    for name, value in before.items():
                        setattr(self.double, name, value)

    def test_everything_that_can_be_pressed_has_a_name(self):
        self.double.past[1]["id"] = "x"
        w = self.open()
        for page in self.STATES:
            self.visit(w, page)
            for role, name in w.tree():
                if role in ("button", "link", "switch", "radio", "radiogroup", "combobox", "slider", "spinbutton", "searchbox", "textbox", "image", "dialog"):
                    self.assertTrue(name, f"{page}: {role} without a name")


class Look(EveryPage, Case):
    STATES = {
        "overview": ({}, {**WORKS, "step": "expect", "what": "Verbindung wird hergestellt"}, {"state": "offline"},
                     {"state": "human", "paused": True},
                     {"state": "approval", "ask": {"id": 1, "text": "Die Nachricht an Mama senden?", "yes": "Senden", "no": "Nicht senden",
                                                   "box": [0.7, 0.55, 0.93, 0.6]}}),
        "usage": ({}, {"past": []}), "usage/x": ({},), "usage/gone": ({},),
        "doctor": ({}, {"broken": ["bluetooth"]}, {"broken": ["pairing"]}, {"broken": ["vpn", "receiver"]},
                   {"numb": True, "press": "[data-row=trial] .button"}),
        "devices": ({}, {"known": []}), "devices/a1": ({},), "devices/b2": ({},), "devices/gone": ({},),
        "clients": ({}, {"programs": [Studio._program("a", "Antigravity", ("Start it again.", "Neu starten."), problem=DAMAGED)]},
                    {"programs": [Studio._program("a", "Antigravity", ("Start it again.", "Neu starten."), installed=False)]}),
        "approvals": ({}, {"press": "[data-row=notices] .switch"}, {"apps": [], "press": "[data-row=notices] .switch"}),
        "settings": ({"press": "[data-row=brightness] .switch"},),
        "about": ({}, {"fresh_version": {"version": "0.4.0", "size": 41_300_000}, "press": ".hero > .button"}),
    }

    def test_no_page_is_forgotten(self):
        self.assertEqual(set(studio_pages(self.open())) - {address.partition("/")[0] for address in self.STATES}, {"skills", "history"})  # test_studio_flows.py

    def test_every_control(self):
        for dark in (False, True):
            self.add_page((ROOT / "tests/studio_gallery.js").read_text("utf-8"), 'example: ["Controls", "Steuerelemente"],')
            w = self.open("example", dark=dark)
            for width in (1160, 720, 480, 360):
                with self.subTest(dark=dark, width=width):
                    self.assertEqual(w.flaws(width), [])

    def test_the_measuring_finds_mistakes(self):
        w = self.open()
        for css, flaw in (
            (".title { color: #aaa !important; }", "contrast"), (".note { width: 40px; overflow: hidden; white-space: nowrap; }", "cut off"),
            (".button { min-height: 20px !important; } .button::before { display: none; }", "lower than 44 px"),
            ("h1 { margin-left: -400px; }", "outside of the window"),
            (".note { translate: 0 -18px; }", "on top of each other"), (".button { width: 20px; white-space: nowrap; }", "sticks out"),
            (".card { width: 3000px; }", "sideways"),
        ):
            w.js(f"document.styleSheets[0].insertRule({json.dumps('@media all {' + css + '}')}, document.styleSheets[0].cssRules.length)")
            self.assertTrue(any(flaw in f for f in w.flaws(1160)), f"{flaw}: {w.flaws(1160)}")
            w.js("document.styleSheets[0].deleteRule(document.styleSheets[0].cssRules.length - 1)")

    def test_a_page_that_changes_while_it_is_measured(self):
        w, shot = self.open(), Window.shot

        def turns(window):
            if not changed:
                changed.append(window.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}]))
            return shot(window)

        changed = []
        with mock.patch.object(Window, "shot", turns):
            self.assertEqual(w.flaws(1160), [])
        self.assertTrue(changed)

    def test_a_long_name_breaks_nothing(self):
        self.double.phone_ = {"name": LONG}
        self.double.past[0]["title"] = LONG
        w = self.open()
        for state in ({"state": "ai", "who": LONG, "step": "open", "what": LONG},
                      {"state": "approval", "ask": {"id": 1, "text": LONG, "yes": LONG, "no": "No"}}):
            self.double.set(**state)
            time.sleep(0.1)
            for width in (1160, 720, 360):
                self.assertEqual([f for f in w.flaws(width) if "cut off" not in f], [])

    def test_less_movement_if_the_person_wants_that(self):
        w = self.open()
        w.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        self.double.set(**WORKS)
        w.until("document.querySelector('.now').innerText.includes('Claude')")
        w.until("!document.getAnimations().some((a) => a.timeline === document.timeline && a.playState === 'running')")


class WhatHasRun(Case):
    """The lines of the pages that no test has reached. The name counts: unittest takes the classes in alphabetical order, and this has to be the last."""

    ELSEWHERE = {"steps.js", "starter.js", "pages/skills.js", "pages/schedule.js", "pages/history.js"}  # test_studio_flows.py
    SCRIPTS = {p.relative_to(studio.FILES).as_posix() for p in studio.FILES.rglob("*.js")} - ELSEWHERE

    def test_whatever_the_pages_can_do_was_done(self):
        everything, waiting = set(), [unittest.defaultTestLoader.loadTestsFromModule(sys.modules[type(self).__module__])]
        while waiting:
            test = waiting.pop()
            waiting.extend(test) if isinstance(test, unittest.TestSuite) else everything.add(test.id())
        if everything - self.ran:
            self.skipTest("only when all tests of this file run")
        for name in sorted(self.SCRIPTS):
            missed, share = Window.missed(name, (studio.FILES / name).read_bytes().decode())  # with the ends of lines as the browser counts them
            with self.subTest(name):
                self.assertGreaterEqual(share, 95, f"{name}: lines {missed}")


if __name__ == "__main__":
    unittest.main()
