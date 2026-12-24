# SPDX-License-Identifier: FSL-1.1-MIT
"""Real folders become real ZIP files."""

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from collections import namedtuple
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand import pack
from mirrorhand.model import PhoneError
from mirrorhand.pack import Parcel

Usage = namedtuple("Usage", "total used free")


class Packing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home, self.temp = Path(tmp.name) / "home", Path(tmp.name) / "temp"
        self.home.mkdir(), self.temp.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.temp))
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name, content=b"content"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def fails(self, code, *paths, **more):
        with self.assertRaises(PhoneError) as e:
            Parcel(paths, **more)
        self.assertEqual((e.exception.code, [*self.temp.iterdir()]), (code, []))  # nothing stays behind
        return e.exception.detail

    def test_a_folder_becomes_one_file(self):
        text, photo = "äöü ".encode() * 5000, os.urandom(300_000)
        self.file("Ferien/Notizen.txt", text), self.file("Ferien/Tag 1/Bild 🙂.JPG", photo), (self.home / "Ferien/leer").mkdir()
        parcel = Parcel([str(self.home / "Ferien")])
        file, = parcel.files
        self.assertEqual(file.name, "Ferien.zip")
        with zipfile.ZipFile(file) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), ["Ferien/", "Ferien/Notizen.txt", "Ferien/Tag 1/", "Ferien/Tag 1/Bild 🙂.JPG", "Ferien/leer/"])
            self.assertEqual((archive.read("Ferien/Notizen.txt"), archive.read("Ferien/Tag 1/Bild 🙂.JPG")), (text, photo))
            self.assertLess(archive.getinfo("Ferien/Notizen.txt").compress_size, 1000)
            self.assertEqual(archive.getinfo("Ferien/Tag 1/Bild 🙂.JPG").compress_type, zipfile.ZIP_STORED)
        self.assertTrue((self.home / "Ferien/Notizen.txt").exists())
        parcel.remove()
        self.assertEqual([*self.temp.iterdir()], [])

    def test_windows_can_unpack_it(self):
        self.file("Grüsse/Ünï.txt", b"hello")
        archive, = Parcel([self.home / "Grüsse"]).files
        subprocess.run([Path(os.environ["SYSTEMROOT"]) / "System32/tar.exe", "-xf", archive, "-C", self.temp], check=True, timeout=60)
        self.assertEqual((self.temp / "Grüsse/Ünï.txt").read_bytes(), b"hello")

    def test_files_stay_what_they_are(self):
        file = self.file("a.txt")
        parcel = Parcel([str(file), str(self.home / "gone.txt")])  # what is gone is said by the one who reads it
        self.assertEqual((parcel.files, [*self.temp.iterdir()]), ([file, self.home / "gone.txt"], []))
        parcel.remove()
        self.assertTrue(file.exists())

    def test_the_order_stays_and_two_of_the_same_name_do_not_meet(self):
        self.file("1/Fotos/a.txt", b"one"), self.file("2/Fotos/a.txt", b"two")
        paths = [self.home / "1/Fotos", self.file("b.txt"), self.home / "2/Fotos"]
        files = Parcel(paths).files
        self.assertEqual([f.name for f in files], ["Fotos.zip", "b.txt", "Fotos.zip"])
        self.assertEqual([zipfile.ZipFile(f).read("Fotos/a.txt") for f in (files[0], files[2])], [b"one", b"two"])

    def test_links_are_left_out(self):
        self.file("secret/key.txt"), self.file("Projekt/a.txt")
        for link, target in ("Projekt/out", "secret"), ("Projekt/round", "Projekt"):
            subprocess.run(["cmd", "/c", "mklink", "/J", self.home / link, self.home / target], check=True, capture_output=True, timeout=60)
        self.assertEqual(zipfile.ZipFile(Parcel([self.home / "Projekt"]).files[0]).namelist(), ["Projekt/", "Projekt/a.txt"])

    def test_the_same_limit_as_for_files(self):
        self.file("x/a.bin", b"1" * 600), self.file("y/b.bin", b"1" * 600)
        with mock.patch.object(pack, "MAX_BYTES", 1000):
            self.fails("TOO_LARGE", self.home / "x", self.home / "y")
            self.assertEqual(len(Parcel([self.home / "x"]).files), 1)

    def test_a_full_disk(self):
        self.file("x/a.bin", b"1" * 600)
        with mock.patch.object(shutil, "disk_usage", return_value=Usage(0, 0, pack.SPARE + 500)):
            self.assertIn("space", self.fails("TOO_LARGE", self.home / "x"))

    def test_what_cannot_be_read(self):
        """Nothing goes without it: they would believe that all of it is on the iPhone."""
        file, scandir = self.file("x/y/locked.txt"), os.scandir
        handle = ctypes.windll.kernel32.CreateFileW(str(file), 0x80000000, 0, None, 3, 0, None)  # another program has it for itself
        self.assertEqual(self.fails("FILE_NOT_READABLE", self.home / "x"), "locked.txt: Permission denied")
        ctypes.windll.kernel32.CloseHandle(handle)

        def refused(path):
            if Path(path).name == "y":
                raise PermissionError(13, "Permission denied", str(path))
            return scandir(path)

        with mock.patch.object(os, "scandir", refused):
            self.assertEqual(self.fails("FILE_NOT_READABLE", self.home / "x"), "y: Permission denied")
        self.assertEqual(len(Parcel([self.home / "x"]).files), 1)

    def test_cancelled_in_the_middle(self):
        def stop():
            raise PhoneError("STOPPED", "")

        self.file("x/a.bin")
        self.fails("STOPPED", self.home / "x", going_on=stop)

    def test_a_whole_drive_has_a_name_too(self):
        self.assertEqual([pack._name(Path(p)) for p in ("D:\\", r"\\server\Musik\\", r"C:\a\b")], ["D_", "Musik", "b"])

    def test_names_that_a_zip_file_cannot_have(self):
        self.assertEqual(pack._told(Path("half \ud83d.txt")), "half ?.txt")

    def test_what_a_crash_has_left_behind(self):
        old, new, other = (self.temp / name for name in (f"{pack.PLACE}old", f"{pack.PLACE}new", "else"))
        for folder in old, new, other:
            folder.mkdir()
        for folder in old, other:
            os.utime(folder, (time.time() - 2 * pack.OLD,) * 2)
        self.file("x/a.txt")
        Parcel([self.home / "x"]).remove()
        self.assertEqual({p.name for p in self.temp.iterdir()}, {new.name, other.name})


if __name__ == "__main__":
    unittest.main()
