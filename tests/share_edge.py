# SPDX-License-Identifier: FSL-1.1-MIT
"""A real browser for the tests of share.html: Microsoft Edge without a window, with a throwaway profile and without internet.
It is controlled through two pipes, so no port is open. The page never gets at the real clipboard: see QUIET."""

import atexit
import base64
import contextlib
import ctypes
import json
import msvcrt
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

PLACES = [Path(os.environ.get(root, "C:/")) / "Microsoft/Edge/Application/msedge.exe" for root in ("ProgramFiles(x86)", "ProgramFiles")]
EDGE = next((p for p in PLACES if p.is_file()), None)
FLAGS = (
    "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-sync",
    "--disable-component-update", "--disable-extensions", "--disable-gpu", "--mute-audio", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    # Without a window it would work with the lowest priority, and get no turn at all on a busy PC
    "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
    # 7 processes for three pages instead of 21. An ended process still needs a turn, and on a busy PC it waits for that for minutes
    "--in-process-gpu", "--no-startup-window", "--disable-component-extensions-with-background-pages", "--enable-features=NetworkServiceInProcess2",
    "--disable-features=SpareRendererForSitePerProcess",
)
# Copying inside the page fires the event of the page, but the browser never touches the clipboard of Windows.
QUIET = """
document.execCommand = name => { window.copied = pasteboard(name); return true; };
window.pasteboard = (name, data = new DataTransfer()) => {
  (document.activeElement || document.body).dispatchEvent(new ClipboardEvent(name, { clipboardData: data, bubbles: true, cancelable: true }));
  return data.getData("text/plain");
};
"""
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateJobObjectW.restype = ctypes.c_void_p


class Edge:
    def __init__(self):
        for old in Path(tempfile.gettempdir()).glob("mirrorhand-share-edge-*"):  # on a busy PC Windows may need longer than remove() waits
            with contextlib.suppress(FileNotFoundError):  # another run is doing the same
                if time.time() - old.stat().st_mtime > 3600:
                    shutil.rmtree(old, ignore_errors=True)
        self.profile = tempfile.mkdtemp(prefix="mirrorhand-share-edge-")
        theirs_in, self.out = os.pipe()
        self.inn, theirs_out = os.pipe()
        handles = [msvcrt.get_osfhandle(theirs_in), msvcrt.get_osfhandle(theirs_out)]
        for h in handles:
            os.set_handle_inheritable(h, True)
        self.process = subprocess.Popen(
            [str(EDGE), *FLAGS, f"--remote-debugging-io-pipes={handles[0]},{handles[1]}", f"--user-data-dir={self.profile}", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles}))
        self.job = ctypes.c_void_p(kernel32.CreateJobObjectW(None, None))  # Windows ends all of its processes with ours, even after a crash
        limits = (ctypes.c_uint32 * 36)()
        limits[4] = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert kernel32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        assert kernel32.AssignProcessToJobObject(self.job, ctypes.c_void_p(int(self.process._handle)))
        os.close(theirs_in)
        os.close(theirs_out)
        self.answers, self.events, self.n, self.lock = {}, [], 0, threading.Lock()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        rest = b""
        while block := self.block():
            *whole, rest = (rest + block).split(b"\0")
            for message in map(json.loads, whole):
                if "id" in message:
                    self.answers[message["id"]].put(message)
                else:
                    self.events.append(message)

    def block(self):
        try:
            return os.read(self.inn, 2**20)
        except OSError:  # Edge has ended
            return b""

    def call(self, method, session=None, **params):
        with self.lock:
            self.n += 1
            n, answer = self.n, queue.Queue()
            self.answers[n] = answer
            message = json.dumps({"id": n, "method": method, "params": params, **({"sessionId": session} if session else {})}).encode() + b"\0"
            while message:
                message = message[os.write(self.out, message[:4096]):]
        reply = answer.get(timeout=60)
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply["result"]

    def close(self):
        """It takes some seconds until all of its processes are gone. The other tests need not wait for that."""
        self.call("Browser.close")
        atexit.register(self.remove)

    def remove(self):
        """What a busy PC has not cleared away by then goes with the next Edge: see __init__."""
        running, end = (ctypes.c_uint32 * 12)(), time.monotonic() + 30  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        while kernel32.QueryInformationJobObject(self.job, 1, running, ctypes.sizeof(running), None) and running[10] and time.monotonic() < end:
            time.sleep(0.1)
        shutil.rmtree(self.profile, ignore_errors=True)
        kernel32.CloseHandle(self.job)


class Tab:
    """A page as on an iPhone, with its own storage and cache."""

    def __init__(self, edge, language="en-US", dark=False, width=390, height=750, insets=None):
        self.edge = edge
        self.context = edge.call("Target.createBrowserContext")["browserContextId"]
        target = edge.call("Target.createTarget", url="about:blank", browserContextId=self.context)["targetId"]
        self.session = edge.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        for domain in ("Page", "Runtime", "Network", "DOM"):
            self.call(f"{domain}.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=2, mobile=True)
        self.call("Emulation.setTouchEmulationEnabled", enabled=True)
        self.call("Emulation.setUserAgentOverride", userAgent="Test", acceptLanguage=language)
        self.call("Emulation.setLocaleOverride", locale=language.replace("-", "_"))
        self.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}])
        if insets:
            self.call("Emulation.setSafeAreaInsetsOverride", insets=insets)
        self.call("Page.addScriptToEvaluateOnNewDocument", source=QUIET)

    def call(self, method, **params):
        return self.edge.call(method, self.session, **params)

    def js(self, code):
        """Value of an expression in the page, as if the person had just touched it."""
        reply = self.call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in reply:
            raise RuntimeError(reply["exceptionDetails"].get("exception", {}).get("description", reply["exceptionDetails"]["text"]))
        return reply["result"].get("value")

    def go(self, url):
        self.call("Page.navigate", url=url)

    def until(self, code, seconds=60.0):
        end = time.monotonic() + seconds
        while not (value := self.quiet(code)):
            if time.monotonic() > end:
                raise AssertionError(f"never true: {code}\n{self.text()}")
            time.sleep(0.03)
        return value

    def quiet(self, code):
        try:
            return self.js(code)
        except RuntimeError:  # the page is just being replaced
            return None

    def text(self):
        return self.js("document.body.innerText")

    def choose(self, *paths):
        """Files for the first file input."""
        found = self.call("Runtime.evaluate", expression="document.querySelector('input[type=file]')")["result"]["objectId"]
        self.call("DOM.setFileInputFiles", files=[str(p) for p in paths], objectId=found)

    def offline(self, yes):
        self.call("Network.emulateNetworkConditions", offline=yes, latency=0, downloadThroughput=-1, uploadThroughput=-1)

    def shot(self, path, whole=False):
        data = self.call("Page.captureScreenshot", format="png", captureBeyondViewport=whole)["data"]
        Path(path).write_bytes(base64.b64decode(data))

    def errors(self):
        """What the page threw or the browser refused, for example because of the content security policy."""
        mine = [e for e in self.edge.events if e.get("sessionId") == self.session]
        return [json.dumps(e["params"])[:600] for e in mine if e["method"] == "Runtime.exceptionThrown"
                or (e["method"] == "Runtime.consoleAPICalled" and e["params"]["type"] == "error")]

    def close(self):
        self.edge.call("Target.disposeBrowserContext", browserContextId=self.context)
