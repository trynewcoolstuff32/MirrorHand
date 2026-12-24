# SPDX-License-Identifier: FSL-1.1-MIT
"""The folder with settings, skills and logs, and small JSON files in it."""

import json
import os
import secrets
import time
from pathlib import Path

PATIENCE = 2.0  # s; Windows refuses to replace a file while another program reads it, and to read it while it is replaced


def home():
    """Not in AppData: programs from the Microsoft Store, such as some AI apps, see a private copy of that folder."""
    return Path(os.environ.get("MIRRORHAND_HOME") or Path.home() / ".mirrorhand")


def _patiently(action):
    end, pause = time.monotonic() + PATIENCE, 0.001
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(pause)
            pause = min(pause * 2, 0.05)


def load(name, default=None):
    """Content of a JSON file in the folder; default if it is missing or damaged. A file that is only busy is worth waiting for."""
    path = home() / name
    try:
        return json.loads(_patiently(lambda: path.read_text("utf-8")))
    except (OSError, ValueError):
        return default


def save(name, value):
    """Replaces the file in one go: a crash or a second program never leaves half a file."""
    path = home() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")
    try:
        fresh.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
        _patiently(lambda: os.replace(fresh, path))
    finally:
        fresh.unlink(missing_ok=True)
