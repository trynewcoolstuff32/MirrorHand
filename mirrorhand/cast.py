# SPDX-License-Identifier: FSL-1.1-MIT
"""Sends a screen or a window of this PC to the iPhone, through Microsoft Edge without a window.

Edge is part of Windows. It also records windows that are covered, encodes on the graphics card, adapts to a weak Wi-Fi and
encrypts (WebRTC). All of that would otherwise be new code or new libraries. It is controlled through two pipes, so no port is
open. It has a profile of its own for this one session, and finds no address in the internet.
"""

import contextlib
import ctypes
import ctypes.wintypes as W
import json
import logging
import msvcrt
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from mirrorhand.airplay import tie
from mirrorhand.model import PhoneError

PAGE = Path(__file__).with_name("cast.html")
PLACES = [Path(os.environ.get(root, "C:/")) / "Microsoft/Edge/Application/msedge.exe" for root in ("ProgramFiles(x86)", "ProgramFiles")]
FLAGS = (
    "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-sync",
    "--disable-component-update", "--disable-extensions", "--mute-audio", "--host-resolver-rules=MAP * ~NOTFOUND",
    # Without a window it would get little time, and none at all on a busy PC
    "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
    "--lang=en-US",  # the names of the screens
    "--disable-features=WebRtcHideLocalIpsWithMdns",  # the iPhone needs the address of this PC, and it has it already
    "--force-fieldtrials=WebRTC-ForceSendPlayoutDelay/min_ms:0,max_ms:0/",  # the iPhone shows each picture at once instead of collecting some
    "about:blank",
)
PROFILE = "mirrorhand-cast-"
PATIENCE = 30.0  # s for one answer of Edge. It starts within 2 s, on a busy PC it has taken 20
GOODBYE = 15.0  # s to end by itself
ENDED = {"error": {"message": "Edge has ended"}}  # in place of an answer
CANDIDATE = re.compile(r"a=candidate:\S+ \d+ (\S+) \d+ (\S+) \d+ typ (\S+)[^\r\n]*\r?\n", re.I)
log = logging.getLogger("cast")
_k = ctypes.WinDLL("kernel32")
_k.OpenProcess.restype, _k.SetPriorityClass.argtypes, _k.CloseHandle.argtypes = W.HANDLE, (W.HANDLE, W.DWORD), (W.HANDLE,)


def flag(source):
    """The option that makes Edge record this source without asking. It takes the first window from the front whose title contains the text,
    and reads nothing but ASCII."""
    if source.kind != "window":
        return f"--auto-select-desktop-capture-source={source.name}"
    part = max(re.findall("[ -~]+", source.name), key=len, default="").strip()
    if not part:
        raise PhoneError("CAST_FAILED", "Edge cannot look for this window, because its title has no letters from A to Z")
    return f"--auto-select-window-capture-source-by-title={part}"


def with_address(sdp, address):
    """Session description with only the way through the own Wi-Fi. Safari hides the address of the iPhone behind a name that ends in .local."""
    def one(m):
        protocol, place, kind = m.groups()
        usable = protocol.lower() == "udp" and kind == "host" and (place == address or place.endswith(".local"))
        return m[0].replace(f" {place} ", f" {address} ", 1) if usable else ""
    return CANDIDATE.sub(one, sdp)


