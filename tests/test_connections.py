# SPDX-License-Identifier: FSL-1.1-MIT
"""The history of the mirrorings, with real files and a clock that the test moves."""

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import connections, devices, store
from mirrorhand.connections import Connections
from mirrorhand.model import PhoneError
from tests.test_share import locked

ONE, OTHER = ("a secret id", "Test phone", "iPhone14,8"), ("another id", "iPhone", "iPhone17,4")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.now = 1000.0
        for patch in (mock.patch.dict(os.environ, {"MIRRORHAND_HOME": tmp.name}),
                      mock.patch.object(connections, "time", types.SimpleNamespace(time=lambda: self.now))):
            patch.start()
            self.addCleanup(patch.stop)
        self.past = Connections()

    def mirrors(self, shown, seconds, began=None, known=True):
        """So many looks, one per second, while this iPhone is mirrored."""
        began = began or self.now
        if known and shown:
            devices.in_use([], shown, began)
        for _ in range(seconds):
            self.past.look(shown, began)
            self.now += 1
        return began

    def rests(self, seconds=1):
        for _ in range(seconds):
            self.past.look(None, 0.0)
            self.now += 1

    def all(self, *fields):
        return [tuple(line[f] for f in fields) for line in self.past.known()]


class Noting(Case):
    def test_beginning_end_and_device(self):
        self.mirrors(ONE, 91)
        self.rests()
        line, = self.past.known()
        device, = devices.known()
        self.assertEqual({**line, "id": ""}, {"id": "", "device": device["id"], "name": "Test phone", "model_name": "iPhone 14 Plus",
                                              "began": 1000.0, "ended": 1090.0, "seconds": 90})
        self.assertRegex(line["id"], "^[0-9a-f]{8}$")
        self.assertNotIn("secret", (store.home() / "connections.json").read_text("utf-8"))

    def test_the_newest_first_and_the_present_one_without_an_end(self):
        self.mirrors(ONE, 5)
        self.rests(10)
        self.mirrors(OTHER, 3)
        self.assertEqual(self.all("name", "began", "ended", "seconds"), [("iPhone", 1015.0, None, 2), ("Test phone", 1000.0, 1004.0, 4)])

    def test_the_same_iphone_once_more_without_a_pause(self):
        self.mirrors(ONE, 5)
        self.mirrors(ONE, 5)
        self.assertEqual(self.all("began", "ended"), [(1005.0, None), (1000.0, 1004.0)])

    def test_an_iphone_that_the_list_does_not_have_yet(self):
        """It comes into the list a moment after its picture, or later if the file is busy."""
        began = self.mirrors(ONE, 2, known=False)
        self.assertEqual(self.all("device", "name", "model_name"), [("", "Test phone", "")])
        self.mirrors(ONE, 2, began)
        self.assertEqual(self.all("device", "name", "model_name"), [(devices.known()[0]["id"], "Test phone", "iPhone 14 Plus")])

    def test_nothing_is_noted_if_the_person_does_not_want_it(self):
        self.past.on = False
        began = self.mirrors(ONE, 5)
        self.past.on = True
        self.mirrors(ONE, 5, began)  # from the next one on
        self.assertEqual(self.past.known(), [])
        self.assertFalse((store.home() / "connections.json").exists())
        self.rests()
        self.mirrors(ONE, 5)
        self.assertEqual(len(self.past.known()), 1)

    def test_a_pc_that_has_slept(self):
        """Nobody knows when the connection broke, but it did not last the whole night."""
        began = self.mirrors(ONE, 5)
        self.now += 8 * 3600
        self.mirrors(ONE, 20, began)  # until the receiver has noticed it
        self.rests()
        self.assertEqual(self.all("began", "ended"), [(1000.0, 1004.0)])

    def test_a_mirroring_that_outlives_a_gap(self):
        """The PC was only busy. What came before the gap is one line, what comes after it another."""
        began = self.mirrors(ONE, 5)
        self.now += 11
        self.mirrors(ONE, 30, began)
        self.assertEqual(self.all("began", "ended"), [(1000.0, 1004.0)])  # it may still be the end of a night
        self.mirrors(ONE, 3600, began)
        device, = devices.known()
        self.assertEqual(self.all("began", "ended", "device", "name"),
                         [(1016.0, None, device["id"], "Test phone"), (1000.0, 1004.0, device["id"], "Test phone")])
        self.rests()
        self.assertEqual(self.all("began", "ended", "seconds"), [(1016.0, 4645.0, 3629), (1000.0, 1004.0, 4)])

    def test_one_gap_after_the_other(self):
        began = self.mirrors(ONE, 5)
        for _ in range(9):
            self.now += 11
            self.mirrors(ONE, 20, began)
        self.assertEqual(self.all("began", "ended"), [(1000.0, 1004.0)])
        self.mirrors(ONE, 20, began)
        self.assertEqual(self.all("began", "ended"), [(1264.0, None), (1000.0, 1004.0)])

    def test_after_a_gap_nothing_is_noted_that_the_person_does_not_want(self):
        for unwanted in ("deleted", "one deleted", "off"):
            with self.subTest(unwanted):
                began = self.mirrors(ONE, 5)
                self.now += 11
                self.mirrors(ONE, 5, began)
                if unwanted == "off":
                    self.past.on = False
                else:
                    self.past.forget(self.past.known()[0]["id"] if unwanted == "one deleted" else None)
                before = self.past.known()
                self.mirrors(ONE, 100, began)
                self.assertEqual(self.past.known(), before)
                self.rests()

    def test_another_line_deleted_after_a_gap(self):
        self.mirrors(ONE, 5)
        self.rests()
        began = self.mirrors(ONE, 5)
        self.now += 11
        self.mirrors(ONE, 5, began)
        self.past.forget(self.past.known()[1]["id"])
        self.mirrors(ONE, 100, began)
        self.assertEqual(self.all("began", "ended"), [(1022.0, None), (1006.0, 1010.0)])

    def test_a_clock_that_is_set_back(self):
        began = self.mirrors(ONE, 5)
        self.now -= 3600
        self.mirrors(ONE, 5, began)
        self.rests()
        self.assertEqual(self.all("ended", "seconds"), [(1004.0, 4)])

    def test_only_the_newest_stay(self):
        with mock.patch.object(connections, "KEPT", 3):
            for _ in range(5):
                self.mirrors(ONE, 2)
                self.rests()
        self.assertEqual(self.all("began"), [(1012.0,), (1009.0,), (1006.0,)])


