# SPDX-License-Identifier: FSL-1.1-MIT
"""Files and clipboard as the local API offers them: the real control port decides who may use the iPhone, the real servers wait for it, and
bridge_double plays its Safari and its shortcut. No test touches the clipboard of this PC."""

import contextlib
import io
import logging
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from bridge_double import Iphone, Item, Shortcut, note
from drawn import marked_page, over_the_air
from PIL import Image
from test_bridge import HERE, PC, PNG, free_port, until
from test_ocr import draw

from mirrorhand import bridge, control, devices, exchange, network, pack, share, store
from mirrorhand.exchange import Exchange
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from mirrorhand.network import PRIVATE, PUBLIC, Net
from mirrorhand.session import Session
from mirrorhand.steps import parse
from tests.known import met
from tests.stand import Stand, run

logging.getLogger("control").addHandler(logging.NullHandler())


class Hand:
    """How an exchange reaches the double: over the real control port, so that it knows who uses the iPhone and can stop them."""

    def __init__(self, iphone, who, closed=None):
        self.iphone, self.link, self.meanwhile = iphone, Link(who), lambda: None
        self.eyes = types.SimpleNamespace(frames=types.SimpleNamespace(close=lambda: closed is None or closed.append(who)), picture=self.picture)

    def picture(self):
        if not self.iphone.picture:
            raise PhoneError("NO_PICTURE", "the iPhone is not mirrored")
        return self.iphone.picture

    def screen(self):
        self.meanwhile()
        return self.iphone.screen()

    def do(self, step):
        self.meanwhile()
        self.link("activity", step=step.name)
        self.link("touch", x=0, y=0)
        return self.iphone.do(step)


class Windows:
    """The clipboard of this PC, as far as an exchange looks at it."""

    def __init__(self, contents):
        self.contents, self.asked = contents, 0

    def number(self):
        return len(self.contents)

    def text(self):
        self.asked += 1
        return self.contents[-1][0].replace("\n", "\r\n") if self.contents else ""

    def files(self):
        return [str(file) for file in self.contents[-1][1]] if self.contents else []


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.stand = Stand(fps=1)
        self.addCleanup(self.stand.close)
        self.set(bridge, LOOK=0.02, SOON=0.2, BUSY=0.5, COMES=20.0, AWAKE=0)  # a PC with much to do may take its time
        self.set(share, LINGER=0, own_address=lambda: HERE)
        self.set(exchange, language=lambda: "en")
        self.joins(PRIVATE)
        self.iphone, self.closed, self.events, self.clipboard = Iphone(), [], [], []
        self.exchange = Exchange(lambda kind, content: self.events.append((kind, content)), lambda *content: self.clipboard.append(content),
                                 lambda who: Hand(self.iphone, who, self.closed), Windows(self.clipboard), folder=self.folder / "Downloads",
                                 host=HERE, port=free_port())
        self.exchange.start()
        self.addCleanup(self.exchange.close)
        self.id = met("bluetooth", "an iPhone")["id"]
        self.person = Link(PERSON)
        self.addCleanup(self.person.close)

    @contextlib.contextmanager
    def landing(self):
        """What reaches the iPhone, one after the other: (who, which keys are down, or their name)"""
        landed, listens = [], threading.Event()
        with contextlib.closing(Link("a window")) as window:
            def hear():
                for e in window.watch(inputs=True):
                    listens.set()  # the state comes first
                    if e["event"] == "input":
                        landed.append((e["who"], e.get("down", e.get("combo"))))

            thread = threading.Thread(target=hear)
            thread.start()
            self.assertTrue(listens.wait(10))
            yield landed
            window.hang_up()
            thread.join(10)

    def set(self, module, **values):
        for name, value in values.items():
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def joins(self, category, id="home"):
        self.set(network, at=lambda address: Net("Wi-Fi", 71, address, category=category, id=id))

    def install(self, ask=False):
        """The shortcut is on the iPhone and has been started once."""
        self.iphone.shortcut = Shortcut(self.iphone, self.exchange.bridge.invite(self.id), ask)
        until(lambda: self.exchange.bridge.trouble or self.reachable())
        self.iphone.start()
        self.iphone.finish()
        self.assertTrue(self.exchange.bridge.works(self.id), self.iphone.errors)
        self.iphone.notes.clear(), self.iphone.saved.clear()
        self.iphone.text = ""

    def reachable(self):
        with contextlib.suppress(OSError):
            self.iphone.shortcut.fetch(self.iphone.shortcut.text)
            return True

    def file(self, name, content=b"content"):
        path = self.folder / name
        path.write_bytes(content)
        return str(path)

    def fails(self, code, work, *arguments, **more):
        with self.assertRaises(PhoneError) as e:
            work(*arguments, **more)
        self.assertEqual(e.exception.code, code)
        return e.exception.detail

    def told(self, kind):
        return [content for k, content in self.events if k == kind]

    def state(self):
        now = self.person("status")
        return now["state"], now["who"], now["paused"]


