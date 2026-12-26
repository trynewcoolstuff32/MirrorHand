# SPDX-License-Identifier: FSL-1.1-MIT
import json
import msvcrt
import os
import sys
import tempfile
import threading
import types
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import privacy, settings, store
from mirrorhand.model import PhoneError

WRONG = (  # what is asked for, what the hint says
    ({"theme": "dark"}, "there is no setting «theme», only language,"),
    ({"journal": {"on": False, "type": True}}, "there is no setting «journal.type», only on, typed"),
    ({"sound": 1}, "«sound» must be one of true, false"),
    ({"picture": 1440.0}, "«picture» must be one of 1080, 1440, 1800"),
    ({"language": "fr"}, "«language» must be one of \"auto\", \"de\", \"en\""),
    ({"language": None}, "«language» must be one of"),
    ({"idle_pause": True}, "«idle_pause» must be a whole number from 0 to 1440"),
    ({"idle_pause": -1}, "«idle_pause» must be a whole number from 0 to 1440"),
    ({"idle_end": 10}, "«idle_end» must be one of 0, 5, 15, 30"),
    ({"idle_end": False}, "«idle_end» must be one of 0, 5, 15, 30"),
    ({"brightness": 101}, "«brightness» must be a whole number from 0 to 100, or null"),
    ({"brightness": False}, "«brightness» must be"),
    ({"journal": True}, "«journal» must be an object with on, typed"),
    ({"chat": {"codex": "o4"}}, "«chat.codex» must be an object with model, effort"),
    ({"chat": {"claude": {"model": "a b"}}}, "«chat.claude.model» must be a name of at most 80 letters"),
    ({"chat": {"claude": {"model": ["a"]}}}, "«chat.claude.model» must be a name"),
    ({"approvals": {"send": "yes"}}, "«approvals.send» must be one of \"ask\", \"allow\", \"never\""),
    ({"masking": {"code": "show"}}, "«masking.code» must be one of true, false"),
    ({"shortcuts": {"home": "H"}}, "«shortcuts.home» must be a combination such as Ctrl+Shift+H"),
    ({"shortcuts": {"home": "Shift+H"}}, "«shortcuts.home» must be"),
    ({"shortcuts": {"home": "Ctrl+"}}, "«shortcuts.home» must be"),
    ({"shortcuts": {"home": "F25"}}, "«shortcuts.home» must be"),
    ({"autostart": True}, "there is no setting «autostart»"),  # only an installed MirrorHand can do that
)


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.change("PROGRAM", self.home / "MirrorHand.exe")

    def change(self, name, value, module=settings):
        patch = mock.patch.object(module, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, wishes):
        with self.assertRaises(PhoneError) as caught:
            settings.change(wishes)
        return caught.exception

    def files(self):
        return {p.name: json.loads(p.read_text("utf-8")) for p in self.home.iterdir()}

    def test_without_a_choice_the_defaults_count(self):
        found = settings.read()
        self.assertEqual(found, json.loads(json.dumps(found)))
        self.assertEqual({k: found[k] for k in ("language", "picture", "sound", "brightness", "auto_connect", "type_pin", "idle_pause", "idle_end",
                                                "notices", "media", "messages", "contacts", "journal")},
                         {"language": "auto", "picture": 1440, "sound": True, "brightness": None, "auto_connect": False, "type_pin": True, "idle_pause": 0,
                          "idle_end": 0, "notices": False, "media": True, "messages": False, "contacts": False, "journal": {"on": True, "typed": False}})
        self.assertEqual((set(found["approvals"].values()), set(found["masking"].values())), ({"ask"}, {True}))
        self.assertNotIn("autostart", found)
        self.assertEqual(self.files(), {})

    def test_only_what_is_named_changes(self):
        store.save("settings.json", {"journal": {"typed": True}, "from a newer version": 1})
        found = settings.change({"journal": {"on": False}, "sound": False, "shortcuts": {"home": "Ctrl+Alt+Shift+Space", "lock": ""}, "brightness": 30})
        self.assertEqual((found["journal"], found["sound"], found["brightness"]), ({"on": False, "typed": True}, False, 30))
        self.assertEqual((found["shortcuts"]["home"], found["shortcuts"]["lock"], found["shortcuts"]["apps"]), ("Ctrl+Alt+Shift+Space", "", "Ctrl+2"))
        self.assertEqual(self.files(), {"settings.json": {
            "journal": {"on": False, "typed": True}, "from a newer version": 1, "sound": False, "brightness": 30,
            "shortcuts": {"home": "Ctrl+Alt+Shift+Space", "lock": ""}}})
        self.assertEqual(settings.change({"brightness": None})["brightness"], None)
        self.assertEqual(settings.change({}), settings.read())

    def test_a_mistake_changes_nothing(self):
        for wishes, hint in WRONG:
            with self.subTest(wishes):
                e = self.refused({"sound": False, "approvals": {"pay": "never"}, **wishes})
                self.assertEqual(e.code, "BAD_REQUEST")
                self.assertTrue(e.detail.startswith(hint), e.detail)
        self.assertEqual(self.files(), {})

    def test_what_somebody_has_broken_by_hand_counts_as_not_set(self):
        for broken in ({"picture": "large", "journal": [], "chat": {"claude": {"model": 3, "effort": "low"}}, "sound": False}, [1], None):
            store.save("settings.json", broken)
            found = settings.read()
            self.assertEqual((found["picture"], found["journal"]), (1440, {"on": True, "typed": False}))
        store.save("settings.json", {"chat": {"claude": {"model": 3, "effort": "low"}}})
        self.assertEqual(settings.read()["chat"]["claude"], {"model": "", "effort": "low"})
        (self.home / "settings.json").write_text("{")
        self.assertFalse(settings.change({"sound": False})["sound"])

    def test_what_is_private_has_files_of_its_own(self):
        found = settings.change({"approvals": {"pay": "never"}, "masking": {"code": False, "mail": True}, "sound": False})
        may, hidden = found["approvals"], found["masking"]
        self.assertEqual((may["pay"], may["send"], hidden["code"], hidden["mail"]), ("never", "ask", False, True))
        self.assertEqual(self.files(), {"guard.json": {"pay": "never"}, "privacy.json": {"code": "show", "mail": "hide"}, "settings.json": {"sound": False}})
        self.assertEqual(privacy._hidden(), set(privacy.KINDS) - {"code"})

    def test_the_orange_frame_is_on_until_the_person_switches_it_off(self):
        self.assertIs(settings.read()["ai_frame"], True)
        self.assertIs(settings.change({"ai_frame": False})["ai_frame"], False)
        self.assertEqual(self.files(), {"settings.json": {"ai_frame": False}})
        self.assertEqual(self.refused({"ai_frame": "off"}).code, "BAD_REQUEST")

    def test_the_kinds_are_those_of_the_modules(self):
        self.assertEqual(tuple(settings.SETTINGS["masking"]), privacy.KINDS)

    @unittest.skipUnless(find_spec("mirrorhand.guard"), "this MirrorHand comes without approval")
    def test_the_kinds_are_those_that_need_approval(self):
        from mirrorhand import guard

        self.assertEqual(set(settings.SETTINGS["approvals"]), set(guard.KINDS))

    def test_a_file_that_another_program_holds_is_left_alone(self):
        self.change("PATIENCE", 0.05, store)
        settings.change({"sound": False})
        with (self.home / "settings.json").open("r+b") as file:  # as long as it is open, Windows does not let it be replaced
            e = self.refused({"picture": 1080})
            self.assertEqual((e.code, e.detail.startswith("settings.json cannot be changed: ")), ("SETTINGS_BUSY", True))
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1000)  # now it cannot even be read
            self.assertEqual(self.refused({"picture": 1080}).code, "SETTINGS_BUSY")
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1000)
        self.assertEqual(self.files(), {"settings.json": {"sound": False}})

    def test_changes_at_the_same_time_all_count(self):
        names = list(settings.SETTINGS["shortcuts"])
        work = [threading.Thread(target=settings.change, args=({"shortcuts": {name: f"F{i}"}},)) for i, name in enumerate(names, 1)]
        for w in work:
            w.start()
        for w in work:
            w.join()
        self.assertEqual(settings.read()["shortcuts"], {name: f"F{i}" for i, name in enumerate(names, 1)})

    def test_the_language_is_that_of_windows_until_the_person_chooses(self):
        for windows, spoken in (0x0807, "de"), (0x0407, "de"), (0x0409, "en"), (0x040C, "en"):
            with mock.patch.object(settings.ctypes.windll.kernel32, "GetUserDefaultUILanguage", lambda windows=windows: windows):
                self.assertEqual(settings.language(), spoken)
        for chosen in "de", "en":
            settings.change({"language": chosen})
            self.assertEqual(settings.language(), chosen)

    def test_only_an_installed_mirrorhand_starts_with_windows(self):
        """The registry of this PC is none of a test's business."""
        self.assertNotIn("autostart", settings.read())
        (self.home / "MirrorHand.exe").touch()
        setup = types.ModuleType("mirrorhand.setup")
        chosen = []
        setup.autostart, setup.set_autostart = lambda: bool(chosen and chosen[-1]), chosen.append
        with mock.patch.dict(sys.modules, {"mirrorhand.setup": setup}), mock.patch.object(sys.modules["mirrorhand"], "setup", setup, create=True):
            self.assertIs(settings.read()["autostart"], False)
            self.assertIs(settings.change({"autostart": True, "sound": False})["autostart"], True)
            self.assertIs(settings.change({"autostart": False})["autostart"], False)
            self.assertTrue(self.refused({"autostart": "yes"}).detail.startswith("«autostart» must be one of true, false"))
        self.assertEqual(chosen, [True, False])


if __name__ == "__main__":
    unittest.main()
