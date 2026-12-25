# SPDX-License-Identifier: FSL-1.1-MIT
"""Firewall and start with Windows, on the real firewall and the real registry, but there in a key of its own.

As an ordinary user, nobody may change the firewall: then the tests check that Windows refuses and nothing breaks. In a console with administrator
rights they add and remove real rules, for a program that does not exist.
"""

import contextlib
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
import winreg
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import airplay, clients, setup

ADMINISTRATOR = bool(ctypes.windll.shell32.IsUserAnAdmin())


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="Käse & Brot ", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.receiver = self.folder / "uxplay.exe"
        patch = mock.patch.object(airplay, "find_uxplay", return_value=self.receiver)
        patch.start()
        self.addCleanup(patch.stop)

    def patch(self, **values):
        patch = mock.patch.multiple(setup, **values)
        patch.start()
        self.addCleanup(patch.stop)


class Rules(Case):
    """What firewall() makes of the rules. They are given here, because nobody can add real ones without administrator rights."""

    def state(self, *rules, networks=setup.PRIVATE):
        programs = {"uxplay": self.receiver, "python": sys.executable, "other": self.folder / "other.exe"}
        self.patch(_read=lambda: (networks, [setup.Rule(os.path.normcase(programs[who]), allow, where) for who, allow, where in rules]))
        return setup.firewall()

    def test_open_needs_a_rule_for_both_programs(self):
        self.assertEqual(self.state(), "closed")
        self.assertEqual(self.state(("uxplay", True, setup.PRIVATE)), "closed")
        self.assertEqual(self.state(("uxplay", True, setup.PRIVATE), ("other", True, setup.PRIVATE)), "closed")
        self.assertEqual(self.state(("uxplay", True, setup.PRIVATE), ("python", True, 0x7FFFFFFF)), "open")

    def test_one_rule_that_blocks_wins(self):
        both = ("uxplay", True, setup.PRIVATE), ("python", True, setup.PRIVATE)
        self.assertEqual(self.state(*both, ("uxplay", False, setup.PRIVATE)), "blocked")
        self.assertEqual(self.state(*both, ("other", False, setup.PRIVATE)), "open")
        self.assertEqual(self.state(*both, ("uxplay", False, setup.PUBLIC)), "open")  # that one counts in other networks

    def test_a_network_marked_as_public(self):
        both = ("uxplay", True, setup.PRIVATE), ("python", True, setup.PRIVATE)
        self.assertEqual(self.state(*both, networks=setup.PUBLIC), "public")
        self.assertEqual(self.state(*both, networks=setup.PUBLIC | setup.PRIVATE), "public")  # Wi-Fi and cable at once
        self.assertEqual(self.state(*both, ("python", False, setup.PUBLIC), networks=setup.PUBLIC), "blocked")
        self.assertEqual(self.state(networks=setup.PUBLIC), "closed")


