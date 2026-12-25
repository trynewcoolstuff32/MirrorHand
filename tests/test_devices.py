# SPDX-License-Identifier: FSL-1.1-MIT
import json
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import devices, keymap, store
from mirrorhand.model import PhoneError
from tests.known import met

BLUETOOTH = "BluetoothLE#BluetoothLE00:15:5d:00:00:01-" + "02:11:22:33:44" + ":56"  # address of the PC, then of the iPhone


class Table(unittest.TestCase):
    def test_knows_every_iphone_from_the_11_on(self):
        names = {m.name for m in devices.MODELS.values()}
        for name in ("iPhone 11", "iPhone SE (2nd generation)", "iPhone 13 mini", "iPhone 14 Plus", "iPhone 15 Pro", "iPhone 16e", "iPhone Air",
                     "iPhone 17 Pro Max", "iPhone 17e", "iPhone 18 Pro", "iPhone 18 Pro Max", "iPhone Duo"):
            self.assertIn(name, names)
        self.assertEqual({i for i in devices.MODELS if not re.fullmatch(r"iPhone(1[2-9]),\d", i)}, set())

    def test_the_iphone_on_the_desk(self):
        model = devices.MODELS["iPhone14,8"]
        self.assertEqual((model.name, model.displays), ("iPhone 14 Plus", (devices.Display((428, 926), (1284, 2778), "notch", 53.33),)))

    def test_points_and_pixels_of_a_display_have_the_same_shape(self):
        for identifier, model in devices.MODELS.items():
            for d in model.displays:
                with self.subTest(identifier):
                    self.assertAlmostEqual(d.points[0] / d.points[1], d.pixels[0] / d.pixels[1], delta=0.002)
                    self.assertTrue(1.9 < d.pixels[0] / d.points[0] < 3.1)

    def test_a_screen_with_fewer_points_shows_everything_larger(self):
        for model, size, points in (
                ("iPhone14,8", (666, 1440), 428), ("iPhone14,7", (666, 1440), 390), ("iPhone13,1", (500, 1080), 375), ("iPhone17,2", (1440, 663), 440),
                ("iPhone14,6", (810, 1440), 375), ("iPhone19,4", (990, 1440), 466), ("iPhone19,4", (1013, 1440), 669)):
            with self.subTest(model, size=size):
                self.assertEqual(devices.larger(model, *size), (428 / points,))  # of two displays the one with the shape of the picture

    def test_an_unknown_model_may_have_any_width_of_its_shape(self):
        self.assertEqual(devices.larger("", 666, 1440), tuple(428 / points for points in (440, 430, 428, 420, 414, 402, 393, 390, 375)))
        self.assertEqual(devices.larger("iPhone99,1", 1440, 810), (428 / 375,))  # only those with a Home button are that short

    def test_only_displays_with_square_corners_have_a_home_button(self):
        for identifier, model in devices.MODELS.items():
            with self.subTest(identifier):
                square = [d.radius == 0 for d in model.displays]
                self.assertEqual(square, ["SE" in model.name] * len(square))
                self.assertIn(model.displays[0].cutout, ("",) if square[0] else ("notch", "island"))


class ThisPc(unittest.TestCase):
    def test_windows_names_its_keyboard(self):
        """In a thread without a window, as the service asks it."""
        with ThreadPoolExecutor() as pool:
            self.assertRegex(pool.submit(devices._keyboard).result(), "^[0-9A-Fa-f]{8}$")


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.enterContext(mock.patch.object(devices, "_keyboard", lambda: "00000807"))
        self.enterContext(mock.patch.dict(devices._last, {"data": {"active": "", "chosen": 0.0, "devices": []}, "told": False}))