class ToThePhone(Case):
    def test_dropped_files_are_saved(self):
        self.install()
        for names, english, german in ((["a.png", "b.mov"], "Saved in Photos", "In Fotos gesichert"), (["c.pdf"], "Saved in Files", "In Dateien gesichert"),
                                       (["d.png", "e.pdf"], "Saved in Photos and Files", "In Fotos und Dateien gesichert")):
            files = [self.file(name) for name in names]
            self.assertEqual(self.exchange.share(files), {"how": "saved", "text": english, "public": False})
            with mock.patch.object(exchange, "language", return_value="de"):
                self.assertEqual(self.exchange.share(files)["text"], german)
        self.assertEqual(({i.name for i in self.iphone.photos}, {i.name for i in self.iphone.saved}), ({"a.png", "b.mov", "d.png"}, {"c.pdf", "e.pdf"}))
        self.assertNotIn("open Safari", self.iphone.steps)
        self.assertEqual({(e["way"], e["state"]) for e in self.told("share")}, {("to_phone", "running"), ("to_phone", "done")})
        self.assertEqual(self.told("share")[-1], {"state": "done", "way": "to_phone", "done": 1, "name": "e.pdf"})

    def test_without_the_shortcut_the_person_saves_them_on_a_page(self):
        self.assertEqual(self.exchange.share([self.file("a.txt")]), {"how": "page", "text": "Now save it on the iPhone", "public": False})
        self.assertEqual((self.iphone.page.kind, self.events), ("files", []))  # nothing has moved yet
        self.assertEqual(self.iphone.page.web.ask("GET", "file/0")[2], b"content")
        until(lambda: self.told("share") == [{"state": "running", "way": "to_phone", "done": 1.0, "name": "a.txt"}])
        self.iphone.page.report("done")
        until(lambda: self.told("share")[-1]["state"] == "done")
        self.assertEqual((self.iphone.apps[0], len(self.iphone.tabs)), ("Notes", 1))  # the app from before, and the tab is closed
        self.assertEqual(self.closed, ["MirrorHand"] * 2)

    def test_what_fails_is_told(self):
        self.set(share, OPEN_TIME=0.2)
        self.iphone.loads = False
        self.fails("PAGE_NOT_OPENED", self.exchange.share, [self.file("a.txt")])
        self.assertEqual(self.told("share"), [{"state": "failed", "way": "to_phone", "done": 0, "name": "a.txt"}])
        self.fails("FILE_NOT_READABLE", self.exchange.share, [str(self.folder / "gone.txt")])
        self.fails("BAD_REQUEST", self.exchange.share, [])

    def pack(self):
        """A folder on this PC, and an empty one for temporary files"""
        (self.folder / "Ferien.jpg").mkdir()
        (self.folder / "Ferien.jpg" / "a.txt").write_text("content")
        (self.folder / "temp").mkdir()
        self.set(tempfile, tempdir=str(self.folder / "temp"))
        return str(self.folder / "Ferien.jpg")

    def left(self):
        return [*(self.folder / "temp").iterdir()]

    def unpacked(self, content):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def test_a_folder_arrives_as_a_zip_file(self):
        self.install()
        folder = self.pack()
        self.assertEqual(self.exchange.share([self.file("b.pdf"), folder]), {"how": "saved", "text": "Saved in Files", "public": False})
        self.assertEqual([i.name for i in self.iphone.saved], ["b.pdf", "Ferien.jpg.zip"])
        self.assertEqual(self.unpacked(self.iphone.saved[-1].data), {"Ferien.jpg/": b"", "Ferien.jpg/a.txt": b"content"})
        self.assertEqual((self.told("share")[-1], self.left()), ({"state": "done", "way": "to_phone", "done": 1, "name": "Ferien.jpg.zip"}, []))
        self.assertEqual(self.exchange.to_phone("", [folder])["how"], "pasted")
        self.assertTrue(self.iphone.pages["Notes"].endswith("[Ferien.jpg.zip]"))
        self.assertEqual(self.left(), [])

    def test_a_folder_on_a_page_stays_until_the_person_is_done(self):
        self.assertEqual(self.exchange.share([self.pack()])["how"], "page")
        self.assertEqual(self.told("share"), [{"state": "running", "way": "to_phone", "done": 0.0, "name": "Ferien.jpg"}])  # it is being packed
        self.assertEqual(len(self.left()), 1)
        self.assertIn("Ferien.jpg/a.txt", self.unpacked(self.iphone.page.web.ask("GET", "file/0")[2]))
        self.iphone.page.report("done")
        until(lambda: self.told("share")[-1]["state"] == "done")
        self.assertEqual(self.left(), [])

    def test_a_folder_that_does_not_arrive_leaves_nothing_behind(self):
        folder, stop = self.pack(), threading.Event()
        self.set(share, OPEN_TIME=0.2)
        self.iphone.loads = False
        self.fails("PAGE_NOT_OPENED", self.exchange.share, [folder])
        self.iphone.steps.clear()
        stop.set()
        self.fails("STOPPED", self.exchange.share, [folder], stop)
        self.set(pack, MAX_BYTES=3)
        self.fails("TOO_LARGE", self.exchange.share, [folder])
        self.assertEqual((self.left(), self.iphone.steps, self.told("share")[-1]["state"]), ([], [], "failed"))

    def test_who_does_not_see_us_hears_from_windows(self):
        """«Send to» in the Explorer"""
        self.install()
        file = self.file("a.pdf")
        self.exchange.share([file], tell=True)
        self.exchange.share([file, file])  # from the window: it shows the answer itself
        said = {"tag": "sent", "button": "", "does": ""}
        self.assertEqual(self.told("message"), [{**said, "title": "a.pdf", "text": "Saved in Files"}])
        self.events.clear()
        self.set(exchange, language=lambda: "de")
        for code, text in (("NO_BLUETOOTH", "Dein iPhone ist nicht verbunden"), ("NO_PICTURE", "gesperrt"), ("TOO_LARGE", "zu gross"),
                           ("FILE_NOT_READABLE", "in Gebrauch"), ("PAGE_NOT_OPENED", "versuche es nochmals")):
            with self.subTest(code), mock.patch.object(self.exchange.bridge, "send_files", side_effect=PhoneError(code, "")):
                self.fails(code, self.exchange.share, [file, file], tell=True)
                told = self.told("message")[-1]
                self.assertEqual({**told, "text": ""}, {**said, "title": "2 Dateien", "text": ""})
                self.assertIn(text, told["text"])
        self.events.clear()
        self.fails("BAD_REQUEST", self.exchange.share, [], tell=True)
        self.assertEqual(self.events, [])

    def test_a_text_is_typed_or_pasted(self):
        self.assertEqual(self.exchange.to_phone("Łódź", None)["how"], "pasted")  # the Swiss keyboard has no «ł»
        self.assertIn("open Safari", self.iphone.steps)
        self.install()
        self.iphone.steps.clear()
        self.assertEqual(self.exchange.to_phone("Łódź", None)["how"], "pasted")
        self.assertNotIn("open Safari", self.iphone.steps)
        devices.change(self.id, {"layout": "pl"})
        self.assertEqual(self.exchange.to_phone("Łódź", None)["how"], "typed")
        self.assertTrue(self.iphone.pages["Notes"].endswith("Łódź" * 3))

    def test_a_line_break_at_the_end_is_left_out(self):
        """A cell of a table and a line that was marked as a whole have one. Typed, it could send the message."""
        for text in "milk\r\n", "bread\n":
            self.assertEqual(self.exchange.to_phone(text, None)["how"], "typed")
        self.assertEqual(self.iphone.steps, ['type "milk"', 'type "bread"'])
        for text in "one\ntwo", "\n":
            self.assertEqual(self.exchange.to_phone(text, None)["how"], "pasted")
            self.assertEqual(self.iphone.text, text)

    def test_before_an_iphone_was_there(self):
        devices.forget(self.id)
        self.assertEqual(self.exchange.to_phone("milk", None)["how"], "typed")

    def test_copied_files_are_pasted(self):
        self.install()
        self.assertEqual(self.exchange.to_phone("", [self.file("a.png"), self.file("b.pdf")])["how"], "pasted")
        self.assertTrue(self.iphone.pages["Notes"].endswith(" [a.png] [b.pdf]"))
        self.assertEqual(self.told("share")[-1], {"state": "done", "way": "to_phone", "done": 1, "name": "b.pdf"})

    def test_what_cannot_be_pasted_is_saved(self):
        self.install()
        files = [self.file("a.png"), self.file("b.pdf"), self.file("c.pdf")]
        self.iphone.hook = lambda path, form: path.endswith("/b.pdf") and self.iphone.to_front("Mail")  # the app is gone
        self.assertEqual(self.exchange.to_phone("", files)["how"], "saved")
        self.assertEqual([i.name for i in self.iphone.saved], ["b.pdf", "c.pdf"])
        self.iphone.finish()  # otherwise its last request could already bring Notes to the front
        self.iphone.hook = lambda path, form: self.iphone.to_front("Notes")
        self.assertEqual(self.exchange.to_phone("", files[1:2])["how"], "copied")  # one alone waits in the clipboard

    def test_without_the_shortcut_files_wait_on_a_page(self):
        self.assertEqual(self.exchange.to_phone("", [self.file("a.png"), self.file("b.pdf")])["how"], "page")
        self.assertEqual(len(self.iphone.page.web.json("state")["files"]), 2)

    def test_either_a_text_or_files(self):
        for text, files in (("", None), ("", []), ("a", ["b"])):
            self.fails("BAD_REQUEST", self.exchange.to_phone, text, files)
        self.assertEqual((self.iphone.steps, self.events), ([], []))


