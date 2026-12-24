# SPDX-License-Identifier: FSL-1.1-MIT
"""share.html in a real browser against the real server. What only Safari can tell is listed in docs/SHARING.md."""

import io
import json
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from share_double import Iphone, Web
from share_edge import EDGE, Edge, Tab

from mirrorhand import share
from mirrorhand.share import Share, from_phone, text_to_phone

HERE = "127.0.0.1"
FASTER = "const slow = setTimeout; window.setTimeout = (what, ms) => slow(what, ms / 8);"
# Contrast of every visible text against what is behind it, buttons that are too small, and whether the page can be moved sideways
MEASURE = """(() => {
  const rgba = c => { const n = c.match(/[\\d.]+/g).map(Number); return n.length > 3 ? n : [...n, 1]; };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const linear = v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
  const light = ([r, g, b]) => .2126 * linear(r) + .7152 * linear(g) + .0722 * linear(b);
  const behind = node => node ? over(rgba(getComputedStyle(node).backgroundColor), behind(node.parentElement)) : [255, 255, 255, 1];
  const found = [];
  for (const node of document.querySelectorAll('body *')) {
    const text = [...node.childNodes].some(n => n.nodeType === 3 && n.data.trim()), box = node.getBoundingClientRect(), style = getComputedStyle(node);
    if (!box.width || node.closest('noscript') || node.disabled) continue;
    if (text && !['SCRIPT', 'STYLE', 'TEXTAREA'].includes(node.tagName)) {
      const back = behind(node), [a, b] = [light(over(rgba(style.color), back)), light(back)].sort((x, y) => y - x), contrast = (a + .05) / (b + .05);
      if (contrast < 4.5) found.push(`contrast ${contrast.toFixed(1)}: ${node.innerText}`);
    }
    if (node.matches('button, a, label') && (box.width < 44 || box.height < 44)) found.push(`small: ${node.innerText} ${box.width}x${box.height}`);
  }
  if (document.documentElement.scrollWidth > innerWidth) found.push('wider than the screen');
  return found;
})()"""


def picture(color=(90, 140, 220)):
    out = io.BytesIO()
    Image.new("RGB", (400, 300), color).save(out, "JPEG")
    return out.getvalue()


def setUpModule():
    if not EDGE:
        raise unittest.SkipTest("needs Microsoft Edge")
    Case.edge = Edge()
    unittest.addModuleCleanup(Case.edge.close)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # the browser may still hold a file it sends
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.inbox = self.folder / "received"

    def file(self, name, content=b"content"):
        path = self.folder / name
        path.write_bytes(content)
        return path

    def open(self, kind, language="en-US", dark=False, faster=False, **more):
        """-> (the share, the page in the browser)"""
        s = Share(kind, host=HERE, folder=self.inbox, **more)
        self.addCleanup(s.close)
        return s, self.tab(s, language, dark, faster)

    def tab(self, s, language="en-US", dark=False, faster=False, **size):
        tab = Tab(self.edge, language, dark, **size)
        self.addCleanup(tab.close)
        self.addCleanup(lambda: self.assertEqual(tab.errors(), []))
        if faster:
            tab.call("Page.addScriptToEvaluateOnNewDocument", source=FASTER)
        tab.go(s.url)
        self.assertTrue(s.wait("ready", 40), tab.errors())
        return tab

    def received(self):
        return {p.name: p.read_bytes() for p in self.inbox.iterdir()}