class Known(Home):
    def test_the_first_iphone_is_the_active_one(self):
        self.assertEqual((devices.known(), devices.active()), ([], None))
        before = time.time()
        first = met("airplay", "k1", "Zoë’s iPhone", "iPhone14,8")
        self.assertEqual((first["name"], first["model"], first["model_name"], first["layout"], first["active"]),
                         ("Zoë’s iPhone", "iPhone14,8", "iPhone 14 Plus", "ch", True))
        self.assertEqual(first["displays"], [{"points": (428, 926), "pixels": (1284, 2778), "cutout": "notch", "radius": 53.33}])
        self.assertTrue(before <= first["last"] <= time.time())
        self.assertEqual((devices.known(), devices.active()), ([first], first))

    def test_the_same_iphone_is_recognised_by_its_identifier(self):
        first = met("airplay", "k1", "Old name", "iPhone14,8")
        again = met("airplay", "k1", "New name")
        self.assertEqual((again["id"], again["name"], again["model"]), (first["id"], "New name", "iPhone14,8"))
        self.assertGreaterEqual(again["last"], first["last"])
        self.assertEqual(met("airplay", "k1")["name"], "New name")
        self.assertEqual(len(devices.known()), 1)

    def test_bluetooth_and_airplay_are_put_together(self):
        """Bluetooth says neither name nor model, and the two identifiers have nothing in common."""
        zoe = "k1", "Zoë’s iPhone", "iPhone14,8"
        for first in ("bluetooth", BLUETOOTH), ("airplay", *zoe):
            with self.subTest(first[0]):
                one = met(*first)
                self.assertEqual(devices.in_use([BLUETOOTH], zoe, time.time()).device, BLUETOOTH)
                self.assertEqual([(d["id"], d["name"], d["model"]) for d in devices.known()], [(one["id"], *zoe[1:])])
                devices.forget(one["id"])

    def test_an_iphone_with_another_adapter_of_the_pc_is_the_same(self):
        first = met("bluetooth", BLUETOOTH)
        other = met("bluetooth", BLUETOOTH.replace("00:15:5d:00:00:01", "00:15:5D:00:00:01").replace("LE00", "LE01"))
        self.assertEqual(first["id"], other["id"])

    def test_two_different_iphones_stay_apart(self):
        ids = {met("airplay", key, name, "iPhone14,8")["id"] for key, name in (("k1", "Work"), ("k2", "Home"), ("k3", "Work"))}
        self.assertEqual((len(ids), len(devices.known())), (3, 3))

    def test_does_not_guess_between_two(self):
        met("airplay", "k1", "iPhone")
        met("airplay", "k2", "iPhone")
        self.assertEqual(met("bluetooth", "b")["name"], "iPhone")
        self.assertEqual(len(devices.known()), 3)

    def test_whose_picture_begins_is_the_active_one(self):
        one = met("airplay", "k1", "One", "iPhone14,8")
        two = met("airplay", "k2", "Two", "iPhone17,3")
        self.assertEqual(devices.active()["id"], two["id"])
        self.assertFalse(devices.change(one["id"], {"layout": "us"})["active"])
        self.assertTrue(devices.change(one["id"], {"active": True})["active"])
        self.assertEqual([d["active"] for d in devices.known()], [True, False])
        self.assertEqual(met("airplay", "k3")["layout"], "us", "a new one gets the keyboard of the active one")

    def test_an_unknown_model_works_without_display(self):
        for model in ("iPhone99,1", ""):
            d = met("airplay", model or "none", "", model)
            self.assertEqual((d["name"], d["model"], d["model_name"], d["displays"]), ("iPhone", model, "", []))

    def test_the_answer_has_no_identifier_that_others_could_track(self):
        met("bluetooth", BLUETOOTH)
        met("airplay", "k1-secret")
        text = json.dumps([devices.known(), devices.active()])
        for private in ("02:11", "k1-secret", "keys"):
            self.assertNotIn(private, text)

    def test_a_name_from_outside_is_cut_and_cleaned(self):
        d = met("airplay", "k1", "A\x00\n\u202eB" + "x" * 500, "iPhone14,8" * 50)
        self.assertEqual((d["name"], len(d["model"])), ("AB" + "x" * 62, 64))


