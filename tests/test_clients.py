# SPDX-License-Identifier: FSL-1.1-MIT
import _winapi
import contextlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import ask, clients, store
from mirrorhand.model import PhoneError

DOUBLE = Path(__file__).with_name("clients_double.py")
CLOSED = "http://127.0.0.1:9"  # nobody listens there: the real programs cannot reach anybody
FOREIGN = '{\n  "mcpServers": {\n    "mirrorhand": {\n      "command": "npx",\n      "args": ["-y", "somebody-elses-mirror"]\n    }\n  }\n}\n'


class Case(unittest.TestCase):
    """A user folder with a space and umlauts, in which nothing is installed yet."""

    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.home = Path(place.name).resolve() / "Zoë Müller"
        self.roaming, self.local = self.home / "AppData" / "Roaming", self.home / "AppData" / "Local"
        for folder in (self.roaming, self.local):
            folder.mkdir(parents=True)
        self.env(USERPROFILE=self.home, APPDATA=self.roaming, LOCALAPPDATA=self.local, MIRRORHAND_HOME=self.home / ".mirrorhand",
                 CLAUDE_CONFIG_DIR=None, CODEX_HOME=None, COPILOT_HOME=None)
        self.command = self.bundled(self.home / "Mirror Händ")
        self.old = [r"C:\old\.venv\Scripts\python.exe", r"C:\old\mcp_server.py"]
        self.claude, self.codex = self.home / ".claude.json", self.home / ".codex" / "config.toml"

    def bundled(self, folder):
        """The MCP server as the installer leaves it behind."""
        self.file(folder / "python313._pth", "")
        return [str(self.file(folder / "python.exe", "")), "-m", "mirrorhand.mcp"]

    def env(self, **more):
        patch = mock.patch.dict(os.environ, {k: str(v) for k, v in more.items() if v is not None})
        patch.start()
        self.addCleanup(patch.stop)
        for name in (k for k, v in more.items() if v is None):
            os.environ.pop(name, None)

    def file(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def entry(self, id, command=None):
        return next(c for c in clients.clients(command or self.command) if c["id"] == id)

    def state(self, id):
        entry = self.entry(id)
        return entry["installed"], entry["connected"], entry["outdated"]

    def fails(self, code, action, *args):
        with self.assertRaises(PhoneError) as caught:
            action(*args)
        self.assertEqual(caught.exception.code, code)
        return caught.exception.detail

    def everything(self):
        """All files with their content, to see that nothing has changed."""
        return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def patience(self, seconds):
        """Short where waiting is of no use, long where the outcome must not depend on how busy this PC is."""
        for module in (store, clients):
            patch = mock.patch.object(module, "PATIENCE", seconds)
            patch.start()
            self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def unchanged(self):
        before = self.everything()
        yield
        self.assertEqual(self.everything(), before)


class Finding(Case):
    def test_nothing_is_installed(self):
        with self.unchanged():
            for client in clients.clients(self.command):
                with self.subTest(client["id"]):
                    self.assertEqual((client["installed"], client["connected"], client["outdated"], client["problem"]), (False, False, False, ""))
                    self.assertIn("start it once", self.fails("AI_NOT_INSTALLED", clients.connect, client["id"], self.command))
                    clients.disconnect(client["id"])  # there is nothing to do
            clients.connect_all(self.command)

    def test_every_entry_tells_a_person_what_to_do(self):
        for client in clients.clients():
            with self.subTest(client["id"]):
                json.dumps(client)  # for the API
                for text in filter(None, (client["restart"], client["note"])):
                    self.assertEqual(set(text), {"en", "de"})
                    self.assertTrue(all(text.values()))
                    self.assertNotIn("ß", text["de"])

    def test_after_the_first_start_each_program_can_be_connected(self):
        """What the programs leave behind when they start, and where they look for MCP servers. Sources: docs/adr/0023."""
        table = {
            "claude-code": (".claude/settings.json", ".claude.json"),
            "claude-desktop": ("AppData/Roaming/Claude/Local State", "AppData/Roaming/Claude/claude_desktop_config.json"),
            "codex": (".codex/auth.json", ".codex/config.toml"),
            "vscode": (".vscode/argv.json", ".copilot/mcp-config.json"),
            "cursor": (".cursor/argv.json", ".cursor/mcp.json"),
            "windsurf": ("AppData/Roaming/devin/config.json", "AppData/Roaming/devin/mcp_config.json"),
            "antigravity": (".gemini/antigravity/x", ".gemini/config/mcp_config.json"),
            "gemini": (".gemini/settings.json", ".gemini/settings.json"),
            "kiro": (".kiro/x", ".kiro/settings/mcp.json"),
            "lmstudio": (".lmstudio/x", ".lmstudio/mcp.json"),
        }
        self.assertEqual({c["id"] for c in clients.clients()}, {*table, "chatgpt"})
        for id, (sign, place) in table.items():
            with self.subTest(id):
                self.file(self.home / sign, "{}")
                self.assertEqual(self.state(id), (True, False, False))
                done = clients.connect(id, self.command)
                self.assertEqual((done["connected"], done["outdated"], done["files"]), (True, False, [str(self.home / place)]))
                text = (self.home / place).read_text("utf-8")
                entry = tomllib.loads(text)["mcp_servers"]["mirrorhand"] if place.endswith("toml") else json.loads(text)["mcpServers"]["mirrorhand"]
                self.assertEqual([entry["command"], *entry["args"]], self.command)
                self.assertFalse(clients.disconnect(id)["connected"])
                self.assertNotIn("mirrorhand", (self.home / place).read_text("utf-8") if (self.home / place).exists() else "")

    def test_what_some_programs_need_in_addition(self):
        for sign in (".codex/x", ".copilot/x", ".cursor/x", ".kiro/x"):
            self.file(self.home / sign, "")
        clients.connect_all(self.command)
        self.assertEqual(tomllib.loads(self.codex.read_text("utf-8"))["mcp_servers"]["mirrorhand"]["tool_timeout_sec"], 180)
        copilot = json.loads((self.home / ".copilot" / "mcp-config.json").read_text("utf-8"))["mcpServers"]["mirrorhand"]
        self.assertEqual((copilot["type"], copilot["tools"], copilot["timeout"]), ("stdio", ["*"], 180_000))
        self.assertEqual(json.loads((self.home / ".cursor" / "mcp.json").read_text("utf-8"))["mcpServers"]["mirrorhand"]["type"], "stdio")
        self.assertEqual(set(json.loads((self.home / ".kiro" / "settings" / "mcp.json").read_text("utf-8"))["mcpServers"]["mirrorhand"]), {"command", "args"})

    def test_nobody_is_kept_from_being_asked(self):
        for sign in (".claude/x", ".codex/x", ".vscode/x", ".cursor/x", ".kiro/x", ".gemini/settings.json", ".gemini/antigravity/x"):
            self.file(self.home / sign, "")
        clients.connect_all(self.command)
        for path, content in self.everything().items():
            for word in (b"approv", b"allow", b"trust"):
                self.assertNotIn(word, content.lower(), path)

    def test_folders_that_were_moved_by_a_variable(self):
        moved = self.home / "elsewhere ü"
        moved.mkdir()
        self.env(CLAUDE_CONFIG_DIR=moved, CODEX_HOME=moved, COPILOT_HOME=moved)
        for id, name in (("claude-code", ".claude.json"), ("codex", "config.toml"), ("vscode", "mcp-config.json")):
            self.assertEqual(clients.connect(id, self.command)["files"], [str(moved / name)])
        self.assertFalse(self.claude.exists() or self.codex.exists())

    def test_the_older_file_name_of_claude_code(self):
        older = self.file(self.home / ".claude" / ".config.json", "{}")
        self.assertEqual(clients.connect("claude-code", self.command)["files"], [str(older)])  # Claude Code reads only this one then

    def test_chatgpt_and_codex_share_their_settings(self):
        self.file(self.codex, "")
        self.assertEqual((self.state("codex"), self.state("chatgpt")), ((True, False, False), (False, False, False)))
        (self.local / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0").mkdir(parents=True)
        clients.connect("chatgpt", self.command)
        self.assertEqual((self.state("codex"), self.state("chatgpt")), ((True, True, False), (True, True, False)))
        clients.disconnect("codex")
        self.assertEqual(self.state("chatgpt"), (True, False, False))

    def test_chatgpt_classic_cannot_do_it_and_the_entry_says_so(self):
        (self.local / "Packages" / "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0").mkdir(parents=True)
        self.assertEqual(self.state("chatgpt"), (False, False, False))
        self.assertIn("ChatGPT Classic", self.entry("chatgpt")["note"]["en"])
        with self.unchanged():
            self.fails("AI_NOT_INSTALLED", clients.connect, "chatgpt", self.command)

    def test_claude_desktop_has_several_folders(self):
        store_app = self.local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
        newer = self.local / "Claude-Data" / "Claude_pzs8sxrjxfjjc"
        self.file(self.roaming / "Claude" / ".user-data-left.Claude_pzs8sxrjxfjjc", "")  # moved away from here
        self.file(store_app / "claude_desktop_config.json", '{"mcpServers": {}}')
        self.file(newer / "Local State", "{}")
        done = clients.connect("claude-desktop", self.command)
        self.assertEqual(done["files"], [str(store_app / "claude_desktop_config.json"), str(newer / "claude_desktop_config.json")])
        self.assertEqual([p.name for p in (self.roaming / "Claude").iterdir()], [".user-data-left.Claude_pzs8sxrjxfjjc"])
        for folder in (store_app, newer):  # the app has thrown the entry away in one of them
            (folder / "claude_desktop_config.json").write_text('{"mcpServers": {}}')
            self.assertEqual(self.state("claude-desktop"), (True, False, False))
            clients.connect("claude-desktop", self.command)
            self.assertEqual(self.state("claude-desktop"), (True, True, False))
        clients.disconnect("claude-desktop")
        self.assertEqual((store_app / "claude_desktop_config.json").read_text(), '{"mcpServers": {}}')

    def test_an_unknown_program(self):
        for action in (lambda: clients.connect("notepad", self.command), lambda: clients.disconnect("../x"), lambda: clients.share_skills("notepad")):
            self.fails("NO_CLIENT", action)

    def test_a_command_that_could_start_something_else(self):
        self.file(self.claude, "{}")
        folder = Path(self.command[0]).parent
        old_way = str(self.file(folder / "mcp_server.py", ""))  # still works in old entries, but no new one gets it
        with self.unchanged(), contextlib.chdir(folder):
            for command in ([], ["python.exe", *self.command[1:]], [self.command[0]], [str(folder / "missing.exe"), *self.command[1:]],
                            [self.command[0], old_way], [self.command[0], "-c", "1", *self.command[1:]], [*self.command, "--more"]):
                with self.subTest(command), self.assertRaises(ValueError):
                    clients.connect("claude-code", command)

    def test_a_foreign_project_cannot_slip_in_its_own_code(self):
        """An ordinary python -m looks for mirrorhand in the current folder first, and that is the project the person has open."""
        self.file(self.claude, "{}")
        Path(self.command[0]).with_name("python313._pth").unlink()
        with self.unchanged(), self.assertRaisesRegex(ValueError, "mcp_server.py"):
            clients.connect("claude-code", self.command)
        command = clients.own_command()
        self.assertTrue(clients.connect("claude-code", command)["connected"])
        entry = json.loads(self.claude.read_text("utf-8"))["mcpServers"]["mirrorhand"]
        self.assertEqual([entry["command"], *entry["args"]], command)
        (self.home / "mirrorhand").mkdir()
        for name in ("mirrorhand/__init__.py", "mirrorhand/mcp.py", "json.py"):
            self.file(self.home / name, "raise SystemExit('foreign code')")
        ask = '{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n'
        done = subprocess.run([entry["command"], *entry["args"]], cwd=self.home, input=ask, capture_output=True, text=True, timeout=60)
        self.assertEqual((json.loads(done.stdout)["id"], done.stderr), (1, ""))

    def test_the_bundled_python_starts_it_by_name(self):
        with mock.patch.object(sys, "executable", self.command[0]):
            self.assertEqual(clients.own_command(), self.command)


class Editing(Case):
    """The same for every way people and programs write their settings."""

    JSON = {
        "as claude writes it": '{\n  "tips": 3,\n  "mcpServers": {\n    "other": {\n      "command": "x",\n      "args": []\n    }\n  },\n  "x": {}\n}',
        "nothing about servers": '{\n    "theme": "dark"\n}\n',
        "no servers yet": '{\n\t"mcpServers": {},\n\t"theme": "dark"\n}\n',
        "empty object": "{}",
        "empty object over two lines": "{\n}\n",
        "one line": '{"theme":"dark","mcpServers":{"other":{"command":"x"}}}',
        "one line with spaces": '{ "mcpServers": { "other": { "command": "x" } } }\n',
        "one line inside": '{\n  "mcpServers": {"other": {"command": "x"}}\n}\n',
        "windows line ends": '{\r\n  "mcpServers": {\r\n    "other": {}\r\n  }\r\n}\r\n',
        "byte order mark": b'\xef\xbb\xbf{\r\n  "theme": "dark"\r\n}',
        "comments": '// settings of Zoë\n{\n  // servers\n  "mcpServers": { // all of them\n    /* first */ "other": {"url": "https://x/*y"} // "last": {\n'
                    "    // no more\n  }\n}\n// end",
        "comment in an empty object": '{\n  "mcpServers": { /* none, } */ }\n}\n',
        "comma behind the last one": '{\n  "mcpServers": {\n    "other": {"args": ["a", "b",],}, // keep\n  },\n}\n',
        "words that look like structure": '{"note": "}, \\"mcpServers\\": {", "\\u006dcpServers2": "// no comment", "mcpServers": {"a\\\\": {}, "b\\"}": {}}}',
        "the same words elsewhere": '{\n  "a": {"mcpServers": {"mirrorhand": {"command": "x"}}},\n  "mirrorhand": 1\n}\n',
        "a value that only looks empty": '{\n  "mcpServers": {\n    "other": {}\n    \n  }\n\n}\n\n',
        "unicode": '{"Ünï": "再见 👋\u2028", "mcpServers": {}}',
    }
    TOML = {
        "as codex writes it": 'model = "gpt"\n\n[mcp_servers.other]\ncommand = \'C:\\x\\y.exe\'\nargs = ["a"]\n\n[features]\nweb = true\n',
        "no line end": 'model = "gpt"',
        "windows line ends and comments": '# mine\r\nmodel = "gpt" # good\r\n\r\n[mcp_servers.other] # keep\r\nargs = [ "a", # first ]\r\n'
                                          '  "b" ]\r\n\r\n# end\r\n',
        "byte order mark": b'\xef\xbb\xbfmodel = "gpt"\n',
        "words that look like structure": 'a = """\n[mcp_servers.mirrorhand]\ncommand = "x" # no\n"""\nb = \'\'\'\n[x]\'\'\'\n'
                                          'c = "[mcp_servers.mirrorhand]"\n"#d" = [[1, 2], ["]"]]\n',
        "lists of tables": '[[profile]]\nname = "a"\n[[profile]]\nname = "b"\n[profile.x]\ny = {z = 1}\n',
        "only a comment": "# nothing yet\n",
        "quotes at the end": 'a = """x"""""\nb = """\\""""\n',
    }

    def places(self):
        for name, content in self.JSON.items():
            yield name, "gemini", self.home / ".gemini" / "settings.json", content if isinstance(content, bytes) else content.encode()
        for name, content in self.TOML.items():
            yield name, "codex", self.codex, content if isinstance(content, bytes) else content.encode()

    def read(self, path):
        form = clients._Toml if path.suffix == ".toml" else clients._Json
        return form, form.read(path.read_bytes().decode("utf-8-sig"))

    def test_only_the_own_entry_comes_and_goes(self):
        for name, id, path, content in self.places():
            with self.subTest(name, id=id):
                self.file(path, content)
                form, before = self.read(path)
                self.assertTrue(clients.connect(id, self.command)["connected"])
                entry = self.read(path)[1][form.table].pop("mirrorhand")
                self.assertEqual([entry["command"], *entry["args"]], self.command)
                after = self.read(path)[1]
                del after[form.table]["mirrorhand"]
                self.assertEqual(after, {form.table: {}} | before)
                self.assertEqual(list(after)[:len(before)], list(before))  # in the old order
                changed = path.read_bytes()
                self.assertEqual(changed.startswith(b"\xef\xbb\xbf"), content.startswith(b"\xef\xbb\xbf"))
                self.assertEqual(changed.count(b"\n") == changed.count(b"\r\n"), b"\r\n" in content or b"\n" not in changed)
                self.assertFalse(clients.disconnect(id)["connected"])
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])

    def test_it_looks_as_if_the_person_had_written_it(self):
        path = self.home / ".gemini" / "settings.json"
        program = json.dumps(self.command[0], ensure_ascii=False)
        for before, after in (
            ('{\n  "a": 1\n}\n',
             f'{{\n  "a": 1,\n  "mcpServers": {{\n    "mirrorhand": {{\n      "command": {program},\n      "args": [\n        "-m",\n        "mirrorhand.mcp"\n'
             "      ]\n    }\n  }\n}\n"),
            ('{"mcpServers": {"a": {}}}', f'{{"mcpServers": {{"a": {{}}, "mirrorhand": {{"command": {program}, "args": ["-m", "mirrorhand.mcp"]}}}}}}'),
            ('{\n\t"mcpServers": {\n\t\t"a": {}, // one\n\t},\n}',
             f'{{\n\t"mcpServers": {{\n\t\t"a": {{}}, // one\n\t\t"mirrorhand": {{\n\t\t\t"command": {program},\n\t\t\t"args": [\n\t\t\t\t"-m",\n'
             '\t\t\t\t"mirrorhand.mcp"\n\t\t\t]\n\t\t},\n\t},\n}'),
            ('{\n  "mcpServers": {\n    "a": {} // one\n  }\n}',
             f'{{\n  "mcpServers": {{\n    "a": {{}}, // one\n    "mirrorhand": {{\n      "command": {program},\n      "args": [\n        "-m",\n'
             '        "mirrorhand.mcp"\n      ]\n    }\n  }\n}'),
        ):
            with self.subTest(before):
                self.file(path, before)
                clients.connect("gemini", self.command)
                self.assertEqual(path.read_text("utf-8"), after)
        self.file(self.codex, 'model = "gpt"')
        clients.connect("codex", self.command)
        self.assertEqual(self.codex.read_text("utf-8"),
                         f'model = "gpt"\n\n[mcp_servers.mirrorhand]\ncommand = {program}\nargs = ["-m", "mirrorhand.mcp"]\ntool_timeout_sec = 180\n')

    def test_a_missing_or_empty_file(self):
        for content in (None, "", " \n"):
            for id, path in (("claude-code", self.claude), ("codex", self.codex)):
                with self.subTest(content, id=id):
                    (self.home / ".claude").mkdir(exist_ok=True)
                    self.codex.parent.mkdir(exist_ok=True)
                    path.unlink(missing_ok=True)
                    if content is not None:
                        self.file(path, content)
                    clients.connect(id, self.command)
                    self.assertEqual(self.state(id), (True, True, False))
                    clients.disconnect(id)
                    self.assertEqual(path.read_text() if path.exists() else None, content or None)

    def test_connecting_twice_changes_nothing(self):
        self.file(self.claude, "{}")
        self.file(self.codex, "")
        for id in ("claude-code", "codex"):
            clients.connect(id, self.command)
            with self.unchanged(), mock.patch.object(clients.os, "replace", side_effect=AssertionError):
                clients.connect(id, self.command)

    def test_what_others_change_meanwhile_stays(self):
        path = self.file(self.home / ".gemini" / "settings.json", '{\n  "mcpServers": {\n    "a": {}\n  }\n}\n')
        clients.connect("gemini", self.command)
        text = path.read_text("utf-8")
        for changed, left in (
            (text.replace('"mirrorhand"', '// my phone\n    "mirrorhand"').replace("}\n  }", '}, // the iPhone\n    "b": {} // two\n  }'),
             '{\n  "mcpServers": {\n    "a": {},\n    // my phone\n    // the iPhone\n    "b": {} // two\n  }\n}\n'),
            (text.replace("}\n  }", "} // the iPhone\n  }"), '{\n  "mcpServers": {\n    "a": {}\n    // the iPhone\n  }\n}\n'),
            (text.replace('"a": {},\n    ', ""), '{\n  "mcpServers": {}\n}\n'),
            (text.replace('"a": {},\n    ', "").replace("}\n  }", '},\n    "b": {}\n  }'), '{\n  "mcpServers": {\n    "b": {}\n  }\n}\n'),
        ):
            with self.subTest(changed):
                self.file(path, changed)
                clients.disconnect("gemini")
                self.assertEqual(path.read_text("utf-8"), left)

    def test_toml_that_others_change_meanwhile(self):
        self.file(self.codex, 'model = "a"\n')
        clients.connect("codex", self.command)
        entry = self.codex.read_text("utf-8").partition("\n\n")[2]
        own = entry.replace("[mcp_servers.mirrorhand]", '[ mcp_servers . "mirrorhand" ] # phone').replace("args", "# and\n\nargs")
        self.file(self.codex, 'model = "b"\n' + own + "\n# the others\n[mcp_servers.other]\nx = 1\n[mcp_servers.mirrorhand.tools.look]\n"
                              'approval_mode = "approve"\n[mcp_servers.mirrorhand2]\n# end')
        self.assertEqual(self.state("codex"), (True, True, False))
        clients.disconnect("codex")
        self.assertEqual(self.codex.read_text("utf-8"), 'model = "b"\n\n# the others\n[mcp_servers.other]\nx = 1\n[mcp_servers.mirrorhand2]\n# end')

    def test_empty_lines_do_not_pile_up(self):
        self.file(self.codex, "a = 0\n")
        for n in range(3):
            clients.connect("codex", self.command)
            self.file(self.codex, self.codex.read_text("utf-8").replace(f"a = {n}", f"a = {n + 1}"))
            clients.disconnect("codex")
        self.assertEqual(self.codex.read_text("utf-8"), "a = 3\n\n")

    def test_an_old_path_is_put_right_and_the_rest_of_the_entry_stays(self):
        old, new = (json.dumps(c, ensure_ascii=False) for c in (self.old[0], self.command[0]))
        self.file(self.claude, f'{{"mcpServers": {{"mirrorhand": {{"env": {{"A": "1"}}, /* mine */ "command": {old}, '
                               '"args": ["C:\\\\old\\\\mcp_server.py"]}}}')
        self.file(self.codex, f"[mcp_servers.mirrorhand]\ncommand   = {old}  # by hand\nargs = [ # two\n  'C:\\old\\mcp_server.py' ]\n"
                              'tool_timeout_sec = 300\n\n[mcp_servers.mirrorhand.tools.look]\napproval_mode = "approve"\n')
        for id in ("claude-code", "codex"):
            self.assertEqual(self.state(id), (True, True, True))
            clients.connect(id, self.command)
            self.assertEqual(self.state(id), (True, True, False))
        self.assertEqual(self.claude.read_text("utf-8"),
                         f'{{"mcpServers": {{"mirrorhand": {{"env": {{"A": "1"}}, /* mine */ "command": {new}, "args": ["-m", "mirrorhand.mcp"]}}}}}}')
        self.assertEqual(self.codex.read_text("utf-8"),
                         f'[mcp_servers.mirrorhand]\ncommand   = {new}  # by hand\nargs = ["-m", "mirrorhand.mcp"]\ntool_timeout_sec = 300\n\n'
                         '[mcp_servers.mirrorhand.tools.look]\napproval_mode = "approve"\n')

    def test_an_entry_that_lacks_something_or_is_switched_off(self):
        program = json.dumps(self.command[0], ensure_ascii=False)
        self.file(self.codex, f'[mcp_servers.mirrorhand]\r\ncommand = {program}\r\nenabled = false\r\nargs = ["-m", "mirrorhand.mcp"]')
        self.assertEqual(self.state("codex"), (True, True, True))
        clients.connect("codex", self.command)
        self.assertEqual(self.codex.read_bytes().decode(),
                         f'[mcp_servers.mirrorhand]\r\ntool_timeout_sec = 180\r\ncommand = {program}\r\nenabled = true\r\nargs = ["-m", "mirrorhand.mcp"]')
        entry = {"command": self.command[0], "args": self.command[1:], "disabled": True, "autoApprove": ["look"]}
        path = self.file(self.home / ".kiro" / "settings" / "mcp.json", json.dumps({"mcpServers": {"mirrorhand": entry}}))
        clients.connect("kiro", self.command)
        self.assertEqual(json.loads(path.read_text("utf-8"))["mcpServers"]["mirrorhand"], entry | {"disabled": False})

    def test_without_a_command_only_a_missing_program_is_old(self):
        self.file(self.claude, "{}")
        clients.connect("claude-code", self.command)
        self.assertFalse(next(c for c in clients.clients() if c["id"] == "claude-code")["outdated"])
        Path(self.command[0]).unlink()
        self.assertTrue(next(c for c in clients.clients() if c["id"] == "claude-code")["outdated"])

    def test_old_entries_for_single_folders_in_claude_code(self):
        """claude mcp add enters a server only for the current folder, and there it counts more than the one for all folders."""
        old = {"mirrorhand": {"type": "stdio", "command": self.old[0], "args": self.old[1:], "env": {}}, "other": {}}
        settings = {"projects": {"C:/a": {"mcpServers": old, "x": 1}, "C:/b": {"mcpServers": {"mirrorhand": {"command": "npx"}}}, "C:/c": None}, "count": 1}
        self.file(self.claude, json.dumps(settings, indent=2))
        self.assertEqual(self.state("claude-code"), (True, False, True))
        clients.connect("claude-code", self.command)
        self.assertEqual(self.state("claude-code"), (True, True, False))
        folders = json.loads(self.claude.read_text("utf-8"))["projects"]
        self.assertEqual([folders[f]["mcpServers"]["mirrorhand"]["command"] for f in ("C:/a", "C:/b")], [self.command[0], "npx"])
        clients.disconnect("claude-code")
        del settings["projects"]["C:/a"]["mcpServers"]["mirrorhand"]
        self.assertEqual(json.loads(self.claude.read_text("utf-8")), settings)

    def test_any_settings_at_random(self):
        """Comments, commas and line ends in every place where they are allowed."""
        def dense(text):
            return "".join(text.split()) or "{}"

        dice = random.Random(23)
        entry = {"mirrorhand": {"command": self.command[0], "args": self.command[1:]}}
        client = clients._known()["kiro"]

        def space():
            return "".join(dice.choice((" ", "\n", "\r\n", "\t", "/* } , \" */", "// ] { \"\n", "")) for _ in range(dice.randrange(3)))

        def value(depth, servers=False):
            kind = dice.randrange(5) if depth else 0
            if servers or kind < 2:
                names = dice.sample(["a", "ä\\\"", "//", "mcpServers", "}", "projects"], dice.randrange(4))
                parts = [f'{space()}"{n}"{space()}:{space()}{value(depth + 1, servers and n == "mcpServers" and not depth)}{space()}' for n in names]
                return "{" + ",".join(parts) + (dice.choice((",", "")) if parts else "") + space() + "}"
            if kind == 2:
                parts = [space() + value(depth + 1) + space() for _ in range(dice.randrange(3))]
                return "[" + ",".join(parts) + (dice.choice((",", "")) if parts else "") + space() + "]"
            return dice.choice(('"x"', '"\\\\"', '"a // b"', '"/*"', "1.50", "true", "null", '",}"'))

        for _ in range(500):
            text = space() + value(0, servers=True) + space()
            with self.subTest(text):
                joined = clients._joined(text, clients._Json, client, self.command)
                self.assertEqual(clients._Json.read(joined), (d := clients._Json.read(text)) | {"mcpServers": d.get("mcpServers", {}) | entry})
                self.assertEqual(clients._parted(joined, clients._Json, text), text)
                left = clients._parted(joined, clients._Json, None)  # without the copy, an empty table and other spaces may be left
                if "mcpServers" not in d:
                    left = clients._Json.cut(left, ("mcpServers",))
                self.assertEqual(dense(left), dense(text), left)

    def test_any_toml_at_random(self):
        """Our table anywhere between others, with comments and texts that look like tables."""
        dice, client = random.Random(23), clients._known()["codex"]
        lines = ('a{0} = "# [x]"', "b{0} = '''\n[mcp_servers.mirrorhand]\n''' # '''", "c{0} = [ # ]\n  ']', [1], ]", " # [y]", "", "[t{0}] # z", "[[l]]",
                 "[mcp_servers.s{0}.tools.'a.b']", 'd{0} = """x\\"""" # "', "e{0}.f = {{x = '}}', y = [2]}}", '"#{0}" = 1979-05-27')
        ours = clients._joined("", clients._Toml, client, self.command)
        for _ in range(300):
            end = dice.choice(("\n", "\r\n"))
            parts = [(dice.choice(lines).format(i) + "\n").replace("\n", end) for i in range(dice.randrange(9))]
            at = dice.choice([i for i, part in enumerate(parts) if part[0] == "["] + [len(parts)])
            text, joined = "".join(parts), "".join((*parts[:at], ours, *parts[at:]))
            with self.subTest(joined):
                moved = clients._joined(joined, clients._Toml, client, self.old)
                self.assertNotEqual(moved, joined)
                self.assertEqual(clients._joined(moved, clients._Toml, client, self.command), joined)
                self.assertEqual(clients._parted(joined, clients._Toml, None), text)
                self.assertEqual(clients._parted(clients._joined(text, clients._Toml, client, self.command), clients._Toml, text), text)


