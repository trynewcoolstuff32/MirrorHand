# SPDX-License-Identifier: FSL-1.1-MIT
"""MirrorHand as a process of its own, all of it real except the hardware: a pretended Bluetooth, and ping in place of UxPlay.

As a program it is «python -m mirrorhand» with these two parts exchanged, so no test ever shows this PC to a real iPhone. What the
iPhone would get stands in radio.txt in the home folder, the number of the receiver's process in receiver.txt. While a file with one
of these names lies there, Bluetooth is turned «off», ends «half»-way through its start, never ends it («stuck»), «one» or the «other» iPhone
is away, none knows the touch screen («no touch»), or the radio breaks: «mistake», «broken», «interrupt». shown.txt names the iPhone whose picture
is there. With «PIN» there, an iPhone asks for the PIN and gets no picture.
The local API and the notifications have tests of their own, so here only stands in api.txt when the first was started and stopped.
"""

import asyncio
import contextlib
import ctypes
import functools
import os
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import airplay, bluetooth, devices, pin, service, store
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError

# In place of UxPlay. It prints and sends what that one does while the iPhone named in the file mirrors its screen.
UXPLAY = r"""
import struct, sys, time
from pathlib import Path
pipe, file = sys.argv[1], Path(sys.argv[2])
def packet(kind, data): return struct.pack(">BBBBHI", 1, 0, 1, 0, kind, len(data)) + bytes(52) + data
def wanted():
    while True:
        try: return file.read_text("ascii") if file.exists() else ""
        except PermissionError: time.sleep(0.01)  # it is just being replaced
out, before = None, wanted()  # started again, it waits until an iPhone comes anew
with open(file.with_name("waits.txt"), "a") as f: print("waits", file=f)
try:
    while True:
        if (now := wanted()) != before:
            before = now
            if out:
                out.close()
                out = print("raop_rtp_mirror stopping", flush=True)
            if now == "PIN":
                print('Accepted IPv4 client on socket 8, port 1\n*** CLIENT MUST NOW ENTER PIN = "0000" AS AIRPLAY PASSWORD', flush=True)
            elif now:
                print(f"connection request from {now} (iPhone14,8) with deviceID = {now}", flush=True)
                out = open(rf"\\.\pipe\{pipe}", "wb", buffering=0)
                out.write(packet(2, b"video/x-raw, format=(string)BGRx, width=(int)20, height=(int)40\0"))
        if out:
            out.write(packet(1, bytes(3200)))
        time.sleep(0.03)
except KeyboardInterrupt:
    pass
"""
PATIENCE = 60.0  # s; a process takes half a second to start, on a PC under full load twenty


class Radio:
    """In place of bluetooth.Bluetooth. An iPhone connects as soon as it can see this PC. «The other» one is there only if a test says so."""

    def __init__(self, on_change):
        self.on_change, self.loop = on_change, asyncio.get_running_loop()
        self.on, self.seen, self.iphones, self.mine, self.models = False, False, [], None, {}

    @staticmethod
    def note(*words, file="radio.txt"):
        with open(store.home() / file, "a", encoding="ascii") as out:
            print(*words, file=out)

    @staticmethod
    def is_(state):
        return (store.home() / state).exists()

    def works(self):
        if self.is_("mistake"):
            raise RuntimeError("a mistake in the radio")
        if self.is_("broken"):
            raise OSError(5, "the radio does not answer")
        if self.is_("interrupt"):
            raise KeyboardInterrupt
        return self.on and not self.is_("off")

    def watch(self):
        if self.seen:
            self.look()

    async def create(self):
        if self.is_("off"):
            raise PhoneError("BLUETOOTH_OFF", "this PC has no Bluetooth, or it is turned off")
        self.on = True
        if self.is_("stuck"):
            await asyncio.Event().wait()
        if self.is_("half"):
            raise PhoneError("BLUETOOTH_REFUSED", "service 1812: error 1")

    def advertise(self):
        self.note("visible")
        self.seen = True
        self.loop.call_later(0.02, self.look)

    def look(self):
        """Who is there now, and in the order they came."""
        now = [i for i in ("one", "other") if self.seen and not self.is_(f"{i} away")]
        now = [i for i in self.iphones if i in now] + [i for i in now if i not in self.iphones]
        if now != self.iphones:
            self.iphones = now
            self.on_change()

    def here(self):
        return self.iphones

    def device(self):
        return self.mine if self.mine in self.iphones else None

    def touch(self):
        return bool(self.device()) and not self.is_("no touch")

    def use(self, device):
        self.mine = device
        self.note(device, file="use.txt")

    async def send(self, kind, data):
        if not self.device():
            raise PhoneError("NO_BLUETOOTH", "nobody is in use")
        self.note(kind, bytes(data).hex(), file="radio.txt" if self.mine == "one" else "other.txt")

    def status(self):
        return {"keyboard": len(self.iphones)}

    def stop(self):
        if self.on:
            self.note("gone")
        self.on = self.seen = False
        self.look()