class Cast:
    """One source for one viewer. Calls from threads of its own:
    heard(message): what the page on the iPhone says. gone(problem): the window was closed, or Edge has ended."""

    def __init__(self, source, heard, gone, *, choice=flag):
        self._heard, self._gone, self._source, chosen = heard, gone, source, choice(source)
        edge = next((p for p in PLACES if p.is_file()), None)
        if not edge:
            raise PhoneError("CAST_FAILED", "Microsoft Edge is not installed")
        for old in Path(tempfile.gettempdir()).glob(f"{PROFILE}*"):  # Edge may hold its files for minutes after its end, so _forget() cannot always
            with contextlib.suppress(OSError):  # the last sender is deleting it at this moment
                if time.time() - old.stat().st_mtime > 86_400:
                    shutil.rmtree(old, ignore_errors=True)
        self._profile = tempfile.mkdtemp(prefix=PROFILE)
        theirs_in, self._out = os.pipe()
        self._in, theirs_out = os.pipe()
        handles = [msvcrt.get_osfhandle(theirs_in), msvcrt.get_osfhandle(theirs_out)]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        pipes = f"--remote-debugging-io-pipes={handles[0]},{handles[1]}"
        try:
            self._process = subprocess.Popen(
                [str(edge), *FLAGS, chosen, pipes, f"--user-data-dir={self._profile}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles}))
        except OSError as e:
            self._forget()
            raise PhoneError("CAST_FAILED", f"Edge does not start: {e.strerror}") from None
        finally:
            os.close(theirs_in)
            os.close(theirs_out)
        tie(self._process)
        self._answers, self._number, self._lock = {}, 0, threading.Lock()
        self._session, self._over, self._ended, self._ready, self._problem = None, False, False, threading.Event(), None
        threading.Thread(target=self._read, daemon=True, name="cast").start()
        threading.Thread(target=self._begin, daemon=True, name="cast start").start()

    def _begin(self):
        try:
            target = self._call("Target.createTarget", url=PAGE.as_uri())["targetId"]
            self._session = self._call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
            self._call("Runtime.enable")
            self._call("Runtime.addBinding", name="pc")
            end = time.monotonic() + PATIENCE
            while self._js("typeof begin") == "undefined" and time.monotonic() < end:  # the page is not there yet
                time.sleep(0.02)
            got = self._js("begin()")
            if self._source.kind == "window" and got != f"window:{self._source.number}:0":  # another window has the same title, or it has just changed
                raise PhoneError("SOURCE_GONE", "the window has another title now")
            self._hurry()
        except PhoneError as e:
            self._problem = e
        finally:
            self._ready.set()

    def _hurry(self):
        """Puts Edge before ordinary programs, so that it gets its turn on a busy PC. Measured in docs/EXTEND.md."""
        with contextlib.suppress(PhoneError):  # it does not say which programs it has. Then it is only slower
            for process in self._call("SystemInfo.getProcessInfo")["processInfo"]:
                handle = _k.OpenProcess(0x200, False, process["id"])  # PROCESS_SET_INFORMATION
                _k.SetPriorityClass(handle, subprocess.ABOVE_NORMAL_PRIORITY_CLASS)
                _k.CloseHandle(handle)

    def _read(self):
        rest = b""
        with contextlib.suppress(OSError):  # Edge has ended
            while block := os.read(self._in, 2**20):
                *whole, rest = (rest + block).split(b"\0")
                for message in map(json.loads, whole):
                    self._take(message)
        with self._lock:
            self._ended = True
            for answer in self._answers.values():
                answer.put(ENDED)
        if not self._over:
            self._gone("CAST_FAILED")

    def _take(self, message):
        if "id" in message:
            if answer := self._answers.pop(message["id"], None):
                answer.put(message)
        elif message["method"] == "Runtime.bindingCalled":
            kind, text = json.loads(message["params"]["payload"])
            if kind == "heard":
                self._heard(text)
            else:
                self._gone("SOURCE_GONE")

    def _send(self, method, answer=None, **params):
        with self._lock:
            if self._ended:
                return answer and answer.put(ENDED)
            self._number += 1
            if answer:
                self._answers[self._number] = answer
            page = {"sessionId": self._session} if method.startswith("Runtime.") else {}  # everything else is for Edge itself
            message = {"id": self._number, "method": method, "params": params, **page}
            data = json.dumps(message).encode() + b"\0"
            with contextlib.suppress(OSError):  # Edge has ended: the reader says so
                while data:
                    data = data[os.write(self._out, data[:4096]):]

    def _call(self, method, **params):
        answer = queue.Queue()
        self._send(method, answer, **params)
        try:
            reply = answer.get(timeout=PATIENCE)
        except queue.Empty:
            reply = {"error": {"message": f"no answer to {method}"}}
        if "error" in reply:
            raise PhoneError("CAST_FAILED", reply["error"]["message"])
        return reply["result"]

    def _js(self, code):
        """Value of an expression in cast.html, as if somebody had just clicked there: without that, no page may record."""
        reply = self._call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in reply:
            raise PhoneError("CAST_FAILED", reply["exceptionDetails"].get("exception", {}).get("description", "").split("\n")[0])
        return reply["result"].get("value")

    def answer(self, offer, viewer, here):
        """Connects the page on the iPhone: its offer, its address, and the address of this PC there. -> the answer"""
        self._ready.wait()
        if self._problem:
            raise self._problem
        return with_address(self._js(f"answer({json.dumps(with_address(offer, viewer))})"), here)

    def say(self, message):
        """To the page on the iPhone. Does not wait: heard() may use it, and that is called by the thread which would hear the answer."""
        self._send("Runtime.evaluate", expression=f"say({json.dumps(json.dumps(message))})")

    def stop(self):
        """Ends the recording, then Edge. Windows keeps a dead process if it is the other way round."""
        self._over = True
        for step in (lambda: self._js("end()"), lambda: self._call("Browser.close")):
            with contextlib.suppress(PhoneError):
                step()
        try:
            self._process.wait(GOODBYE)
        except subprocess.TimeoutExpired:
            log.warning("Edge has not ended yet")
            self._process.kill()
        self._forget()

    def _forget(self):
        for pipe in self._out, self._in:
            with contextlib.suppress(OSError):
                os.close(pipe)
        shutil.rmtree(self._profile, ignore_errors=True)
