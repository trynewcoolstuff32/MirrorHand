# SPDX-License-Identifier: FSL-1.1-MIT
"""Every rule has to find a violation and let a clean project pass. With real git folders."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import rules

SPDX = "# SPDX-License-Identifier: FSL-1.1-MIT\n"
ADR = "# 1. Title\n\nStatus: accepted\n\n## Context\n\n## Decision\n\n## Consequences\n\n## Limits\n"
CLEAN = {
    ".gitignore": "*.log\n",
    "mirrorhand/keymap.py": SPDX + "import re\n",
    "mirrorhand/link.py": SPDX + "import socket\nOFF = 'NOT_RUNNING at all'\n\n\ndef f():\n    raise SystemExit(OFF)\n",
    "tests/test_keyboards.py": SPDX,
    "tests/test_control.py": SPDX,
    "AGENTS.md": "# Agents\n\n## Error codes\n\n| Code | Meaning |\n| --- | --- |\n| `NOT_RUNNING` | off |\n",
    "README.md": "# Title\n\nSee [agents](AGENTS.md#error-codes) and [top](#title). It is source available, not open source.\n",
    "docs/adr/README.md": "[1](0001-first.md)\n",
    "docs/adr/0001-first.md": ADR,
    "pyproject.toml": "[tool.mirrorhand.coverage]\n\"mirrorhand/keymap.py\" = 95\n\"mirrorhand/link.py\" = 60\n",
}


class Rules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for name, content in CLEAN.items():
            self.write(name, content)
        self.addCleanup(setattr, rules, "COMPLEX", rules.COMPLEX)
        rules.COMPLEX = 0

    def write(self, name, content):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def add(self, name, content):
        self.write(name, (self.root / name).read_text(encoding="utf-8") + content)

    def finds(self, rule, *parts):
        bad = rule(self.root)
        self.assertTrue(bad, "no violation found")
        for part in parts:
            self.assertIn(part, "\n".join(bad))

    def test_a_clean_project_passes(self):
        for rule in rules.RULES:
            with self.subTest(rule.__name__):
                self.assertEqual(rule(self.root), [])

    def test_license_line(self):
        self.write("mirrorhand/keymap.py", "import re\n")
        self.finds(rules.license_line, "mirrorhand/keymap.py")

    def test_nothing_leaves_the_pc(self):
        for line in ("import urllib.request", "from http import client", "import requests as r"):
            with self.subTest(line):
                self.write("mirrorhand/keymap.py", SPDX + line + "\n")
                self.finds(rules.architecture, "nothing may leave the PC")

    def test_only_the_update_reaches_the_internet(self):
        self.write("mirrorhand/update.py", SPDX + "GET = 'curl.exe'\n")
        self.write("mirrorhand/share.py", SPDX + "GET = 'curl.exe'\n")
        self.finds(rules.architecture, "mirrorhand/share.py: curl.exe reaches the internet, only mirrorhand/update.py may do that")
        self.assertNotIn("mirrorhand/update.py: curl", "\n".join(rules.architecture(self.root)))

    def test_layers(self):
        self.write("mirrorhand/keymap.py", SPDX + "from mirrorhand import link\n")
        self.finds(rules.architecture, "mirrorhand/keymap.py: must not import link")
        self.write("mirrorhand/keymap.py", SPDX + "def f():\n    import socket\n")  # hidden in a function too
        self.finds(rules.architecture, "socket belongs only in mirrorhand/airplay.py")
        self.write("mirrorhand/new.py", SPDX)
        self.finds(rules.architecture, "mirrorhand/new.py: new module")

    def test_bluetooth_only_where_it_belongs(self):
        for line in ("from winrt.windows.devices.bluetooth import BluetoothAdapter", "from winrt.windows.devices import bluetooth"):
            with self.subTest(line):
                self.write("mirrorhand/keymap.py", SPDX + line + "\n")
                self.finds(rules.architecture, "belongs only in mirrorhand/bluetooth.py")

    def test_this_pc_only(self):
        self.write("mirrorhand/keymap.py", SPDX + 'HOST = "0.0.0.0"\n')
        self.finds(rules.local_only, "mirrorhand/keymap.py:2")

    def test_a_mistake_is_noted_without_its_words(self):
        for line in ("log.exception('x')", "log.error('x', exc_info=True)", "traceback.print_exc()", "log.info('%s', e)", "log.info('%s', str(e))"):
            with self.subTest(line):
                self.write("mirrorhand/keymap.py", f"{SPDX}try:\n    f()\nexcept Exception as e:\n    {line}\n")
                self.finds(rules.quiet_logs, "mirrorhand/keymap.py:5: ")
        for kind, line in (("Exception", "log.error('%s', mistake(e))"), ("Exception", "log.error('%s', type(e).__name__)"), ("OSError", "log.info('%s', e)"),
                           ("Exception", "task.exception()")):
            with self.subTest(line):
                self.write("mirrorhand/keymap.py", f"{SPDX}try:\n    f()\nexcept {kind} as e:\n    {line}\n")
                self.assertEqual(rules.quiet_logs(self.root), [])

    def test_there_may_not_be_more_exceptions(self):
        self.add("mirrorhand/keymap.py", "def f():  # noqa: C901\n    pass\n")
        self.finds(rules.complexity, "1 functions")

    def test_length(self):
        self.add("mirrorhand/keymap.py", "\n" * rules.MAX_LINES)
        self.finds(rules.size, "mirrorhand/keymap.py")

    def test_every_module_has_tests(self):
        (self.root / "tests/test_keyboards.py").unlink()
        self.finds(rules.tests_exist, "tests/test_keyboards.py is missing")

    def test_private_files(self):
        for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/settings.json", ".token", ".receiver", ".screen_state.json", "f00012.jpg", "clip.mov"):
            with self.subTest(name):
                self.write(name, "x")
                self.finds(rules.privacy, name)
                (self.root / name).unlink()
        self.write("hid.log", "x")  # ignored, so it never gets into the repository
        self.assertEqual(rules.privacy(self.root), [])

    def test_network_addresses(self):
        self.add("README.md", "Example 00:15:5d:00:00:01, time 12:30:45, checksum aa:bb:cc, 00805f9b34fb, 202612221934, commit " + "a1b2c3d4" * 5 + "\n")
        self.write("docs/random.md", "A random UUID 1f0e2d3c-4b5a-4978-8a9b-0c1d2e3f4a5b\n")
        self.assertEqual(rules.privacy(self.root), [])
        found = ["README.md: contains a network address, use one from EXAMPLE_MACS"]
        # Written in two parts, otherwise the rule would find them here.
        for real in ("02:11:22:33:44" + ":56", "A0-B1-C2-D3-E4" + "-F6", "Dev_A0_B1_C2_D3_E4" + "_F6", "xA0B1C2" + "D3E4F6", "a0b1.c2d3" + ".e4f6",
                     "1f0e2d3c-4b5a-1978-8a9b-0c1d2e" + "3f4a5b"):  # a UUID made from the address of a PC
            with self.subTest(real):
                self.write("README.md", f"Address {real}\n")
                self.assertEqual(rules.privacy(self.root), found)
                (self.root / "README.md").write_text(f"Address {real}\n", encoding="utf-16")
                self.assertEqual(rules.privacy(self.root), found)

    def test_names_with_umlauts_are_checked_too(self):
        self.write("docs/Übersicht.md", "Address 02:11:22:33:44" + ":56\n")
        self.finds(rules.privacy, "docs/Übersicht.md: contains a network address")

    def test_the_message_does_not_repeat_private_words(self):
        self.write(".git/info/private-words", "Example\n\nStreet 7\n")
        self.add("README.md", "From street 7.\n")
        bad = rules.privacy(self.root)
        self.assertEqual(bad, ["README.md: contains private word no. 2"])

    def test_error_codes(self):
        self.add("mirrorhand/link.py", "\n\ndef g(n):\n    if n:\n        return f'TOO_LONG {n}'\n    raise SystemExit('INPUT' if n else 'NO_NUMBER')\n")
        self.finds(rules.error_codes, "TOO_LONG is not", "INPUT is not", "NO_NUMBER is not")
        self.write("mirrorhand/link.py", SPDX)
        self.finds(rules.error_codes, "NOT_RUNNING no longer exists")

    def test_several_codes_in_one_line_and_answers_without_a_code(self):
        self.write("mirrorhand/link.py", SPDX + "def f(a):\n    if a:\n        return 'NONE'\n    raise SystemExit('AB_C x' if a else 'DE_F')\n")
        self.write("AGENTS.md", "## Error codes\n\n| Code | |\n| `AB_C`, `DE_F` | both |\n")
        self.assertEqual(rules.error_codes(self.root), [])
        self.write("AGENTS.md", "# without a list\n")
        self.finds(rules.error_codes, "AB_C", "DE_F")

    def test_the_code_of_a_phone_error_may_be_short(self):
        self.add("mirrorhand/link.py", "\n\ndef g(report, parts):\n    if report:\n        raise PhoneError('', report)\n"
                                       "    raise PhoneError(*parts) if parts else PhoneError('BUSY', 'a recording is running')\n")
        self.assertEqual(rules.error_codes(self.root), ["AGENTS.md: error code BUSY is not explained"])
        self.add("AGENTS.md", "| `BUSY` | wait |\n")
        self.assertEqual(rules.error_codes(self.root), [])

    def test_one_row_for_each_code(self):
        self.write("mirrorhand/link.py", SPDX + "def f():\n    raise PhoneError('BUSY', '')\n")
        self.write("AGENTS.md", "## Error codes\n\n| Code | |\n| --- | --- |\n| `BUSY` | wait |\n| `BUSY` | look |\n")
        self.assertEqual(rules.error_codes(self.root), ["AGENTS.md: `BUSY` stands twice below «Error codes»"])

    def test_every_code_that_an_ai_can_get_has_a_next_move(self):
        self.write("mirrorhand/steps.py", SPDX + "def f(a):\n    raise PhoneError('BAD_STEP' if a else 'NOT_FOUND', a)\n")
        self.assertEqual(rules.next_moves(self.root), [])  # without the file there is nothing to check
        self.write("mirrorhand/guide.py", SPDX + "MOVES = {'BAD_STEP': 1, 'NOT_RUNNING': 1, **dict.fromkeys(('GONE_CODE', 'OTHER'), 2)}\n")
        self.write("mirrorhand/desktop.py", SPDX + "def f():\n    raise PhoneError('OTHER', '')\n")  # no AI gets this one, but it may stand there
        self.assertEqual(rules.next_moves(self.root), ["mirrorhand/guide.py: error code NOT_FOUND has no next move",
                                                       "mirrorhand/guide.py: error code GONE_CODE no longer exists"])
        self.assertFalse([b for b in rules.error_codes(self.root) if "GONE_CODE" in b])

    def test_every_step_has_an_example(self):
        self.write("mirrorhand/steps.py", SPDX + "MAX = 200\nSTEPS = {\n    'home': 'home screen',\n    'tap': 'touch it',\n}\n")
        self.finds(rules.step_table, "step home is missing in the table of steps", "step tap is missing in the table of steps")
        self.add("AGENTS.md", "\n## Steps\n\n| Step | What it does |\n| --- | --- |\n| `home` | home screen |\n"
                              "| `tap 12`, `tap? Not now` | touch, as `click` did |\n")
        self.assertEqual(rules.step_table(self.root), [])
        self.add("AGENTS.md", "| `goto 1 2` | move the pointer |\n")
        self.assertEqual(rules.step_table(self.root), ["AGENTS.md: step goto no longer exists"])
        self.assertEqual(rules.error_codes(self.root), [])  # the table of codes ends at the next heading

    def test_decisions(self):
        self.write("docs/adr/0003-late.md", ADR.replace("## Limits", ""))
        self.finds(rules.decisions, "0003-late.md: «## Limits» is missing", "0003-late.md: missing in docs/adr/README.md")
        self.write("docs/adr/0003-late.md", ADR)
        self.add("docs/adr/README.md", "\n(0003-late.md) (0003-twice.md) (4-Short.md)\n")
        self.assertEqual(rules.decisions(self.root), [], "a gap is a number of another branch")
        self.write("docs/adr/0003-twice.md", ADR)
        self.write("docs/adr/4-Short.md", ADR)
        self.assertEqual(rules.decisions(self.root), ["docs/adr/0003-twice.md: docs/adr/0003-late.md has this number too",
                                                      "docs/adr/4-Short.md: a name is like 0042-what-was-decided.md"])

    def test_one_version_for_all_parts(self):
        self.write("mirrorhand/__init__.py", SPDX + '__version__ = "1.2.3"\n')
        self.write("vscode/package.json", '{\n  "version": "1.2.3"\n}\n')
        self.assertEqual(rules.versions(self.root), [])
        self.write("app/Cargo.toml", '[package]\nname = "x"\nversion = "2.0.0"\n')
        self.finds(rules.versions, "mirrorhand/__init__.py 1.2.3", "app/Cargo.toml 2.0.0")

    def test_links(self):
        self.add("README.md", "[a](gone.md) [b](AGENTS.md#nothing) [c](https://example.com/x)\n```\n[d](gone-too.md)\n```\n")
        bad = rules.links(self.root)
        self.assertEqual(len(bad), 3, bad)  # links in examples count too: people click on them

    def test_files_that_agents_are_sent_to(self):
        self.assertEqual(rules.named_files(self.root), [])
        self.add("AGENTS.md", "Run `.\\check.cmd`, change `old.py` and `installer\\build.py`, but not `~/.codex/config.toml`.\n")
        self.finds(rules.named_files, "no check.cmd", "no old.py", "no installer\\build.py")
        self.write("installer/build.py", SPDX)
        self.assertEqual(rules.named_files(self.root), ["AGENTS.md: there is no check.cmd", "AGENTS.md: there is no old.py"])

    def test_prose(self):
        for line, part in (("Good \u2014 really.", "dash"), ("From \u2013 to.", "dash"), ("Nice \U0001f680.", "emoji"),
                           ("A powerful tool.", "powerful"), ("It leverages AI.", "leverages"), ("An open source tool.", "source available"),
                           ("word " * 46 + ".", "words")):
            with self.subTest(line[:20]):
                self.write("README.md", line + "\n")
                self.finds(rules.prose, part)

    def test_prose_leaves_code_and_quotes_alone(self):
        self.write("README.md", "`a \u2014 b`\n\n```\npowerful \U0001f680\n```\n\n> simply \u2014 quoted\n\nPages 3\u20135.\n")
        self.assertEqual(rules.prose(self.root), [])

    def report(self, **percent):
        p = self.root / "cov.json"
        p.write_text(json.dumps({"files": {f"mirrorhand/{k}.py": {"summary": {"percent_covered": v}} for k, v in percent.items()}}))
        return p

    def test_coverage_must_not_fall_and_follows_upwards(self):
        self.assertEqual(rules.coverage(self.root, self.report(keymap=99, link=61)), [])
        self.assertIn("at least 95", rules.coverage(self.root, self.report(keymap=94.9, link=61))[0])
        self.assertIn("raise the value", rules.coverage(self.root, self.report(keymap=96, link=70))[0])
        self.assertEqual(rules.coverage(self.root, self.report(keymap=96, new=99)),
                         ["mirrorhand/new.py: no coverage value in pyproject.toml", "mirrorhand/link.py: not measured"])

    def test_a_call_reports_violations_with_an_exit_code(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rules.main([], self.root), 0)
            self.assertEqual(rules.main([str(self.report(keymap=10, link=60))], self.root), 1)
        self.assertIn("All project rules hold.", out.getvalue())
        self.assertIn("coverage: mirrorhand/keymap.py: coverage 10.0 %", out.getvalue())


class ThisProject(unittest.TestCase):
    def test_it_keeps_its_own_rules(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/rules.py")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "All project rules hold."))


if __name__ == "__main__":
    unittest.main()
