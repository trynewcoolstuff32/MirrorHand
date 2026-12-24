# SPDX-License-Identifier: FSL-1.1-MIT
"""Files and clipboard between this PC and the iPhone, over the own Wi-Fi and without an app on the iPhone.

    share = send_files(paths, phone)   # the page with the files is open on the iPhone
    share = receive_files(phone)       # the person chooses photos and files there
    clip = finish(share, phone)        # waits for «Done», then returns to the app from before
    text_to_phone(text, phone)         # typed if that is quick, otherwise through the clipboard of the iPhone
    clip = from_phone(phone)           # what was copied on the iPhone: text, pictures

A small web server shows one page (share.html) for one exchange to one device. The page reports what has happened,
so nothing here depends on guessed waiting times or on recognised text. See docs/SHARING.md.
"""

import contextlib
import io
import itertools
import json
import logging
import math
import os
import re
import secrets
import shutil
import socket
import socketserver
import statistics
import sys
import threading
import time
import unicodedata
import winreg
from dataclasses import dataclass
from email.utils import encode_rfc2231
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from mirrorhand import network
from mirrorhand.model import WIDTH, PhoneError, mistake
from mirrorhand.steps import parse, quote

LIFE = 600.0  # s until a page ends by itself
GRACE = 60.0  # s it stays after the last piece of a file, so that a long video is not cut off
LINGER = 5.0  # s after the end in which the page can still learn about it
IDLE = 15.0  # s without a byte: the connection is lost
HEAD_TIME = 5.0  # s for the whole head of a request: sending byte by byte does not extend it
REFUSED = 1.0  # s until the other side must have stopped sending what was refused
EVERY = 0.1  # s between two reports of progress
STALLED = 120.0  # s for a download: Safari takes no more bytes while it asks the person whether to load the file
OPEN_TIME = 6.0  # s until the page must have reported, per attempt
KEY_TIME = 2.0  # s until the page must have noticed a key press
MAX_TYPED = 400  # characters; at the measured 56 to 106 per second at most as long as the measured 7.3 s through Safari
MAX_TEXT = 2**24  # bytes
MAX_FILES = 500
MAX_BYTES = 16 * 2**30  # from the iPhone, per page
SPARE = 2**30  # bytes that stay free on the drive
BLOCK = 2**18  # bytes per read
CONNECTIONS, PER_DEVICE = 64, 16
SILENT = 8  # of the connections of a device may have asked nothing yet. Browsers open up to 6 at once
BESIDE = 80  # units of the card before that must be visible in the app switcher

FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
DOWNLOADS = "{374DE290-123F-4565-9164-39C492" + "5E467B}"  # so Windows calls it there. In one piece, it looks like the address of a network card

PAGE = Path(__file__).with_name("share.html")
EVENTS = {"ready", "alive", "hidden", "copied", "pasting", "pasted", "failed", "done"}  # what the page may report
HEADERS = {
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'",
}
# What Safari shows by itself. Everything else is offered as a download.
TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
    ".heic": "image/heic", ".heif": "image/heif", ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
}
# iOS may rewrite these while they are typed: curly quotes, long dashes, a full stop for two spaces. Enter could send, Tab leaves the field.
# An apostrophe within a word may become a curly one too, and there it is right.
NOT_TYPED = re.compile(r"""[\x00-\x1f\x7f"]|--|  |(?<!\w)'|'(?!\w)""")
DEVICES = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|(com|lpt)[0-9¹²³]) *(\.|$)", re.I)
# As soon as Explorer shows a folder, it gets the icon or the content of these from any computer they name, and signs in there
CALLING = re.compile(r"\.(lnk|url|scf|theme|website|library-ms|searchconnector-ms)$", re.I)

log = logging.getLogger(__name__)
turn = threading.RLock()  # two exchanges at once would type into each other's address


@dataclass(frozen=True)
class Clip:
    """What came from the iPhone."""

    text: str = ""
    files: tuple[Path, ...] = ()


@dataclass
class _Upload:
    key: tuple  # recognises the file after a break or after the page was loaded again
    name: str
    size: int
    part: Path
    got: int = 0
    file: object = None  # open while a connection writes
    path: Path | None = None  # once it is complete