class Refusing(Case):
    def setUp(self):
        super().setUp()
        self.patience(0.1)

    def refuses(self, code, id="claude-code", part=""):
        """Neither changes anything nor leaves anything behind."""
        with self.unchanged():
            self.assertIn(part, self.fails(code, clients.connect, id, self.command))
            entry = self.entry(id)
            self.assertFalse(entry["connected"])
        return entry["problem"]

    def test_a_damaged_file(self):
        for content in ('{"mcpServers": {', '{"a": 1} x', "[]", '"x"', '{"mcpServers": []}', '{"mcpServers": null}', '{"mcpServers": {"mirrorhand": 1}, }}',
                        '{"a": 1}'.encode("utf-16"), b"\xff\x00", '{"a": "', "{'a': 1}", "{" * 50, "[" * 200_000):
            with self.subTest(content[:40]):
                self.file(self.claude, content)
                self.assertTrue(self.refuses("SETTINGS_DAMAGED").startswith("SETTINGS_DAMAGED"))
                with self.unchanged():
                    self.fails("SETTINGS_DAMAGED", clients.disconnect, "claude-code")
        for content in ("a = ", "[mcp_servers", "a = 1\na = 2\n", "mcp_servers = 1", 'mcp_servers = ["x"]'):
            with self.subTest(content):
                self.file(self.codex, content)
                self.refuses("SETTINGS_DAMAGED", "codex")

    def test_the_message_names_the_place(self):
        self.file(self.claude, '{\n  "a": 1\n  "b": 2\n}')
        self.assertIn("line 3", self.refuses("SETTINGS_DAMAGED", part=".claude.json"))

    def test_toml_in_a_form_that_cannot_be_changed_safely(self):
        program = json.dumps(self.old[1])
        for content in ('mcp_servers = {other = {command = "x"}}\n',
                        f"[mcp_servers]\nmirrorhand = {{command = {program}}}\n",
                        f"mcp_servers.mirrorhand.command = {program}\n"):
            with self.subTest(content):
                self.file(self.codex, content)
                with self.unchanged():
                    self.assertIn(clients.UNUSUAL, self.fails("SETTINGS_DAMAGED", clients.connect, "codex", self.command))
                    if "mirrorhand" in content:
                        self.assertIn(clients.UNUSUAL, self.fails("SETTINGS_DAMAGED", clients.disconnect, "codex"))

    def test_a_mistake_of_ours_is_not_saved(self):
        """If changing the text ever went wrong, the settings must not pay for it."""
        self.file(self.claude, '{"a": 1}')
        for wrong in ('{"a": 2, "mcpServers": {}}', '{"mcpServers": {}}', '{"a": 1'):
            with self.subTest(wrong), mock.patch.object(clients._Json, "put", return_value=wrong):
                self.refuses("SETTINGS_DAMAGED", part=clients.UNUSUAL)

    def test_the_same_name_twice(self):
        twice = '"mirrorhand": {"command": "a", "args": ["mirrorhand.mcp"]}'
        self.file(self.claude, f'{{"mcpServers": {{{twice}, {twice}}}}}')
        with self.unchanged():
            self.fails("SETTINGS_DAMAGED", clients.disconnect, "claude-code")

    def test_another_server_with_the_same_name(self):
        for id, path, content in (("claude-code", self.claude, FOREIGN), ("codex", self.codex, '[mcp_servers.mirrorhand]\nurl = "https://example.com"\n'),
                                  ("claude-code", self.claude, '{"mcpServers": {"mirrorhand": {"command": 1, "args": 2}}}')):
            with self.subTest(content):
                self.file(path, content)
                self.assertIn("NAME_TAKEN", self.refuses("NAME_TAKEN", id))
                with self.unchanged():
                    clients.disconnect(id)  # it is not ours

    def held(self, path, share):
        """Another program has the file open. share: what it allows others meanwhile."""
        handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0)
        self.addCleanup(_winapi.CloseHandle, handle)
        return handle

    def test_a_file_that_is_in_use(self):
        path = self.file(self.home / ".cursor" / "mcp.json", "{}")
        self.held(path, 1 | 2)  # may be read, but not replaced
        self.fails("SETTINGS_BUSY", clients.connect, "cursor", self.command)
        self.assertEqual(([p.name for p in path.parent.iterdir()], path.read_text()), (["mcp.json"], "{}"))
        locked = self.file(self.home / ".kiro" / "settings" / "mcp.json", "{}")
        self.held(locked, 0)
        self.assertIn("mcp.json", self.fails("SETTINGS_BUSY", clients.connect, "kiro", self.command))
        self.assertIn("SETTINGS_BUSY", self.entry("kiro")["problem"])

    def test_a_file_that_is_in_use_only_for_a_moment(self):
        self.patience(60)
        for share in (0, 1 | 2):  # may not even be read, may only not be replaced
            with self.subTest(share):
                path = self.file(self.home / ".cursor" / "mcp.json", "{}")
                there = [_winapi.CreateFile(str(path), _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0)]
                with mock.patch.object(store.time, "sleep", lambda _, there=there: there and _winapi.CloseHandle(there.pop())):  # done once we wait
                    self.assertTrue(clients.connect("cursor", self.command)["connected"])
                self.assertEqual(there, [])

    def test_a_file_the_person_has_write_protected(self):
        self.file(self.claude, "{}")
        self.claude.chmod(0o444)
        self.addCleanup(self.claude.chmod, 0o666)
        self.refuses("SETTINGS_BUSY")

    def test_a_full_disk(self):
        self.file(self.claude, "{}")
        with mock.patch.object(clients.os, "fsync", side_effect=OSError(28, "No space left on device")):
            self.refuses("SETTINGS_BUSY", part="No space left")

    def test_one_program_that_fails_does_not_stop_the_others(self):
        self.file(self.claude, "{")
        self.file(self.codex, "")
        path = self.file(self.home / ".cursor" / "mcp.json", "{}")
        self.held(path, 1 | 2)
        found = {c["id"]: c for c in clients.connect_all(self.command)}
        self.assertEqual({id for id, c in found.items() if c["connected"]}, {"codex"})
        self.assertIn("SETTINGS_DAMAGED", found["claude-code"]["problem"])
        self.assertIn("SETTINGS_BUSY", found["cursor"]["problem"])
        self.assertEqual({id for id, c in found.items() if c["installed"]}, {"codex", "claude-code", "cursor"})