class FromThePhone(Case):
    def test_what_was_copied(self):
        self.iphone.text = "Grüsse"
        self.assertEqual(self.exchange.from_phone()["text"], "Grüsse")  # without the shortcut
        self.install()
        self.iphone.files = [("Bild.png", PNG)]
        clip = self.exchange.from_phone()
        path = self.folder / "Downloads" / "Bild.png"
        self.assertEqual((clip["files"], path.read_bytes()), ([str(path)], PNG))
        self.assertEqual(self.clipboard, [("Grüsse", ()), ("", (path,))])
        self.assertEqual(self.told("received"), [{"files": [], "text": True, "read": False},
                                                 {"files": [{"path": str(path), "name": "Bild.png", "size": len(PNG)}], "text": False, "read": False}])
        self.assertEqual(self.told("share")[-1], {"state": "done", "way": "from_phone", "done": 1, "name": "Bild.png"})

    def test_nobody_wants_to_see_it(self):
        self.install()
        self.iphone.steps.clear()
        self.closed.clear()
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        self.assertEqual((self.iphone.steps, self.closed), ([], [PERSON]))

    def test_shared_there(self):
        self.install()
        self.iphone.start([Item("film.mov", "video/quicktime", b"x" * 600_000), note("a sentence")])
        self.iphone.finish()
        until(lambda: self.told("received"))
        path = self.folder / "Downloads" / "film.mov"
        self.assertEqual(self.clipboard, [("a sentence", (path,))])
        self.assertEqual(self.told("received"), [{"files": [{"path": str(path), "name": "film.mov", "size": 600_000}], "text": True, "read": False}])
        news = [e for e in self.told("share") if e["way"] == "from_phone"]
        self.assertEqual(({e["name"] for e in news}, news[0]["state"], news[-1]["state"]), ({"film.mov"}, "running", "done"))

    def test_a_connection_that_breaks(self):
        self.install()
        with mock.patch.object(bridge, "SPARE", 2**60), self.assertLogs(bridge.log):
            self.iphone.start([Item("film.mov", "video/quicktime", b"x")])
            self.iphone.finish()
        self.assertEqual(self.told("share")[-1], {"state": "failed", "way": "from_phone", "done": 0, "name": "film.mov"})
        self.assertEqual((self.told("received"), self.clipboard), ([], []))

    def test_the_clipboard_of_windows_is_busy(self):
        def busy(*_):
            raise PhoneError("CLIPBOARD_BUSY", "another program does not let go of it")

        self.exchange._put = busy
        self.install()
        self.iphone.text = "Grüsse"
        self.fails("CLIPBOARD_BUSY", self.exchange.from_phone)
        self.assertEqual(self.told("received"), [])
        with self.assertLogs(exchange.log):
            self.iphone.start([Item("a.pdf", "application/pdf", b"x"), note("a sentence")])
            self.iphone.finish()
            until(lambda: self.told("received"))
        self.assertEqual([(len(e["files"]), e["text"]) for e in self.told("received")], [(1, False)])  # the file is there, the text is not

    def test_a_virus_scanner_takes_the_file_away(self):
        self.exchange._arrived(share.Clip("", (self.folder / "gone.exe",)))
        self.assertEqual(self.events, [("share", {"state": "failed", "way": "from_phone", "done": 0, "name": "gone.exe"})])

    def test_nothing_comes_after_the_end(self):
        self.exchange._ended("from_phone", "a.mov")
        self.exchange._comes(9, 9, "a.mov")  # a page tells its last piece a little late
        self.assertEqual([e["state"] for e in self.told("share")], ["done"])

    def test_chosen_on_a_page(self):
        """Without the shortcut there is no entry in the share sheet."""
        self.assertEqual(self.exchange.receive(), {"text": "Now choose on the iPhone", "public": False})
        self.assertEqual((self.iphone.page.kind, self.events, self.closed), ("upload", [], ["MirrorHand"]))  # the person can use the iPhone now
        self.iphone.page.web.send("Bild.png", PNG)
        until(lambda: self.told("share") == [{"state": "running", "way": "from_phone", "done": 1.0, "name": "Bild.png"}])
        self.iphone.page.web.send("a.pdf", b"content")
        self.assertEqual(self.told("received"), [])
        self.iphone.page.report("done")
        until(lambda: self.told("received"))
        files = tuple(self.folder / "Downloads" / name for name in ("Bild.png", "a.pdf"))
        self.assertEqual(([file.read_bytes() for file in files], self.clipboard), ([PNG, b"content"], [("", files)]))
        self.assertEqual([file["name"] for file in self.told("received")[0]["files"]], ["Bild.png", "a.pdf"])
        self.assertEqual(self.told("share")[-1], {"state": "done", "way": "from_phone", "done": 1, "name": "a.pdf"})
        self.assertEqual((self.iphone.apps[0], len(self.iphone.tabs)), ("Notes", 1))

    def test_nothing_was_chosen(self):
        self.exchange.receive()
        self.iphone.page.report("done")
        until(lambda: self.events)
        self.assertEqual((self.events, self.clipboard), ([("share", {"state": "failed", "way": "from_phone", "done": 0, "name": ""})], []))


