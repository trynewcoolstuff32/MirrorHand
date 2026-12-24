# SPDX-License-Identifier: FSL-1.1-MIT
"""MirrorHand without its window: Bluetooth, control port and AirPlay receiver in one process, the local API in another one.

    python -m mirrorhand

Any part can be missing or come later, for example while Bluetooth is turned off. The others go on, and status says what is wrong.
"""

import asyncio
import contextlib
import dataclasses
import logging
import logging.handlers
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from mirrorhand import __version__, devices, settings, store
from mirrorhand.connections import Connections
from mirrorhand.control import Control
from mirrorhand.hands import Hands
from mirrorhand.idle import Idle
from mirrorhand.link import Link, Ours, port
from mirrorhand.model import PhoneError, mistake
from mirrorhand.pin import Pin

AGAIN = 3.0  # s until something that does not work is tried again
WATCH = 1.0  # s between two looks whether Bluetooth still works
LOOK = 1.0  # s between two looks at how long the iPhone has been mirrored, and whether anybody uses it
MINUTE = 60.0  # s, in the settings
PATIENCE = 20.0  # s until a service that was started from here has to answer
NEAR = 6.0  # s after that for an iPhone in the same room to connect; it takes 1 to 2
GOODBYE = 5.0  # s for the local API to end by itself
SETUP = 30.0  # s for Windows to set up the keyboard; it takes less than one
UNCLEAR = 10.0  # s until it is looked again which iPhone is in the picture: one that has been away for a while does not count any more
WHY_NOT = {  # as in devices.Use
    "another": "only another iPhone is connected, not the one in use: turn Bluetooth off and on there, or choose the other one in MirrorHand",
    "unclear": "there are several iPhones, and it is not clear which one is in the picture: turn Bluetooth off for a minute on the others",
    "unwanted": "the person has just chosen another iPhone",
}
HERE = Path(__file__).resolve().parents[1]
log = logging.getLogger("service")


