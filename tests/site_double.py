# SPDX-License-Identifier: FSL-1.1-MIT
"""For test_site.py and test_site_browser.py: a development server that can be as odd as real ones, and a browser in place of the iPhone.

The browser is Microsoft Edge without a window, driven over its debugging connection. It has the screen of an iPhone 14 Plus
with the bars of Safari around the page, gets real touches at places in the picture, and zooms in on small fields as Safari does.
"""

import asyncio
import base64
import contextlib
import ctypes
import gzip
import hashlib
import io
import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image

from mirrorhand.model import WIDTH, Outcome, PhoneError

FOLDERS = [os.environ.get(name, "") for name in ("ProgramFiles(x86)", "ProgramFiles")]
EDGE = next((p for f in FOLDERS if (p := Path(f) / "Microsoft/Edge/Application/msedge.exe").is_file()), None)
SCREEN, PAGE, TOP = (428, 926), (428, 745), 47  # points: the whole screen, the visible page, the status bar above it
WEBSOCKET = "258EAFA5-E914-47DA-95CA-C5AB0D" + "C85B11"  # RFC 6455, section 1.3


def _accept(key):
    return base64.b64encode(hashlib.sha1((key + WEBSOCKET).encode()).digest()).decode()


def until(true, seconds=60):
    """Waits for something that nobody tells the test."""
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it does not happen"
        time.sleep(0.01)