class InUse(Home):
    """Who gets the touches. Bluetooth calls every iPhone «iPhone», and after pairing again it has a new identifier."""

    A, B, C = ("airplay A", "Anna", "iPhone14,8"), ("airplay B", "Ben", "iPhone17,3"), ("airplay C", "Cleo", "iPhone17,1")

    def setUp(self):
        super().setUp()
        self.here, self.began, self.later = set(), 0.0, 0.0
        now = time.time
        self.enterContext(mock.patch.object(devices.time, "time", lambda: now() + self.later))

    def ask(self, *here, sees=None, began=False, models=None):
        """Like service.py: began says that this picture begins now, otherwise it is still the one before."""
        self.began = devices.time.time() if began else self.began
        gone, self.here = self.here - set(here), set(here)
        return devices.in_use(list(here), sees, self.began, gone, models)

    def use(self, *here, **more):
        return self.ask(*here, **more).device

    def names(self):
        return [(d["name"], d["active"]) for d in devices.known()]

    def test_whatever_is_seen_is_touched(self):
        self.assertEqual(self.use("a"), "a")
        self.assertEqual(self.use("a", sees=self.A, began=True), "a")
        self.assertEqual(self.use("a", "b", sees=self.A), "a")
        self.assertEqual(self.use("a", "b", sees=self.B, began=True), "b")
        self.assertEqual(self.use("a", "b"), "b", "the last one that was seen stays in use")
        self.assertEqual(self.names(), [("Anna", False), ("Ben", True)])

    def test_no_other_iphone_takes_the_place_of_the_one_in_the_picture(self):
        self.use("a", sees=self.A, began=True)
        self.use("a", "b", sees=self.A)
        self.assertEqual(self.ask("b", sees=self.A), (None, "ch", "another", True))
        self.assertIsNone(self.use("b"), "without a picture the person decides")
        self.assertEqual(self.use("b", "a", sees=self.A), "a")
        self.assertEqual(len(devices.known()), 2)

    def test_an_iphone_that_is_paired_again_is_the_same_one(self):
        first = met("bluetooth", "a")
        self.use("a", sees=self.A, began=True)
        devices.change(first["id"], {"layout": "us"})
        for new, sees in ("a2", self.A), ("a3", None):  # with and without a picture
            with self.subTest(new):
                self.use()
                self.assertEqual(self.ask(new, sees=sees), (new, "us", "", True))
                self.assertEqual(self.use(new, sees=self.A, began=True), new)
                self.assertEqual([(d["id"], d["name"], d["layout"]) for d in devices.known()], [(first["id"], "Anna", "us")])

    def test_a_second_one_that_was_taken_for_the_one_in_the_picture_loses_its_place_when_that_comes_back(self):
        """Anna turns Bluetooth off, and meanwhile the iPhone of Ben is paired for the first time. Nobody can tell that from Anna pairing again."""
        self.use("a", sees=self.A, began=True)
        self.use(sees=self.A)
        self.assertEqual(self.use("b", sees=self.A), "b", "the mistake")
        for here in ("b", "a"), ("a", "b"), ("a",):
            self.assertEqual(self.use(*here, sees=self.A), "a", here)
        self.assertEqual(self.ask("b", sees=self.A), (None, "ch", "another", True))
        self.assertEqual(self.use("a", "b", sees=self.B, began=True), "b")
        self.assertEqual(self.use("b", "a", sees=self.A, began=True), "a")
        self.assertEqual(self.names(), [("Anna", True), ("Ben", False)])

    def test_the_mistake_ends_without_a_picture_too(self):
        self.use("a", sees=self.A, began=True)
        self.use(sees=self.A)
        self.use("b", sees=self.A)
        self.assertEqual(self.use("b", "a"), "a")
        self.assertIsNone(self.use("b"))

    def test_after_two_changes_nobody_knows_which_one_was_the_mistake(self):
        """Either Ben has come and then Anna has paired hers again, or the other way round."""
        self.use("a", sees=self.A, began=True)
        for new in "b", "a2":
            self.use(sees=self.A)
            self.assertEqual(self.use(new, sees=self.A), new)
        self.assertEqual(self.ask("a2", "b"), (None, "ch", "another", True))
        self.assertEqual(self.ask("a2", "b", sees=self.A), (None, "ch", "unclear", True), "so the person is asked to turn one off")
        self.use("a2", sees=self.A)
        self.later += devices.ALONE
        for here in ("a2",), ("a2", "b"), ("b", "a2"):
            self.assertEqual(self.use(*here, sees=self.A), "a2", "this was clear, so it stays")

    def test_the_picture_comes_first_then_the_pairing(self):
        self.assertIsNone(self.use(sees=self.A, began=True))
        self.assertEqual(self.use("a", sees=self.A), "a")
        self.assertEqual(len(devices.known()), 1)

    def test_paired_again_while_a_guest_who_is_not_paired_is_in_the_list(self):
        self.use("a", sees=self.A, began=True)
        self.use("a", sees=self.B, began=True)
        self.use()
        self.assertEqual(self.use("a2", sees=self.A, began=True), "a2")
        self.assertEqual(self.ask("a2", sees=self.B, began=True), (None, "ch", "another", True))

    def test_several_that_nobody_knows(self):
        """With one of them gone for a while it is clear which one is in the picture."""
        self.assertEqual(self.ask("a", "b", sees=self.A, began=True), (None, "ch", "unclear", True))
        self.assertEqual(self.ask("b", sees=self.A), (None, "ch", "unclear", True), "«a» may be the one in the picture, and gone only for a moment")
        self.assertEqual(self.ask("a", "b", sees=self.A), (None, "ch", "unclear", True))
        self.use("b", sees=self.A)
        self.later += devices.ALONE
        self.assertEqual(self.use("b", sees=self.A), "b")
        self.assertEqual(self.ask("a", sees=self.A), (None, "ch", "another", True))

    def test_it_is_unclear_only_if_there_is_more_than_one_that_it_can_be(self):
        """Otherwise the advice to turn Bluetooth off on the others leads nowhere."""
        self.use("a", sees=self.A, began=True)
        self.use("a", "b", sees=self.B, began=True)
        self.assertEqual(self.ask("a", "b", sees=self.C, began=True), (None, "ch", "another", True))

    def test_the_model_tells_which_one_is_in_the_picture(self):
        models = {"a": "iPhone14,8", "b": "iPhone17,3"}
        self.assertEqual(self.use("a", "b", sees=self.B, began=True, models=models), "b")
        self.assertEqual(self.use("a", "b", sees=self.A, began=True, models=models), "a")
        self.assertEqual(self.ask("a", sees=self.C, began=True, models=models), (None, "ch", "another", True))

    def test_a_guest_does_not_become_the_iphone_that_is_only_paired(self):
        """Its model is told a moment after the picture has begun."""
        self.use("a")
        self.assertEqual(self.use("a", sees=self.C, began=True), "a")
        self.assertEqual(self.ask("a", sees=self.C, models={"a": "iPhone14,8"}), (None, "ch", "another", True))
        self.assertEqual(self.use("a", sees=self.A, began=True, models={"a": "iPhone14,8"}), "a")
        self.assertEqual(self.names(), [("Cleo", False), ("Anna", True)])

    def test_the_person_chooses_another_one_than_the_one_in_the_picture(self):
        self.use("a", sees=self.A, began=True)
        self.use("a", "b", sees=self.B, began=True)
        anna = next(d for d in devices.known() if d["name"] == "Anna")
        devices.change(anna["id"], {"active": True, "layout": "de"})
        self.assertEqual(self.ask("a", "b", sees=self.B), (None, "de", "unwanted", True))  # so the mirroring has to end
        self.assertEqual(self.ask("a", "b"), ("a", "de", "", True))
        self.assertIsNone(self.use("b"), "it was chosen, so no other one will do")
        self.assertEqual(self.use("a", "b", sees=self.B, began=True), "b", "it begins anew, and only the person can do that")

    def test_the_person_chooses_one_that_is_away(self):
        """An iPhone that has come since then has shown its screen, so it cannot be the chosen one."""
        self.use("a", sees=self.A, began=True)
        self.use()
        self.use(sees=self.B, began=True)
        self.assertEqual(self.use("b", sees=self.B), "b")
        anna = next(d for d in devices.known() if d["name"] == "Anna")
        devices.change(anna["id"], {"active": True})
        self.assertEqual(self.ask("b", sees=self.B), (None, "ch", "unwanted", True))
        self.assertEqual(self.ask("b"), (None, "ch", "another", True))
        self.assertEqual(self.names(), [("Anna", True), ("Ben", False)])

    def test_the_address_is_for_the_radio_only(self):
        self.assertEqual(devices.address(), "")
        self.use("a", sees=self.A, began=True)
        self.assertEqual(devices.address(), "a")
        self.use(sees=self.C, began=True)  # it has not been here over Bluetooth yet
        self.assertEqual(devices.address(), "")
        self.assertEqual(devices.in_use([BLUETOOTH]).device, BLUETOOTH)
        self.assertNotIn(BLUETOOTH.rpartition("-")[2], json.dumps(devices.known()))

    def test_nobody_is_there(self):
        self.assertEqual(devices.in_use([]), (None, "ch", "", True))
        self.assertEqual(devices.known(), [])

    def test_a_list_of_an_older_version(self):
        """It did not say when an iPhone was there."""
        entry = {"id": "x", "name": "Anna", "model": "", "layout": "us", "last": time.time() - 100, "keys": {"airplay": self.A[0], "bluetooth": "a"}}
        store.save("devices.json", {"active": "x", "devices": [entry, entry | {"id": "y", "name": "", "keys": {"bluetooth": "b"}}]})
        self.assertIsNone(self.use("b"))
        self.assertIsNone(self.use("b", sees=self.A, began=True))
        self.assertEqual(self.ask("a2", sees=self.A), ("a2", "us", "", True))
        self.assertEqual(len(devices.known()), 2)

    def test_what_was_only_half_known_is_forgotten_after_a_month(self):
        """Every guest and every new pairing would leave an entry for good. Whoever is connected or in use stays."""
        self.use("a", sees=self.A, began=True)
        self.use("a", "b", sees=self.B, began=True)
        for here in "abc", "abc", "ab":
            self.use(*here)
            self.assertEqual(self.names(), [("Anna", False), ("Ben", True), ("iPhone", False)][:len(here)])
            self.later += devices.MONTH
        self.use(sees=self.C, began=True)
        self.later += devices.MONTH
        self.use()
        self.assertEqual(self.names(), [("Anna", False), ("Ben", False), ("Cleo", True)])

    def test_a_busy_file_makes_no_strangers(self):
        self.use("a", sees=self.A, began=True)
        self.use("a", "b", sees=self.B, began=True)
        with (self.home / "devices.json").open("r+b") as busy, mock.patch.object(store, "PATIENCE", 0.05):
            msvcrt.locking(busy.fileno(), msvcrt.LK_NBLCK, 1)
            with self.assertLogs(level="WARNING") as log:
                for here, sees, used in ("a", self.B, None), ("a", None, None), ("ab", self.B, "b"), ("ab", self.A, "a"):
                    with self.subTest(here, sees=sees):
                        self.assertEqual(self.ask(*here, sees=sees, began=sees == self.A)[::3], (used, False))
            busy.seek(0)
            msvcrt.locking(busy.fileno(), msvcrt.LK_UNLCK, 1)
        self.assertEqual(len(log.output), 1, "once is enough, it asks again and again")
        self.assertEqual(self.ask("a", "b", sees=self.A), ("a", "ch", "", True))
        ben = next(d for d in devices.known() if d["name"] == "Ben")
        devices.change(ben["id"], {"active": True})
        self.assertEqual(self.ask("a", "b", sees=self.A).why, "unwanted", "the picture was there before the person chose")