class Backend:
    """The local API, backend.py. It reads texts and pictures, and in this process that would hold up gestures. It ends by itself once its input
    closes, and Windows ends it if this process crashes. If it crashes, it is started again, with growing pauses if that happens at once."""

    def __init__(self, module="mirrorhand.backend"):
        self.command = [sys.executable, "-m", module]
        self.problem = ""  # why there is no API
        self.process, self.stopping = None, threading.Event()
        self.thread = threading.Thread(target=self._run, name="backend", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopping.set()
        if self.process:
            self.process.stdin.close()
        self.thread.join(GOODBYE)
        if self.process:
            self.process.kill()

    def _run(self):
        from mirrorhand.airplay import tie, untie

        pause = 0.5
        while not self.stopping.is_set():
            began, said = time.monotonic(), ""
            try:
                with subprocess.Popen(self.command, cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      creationflags=subprocess.CREATE_NO_WINDOW) as self.process:
                    job = tie(self.process, children=False)
                    if self.stopping.is_set():  # stop() has come too early to know this process
                        self.process.stdin.close()
                    for line in self.process.stdout:
                        said = line.decode("utf-8", "replace").strip()
                        if said == "ready":
                            self.problem = said = ""
                untie(job)
                self.problem = f"it ended with code {self.process.returncode}: {said}"
            except OSError as e:
                self.problem = f"it does not start: {e.strerror}"
            if not self.stopping.is_set():
                log.warning("local API: %s", self.problem)
            pause = 1.0 if time.monotonic() - began > 60 else min(pause * 2, 30.0)
            self.stopping.wait(pause)


class Taken(Exception):
    """MirrorHand is running already, or another program has its port."""


class Service:
    """radio(on_change) and receiver() make the two parts with hardware behind them, backend() the local API, listeners() what reads
    from the iPhone over Bluetooth. They are not made before the control port is taken: a second MirrorHand must not disturb the first."""

    def __init__(self, radio, receiver, backend, listeners=None):
        self._make_radio, self._make_receiver, self._make_backend, self._make_listeners = radio, receiver, backend, listeners
        self.radio = self.receiver = self.backend = self.line = self.notices = self.media = None
        self.past, self.idle = Connections(), Idle()
        self.trouble = ""  # why Bluetooth does not work
        self.device = None  # the last iPhone that got the reports, as the radio calls it
        self.why_not = ""  # why it gets none, as in devices.Use
        self.shown = None  # the iPhone whose picture was there when it was decided for the last time who gets them
        self.known = set()  # those that were connected then
        self.again = None  # s until this has to be decided once more although nothing new has happened

    async def run(self):
        """Until somebody says «quit». Raises Taken if MirrorHand is running already."""
        self.loop = loop = asyncio.get_running_loop()
        self.ended, self.news, self.deciding = asyncio.Event(), asyncio.Event(), asyncio.Lock()
        self.radio_news = asyncio.Event()
        token = secrets.token_urlsafe(32)
        self.control = Control(Hands(self._send), token, self.status, touch=lambda: self.radio.touch(), more={
            "quit": lambda _: loop.call_soon_threadsafe(loop.call_later, 0.1, self.ended.set),  # time for the answer
            "disconnect": lambda _: self.receiver.hang_up(),
            "expect": lambda _: loop.call_soon_threadsafe(self.pin.expect),
            "settings": self._settle,
            "connections": self._connections,
            "notice_apps": self._notice_apps,
            "notice_press": self._press_notice,
            "calls": self._calls,
            "media": self._media,
        })
        try:
            server = await self.control.serve(port())
        except OSError as e:
            raise Taken(e.strerror) from None
        store.home().mkdir(parents=True, exist_ok=True)
        (store.home() / "token").write_text(token, "ascii")
        self.radio, self.receiver, self.backend = self._make_radio(self._radio_changed), self._make_receiver(), self._make_backend()
        self.pin = Pin(self.control, self.radio, self.receiver)
        self.receiver.on_change, self.receiver.on_pin = self._picture_changed, lambda: self._soon(self.pin.asked)
        if self._make_listeners:
            self.line, self.notices, self.media = self._make_listeners(self.radio.device, self._notice, self._plays, self._charged)
        await asyncio.to_thread(self._settle)
        self.receiver.start()
        self.backend.start()
        work = [self._keep_radio(), self._keep_deciding(), self._keep_past(), self._end_idle(), self.control.watch_over(), self.ended.wait()]
        if self.line:
            work.append(self._keep_listening())
        work = [asyncio.create_task(w) for w in work]
        try:
            for task in (await asyncio.wait(work, return_when=asyncio.FIRST_COMPLETED))[0]:
                task.result()  # raises what went wrong
        finally:
            server.close()
            await self.control.close()  # while Bluetooth still works, so that no finger stays on the screen
            for task in work:
                task.cancel()
            self.radio.stop()
            await asyncio.gather(*map(asyncio.to_thread, (self.receiver.stop, self.backend.stop, self.past.close)))

    def _settle(self, _=None):
        """What the person has set, at the start and whenever the local API has changed something. In a thread: other programs may be using the files."""
        wishes = settings.read()
        self.control.idle_pause, self.idle.after = MINUTE * wishes["idle_pause"], MINUTE * wishes["idle_end"]
        self.pin.wanted = wishes["type_pin"]
        self.past.on = wishes["journal"]["on"]  # who wants no record of the sessions wants none of this either
        self.receiver.change(size=f"2560x{wishes['picture']}", sound=wishes["sound"])
        asyncio.run_coroutine_threadsafe(self._decide(), self.loop).result(PATIENCE)

    async def _send(self, kind, data):
        await self.radio.send(kind, data)

    def status(self):
        silent = self.notices and self.notices.problem  # why no notification comes although the person wants them
        return {**self.radio.status(), "trouble": self.trouble, "why_not": self.why_not, "receiver": self.receiver.problem, "api": self.backend.problem,
                "notices": str(silent or ""), "version": __version__}

    def _radio_changed(self):
        self.control.set_connected(self.radio.device() is not None)
        self.news.set()
        self.radio_news.set()

    def _picture_changed(self):
        if self.receiver.shown:
            self._soon(self.pin.right)
        self._soon(self.news.set)

    def _soon(self, work):
        """From a thread of the receiver."""
        with contextlib.suppress(RuntimeError):  # everything is ending
            self.loop.call_soon_threadsafe(work)

    async def _keep_deciding(self):
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.news.wait(), self.again)
            self.news.clear()
            await self._decide()

    async def _decide(self):
        """Which iPhone gets the reports, and with which keyboard: whatever is seen is touched. If it is another one than before, first everything
        that was meant for the one before comes to its end there."""
        async with self.deciding:
            here, shown, began = self.radio.here(), self.receiver.shown, self.receiver.began
            if shown and shown != self.shown:
                self.control.sure.clear()  # another program may be using the file for seconds, and until then the one before would be touched
            try:
                use = await asyncio.to_thread(devices.in_use, here, shown, began, self.known - set(here), dict(self.radio.models))
                self.shown, self.known = shown, set(here) if use.saved else self.known | set(here)
                self.again = AGAIN if not use.saved else UNCLEAR if use.why == "unclear" else None
                if self.device and use.device != self.device and (use.device or self.device in here):
                    self.radio.use(None)
                    self.control.set_connected(False)
                    await self.control.other_iphone()
                self.device = use.device or self.device
                self.radio.use(self.device if use.device else None)
                self.control.hands.layout = use.layout
                self.why_not = use.why
                self.control.set_connected(self.radio.device() is not None, WHY_NOT.get(use.why, ""))
            finally:
                self.control.sure.set()
        if use.why == "unwanted":
            await asyncio.to_thread(self.receiver.hang_up)

    def _notice(self, notice):
        told = dataclasses.asdict(notice)
        self.control.tell("notice", change=told.pop("event"), **told)
        if call := notice.call():
            self.control.tell("call", change=notice.event, **call)

    def _plays(self, playing):
        self.control.tell("media", **dataclasses.asdict(playing))

    def _charged(self, percent):
        self.control.battery = percent
        self.control.changed()

    async def _keep_past(self):
        """Notes which iPhone is mirrored, and how long."""
        while True:
            with contextlib.suppress(PhoneError):  # another program has the file: the next look makes up for it
                await asyncio.to_thread(self.past.look, self.receiver.shown, self.receiver.began)
            await asyncio.sleep(LOOK)

    async def _end_idle(self):
        """Ends a mirroring that neither the person nor an AI has used for as long as the person has set."""
        while True:
            busy = self.control.question or self.control.running
            if await asyncio.to_thread(self.idle.over, self.idle.clock() if busy else self.control.used, self.receiver.began):
                minutes = round(self.idle.after / MINUTE)
                log.info("nobody has used the iPhone for %d min: the mirroring ends", minutes)
                self.control.tell("ended", why="idle", minutes=minutes)
                await asyncio.to_thread(self.receiver.hang_up)
            await asyncio.sleep(LOOK)

    def _connections(self, msg):
        """All mirrorings that are noted. With «forget», the one with this id goes first, or all of them if it is null."""
        if "forget" in msg:
            self.past.forget(msg["forget"])
        return {"connections": self.past.known()}

    def _to(self, listener, code, work):
        """What the coroutine work(listener) returns. It runs in the event loop: the listeners belong there, and the commands of the person run in threads."""
        if not listener:
            raise PhoneError(code, "MirrorHand is still starting, try again")
        result = asyncio.run_coroutine_threadsafe(work(listener), self.loop)
        try:
            return result.result(PATIENCE)
        except TimeoutError:
            result.cancel()  # a call must not be answered long after the person has given up
            raise PhoneError(code, "the iPhone does not answer") from None

    def _to_notices(self, work):
        return self._to(self.notices, "NO_NOTICES", work)

    def _press_notice(self, msg):
        """A button of a notification, such as «Answer» or «Clear». Not in the local API: nobody can say whether a person or an AI is behind that."""
        id, button = str(msg["id"]), msg["button"]
        if button not in ("positive", "negative"):
            raise ValueError("button must be positive or negative")
        self._to_notices(lambda notices: notices.act(id, button == "positive"))

    def _calls(self, _):
        """Those that ring or go on. Their buttons are those of their notifications."""
        async def work(notices):
            return {"calls": [notice.call() for notice in notices.calls()], "problem": str(notices.problem or "")}
        return self._to_notices(work)

    def _notice_apps(self, msg):
        """Which apps may report something, and why nothing comes. With «app» and «on», that is changed for one of them first."""
        async def work(notices):
            apps = await (notices.switch(str(msg["app"]), msg["on"] is True) if "app" in msg else notices.apps())
            return {"apps": apps, "problem": str(notices.problem or ""), "silent": notices.silent}
        return self._to_notices(work)

    def _media(self, msg):
        """What the iPhone plays. With «button», that one is pressed first."""
        async def work(media):
            if "button" in msg:
                await media.press(str(msg["button"]), msg.get("times", 1))
            return {**dataclasses.asdict(media.playing()), "problem": str(media.problem or "")}
        return self._to(self.media, "NO_MEDIA", work)

    async def _keep_listening(self):
        """Whatever goes wrong with what the iPhone says, everything else goes on."""
        while True:
            try:
                await self.line.watch()
            except Exception as e:
                log.warning("Bluetooth services: %s", type(e).__name__)  # no more than that: its message may quote a text
            await asyncio.sleep(AGAIN)

    async def _keep_radio(self):
        """Windows forgets the services when Bluetooth is turned off, or never had them because it was off from the start. After a sleep they may be
        there and lead nowhere."""
        while True:
            self.radio_news.clear()
            self.radio.watch()
            if not self.radio.works():
                self.radio.stop()
                try:
                    async with asyncio.timeout(SETUP):
                        await self.radio.create()
                    self.radio.advertise()
                    self.trouble = ""
                except (PhoneError, OSError) as e:
                    self.radio.stop()  # what is there of the services would count as working
                    said, self.trouble = self.trouble, str(e) or "Windows does not answer"
                    if self.trouble != said:
                        log.warning("Bluetooth: %s", self.trouble)
                    await asyncio.sleep(AGAIN)
                    continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.radio_news.wait(), WATCH)