class Firewall(Case):
    def test_the_rules_of_this_pc(self):
        networks, rules = setup._read()
        self.assertTrue(0 < networks <= 7)
        self.assertTrue(any(r.allow for r in rules))
        self.assertTrue(all(r.program == os.path.normcase(r.program) for r in rules))
        self.assertEqual(setup.firewall(), "closed")

    def test_a_new_rule_says_what_it_should(self):
        rule = setup._new(self.receiver)
        self.assertEqual((rule.text(setup._TITLE), rule.text(setup._PROGRAM), rule.number(setup._PROFILES)), ("MirrorHand", str(self.receiver), setup.PRIVATE))
        self.assertEqual((rule.number(setup._DIRECTION), rule.number(setup._ACTION), rule.number(setup._PROTOCOL)), (1, 1, 256))
        self.assertEqual(rule.text(setup._SENDERS), "LocalSubnet")
        self.assertTrue(rule.number(setup._ENABLED, ctypes.c_short))

    @unittest.skipIf(ADMINISTRATOR, "an administrator may change the firewall")
    def test_somebody_who_may_not(self):
        """The object lives in another process, as it does with administrator rights. Windows reads the rule from there and only then refuses."""
        self.patch(_administrator=lambda: setup._create(setup._FIREWALL, setup._IFIREWALL, setup.ELSEWHERE))
        self.assertFalse(setup.open_firewall())
        rules = setup._administrator().object(setup._RULES)
        with self.assertRaises(PermissionError):
            rules(setup._ADD, setup._new(self.receiver))
        with self.assertRaises(OSError) as refused:
            rules(setup._ADD, setup._create(setup._RULE, setup._IRULE))  # a rule without a name
        self.assertNotIsInstance(refused.exception, PermissionError)

    def test_the_person_says_no(self):
        def no():
            raise OSError(None, "canceled", None, -2147023673)
        self.patch(_administrator=no)
        self.assertFalse(setup.open_firewall(self.receiver))

    def test_only_the_own_rules_are_replaced(self):
        """The rules are real ones, but nobody has given them to the firewall."""
        ours, other = setup._new(self.receiver), setup._new(self.folder / "other.exe")
        done = []
        rules = mock.Mock(side_effect=lambda what, rule: done.append((what, rule if isinstance(rule, str) else setup._program(rule))))
        self.patch(_administrator=lambda: mock.Mock(object=lambda _: rules), _entries=lambda _: iter([other, ours]),
                   _read=lambda: (setup.PRIVATE, [setup.Rule(setup._program(ours), False, setup.PRIVATE)]))
        setup.open_firewall(self.receiver)
        name = ours.text(setup._TITLE)
        self.assertRegex(name, f"^{setup.NAME} [0-9a-f-]{{36}}$", "Windows removes by name, and that of a stranger may be the same")
        self.assertEqual(done[0], (setup._REMOVE, name))
        self.assertEqual(sorted(done[1:]), sorted((setup._ADD, p) for p in setup._programs(self.receiver)))
        self.assertEqual(other.text(setup._TITLE), setup.NAME)

    def test_windows_understands_the_question(self):
        """An object that does not exist: Windows takes the question apart and says so, without asking the person."""
        self.patch(_FIREWALL=str(uuid.uuid4()))
        with self.assertRaises(OSError) as refused:
            setup._administrator()
        self.assertEqual(refused.exception.winerror, -2146959337)  # this class does not support administrator rights

    def test_no_question_if_there_is_nothing_to_do(self):
        self.patch(_administrator=self.fail)
        setup.close_firewall()
        both = [setup.Rule(p, True, setup.PRIVATE) for p in setup._programs(None)]
        self.patch(_read=lambda: (setup.PRIVATE, both))
        self.assertTrue(setup.open_firewall())

    @unittest.skipUnless(ADMINISTRATOR, "needs a console with administrator rights")
    def test_for_real(self):
        self.addCleanup(setup.close_firewall)
        blocks = setup._new(self.receiver)  # what Windows makes when somebody clicks Cancel
        blocks(setup._ACTION + 1, ctypes.c_long(0))
        setup._create(setup._FIREWALL, setup._IFIREWALL).object(setup._RULES)(setup._ADD, blocks)
        self.assertTrue(setup.open_firewall())
        self.assertIn(setup.firewall(), ("open", "public"))
        self.assertEqual([r.allow for r in setup._read()[1] if r.program == os.path.normcase(self.receiver)], [True])
        setup.close_firewall()
        self.assertEqual(setup.firewall(), "closed")


class Autostart(Case):
    def setUp(self):
        super().setUp()
        self.key = rf"Software\MirrorHand Test {uuid.uuid4().hex}"
        self.patch(RUN=self.key + r"\Run", SWITCHED_OFF=self.key + r"\Off")
        self.addCleanup(self.clear)

    def clear(self):
        for name in (r"\Run", r"\Off", ""):
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.key + name)

    def test_on_and_off(self):
        self.assertFalse(setup.autostart())
        setup.set_autostart(False)
        setup.set_autostart(True)
        self.assertTrue(setup.autostart())
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, setup.RUN) as key:
            self.assertEqual(winreg.QueryValueEx(key, "MirrorHand")[0], f'"{ROOT}\\MirrorHand.exe" --background')
        setup.set_autostart(False)
        self.assertFalse(setup.autostart())

    def test_turned_off_in_the_task_manager(self):
        setup.set_autostart(True)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, setup.SWITCHED_OFF) as key:
            winreg.SetValueEx(key, "MirrorHand", 0, winreg.REG_BINARY, bytes([2]) + bytes(11))
            self.assertTrue(setup.autostart())
            winreg.SetValueEx(key, "MirrorHand", 0, winreg.REG_BINARY, bytes([3]) + bytes(11))
        self.assertFalse(setup.autostart())
        setup.set_autostart(True)
        self.assertTrue(setup.autostart())


