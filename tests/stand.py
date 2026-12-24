# SPDX-License-Identifier: FSL-1.1-MIT
"""The whole way of a step to the drawn iPhone and back, put together as the service does it: link, control port, hands, pictures."""

import asyncio
import contextlib
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from mirrorhand import store
from mirrorhand.control import Control
from mirrorhand.eyes import Eyes
from mirrorhand.hands import Hands
from mirrorhand.phone import Phone
from mirrorhand.steps import parse
from tests import iphone
from tests.clock import Frames, Loop
from tests.iphone import IPhone

os.environ.setdefault("MIRRORHAND_CONTROL", "1")  # nobody listens there. Whoever has lost their stand must not reach the real iPhone
PATIENCE = 60  # s; on a full PC even a thread may take long to begin


class Stand:
    """clock: of tests/clock.py, so that nothing depends on the speed of the PC; without one everything takes its real time.
    settings: of the drawn iPhone, such as its model."""

    def __init__(self, fps=30, clock=None, **settings):
        self.clock, self.rules = clock, clock.rules(iphone) if clock else contextlib.nullcontext()
        self.home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.env = mock.patch.dict(os.environ, {"MIRRORHAND_HOME": self.home.name, "MIRRORHAND_FRAMES": f"Local\\MirrorHandTest{os.getpid()}"})
        self.env.start()
        self.rules.__enter__()
        self.iphone = IPhone(fps, clock=clock, **settings)
        self.ready, self.loop = threading.Event(), None
        self.thread = threading.Thread(target=lambda: asyncio.run(self._serve(), loop_factory=clock and (lambda: Loop(clock))), daemon=True)
        self.thread.start()
        if not self.ready.wait(PATIENCE):
            raise TimeoutError("the control port does not open")
        os.environ["MIRRORHAND_CONTROL"] = str(self.port)
        self.frames = Frames(clock) if clock else None
        while self.iphone.last is None:  # until its first picture is there
            clock.sleep(0.1) if clock else time.sleep(0.01)

    async def _serve(self):
        self.loop, self.stop = asyncio.get_running_loop(), asyncio.Event()
        self.control = Control(Hands(self.iphone.send), "token", touch=lambda: True, clock=(self.clock or time).monotonic)
        self.control.connected = True
        server = await self.control.serve(0)
        self.port = server.sockets[0].getsockname()[1]
        (Path(store.home()) / "token").write_text("token", "ascii")
        self.ready.set()
        async with server:
            await self.stop.wait()
            await self.control.close()  # the phone is still connected, and the server waits for everybody

    def phone(self, **more):
        return Phone("Test", eyes=Eyes(self.frames), **more)

    def person(self):
        return Person(self)

    def end(self):
        """MirrorHand ends, the pictures go on. Does not wait for it."""
        with contextlib.suppress(RuntimeError):  # it has ended already
            self.loop.call_soon_threadsafe(self.stop.set)

    def close(self):
        self.end()
        self.thread.join(PATIENCE)
        self.iphone.close()
        self.rules.__exit__(None, None, None)
        self.env.stop()
        self.home.cleanup()


class Person:
    """Whoever sits in front of the PC, on a connection of their own."""

    def __init__(self, stand):
        self.stand, self.due = stand, 0  # answers that nobody has read yet
        self.socket = socket.create_connection(("127.0.0.1", stand.port))
        self.lines = self.socket.makefile("rb")

    def say(self, cmd, **fields):
        """Returns the answer. On the clock of a test this may happen on the thread that would have to give it, then it is left for the next time."""
        self.socket.sendall((json.dumps({"cmd": cmd, "who": "human", "token": "token", **fields}) + "\n").encode())
        self.due += 1
        answer = None
        while self.due and threading.current_thread() is not self.stand.thread:
            answer, self.due = json.loads(self.lines.readline()), self.due - 1
        return answer

    def news(self):
        """Everything that has happened since «watch», or since the last call."""
        self.socket.sendall(b'{"cmd": "status", "who": "human", "token": "token"}\n')
        out = []
        while "event" in (line := json.loads(self.lines.readline())):
            out.append(line)
        return out

    def touch(self, x=5000, y=9900):
        """Takes over: a short touch where nothing is."""
        self.say("finger", id=1, phase="down", x=x, y=y)
        self.say("finger", id=1, phase="up")

    def close(self):
        self.lines.close()
        self.socket.close()


def run(phone, spec):
    """Run steps one after the other, return what they said."""
    return [phone.do(step).text for step in parse(spec)]
