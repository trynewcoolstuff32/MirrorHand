# SPDX-License-Identifier: FSL-1.1-MIT
"""extend.html as on an iPhone, against the real server and the real sender: two programs of Microsoft Edge without a window, connected
on this PC. The picture is drawn by the tests, and the fingers end in a list. What only Safari can tell is listed in docs/EXTEND.md."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import share_edge
from share_edge import EDGE, Edge, Tab
from test_cast import CORNERS, HERE, LOOPBACK, SCREEN, drawn, end, with_picture
from test_extend import Hands
from test_share_page import MEASURE

from mirrorhand import extend
from mirrorhand.cast import Cast

PORTRAIT, LANDSCAPE = {"top": 59, "bottom": 34, "left": 0, "right": 0}, {"top": 0, "bottom": 21, "left": 59, "right": 59}


class Sender:
    """One Edge sends for all tests, because its start takes seconds."""

    real = None

    def __init__(self, source, heard, gone):
        Sender.real._heard, Sender.real._gone = heard, gone

    def __getattr__(self, name):  # answer, say
        return getattr(Sender.real, name)

    def stop(self):
        """What end() in cast.html does, without the end of the recording."""
        Sender.real._js("{ const last = peer; setTimeout(() => last?.close(), 200); }")


def setUpModule():
    if not EDGE:
        raise unittest.SkipTest("needs Microsoft Edge")
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    unittest.addModuleCleanup(folder.cleanup)
    home = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": folder.name})
    home.start()
    unittest.addModuleCleanup(home.stop)
    with mock.patch.object(share_edge, "FLAGS", (*share_edge.FLAGS, LOOPBACK)):
        Case.edge = Edge()
    unittest.addModuleCleanup(end, Case.edge)
    with with_picture(folder.name):
        Sender.real = Cast(SCREEN, print, print, choice=drawn)
    unittest.addModuleCleanup(Sender.real.stop)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        home = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": folder.name})  # each test has a lasting address of its own
        home.start()
        self.addCleanup(home.stop)

    def open(self, language="en-US", allow=True, control=True, picture=True, insets=PORTRAIT, script="", **size):
        """-> (the session, the page). picture: waits until it is there. script: runs before those of the page."""
        self.ended = []
        session = extend.Session(SCREEN, lambda: None, self.ended.append, host=HERE, cast=Sender, hands=Hands)
        self.addCleanup(session.close)
        if allow:
            session.allow(control)
        tab = Tab(self.edge, language, insets=insets, **{"width": 393, "height": 852, **size})
        self.addCleanup(tab.close)
        self.addCleanup(lambda: self.assertEqual(tab.errors(), []))
        tab.call("Page.addScriptToEvaluateOnNewDocument", source=script)
        tab.go(session.url)
        if allow and picture:
            self.shows(session, tab)
        return session, tab

    def shows(self, session, tab):
        tab.until("cover.hidden && video.videoWidth")
        self.until(lambda: session.step == "live")

    def until(self, condition, seconds=15):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)

    def touch(self, tab, kind, *spots):
        """Fingers at places in the picture, from 0 to 1. What is missing has been lifted."""
        left, top, width, height = tab.js("(({ left, top, width, height }) => [left, top, width, height])(video.getBoundingClientRect())")
        points = [{"x": left + x * width, "y": top + y * height, "id": n} for n, (x, y) in enumerate(spots)]
        tab.call("Input.dispatchTouchEvent", type=f"touch{kind}", touchPoints=points)

    def last(self, session, name="touch"):
        """The places of the last touch, rounded, or None if it was taken back. Of everything else the last values."""
        done = [values for what, *values in session._hands.done if what == name]
        if not done or name != "touch":
            return done[-1] if done else []
        spots, cancelled = done[-1]
        return None if cancelled else [tuple(round(v, 1) for v in spot) for spot in spots.values()]

    def felt(self, session):
        """Whether any finger has reached the PC."""
        return any(what == "touch" and not values[1] for what, *values in session._hands.done)

    def rests(self, session, seconds=0.35):
        """Nothing of this reaches the PC."""
        count = len(session._hands.done)
        time.sleep(seconds)
        self.assertEqual(session._hands.done[count:], [])


class Picture(Case):
    def test_from_the_question_to_the_picture_and_the_end(self):
        session, tab = self.open("de-CH", allow=False)
        tab.until("title.textContent === 'Bestätige am PC'")
        self.assertIn("ob dieses Gerät seinen Bildschirm zeigen darf", tab.text())
        self.assertEqual(session.step, "asks")
        session.allow(control=False)
        self.shows(session, tab)
        tab.until(f"{CORNERS} === 'red,green,blue,yellow'")
        codec = "peer.getStats().then(all => all.get([...all.values()].find(one => one.type === 'inbound-rtp').codecId).mimeType)"
        self.assertEqual(tab.js(codec), "video/H264")
        session.close()
        tab.until("title.textContent === 'Fertig'")
        self.assertIn("Du kannst diese Seite schliessen.", tab.text())
        self.assertFalse(tab.js("video.srcObject"))

    def test_the_pc_says_no(self):
        session, tab = self.open("de-DE", allow=False)
        tab.until("title.textContent === 'Bestätige am PC'")
        session.close()
        tab.until("title.textContent === 'Fertig'")
        self.assertIn("Du kannst diese Seite schließen.", tab.text())

    def test_the_person_ends_it(self):
        session, tab = self.open()
        tab.js("leaveButton.click()")
        self.assertEqual(tab.js("title.textContent"), "Done")
        self.until(lambda: self.ended == [""])

    def test_the_key_never_goes_through_the_network(self):
        session, tab = self.open()
        sent = [e["params"]["request"] for e in self.edge.events if e.get("sessionId") == tab.session and e["method"] == "Network.requestWillBeSent"]
        self.assertGreater(len(sent), 2)
        for request in sent:
            self.assertNotIn(session.key, json.dumps([request["url"], request["headers"], request.get("postData", "")]))

    def test_a_false_pc_gets_nothing(self):
        """Somebody else in the Wi-Fi may answer in place of this PC, but does not know the key."""
        real, answers = extend.sign, []

        def sign(key, message):
            if not message.startswith("pc "):
                return real(key, message)
            answers.append(message)
            return real("wrong", message)

        with mock.patch.object(extend, "sign", sign):
            _, tab = self.open(picture=False)
            self.until(lambda: len(answers) > 1)  # it asks again
            self.assertFalse(tab.js("peer.remoteDescription || video.srcObject"))
            self.assertIn("Connecting to your PC", tab.text())

    def test_comes_back_after_a_break(self):
        session, tab = self.open()
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])
        Sender.real._js("peer.close()")  # as when the sender has started anew, or the source has changed
        tab.until("!cover.hidden", 20)
        self.assertIn("Connection interrupted", tab.text())
        self.shows(session, tab)
        tab.until("!lookButton.hidden")
        self.touch(tab, "Move", (0.6, 0.5))  # the finger has never left the glass. It would click somewhere nobody has looked yet
        self.rests(session)
        self.touch(tab, "End")
        self.touch(tab, "Start", (0.1, 0.1))
        self.until(lambda: self.last(session) == [(0.1, 0.1)])

    def test_the_server_does_not_answer_for_a_while(self):
        asked = []
        with mock.patch.object(extend._Handler, "number", lambda handler: (asked.append(1), handler.refuse(500))):
            session, tab = self.open(picture=False)
            self.until(lambda: len(asked) > 1)
        self.shows(session, tab)

    def test_another_app_in_front(self):
        session, tab = self.open()
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])
        turn = "Object.defineProperty(document, 'hidden', {{ configurable: true, get: () => {} }}); document.dispatchEvent(new Event('visibilitychange'))"
        tab.js(turn.format("true"))
        self.until(lambda: not session.visible)
        self.assertIn(("release",), session._hands.done[-2:])
        tab.js(turn.format("false"))
        self.until(lambda: session.visible)
        self.rests(session)

    def test_safari_wants_a_touch_first(self):
        session, tab = self.open("de-CH", picture=False, script="""{
          const play = HTMLMediaElement.prototype.play;
          HTMLMediaElement.prototype.play = function () { return window.touched ? play.call(this) : Promise.reject(new DOMException("", "NotAllowedError")); };
          Object.defineProperty(HTMLMediaElement.prototype, "autoplay", { set() {}, get() { return false; } });
          addEventListener("DOMContentLoaded", () => document.querySelector("video").removeAttribute("autoplay"));
          addEventListener("pointerdown", () => { window.touched = true; }, true); }""")
        tab.until("title.textContent === 'Tippe, um das Bild zu starten'")
        tab.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": 200, "y": 300}])
        tab.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        self.shows(session, tab)


class HomeScreen(Case):
    IPHONE = """Object.defineProperty(navigator, "standalone", { value: %s });
      Object.defineProperty(Document.prototype, "fullscreenEnabled", { get: () => false });"""

    def test_the_way_there(self):
        session, tab = self.open(script=self.IPHONE % "false")
        tab.until("!homeButton.hidden")
        self.assertTrue(tab.js("guide.hidden && fullButton.hidden"))
        icon = "await fetch(document.querySelector('link[rel=apple-touch-icon]').href)"
        self.assertEqual(tab.js(f"(async () => (await createImageBitmap(await ({icon}).blob())).width)()"), 180)
        tab.js("homeButton.click()")  # the name of this PC cannot be found in this browser, so the page takes the number
        tab.until(f"location.hash === '#{session.home['key']}' && location.host.startsWith('{HERE}')")
        self.shows(session, tab)
        tab.until("!guide.hidden")
        for words in ("Tap Share", "Add to Home Screen", "Open “PC Screen” from there"):
            self.assertIn(words, tab.text())
        self.assertEqual(tab.js(MEASURE), [])
        spot = tab.js("(({ left, top }) => [left + 20, top + 20])(clearButton.getBoundingClientRect())")
        tab.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": spot[0], "y": spot[1]}])
        tab.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        tab.until("guide.hidden")
        self.assertFalse(self.felt(session))
        tab.js("homeButton.click()")
        self.assertFalse(tab.js("guide.hidden"))
        self.assertFalse(session.home["used"])

    def test_opened_from_there(self):
        session, tab = self.open(script=self.IPHONE % "true")
        self.until(lambda: session.home["used"])
        self.assertTrue(tab.js("homeButton.hidden && guide.hidden"))


class Fingers(Case):
    def test_each_one_arrives_where_it_is(self):
        session, tab = self.open()
        self.touch(tab, "Start", (0.5, 0.25))
        self.until(lambda: self.last(session) == [(0.5, 0.2)])
        self.touch(tab, "Move", (0.7, 0.8))
        self.until(lambda: self.last(session) == [(0.7, 0.8)])
        self.touch(tab, "Start", (0.7, 0.8), (0.1, 0.1))
        self.until(lambda: self.last(session) == [(0.7, 0.8), (0.1, 0.1)])
        count = len(session._hands.done)
        self.until(lambda: len(session._hands.done) > count + 3)  # they rest. The PC has to hear of them, or it takes them back
        self.touch(tab, "End")
        self.until(lambda: self.last(session) == [])
        self.rests(session)

    def test_what_ios_takes_away_is_no_click(self):
        session, tab = self.open()
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])
        self.touch(tab, "Cancel")
        self.until(lambda: self.last(session) is None)

    def test_only_watching(self):
        session, tab = self.open(control=False)
        self.assertTrue(tab.js("lookButton.hidden && keysButton.hidden && !leaveButton.closest('[hidden]')"))
        self.touch(tab, "Start", (0.4, 0.5), (0.6, 0.5))
        self.assertIn("Viewing only", tab.text())
        self.touch(tab, "Move", (0.2, 0.5), (0.8, 0.5))
        scale = tab.js("look.scale")
        self.assertGreater(scale, 2)
        self.touch(tab, "End")
        self.touch(tab, "Start", (0.5, 0.5))
        before = tab.js("look.x")
        self.touch(tab, "Move", (0.6, 0.5))
        self.assertGreater(tab.js("look.x"), before)
        self.touch(tab, "Move", (9, 0.5))  # never beyond the edge of the picture
        self.assertLessEqual(tab.js("video.getBoundingClientRect().left - area.getBoundingClientRect().left"), 0.5)
        self.touch(tab, "End")
        self.assertEqual([what for what, *_ in session._hands.done if what != "release"], [])
        self.touch(tab, "Start", (0.5, 0.5))
        session.steer(True)
        tab.until("!lookButton.hidden")
        self.touch(tab, "Move", (0.6, 0.5))  # this finger was moving the picture
        self.rests(session)
        self.touch(tab, "End")
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])  # in the enlarged picture as well
        session.steer(False)
        tab.until("lookButton.hidden && !down.size")

    def test_the_magnifier_moves_the_picture_only(self):
        session, tab = self.open()
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])
        tab.js("lookButton.click()")
        self.until(lambda: self.last(session) is None)
        self.touch(tab, "End")
        self.assertEqual((tab.js("look.scale"), tab.js("lookButton.getAttribute('aria-pressed')")), (2, "true"))
        self.assertIn("You are moving the picture", tab.text())
        self.touch(tab, "Start", (0.5, 0.5))
        self.touch(tab, "Move", (0.6, 0.5))
        tab.js("lookButton.click()")
        self.touch(tab, "Move", (0.5, 0.5))
        self.touch(tab, "End")
        self.rests(session)
        self.assertEqual(tab.js("look.scale"), 2)
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])

    def test_the_bar_is_not_the_picture(self):
        session, tab = self.open(width=852, height=393, insets=LANDSCAPE)
        tab.until("bar.classList.contains('calm')")  # after a moment only one button of it is in the way
        self.assertEqual(tab.js("[...bar.children].filter(button => button.offsetWidth).map(button => button.id).join()"), "more")
        self.assertGreaterEqual(tab.js("bar.getBoundingClientRect().left - area.getBoundingClientRect().right"), 0)
        for name, wanted in ("moreButton", "!bar.classList.contains('calm')"), ("lookButton", "looking"):
            spot = tab.js(f"(({{ left, top }}) => [left + 20, top + 20])({name}.getBoundingClientRect())")
            tab.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": spot[0], "y": spot[1]}])
            tab.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            tab.until(wanted)
        self.assertFalse(self.felt(session))

    def test_pencil(self):
        session, tab = self.open()
        tab.js("""window.stroke = (type, x, y, pressure) => { const box = video.getBoundingClientRect(); video.dispatchEvent(new PointerEvent(type, {
          pointerType: "pen", pointerId: 9, clientX: box.left + x * box.width, clientY: box.top + y * box.height, pressure, tiltX: 30, tiltY: -10,
          bubbles: true, cancelable: true })); }""")
        tab.js("stroke('pointermove', .1, .1, 0)")  # hovering
        tab.js("stroke('pointerdown', .5, .25, .5)")
        self.until(lambda: self.last(session, "pen"))
        self.assertEqual(self.last(session, "pen"), [{9: (0.5, 0.25, 0.5, 30, -10)}, False])
        tab.js("stroke('pointermove', .6, .25, .75)")
        self.until(lambda: self.last(session, "pen")[0][9][2] == 0.75)
        count = len(session._hands.done)
        self.until(lambda: len(session._hands.done) > count + 3)  # it rests
        tab.js("stroke('pointerup', .6, .25, 0)")
        self.until(lambda: self.last(session, "pen") == [{}, False])
        self.assertEqual(self.last(session), [])  # it is no finger
        tab.js("stroke('pointerdown', .5, .25, .5)")
        tab.js("stroke('pointercancel', .5, .25, .5)")
        self.until(lambda: self.last(session, "pen") == [{}, True])


class Typing(Case):
    def test_text_and_keys(self):
        session, tab = self.open()
        tab.js("keysButton.click()")
        self.assertTrue(tab.js("document.activeElement === typing"))
        tab.call("Input.insertText", text="Grüezi 😀")
        self.until(lambda: self.last(session, "write") == ["Grüezi 😀"])
        tab.js("typing.value = ''; typing.dispatchEvent(new InputEvent('input'))")  # iOS has deleted the character that always stands there
        self.until(lambda: self.last(session, "key") == ["backspace", []])
        tab.js("typing.value = ' a\\nb'; typing.dispatchEvent(new InputEvent('input'))")
        self.until(lambda: self.last(session, "write") == ["b"])
        self.assertEqual([one for one in session._hands.done if one[0] != "release"][-3:], [("write", "a"), ("key", "enter", []), ("write", "b")])
        for key, code, modifiers, wanted in (("ArrowLeft", 37, 8, ["left", ["shift"]]), ("c", 67, 4, ["c", ["ctrl"]]), ("Tab", 9, 0, ["tab", []]),
                                             ("F5", 116, 0, ["f5", []]), ("Escape", 27, 1, ["esc", ["alt"]])):
            with self.subTest(key=key):
                tab.call("Input.dispatchKeyEvent", type="rawKeyDown", key=key, windowsVirtualKeyCode=code, modifiers=modifiers)
                self.until(lambda wanted=wanted: self.last(session, "key") == wanted)
        tab.js("keysButton.click()")
        self.assertTrue(tab.js("document.activeElement !== typing && keysButton.getAttribute('aria-pressed') === 'false'"))

    def test_a_word_that_is_still_being_composed(self):
        session, tab = self.open()
        tab.js("keysButton.click()")
        tab.js("typing.value = ' に'; typing.dispatchEvent(new InputEvent('input', { isComposing: true }))")
        time.sleep(0.2)
        self.assertEqual(self.last(session, "write"), [])
        tab.js("typing.value = ' 日'; typing.dispatchEvent(new CompositionEvent('compositionend'))")
        self.until(lambda: self.last(session, "write") == ["日"])


class Looks(Case):
    def test_readable_and_large_enough_in_both_languages(self):
        self.assertEqual(*(sorted(json.loads(self.words(name))) for name in ("english", "german")))
        for language, size, insets in (("en-US", (320, 568), {"top": 20}), ("de-CH", (852, 393), LANDSCAPE), ("de-DE", (1366, 1024), {"bottom": 20})):
            with self.subTest(language=language, size=size):
                session, tab = self.open(language, allow=False, width=size[0], height=size[1], insets={"top": 0, "bottom": 0, "left": 0, "right": 0, **insets})
                tab.until("/Confirm|Bestätige/.test(title.textContent)")
                self.assertEqual(tab.js(MEASURE), [])
                self.assertEqual(tab.js("document.documentElement.lang"), language[:2])
                session.allow(control=False)
                self.shows(session, tab)
                session.steer(True)
                tab.until("!lookButton.hidden")
                tab.js("lookButton.click()")
                self.assertEqual(tab.js(MEASURE), [])
                tab.js("bar.className = 'calm'")
                self.assertEqual(tab.js(MEASURE), [])
                self.assertEqual(tab.js("[...document.querySelectorAll('#bar button')].filter(b => !b.getAttribute('aria-label')).length"), 0)
                # The picture is as large as it can be without the edges that iOS needs, and the PC knows that size
                area = self.box(tab, "area")
                self.assertEqual(session.size, (round(area[2] - area[0]), round(area[3] - area[1])))
                tab.js("look.scale = 1; look.x = look.y = 0; place()")
                video = self.box(tab, "video")
                self.assertTrue(abs(video[2] - video[0] - (area[2] - area[0])) < 1 or abs(video[3] - video[1] - (area[3] - area[1])) < 1, (area, video))
                self.assertTrue(all(v >= a - 1 for v, a in zip(video[:2], area[:2], strict=True)), (area, video))
                session.close()  # otherwise its page would take the sender away from the next one
                tab.until("over")

    def box(self, tab, name):
        return tab.js(f"(({{ left, top, right, bottom }}) => [left, top, right, bottom])({name}.getBoundingClientRect())")

    def words(self, name):
        _, tab = self.open(allow=False)
        return tab.until(f"JSON.stringify(Object.keys({name}))")  # nobody has waited yet until the page has its scripts

    def test_turning_the_iphone(self):
        session, tab = self.open()
        self.assertEqual(session.size, (393, 759))
        self.touch(tab, "Start", (0.5, 0.5))
        self.until(lambda: self.last(session) == [(0.5, 0.5)])
        tab.call("Emulation.setSafeAreaInsetsOverride", insets=LANDSCAPE)
        tab.call("Emulation.setDeviceMetricsOverride", width=852, height=393, deviceScaleFactor=2, mobile=True)
        self.until(lambda: session.size == (734, 372))
        self.assertIsNone(self.last(session))  # under the finger there is something else now


if __name__ == "__main__":
    unittest.main()
