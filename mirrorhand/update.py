# SPDX-License-Identifier: FSL-1.1-MIT
"""Looks for a new version on GitHub, fetches it and starts its installer. Only when the person presses the button, never by itself.

    release = look()                   Release(version, size, sha256), or None if there is nothing newer
    file = fetch(release, progress)    progress(0.0 to 1.0) comes about ten times per second; an exception from it stops the download
    start(file, release)               the installer ends MirrorHand, replaces it and starts it again

Next to each installer lies a small text: a line with its version, size and SHA-256, and a signature of that line. Without the right
signature nothing is fetched, without the right SHA-256 nothing is started. The key belongs to the owner alone: whoever takes over the
GitHub account cannot publish an update with it. Reasons: docs/adr/0021-installer.md

This is the only module that reaches the internet.
"""

import base64
import binascii
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from collections import namedtuple

from mirrorhand import __version__, store
from mirrorhand.model import PhoneError

SITE = "https://github.com/trynewcoolstuff32/MirrorHand/releases"
# The public part (RSA, 3072 bits, exponent 65537) of the key that installer/sign.ps1 signs with
KEY = ("s085Ha3h5luWcWMyZgqACj4pedN7poUtXUwuYpxkf058dFk7Uz6xRx3bRCQPdSPLn4mnLAifzXrRt0NCildiDLtOiqp3U8JlNdWQw5Nm5w4U+RhOyRBTqhP7+jQpJTpI"
       "JEgmyHOuqP+2nkJ7EgspRLrrDK+gWEn+e9WSHtnFuds7BuVjGL76f1UI4GNeeEJj1RczQg3Em16ko/1cEHwXJbZLxYYyuA0glMZl6KpstgbdaqpFfQSWhhsnBDnnQPAk"
       "BvGKCOUkdvlvn12Fz3WtarMEOnz8VxdKLM+kDgP6AFEhMGgysm/hTXLdxiMHLoW6ZeF2x273OoPRzyKbuHGNjbzzkIJu4o8G4UxhQsnQKH7EhW+FhZ3Wcza7wnz6+Q2I"
       "cG8XO1arD+C3hEZV2Gzlr2gSqs/dRua8htyaA+YctMTDv6hiLQJ+WMlIAh+D6RTjWRHuHJwWOUBEIyZ0Vm+snkO04pXbXMDWUBEKA/tBD9I/Zu3lcG5quD9MhF0qJYDd")
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")  # says that a SHA-256 follows, from RFC 8017
BREAK_AWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB

Release = namedtuple("Release", "version size sha256")


def _load(url, file, limit, progress=lambda part: None):
    """Fetches url into file and returns the HTTP status. The curl of Windows does it: a new Windows gets the certificates it needs only when one of
    its own programs asks for them, and Python does not find them until then."""
    ways = f"={url.split(':')[0]}"  # an https address never leads to anything else
    command = [rf"{os.environ['SYSTEMROOT']}\System32\curl.exe", "--disable",  # first: leaves out the settings that the person has for curl
               "--silent", "--fail", "--location", "--max-redirs", "5", "--proto", ways, "--connect-timeout", "15", "--speed-limit", "1000",
               "--speed-time", "30", "--max-filesize", str(limit), "--write-out", "%{http_code}", "--output", str(file), url]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as curl:
        try:
            while curl.poll() is None:
                time.sleep(0.1)
                progress(min(1.0, file.stat().st_size / limit) if file.exists() else 0.0)
        finally:
            curl.kill()
        status = int(curl.stdout.read() or 0)
    if curl.returncode and status != 404:
        raise PhoneError("UPDATE_FAILED", "no connection to GitHub, or it broke off. Try again later")
    return status


def _signed(line, signature):
    """RSASSA-PKCS1-v1_5 of RFC 8017. It compares the whole block instead of taking it apart, so nothing can hide in it."""
    key = int.from_bytes(base64.b64decode(KEY))
    size = (key.bit_length() + 7) // 8
    block = b"\x00\x01" + b"\xff" * (size - 54) + b"\x00" + SHA256 + hashlib.sha256(line).digest()
    return len(signature) == size and pow(int.from_bytes(signature), 65537, key) == int.from_bytes(block)


def _read(note):
    line, _, signature = note.partition(b"\n")
    try:
        good = _signed(line, base64.b64decode(signature.strip(), validate=True))
    except binascii.Error:
        good = False
    said = re.fullmatch(rb"MirrorHand (\d+\.\d+\.\d+) (\d{1,10}) ([0-9a-f]{64})", line)
    if not good or not said:
        raise PhoneError("UPDATE_REFUSED", "what GitHub offers is not signed with the key of MirrorHand")
    return Release(said[1].decode(), int(said[2]), said[3].decode())


def _folder():
    return store.home() / "update"


def look(site=SITE):
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    note = folder / "latest.sig"
    note.unlink(missing_ok=True)
    try:
        if _load(f"{site}/latest/download/MirrorHand-Setup.sig", note, 2000) == 404:
            return None  # nothing published yet
        release = _read(note.read_bytes())
    finally:
        note.unlink(missing_ok=True)
    return release if _number(release.version) > _number(__version__) else None


def _number(version):
    return tuple(map(int, version.split(".")))


def _check(file, release):
    """Deletes a file that is not the signed one."""
    with file.open("rb") as content:
        right = hashlib.file_digest(content, "sha256").hexdigest() == release.sha256
    if not right:
        file.unlink()
        raise PhoneError("UPDATE_REFUSED", "the downloaded file is damaged or was changed. Try again")


def fetch(release, progress=lambda part: None, site=SITE):
    file = _folder() / f"MirrorHand-Setup-{release.version}.exe"
    clean(patience=0)
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        _load(f"{site}/download/v{release.version}/{file.name}", file, release.size, progress)
        _check(file, release)
    except BaseException:
        file.unlink(missing_ok=True)
        raise
    return file


def start(file, release):
    _check(file, release)
    # The installer ends MirrorHand together with everything that belongs to it, so it must not belong to it. And a program keeps its working
    # folder from being replaced.
    try:
        subprocess.Popen([file, "/SILENT", "/NORESTART"], cwd=file.parent.parent, creationflags=BREAK_AWAY | subprocess.DETACHED_PROCESS)
    except OSError as error:
        raise PhoneError("UPDATE_FAILED", f"Windows did not start the installer: {error}. Start it yourself: {file}") from error


def clean(patience=300):
    """Deletes the installer, which waits for the end of its own process. The new version calls this at the end of its installation."""
    end = time.monotonic() + patience
    while _folder().exists():
        shutil.rmtree(_folder(), ignore_errors=True)
        if time.monotonic() > end:
            break
        time.sleep(0.2)


if __name__ == "__main__" and sys.argv[1:] == ["clean"]:
    clean()