class Changing(Home):
    def test_keyboard_layout(self):
        d = met("airplay", "k1")
        self.assertEqual(devices.change(d["id"], {"layout": "us"})["layout"], "us")
        self.assertEqual(met("airplay", "k1")["layout"], "us")

    def test_a_new_iphone_gets_the_keyboard_of_windows(self):
        for windows, layout in (("00000407", "de"), ("0000040C", "fr"), ("00020409", "us"), ("00010416", "br"), ("00000419", "us"), ("", "us")):
            with self.subTest(windows), mock.patch.object(devices, "_keyboard", lambda windows=windows: windows):
                self.assertEqual(devices.in_use([]).layout, layout)
                d = met("airplay", f"k{windows}")
                self.assertEqual(d["layout"], layout)
                devices.forget(d["id"])

    def test_every_layout_for_windows_is_known(self):
        self.assertLessEqual({*devices._WINDOWS.values()}, {*devices.LAYOUTS})

    def test_the_layouts_are_those_of_the_keyboard(self):
        self.assertEqual(set(devices.LAYOUTS), set(keymap.LAYOUTS))

    def test_refuses_what_it_does_not_know_and_changes_nothing(self):
        d = met("airplay", "k1")
        for values in ({"layout": "xx"}, {"layout": ["us"]}, {"layout": "us", "keys": {}}, {"id": "x"}, {"active": False}):
            with self.subTest(values), self.assertRaises(PhoneError) as raised:
                devices.change(d["id"], values)
            self.assertEqual(raised.exception.code, "BAD_DEVICE")
        self.assertEqual(devices.known(), [d])
        for function in (lambda: devices.change("nobody", {}), lambda: devices.forget("nobody")):
            with self.assertRaises(PhoneError) as raised:
                function()
            self.assertEqual(raised.exception.code, "NO_DEVICE")

    def test_forgets_an_iphone_for_good(self):
        one, two = met("airplay", "k1"), met("airplay", "k2")
        devices.forget(one["id"])
        self.assertEqual([d["id"] for d in devices.known()], [two["id"]])
        self.assertNotIn("k1", (self.home / "devices.json").read_text("utf-8"))
        self.assertTrue(met("airplay", "k2")["active"], "the next one that connects is used")


