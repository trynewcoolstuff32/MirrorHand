# SPDX-License-Identifier: FSL-1.1-MIT
"""Folders for the iPhone. It takes only files, so each folder becomes one ZIP file at the moment it is sent. The Files app unpacks it with a tap.

    parcel = Parcel(paths)      parcel.files: these files, with a ZIP file in place of each folder
    parcel.remove()             when the iPhone has them. Does nothing if there was no folder
"""

import contextlib
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from mirrorhand.model import PhoneError
from mirrorhand.share import BLOCK, MAX_BYTES, SPARE, TYPES, clean_name

PLACE = "MirrorHand-pack-"  # the beginning of the folder for the ZIP files, in the one for temporary files
OLD = 86400  # s after which such a folder was left behind by a crash
PACKED = {*TYPES, ".zip", ".7z", ".rar", ".gz", ".pdf", ".docx", ".xlsx", ".pptx"} - {".wav"}  # packing these again takes long and saves nothing


class Parcel:
    """going_on() is called again and again while it packs. What it raises ends that, and nothing stays behind."""

    def __init__(self, paths, going_on=lambda: None):
        self.files, self._place, self._going_on = [], None, going_on
        paths = [Path(path) for path in paths]
        folders = {path: _contents(path) for path in paths if path.is_dir()}
        if folders:
            self._make_room(sum(size for things in folders.values() for _, _, size in things))
        try:
            self.files = [self._zip(path, folders[path], n) if path in folders else path for n, path in enumerate(paths)]
        except BaseException:
            self.remove()
            raise

    def remove(self):
        if self._place:
            shutil.rmtree(self._place, ignore_errors=True)  # what Safari is still loading stays until _tidy()

    def _make_room(self, size):
        if size > MAX_BYTES:
            raise PhoneError("TOO_LARGE", f"at most {MAX_BYTES >> 30} GB in a folder")
        _tidy()
        self._place = Path(tempfile.mkdtemp(prefix=PLACE))
        if size > shutil.disk_usage(self._place).free - SPARE:
            self.remove()
            raise PhoneError("TOO_LARGE", f"there is not enough space on {self._place.drive} to pack it")

    def _zip(self, folder, things, n):
        (self._place / str(n)).mkdir()  # two folders may have the same name
        file = self._place / str(n) / f"{_name(folder)}.zip"
        with zipfile.ZipFile(file, "w") as archive:
            for path, name, _ in things:
                with _readable(path):
                    info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
                    info.compress_type = zipfile.ZIP_STORED if info.is_dir() or path.suffix.lower() in PACKED else zipfile.ZIP_DEFLATED
                    if info.is_dir():
                        archive.writestr(info, b"")
                        continue
                    with open(path, "rb") as source, archive.open(info, "w") as target:
                        while block := source.read(BLOCK):
                            self._going_on()
                            target.write(block)
        return file


@contextlib.contextmanager
def _readable(path):
    """Says which file it was."""
    try:
        yield
    except OSError as e:
        raise PhoneError("FILE_NOT_READABLE", f"{path.name}: {e.strerror}") from None


def _name(folder):
    return folder.name or clean_name(folder.drive)  # a whole drive has none


def _contents(folder):
    """[(path, name in the ZIP file, size)], the folder itself first. Links are left out: they lead out of it, or around in a circle."""
    def fails(error):
        raise PhoneError("FILE_NOT_READABLE", f"{Path(error.filename).name}: {error.strerror}")

    found = []
    for place, folders, files in os.walk(folder, onerror=fails):
        place = Path(place)
        inside = Path(_name(folder), place.relative_to(folder))
        folders[:] = sorted(name for name in folders if not _is_link(place / name))
        found.append((place, _told(inside), 0))
        for name in sorted(files):
            path = place / name
            if not _is_link(path):
                with _readable(path):
                    found.append((path, _told(inside / name), path.stat().st_size))
    return found


def _is_link(path):
    return path.is_symlink() or path.is_junction()


def _told(name):
    return name.as_posix().encode("utf-8", "replace").decode()  # Windows allows half an emoji in a name, a ZIP file does not


def _tidy():
    for old in Path(tempfile.gettempdir()).glob(f"{PLACE}*"):
        if time.time() - old.stat().st_mtime > OLD:
            shutil.rmtree(old, ignore_errors=True)