class Share:
    """One page for one device. Ends after 10 minutes, with «Done» on the page or with close().

    kind: «files» (to save), «upload», «copy» or «paste». host: this PC's address in the network of the iPhone.
    The address of the page contains a secret; the first device that knows it is the only one from then on.
    on_progress(done, total, name): bytes of the file that is moving, at most ten times a second, always from the same thread.
    """

    def __init__(self, kind, *, files=(), text="", folder=None, host=None, on_progress=None):
        self.kind, self.text = kind, text.replace("\r\n", "\n")
        self.files = [(Path(f), size_of(Path(f))) for f in files]
        self.folder = Path(folder) if folder else downloads()
        self.before = None  # the screen of the iPhone before the page was opened
        self.secret = secrets.token_hex(12)
        self.guest = None  # network address of the one device
        self._change = threading.Condition()  # guards everything from here on
        self._events, self._uploads, self._pasted = set(), [], ""
        self._front, self._seen = False, 0.0
        self._on_progress, self._progress, self._told = on_progress, None, 0.0
        self._end = time.monotonic() + LIFE
        address = host or own_address()
        try:
            self._server = Server(address, self)
        except OSError as e:
            raise PhoneError("NO_NETWORK", f"cannot listen on {address}: {e.strerror}") from None
        self.url = f"http://{address}:{self._server.server_address[1]}/{self.secret}/"
        threading.Thread(target=self._serve, daemon=True, name="share").start()

    @property
    def over(self):
        return time.monotonic() >= self._end

    @property
    def visible(self):
        """Whether the page is in front on the iPhone. It reports every 2 s."""
        return self._front and time.monotonic() - self._seen < 6

    @property
    def clip(self):
        """What has arrived so far."""
        with self._change:
            return Clip(self._pasted, tuple(u.path for u in self._uploads if u.path))

    def wait(self, event, seconds=float("inf")):
        """Whether the page has reported this event. Waits so long at most, and not beyond the end of the page."""
        limit = time.monotonic() + seconds
        with self._change:
            while event not in self._events:
                left = min(limit, self._end) - time.monotonic()
                if left <= 0:
                    return False
                self._change.wait(left)
            return True

    def close(self):
        """Ends the page. A download that is running may finish."""
        with self._change:
            self._end = min(self._end, time.monotonic())
            self._change.notify_all()

    def _serve(self):
        try:
            while time.monotonic() < self._end + LINGER or self._server.sending or self._progress:
                self._server.handle_request()
                self._tell()
        finally:
            self.close()
            self._server.stop()
            with self._change:
                for upload in self._uploads:  # what is complete has another name by now
                    if upload.file:
                        upload.file.close()
                    with contextlib.suppress(OSError):  # a virus scanner may be reading it; tidy() removes it next time
                        upload.part.unlink(missing_ok=True)

    def _tell(self):
        """How far the file is. What was not told because it came too soon is told the next time, so the last value is never lost."""
        if not self._progress or time.monotonic() < self._told + EVERY:
            return
        with self._change:
            progress, self._progress = self._progress, None
        try:
            self._on_progress(*progress)
        except Exception as e:  # the file is more important
            log.warning("nobody took the progress: %s", type(e).__name__)
        self._told = time.monotonic()

    # The rest is called by the web server.

    def admit(self, secret, address):
        if not secrets.compare_digest(secret.encode(), self.secret.encode()):
            return False
        with self._change:
            self.guest = self.guest or address
            return self.guest == address

    def happened(self, event):
        with self._change:
            self._events.add(event)
            self._front, self._seen = event != "hidden", time.monotonic()
            self._change.notify_all()
        if event == "done":
            self.close()

    def moved(self, done, size, name):
        """A piece of a file has moved."""
        with self._change:
            if self._on_progress:
                self._progress = done, size, name
            if not self.over:
                self._end = max(self._end, time.monotonic() + GRACE)

    def life(self):
        over = ("done" if "done" in self._events else "expired") if self.over else ""
        return {"left": max(0.0, self._end - time.monotonic()), "over": over}

    def state(self):
        files = [{"name": path.name, "size": size, "kind": type_of(path).split("/")[0]} for path, size in self.files]
        with self._change:
            got = [{"name": u.path.name, "size": u.size} for u in self._uploads if u.path]
            rest = [dict(zip(("name", "size", "modified", "nth"), u.key, strict=True)) for u in self._uploads if not u.path]
        return {"kind": self.kind, "text": self.text, "folder": self.folder.name or str(self.folder), "files": files, "got": got, "rest": rest, **self.life()}

    def paste(self, text):
        with self._change:
            self._pasted = text

    def begin(self, name, size, modified, nth):
        """Where to go on with a file: at the start, or where the connection broke or the page was loaded again."""
        key = name, size, modified, nth
        with self._change:
            number = next((i for i, u in enumerate(self._uploads) if u.key == key), len(self._uploads))
            if number == len(self._uploads):
                upload = _Upload(key, clean_name(name), size, self.folder / f"MirrorHand-{secrets.token_hex(4)}.part")
                if problem := self._problem(upload):
                    return {"error": problem}
                self._uploads.append(upload)
            upload = self._uploads[number]
            if upload.got == size and not upload.path:
                self._keep(upload)
            return {"id": number, "at": upload.got, "done": bool(upload.path)}

    def _problem(self, new):
        """Why this PC does not take one more file, empty if it does."""
        every = [*self._uploads, new]
        if len(every) > MAX_FILES:
            return "count"
        if sum(u.size for u in every) > MAX_BYTES:
            return "size"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if sum(u.size - u.got for u in every) > shutil.disk_usage(self.folder).free - SPARE:
                return "full"
            tidy(self.folder)
            new.part.touch(exist_ok=False)
        except OSError:
            return "folder"
        return ""

    def take(self, number, at, stream, length):
        """Writes what arrives at once, so that only the rest is missing after a break. -> whether all of it has arrived"""
        upload = self._uploads[number]
        with self._change:
            if at != upload.got or length > upload.size - at:
                return False
            if upload.file:  # the connection that was writing until now is dead, it just does not know yet
                upload.file.close()
            upload.file = file = open(upload.part, "r+b")  # noqa: SIM115
        with file:
            file.seek(at)
            while length and (block := stream.read1(min(length, BLOCK))):
                with self._change:
                    if upload.file is not file or self.over:
                        return False
                    file.write(block)
                    file.flush()
                    upload.got += len(block)
                length -= len(block)
                self.moved(upload.got, upload.size, upload.name)
        return not length

    def _keep(self, upload):
        with contextlib.suppress(OSError):  # a virus scanner may still be reading it; the page asks again
            upload.path = keep(upload.part, upload.name)