class File(Case):
    def test_a_crash_costs_no_more_than_a_minute(self):
        self.mirrors(ONE, 200)
        self.past = Connections()  # MirrorHand has started again
        (began, ended, seconds), = self.all("began", "ended", "seconds")
        self.assertEqual((began, seconds), (1000.0, ended - 1000))
        self.assertTrue(1199 - 61 <= ended <= 1199)

    def test_the_end_of_mirrorhand_is_the_end_of_the_mirroring(self):
        self.mirrors(ONE, 50)
        self.past.close()
        self.past = Connections()
        self.assertEqual(self.all("ended"), [(1049.0,)])
        self.past.close()  # it has read nothing and noted nothing

    def test_it_seldom_writes(self):
        with mock.patch.object(store, "save", side_effect=store.save) as save:
            self.mirrors(ONE, 600)
        self.assertLessEqual(save.call_count, 12)

    def test_a_damaged_file(self):
        good = {"id": "0a", "device": "", "name": "iPhone", "model_name": "", "began": 1.0, "ended": 3.0}
        for content, left in ("no JSON", 0), ("{}", 0), (json.dumps([1, {}, {**good, "began": "x"}, {**good, "id": 7}, good]), 1):
            (store.home() / "connections.json").write_text(content, "utf-8")
            self.assertEqual(len(Connections().known()), left, content)

    def test_a_busy_file_is_not_taken_for_an_empty_one(self):
        self.mirrors(ONE, 5)
        self.past.close()
        self.past = Connections()
        with mock.patch.object(store, "PATIENCE", 0.0), locked(store.home() / "connections.json"):
            for work in self.past.known, lambda: self.past.look(ONE, 1000.0), self.past.forget:
                with self.assertRaisesRegex(PhoneError, "SETTINGS_BUSY"):
                    work()
        self.now += 100
        self.mirrors(ONE, 2)
        self.assertEqual(len(self.past.known()), 2)

    def test_a_disk_that_takes_nothing(self):
        with mock.patch.object(store, "save", side_effect=OSError(28, "secret")), self.assertLogs("mirrorhand.connections") as log:
            self.mirrors(ONE, 100)
            with self.assertRaisesRegex(PhoneError, "SETTINGS_BUSY"):
                self.past.forget()
        self.assertEqual(len(log.output), 1, "once is enough")
        self.assertNotIn("secret", str(log.output))
        self.rests()
        self.assertEqual(len(store.load("connections.json")), 1)


class Forgetting(Case):
    def setUp(self):
        super().setUp()
        for shown in ONE, OTHER, ONE:
            began = self.mirrors(shown, 5)
        self.began = began

    def test_one(self):
        ids = [line["id"] for line in self.past.known()]
        self.past.forget(ids[1])
        self.assertEqual([line["id"] for line in self.past.known()], [ids[0], ids[2]])
        self.assertEqual(len(store.load("connections.json")), 2)
        with self.assertRaisesRegex(PhoneError, "BAD_REQUEST"):
            self.past.forget(ids[1])

    def test_all_and_the_present_one_does_not_come_back(self):
        self.past.forget()
        self.mirrors(ONE, 100, self.began)
        self.rests()
        self.assertEqual((self.past.known(), store.load("connections.json")), ([], []))
        self.mirrors(ONE, 5)
        self.assertEqual(len(self.past.known()), 1)


if __name__ == "__main__":
    unittest.main()