class Quietly(Case):
    """Ctrl+C in the window: what can come from the iPhone without anything opening there, and what must not pass for copied."""

    TEXT = "Wir treffen uns beim grossen Baum neben der Kirche, dort hat es genug Platz für alle Velos."

    def setUp(self):
        super().setUp()
        self.set(bridge, AWAKE=60.0, HOLD=5.0, PROMPT=1.0)
        self.set(exchange, SOON=0.05)
        self.addCleanup(self.exchange.bridge.left)

    def wake(self, text="from before"):
        self.install()
        self.iphone.text = text
        self.assertEqual(self.exchange.from_phone()["text"], text)
        until(self.exchange.bridge.awake)
        self.forget()

    def forget(self):
        self.iphone.steps.clear(), self.clipboard.clear(), self.events.clear()

    def mark(self, text, last=99):
        page, marked = marked_page([text], 0, min(last, len(text.split()) - 1))
        self.iphone.picture = over_the_air(page.picture)
        return marked

    def test_the_shortcut_that_is_awake_brings_exactly_what_was_copied(self):
        self.wake()
        self.iphone.text = "Grüsse 🙂\nAnna"
        self.assertEqual(self.exchange.from_phone(quiet=True), {"text": "Grüsse 🙂\nAnna", "files": [], "read": False, "public": False})
        self.assertEqual((self.iphone.steps, self.clipboard, self.told("received")),
                         ([], [("Grüsse 🙂\nAnna", ())], [{"files": [], "text": True, "read": False}]))
        until(self.exchange.bridge.awake)
        self.iphone.text, self.iphone.files = "", [("Bild.png", PNG)]
        self.assertEqual([Path(file).read_bytes() for file in self.exchange.from_phone(quiet=True)["files"]], [PNG])

    def test_otherwise_the_marked_text_is_read_and_that_is_said(self):
        self.joins(PUBLIC, "café")  # nothing goes over it
        self.iphone.text, text = "exactly", self.mark(self.TEXT)
        self.assertEqual(self.exchange.from_phone(quiet=True), {"text": text, "files": [], "read": True, "public": False})
        self.assertEqual((self.iphone.steps, self.clipboard, self.events), ([], [(text, ())], [("received", {"files": [], "text": False, "read": True})]))
        self.forget()
        self.assertEqual(self.exchange.from_phone()["read"], False)  # the exact way is another call
        self.assertEqual(self.clipboard, [("exactly", ())])

    def test_what_was_read_with_a_doubt_never_reaches_the_clipboard(self):
        self.mark("Das Passwort ist sonneRegen7 und nichts anderes")
        self.assertIn("the shortcut is not awake on the iPhone, and the marked text was read, but it has an address, a code",
                      self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True))
        self.assertEqual((self.clipboard, self.events, self.iphone.steps), ([], [], []))

    def test_nothing_is_marked_or_there_is_no_picture(self):
        for picture in Image.new("RGB", (666, 1440), "white"), None:
            self.iphone.picture = picture
            self.assertIn("no text is marked", self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True))

    def test_the_person_can_turn_the_reading_off(self):
        self.mark(self.TEXT)
        store.save("settings.json", {"clipboard": {"read": False}})
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        store.save("settings.json", {"clipboard": {"read": True}})
        self.assertTrue(self.exchange.from_phone(quiet=True)["read"])

    def test_an_iphone_that_has_not_copied_yet(self):
        """Its clipboard still has the text from before. That must not pass for the new one."""
        self.wake()
        text = self.mark(self.TEXT)

        def hook(path, form):
            if form and form.data != text.encode():
                self.iphone.text = text  # now it has

        self.iphone.hook = hook
        self.assertEqual(self.exchange.from_phone(quiet=True)["text"], text)
        self.assertEqual(self.clipboard, [(text, ())])

    def test_an_iphone_that_does_not_copy_at_all(self):
        self.wake()
        text = self.mark(self.TEXT)
        self.assertEqual(self.exchange.from_phone(quiet=True), {"text": text, "files": [], "read": True, "public": False})
        self.mark(f"{self.TEXT} anna@example.com")
        self.iphone.text = ""  # and now not even that
        self.assertIn("nothing new is in the clipboard of the iPhone", self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True))
        self.assertEqual(self.clipboard, [(text, ())])

    def test_nothing_new_leaves_the_clipboard_of_windows_alone(self):
        self.wake()
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        self.assertEqual((self.clipboard, self.events), ([], []))
        self.exchange.to_phone("ein Text vom PC mit 🙂", None)
        self.forget()
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)  # it does not come back
        self.assertEqual((self.clipboard, self.events), ([], []))

    def test_a_picture_that_is_still_there_does_not_come_twice(self):
        self.wake()
        self.iphone.text, self.iphone.files = "", [("Bild.png", PNG)]
        self.assertEqual(len(self.exchange.from_phone(quiet=True)["files"]), 1)
        self.forget()
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        text = self.mark(self.TEXT)
        self.assertEqual(self.exchange.from_phone(quiet=True)["text"], text)  # read, and not the old picture
        self.assertEqual((self.clipboard, [p.name for p in (self.folder / "Downloads").iterdir()]), ([(text, ())], ["Bild.png"]))
        self.assertNotIn("running", self.told("share")[-1].values())
        self.forget()
        self.iphone.files = [("Bild.png", PNG + b"2")]  # another one is new, whatever is marked
        self.assertEqual(len(self.exchange.from_phone(quiet=True)["files"]), 1)

    def test_a_file_from_the_pc_does_not_come_back(self):
        self.wake()
        self.assertEqual(self.exchange.to_phone("", [self.file("a.png", PNG)])["how"], "pasted")
        until(self.exchange.bridge.awake)
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        self.assertEqual((self.clipboard, [*(self.folder / "Downloads").iterdir()]), ([], []))

    def test_the_same_text_once_more(self):
        self.wake(self.TEXT)
        self.mark(self.TEXT)
        self.assertEqual(self.exchange.from_phone(quiet=True)["read"], False)
        self.assertEqual(self.clipboard, [(self.TEXT, ())])

    def test_an_old_text_that_is_almost_the_same_does_not_pass_for_the_new_one(self):
        """Only the time is another one. The iPhone has not copied yet when it is asked first, or it never does."""
        old, new = (f"Wir treffen uns am Montag um {hour} Uhr beim grossen Baum neben der Kirche." for hour in (12, 14))
        self.wake(old)
        for known, late in (True, True), (True, False), (False, True):
            with self.subTest(known=known, late=late):
                self.forget()
                self.iphone.text = old
                self.exchange._last = exchange._print(exchange.Clip(old if known else ""))  # else it was copied there without this PC
                self.mark(new)

                def hook(path, form, late=late):
                    if form and late:
                        self.iphone.text = new

                self.iphone.hook = hook
                got = self.exchange.from_phone(quiet=True)
                self.assertEqual((" ".join(got["text"].split()), got["read"]), (new, not late))
                self.assertEqual([" ".join(text.split()) for text, _ in self.clipboard], [new])
                self.iphone.hook = lambda path, form: None

    def test_a_mistake_of_the_reading_does_not_keep_the_copy_away(self):
        self.wake()
        self.mark(self.TEXT)
        self.iphone.text = self.TEXT.replace("Velos", "Fahrräder")  # as if it was read like that
        self.assertEqual(self.exchange.from_phone(quiet=True), {"text": self.iphone.text, "files": [], "read": False, "public": False})

    def test_what_is_in_the_clipboard_counts_more_than_what_is_marked(self):
        self.wake()
        self.mark(self.TEXT)
        self.iphone.text = "https://example.com/copied-with-a-button"
        self.assertEqual(self.exchange.from_phone(quiet=True)["text"], self.iphone.text)

    def copy(self, text, marks=True, last=99):
        """What the person does: they mark something and press Cmd+C there."""
        marked = self.mark(text, last) if marks else text
        self.iphone.text = marked
        self.exchange.copies()
        return marked

    def test_it_comes_by_itself_after_the_keys(self):
        text = self.copy(self.TEXT)
        until(lambda: self.told("received"))
        self.assertEqual((self.clipboard, self.told("received")), ([(text, ())], [{"files": [], "text": False, "read": True}]))
        self.wake()
        self.iphone.picture = None
        text = self.copy("Grüsse 🙂", marks=False)
        until(lambda: self.told("received"))
        self.assertEqual((self.clipboard, self.told("received")), ([(text, ())], [{"files": [], "text": True, "read": False}]))
        self.assertEqual((self.iphone.steps, self.state()), ([], ("ready", "", False)))

    def test_what_was_copied_on_the_pc_meanwhile_is_newer(self):
        self.wake()

        def hook(path, form):
            if form:
                self.iphone.hook = lambda path, form: None
                self.clipboard.append(("copied here", ()))

        self.iphone.hook = hook
        with self.assertLogs(exchange.log, "INFO") as logs:
            self.copy(self.TEXT)
            until(lambda: logs.output)
        self.assertEqual((self.clipboard, self.told("received")), ([("copied here", ())], []))

    def test_a_touch_right_after_the_keys_does_not_matter(self):
        self.copy(self.TEXT)
        self.person("touch", x=0, y=0)
        until(lambda: self.told("received"))

    def test_what_does_not_come_leaves_everything_as_it_was(self):
        with self.assertLogs(exchange.log, "INFO") as logs:
            self.copy(f"{self.TEXT} anna@example.com")
            until(lambda: logs.output)
        self.assertEqual((self.clipboard, self.events, self.iphone.steps), ([], [], []))
        self.assertNotIn("anna", str(logs.output))

    def test_only_the_last_wish_counts(self):
        def slow(picture):
            here.wait(10)
            return share_marking(picture)

        here, share_marking = threading.Event(), exchange.marking.marked
        with mock.patch.object(exchange.marking, "marked", slow):
            self.copy(self.TEXT)
            self.iphone.text = "exactly"
            self.assertEqual(self.exchange.from_phone()["text"], "exactly")
            here.set()
            until(lambda: not [t for t in threading.enumerate() if t.name == "copies"])
        self.assertEqual(self.clipboard, [("exactly", ())])

    def test_copied_there_and_pasted_there(self):
        """The newest thing counts, wherever it was copied. A text that could not come here must not be pushed aside by what this PC had before."""
        self.clipboard.append(("old\nfrom the PC", ()))
        self.copy("secret@example.com and 🙂")
        until(lambda: not [t for t in threading.enumerate() if t.name == "copies"])
        self.iphone.steps.clear()
        with self.landing() as landed:
            self.assertEqual(self.exchange.to_phone("old\nfrom the PC", None), {"how": "pasted", "public": False})
        self.assertEqual((landed, self.iphone.steps, self.iphone.text), ([("human", "cmd+v")], [], "secret@example.com and 🙂"))
        self.assertEqual(self.exchange.to_phone("dropped", None)["how"], "typed")  # not from the clipboard
        self.clipboard.append(("new", ()))
        self.assertEqual(self.exchange.to_phone("new", None)["how"], "typed")
        self.copy("next@example.com")
        self.exchange.near(False)
        self.assertEqual(self.exchange.to_phone("new", None)["how"], "typed")  # another iPhone has nothing of it

    def test_what_both_have_is_only_pasted(self):
        text = self.copy(self.TEXT)
        until(lambda: self.told("received"))
        until(lambda: self.exchange._level)
        self.assertEqual(self.exchange.to_phone(text, None)["how"], "pasted")
        self.assertEqual(self.iphone.steps, [])
        self.clipboard.append(("Zeile\nund 🙂", ()))
        self.assertEqual(self.exchange.to_phone("Zeile\r\nund 🙂", None)["how"], "pasted")
        self.assertIn("open Safari", self.iphone.steps)
        self.iphone.steps.clear()
        with self.landing() as landed:
            self.assertEqual(self.exchange.to_phone("Zeile\r\nund 🙂", None)["how"], "pasted")
        self.assertEqual((landed, self.iphone.steps), ([("human", "cmd+v")], []))

    def test_a_program_that_holds_the_clipboard_of_windows_stops_nothing(self):
        self.clipboard.append(("one\ntwo", ()))
        with mock.patch.object(Windows, "text", side_effect=PhoneError("CLIPBOARD_BUSY", "")):
            self.assertEqual(self.exchange.to_phone("one\ntwo", None)["how"], "pasted")
        self.assertEqual(self.iphone.text, "one\ntwo")

    def test_keys_that_copied_nothing(self):
        self.wake()
        self.clipboard.append(("from the PC", ()))
        with self.assertLogs(exchange.log, "INFO") as logs:
            self.exchange.copies()  # nothing is marked, and the iPhone has only what it had
            until(lambda: logs.output)
        self.assertEqual(self.exchange.to_phone("from the PC", None)["how"], "typed")

    def test_cancelled(self):
        self.wake()
        stop = threading.Event()
        stop.set()
        self.fails("STOPPED", self.exchange.from_phone, quiet=True, stop=stop)
        self.assertEqual(self.clipboard, [])

    def test_a_text_for_the_iphone_with_nothing_to_see(self):
        self.wake()
        for text in "Zeile eins\nZeile zwei", "日本語", "lang " * 100, "forty characters and a few more, in fact 51":
            self.assertEqual(self.exchange.to_phone(text, None), {"how": "pasted", "public": False})
            self.assertTrue(self.iphone.pages["Notes"].endswith(text))
            until(self.exchange.bridge.awake)
        self.assertEqual({*self.iphone.steps}, {"key cmd+v"})
        self.iphone.steps.clear()
        self.assertEqual(self.exchange.to_phone("milk", None)["how"], "typed")
        self.assertEqual((self.iphone.steps, self.iphone.text), (['type "milk"'], "forty characters and a few more, in fact 51"))

    def test_the_shortcut_has_ended_in_the_meantime(self):
        def dies(path, form):
            self.iphone.hook = lambda path, form: None
            raise ValueError("ended")

        self.wake()
        self.joins(PUBLIC, "café")
        self.iphone.hook = dies
        self.assertEqual(self.exchange.to_phone("this one can be typed as well as before", None), {"how": "typed", "public": False})
        self.iphone.hook = dies
        self.assertEqual(self.exchange.to_phone("this one can be typed, and it is a little longer", None), {"how": "typed", "public": False})
        self.assertNotIn("open Safari", self.iphone.steps)

    def test_windows_is_not_asked_again_about_the_network(self):
        self.wake()
        self.exchange.bridge.net = Net("Wi-Fi", 71, HERE, category=PUBLIC, id="allowed")
        self.set(network, at=mock.Mock(side_effect=AssertionError))
        self.assertTrue(self.exchange.to_phone("日本語", None)["public"])
        self.exchange.heard("allowed")
        until(self.exchange.bridge.awake)
        self.iphone.text = "neu"
        self.assertTrue(self.exchange.from_phone(quiet=True)["public"])
        self.assertEqual(len(self.told("message")), 1)