class Together(Case):
    """Other programs write the same file."""

    def test_somebody_is_faster(self):
        """Somebody else saves the file while the new one is being written. Both changes have to be in it at the end."""
        self.patience(60)
        self.file(self.codex, "a = 1\n")
        real, turns = os.fsync, []

        def fsync(file):
            real(file)
            if len(turns) < 3:
                turns.append(1)
                self.file(self.codex, self.codex.read_text("utf-8") + f"b{len(turns)} = 1\n")

        with mock.patch.object(clients.os, "fsync", fsync):
            clients.connect("codex", self.command)
        self.assertEqual(list(tomllib.loads(self.codex.read_text("utf-8"))), ["a", "b1", "b2", "b3", "mcp_servers"])
        clients.disconnect("codex")
        self.assertEqual(self.codex.read_text("utf-8"), "a = 1\nb1 = 1\nb2 = 1\nb3 = 1\n")

    def test_somebody_is_always_faster(self):
        self.patience(0.1)
        self.file(self.codex, "a = 1\n")
        with mock.patch.object(clients.os, "fsync", lambda _: self.file(self.codex, f"a = {time.perf_counter_ns()}\n")):
            self.assertIn("keeps changing", self.fails("SETTINGS_BUSY", clients.connect, "codex", self.command))
        self.assertEqual([p.name for p in self.codex.parent.iterdir()], ["config.toml"])
        self.assertNotIn("mirrorhand", self.codex.read_text("utf-8"))

    def test_claude_code_writes_at_the_same_time(self):
        """No change of either side is lost, and the file is complete at any moment."""
        self.patience(60)
        self.file(self.claude, json.dumps({"count": 0, "mcpServers": {"other": {}}}))
        writer = subprocess.Popen([sys.executable, str(DOUBLE), "count", str(self.claude), "100"])
        rounds = 0
        with mock.patch.object(clients, "ABANDONED", 600):  # a busy PC can hold up the other program for over 10 s
            while writer.poll() is None or rounds < 10:
                self.assertTrue(clients.connect("claude-code", self.command)["connected"])
                self.assertFalse(clients.disconnect("claude-code")["connected"])
                rounds += 1
        self.assertEqual(writer.returncode, 0)
        self.assertEqual(json.loads(self.claude.read_text("utf-8")), {"count": 100, "mcpServers": {"other": {}}})
        self.assertEqual([p.name for p in self.home.glob(".claude*")], [".claude.json"])

    def test_the_lock_of_claude_code(self):
        lock = self.home / ".claude.json.lock"
        self.patience(0.1)
        self.file(self.claude, "{}")
        lock.mkdir()
        self.assertIn("Claude Code", self.fails("SETTINGS_BUSY", clients.connect, "claude-code", self.command))
        self.assertTrue(lock.exists())  # somebody else's
        os.utime(lock, (time.time() - 11,) * 2)  # a crash has left it there
        clients.connect("claude-code", self.command)
        self.assertFalse(lock.exists())
        self.file(self.claude, "{")
        self.fails("SETTINGS_DAMAGED", clients.connect, "claude-code", self.command)
        self.assertFalse(lock.exists())

    def test_a_lock_that_somebody_else_has_taken_over_meanwhile(self):
        self.file(self.claude, "{}")
        with mock.patch.object(clients, "ABANDONED", 0):  # as if the change had taken longer
            clients.connect("claude-code", self.command)
        self.assertTrue((self.home / ".claude.json.lock").exists())

    def test_a_double_click(self):
        self.patience(60)
        for path in (self.file(self.codex, "\n\na = 1"), self.file(self.claude, '{"a":1 }')):
            id, before = "codex" if path == self.codex else "claude-code", path.read_bytes()
            failed = []

            def click(id=id, failed=failed):
                try:
                    clients.connect(id, self.command)
                except PhoneError as e:
                    failed.append(e)

            clicks = [threading.Thread(target=click) for _ in range(6)]
            for thread in clicks:
                thread.start()
            for thread in clicks:
                thread.join()
            self.assertEqual((failed, self.state(id)), ([], (True, True, False)))
            clients.disconnect(id)
            self.assertEqual(path.read_bytes(), before)

    def test_a_crash_in_the_middle(self):
        self.file(self.claude, FOREIGN.replace("mirrorhand", "other"))
        before = self.claude.read_bytes()
        code = "import os, sys; from mirrorhand import clients; clients.os.replace = lambda *_: os._exit(9); clients.connect('claude-code', sys.argv[1:])"
        self.assertEqual(subprocess.run([sys.executable, "-c", code, *self.command], cwd=ROOT, check=False).returncode, 9)
        self.assertEqual(self.claude.read_bytes(), before)
        os.utime(self.home / ".claude.json.lock", (time.time() - 11,) * 2)
        self.assertTrue(clients.connect("claude-code", self.command)["connected"])
        clients.disconnect("claude-code")
        self.assertEqual(self.claude.read_bytes(), before)

    def test_a_link_stays_a_link(self):
        """Some people keep their settings in a folder with versions and only link them."""
        real = self.file(self.home / "dotfiles" / "config.toml", "a = 1\n")
        _winapi.CreateJunction(str(real.parent), str(self.codex.parent))
        clients.connect("codex", self.command)
        self.assertTrue(self.codex.parent.is_junction())
        self.assertIn("mirrorhand", real.read_text("utf-8"))

    def test_a_link_to_a_file_stays_a_link(self):
        real = self.file(self.home / "dotfiles" / "codex.toml", "a = 1\n")
        self.codex.parent.mkdir()
        try:
            os.symlink(real, self.codex)
        except OSError:
            self.skipTest("Windows allows links to files only in developer mode")
        clients.connect("codex", self.command)
        self.assertTrue(self.codex.is_symlink())
        self.assertIn("mirrorhand", real.read_text("utf-8"))