class Files(Case):
    def test_pictures_are_shown_and_files_offered(self):
        s, tab = self.open("files", files=[self.file("notes & (more).pdf"), self.file("lake.jpg", picture())])
        tab.until("document.images.length == 1 && document.images[0].naturalWidth == 400")
        text = tab.text()
        for words in ("From your PC", "Touch and hold a picture", "Save to Photos", "lake.jpg", "notes & (more).pdf", "1 KB", "PDF", "Done"):
            self.assertIn(words, text)
        links = json.loads(tab.js("JSON.stringify([...document.links].map(a => [a.getAttribute('href'), a.download]))"))
        self.assertEqual(links, [["file/1", "lake.jpg"], ["file/0", "notes & (more).pdf"]])  # what one can see comes first
        tab.js("document.getElementById('done').click()")
        self.assertTrue(s.wait("done", 60))
        self.assertIn("You can close this page.", tab.text())

    def test_german_with_and_without_sharp_s(self):
        for language, words in (("de-CH", "Du kannst diese Seite schliessen."), ("de-DE", "Du kannst diese Seite schließen."),
                                ("fr-CH", "You can close this page.")):
            with self.subTest(language=language):
                _, tab = self.open("upload", language)
                self.assertEqual(tab.js("document.documentElement.lang"), "de" if "de" in language else "en")
                tab.js("document.getElementById('done').click()")
                self.assertIn(words, tab.text())
        self.assertEqual(tab.js("Object.keys(english).join()"), tab.js("Object.keys(german).join()"))

    def test_a_picture_the_iphone_does_not_know_is_only_offered_as_a_file(self):
        s, tab = self.open("files", faster=True, files=[self.file("odd.heic", b"no picture")])
        with mock.patch.object(s, "moved", wraps=s.moved) as sent:
            tab.until("document.images[0].hidden")
            time.sleep(1.5)
            self.assertLessEqual(sent.call_count, 4)  # it does not load it again and again
            self.assertTrue(tab.js("document.images[0].hidden && document.links.length == 1"))

    def test_a_picture_comes_after_a_break(self):
        s = Share("files", host=HERE, files=[self.file("lake.jpg", picture())])
        self.addCleanup(s.close)
        with mock.patch.object(share._Handler, "file", lambda self, number: self.refuse(404)):
            tab = self.tab(s, faster=True)
            tab.until("document.images[0].hidden")
        tab.until("!document.images[0].hidden && document.images[0].naturalWidth == 400")