class FromTheScreen(Case):
    def setUp(self):
        super().setUp()
        self.picture = Image.new("RGB", (1000, 2000), "white")
        self.picture.paste("red", (100, 200, 300, 400))

    def test_a_part_of_the_picture(self):
        for region in ([50, 100, 150, 200], [150, 200, 50, 100]):  # drawn from either corner
            self.assertEqual(self.exchange.from_screen(self.picture, region), {"width": 200, "height": 200})
            text, files, part = self.clipboard.pop()
            self.assertEqual((text, files, part.size, part.getcolors()), ("", (), (200, 200), [(40000, (255, 0, 0))]))
        self.assertEqual(self.exchange.from_screen(self.picture, [-20, 900, 600, 1100]), {"width": 1000, "height": 200})  # drawn beyond the edge
        self.assertEqual(self.events, [])  # the window knows what it has asked for

    def test_the_text_on_a_part_of_it(self):
        page = draw((40, 300, "The train to Bern leaves"), (40, 330, "at 9:41 from platform 7."), (40, 420, "Below the frame"))
        asked = self.exchange.from_screen(page, [30, 290, 470, 365], True)
        self.assertEqual(" ".join(asked["text"].split()), "The train to Bern leaves at 9:41 from platform 7.")
        self.assertEqual(asked["width"], round(440 * page.width / 500))
        self.assertEqual(self.clipboard, [(asked["text"], ())])
        cut = self.exchange.from_screen(page, [48, 312, 235, 316], True)["text"]
        self.assertEqual(cut, "The train to Bern leaves", "a word that the frame cuts is there as a whole")
        self.clipboard.clear()
        self.assertEqual(self.exchange.from_screen(page, [300, 700, 480, 800], True)["text"], "")
        self.assertEqual(self.clipboard, [], "what was in the clipboard stays there")

    def test_what_is_no_part_of_it(self):
        for region in ([], [1, 2, 3], [50, 50, 52, 300], [50, 300, 400, 301], [510, 10, 600, 90], [0, 1001, 500, 1100]):
            self.fails("BAD_REQUEST", self.exchange.from_screen, self.picture, region)
        self.assertEqual(self.clipboard, [])