class Api:
    """In place of service.Backend."""

    problem = ""

    def start(self):
        Radio.note("started", file="api.txt")

    def stop(self):
        Radio.note("stopped", file="api.txt")


class Listeners:
    """In place of service.listeners: an iPhone that says nothing."""

    problem = None

    def __new__(cls, device, *told):
        silent = super().__new__(cls)
        return silent, silent, silent

    async def watch(self):
        await asyncio.Event().wait()


class Running:
    """The process and the place where it lives: a port, a folder and a shared memory of its own. Nothing of it is left after close()."""

    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.folder.name)
        self.settings = {"MIRRORHAND_HOME": self.folder.name, "MIRRORHAND_CONTROL": str(port), "MIRRORHAND_API": "0",
                         "MIRRORHAND_FRAMES": rf"Local\MirrorHandService{port}"}
        self.person, self.processes = Link(PERSON), []
        self.set("other away")

    def start(self):
        out = open(self.home / "out.txt", "ab")  # noqa: SIM115 - the process has it now
        with out:
            process = subprocess.Popen([sys.executable, __file__], env={**os.environ, **self.settings}, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        self.processes.append(process)
        return process

    def set(self, state, on=True):
        (self.home / state).touch() if on else (self.home / state).unlink()

    def shows(self, iphone):
        """This one mirrors its screen from now on, and the one before does not any more."""
        end = time.monotonic() + PATIENCE
        while not self.radio("waits.txt") or len(self.radio("waits.txt")) < len(self.radio("receiver.txt")):
            assert time.monotonic() < end, "the receiver does not start"
            time.sleep(0.02)
        (self.home / "shown.new").write_text(iphone, "ascii")
        while True:
            try:
                return os.replace(self.home / "shown.new", self.home / "shown.txt")
            except PermissionError:  # the receiver is just reading it
                assert time.monotonic() < end, "the receiver does not let go of the file"
                time.sleep(0.002)

    def until(self, **wanted):
        """Waits until the status has these values, and returns it."""
        end = time.monotonic() + PATIENCE
        status = "no answer"
        while time.monotonic() < end:
            with contextlib.suppress(PhoneError):
                status = self.person("status", wait=PATIENCE)
                if all(status[k] == v for k, v in wanted.items()):
                    return status
            time.sleep(0.02)
        raise AssertionError(f"never {wanted}, but {status}; it said: {self.said()}")

    def said(self):
        """What the process has written to its console."""
        return (self.home / "out.txt").read_text("utf-8", "replace")

    def radio(self, file="radio.txt"):
        """The lines that it has noted."""
        path = self.home / file
        return path.read_text("ascii").splitlines() if path.exists() else []

    def receives(self):
        """Whether the last receiver that it has started is running."""
        k = ctypes.windll.kernel32
        handle = k.OpenProcess(0x100000, False, int(self.radio("receiver.txt")[-1]))  # SYNCHRONIZE
        alive = bool(handle) and k.WaitForSingleObject(handle, 0) != 0
        k.CloseHandle(handle)
        return alive

    def close(self):
        with contextlib.suppress(PhoneError):
            self.person("quit", wait=PATIENCE)
        self.person.close()
        for process in self.processes:
            try:
                process.wait(PATIENCE)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.folder.cleanup()


def main():
    def tie(process, *more, tie=airplay.tie, **options):
        Radio.note(process.pid, file="receiver.txt")
        return tie(process, *more, **options)

    def uxplay(pipe):
        return [sys.executable, "-I", "-S", "-c", UXPLAY, pipe, str(store.home() / "shown.txt")], dict(os.environ)

    airplay.Receiver, airplay.tie = functools.partial(airplay.Receiver, make_command=uxplay), tie
    bluetooth.Bluetooth, service.listeners, service.Backend, service.AGAIN, service.SETUP = Radio, Listeners, Api, 0.05, 5.0
    devices.ALONE, service.UNCLEAR, service.WATCH, service.MINUTE, pin.DIALOG = 1.0, 0.2, 0.05, 0.6, 0.1
    airplay.announce = lambda address: None  # it would let the real receiver of this PC speak to the network
    runpy.run_module("mirrorhand", run_name="__main__")


if __name__ == "__main__":
    main()
