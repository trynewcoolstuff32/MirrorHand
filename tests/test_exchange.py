# SPDX-License-Identifier: FSL-1.1-MIT
"""Files and clipboard as the local API offers them: the real control port decides who may use the iPhone, the real servers wait for it, and
bridge_double plays its Safari and its shortcut. No test touches the clipboard of this PC."""

import contextlib
import logging
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from bridge_double import Iphone, Item, Shortcut, note
from test_bridge import HERE, PC, PNG, free_port, until

from mirrorhand import bridge, control, devices, exchange, network, share, store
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
        self.eyes = types.SimpleNamespace(frames=types.SimpleNamespace(close=lambda: closed is None or closed.append(who)))

    def screen(self):
        self.meanwhile()
        return self.iphone.screen()

    def do(self, step):
        self.meanwhile()
        self.link("activity", step=step.name)
        self.link("touch", x=0, y=0)
        return self.iphone.do(step)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.stand = Stand(fps=1)
        self.addCleanup(self.stand.close)
        self.set(bridge, LOOK=0.02, SOON=0.2, BUSY=0.5, COMES=20.0)  # a PC with much to do may take its time
        self.set(share, LINGER=0, own_address=lambda: HERE)
        self.set(exchange, language=lambda: "en")
        self.joins(PRIVATE)
        self.iphone, self.closed, self.events, self.clipboard = Iphone(), [], [], []
        self.exchange = Exchange(lambda kind, content: self.events.append((kind, content)), lambda *content: self.clipboard.append(content),
                                 lambda who: Hand(self.iphone, who, self.closed), folder=self.folder / "Downloads", host=HERE, port=free_port())
        self.exchange.start()
        self.addCleanup(self.exchange.close)
        self.id = met("bluetooth", "an iPhone")["id"]
        self.person = Link(PERSON)
        self.addCleanup(self.person.close)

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
        self.fails("FILE_NOT_READABLE", self.exchange.share, [str(self.folder)])
        self.fails("BAD_REQUEST", self.exchange.share, [])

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
        self.assertEqual(self.told("received"), [{"files": [], "text": True},
                                                 {"files": [{"path": str(path), "name": "Bild.png", "size": len(PNG)}], "text": False}])
        self.assertEqual(self.told("share")[-1], {"state": "done", "way": "from_phone", "done": 1, "name": "Bild.png"})

    def test_nobody_wants_to_see_it(self):
        self.install()
        self.iphone.steps.clear()
        self.fails("NOT_QUIET", self.exchange.from_phone, quiet=True)
        self.assertEqual((self.iphone.steps, self.closed), ([], []))

    def test_shared_there(self):
        self.install()
        self.iphone.start([Item("film.mov", "video/quicktime", b"x" * 600_000), note("a sentence")])
        self.iphone.finish()
        until(lambda: self.told("received"))
        path = self.folder / "Downloads" / "film.mov"
        self.assertEqual(self.clipboard, [("a sentence", (path,))])
        self.assertEqual(self.told("received"), [{"files": [{"path": str(path), "name": "film.mov", "size": 600_000}], "text": True}])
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


class Who(Case):
    """Everything goes through the control port like the work of an AI, but the person has just wanted it."""

    def test_the_person_goes_on_at_once(self):
        self.exchange.to_phone("milk", None)
        self.assertEqual(self.closed, ["MirrorHand"])
        self.person("touch", x=0, y=0)
        self.assertEqual(self.state(), ("ready", "", False))  # nobody has to be let go on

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