class Who(Case):
    """Everything goes through the control port like the work of an AI, but the person has just wanted it."""

    def test_the_person_goes_on_at_once(self):
        self.exchange.to_phone("milk", None)
        self.assertEqual(self.closed, ["MirrorHand"])
        self.person("touch", x=0, y=0)
        self.assertEqual(self.state(), ("ready", "", False))  # nobody has to be let go on

    def types_enter(self):
        for down in [40], []:
            self.person("keys", mods=0, down=down)

    def test_what_they_type_while_a_folder_is_packed_comes_after_it(self):
        """Its Enter would send the message without the file."""
        self.file("notes.txt")

        def packing(*arguments, new=pack.Parcel):
            self.types_enter()
            return new(*arguments)

        self.set(pack, Parcel=packing)
        with self.landing() as landed:
            self.exchange.to_phone(None, [str(self.folder)])
        self.assertEqual(landed[:1] and {who for who, _ in landed[:-2]}, {"MirrorHand"})
        self.left_out("Nothing was pasted on the iPhone, so it would have landed in the wrong place.")

    def test_what_was_copied_last_counts_for_files_too(self):
        files = [self.file("a.txt"), self.file("b.txt")]
        self.clipboard.append(("", tuple(files)))
        self.exchange._level = 1  # since then something was copied on the iPhone
        with self.landing() as landed:
            self.assertEqual(self.exchange.to_phone(None, files), {"how": "pasted", "public": False})
        self.assertEqual((landed, self.iphone.steps), ([("human", "cmd+v")], []))
        self.assertFalse(self.exchange._has("", files[:1]))  # not from the clipboard, for example dropped
        self.clipboard.append(("", tuple(files)))
        self.assertFalse(self.exchange._has("", files))

    def test_what_they_type_meanwhile_comes_after_it(self):
        """Ctrl+V and Enter in a chat."""
        self.iphone.hooks["open Safari"] = self.types_enter
        with self.landing() as landed:
            self.assertEqual(self.exchange.to_phone("one\ntwo", None)["how"], "pasted")
        self.assertEqual(landed[-3:], [("MirrorHand", None), ("human", [40]), ("human", [])])
        self.assertEqual((len([who for who, _ in landed if who == "human"]), self.state()), (2, ("ready", "", False)))

    def test_what_they_type_is_forgotten_if_it_fails(self):
        self.set(share, OPEN_TIME=0.2)
        self.iphone.loads = False
        self.iphone.hooks["open Safari"] = self.types_enter
        with self.landing() as landed:
            self.fails("PAGE_NOT_OPENED", self.exchange.to_phone, "one\ntwo", None)
        self.assertEqual({who for who, _ in landed}, {"MirrorHand"})
        with self.landing() as landed:
            self.types_enter()
        self.assertEqual(landed, [("human", [40]), ("human", [])])

    def left_out(self, why):
        """The person hears that their keys have gone nowhere."""
        self.assertEqual([(m["tag"], m["title"], m["text"]) for m in self.told("message")], [("keys", "What you typed meanwhile was left out", why)])
        self.events.clear()

    def test_what_they_type_lands_nowhere_if_nothing_was_pasted(self):
        """An Enter would send half a message, or press a button on the page that is in front instead of the chat."""
        nothing = "Nothing was pasted on the iPhone, so it would have landed in the wrong place."
        self.iphone.hooks["open Safari"] = self.types_enter
        with self.landing() as landed:
            self.assertEqual(self.exchange.to_phone("", [self.file("a.png", PNG)])["how"], "page")
            self.left_out(nothing)
            self.assertEqual(self.exchange.share([self.file("b.txt")])["how"], "page")
            self.left_out(nothing)
            self.exchange.receive()
            self.left_out(nothing)
            self.set(share, _leave=lambda *_, **__: False)  # the chat does not come back
            self.assertEqual(self.exchange.to_phone("one\ntwo", None)["how"], "copied")
            self.left_out(nothing)
        self.assertEqual({who for who, _ in landed}, {"MirrorHand"})
        with mock.patch.object(exchange, "language", return_value="de"):
            self.exchange.to_phone("three\nfour", None)
        self.assertEqual(self.told("message")[0]["title"], "Was du inzwischen getippt hast, wurde weggelassen")

    def test_what_they_type_lands_nowhere_if_the_file_was_only_saved(self):
        self.install()
        self.iphone.shortcut.run, run = lambda shared: (self.types_enter(), run(shared)), self.iphone.shortcut.run
        with self.landing() as landed:
            self.assertEqual(self.exchange.share([self.file("a.txt")])["how"], "saved")
        self.assertEqual({who for who, _ in landed}, {"MirrorHand"})
        self.left_out("Nothing was pasted on the iPhone, so it would have landed in the wrong place.")

    def test_without_keys_nobody_hears_about_them(self):
        self.exchange.to_phone("", [self.file("a.png", PNG)])
        self.exchange.to_phone("one\ntwo", None)
        self.assertEqual(self.told("message"), [])

    def test_keys_after_something_came_from_the_iphone(self):
        """They follow if nothing has opened there. Otherwise nobody knows which app is in front."""
        self.iphone.text, self.iphone.hooks["open Safari"] = "Grüsse", self.types_enter
        with self.landing() as landed:
            self.exchange.from_phone()
        self.assertEqual({who for who, _ in landed}, {"MirrorHand"})
        self.left_out("Nothing was pasted on the iPhone, so it would have landed in the wrong place.")
        self.set(bridge, AWAKE=60.0, HOLD=5.0, PROMPT=1.0)
        self.addCleanup(self.exchange.bridge.left)
        self.install()
        self.iphone.text = "Grüsse"
        self.exchange.from_phone()
        until(self.exchange.bridge.awake)
        self.events.clear()

        def hook(path, form):
            if form:  # it brings the text. Before that it only asks whether there is something to do
                self.iphone.hook = lambda path, form: None
                self.types_enter()

        self.iphone.hook = hook
        with self.landing() as landed:
            self.exchange.from_phone()
        self.assertEqual((landed, self.told("message")), ([("human", [40]), ("human", [])], []))

    def test_keys_pressed_just_before_do_not_hold_it_up(self):
        self.set(control, YIELD=30.0)
        self.person("touch", x=0, y=0)
        start = time.monotonic()
        self.exchange.to_phone("milk", None)
        self.assertLess(time.monotonic() - start, 20)

    def test_a_touch_ends_it(self):
        self.iphone.hooks["open Safari"] = lambda: self.person("touch", x=0, y=0)
        self.fails("HUMAN_IN_CONTROL", self.exchange.share, [self.file("a.txt")])
        self.assertEqual(self.iphone.steps, ["open Safari"])
        self.assertEqual(self.state(), ("ready", "", False))

    def test_an_ai_at_work_makes_way_and_waits_for_the_person(self):
        ai = Link("Claude")
        self.addCleanup(ai.close)
        ai("activity", step="think")
        self.assertEqual(self.exchange.to_phone("milk", None)["how"], "typed")
        self.assertEqual((self.closed, self.state()), ([PERSON], ("human", "Claude", True)))
        self.assertEqual(self.exchange.to_phone("bread", None)["how"], "typed")  # also while it waits
        self.assertEqual(self.state(), ("human", "Claude", True))

    def test_a_pause_at_the_moment_it_begins_stays(self):
        call, todo = Link.__call__, ["resume"]

        def late(link, cmd, **more):
            if cmd in todo:
                todo.clear()
                self.person("pause")
            return call(link, cmd, **more)

        with mock.patch.object(Link, "__call__", late):
            self.assertEqual(self.exchange.to_phone("milk", None)["how"], "typed")  # they want this one all the same
        self.assertEqual(self.state()[2], True)

    def test_cancelling_leads_back(self):
        self.install()
        stop = threading.Event()
        self.iphone.search_stays = True

        def silent(shared):
            stop.set()

        self.iphone.shortcut.run = silent
        self.fails("STOPPED", self.exchange.share, [self.file("a.txt")], stop)
        self.assertFalse(self.iphone.search)
        self.assertEqual(self.told("share")[-1]["state"], "failed")
        self.iphone.steps.clear()
        self.fails("STOPPED", self.exchange.to_phone, "milk", None, stop)
        self.assertEqual(self.iphone.steps, [])

    def test_mirrorhand_is_not_running(self):
        with mock.patch.dict("os.environ", {"MIRRORHAND_CONTROL": str(free_port())}):
            self.fails("NOT_RUNNING", self.exchange.to_phone, "milk", None)