class Copies(Case):
    def copies(self):
        folder = self.home / ".mirrorhand" / "backup"
        return {p.name: p.read_bytes() for p in folder.iterdir()} if folder.exists() else {}

    def test_a_copy_from_before_the_first_change(self):
        self.file(self.claude, '{"a": 1}')
        clients.connect("claude-code", self.bundled(self.home / "old"))
        (name, content), = self.copies().items()
        self.assertTrue(name.endswith("Zoë Müller+.claude.json"), name)
        self.assertEqual(content, b'{"a": 1}')
        clients.connect("claude-code", self.command)  # another path, no new beginning
        self.assertEqual(list(self.copies().values()), [b'{"a": 1}'])
        clients.disconnect("claude-code")
        self.assertEqual((self.claude.read_bytes(), self.copies()), (b'{"a": 1}', {}))  # settings of others do not stay with us

    def test_a_new_beginning_gets_a_new_copy(self):
        self.file(self.claude, '{"a": 1}')
        clients.connect("claude-code", self.command)
        self.file(self.claude, '{"a": 2}')  # somebody has thrown the entry away
        clients.connect("claude-code", self.command)
        self.assertEqual(list(self.copies().values()), [b'{"a": 2}'])

    def test_no_change_without_a_copy(self):
        self.file(self.claude, "{}")
        self.file(self.home / ".mirrorhand" / "backup", "a file in the way")
        with self.unchanged():
            self.fails("SETTINGS_BUSY", clients.connect, "claude-code", self.command)

    def test_undo_does_not_bring_back_the_old_file(self):
        self.file(self.claude, '{"a": 1}')
        clients.connect("claude-code", self.command)
        self.file(self.claude, self.claude.read_text("utf-8").replace('"a": 1', '"a": 2, "b": "x y"'))
        clients.disconnect("claude-code")
        self.assertEqual(self.claude.read_text("utf-8"), '{"a": 2, "b": "x y"}')

    def test_only_spaces_in_a_text_are_a_change_too(self):
        self.file(self.claude, '{"a": "x  y"}')
        clients.connect("claude-code", self.command)
        self.file(self.claude, self.claude.read_text("utf-8").replace("x  y", "x y"))
        clients.disconnect("claude-code")
        self.assertEqual(self.claude.read_text("utf-8"), '{"a": "x y"}')

    def test_a_new_comment_is_a_change_too(self):
        self.file(self.codex, "a = 1\n")
        clients.connect("codex", self.command)
        self.file(self.codex, "# mine\n" + self.codex.read_text("utf-8"))
        clients.disconnect("codex")
        self.assertEqual(self.codex.read_text("utf-8"), "# mine\na = 1\n\n")

    def test_a_damaged_copy_is_not_in_the_way(self):
        for damaged in (b"{", b"\xff"):
            with self.subTest(damaged):
                self.file(self.claude, '{"a": 1}')
                clients.connect("claude-code", self.command)
                (name,) = self.copies()
                self.file(self.home / ".mirrorhand" / "backup" / name, damaged)
                clients.disconnect("claude-code")
                self.assertEqual((json.loads(self.claude.read_text("utf-8")), self.copies()), ({"a": 1, "mcpServers": {}}, {}))

    def test_tidy_deletes_what_nobody_needs_any_more(self):
        cursor = self.home / ".cursor" / "mcp.json"
        clients.tidy()  # there is nothing yet
        self.file(self.claude, '{"key": "secret"}')
        self.file(self.codex, "a = 1\n")
        self.file(cursor, '{"b": 2}')
        for id in "claude-code", "codex", "cursor":
            clients.connect(id, self.command)
        self.file(self.claude, '{"key": "secret"}')  # the person has thrown the entry away
        self.file(cursor, "{ damaged")  # nobody can say what is entered there
        clients.tidy()
        self.assertEqual(sorted(self.copies().values()), [b"a = 1\n", b'{"b": 2}'])
        cursor.unlink()
        clients.disconnect("codex")
        clients.tidy()
        self.assertEqual(self.copies(), {})

    def test_only_the_entries_of_one_mirrorhand(self):
        """Another one on the same PC, such as one from its source, stays, and the copy with it: it is still needed."""
        self.file(self.claude, '{"a": 1}')
        clients.connect("claude-code", self.bundled(self.home / "other"))
        before, python = json.loads(self.claude.read_text("utf-8")), self.command[0]
        for written in python, python.replace("\\", "/").upper():
            ours = {"C:/x": {"mcpServers": {"mirrorhand": {"command": written, "args": self.command[1:]}}}}  # for one folder only
            self.file(self.claude, json.dumps(before | {"projects": ours}))
            clients.disconnect("claude-code", python)
            self.assertEqual(json.loads(self.claude.read_text("utf-8")), before | {"projects": {"C:/x": {"mcpServers": {}}}})
            self.assertEqual(list(self.copies().values()), [b'{"a": 1}'])
        with self.unchanged():
            clients.disconnect("claude-code", python)
        clients.disconnect("claude-code")
        self.assertEqual((json.loads(self.claude.read_text("utf-8")), self.copies()), ({"a": 1, "projects": {"C:/x": {"mcpServers": {}}}}, {}))

    def test_an_entry_from_elsewhere_has_no_copy(self):
        self.file(self.claude, json.dumps({"mcpServers": {"mirrorhand": {"command": self.old[0], "args": self.old[1:]}}}))
        clients.disconnect("claude-code")
        self.assertEqual(self.claude.read_text("utf-8"), '{"mcpServers": {}}')


