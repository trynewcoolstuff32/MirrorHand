# SPDX-License-Identifier: FSL-1.1-MIT
"""Runs the tests of the VS Code extension. They are written for Node, in vscode/test."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mirrorhand

NODE = shutil.which("node")


class Extension(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node is not installed, so nobody has tested the VS Code extension")
    def test_extension(self):
        limits = ["--test-timeout=120000", *(f"--test-coverage-{what}=95" for what in ("lines", "branches", "functions"))]  # so a test that hangs has a name
        done = subprocess.run(
            [NODE, "--test", "--test-force-exit", "--experimental-test-coverage", "--test-coverage-include=*.js", *limits, "test/*.test.js"],
            cwd=ROOT / "vscode", env={**os.environ, "PYTHON": sys.executable}, timeout=300,
            capture_output=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.assertEqual(done.returncode, 0, done.stdout[-6000:] + done.stderr[-2000:])

    def test_same_version_as_mirrorhand(self):
        manifest = json.loads((ROOT / "vscode/package.json").read_text("utf-8"))
        self.assertEqual(manifest["version"], mirrorhand.__version__)


if __name__ == "__main__":
    unittest.main()