def downloads():
    """What the Explorer calls «Downloads». The person may have moved it to another drive."""
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, FOLDERS) as key:
        return Path(os.path.expandvars(winreg.QueryValueEx(key, DOWNLOADS)[0]))
    return Path.home() / "Downloads"


def own_address():
    """This PC's address in the network it reaches the internet through, normally the one the iPhone is in too. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # an address reserved for examples
        except OSError:
            raise PhoneError("NO_NETWORK", "this PC is in no network") from None
        return s.getsockname()[0]


def public():
    """The network this PC is in, if others there could listen in: Windows treats it as public or does not know it. None if it is private."""
    net = None
    with contextlib.suppress(OSError):
        net = network.at(own_address())
    net = net or network.Net("", 0)
    return net if net.category == network.PUBLIC else None


def keep(part, name):
    """Gives a complete file its name and returns its path. Never the name of another file: os.rename refuses that on Windows."""
    with contextlib.suppress(OSError):  # the mark of the web: Windows treats the file with care. Not every drive can store it
        Path(f"{part}:Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=3\n")
    stem, end = os.path.splitext(name)
    for n in itertools.count(1):
        path = part.with_name(f"{stem} ({n}){end}" if n > 1 else name)
        with contextlib.suppress(FileExistsError):
            os.rename(part, path)
            return path


def clean_name(name):
    """A name from outside as one harmless file name for Windows."""
    name = re.split(r"[/\\]", unicodedata.normalize("NFC", name))[-1]
    # Without control characters and invisible ones: some turn the reading direction, so that «photo[RLO]gpj.exe» looks like «photoexe.jpg».
    name = "".join(" " if c.isspace() else c for c in name if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    stem, end = os.path.splitext(re.sub(r" +", " ", re.sub(r'[<>:"|?*]', "_", name)).strip(" ."))
    name = (stem[: 120 - len(end[:20])].rstrip(" .") + end[:20].rstrip(" .")) or "file"
    if CALLING.search(name):
        name += "_"
    return f"_{name}" if DEVICES.match(name) else name


def tidy(folder):
    """Removes what a crash has left behind."""
    for old in folder.glob("MirrorHand-????????.part"):
        with contextlib.suppress(OSError):
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink()


def size_of(path):
    """Size of a file that can be read right now."""
    try:
        with open(path, "rb") as file:
            return os.fstat(file.fileno()).st_size
    except OSError as e:
        why = "this is a folder, and pack.py has not made a ZIP file of it" if path.is_dir() else e.strerror
        raise PhoneError("FILE_NOT_READABLE", f"{path.name}: {why}") from None


def type_of(path):
    return TYPES.get(path.suffix.lower(), "application/octet-stream")


def _part(header, size):
    """(start, stop) from a Range header, None for the whole file. Safari asks for parts of a video, and for the rest after a break."""
    m = re.fullmatch(r"bytes=([0-9]{0,15})-([0-9]{0,15})", header)
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:
        return max(size - int(m[2]), 0), size
    return int(m[1]), min(int(m[2] or size) + 1, size)


class _Reader(io.RawIOBase):
    """What comes in from a connection. until: when all of what is being read must be there, None for no such limit."""

    def __init__(self, connection):
        self.connection, self.until = connection, None

    def readable(self):
        return True

    def readinto(self, place):
        if self.until is not None:
            self.connection.settimeout(max(0.001, self.until - time.monotonic()))
        return self.connection.recv_into(place)


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 32
    timeout = 0.1  # s between two looks at the clock

    def __init__(self, address, share, port=0, handler=None):
        self.share, self.open, self.sending = share, {}, set()
        self.silent = {}  # those of the open ones that have asked nothing yet, the oldest first
        super().__init__((address, port), handler or _Handler)

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # otherwise another program could listen here too
        super().server_bind()

    def verify_request(self, request, client_address):
        """Once the iPhone is here, nobody else gets as far as a thread. Before that, no device can take all the places, and whoever only
        holds one makes room for the next."""
        address = client_address[0]
        theirs = [r for r, a in [*self.open.items()] if a == address]
        if self.share.guest not in (None, address) or len(theirs) >= PER_DEVICE or sum(r in self.silent for r in theirs) >= SILENT:
            return False
        if len(self.open) >= CONNECTIONS:
            oldest = next(iter([*self.silent]), None)
            if not oldest:
                return False
            self.silent.pop(oldest, None)
            oldest.close()  # wakes up its thread, which a mere shutdown() does not do on Windows
        self.open[request], self.silent[request] = address, True
        return True

    def close_request(self, request):
        self.open.pop(request, None)
        self.silent.pop(request, None)
        super().close_request(request)

    def handle_error(self, request, client_address):
        log.error("web server: %s", mistake(sys.exception()))

    def stop(self):
        self.server_close()
        for request in [*self.open]:
            with contextlib.suppress(OSError):
                request.shutdown(socket.SHUT_RDWR)


class Handler(BaseHTTPRequestHandler):
    """What every web server for the iPhone has in common. dispatch() answers and sets self.share, whose moved(done, size, name) hears of every
    piece of a file that has gone out."""

    protocol_version = "HTTP/1.1"
    timeout = IDLE
    disable_nagle_algorithm = True  # head and body leave separately, and the second must not wait for an answer to the first

    def setup(self):
        super().setup()
        self.rfile.close()  # not the connection
        self.incoming = _Reader(self.connection)
        self.rfile = io.BufferedReader(self.incoming)
        self.hurry(HEAD_TIME)

    def hurry(self, seconds=None):
        """All that is read from now on has to be there after so many seconds. Without a number, only the next piece within IDLE."""
        self.incoming.until = seconds and time.monotonic() + seconds
        self.connection.settimeout(IDLE)

    def handle(self):
        with contextlib.suppress(OSError):  # the iPhone has left the Wi-Fi, or a drive is full or gone. The page asks again and learns more
            if self.rfile.peek(1)[:1] != b"\x16":  # that asks for https. Safari may try it first and falls back sooner if it hears no at once
                super().handle()

    def handle_one_request(self):
        self.rfile.peek(1)
        self.hurry(HEAD_TIME)
        super().handle_one_request()
        self.hurry(IDLE)  # until the next one begins

    def parse_request(self):
        """The head is there."""
        good = super().parse_request()
        self.server.silent.pop(self.connection, None)
        self.hurry()
        return good

    def log_message(self, *_):
        """Nothing: the address contains the secret."""

    def send_error(self, code, *_):
        """For what is no proper request. The answer of the base class tells strangers what runs here."""
        self.refuse(code)

    def head(self, code, length, headers=None):
        self.send_response_only(code)
        for name, value in {**HEADERS, "Content-Length": str(length), **(headers or {})}.items():
            self.send_header(name, value)
        self.end_headers()

    def refuse(self, code):
        """Ends the connection, because what was sent along has not been read. If that is still on its way when the connection
        closes, Windows on the other side throws the answer away. So this waits a moment until the other side has closed it."""
        self.close_connection = True
        self.head(code, 0, {"Connection": "close"})
        self.connection.shutdown(socket.SHUT_WR)
        self.hurry(REFUSED)
        for _ in range(16):
            if not self.rfile.read1(BLOCK):
                break

    def reply(self, value):
        body = json.dumps(value).encode()
        self.head(200, len(body), {"Content-Type": "application/json"})
        self.wfile.write(body)

    def length(self, most):
        n = int(self.headers["Content-Length"])
        if not 0 <= n <= most:
            raise ValueError
        return n

    def deliver(self, path):
        """-> whether all of it has gone out"""
        try:
            file = open(path, "rb")  # noqa: SIM115
        except OSError:  # moved or locked in the meantime
            return self.refuse(404)
        self.server.sending.add(self)
        self.connection.settimeout(STALLED)
        try:
            with file:
                return self.send(file, path)
        finally:
            self.connection.settimeout(IDLE)
            self.server.sending.discard(self)

    def send(self, file, path):
        info = os.fstat(file.fileno())
        size, tag = info.st_size, f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
        part = _part(self.headers.get("Range", ""), size) if self.headers.get("If-Range", tag) == tag else None
        start, stop = part or (0, size)
        if part and start >= stop:
            return self.head(416, 0, {"Content-Range": f"bytes */{size}"})
        self.head(206 if part else 200, stop - start, {
            "Content-Type": type_of(path), "ETag": tag, "Accept-Ranges": "bytes",
            "Content-Disposition": f"attachment; filename*={encode_rfc2231(path.name, 'utf-8')}",
            **({"Content-Range": f"bytes {start}-{stop - 1}/{size}"} if part else {}),
        })
        file.seek(start)
        while start < stop and (block := file.read(min(stop - start, BLOCK))):
            self.wfile.write(block)
            start += len(block)
            self.share.moved(start, size, path.name)
        self.close_connection |= start < stop  # the file has become shorter: the iPhone must not wait for the rest
        return start >= stop


class _Handler(Handler):
    ROUTES = tuple((method, re.compile(path), name) for method, path, name in (
        ("GET", "", "page"), ("GET", "state", "state"), ("GET", "file/([0-9]{1,4})", "file"),
        ("POST", "event", "event"), ("POST", "paste", "paste"), ("POST", "begin", "begin"), ("PUT", "up/([0-9]{1,4})/([0-9]{1,15})", "up"),
    ))

    def dispatch(self):
        self.share = self.server.share
        m = re.fullmatch(r"/([^/?]*)/([^?]*)(\?.*)?", self.path)
        if not m or not self.share.admit(m[1], self.client_address[0]):
            return self.refuse(404)
        name, numbers = next(((n, hit.groups()) for method, path, n in self.ROUTES if method == self.command and (hit := path.fullmatch(m[2]))), ("", ()))
        if not name or (self.share.over and name not in ("page", "state", "event")):
            return self.refuse(404)
        try:
            return getattr(self, name)(*map(int, numbers))
        except (ValueError, LookupError, TypeError, RecursionError):  # nothing our page sends
            return self.refuse(400)

    do_GET = do_POST = do_PUT = dispatch

    def json(self, most=2**14):
        return json.loads(self.rfile.read(self.length(most)))

    def page(self):
        nonce = secrets.token_urlsafe(12)
        body = PAGE.read_bytes().replace(b"{nonce}", nonce.encode())
        self.head(200, len(body), {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                       "media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        })
        self.wfile.write(body)

    def state(self):
        self.reply(self.share.state())

    def event(self):
        name = self.json()["name"]
        if name not in EVENTS:
            raise ValueError
        self.share.happened(name)
        self.reply(self.share.life())

    def paste(self):
        text = self.json(MAX_TEXT)["text"]
        if not isinstance(text, str):
            raise TypeError
        self.share.paste(text)
        self.reply({})

    def begin(self):
        asked = self.json()
        name, size = asked["name"], asked["size"]
        if not (isinstance(name, str) and isinstance(size, int) and size >= 0):
            raise TypeError
        self.reply(self.share.begin(name, size, asked["modified"], asked["nth"]))

    def up(self, number, at):
        if self.share.take(number, at, self.rfile, self.length(MAX_BYTES)):
            self.reply({})
        else:
            self.refuse(409)

    def file(self, number):
        self.deliver(self.share.files[number][0])  # only what is on the list: nothing from outside is ever used as a path


def _do(phone, spec):
    for step in parse(spec):
        phone.do(step)


def _open(phone, back, kind, **more):
    """Opens a page in a Safari tab of its own, so that the tabs of the person stay as they are."""
    with turn:
        before = phone.screen()
        share = Share(kind, **more)
        share.before = before
        address = f"key cmd+l; type {quote(share.url)}; key enter"
        try:
            for spec in (f"open Safari; key cmd+t; {address}", address):
                _do(phone, spec)
                if share.wait("ready", OPEN_TIME):
                    return share
            raise PhoneError("PAGE_NOT_OPENED", "is the iPhone in the same Wi-Fi as this PC, and does the Windows firewall let MirrorHand through?")
        except Exception:
            _leave(share, phone, back)
            raise


def _press(share, phone, keys, event):
    """Presses the keys on the page. The second time after a tap into its middle, which is one large field or button."""
    for tap in ("", f"tap {WIDTH / 2:g} {share.before.height / 2:.0f}; "):
        if share.visible:  # otherwise the person is somewhere else, and keys and taps would land there
            _do(phone, f"{tap}key {keys}")
            if share.wait(event, KEY_TIME):
                return
    raise PhoneError("CLIPBOARD_FAILED", "the page did not react: the clipboard of the iPhone is empty, or another app came to the front")


def _leave(share, phone, back):
    """Closes the tab and returns to the app from before. -> whether it is there. What was exchanged counts, so this never fails."""
    share.close()
    with contextlib.suppress(PhoneError):
        if share.visible:  # otherwise it would be someone else's tab
            _do(phone, "key cmd+w")
        return back(phone, share.before)
    return False


def _words(screen):
    """Without the status bar, which looks the same everywhere."""
    return {word for e in screen.elements if e.y > 70 for word in e.text.split() if len(word) > 2}


def alike(before, now):
    """Whether it is the same page: at least half of the words are there again. The rest may have changed in the meantime."""
    words = _words(before)
    return bool(words) and 2 * len(words & _words(now)) >= len(words)


def go_back(phone, before):
    """From Safari to the app from before. -> whether its screen is there again. Not yet tried on a device.

    iOS sorts apps by their last use, so the app from before is one step away: a swipe to the right along the lower edge,
    or the card to the left in the app switcher. The screen shows whether it has worked.
    """
    safari = phone.screen()
    if alike(before, safari):  # it was Safari itself: closing the tab was enough
        return True
    low = before.height - 8
    _do(phone, f"swipe 130 {low:.0f} 430 {low:.0f} ms=150")
    now = phone.screen()
    if not alike(before, now) and alike(safari, now):  # not on some other screen, perhaps the right app with new content. Better stay than wander on
        _do(phone, "apps")
        edge = _card(safari, phone.screen())
        if edge is None or edge < BESIDE:  # a touch would hit what the person has open in Safari
            return False
        _do(phone, f"tap {edge / 2:.0f} {before.height / 2:.0f}")
        now = phone.screen()
    return alike(before, now)


def _card(page, now):
    """The left edge of this page while it is a card in the app switcher, None if it is not one: then its texts would be smaller and closer
    together, all by the same measure."""
    old, new = ({e.text: e for e in screen.elements if e.text and e.y > 70} for screen in (page, now))
    both = sorted(((old[text], new[text]) for text in old.keys() & new.keys()), key=lambda pair: pair[0].y)
    if len(both) < 3 or both[-1][0].y - both[0][0].y < 100:  # too little to say
        return None
    (top, up), (bottom, down) = both[0], both[-1]
    size = (down.y - up.y) / (bottom.y - top.y)
    edge = statistics.median(e.x - size * o.x for o, e in both)
    fits = [math.dist((e.x, e.y), (edge + size * o.x, up.y + size * (o.y - top.y))) < 15 for o, e in both]
    return edge if 0.4 < size < 0.9 and sum(fits) * 3 >= len(fits) * 2 else None


def send_files(paths, phone, *, host=None, back=go_back, on_progress=None):
    """Shows the files on the iPhone, where the person saves them. Returns once the page is open; go on with finish(). on_progress: see Share."""
    return _open(phone, back, "files", files=paths, host=host, on_progress=on_progress)


def receive_files(phone, folder=None, *, host=None, back=go_back, on_progress=None):
    """Lets the person choose photos and files on the iPhone. They land in the folder, by default Downloads. on_progress: see Share."""
    return _open(phone, back, "upload", folder=folder, host=host, on_progress=on_progress)


def finish(share, phone, *, back=go_back):
    """Waits until the person taps «Done» or the page expires, returns to the app from before and gives what has arrived."""
    share.wait("done")
    with turn:
        if share.visible:
            _leave(share, phone, back)
    return share.clip


def _visit(phone, back, keys, first, last, kind, **more):
    """Opens a page, presses the keys there and returns. -> what has arrived, and whether the app from before is in front again"""
    share = _open(phone, back, kind, **more)
    try:
        _press(share, phone, keys, first)
        while not share.wait(last, 1.0):
            if share.wait("failed", 0) or share.over or not share.visible:
                raise PhoneError("CLIPBOARD_FAILED", "not everything has arrived")
    finally:
        there = _leave(share, phone, back)
    return share.clip, there


def is_typed(text, can_type=str.isascii):
    """Whether this text goes over Bluetooth, key by key, and not over the Wi-Fi."""
    return len(text) <= MAX_TYPED and can_type(text) and not NOT_TYPED.search(text)


def text_to_phone(text, phone, *, can_type=str.isascii, copy=None, host=None, back=go_back):
    """Puts the text where the cursor is on the iPhone. can_type: whether the keyboard layout in use has all characters of a text.
    copy: another way into the clipboard of the iPhone; says whether the app from before is in front again, None if it has not worked.

    -> «typed», «pasted», or «copied»: it is in the clipboard of the iPhone, but the app from before did not come back for sure.
    """
    if len(text.encode("utf-8", "replace")) > MAX_TEXT:
        raise PhoneError("TOO_LARGE", f"at most {MAX_TEXT >> 20} MB of text")
    with turn:
        if is_typed(text, can_type):
            _do(phone, f"type {quote(text)}")
            return "typed"
        there = copy(text) if copy else None
        if there is None:
            there = copy_to_phone(text, phone, host=host, back=back)
        if not there:
            return "copied"
        _do(phone, "key cmd+v")
        return "pasted"


def copy_to_phone(text, phone, *, host=None, back=go_back):
    """Puts a text into the clipboard of the iPhone. -> whether the app from before is in front again"""
    with turn:
        return _visit(phone, back, "cmd+a cmd+c", "copied", "copied", "copy", text=text, host=host)[1]


def from_phone(phone, folder=None, *, host=None, back=go_back):
    """What was copied on the iPhone last. Pictures land in the folder, by default Downloads."""
    with turn:
        return _visit(phone, back, "cmd+v", "pasting", "pasted", "paste", folder=folder, host=host)[0]
