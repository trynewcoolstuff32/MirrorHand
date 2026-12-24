# SPDX-License-Identifier: FSL-1.1-MIT
"""Contacts of the iPhone: numbers in all their forms, vCards, and the connection for them, with a stand-in that speaks as an iPhone does."""

import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import contacts, rfcomm, store
from mirrorhand.contacts import Contacts, digits, read_cards, same
from mirrorhand.model import PhoneError
from tests.map_double import ADDRESS, BOOK, OTHER, IPhone, card

ANNA, BEN = "+41 79 000 00 01", "079 000 00 02"
PATIENCE = 60.0  # s, on a PC under full load


def until(true, seconds=PATIENCE):
    end = time.monotonic() + seconds
    while not (found := true()):
        if time.monotonic() > end:
            raise AssertionError("it never happened")
        time.sleep(0.005)
    return found


class Case(unittest.TestCase):
    """With settings of its own, an iPhone nearby, and a log that must never show anything private."""

    PRIVATE = "Anna", "Ben", "0000001", "000 00 0", "Zürich", "00:15", "00155d"

    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        for patch in (mock.patch.dict(os.environ, {"MIRRORHAND_HOME": home.name}), mock.patch.object(contacts, "POLL", 0.02),
                      mock.patch.object(contacts, "PAUSES", (0.0, 0.02))):
            patch.start()
            self.addCleanup(patch.stop)
        self.home, self.iphone, self.address, self.told = Path(home.name), IPhone(), ADDRESS, []
        self.addCleanup(self.iphone.leave)
        self.lines = []
        handler = logging.Handler()
        handler.emit = lambda record: self.lines.append(record.getMessage())
        root = logging.getLogger()
        before = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, before)
        self.addCleanup(root.removeHandler, handler)
        self.addCleanup(self.nothing_private)

    def nothing_private(self):
        self.assertEqual(self.iphone.wrong, [])
        written = [p for p in self.home.rglob("*") if p.is_file()] if self.home.exists() else []
        for text in (*self.lines, *(p.read_bytes().decode("utf-8", "replace") for p in written)):
            for private in self.PRIVATE:
                self.assertNotIn(private, text)

    def want(self, **settings):
        store.save("settings.json", {**(store.load("settings.json") or {}), **settings})

    def book(self, start=True):
        found = Contacts(lambda: self.address, lambda: self.told.append(1), self.iphone)
        self.addCleanup(found.close)
        if start:
            found.start()
            found.near(True)
        return found


class Numbers(unittest.TestCase):
    def test_one_form_for_all(self):
        for text, plain in (("+41 79 000 00 01", "+41790000001"), ("0041 (79) 000-00-01", "+41790000001"),
                            ("+41 (0)79 000 00 01", "+41790000001"), ("0041(0)790000001", "+41790000001"), ("(079) 000 00 01", "0790000001"),
                            ("079/000.00.01", "0790000001"), ("117", "117"),
                            ("+41\u00a079\u202f0000001", "+41790000001"), ("", ""), ("Swisscom", ""), ("12", ""), ("+", ""), ("1" * 16, ""),
                            ("079 000 00 01 x2", ""), ("a@example.com", "")):
            with self.subTest(text):
                self.assertEqual(digits(text), plain)

    def test_with_and_without_the_country(self):
        for one, other, equal in (
            ("+41790000001", "0790000001", True), ("+41790000001", "+41790000001", True), ("0790000001", "0790000002", False),
            ("+41790000001", "+49790000001", False), ("+12025550101", "2025550101", True), ("+41790000001", "790000001", False),
            ("+411170000", "0117", False), ("117", "117", True), ("", "", False), ("+41790000001", "", False), ("+999941790000001", "0790000001", False),
        ):
            with self.subTest(f"{one} {other}"):
                self.assertIs(same(one, other), equal)
                self.assertIs(same(other, one), equal)