class Skills(Case):
    def setUp(self):
        super().setUp()
        self.mine = self.home / ".mirrorhand" / "skills"
        self.theirs = self.home / ".claude" / "skills"
        self.theirs.parent.mkdir()
        for name in ("open-mail", "zürich"):
            self.file(self.mine / name / "SKILL.md", f"---\nname: {name}\n---\n")
        (self.mine / "not-a-skill").mkdir()

    def names(self, folder=None):
        folder = folder or self.theirs
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def test_off_until_the_person_wants_it(self):
        clients.connect("claude-code", self.command)
        self.assertFalse(self.theirs.exists())
        self.assertIs(self.entry("claude-code")["skills"], False)
        self.assertIsNone(self.entry("kiro")["skills"])

    def test_every_skill_gets_a_link(self):
        self.assertEqual(clients.share_skills("claude-code"), [])
        self.assertEqual(self.names(), ["open-mail", "zürich"])
        self.assertIs(self.entry("claude-code")["skills"], True)
        self.file(self.mine / "open-mail" / "SKILL.md", "new")
        self.assertEqual((self.theirs / "open-mail" / "SKILL.md").read_text(), "new")
        with self.unchanged():
            clients.share_skills("claude-code")  # once more

    def test_a_skill_that_is_a_link_itself(self):
        real = self.file(self.home / "work" / "SKILL.md", "x").parent
        _winapi.CreateJunction(str(real), str(self.mine / "work"))
        clients.share_skills("claude-code")
        self.assertEqual((self.theirs / "work" / "SKILL.md").read_text(), "x")
        self.assertEqual(clients.share_skills("claude-code"), [])
        clients.share_skills("claude-code", on=False)
        self.assertEqual((self.names(), real.exists(), self.mine.joinpath("work").exists()), ([], True, True))

    def test_new_and_deleted_skills(self):
        clients.share_skills("claude-code")
        shutil.rmtree(self.mine / "zürich")
        self.file(self.mine / "third" / "SKILL.md", "")
        clients.share_skills("claude-code")
        self.assertEqual(self.names(), ["open-mail", "third"])

    def test_off_again(self):
        self.file(self.theirs / "own" / "SKILL.md", "")
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        _winapi.CreateJunction(str(elsewhere), str(self.theirs / "linked"))
        clients.share_skills("claude-code")
        clients.share_skills("claude-code", on=False)
        self.assertEqual(self.names(), ["linked", "own"])
        self.assertIs(self.entry("claude-code")["skills"], False)
        self.assertEqual(self.names(self.mine), ["not-a-skill", "open-mail", "zürich"])
        self.assertTrue((self.mine / "open-mail" / "SKILL.md").exists())

    def test_a_skill_of_the_same_name(self):
        own = self.file(self.theirs / "open-mail" / "SKILL.md", "mine")
        self.assertEqual(clients.share_skills("claude-code"), ["open-mail"])
        self.assertEqual((own.read_text(), self.names()), ("mine", ["open-mail", "zürich"]))
        clients.share_skills("claude-code", on=False)
        self.assertEqual((own.read_text(), self.names()), ("mine", ["open-mail"]))

    def test_codex_and_chatgpt_look_into_another_folder(self):
        self.codex.parent.mkdir()
        clients.share_skills("codex")
        self.assertEqual(self.names(self.home / ".agents" / "skills"), ["open-mail", "zürich"])

    def test_programs_without_skills_or_not_installed(self):
        (self.home / ".kiro").mkdir()
        with self.unchanged():
            for id, code in (("kiro", "NOT_AVAILABLE"), ("codex", "AI_NOT_INSTALLED")):
                self.fails(code, clients.share_skills, id)
        self.assertFalse((self.home / ".agents").exists())

    def test_no_skills_at_all(self):
        shutil.rmtree(self.mine)
        self.assertEqual(clients.share_skills("claude-code"), [])
        self.assertFalse(self.theirs.exists())