class Uploads(Case):
    def test_several_files_with_progress_and_a_clear_end(self):
        film = random.Random(1).randbytes(5_000_000)
        s, tab = self.open("upload")
        self.assertIn("in the folder received", tab.text())
        self.assertFalse(tab.js("document.getElementById('done').disabled"))
        tab.call("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=4_000_000)
        tab.choose(self.file("Zürich 🙂.jpg", picture()), self.file("film.mov", film), self.file("empty.txt", b""))
        tab.until("document.querySelector('progress')?.value > 0.1 && document.querySelector('progress').value < 1")
        self.assertIn("1 of 3 sent. Keep this page open", tab.text())
        self.assertTrue(tab.js("document.getElementById('done').disabled"))
        tab.until("document.querySelectorAll('.tick').length == 3")
        self.assertEqual(self.received(), {"Zürich 🙂.jpg": picture(), "film.mov": film, "empty.txt": b""})
        self.assertIn("3 of 3 sent", tab.text())
        self.assertNotIn("Keep this page open", tab.text())
        tab.js("document.getElementById('done').click()")
        self.assertTrue(s.wait("done", 60))

    def test_the_wifi_drops_in_the_middle(self):
        film = random.Random(2).randbytes(6_000_000)
        s, tab = self.open("upload", faster=True)
        tab.call("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=3_000_000)
        tab.choose(self.file("film.mov", film), self.file("next.txt"))
        tab.until("document.querySelector('progress')?.value > 0.2")
        tab.offline(True)
        tab.until("!document.getElementById('lost').hidden")
        self.assertIn("No connection to the PC", tab.text())
        self.assertGreater(s._uploads[0].got, 0)
        tab.offline(False)
        tab.until("document.querySelectorAll('.tick').length == 2")
        self.assertTrue(tab.js("document.getElementById('lost').hidden"))
        self.assertEqual(self.received(), {"film.mov": film, "next.txt": b"content"})

    def test_the_page_is_loaded_again_in_the_middle(self):
        film = random.Random(3).randbytes(6_000_000)
        s, tab = self.open("upload")
        tab.call("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=3_000_000)
        path = self.file("film.mov", film)
        tab.choose(self.file("a.txt"), path)
        tab.until("document.querySelector('progress')?.value > 0.2 && document.querySelectorAll('.tick').length == 1")
        tab.call("Page.reload")
        tab.until("document.body.innerText.includes('Interrupted')")
        self.assertIn("1 of 1 sent", tab.text())
        had = s._uploads[1].got
        self.assertGreater(had, 0)
        tab.offline(False)
        tab.choose(path)
        tab.until("document.querySelectorAll('.tick').length == 2")
        self.assertNotIn("Interrupted", tab.text())
        self.assertEqual(self.received(), {"a.txt": b"content", "film.mov": film})
        self.assertGreaterEqual(s._uploads[1].got, had)

    def test_a_file_the_pc_does_not_take_is_said_and_does_not_stop_the_others(self):
        with mock.patch.object(share, "MAX_BYTES", 100):
            _, tab = self.open("upload")
            tab.choose(self.file("a.txt"), self.file("huge.bin", bytes(101)), self.file("b.txt", b"b"))
            tab.until("document.querySelectorAll('.tick').length == 2")
        self.assertIn("2 of 3 sent", tab.text())
        self.assertIn("Too large", tab.text())
        self.assertFalse(tab.js("document.getElementById('done').disabled"))
        self.assertEqual(sorted(self.received()), ["a.txt", "b.txt"])

    def test_gives_up_on_a_file_that_makes_no_progress(self):
        s, tab = self.open("upload", faster=True)
        with mock.patch.object(s, "take", side_effect=OSError(28, "drive full")):
            tab.choose(self.file("a.txt"))
            tab.until("document.body.innerText.includes('Could not be sent')", 20)

    def test_a_name_is_never_read_as_markup(self):
        s = Share("upload", host=HERE, folder=self.inbox)
        self.addCleanup(s.close)
        Web(s.url).begin("<img src=x onerror=document.title='bad'>*b*", 5)
        tab = self.tab(s)
        self.assertIn("<img src=x onerror=document.title='bad'>*b*", tab.text())
        self.assertEqual(tab.js("document.title"), "MirrorHand")


class Clipboard(Case):
    TEXT = "Grüsse 🙂\n\t\"</textarea><script>document.title='bad'</script>\" *b*"

    def test_copy_with_the_keys(self):
        for text in (self.TEXT, self.TEXT * 2000):
            s, tab = self.open("copy", text=text)
            self.assertTrue(tab.js("document.activeElement.selectionEnd == document.activeElement.value.length"))
            self.assertLess(tab.js("document.activeElement.value.length"), 6000)
            self.assertTrue(tab.js("pasteboard('copy')") == text)
            self.assertTrue(s.wait("copied", 60))
            self.assertIn("You can paste the text anywhere now", tab.text())
            self.assertEqual(tab.js("document.title"), "MirrorHand")
            self.assertTrue(tab.js("pasteboard('copy')") == text)  # a second key press does not spoil it

    def test_copy_with_a_tap_in_the_middle(self):
        s, tab = self.open("copy", text=self.TEXT)
        tab.js("document.elementFromPoint(innerWidth / 2, innerHeight / 2).click()")
        self.assertTrue(s.wait("copied", 60))
        self.assertEqual(tab.js("window.copied"), self.TEXT)

    def test_paste_text_and_pictures(self):
        s, tab = self.open("paste")
        self.assertIn("field", tab.js("document.activeElement.className"))
        self.assertIn("field", tab.js("document.elementFromPoint(innerWidth / 2, innerHeight / 2).className"))  # where MirrorHand taps
        tab.js("pasteboard('paste')")  # an empty clipboard does nothing
        self.assertFalse(s.wait("pasting", 0.3))
        tab.js("""{ const data = new DataTransfer();
                    data.setData('text/plain', 'Grüsse 🙂');
                    for (const part of ['one', 'two']) data.items.add(new File([part], 'image.png', { type: 'image/png', lastModified: 5 }));
                    pasteboard('paste', data); pasteboard('paste', data); }""")
        self.assertTrue(s.wait("pasting", 60))
        self.assertTrue(s.wait("pasted", 60))
        self.assertEqual(s.clip.text, "Grüsse 🙂")
        self.assertEqual([p.read_bytes() for p in s.clip.files], [b"one", b"two"])
        tab.until("document.body.innerText.includes('You can close this page.')")

    def test_a_link_counts_as_text(self):
        s, tab = self.open("paste")
        tab.js("{ const data = new DataTransfer(); data.setData('text/uri-list', 'https://example.org/'); pasteboard('paste', data); }")
        self.assertTrue(s.wait("pasted", 60))
        self.assertEqual(s.clip.text, "https://example.org/")

    def test_what_does_not_arrive_is_said(self):
        s, tab = self.open("paste")
        with mock.patch.object(share, "MAX_BYTES", 1):
            tab.js("{ const data = new DataTransfer(); data.items.add(new File(['one'], 'image.png')); pasteboard('paste', data); }")
            self.assertTrue(s.wait("failed", 60))
        tab.until("document.body.innerText.includes('Not everything arrived')")
        self.assertFalse(s.wait("pasted", 0))


class Ending(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(share, "LINGER", 60)  # the page has to learn about the end, however busy the PC is
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_pc_ends_the_exchange(self):
        for kind in ("files", "upload", "copy", "paste"):
            s, tab = self.open(kind, faster=True)
            s.close()
            tab.until("document.body.innerText.includes('This page has expired')")
            tab.call("Page.reload")  # as long as the PC still answers
            tab.until("document.body.innerText.includes('This page has expired')")

    def test_the_pc_has_gone_for_good(self):
        s, tab = self.open("upload", faster=True)
        s._end = time.monotonic() + 3
        tab.until("deadline < Date.now() + 5000")
        tab.offline(True)
        tab.until("document.body.innerText.includes('This page has expired')")

    def test_the_page_knows_whether_it_is_in_front(self):
        s, tab = self.open("upload", faster=True)
        self.assertTrue(s.visible)
        tab.js("Object.defineProperty(document, 'hidden', { value: true, configurable: true }); document.dispatchEvent(new Event('visibilitychange'))")
        self.assertTrue(s.wait("hidden", 60))
        time.sleep(0.8)
        self.assertFalse(s.visible)
        tab.js("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
        end = time.monotonic() + 60
        while not s.visible:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)


class Looks(Case):
    def test_readable_and_large_enough_everywhere(self):
        files = [self.file("lake.jpg", picture()), self.file("a very long name without any end " * 3 + ".pdf"), self.file("x" * 90 + ".zip"),
                 self.file("noending")]
        for kind, dark, language in (("files", False, "de-DE"), ("files", True, "en-US"), ("upload", False, "en-US"), ("upload", True, "de-DE"),
                                     ("copy", True, "de-DE"), ("paste", False, "de-DE")):
            s = Share(kind, host=HERE, folder=self.inbox, files=files if kind == "files" else (), text="Text " * 500)
            self.addCleanup(s.close)
            Web(s.url).begin("broken.mov", 5)
            tab = self.tab(s, language, dark, width=320, height=520)
            if kind == "upload":
                tab.choose(*files)
                tab.until("document.querySelectorAll('.tick').length == 4")
            for size in (17, 53):  # the usual text and the largest one of the accessibility settings
                with self.subTest(kind=kind, dark=dark, size=size):
                    tab.js(f"document.documentElement.style.fontSize = '{size}px'")
                    self.assertEqual(tab.js(MEASURE), [])
            tab.js("document.documentElement.style.fontSize = ''; lostNote.hidden = false")
            self.assertEqual(tab.js(MEASURE), [])
            tab.js("end('expired', 'again', CLOCK)")
            self.assertEqual(tab.js(MEASURE), [])


class BrowserPhone(Iphone):
    """The stand-in for the iPhone, but Safari is a real browser with the real page."""

    def __init__(self, open_tab):
        super().__init__()
        self.open_tab, self.browser = open_tab, None

    def load(self, url):
        self.browser = self.open_tab(url)

    @property
    def page(self):
        return None

    def do_key(self, step):
        if self.apps[0] == "Safari" and self.browser and "cmd+c" in step.text:
            self.text = self.browser.js("pasteboard('copy')")
        elif self.apps[0] == "Safari" and self.browser and "cmd+v" in step.text:
            self.browser.js(f"{{ const data = new DataTransfer(); data.setData('text/plain', {json.dumps(self.text)}); pasteboard('paste', data); }}")
        else:
            super().do_key(step)


class WholeWay(Case):
    def phone(self):
        def open_tab(url):
            tab = Tab(self.edge)
            self.addCleanup(tab.close)
            tab.go(url)
            return tab
        return BrowserPhone(open_tab)

    def test_text_to_the_iphone(self):
        phone = self.phone()
        self.assertEqual(text_to_phone("Grüsse 🙂\nzwei", phone, host=HERE), "pasted")
        self.assertTrue(phone.pages["Notes"].endswith("Grüsse 🙂\nzwei"))
        self.assertEqual(phone.tabs, Iphone().tabs)

    def test_text_from_the_iphone(self):
        phone = self.phone()
        phone.text = "Grüsse 🙂\nzwei"
        self.assertEqual(from_phone(phone, self.inbox, host=HERE).text, "Grüsse 🙂\nzwei")
        self.assertEqual(phone.apps[0], "Notes")


if __name__ == "__main__":
    unittest.main()
