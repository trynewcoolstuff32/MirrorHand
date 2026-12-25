# SPDX-License-Identifier: FSL-1.1-MIT
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import store


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "folder with ümlaut"
        patch = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_saves_and_loads(self):
        store.save("sub/settings.json", {"name": "Zoë", "n": [1, 2]})
        self.assertEqual(store.load("sub/settings.json"), {"name": "Zoë", "n": [1, 2]})
        self.assertEqual([p.name for p in (self.home / "sub").iterdir()], ["settings.json"])

    def test_missing_or_damaged_files_give_the_default(self):
        self.assertEqual(store.load("no.json", {"a": 1}), {"a": 1})
        self.home.mkdir(parents=True)
        for content in (b"{", b"\xff\xfe\x00"):
            (self.home / "bad.json").write_bytes(content)
            self.assertEqual(store.load("bad.json", 5), 5)

    def test_a_failed_save_keeps_the_old_file_and_leaves_nothing_behind(self):
        store.save("a.json", 1)
        with mock.patch("os.replace", side_effect=PermissionError), mock.patch.object(store, "PATIENCE", 0.05), self.assertRaises(PermissionError):
            store.save("a.json", 2)
        self.assertEqual(store.load("a.json"), 1)
        self.assertEqual([p.name for p in self.home.iterdir()], ["a.json"])

    def test_a_reader_never_sees_half_a_file_and_never_an_empty_one(self):
        store.save("big.json", [-1] * 5000)
        writer = subprocess.Popen([sys.executable, "-c", "from mirrorhand import store\nfor i in range(60): store.save('big.json', [i] * 5000)"], cwd=ROOT)
        seen = set()
        while writer.poll() is None:
            value = store.load("big.json", [])
            self.assertEqual(len(value), 5000)
            seen.add(tuple(set(value)))
        self.assertEqual(writer.returncode, 0)
        self.assertTrue(all(len(s) == 1 for s in seen), seen)
        self.assertEqual(json.loads((self.home / "big.json").read_text("utf-8")), [59] * 5000)

    def test_the_folder_is_in_the_user_profile(self):
        with mock.patch.dict(os.environ):
            del os.environ["MIRRORHAND_HOME"]
            self.assertEqual(store.home(), Path.home() / ".mirrorhand")


if __name__ == "__main__":
    unittest.main()