def start():
    """For the AI's side: start MirrorHand if it is not running. True once it answers."""
    window = HERE / "MirrorHand.exe"
    command = [str(window)] if window.exists() else [sys.executable, "-m", "mirrorhand"]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    for more in (subprocess.CREATE_BREAKAWAY_FROM_JOB, 0):  # it has to outlive the AI program that has started this one, if that is allowed
        with contextlib.suppress(OSError):
            subprocess.Popen(command, cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags | more)
            break
    else:
        return False
    link, end, near = Link(Ours("MirrorHand")), time.monotonic() + PATIENCE, None
    try:
        while time.monotonic() < (near or end):
            with contextlib.suppress(PhoneError):
                if link("status", wait=5)["bluetooth"]:
                    return True
                near = near or time.monotonic() + NEAR
            time.sleep(0.2)
        return near is not None
    finally:
        link.close()


def listeners(device, on_notice, on_media, on_level):
    """What reads from the iPhone over Bluetooth: the line that holds the connection, the notifications and the music. The battery only reports."""
    from mirrorhand.gatt import Line
    from mirrorhand.media import Battery, Media
    from mirrorhand.notices import Notices

    notices, media = Notices(on_notice), Media(on_media)
    return Line(device, notices, media, Battery(on_level)), notices, media


def main():
    from mirrorhand.airplay import Receiver
    from mirrorhand.bluetooth import Bluetooth, full_speed

    store.home().mkdir(parents=True, exist_ok=True)
    places = [logging.handlers.RotatingFileHandler(store.home() / "service.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")]
    if sys.stderr:
        places.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", handlers=places)
    full_speed()
    try:
        asyncio.run(Service(Bluetooth, Receiver, Backend, listeners).run())
    except KeyboardInterrupt:
        pass
    except Taken as e:
        raise SystemExit(f"MirrorHand is already running, or its port is taken: {e}") from None
    except Exception as e:  # nobody sees the console of a program in the background
        log.error("MirrorHand has ended because of a mistake: %s", mistake(e))
        raise SystemExit(1) from None
