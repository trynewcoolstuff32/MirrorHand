# SPDX-License-Identifier: FSL-1.1-MIT
"""Real exe files that run a few lines of Python: the launcher that pip puts in front of its programs, the way to Python, a ZIP file."""

import io
import sys
import zipfile
from pathlib import Path

import pip._vendor.distlib as distlib


def program(file, code, python=None, console=False):
    """python: which one runs it, also as «<launcher_dir>\\...», seen from the exe. console: with one, like UxPlay, or without, like MirrorHand.exe.
    That needs a pythonw.exe: for python.exe, Windows would open a terminal."""
    python = python or str(Path(sys._base_executable).with_name("python.exe" if console else "pythonw.exe"))
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("__main__.py", code)
    launcher = Path(distlib.__file__).with_name("t64.exe" if console else "w64.exe")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(launcher.read_bytes() + f'#!"{python}"\n'.encode() + packed.getvalue())