class Cards(unittest.TestCase):
    def test_what_an_iphone_sends(self):
        text = ("BEGIN:VCARD\r\nVERSION:3.0\r\nN:Muster;Zoë;;;\r\nFN:Zoë\\, Muster\r\nTEL;TYPE=CELL;TYPE=pref;TYPE=VOICE:079 000 00 02\r\n"
                "item1.TEL:+41 44 000\r\n  00 03\r\nTEL;type=\"WORK,VOICE\":117\r\nTEL;TYPE=HOME:\r\nTEL:no number\r\nEND:VCARD\r\n"
                "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Meier;Max;;;\r\nTEL;TYPE=IPHONE:+41790000004\r\nEND:VCARD\r\n"
                "BEGIN:VCARD\r\nFN:Nobody\r\nEMAIL:x@example.com\r\nEND:VCARD\r\nTEL:0790000009\r\n")
        self.assertEqual(read_cards(text.encode()), [
            ("Zoë, Muster", [("079 000 00 02", "mobile"), ("+41 44 000 00 03", ""), ("117", "work")]), ("Max Meier", [("+41790000004", "mobile")])])

    def test_what_is_wrong_or_too_much(self):
        self.assertEqual(read_cards(b"\xff\xfe\0 nonsense"), [])
        self.assertEqual(read_cards(b"TEL:0790000001\nEND:VCARD"), [("", [("0790000001", "")])])
        many = "".join(f"TEL:07900000{n:02}\n" for n in range(40))
        (_, numbers), = read_cards(f"BEGIN:VCARD\nFN:{'x' * 500}\u202e\n{many}END:VCARD\n".encode())
        self.assertEqual(len(numbers), contacts.NUMBERS)
        with mock.patch.object(contacts, "MOST", 2):
            self.assertEqual(len(read_cards(b"BEGIN:VCARD\nTEL:117\nEND:VCARD\n" * 5)), 2)

    def test_names_have_one_line_and_no_tricks(self):
        (name, _), = read_cards("BEGIN:VCARD\nFN:Anna\\n\u202e«Bank»\nTEL:117\nEND:VCARD".encode())
        self.assertEqual(name, "Anna «Bank»")
        self.assertEqual(len(read_cards(f"BEGIN:VCARD\nFN:{'x' * 500}\nTEL:117\nEND:VCARD".encode())[0][0]), 100)