class Line:
    """The client end of a WebSocket, written without looking at site.py so that errors do not cancel each other out."""

    def __init__(self, port, path, headers="", source=("127.0.0.1", 0)):
        self.socket = socket.create_connection(("127.0.0.1", port), 120, source)  # on a busy PC, Edge has needed 27 s for a picture
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        host = "" if "Host:" in headers else f"Host: 127.0.0.1:{port}\r\n"
        self.socket.sendall((f"GET {path} HTTP/1.1\r\n{host}Upgrade: websocket\r\nConnection: Upgrade\r\n"
                             f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n{headers}\r\n").encode())
        self.file = self.socket.makefile("rb")
        self.status = self.file.readline().decode()
        fields = {}
        while line := self.file.readline().decode().strip():
            fields[line.split(":")[0].lower()] = line.split(":", 1)[1].strip()
        if " 101 " not in self.status:
            self.close()
            raise ConnectionError(self.status or "nothing")
        assert fields["sec-websocket-accept"] == _accept(key)

    def send(self, text, pieces=1):
        data = text.encode()
        cut = [data[i * len(data) // pieces: (i + 1) * len(data) // pieces] for i in range(pieces)]
        for i, part in enumerate(cut):
            mask, size = secrets.token_bytes(4), len(part)
            head = bytes([(0x80 if i == pieces - 1 else 0) | (0 if i else 1)])
            head += bytes([0x80 | size]) if size < 126 else b"\xfe" + struct.pack(">H", size) if size < 65536 else b"\xff" + struct.pack(">Q", size)
            self.socket.sendall(head + mask + bytes(c ^ mask[n % 4] for n, c in enumerate(part)))

    def receive(self):
        a, size = self.file.read(2)
        size = struct.unpack(">H", self.file.read(2))[0] if size == 126 else struct.unpack(">Q", self.file.read(8))[0] if size == 127 else size
        assert a == 0x81, a
        return self.file.read(size).decode()

    def close(self):
        self.file.close()
        self.socket.close()


def _job(process):
    """A handle that ends this process and all its children when it is closed, also if the tests are killed: Windows closes it then."""
    kernel, limits = ctypes.WinDLL("kernel32"), ctypes.create_string_buffer(144)  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    struct.pack_into("<I", limits, 16, 0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    assert kernel.SetInformationJobObject(job, 9, limits, 144) and kernel.AssignProcessToJobObject(job, ctypes.c_void_p(int(process._handle)))
    return job


class Browser:
    """One tab of Edge. Nothing appears on the screen, nothing goes to the internet, and it has a profile of its own."""

    def __init__(self, folder):
        self.process = subprocess.Popen([
            EDGE, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder}", "--no-first-run", "--no-default-browser-check", "--disable-sync",
            "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-domain-reliability",
            "--mute-audio", "--hide-scrollbars", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.job, self.line, self.number, self.dialogs = _job(self.process), None, 0, []
        try:
            self._connect(Path(folder) / "DevToolsActivePort")
        except BaseException:
            self.close()
            raise

    def _connect(self, port):
        until(lambda: self.process.poll() is not None or (port.is_file() and port.read_text().strip()), 300)  # 1 s; on a busy PC without free memory 65 s
        self.port = int(port.read_text().split()[0])
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=120) as answer:
            path = next(t["webSocketDebuggerUrl"] for t in json.load(answer) if t["type"] == "page").split(str(self.port))[1]
        self.line = Line(self.port, path)
        self("Page.enable")
        self("Browser.setDownloadBehavior", behavior="deny")  # nothing lands in the folder of the human
        glass = {"screenWidth": SCREEN[0], "screenHeight": SCREEN[1], "deviceScaleFactor": 1, "mobile": True}
        self("Emulation.setDeviceMetricsOverride", width=PAGE[0], height=PAGE[1], **glass)
        self("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        self("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])

    def __call__(self, method, **params):
        self.number += 1
        self.line.send(json.dumps({"id": self.number, "method": method, "params": params}))
        while True:
            answer = json.loads(self.line.receive())
            if answer.get("method") == "Page.javascriptDialogOpening":
                self.dialogs.append(answer["params"]["message"])
                self.line.send(json.dumps({"id": 0, "method": "Page.handleJavaScriptDialog", "params": {"accept": True}}))
            if answer.get("id") == self.number:
                assert "error" not in answer, (method, answer)
                return answer["result"]

    def js(self, code):
        """The value of an expression in the page; promises are awaited."""
        answer = self("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in answer, answer["exceptionDetails"]
        return answer["result"].get("value")

    def close(self):
        if self.line:
            # The polite way first: on a busy PC, the last threads of killed processes have waited minutes for their turn.
            with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
                self("Browser.close")
                self.process.wait(10)
            self.line.close()
        ctypes.WinDLL("kernel32").CloseHandle(self.job)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(5)


class BrowserPhone:
    """The iPhone as mirrorhand.model.Phone, with a browser behind the glass."""

    def __init__(self, browser):
        self.browser, self.steps = browser, []
        self.before = {}  # name of a step -> what else happens just before it

    def do(self, step):
        self.steps.append(str(step))
        if extra := self.before.get(step.name):
            extra(step)
        if step.name == "open":
            self.browser("Page.navigate", url=step.text)
        elif step.name == "tap":
            self.touch(*(v * SCREEN[0] / WIDTH for v in step.target.at))
        elif step.name == "type":
            value = "document.activeElement?.value"
            before = self.browser.js(value)
            self.browser("Input.insertText", text=step.text)
            if self.browser.js(value) == before:
                raise PhoneError("NOT_TYPED", "nothing has changed, so no text field is active: tap it first")
        else:
            raise AssertionError(step)
        return Outcome(step)

    def touch(self, x, y):
        y -= TOP
        if not 0 <= y < PAGE[1]:
            return  # a bar of Safari
        scale = self.browser.js("visualViewport.scale")  # Edge wants to know the place on the page, a finger only knows the glass
        x, y = x / scale, y / scale
        field = self.browser.js(f"!!document.elementFromPoint({x}, {y})?.closest('input,textarea,select,label')")
        self.browser("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        self.browser("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        if field:  # after a tap on anything else, the page may be on its way to the next one, and Edge would never answer
            time.sleep(0.05)
            size = self.browser.js("(e => e?.matches('input,textarea,select') ? parseFloat(getComputedStyle(e).fontSize) : 16)(document.activeElement)")
            if size < 16:
                self.browser("Emulation.setPageScaleFactor", pageScaleFactor=16 / size)

    def picture(self):
        shot = Image.open(io.BytesIO(base64.b64decode(self.browser("Page.captureScreenshot", format="png")["data"]))).convert("RGB")
        whole = Image.new("RGB", SCREEN, (200, 200, 205))
        whole.paste(shot, (0, TOP))
        return whole


class OddServer:
    """An HTTP server of its own thread. routes: address -> (type, text), or a coroutine (request, reader, writer) that does as it likes."""

    def __init__(self, routes, host="127.0.0.1"):
        self.routes, self.requests = routes, []
        self.loop = asyncio.SelectorEventLoop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.server = asyncio.run_coroutine_threadsafe(asyncio.start_server(self.client, host, 0), self.loop).result(5)
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"http://localhost:{self.port}"

    async def client(self, reader, writer):
        with contextlib.closing(writer), contextlib.suppress(OSError, asyncio.IncompleteReadError):
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
            request = Request(head)
            self.requests.append(request)
            route = self.routes.get(request.path.split("?")[0])
            if callable(route):
                await route(request, reader, writer)
            else:
                kind, text, *more = route or ("text/plain", "nothing here", {})
                body = text.encode() if isinstance(text, str) else text
                fields = {"Content-Type": kind, "Content-Length": str(len(body)), **(more[0] if more else {})}
                writer.write(answer("200 OK" if route else "404 Not Found", fields, b"" if request.method == "HEAD" else body))
            await writer.drain()

    def close(self):
        async def stop():
            self.server.close()
            self.server.abort_clients()
            tasks = asyncio.all_tasks() - {asyncio.current_task()}
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(stop(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()
        self.loop.close()


class Request:
    def __init__(self, head):
        first, *lines = head.split("\r\n")
        self.method, self.path, _ = first.split(" ")
        self.head = head
        self.fields = [tuple(line.split(": ", 1)) for line in lines if line]

    def __getitem__(self, name):
        return next((v for n, v in self.fields if n.lower() == name.lower()), "")


HTML = {"Content-Type": "text/html; charset=utf-8"}


def answer(status, fields, body=b""):
    return "\r\n".join([f"HTTP/1.1 {status}", *(f"{n}: {v}" for n, v in fields.items()), "", ""]).encode("latin-1") + body


def chunks(*parts):
    return b"".join(b"%x\r\n%b\r\n" % (len(p), p) for p in parts) + b"0\r\n\r\n"


def says(*pieces):
    """A route that sends these bytes and hangs up."""
    async def route(request, reader, writer):
        for piece in pieces:
            writer.write(piece)
            await writer.drain()
            await asyncio.sleep(0.01 if len(pieces) > 1 else 0)
    return route


def packed(text):
    return gzip.compress(text.encode() if isinstance(text, str) else text)


async def echo(request, reader, writer):
    """A WebSocket that sends every frame back as it is, only without the mask."""
    fields = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Accept": _accept(request["Sec-WebSocket-Key"])}
    writer.write(answer("101 Switching Protocols", fields))
    while True:
        a, size = await reader.readexactly(2)
        size &= 127
        if size == 126:
            size = struct.unpack(">H", await reader.readexactly(2))[0]
        mask, data = await reader.readexactly(4), await reader.readexactly(size)
        writer.write(bytes([a]) + (bytes([size]) if size < 126 else b"\x7e" + struct.pack(">H", size)) + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))
        await writer.drain()


def page(body, head="", viewport=True, title="Test"):
    """A clean page around a body."""
    tag = '<meta name="viewport" content="width=device-width, initial-scale=1">' if viewport else ""
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8">{tag}<title>{title}</title>{head}</head><body>{body}</body></html>'