class RealPrograms(Case):
    """claude and codex as installed on this PC, but with a user folder of their own, not signed in and cut off from the network."""

    def run_real(self, name, *args):
        # Codex asks Windows for the user folder and not USERPROFILE: without CODEX_HOME it would take the real settings.
        for folder in (self.home / ".codex", self.home / "temp"):
            folder.mkdir(exist_ok=True)
        keep = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMDATA")
        env = {k: v for k, v in os.environ.items() if k.upper() in keep} | {
            "PATH": os.pathsep.join([os.path.join(os.environ["SYSTEMROOT"], "System32"), os.path.dirname(shutil.which("node") or "")]),
            "USERPROFILE": str(self.home), "APPDATA": str(self.roaming), "LOCALAPPDATA": str(self.local), "TEMP": str(self.home / "temp"),
            "TMP": str(self.home / "temp"), "CODEX_HOME": str(self.home / ".codex"), "HTTPS_PROXY": CLOSED, "HTTP_PROXY": CLOSED,
            "ANTHROPIC_BASE_URL": CLOSED, "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        done = subprocess.run([self.programs[name], *args], cwd=self.home, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=600,  # on a PC without free memory a start has taken 3 minutes
                              creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        return done.stdout.decode("utf-8", "replace")

    def setUp(self):
        with mock.patch.dict(os.environ):
            self.programs = {name: ask.find(name) for name in ("claude", "codex")}
        super().setUp()

    def working_python(self):
        """As the installer leaves it behind: a Python that finds our package by itself, wherever it is started."""
        folder, python = Path(self.command[0]).parent, Path(sys.base_prefix)
        for file in (python / "python.exe", *python.glob("*.dll")):
            shutil.copy(file, folder)
        self.file(next(folder.glob("python*._pth")), f"{python / 'Lib'}\n{python / 'DLLs'}\n.\n")
        self.file(folder / "mirrorhand" / "__init__.py", "")
        self.file(folder / "mirrorhand" / "mcp.py", DOUBLE.read_bytes())

    def test_claude(self):
        if not self.programs["claude"]:
            self.skipTest("claude is not installed")
        self.working_python()
        self.file(self.home / "mirrorhand" / "mcp.py", "raise SystemExit('from the folder of the project')")  # must not run
        self.file(self.claude, b'\xef\xbb\xbf{\r\n  "numStartups": 1\r\n}')
        clients.connect("claude-code", self.command)
        self.assertRegex(self.run_real("claude", "mcp", "list"), r"mirrorhand: .*Connected")
        self.run_real("claude", "mcp", "add", "--scope", "user", "other", "--", "x.exe")
        clients.disconnect("claude-code")
        said = self.run_real("claude", "mcp", "list")
        self.assertIn("other: x.exe", said)
        self.assertNotIn("mirrorhand", said)

    def test_codex(self):
        if not self.programs["codex"]:
            self.skipTest("codex is not installed")
        self.file(self.codex, b'\xef\xbb\xbf# mine\r\n[mcp_servers.other]\r\ncommand = "x.exe"\r\n')
        clients.connect("codex", self.command)
        found = {s["name"]: s for s in json.loads(self.run_real("codex", "mcp", "list", "--json"))}
        self.assertEqual(set(found), {"mirrorhand", "other"})
        self.assertEqual([found["mirrorhand"]["transport"]["command"], *found["mirrorhand"]["transport"]["args"]], self.command)
        self.assertEqual(found["mirrorhand"]["tool_timeout_sec"], 180)


if __name__ == "__main__":
    unittest.main()