class ForTheInstaller(Case):
    def test_install(self):
        done = []
        self.patch(open_firewall=lambda: done.append("firewall"), _forget_ai_programs=lambda: done.append("removed"))
        self.assertEqual(setup.main(["firewall"]), 0)
        self.assertEqual(done, ["firewall"])
        self.patch(open_firewall=mock.Mock(side_effect=OSError))  # its service is switched off
        self.assertEqual(setup.main(["firewall"]), 0)

    def test_uninstall_takes_the_entries_out_of_the_ai_programs(self):
        """With the real settings of AI programs, in a home folder of its own."""
        places = {"USERPROFILE": "", "APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local", "MIRRORHAND_HOME": ".mirrorhand"}
        env = {name: str(self.folder / place) for name, place in places.items()} | dict.fromkeys(("CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME"), "")
        files = {
            ".mirrorhand/skills/morning/SKILL.md": "",
            ".gemini/settings.json": f'{{"mcpServers": {{"mirrorhand": {{"command": {json.dumps(sys.executable)}, "args": ["-m", "mirrorhand.mcp"',  # damaged
            ".codex/config.toml": 'model = "o9"\n',
            ".cursor/mcp.json": '{"mcpServers": {"mirrorhand": {"command": "C:/source/python.exe", "args": ["C:/source/mcp_server.py"]}}}',
            ".kiro/settings/mcp.json": '{"mcpServers": {"theirs": {"command": "x"}}}',
            ".lmstudio/mcp.json": '{"mcpServers": {"theirs": {"command": "x", "env": {"KEY": "secret"}}}}',
        }
        # Only for one folder, as «claude mcp add» does it. For clients.py, Claude Code is not connected then.
        project = {"mcpServers": {"theirs": {"command": "x"}, "mirrorhand": {"command": sys.executable, "args": ["-m", "mirrorhand.mcp"]}}, "allowedTools": []}
        for name, content in (files | {".claude.json": json.dumps({"projects": {"C:/x": project}})}).items():
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_text(content, encoding="utf-8", newline="")
        done, link = [], self.folder / ".agents/skills/morning"
        self.patch(close_firewall=lambda: done.append("firewall"))
        with mock.patch.dict(os.environ, env):
            for id in "codex", "kiro", "lmstudio":
                clients.connect(id, clients.own_command())
            source = json.loads(files[".cursor/mcp.json"])  # Claude Code can have an entry of each: this one, and ours only for one folder
            (self.folder / ".claude.json").write_text(json.dumps(source | {"projects": {"C:/x": project}}), encoding="utf-8")
            self.assertEqual(len(list((self.folder / ".mirrorhand/backup").iterdir())), 3)
            (self.folder / ".lmstudio/mcp.json").write_text(files[".lmstudio/mcp.json"], encoding="utf-8")  # the person takes the entry out by hand
            clients.share_skills("codex")
            self.assertTrue(link.is_junction())
            setup.main(["uninstall"])
            self.assertEqual({name: (self.folder / name).read_text(encoding="utf-8") for name in files}, files)
            del project["mcpServers"]["mirrorhand"]
            self.assertEqual(json.loads((self.folder / ".claude.json").read_text(encoding="utf-8")), source | {"projects": {"C:/x": project}})
            self.assertFalse(os.path.lexists(link))
            self.assertEqual(list((self.folder / ".mirrorhand/backup").iterdir()), [])  # copies of the settings of others, with their keys
            self.assertEqual(done, [])
            setup.main(["uninstall", "firewall"])
        self.assertEqual(done, ["firewall"])

    def test_uninstall_says_whether_rules_are_left(self):
        """The person has said no, or nobody was there to ask."""
        self.patch(_forget_ai_programs=lambda: None, close_firewall=lambda: None)
        for rules, code in (([], 0), ([setup.Rule(os.path.normcase(self.receiver), True, setup.PRIVATE)], setup.RULES_LEFT)):
            self.patch(_read=lambda rules=rules: (setup.PRIVATE, rules))
            self.assertEqual((setup.main(["uninstall"]), setup.main(["uninstall", "firewall"])), (code, code))

    def test_uninstall_without_uxplay(self):
        """A virus scanner has taken it, for example. The rule for python.exe has to go all the same."""
        asked, rules = [], [setup.Rule(os.path.normcase(sys.executable), True, setup.PRIVATE)]
        self.patch(_forget_ai_programs=lambda: None, _read=lambda: (setup.PRIVATE, rules), _change=asked.append)
        with mock.patch.object(airplay, "find_uxplay", side_effect=FileNotFoundError):
            self.assertEqual(setup.main(["uninstall", "firewall"]), setup.RULES_LEFT)
        self.assertEqual(asked, [{os.path.normcase(sys.executable), os.path.normcase(ROOT / "uxplay/bin/uxplay.exe")}])

    def test_uninstall_when_the_firewall_does_not_answer(self):
        """Such as when its service is switched off. Nobody knows then, so the person is told where to look."""
        self.patch(_forget_ai_programs=lambda: None, _read=mock.Mock(side_effect=OSError))
        self.assertEqual((setup.main(["uninstall"]), setup.main(["uninstall", "firewall"])), (setup.RULES_LEFT,) * 2)

    def test_as_a_program(self):
        """With a word it does not know, because the others change this PC, or Windows asks somebody."""
        done = subprocess.run([sys.executable, "-m", "mirrorhand.setup", "remove"], env=os.environ | {"PYTHONPATH": str(ROOT)}, cwd=self.folder,
                              capture_output=True, text=True)
        self.assertRegex(done.stderr, "KeyError: 'remove'")
        self.assertEqual((done.returncode, done.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