class PublicNetwork(Case):
    """Others in it can listen in. The person starts every transfer themselves, so nothing is forbidden, but they have to know."""

    def setUp(self):
        super().setUp()
        self.joins(PUBLIC, "café")

    def test_every_answer_says_so(self):
        self.assertIs(self.exchange.to_phone("milk", None)["public"], False)  # goes over Bluetooth
        self.iphone.text = "Grüsse"
        for work in (lambda: self.exchange.share([self.file("a.txt")]), self.exchange.receive, lambda: self.exchange.to_phone("", [self.file("b.txt")]),
                     lambda: self.exchange.to_phone("Łódź", None), self.exchange.from_phone):
            self.assertIs(work()["public"], True)

    def test_what_no_window_has_shown_comes_again(self):
        for _ in range(2):
            self.exchange.receive()
        first, second = self.told("message")
        self.assertEqual((first, network.kept("told")), (second, []))
        self.exchange.heard("another")  # of a network that this is not about
        self.assertEqual(network.kept("told"), [])
        self.joins(PUBLIC, "hotel")
        self.exchange.receive()
        self.exchange.heard(first["id"])  # that window was slow, and the PC is somewhere else by now
        self.assertEqual(network.kept("told"), ["café"])
        self.exchange.receive()
        self.joins(PUBLIC, "café")
        self.exchange.receive()
        self.assertEqual([m["id"] for m in self.told("message")], ["café", "café", "hotel", "hotel"])

    def test_the_person_hears_it_once_for_each_network_and_before_the_first_file(self):
        at, tell = [], self.exchange._tell

        def window(kind, content):
            tell(kind, content)
            if kind == "message":
                self.exchange.heard(content["id"])

        self.set(self.exchange, _tell=window)
        self.iphone.hooks["open Safari"] = lambda: at.append(len(self.told("message")))
        self.exchange.to_phone("milk", None)
        self.assertEqual(self.told("message"), [])
        for _ in range(2):
            self.exchange.share([self.file("a.txt")])
        self.assertEqual(at, [1, 1])
        self.joins(PUBLIC, "hotel")
        with mock.patch.object(exchange, "language", return_value="de"):
            self.exchange.receive()
        self.joins(PUBLIC, "café")
        self.exchange.receive()
        english, german = self.told("message")
        self.assertEqual((english["tag"], english["title"], english["does"]), ("public", "This Wi-Fi counts as public", ""))
        self.assertIn("Others in it could read what you transfer", english["text"])
        self.assertEqual(german["title"], "Dieses WLAN gilt als öffentlich")

    def test_a_network_that_windows_does_not_know(self):
        for at in (lambda _: None), mock.Mock(side_effect=OSError):
            self.set(network, at=at)
            self.assertTrue(self.exchange.receive()["public"])
            self.exchange.heard(self.told("message")[-1]["id"])
        self.assertEqual((len(self.told("message")), network.kept("told")), (2, []))  # it may be another one each time

    def test_an_ai_asks_the_person_once(self):
        def person(answer, questions):
            until(lambda: self.person("status")["ask"])
            questions.append(self.person("status")["ask"])
            self.person("answer", id=questions[0]["id"], yes=answer)

        for answer in True, False:
            hand = Hand(self.iphone, "Claude")
            with self.subTest(answer=answer), contextlib.closing(hand.link):
                ai, questions = Session("Claude", phone=hand, link=hand.link), []
                self.addCleanup(ai.journal.close)
                thread = threading.Thread(target=person, args=(answer, questions))
                thread.start()
                for _ in range(2):  # the second time, the answer counts still
                    with ai.until(None):
                        if answer:
                            ai.phone.paste("smile 🙂")
                        else:
                            self.assertIn("step type", self.fails("REFUSED", ai.phone.paste, "smile 🙂"))
                thread.join()
                self.assertEqual(len(questions), 1)
                self.assertNotIn("smile", questions[0]["text"])  # it may be a password
                self.assertEqual("open Safari" in self.iphone.steps, answer)
                self.iphone.steps.clear()

    def test_an_ai_asks_again_if_nobody_has_answered_and_in_another_network(self):
        hand = Hand(self.iphone, "Claude")
        self.addCleanup(hand.link.close)
        ai, asked = Session("Claude", phone=hand, link=hand.link), []
        self.addCleanup(ai.journal.close)
        answers = iter(["timeout", "yes", "yes"])
        real = ai.link.__class__.__call__

        def link(line, cmd, **fields):
            return {"answer": asked.append(fields["text"]) or next(answers)} if cmd == "ask" else real(line, cmd, **fields)

        with mock.patch.object(ai.link.__class__, "__call__", link), ai.until(None):
            self.fails("NOT_APPROVED", ai.phone.paste, "smile 🙂")
            ai.phone.paste("smile 🙂")
            self.joins(PUBLIC, "hotel")
            ai.phone.paste("smile 🙂")
            self.joins(PRIVATE)
            ai.phone.paste("smile 🙂")
        self.assertEqual(len(asked), 3)


