# SPDX-License-Identifier: FSL-1.1-MIT
"""The bridge with real connections and real files. The iPhone is played by bridge_double: it does what docs/SHORTCUT.md says, line by line.
Everything stays on this PC; 127.0.0.2 plays another device in the Wi-Fi."""

import contextlib
import hashlib
import http.client
import io
import json
import mimetypes
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from bridge_double import Iphone, Item, Shortcut, note
from known import met
from test_share import locked

from mirrorhand import api, bridge, devices, helper, network, share, store
from mirrorhand.bridge import Bridge
from mirrorhand.link import PERSON
from mirrorhand.model import PhoneError
from mirrorhand.network import PRIVATE, PUBLIC, Net
from mirrorhand.share import Clip

HERE = "127.0.0.1"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
PC = socket.gethostname()


def until(condition, seconds=30.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited in vain"
        time.sleep(0.01)


def free_port():
    with socket.socket() as s:
        s.bind((HERE, 0))
        return s.getsockname()[1]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.inbox = self.folder / "Downloads"
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.folder / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.set(LOOK=0.02, SOON=0.2, BUSY=0.5, COMES=20.0, AWAKE=0)  # a PC with much to do may take its time
        self.set(share, LINGER=0)
        self.got, self.moves = [], []
        self.bridge = Bridge(self.got.append, self.inbox, HERE, free_port(), lambda *progress: self.moves.append(progress))
        self.bridge.start()
        self.addCleanup(self.shut, self.bridge)
        self.id = met("bluetooth", "an iPhone")["id"]
        self.phone = Iphone()

    def set(self, module=bridge, **values):
        for name, value in values.items():
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def impatient(self):
        """Where the PC waits in vain."""
        with mock.patch.multiple(bridge, COMES=0.4, PATIENCE=0.4):
            yield

    def shut(self, some):
        some.close()
        until(lambda: not self.open(some.port))

    def open(self, port, host=HERE):
        with socket.socket() as s:
            s.settimeout(0.5)
            return s.connect_ex((host, port)) == 0

    def install(self, ask=False, tested=True):
        """The shortcut is on the iPhone. tested: and has been started once."""
        text = self.bridge.invite(self.id)
        until(lambda: self.open(self.bridge.port))
        self.phone.shortcut = Shortcut(self.phone, text, ask)
        if tested:
            self.phone.start()
            self.phone.finish()
            self.assertEqual((self.bridge.works(self.id), self.phone.errors), (True, []))
            self.phone.notes.clear(), self.phone.saved.clear()
            self.phone.text = ""

    def file(self, name, content=b"content"):
        path = self.folder / name
        path.write_bytes(content)
        return path

    def settings(self, **values):
        store.save("settings.json", values)

    def cancel(self):
        def meanwhile():
            raise PhoneError("STOPPED", "the call was cancelled")

        self.phone.meanwhile = meanwhile

    def page(self, share):
        """The page in Safari, that is, the way without the shortcut."""
        self.addCleanup(lambda: until(lambda: share._server.socket.fileno() == -1))
        self.addCleanup(share.close)
        return self.phone.page.web


class SetUp(Case):
    def test_nothing_listens_before_there_is_a_key(self):
        time.sleep(0.2)
        self.assertFalse(self.open(self.bridge.port))
        self.bridge.invite(self.id)
        until(lambda: self.open(self.bridge.port))

    def test_the_text_for_the_shortcut_stays_the_same(self):
        text = self.bridge.invite(self.id)
        self.assertRegex(text, rf"^http://127\.0\.0\.1:{self.bridge.port}/{self.id}#[0-9a-f]{{32}}$")
        self.assertEqual(self.bridge.invite(self.id), text)
        self.assertNotEqual(self.bridge.invite(self.id, fresh=True), text)

    def test_it_names_the_pc_and_not_an_address_that_may_change(self):
        text = Bridge(None).invite(self.id)
        self.assertTrue(text.startswith(f"http://{PC.lower()}.local:8767/{self.id}#"), text)

    def test_a_name_that_an_address_cannot_have(self):
        with mock.patch.object(socket, "gethostname", return_value="Büro"):
            self.assertRegex(Bridge(None).invite(self.id), r"^http://[0-9.]+:8767/")

    def test_the_first_start_tests_the_shortcut(self):
        self.install(tested=False)
        self.assertFalse(self.bridge.works(self.id))
        self.phone.start()
        self.phone.finish()
        self.assertTrue(self.bridge.works(self.id))
        self.assertEqual(self.phone.notes, [f"Eingerichtet: Dateien und Zwischenablage gehen zu {PC} und zurück"])
        self.assertEqual([(i.name, str(i)) for i in self.phone.saved], [bridge.TEST])
        self.assertEqual(self.got, [])  # the test is no news for the person

    def test_the_same_in_english(self):
        self.phone.language = "en-GB,en;q=0.9"
        self.install(tested=False)
        self.phone.start()
        self.phone.finish()
        self.assertEqual(self.phone.notes, [f"Set up: files and clipboard go to {PC} and back"])

    def test_a_clipboard_that_does_not_come_back_is_reported(self):
        self.install(tested=False)
        self.phone.shortcut.rows = [row for row in self.phone.shortcut.rows if row[0] not in (20, 21, 22)]  # a branch was forgotten
        self.phone.text = "something else"
        self.phone.start()
        self.phone.finish()
        self.assertEqual(self.phone.notes, [f"Die Zwischenablage kam nicht bei {PC} an. Prüfe den Kurzbefehl"])
        self.assertFalse(self.bridge.works(self.id))

    def test_a_shortcut_that_breaks_during_its_test_is_not_used(self):
        self.install(tested=False)
        self.phone.lets_save = False
        self.phone.start()
        self.phone.finish()
        self.assertEqual((len(self.phone.errors), self.bridge.works(self.id)), (1, False))
        page = self.bridge.send_files([self.file("a.txt")], self.phone, host=HERE)
        self.assertEqual(self.page(page).ask("GET", "file/0")[2], b"content")
        self.assertNotIn('open "MirrorHand"', self.phone.steps)

    def test_a_new_key_needs_a_new_test(self):
        self.install()
        self.bridge.invite(self.id, fresh=True)
        self.assertFalse(self.bridge.works(self.id))
        with self.assertLogs(bridge.log):
            self.phone.start()
            self.phone.finish()
        self.assertEqual(len(self.phone.errors), 1)

    def test_a_forgotten_iphone_stays_outside(self):
        self.install()
        devices.forget(self.id)
        self.phone.start([note("hello")])
        self.phone.finish()
        self.assertEqual((len(self.phone.errors), self.got), (1, []))


class ToThePhone(Case):
    def setUp(self):
        super().setUp()
        self.install()

    def send(self, *files, **more):
        page = self.bridge.send_files(files, self.phone, host=HERE, **more)
        self.phone.finish()
        return page

    def test_a_file(self):
        self.assertIsNone(self.send(self.file("Übung 1 (final) #2.docx", b"PK\x03\x04" * 1000)))
        self.assertEqual([(i.name, i.data) for i in self.phone.saved], [("Übung 1 (final) #2.docx", b"PK\x03\x04" * 1000)])
        self.assertEqual(self.phone.notes, ["Gesichert: Übung 1 (final) #2.docx"])
        self.assertEqual((self.phone.steps, self.phone.errors), (['open "MirrorHand"'], []))  # no Safari

    def test_pictures_go_to_photos_and_everything_together(self):
        names = ["a.png", "b.JPG", "c.mov", "d.pdf", "e.txt", "f", "g.png"]
        self.assertIsNone(self.send(*(self.file(name, name.encode()) for name in names)))
        self.assertEqual([(i.name, str(i)) for i in self.phone.photos], [(n, n) for n in ("a.png", "b.JPG", "c.mov", "g.png")])
        self.assertEqual([(i.name, str(i)) for i in self.phone.saved], [(n, n) for n in ("d.pdf", "e.txt", "f")])
        self.assertEqual(self.phone.notes, ["7 Dateien gesichert"])

    def test_an_empty_file(self):
        self.assertIsNone(self.send(self.file("empty.txt", b"")))
        self.assertEqual([(i.name, i.data) for i in self.phone.saved], [("empty.txt", b"")])

    def test_without_a_note_if_the_person_does_not_want_one(self):
        self.settings(notify={"phone": False})
        self.assertIsNone(self.send(self.file("a.txt")))
        self.assertEqual((len(self.phone.saved), self.phone.notes), (1, []))

    def test_damaged_settings_change_nothing(self):
        for value in ({"notify": "yes"}, {"notify": None}, {"notify": {"phone": "x"}}, {}):
            self.settings(**value)
            self.phone.notes.clear()
            self.assertIsNone(self.send(self.file("a.txt")))
            self.assertEqual(len(self.phone.notes), 1, value)

    def test_without_the_shortcut_the_page_does_it(self):
        self.phone.shortcut = None
        web = self.page(self.send(self.file("a.txt")))
        self.assertEqual(web.ask("GET", "file/0")[2], b"content")
        self.assertEqual(self.bridge._todo, [])

    def test_nothing_to_send(self):
        self.assertIsNone(self.send())
        self.assertEqual(self.phone.steps, [])

    def test_a_silent_shortcut_as_well(self):
        self.phone.shortcut.run = lambda shared: None
        with self.impatient():
            page = self.send(self.file("a.txt"))
        self.assertIsNotNone(self.page(page))

    def test_only_the_rest_goes_through_the_page(self):
        save = self.phone.save

        def full(item):
            if item.name == "2.txt":
                self.phone.lets_save = False
                self.set(PATIENCE=0.2)  # from now on there is nothing to wait for
            save(item)

        self.phone.save = full
        files = self.file("1.txt", b"one"), self.file("2.txt", b"two"), self.file("3.txt", b"three")
        web = self.page(self.send(*files))
        self.assertEqual([i.name for i in self.phone.saved], ["1.txt"])
        self.assertEqual([f["name"] for f in web.json("state")["files"]], ["2.txt", "3.txt"])

    def test_much_goes_through_the_page_at_once(self):
        self.set(LARGE=1000)
        self.assertIsNotNone(self.page(self.send(self.file("a.bin", b"x" * 600), self.file("b.bin", b"x" * 401))))
        self.assertNotIn('open "MirrorHand"', self.phone.steps)
        self.assertIsNone(self.send(self.file("a.bin", b"x" * 600), self.file("b.bin", b"x" * 400)))

    def test_nor_does_it_fit_into_the_clipboard(self):
        self.set(LARGE=1000)
        self.assertIsNone(self.bridge.paste(self.file("film.mov", b"x" * 1001), self.phone))
        self.assertEqual(self.phone.steps, [])

    def test_how_far_a_file_is(self):
        self.set(share, BLOCK=400)
        said = []
        for work in self.send, lambda *files, **more: self.bridge.paste(files[0], self.phone, **more):
            work(self.file("a.bin", b"x" * 1000), self.file("empty.txt", b""), on_progress=lambda *progress: said.append(progress))
            self.assertEqual(said, [(done, 1000, "a.bin") for done in (400, 800, 1000)])
            said.clear()

    def test_so_does_the_page(self):
        self.phone.shortcut = None
        said = []
        self.page(self.send(self.file("a.txt"), on_progress=lambda *progress: said.append(progress))).ask("GET", "file/0")
        until(lambda: said == [(7, 7, "a.txt")])

    def test_what_cannot_be_read_is_an_error_before_anything_happens(self):
        for path in (self.folder / "gone.txt", self.folder):
            with self.assertRaises(PhoneError) as e:
                self.send(path)
            self.assertEqual((e.exception.code, self.phone.steps), ("FILE_NOT_READABLE", []))

    def test_a_file_that_vanishes_on_the_way_is_never_saved_as_an_empty_one(self):
        path = self.file("a.txt")

        def vanish(request, _):
            if request.endswith("a.txt"):
                path.unlink(missing_ok=True)

        self.phone.hook = vanish
        with self.impatient(), self.assertRaises(PhoneError) as e:
            self.send(path)
        self.assertEqual((e.exception.code, self.phone.saved, len(self.phone.errors)), ("FILE_NOT_READABLE", [], 1))

    def test_so_is_one_that_another_program_has_locked(self):
        path = self.file("a.txt")
        lock = locked(path)

        def close(request, _):
            if request.endswith("a.txt"):
                lock.__enter__()

        self.phone.hook = close
        with self.impatient(), self.assertRaises(PhoneError):
            self.send(path)
        lock.__exit__(None, None, None)
        self.assertEqual(self.phone.saved, [])

    def test_cancelling_in_the_middle(self):
        def cancel(request, _):
            if request.endswith("2.txt"):
                self.cancel()
                until(lambda: not self.bridge._todo)

        self.phone.hook = cancel
        with self.assertRaises(PhoneError) as e:
            self.send(*(self.file(f"{n}.txt") for n in range(1, 5)))
        self.phone.finish()
        self.assertEqual(e.exception.code, "STOPPED")
        self.assertEqual([i.name for i in self.phone.saved], ["1.txt", "2.txt"])  # the one on its way arrives, the others do not
        self.assertEqual((self.phone.errors, self.phone.notes), ([], []))  # and the shortcut ends in peace

    def test_a_download_that_takes_long_is_no_silence(self):
        self.set(PATIENCE=2.0)
        real = share.Handler.send

        def slowly(handler, file, path):
            for _ in range(12):
                time.sleep(0.2)
                handler.share.moved()
            return real(handler, file, path)

        with mock.patch.object(bridge._Handler, "send", slowly):
            self.assertIsNone(self.send(self.file("film.bin", b"x" * 100_000)))

    def test_two_wishes_at_once(self):
        files = [self.file(f"{n}.txt", str(n).encode()) for n in range(8)]
        pages, threads = [], [threading.Thread(target=lambda f=f: pages.append(self.bridge.send_files([f], self.phone, host=HERE))) for f in files]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.phone.finish()
        self.assertEqual((pages, self.phone.errors), ([None] * 8, []))
        self.assertEqual(sorted((i.name, str(i)) for i in self.phone.saved), [(f"{n}.txt", str(n)) for n in range(8)])

    def test_a_running_shortcut_is_not_started_again(self):
        """iOS might stop it. It asks for more by itself."""
        second = threading.Thread(target=lambda: self.bridge.send_files([self.file("2.txt")], self.phone, host=HERE))

        def meanwhile(path, _):
            if path.endswith("/3/text"):  # the note, when the first wish is done
                second.start()
                until(lambda: self.bridge._todo)

        self.phone.hook = meanwhile
        self.set(BUSY=20.0)
        self.assertIsNone(self.send(self.file("1.txt")))
        second.join(30)
        self.phone.finish()
        self.assertEqual([i.name for i in self.phone.saved], ["1.txt", "2.txt"])
        self.assertEqual(self.phone.steps, ['open "MirrorHand"'])

    def test_started_twice_every_file_arrives_once(self):
        start = self.phone.start
        self.phone.start = lambda: (start(), start())
        self.assertIsNone(self.send(*(self.file(f"{n}.txt", str(n).encode()) for n in range(6))))
        self.assertEqual(sorted(i.name for i in self.phone.saved), [f"{n}.txt" for n in range(6)])
        self.assertEqual((self.phone.notes, self.got), (["6 Dateien gesichert"], []))

    def test_a_short_text_is_typed(self):
        self.assertEqual(self.bridge.text_to_phone("milk", self.phone, host=HERE), "typed")
        self.assertEqual(self.phone.steps, ['type "milk"'])

    def test_a_long_text_is_pasted(self):
        text = "Grüsse 🙂 aus Zürich,\r\n" * 100
        self.assertEqual(self.bridge.text_to_phone(text, self.phone, host=HERE), "pasted")
        self.assertTrue(self.phone.pages["Notes"].endswith(text.replace("\r\n", "\n")))
        self.assertEqual(self.phone.steps, ['open "MirrorHand"', "key cmd+v"])

    def test_the_search_that_stays_open_is_closed_before_the_text_is_pasted(self):
        self.phone.search_stays = True
        self.assertEqual(self.bridge.text_to_phone("ü" * 50, self.phone, host=HERE), "pasted")
        self.assertTrue(self.phone.pages["Notes"].endswith("ü" * 50))
        self.assertFalse(self.phone.search)

    def test_a_text_is_never_pasted_into_another_app(self):
        self.phone.hook = lambda *_: self.phone.to_front("Mail")
        self.assertEqual(self.bridge.text_to_phone("ü" * 50, self.phone, host=HERE), "copied")
        self.assertEqual((self.phone.text, self.phone.search), ("ü" * 50, False))
        self.assertNotIn("key cmd+v", self.phone.steps)

    def test_a_text_without_the_shortcut(self):
        self.phone.shortcut = None
        self.assertEqual(self.bridge.text_to_phone("ü" * 50, self.phone, host=HERE), "pasted")
        self.assertTrue(self.phone.pages["Notes"].endswith("ü" * 50))

    def test_a_cancelled_text_does_not_go_through_safari_either(self):
        self.phone.shortcut.run = lambda shared: None
        threading.Timer(0.2, self.cancel).start()
        with self.assertRaises(PhoneError) as e:
            self.bridge.text_to_phone("ü" * 50, self.phone, host=HERE)
        self.assertEqual((e.exception.code, "open Safari" in self.phone.steps), ("STOPPED", False))

    def test_a_picture_is_pasted(self):
        self.assertEqual(self.bridge.paste(self.file("Bild.png", PNG), self.phone), "pasted")
        self.assertEqual(self.phone.files, [("Bild.png", PNG)])
        self.assertTrue(self.phone.pages["Notes"].endswith(" [Bild.png]"))
        self.phone.hook = lambda *_: self.phone.to_front("Mail")
        self.assertEqual(self.bridge.paste(self.file("Bild.png", PNG), self.phone), "copied")
        self.phone.shortcut = None
        self.assertIsNone(self.bridge.paste(self.file("Bild.png", PNG), self.phone))

    def test_pictures_at_once_do_not_get_mixed_up(self):
        press = self.phone.do_key
        self.phone.do_key = lambda step: time.sleep(0.2) or press(step)  # time enough for the next one to copy
        paths = [self.file(f"{n}.png", bytes([n])) for n in range(4)]
        threads = [threading.Thread(target=self.bridge.paste, args=(path, self.phone)) for path in paths]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(sorted(re.findall(r"\[(.+?)\]", self.phone.pages["Notes"])), [path.name for path in paths])

    def test_a_picture_that_is_gone_when_the_app_comes_back(self):
        """Losing the picture of the screen at the end does not undo what was exchanged."""
        def dark():
            raise PhoneError("NO_PICTURE", "no iPhone is mirrored")

        self.phone.hook = lambda *_: setattr(self.phone, "screen", dark)
        self.assertIs(self.bridge.copy("ü", self.phone), False)
        self.assertEqual(self.phone.text, "ü")


class FromThePhone(Case):
    def setUp(self):
        super().setUp()
        self.install()

    def push(self, *items):
        self.phone.start(items)
        self.phone.finish()

    def test_copied_text(self):
        self.phone.text = "Grüsse\n🙂"
        self.assertEqual(self.bridge.from_phone(self.phone), Clip("Grüsse\n🙂"))
        self.assertEqual((self.phone.steps, self.got), (['open "MirrorHand"'], []))
        self.assertFalse(self.inbox.exists() and any(self.inbox.iterdir()))

    def test_copied_pictures(self):
        self.phone.files = [("Bild.png", PNG), ("Bild.png", PNG[::-1])]
        clip = self.bridge.from_phone(self.phone)
        self.assertEqual([(p.name, p.read_bytes()) for p in clip.files], [("Bild.png", PNG), ("Bild (2).png", PNG[::-1])])

    def test_nothing_copied(self):
        with self.assertRaises(PhoneError) as e:
            self.bridge.from_phone(self.phone)
        self.assertEqual((e.exception.code, self.phone.steps), ("CLIPBOARD_FAILED", ['open "MirrorHand"']))

    def test_a_clipboard_that_ios_does_not_lend_comes_through_safari(self):
        self.phone.text, self.phone.lends_clipboard = "still there", False
        with self.impatient():
            self.assertEqual(self.bridge.from_phone(self.phone, host=HERE), Clip("still there"))
        self.assertIn("open Safari", self.phone.steps)

    def test_shared_files_land_in_downloads(self):
        self.push(Item("Übung.docx", "application/octet-stream", b"docx"), Item("IMG_1.HEIC", "image/heic", PNG), Item("IMG_1.HEIC", "image/heic", b"2"))
        until(lambda: self.got)
        (clip,) = self.got
        self.assertEqual([(p.name, p.read_bytes()) for p in clip.files], [("Übung.docx", b"docx"), ("IMG_1.HEIC", PNG), ("IMG_1 (2).HEIC", b"2")])
        self.assertEqual({p.parent for p in clip.files}, {self.inbox})
        self.assertEqual((clip.text, self.phone.errors), ("", []))
        self.assertEqual(len(list(self.inbox.iterdir())), 3)  # nothing left over

    def test_a_marked_text_and_a_text_file(self):
        self.push(note("a sentence"), note("another one"))
        until(lambda: self.got)
        self.assertEqual(self.got.pop(), Clip("a sentence\nanother one"))
        self.push(Item("Notiz.txt", "text/plain", "für später".encode()))
        until(lambda: self.got)
        self.assertEqual(self.got, [Clip("für später", (self.inbox / "Notiz.txt",))])

    def test_a_text_in_another_encoding_is_a_file(self):
        self.push(Item("Text.txt", "text/plain", "für".encode("cp1252")))
        until(lambda: self.got)
        self.assertEqual(self.got[0], Clip("", (self.inbox / "Text.txt",)))

    def test_a_missing_name_or_ending(self):
        self.push(Item("", "image/jpeg", b"1"), Item("Ferien", "image/png", b"2"), Item("Etwas", "application/x-unknown", b"3"))
        until(lambda: self.got)
        self.assertEqual([p.name for p in self.got.pop().files], ["file.jpg", "Ferien.png", "Etwas"])
        mimetypes.add_type("application/x-ms-shortcut", ".lnk")  # Windows adds many more of them on some PCs
        self.push(Item("Etwas", "application/x-ms-shortcut", b"4"))
        until(lambda: self.got)
        self.assertEqual([p.name for p in self.got[0].files], ["Etwas.lnk_"])

    def test_dangerous_names_become_harmless_and_nothing_is_overwritten(self):
        self.inbox.mkdir(exist_ok=True)
        (self.inbox / "run.bat").write_bytes(b"mine")
        self.push(Item("..\\..\\Startup\\run.bat", "application/octet-stream", b"evil"), Item("../../../evil.lnk", "application/octet-stream", b"evil"))
        until(lambda: self.got)
        self.assertEqual([p.name for p in self.got[0].files], ["run (2).bat", "evil.lnk_"])
        self.assertEqual((self.inbox / "run.bat").read_bytes(), b"mine")
        for path in self.got[0].files:
            self.assertIn("ZoneId=3", Path(f"{path}:Zone.Identifier").read_text())

    def test_a_large_file_arrives_whole(self):
        content = random.Random(3).randbytes(30_000_000)
        self.push(Item("film.mov", "video/quicktime", content))
        until(lambda: self.got)
        self.assertTrue(self.got[0].files[0].read_bytes() == content)

    def test_how_far_a_file_is(self):
        self.push(Item("..\\film", "video/quicktime", b"x" * 600_000), note("a text is there at once"))
        done, total, names = zip(*self.moves, strict=True)
        self.assertGreater(len(done), 1)
        self.assertEqual((list(done), done[-1], set(names)), (sorted(done), total[0], {"film.mov"}))

    def test_a_break_in_the_middle_keeps_what_was_complete(self):
        self.set(PATIENCE=0.3)
        fetch, sent = self.phone.shortcut.fetch, []

        def breaks(url, form=None):
            sent.append(form)
            if len([f for f in sent if f]) == 2:
                self.half(url, form)
                raise OSError("the iPhone has left the Wi-Fi")
            return fetch(url, form)

        self.phone.shortcut.fetch = breaks
        self.push(Item("1.bin", "application/octet-stream", b"1" * 1000), Item("2.bin", "application/octet-stream", b"2" * 1000))
        until(lambda: self.got)
        self.assertEqual([p.name for p in self.got[0].files], ["1.bin"])
        until(lambda: [p.name for p in self.inbox.iterdir()] == ["1.bin"])
        self.assertEqual((self.moves[-1][0], self.moves[-1][2]), (None, "2.bin"))

    def half(self, url, form):
        path = url.partition(f":{self.bridge.port}")[2]
        with socket.create_connection((HERE, self.bridge.port), 30) as c:
            c.sendall(f"POST {path} HTTP/1.1\r\nHost: {HERE}:{self.bridge.port}\r\n"
                      "Content-Type: multipart/form-data; boundary=x\r\nContent-Length: 2000\r\n\r\n"
                      f'--x\r\nContent-Disposition: form-data; name="file"; filename="{form.name}"\r\nContent-Type: {form.kind}\r\n\r\n'.encode()
                      + form.data[:500])
            time.sleep(0.1)

    def test_no_room_or_no_folder_is_an_error_on_the_iphone(self):
        with mock.patch.object(bridge, "SPARE", 2**60), self.assertLogs(bridge.log):
            self.push(Item("a.bin", "application/octet-stream", b"1"))
        self.inbox.rmdir()
        self.inbox.write_bytes(b"a file where the folder should be")
        with self.assertLogs(bridge.log):
            self.push(Item("a.bin", "application/octet-stream", b"1"))
        self.assertEqual((len(self.phone.errors), self.got), (2, []))

    def test_started_by_hand_it_sends_the_clipboard(self):
        self.phone.text = "copied a moment ago"
        self.push()
        until(lambda: self.got)
        self.assertEqual(self.got, [Clip("copied a moment ago")])

    def test_started_by_hand_soon_after_the_pc_has_started_it(self):
        self.assertTrue(self.bridge.copy("from the PC", self.phone))
        self.phone.finish()
        time.sleep(0.3)
        self.phone.text = "copied a moment ago"
        self.push()
        until(lambda: self.got)
        self.assertEqual(self.got, [Clip("copied a moment ago")])

    def test_what_is_shared_while_the_pc_wants_something(self):
        """Both get theirs, whoever is first."""
        self.phone.text = "copied"
        self.phone.do_open = lambda step: self.phone.start([Item("a.bin", "application/octet-stream", b"1")])
        self.assertEqual(self.bridge.from_phone(self.phone), Clip("copied"))
        self.phone.finish()
        until(lambda: self.got)
        self.assertEqual([p.name for p in self.got[0].files], ["a.bin"])


class Near(Case):
    def test_only_real_arrivals_are_news(self):
        b = self.bridge
        self.assertTrue(b.came(self.id))
        self.assertFalse(b.came(self.id))
        b.left()
        b.left()
        self.assertFalse(b.came(self.id))  # a short interruption
        b.left()
        self.set(QUIET=0.05)
        time.sleep(0.1)
        self.assertTrue(b.came(self.id))

    def test_the_automation_shows_that_it_is_connected(self):
        self.install()
        self.bridge.came(self.id)
        self.phone.text = "private"
        self.phone.start()
        self.phone.finish()
        self.assertEqual((self.phone.notes, self.got), ([f"Mit {PC} verbunden"], []))  # and it does not send the clipboard
        self.phone.start()
        self.phone.finish()
        self.assertEqual(len(self.phone.notes), 1)

    def test_an_automation_that_is_quicker_than_bluetooth(self):
        self.install()
        self.set(SOON=20.0)
        self.phone.text = "private"
        self.phone.start()
        time.sleep(0.3)
        self.bridge.came(self.id)
        self.phone.finish()
        self.assertEqual((self.phone.notes, self.got), ([f"Mit {PC} verbunden"], []))

    def test_after_a_short_interruption_it_says_nothing(self):
        self.install()
        self.bridge.came(self.id)
        self.bridge.left()
        self.bridge._todo.clear()
        self.bridge.came(self.id)
        self.phone.start()
        self.phone.finish()
        self.assertEqual((self.phone.notes, self.phone.errors), ([], []))

    def test_nor_if_the_person_does_not_want_it(self):
        self.install()
        self.settings(notify={"phone": False, "pc": True})
        self.assertTrue(self.bridge.came(self.id))  # the PC may still say it on its side
        self.phone.start()
        self.phone.finish()
        self.assertEqual((self.phone.notes, self.phone.errors), ([], []))

    def test_an_old_arrival_is_no_news(self):
        self.install()
        self.set(EXPECTED=0.1)
        self.bridge.came(self.id)
        time.sleep(0.2)
        self.phone.start()
        self.phone.finish()
        self.assertEqual(self.phone.notes, [])

    def test_the_news_belong_to_one_iphone(self):
        self.install()
        self.bridge.came("0badc0de")
        self.phone.start()
        self.phone.finish()
        self.assertEqual(self.phone.notes, [])


class Model(Case):
    def test_a_question(self):
        self.install(ask=True)
        self.assertEqual(self.bridge.ask("Is «soup» a dessert?", self.phone), "answer to Is «soup» a dessert?")
        self.assertEqual(self.got, [])

    def test_no_answer_in_time(self):
        self.install(ask=True)
        done = threading.Event()
        self.addCleanup(done.set)
        self.phone.model = lambda question: done.wait(20) and ""
        self.set(COMES=0.3)
        self.assertIsNone(self.bridge.ask("?", self.phone, seconds=0.3))
        done.set()
        self.phone.finish()

    def test_thinking_may_take_longer_than_anything_else(self):
        self.install(ask=True)
        self.set(PATIENCE=1.0)
        self.phone.model = lambda question: time.sleep(3) or "late"
        self.assertEqual(self.bridge.ask("?", self.phone, seconds=30), "late")

    def test_another_program_asks(self):
        """All the way: python -m mirrorhand.helper, the API of the MirrorHand that is running, the shortcut, the model and back."""
        self.install(ask=True)
        self.settings(helper={"shortcut": True})
        asks = self.bridge.ask

        class Services(api.Services):
            def helper(self, prompt, seconds=60.0, *, stop):
                return helper.ask(prompt, seconds, lambda text, seconds: asks(text, phone, seconds))

        phone, server = self.phone, api.serve(Services(), 0)
        self.addCleanup(server.close)
        done = subprocess.run([sys.executable, "-m", "mirrorhand.helper", "süss?"], cwd=ROOT, capture_output=True, timeout=180, check=False)
        self.assertEqual((done.stdout.decode(), done.returncode), ("answer to süss?\r\n", 0), done.stderr)


class Awake(Case):
    """The shortcut stays on the iPhone and waits: from the second time on, nothing shows there."""

    def setUp(self):
        super().setUp()
        self.set(AWAKE=60.0, HOLD=5.0, PROMPT=1.0)
        self.install()
        self.addCleanup(self.bridge.left)
        self.phone.text = "one"

    def wake(self):
        self.bridge.from_phone(self.phone)
        until(lambda: any(run.held for run in self.bridge._runs.values()))  # awake() counts it from the answer before
        self.phone.steps.clear()

    def test_only_the_first_time_shows_something(self):
        self.assertFalse(self.bridge.awake())
        self.assertEqual(self.bridge.from_phone(self.phone).text, "one")
        self.assertEqual(self.phone.steps, ['open "MirrorHand"'])
        until(self.bridge.awake)
        before = self.phone.screen
        self.phone.screen = mock.Mock(side_effect=before)
        for text in ("two", "drei 🙂\nZeilen"):
            self.phone.text = text
            self.assertEqual(self.bridge.from_phone(self.phone).text, text)
            until(self.bridge.awake)
        self.phone.text = ""
        self.assertEqual(self.bridge.paste_quietly("vier 🙂" * 200, self.phone), "pasted")
        self.assertTrue(self.phone.pages["Notes"].endswith("vier 🙂" * 200))
        until(self.bridge.awake)
        self.assertIsNone(self.bridge.send_files([self.file("a.png", PNG)], self.phone))
        self.assertEqual(([i.name for i in self.phone.photos], len(self.phone.runs)), (["a.png"], 2))  # the test and this one
        self.assertEqual((self.phone.steps, self.phone.screen.call_count), (['open "MirrorHand"', "key cmd+v"], 0))

    def test_it_is_quick(self):
        self.wake()
        took = []
        for i in range(5):
            self.phone.text, start = str(i), time.monotonic()
            self.assertEqual(self.bridge.from_phone(self.phone).text, str(i))
            took.append(time.monotonic() - start)
            until(self.bridge.awake)
        self.assertLess(min(took), 1.0)

    def test_quietly_nothing_is_started(self):
        self.assertIsNone(self.bridge.from_phone(self.phone, quiet=True))
        self.assertIsNone(self.bridge.paste_quietly("x", self.phone))
        self.assertEqual((self.phone.steps, self.bridge._todo), ([], []))
        self.wake()
        self.assertEqual(self.bridge.from_phone(self.phone, quiet=True).text, "one")
        self.assertEqual(self.phone.steps, [])

    def test_it_asks_again_and_again_and_does_nothing_meanwhile(self):
        self.set(HOLD=0.05)
        self.wake()
        asked = len(self.phone.running[0].requests)
        until(lambda: len(self.phone.running[0].requests) > asked + 6)
        self.assertEqual((self.phone.text, self.phone.notes, self.phone.saved, self.got, self.phone.errors), ("one", [], [], [], []))

    def test_it_ends_by_itself(self):
        self.set(AWAKE=0.3)
        self.bridge.from_phone(self.phone)
        self.phone.finish(10)
        self.assertEqual((self.bridge.awake(), self.phone.errors), (False, []))

    def test_it_ends_when_the_iphone_or_the_program_goes(self):
        for end in self.bridge.left, self.bridge.close:
            self.wake()
            end()
            self.phone.finish(10)
            self.assertEqual((self.bridge.awake(), self.phone.errors), (False, []))

    def test_the_person_can_turn_it_off(self):
        for chosen in {"awake": False}, {"awake": True}, "nonsense":
            self.settings(clipboard=chosen)
            self.bridge.from_phone(self.phone)
            if chosen == {"awake": False}:
                self.phone.finish(10)
            until(lambda chosen=chosen: self.bridge.awake() == (chosen != {"awake": False}))
            self.bridge.left()
            self.phone.finish(10)

    def test_turned_off_while_it_waits(self):
        self.set(HOLD=0.05)
        self.wake()
        self.settings(clipboard={"awake": False})
        self.phone.finish(10)
        self.assertEqual(self.phone.errors, [])

    def test_after_the_lock_it_is_started_again(self):
        """iOS has closed the connection, so the PC knows."""
        self.wake()
        self.phone.lock()
        until(lambda: not self.bridge.awake())
        self.assertIsNone(self.bridge.from_phone(self.phone, quiet=True))
        self.assertEqual(self.bridge.from_phone(self.phone).text, "one")
        self.assertEqual(self.phone.steps, ['open "MirrorHand"'])

    def test_one_that_has_ended_without_a_word_is_noticed_soon(self):
        def dies(path, form):
            self.phone.hook = lambda path, form: None
            raise ValueError("ended")

        self.wake()
        self.phone.hook = dies  # before it comes for what it was told
        start = time.monotonic()
        self.assertIsNone(self.bridge.from_phone(self.phone, quiet=True))
        self.assertLess(time.monotonic() - start, 5)
        self.wake()
        self.phone.hook = dies
        self.assertIsNone(self.bridge.send_files([self.file("a.txt"), self.file("b.txt")], self.phone))
        self.assertEqual(([i.name for i in self.phone.saved], self.phone.steps), (["a.txt", "b.txt"], ['open "MirrorHand"']))  # each of them once
        self.assertEqual(self.bridge._failed, {})

    def test_a_question_over_another_connection_takes_over(self):
        """The first one is lost with the Wi-Fi, but its end has not come through."""
        self.wake()
        until(lambda: any(run.held for run in self.bridge._runs.values()))
        run = next(run for run in self.bridge._runs.values() if run.held)
        self.phone.hook = mock.Mock(side_effect=ValueError("ended"))
        answers = []
        second = threading.Thread(target=lambda: answers.append(self.bridge.next(run)))
        second.start()
        until(lambda: not self.phone.running)
        self.assertTrue(run.held)
        with self.bridge._change:
            self.bridge._todo.append(bridge._Job("text", "x", device=self.id))
            self.bridge._change.notify_all()
        second.join(10)
        self.assertEqual(answers[0]["do"], "text")

    def test_started_by_hand_or_from_a_share_sheet_it_does_not_stay(self):
        """There the person sees it until it ends."""
        self.phone.start()
        self.phone.finish(10)
        self.phone.start([note("shared")])
        self.phone.finish(10)
        until(lambda: len(self.got) == 2)
        self.assertEqual(({clip.text for clip in self.got}, self.phone.errors), ({"one", "shared"}, []))

    def test_started_by_the_iphone_when_it_connects_it_stays(self):
        self.bridge.came(self.id)
        self.phone.start()
        until(self.bridge.awake)
        self.assertEqual(self.bridge.from_phone(self.phone).text, "one")
        self.assertEqual(self.phone.steps, [])  # not even the first time

    def test_a_person_who_starts_it_as_well(self):
        self.wake()
        time.sleep(bridge.SOON)
        self.phone.start()
        until(lambda: self.got == [Clip("one")])
        self.assertTrue(self.bridge.awake())


class Learning(Case):
    def test_what_fails_twice_is_left_alone(self):
        self.install()
        self.phone.lets_save = False
        with self.impatient():
            for steps in (1, 2, 2):
                page = self.bridge.send_files([self.file("a.txt")], self.phone, host=HERE)
                self.phone.to_front("Notes")
                page.close()
                self.assertEqual(self.phone.steps.count('open "MirrorHand"'), steps)
        self.assertEqual(self.bridge.text_to_phone("ü" * 50, self.phone, host=HERE), "pasted")  # the clipboard still works
        self.assertEqual(self.phone.steps.count('open "MirrorHand"'), 3)
        self.set(REST=0)
        self.phone.lets_save = True
        self.assertIsNone(self.bridge.send_files([self.file("a.txt")], self.phone, host=HERE))

    def test_a_start_by_hand_makes_up_for_it(self):
        self.install()
        shortcut, self.phone.shortcut = self.phone.shortcut, None
        for _ in range(2):
            self.assertIsNone(self.bridge.copy("ü", self.phone))
        self.phone.shortcut = shortcut
        self.assertIsNone(self.bridge.copy("ü", self.phone))
        time.sleep(0.3)
        self.phone.start()
        self.phone.finish()
        self.assertTrue(self.bridge.copy("ü", self.phone))

    def test_one_failure_in_between_does_not_count(self):
        self.install()
        shortcut = self.phone.shortcut
        for _ in range(3):
            self.phone.shortcut = None
            self.assertIsNone(self.bridge.copy("ü", self.phone))
            self.phone.shortcut = shortcut
            self.assertTrue(self.bridge.copy("ü", self.phone))

    def test_a_busy_iphone_is_no_failure_of_the_shortcut(self):
        self.install()

        def busy(step):
            raise PhoneError("PAUSED", "the person uses the iPhone")

        with mock.patch.object(self.phone, "do_open", busy):
            for _ in range(3):
                self.assertIsNone(self.bridge.copy("ü", self.phone))
        self.assertTrue(self.bridge.copy("ü", self.phone))


class Strangers(Case):
    """Everything that somebody else in the Wi-Fi could try."""

    def setUp(self):
        super().setUp()
        self.install()
        self.root = f"http://{HERE}:{self.bridge.port}/{self.id}"

    def ask(self, path, method="GET", body=None, address=HERE, **headers):
        """-> what comes back, None if the PC says nothing at all"""
        c = http.client.HTTPConnection(HERE, self.bridge.port, timeout=30, source_address=(address, 0))
        try:
            c.request(method, path.removeprefix(f"http://{HERE}:{self.bridge.port}"), body, {name.replace("_", "-"): v for name, v in headers.items()})
            return c.getresponse().read()
        except (http.client.RemoteDisconnected, ConnectionError):
            return None
        finally:
            c.close()

    def door(self, key=None, address=HERE):
        """The address for a run, made with this key."""
        text = f"{self.root}#{key}" if key else self.phone.shortcut.text
        hello = self.ask(self.root, address=address).decode()
        return hello + hashlib.sha256((text + hello).encode()).hexdigest()

    def test_the_right_key_opens(self):
        self.assertEqual(json.loads(self.ask(self.door()))["do"], "send")

    def test_the_key_never_goes_over_the_network(self):
        key = self.phone.shortcut.text.partition("#")[2]
        self.phone.shortcut.requests.clear()
        self.phone.start([note("x")])
        self.phone.finish()
        self.assertGreater(len(self.phone.shortcut.requests), 3)
        self.assertNotIn(key, "".join(self.phone.shortcut.requests))

    def test_a_wrong_key_does_not(self):
        with self.assertLogs(bridge.log) as logs:
            self.assertIsNone(self.ask(self.door("0" * 32)))
        self.assertNotIn(self.phone.shortcut.text.partition("#")[2], str(logs.output))

    def test_an_iphone_nobody_knows(self):
        door = f"/{self.id}/{'0' * 24}/{'0' * 64}"
        for path in ("/0badc0de", "/", "/favicon.ico", f"/{self.id}/", door, f"{door}/1/a", "/" + "a" * 60_000):
            self.assertIsNone(self.ask(path), path[:80])

    def test_an_answer_counts_once_and_not_for_ever(self):
        hello = self.ask(self.root).decode()
        with self.assertLogs(bridge.log):
            self.assertIsNone(self.ask(hello + "0" * 64))
        self.assertIsNone(self.ask(hello + hashlib.sha256((self.phone.shortcut.text + hello).encode()).hexdigest()))
        with mock.patch.object(bridge, "FRESH", -1):
            self.assertIsNone(self.ask(self.door()))

    def test_a_new_key_or_a_removed_iphone_ends_what_is_running(self):
        for end in (lambda: self.bridge.invite(self.id, fresh=True), lambda: devices.forget(self.id)):
            door = self.door()
            self.assertIsNotNone(self.ask(door))
            end()
            with self.assertLogs(bridge.log):
                self.assertIsNone(self.ask(door))
                self.assertIsNone(self.ask(door + "/1/text"))
            self.phone.shortcut.text = self.bridge.invite(self.id)

    def test_whoever_listens_in_cannot_use_the_address(self):
        door = self.door()
        self.assertIsNotNone(self.ask(door))
        self.assertIsNone(self.ask(door, address="127.0.0.2"))
        self.assertIsNone(self.ask(door + "/1/text", address="127.0.0.2"))
        self.assertIsNotNone(self.ask(door + "/1/text"))
        hello = self.ask(self.root).decode()
        proof = hashlib.sha256((self.phone.shortcut.text + hello).encode()).hexdigest()
        self.assertIsNone(self.ask(hello + proof, address="127.0.0.2"))
        self.assertIsNotNone(self.ask(hello + proof))

    def test_an_address_ends_soon_after_the_run(self):
        door = self.door()
        self.ask(door)
        self.set(LIFE=0, PATIENCE=0)
        until(lambda: not self.bridge._runs)
        self.assertIsNone(self.ask(door))

    def test_only_what_was_offered_can_be_fetched(self):
        self.file("private.txt", b"private")
        door = self.door()
        self.ask(door)
        for path in ("/0/text", "/2/text", "/999999/private.txt", "/1/../private.txt", "/1", "/1/a/b", "/1/a?b"):
            self.assertIsNone(self.ask(door + path), path)
        self.assertEqual(self.ask(door + "/1/any%20name"), b"ok")  # only the number counts

    def test_things_are_taken_only_when_they_were_asked_for(self):
        door, form = self.door(), {"Content_Type": "multipart/form-data; boundary=x"}
        body = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\nabc\r\n--x--\r\n'
        with self.assertLogs(bridge.log):
            self.assertIsNone(self.ask(door, "POST", body, **form))
        door = self.door()
        self.ask(door)
        self.assertEqual(self.ask(door, "POST", body, **form), b"ok")
        self.assertEqual(self.ask(door, "PUT", body, **form)[:5], b'{"do"')  # nothing but a question
        self.assertEqual((self.inbox / "a.bin").read_bytes(), b"abc")
        self.assertEqual(len(list(self.inbox.iterdir())), 1)

    def test_broken_forms_leave_nothing_behind(self):
        door, kind = self.door(), "multipart/form-data; boundary=x"
        self.ask(door)
        head = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\n'
        with self.assertLogs(bridge.log):
            for body, headers in (
                (b"raw", {}), (b"raw", {"Content_Type": "image/png"}), (b"raw", {"Content_Type": "multipart/form-data"}),
                (head + b"abc\r\n--x--", {"Content_Type": kind, "Content_Length": "abc"}), (head, {"Content_Type": kind, "Content_Length": "-5"}),
                (head, {"Content_Type": kind, "Content_Length": "9" * 12}), (head, {"Content_Type": kind, "Content_Length": "9" * 13}),
                (head + b"abc", {"Content_Type": kind}), (head + b"abc\r\n--y--\r\n", {"Content_Type": kind}),
                (b"--x\r\n" + b"a: b\r\n" * 5000, {"Content_Type": kind}), (b"--x\r\nno end", {"Content_Type": kind}), (b"", {"Content_Type": kind}),
            ):
                with self.subTest(body[-20:], **headers):
                    self.assertIsNone(self.ask(door, "POST", body, **headers))
        self.assertFalse(self.inbox.exists() and any(self.inbox.iterdir()))
        self.assertEqual(json.loads(self.ask(door))["do"], "send")  # the run goes on

    def test_the_end_of_a_form_with_and_without_a_last_line(self):
        for n, end in enumerate((b"\r\n--x--\r\n", b"\r\n--x--")):
            door = self.door()
            self.ask(door)
            body = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\n\r\n--x--\r\n' + end
            self.assertEqual(self.ask(door, "POST", body, Content_Type='multipart/form-data; boundary="x"'), b"ok")
            path = self.inbox / ("a (2).bin" if n else "a.bin")
            self.assertEqual(path.read_bytes(), b"\r\n--x--\r\n")

    def test_another_name_for_this_pc(self):
        for host in ("evil.example", "a b:80", "x" * 300 + ":80", "", "[::1]:80"):
            self.assertIsNone(self.ask(self.root, Host=host), host)

    def test_greetings_do_not_pile_up(self):
        for _ in range(80):
            self.ask(self.root)
        self.assertEqual(len(self.bridge._greetings), 64)
        self.assertEqual(json.loads(self.ask(self.door()))["do"], "send")

    def test_connections_that_the_iphone_leaves_open(self):
        """Shortcuts may use a new one for each request. They must not use up the places for one device."""
        lines = []
        for _ in range(40):
            lines.append(socket.create_connection((HERE, self.bridge.port), 30))
            self.addCleanup(lines[-1].close)
            lines[-1].sendall(f"GET /{self.id} HTTP/1.1\r\nHost: {HERE}:{self.bridge.port}\r\n\r\n".encode())
            self.assertIn(b" 200 ", lines[-1].recv(1000))

    def test_others_who_say_nothing_do_not_keep_the_iphone_out(self):
        """As many as there are places, and each sends one byte now and then."""
        for n in range(share.CONNECTIONS):
            c = socket.create_connection((HERE, self.bridge.port), 30, (f"127.0.0.{2 + n // share.SILENT}", 0))
            self.addCleanup(c.close)
            c.sendall(b"G")
        self.assertEqual(json.loads(self.ask(self.door()))["do"], "send")

    def test_nonsense_is_not_answered(self):
        for data in (b"\x16\x03\x01\x02\x00", b"GET\r\n\r\n", b"BREW / HTTP/1.1\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"\x00" * 70_000 + b"\r\n\r\n"):
            with socket.create_connection((HERE, self.bridge.port), 30) as c, self.subTest(data[:10]):
                try:
                    c.sendall(data)
                    self.assertEqual(c.recv(1000), b"")
                except ConnectionError:
                    pass
        self.assertIsNotNone(self.ask(self.door()))

    def test_an_answer_that_got_lost_is_given_once_more(self):
        """iOS may ask again when a connection breaks. That must not count as a receipt for something it has never got."""
        fetch = self.phone.shortcut.fetch
        self.phone.shortcut.fetch = lambda url, form=None: fetch(url, form) if form else (fetch(url), fetch(url))[1]
        self.phone.text = "copied"
        self.assertIsNone(self.bridge.send_files([self.file("1.txt"), self.file("2.txt")], self.phone))
        self.assertEqual(self.bridge.from_phone(self.phone), Clip("copied"))
        self.phone.finish()
        self.assertEqual(([i.name for i in self.phone.saved], self.phone.notes, self.phone.errors), (["1.txt", "2.txt"], ["2 Dateien gesichert"], []))


class Server(Case):
    def test_it_follows_the_address_of_the_pc(self):
        self.install()
        self.bridge.host = "127.0.0.3"
        until(lambda: self.open(self.bridge.port, "127.0.0.3"))
        self.assertFalse(self.open(self.bridge.port))
        self.bridge.host = HERE
        until(lambda: self.open(self.bridge.port))

    def networks(self, *nets):
        """What Windows says about the networks of this PC, and its own address in the first one."""
        self.set(share, own_address=lambda: nets[0].address)
        self.set(network, read=lambda: list(nets))
        self.bridge.host = None
        self.bridge.invite(self.id)

    def test_it_finds_that_address_by_itself(self):
        self.networks(Net("Wi-Fi", 71, "127.0.0.4", category=PRIVATE), Net("Other", 6, "127.0.0.5"))
        until(lambda: self.open(self.bridge.port, "127.0.0.4"))

    def test_a_public_network_stays_closed(self):
        """In a café the address of this PC is as private as at home."""
        for net in Net("Wi-Fi", 71, "127.0.0.4", id="café"), Net("Wi-Fi", 71, "127.0.0.4"), Net("Unknown to Windows", 71):
            with self.subTest(net), self.assertLogs(bridge.log) as logs:
                self.bridge.trouble = ""
                self.networks(net)
                self.set(share, own_address=lambda: "127.0.0.4")
                until(lambda: self.bridge.trouble)
                time.sleep(0.1)
                self.assertFalse(self.open(self.bridge.port, "127.0.0.4"))
                self.bridge.host = HERE
                until(lambda: self.open(self.bridge.port))
            [told] = [line for line in logs.output if "public" in line]  # once and not every second, and nothing about which network
            self.assertIn("Private network", told)
            self.assertNotRegex(told, "café|127")

    def test_the_person_can_allow_one_public_network(self):
        home, cafe = Net("Wi-Fi", 71, "127.0.0.4", network="Home", id="home"), Net("Wi-Fi", 71, "127.0.0.5", network="Home", id="café")
        store.save(network.FILE, {"allowed": ["home"]})
        self.networks(home)
        until(lambda: self.open(self.bridge.port, "127.0.0.4"))
        with self.assertLogs(bridge.log):
            self.networks(cafe)  # its name proves nothing
            until(lambda: self.bridge.trouble)
        self.assertFalse(self.open(self.bridge.port, "127.0.0.4") or self.open(self.bridge.port, "127.0.0.5"))

    def test_a_network_that_becomes_public_or_private(self):
        self.set(AGAIN=0.05)
        self.networks(Net("Wi-Fi", 71, "127.0.0.4", category=PRIVATE))
        until(lambda: self.open(self.bridge.port, "127.0.0.4"))
        with self.assertLogs(bridge.log):
            self.networks(Net("Wi-Fi", 71, "127.0.0.4", category=PUBLIC))
            until(lambda: self.bridge.trouble)
        self.assertFalse(self.open(self.bridge.port, "127.0.0.4"))
        self.networks(Net("Wi-Fi", 71, "127.0.0.4", category=PRIVATE))
        until(lambda: self.open(self.bridge.port, "127.0.0.4"))
        self.assertEqual(self.bridge.trouble, "")

    def test_closed_as_long_as_windows_does_not_answer(self):
        self.install()
        with self.assertLogs(bridge.log):
            self.networks(Net("Wi-Fi", 71, "127.0.0.4", category=PRIVATE))
            self.set(network, read=mock.Mock(side_effect=OSError))
            until(lambda: self.bridge.trouble)
        self.assertFalse(self.open(self.bridge.port, "127.0.0.4") or self.open(self.bridge.port))

    def test_a_network_that_windows_does_not_know_yet(self):
        """Right after the PC has joined it, Windows treats every network as public for some seconds."""
        self.set(SETTLES=0.3)
        with self.assertLogs(bridge.log):
            self.networks(Net("Wi-Fi", 71, "127.0.0.4"))
            until(lambda: self.bridge.trouble)
        self.set(network, read=lambda: [Net("Wi-Fi", 71, "127.0.0.4", category=PRIVATE)])
        until(lambda: self.open(self.bridge.port, "127.0.0.4"))

    def test_windows_is_not_asked_every_second(self):
        with mock.patch.object(network, "at", return_value=Net("Wi-Fi", 71, category=PRIVATE)) as at:
            self.networks(Net("Wi-Fi", 71, "127.0.0.4"))
            until(lambda: self.open(self.bridge.port, "127.0.0.4"))
            time.sleep(0.3)
        self.assertEqual(at.call_count, 1)

    def test_behind_a_closed_door_the_shortcut_is_not_started(self):
        """It would only fail on the iPhone and cost the person 6 s."""
        self.install()
        self.bridge.trouble = bridge.CLOSED
        starts = len(self.phone.runs)
        self.page(self.bridge.send_files([self.file("1.txt")], self.phone, host=HERE))
        self.assertEqual((len(self.phone.runs), self.phone.saved), (starts, []))

    def test_without_a_network_it_waits_for_one(self):
        self.install()
        self.bridge.host = None
        with mock.patch.object(share, "own_address", side_effect=PhoneError("NO_NETWORK", "")):
            until(lambda: not self.open(self.bridge.port))
        self.bridge.host = HERE
        until(lambda: self.open(self.bridge.port))

    def test_never_at_a_public_address(self):
        self.install()
        with mock.patch.object(share, "Server") as server:
            self.bridge.host = "8.8.8.8"
            until(lambda: not self.open(self.bridge.port))
            time.sleep(0.1)
            server.assert_not_called()
            self.bridge.host = HERE

    def test_an_error_does_not_end_it(self):
        """For example when the memory is full, so that no thread can be started."""
        self.install()
        with self.assertLogs(bridge.log) as logs, mock.patch.object(Bridge, "_sweep", side_effect=RuntimeError("can't start new thread")):
            until(lambda: logs.output)
        self.phone.start()
        self.phone.finish()
        self.assertEqual(self.phone.errors, [])

    def test_a_taken_port_is_tried_again(self):
        with socket.socket() as other:
            other.bind((HERE, 0))
            other.listen()
            b = Bridge(self.got.append, self.inbox, HERE, other.getsockname()[1])
            b.invite(self.id)
            with self.assertLogs(bridge.log) as logs:
                b.start()
                self.addCleanup(self.shut, b)
                until(lambda: b.trouble)
                time.sleep(0.2)
        until(lambda: self.open(b.port))
        self.assertEqual(len(logs.output), 1)


class Command(Case):
    def setUp(self):
        super().setUp()
        self.set(network, at=lambda _: Net("Wi-Fi", 71, "192.0.2.7", category=PRIVATE))

    def main(self, *arguments):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["bridge", *arguments]), contextlib.redirect_stdout(out):
            bridge.main()
        return out.getvalue().strip()

    def test_shows_the_text(self):
        text = self.main()
        self.assertEqual((text, self.main()), (Bridge(None).invite(self.id),) * 2)
        self.assertNotEqual(self.main("--new"), text)

    def test_types_it_on_the_iphone(self):
        with mock.patch.object(bridge, "Link") as link:
            text = self.main("--type")
        self.assertEqual(link.mock_calls, [mock.call(PERSON), mock.call()("type", text=text)])

    def test_allows_the_shortcut_in_this_public_network_or_not(self):
        here = Net("Wi-Fi", 71, "192.0.2.7", network="Private Name", id="home")
        store.save(network.FILE, {"allowed": ["work"], "told": ["home"]})
        with mock.patch.object(network, "at", lambda _: here), contextlib.redirect_stderr(io.StringIO()) as err:
            self.main()
            self.assertIn("Private network", err.getvalue())
            for wish, allowed in ("yes", ["work", "home"]), ("yes", ["work", "home"]), ("no", ["work"]), ("no", ["work"]):
                with self.subTest(wish):
                    self.assertNotIn("Private Name", self.main("--public", wish))
                    self.assertEqual(network.kept("allowed"), allowed)
            store.save(network.FILE, {"allowed": ["home"]})
            err.truncate(0)
            self.main()
            self.assertNotIn("Private network", err.getvalue())

    def test_only_a_network_that_windows_knows_can_be_allowed(self):
        no_network, no_answer = (mock.Mock(side_effect=error) for error in (PhoneError("NO_NETWORK", ""), OSError))
        for at in (lambda _: None), (lambda _: Net("Wi-Fi", 71, "192.0.2.7")), no_network, no_answer:
            with mock.patch.object(network, "at", at), self.assertRaisesRegex(SystemExit, "no network"):
                self.main("--public", "yes")
        self.assertEqual(network.kept("allowed"), [])

    def test_says_what_is_missing(self):
        with mock.patch.dict(os.environ, {"MIRRORHAND_CONTROL": str(free_port())}), self.assertRaises(SystemExit) as e:
            self.main("--type")
        self.assertIn("NOT_RUNNING", str(e.exception))
        devices.forget(self.id)
        with self.assertRaises(SystemExit) as e:
            self.main()
        self.assertIn("docs/SETUP.md", str(e.exception))

    def test_as_a_program(self):
        done = subprocess.run([sys.executable, "-m", "mirrorhand.bridge"], cwd=ROOT, capture_output=True, text=True, timeout=180)
        self.assertRegex(done.stdout.strip(), re.escape(f":8767/{self.id}#") + "[0-9a-f]{32}$", done.stderr)


if __name__ == "__main__":
    unittest.main()