class Trouble(Home):
    def test_a_damaged_file_counts_as_empty(self):
        good = {"id": "a", "name": "n", "model": "", "layout": "ch", "last": 1.0, "keys": {"airplay": "k"}}
        for content in ("{", "[]", "null", '{"devices": 5}', '{"active": "a", "devices": [5]}', '{"active": "a", "devices": [{}]}',
                        json.dumps({"active": "a", "devices": [good | {"keys": []}]}), json.dumps({"active": "a", "devices": [good | {"last": "x"}]})):
            with self.subTest(content):
                self.home.mkdir(exist_ok=True)
                (self.home / "devices.json").write_text(content, "utf-8")
                self.assertEqual((devices.known(), devices.active()), ([], None))
                self.assertTrue(met("airplay", "k1")["active"])
                self.assertEqual(len(devices.known()), 1)

    def test_a_layout_from_a_newer_version_does_not_cost_the_whole_list(self):
        entry = {"id": "a", "name": "n", "model": "", "layout": "xx", "last": 1.0, "keys": {"airplay": "k"}, "new": 5}
        store.save("devices.json", {"active": "a", "devices": [entry]})
        self.assertEqual([(d["id"], d["layout"], d["active"]) for d in devices.known()], [("a", "ch", True)])

    def test_two_programs_at_once_lose_nothing(self):
        """The Bluetooth part and the picture part both report an iPhone when it connects."""
        code = "import sys\nfrom mirrorhand import devices\nfor i in range(15): devices.in_use([], (sys.argv[1] + str(i), '', ''))"
        programs = [subprocess.Popen([sys.executable, "-c", code, name], cwd=ROOT) for name in "ab"]
        self.assertEqual([p.wait(60) for p in programs], [0, 0])
        self.assertEqual(len(devices.known()), 30)
        self.assertEqual(sum(d["active"] for d in devices.known()), 1)

    def test_an_iphone_is_usable_even_if_nothing_can_be_saved(self):
        with mock.patch("os.replace", side_effect=PermissionError), mock.patch.object(store, "PATIENCE", 0.05), self.assertLogs(level="WARNING") as log:
            use = devices.in_use(["b"], ("k1", "Zoë’s iPhone", "iPhone14,8"), time.time())
        self.assertEqual(use, ("b", "ch", "", False))
        self.assertNotIn("Zoë", str(log.output))
        self.assertEqual(devices.known(), [])
        kept = met("airplay", "k1")
        with mock.patch("os.replace", side_effect=PermissionError), mock.patch.object(store, "PATIENCE", 0.05), self.assertRaises(PermissionError):
            devices.change(kept["id"], {"layout": "us"})

    def test_a_file_that_is_only_busy_is_not_taken_for_an_empty_one(self):
        """Otherwise the next save would throw away all iPhones."""
        d = met("airplay", "k1", "Zoë’s iPhone")
        with (self.home / "devices.json").open("r+b") as busy, mock.patch.object(store, "PATIENCE", 0.05), mock.patch.object(store, "save") as save:
            msvcrt.locking(busy.fileno(), msvcrt.LK_NBLCK, 1)
            self.assertEqual(devices.known(), [])
            with self.assertLogs(level="WARNING"):
                self.assertFalse(devices.in_use([], ("k1", "Zoë’s iPhone", "")).saved)
            for action in (lambda: devices.change(d["id"], {"layout": "us"}), lambda: devices.forget(d["id"])):
                self.assertRaises(PermissionError, action)
            save.assert_not_called()
            busy.seek(0)
            msvcrt.locking(busy.fileno(), msvcrt.LK_UNLCK, 1)
        self.assertEqual(devices.known(), [d])

    def test_a_program_that_hangs_does_not_block_the_others_and_a_dead_one_frees_the_lock(self):
        code = "from mirrorhand import devices\nwith devices._locked(): print('locked', flush=True); input()"
        d = met("airplay", "k1")
        other = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (other.kill(), other.wait(), other.stdin.close(), other.stdout.close()))
        self.assertEqual(other.stdout.readline().strip(), b"locked")
        with mock.patch.object(devices, "PATIENCE", 0.1):
            with self.assertRaises(OSError):
                devices.change(d["id"], {"layout": "us"})
            with self.assertLogs(level="WARNING"):
                self.assertFalse(devices.in_use([], ("k1", "", "")).saved)
        other.kill()
        other.wait()
        self.assertEqual(devices.change(d["id"], {"layout": "us"})["layout"], "us")


if __name__ == "__main__":
    unittest.main()