class AnAI(Case):
    """Its step «paste», for what no keyboard has. The MCP server has a process of its own, so it always takes the way over Safari."""

    def setUp(self):
        super().setUp()
        hand = Hand(self.iphone, "Claude")
        self.addCleanup(hand.link.close)
        self.session = Session("Claude", phone=hand, link=hand.link)
        self.addCleanup(self.session.journal.close)

    def paste(self, stop=None):
        with self.session.until(stop):
            self.session.phone.paste("smile 🙂")

    def test_nobody_is_asked_about_safari(self):
        checks = []
        with mock.patch.object(self.session, "_check", lambda *_: checks.append(self.iphone.steps[-1:])):
            self.iphone.hooks["key enter"] = lambda: checks.append(self.session.phone.check)
            self.paste()
            self.assertEqual((checks, self.session.phone.check), ([None], self.session._check))
        self.assertEqual((self.iphone.text, self.iphone.apps[0], len(self.iphone.tabs)), ("smile 🙂", "Notes", 1))

    def test_cancelled_in_the_middle(self):
        stop = threading.Event()
        self.iphone.hooks["key cmd+t"] = stop.set
        self.fails("STOPPED", self.paste, stop)
        self.assertEqual((self.iphone.apps[0], self.session.phone.meanwhile), ("Notes", self.session._going_on))

    def test_the_app_has_not_come_back(self):
        self.iphone.hooks["key cmd+w"] = lambda: self.iphone.pages.update(Notes="another page altogether")
        self.assertIn("cmd+v", self.fails("CLIPBOARD_FAILED", self.paste))
        self.assertEqual(self.iphone.text, "smile 🙂")

    def test_the_way_there_and_back_counts_as_a_part_of_the_step(self):
        phone, start = self.stand.phone(paste=lambda text: run(phone, "wait 1; wait 0")), time.perf_counter()
        outcome = phone.do(parse("paste x")[0])
        self.assertAlmostEqual(outcome.ms, 1000 * (time.perf_counter() - start), delta=500)


class Rest(Case):
    def test_a_model_on_the_iphone(self):
        self.fails("NO_HELPER", self.exchange.ask, "sweet?", 60.0)
        store.save("settings.json", {"helper": {"shortcut": True}})
        self.fails("AI_FAILED", self.exchange.ask, "sweet?", 60.0)
        self.install(ask=True)
        self.assertEqual(self.exchange.ask("sweet?", 60.0), "answer to sweet?")

    def test_the_iphone_comes_and_goes(self):
        self.install()
        for _ in range(3):  # every change of the state tells it again
            self.exchange.near(True)
        self.iphone.start()
        self.iphone.finish()
        self.assertEqual(self.iphone.notes, [f"Connected to {PC}" if self.iphone.language.startswith("en") else f"Mit {PC} verbunden"])
        self.exchange.near(False)
        self.assertFalse(self.exchange.bridge._here)
        devices.forget(self.id)
        self.exchange.near(True)
        self.assertFalse(self.exchange.bridge._here)


if __name__ == "__main__":
    unittest.main()