class Fetching(Case):
    def setUp(self):
        super().setUp()
        self.iphone.cards = [card("Anna Muster", (ANNA, "CELL")), card("Zoë Annen", ("044 000 00 05", "HOME"), (BEN, "WORK")), card("Ben", (BEN, "CELL"))]

    def test_nothing_happens_until_the_person_wants_it(self):
        for settings in ({}, {"messages": True}, {"contacts": "yes"}, {"contacts": 1}):
            self.want(**settings)
            book = self.book()
            time.sleep(0.1)
            self.assertEqual((self.iphone.asked, book.state()), ([], {"state": "off", "problem": "", "count": 0}))
            with self.assertRaises(PhoneError) as said:
                book.find("Anna")
            self.assertEqual(said.exception.code, "SWITCHED_OFF")
            book.close()
        self.assertLess(len(self.told), 10)  # nothing changes, so nobody hears about it all the time

    def test_all_of_them_and_the_search(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state() == {"state": "ready", "problem": "", "count": 3})
        self.assertFalse(self.iphone.photos)
        self.assertEqual(self.iphone.asked, ["connect", BOOK])
        for query, names in (("", ["Anna Muster", "Ben", "Zoë Annen"]), ("ann", ["Anna Muster", "Zoë Annen"]), ("ZOE", ["Zoë Annen"]),
                             ("mus an", ["Anna Muster"]), ("079 000 00 02", ["Ben", "Zoë Annen"]), ("+4179", ["Anna Muster"]), ("nna", []), ("79", []),
                             ("Anna 117", [])):
            with self.subTest(query):
                self.assertEqual([c.name for c in book.find(query)], names)
        with mock.patch.object(contacts, "FOUND", 1):
            self.assertEqual(len(book.find()), 1)
        anna, = book.find("Muster")
        self.assertEqual((anna.numbers[0].number, anna.numbers[0].kind, book.number(anna.numbers[0].id)), (ANNA, "mobile", ANNA))
        self.assertEqual(book.number("nonsense"), "")
        for private in "Anna", "000":
            self.assertNotIn(private, repr(anna))
        self.assertEqual([book.name(n) for n in (ANNA, "0790000001", BEN, "0790000009", "Swisscom")], ["Anna Muster", "Anna Muster", "", "", ""])

    def test_a_search_for_nothing_finds_nothing(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state()["count"])
        for query in "´", "\u0301", "¨", "\u309b", ".", "«»", "\u200b", "_":
            with self.subTest(ascii(query)):
                self.assertEqual(book.find(query), [])
        self.assertEqual([len(book.find(query)) for query in ("", "  ")], [3, 3])
        self.iphone.cards = [card("Anna-Zoë O’Muster", (ANNA, "CELL"))]
        with mock.patch.object(contacts, "FRESH", 0):
            until(lambda: book.state()["count"] == 1)
        self.assertEqual([len(book.find(query)) for query in ("anna-zoe", "zoë", "O’Muster")], [1, 1, 1])

    def test_breaks_after_it_has_worked_are_not_failures_in_a_row(self):
        self.want(contacts=True)
        waits = []
        with mock.patch.object(contacts, "PAUSES", (0.0, 0.03, 0.04, 0.05)), mock.patch.object(contacts, "FRESH", 0), mock.patch.object(contacts, "LASTS", 0):
            book = self.book(start=False)
            wait = book._wake.wait
            book._wake.wait = lambda s: waits.append(s) or wait(s)
            book.start()
            book.near(True)
            for _ in range(4):
                until(lambda: book.phase == contacts.READY)
                self.iphone.gone = {BOOK}
                until(lambda: book.phase == contacts.AWAY)
                self.iphone.gone = set()
        self.assertEqual({s for s in waits if s != contacts.POLL}, {0.03})

    def test_a_connection_that_breaks_at_once_each_time_is_tried_less_and_less(self):
        self.want(contacts=True)
        waits = []

        def breaks(book, _):
            book._be(contacts.READY)
            raise PhoneError("NO_BLUETOOTH", "gone")

        with mock.patch.object(contacts, "PAUSES", (0.0, 0.03, 0.04, 0.05)), mock.patch.object(contacts.Contacts, "_serve", breaks):
            book = self.book(start=False)
            wait = book._wake.wait
            book._wake.wait = lambda s: waits.append(s) or wait(s)
            book.start()
            book.near(True)
            until(lambda: waits.count(0.05) > 1)
        self.assertEqual([s for s in waits if s != contacts.POLL][:4], [0.03, 0.04, 0.05, 0.05])

    def test_another_iphone_in_the_place_of_the_first(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state()["count"])
        self.iphone.silent.add(BOOK)
        with mock.patch.object(contacts, "FRESH", 0):
            until(lambda: self.iphone.asked.count(BOOK) > 1)
        self.address = OTHER  # while the thread waits for an answer of the one before
        self.assertEqual(book.find(), [])
        book._whose, book._all = ADDRESS, (mock.Mock(),)
        book.near(True)  # it was connected all the time, but it is another one
        self.assertEqual(book._all, ())

    def test_switching_off_forgets_everything_at_once(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state()["count"])
        self.want(contacts=False)
        book.look_again()
        self.assertEqual((book.state(), book._all, book._ids), ({"state": "off", "problem": "", "count": 0}, (), {}))
        time.sleep(0.1)
        self.assertEqual(len(book._all), 0)

    def test_another_iphone_has_other_contacts(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state()["count"])
        self.address = ""
        book.look_again()
        self.assertEqual(book.state()["count"], 3)  # it is only not known at the moment
        self.address = OTHER
        with mock.patch.object(self.iphone, "connect", side_effect=PhoneError("NO_BLUETOOTH", "not here")):
            book.look_again()
            self.assertEqual(book.state()["count"], 0)
            until(lambda: book.state()["problem"] == "NO_BLUETOOTH")

    def test_they_stay_while_the_iphone_is_away_and_keep_their_ids(self):
        self.want(contacts=True)
        book = self.book()
        until(lambda: book.state()["state"] == "ready")
        ids = [n.id for c in book.find() for n in c.numbers]
        book.near(False)
        until(lambda: book.state()["state"] == "away")
        self.assertEqual(book.state()["count"], 3)
        book.near(True)
        until(lambda: book.state()["state"] == "ready")
        self.assertEqual(self.iphone.asked.count(BOOK), 1)  # they are fresh enough
        with mock.patch.object(contacts, "FRESH", 0):
            until(lambda: self.iphone.asked.count(BOOK) > 2)
        self.assertEqual([n.id for c in book.find() for n in c.numbers], ids)

    def test_what_goes_wrong_has_a_code_and_passes(self):
        self.want(contacts=True)
        self.iphone.refuse["connect"] = 0xC3
        book = self.book()
        until(lambda: book.state()["problem"] == "NO_CONTACTS")
        self.assertIn("Sync Contacts", self.lines[-1])
        self.iphone.missing = {rfcomm.CONTACTS: 10048}
        until(lambda: book.state()["problem"] == "PHONE_LINK")
        self.iphone.refuse, self.iphone.gone = {}, {BOOK}  # not before: an attempt that has got past the connection would succeed
        self.iphone.missing = {}
        until(lambda: book.state()["problem"] == "NO_BLUETOOTH")
        with mock.patch.object(contacts, "read_cards", side_effect=ValueError("Anna")):  # its text must not get into the log
            self.iphone.gone = set()
            until(lambda: book.state()["problem"] == "INTERNAL")
        until(lambda: book.state() == {"state": "ready", "problem": "", "count": 3})
        self.assertEqual(sum("refuses" in line or "0xC3" in line for line in self.lines), 1)  # once, however often it is tried

    def test_switched_off_while_it_connects(self):
        self.want(contacts=True)
        connect, there, go = self.iphone.connect, threading.Event(), threading.Event()

        def slow(*given):
            s = connect(*given)
            there.set()
            go.wait(PATIENCE)
            return s

        with mock.patch.object(self.iphone, "connect", slow):
            book = self.book()
            there.wait(PATIENCE)
            self.want(contacts=False)
            book.look_again()
            go.set()
            until(lambda: book._client is None and not book._thread.is_alive() or book.phase == "away")
        self.assertEqual((self.iphone.asked, book.state()["count"]), ([], 0))

    def test_what_arrives_after_switching_off_is_not_kept(self):
        self.want(contacts=True)
        book = self.book(start=False)
        book._whose = ""
        book._keep(ADDRESS, [("Anna", [(ANNA, "")])])
        self.assertEqual(book._all, ())

    def test_closing_ends_a_long_load(self):
        self.want(contacts=True)
        self.iphone.silent.add(BOOK)
        book = self.book()
        until(lambda: BOOK in self.iphone.asked)
        start = time.monotonic()
        book.close()
        self.assertFalse(book._thread.is_alive())
        self.assertLess(time.monotonic() - start, 10)

    def test_closing_does_not_wait_for_a_connection_that_does_not_come(self):
        self.want(contacts=True)
        there, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(self.iphone, "connect", lambda *_: there.set() or go.wait(PATIENCE)):
            book = self.book()
            there.wait(PATIENCE)
            start = time.monotonic()
            book.close()
            self.assertLess(time.monotonic() - start, 4)


if __name__ == "__main__":
    unittest.main()
