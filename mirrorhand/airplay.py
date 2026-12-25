# SPDX-License-Identifier: FSL-1.1-MIT
"""The AirPlay receiver: runs UxPlay, copies its pictures into shared memory and keeps it alive.

UxPlay is a program of its own (GPL) and gets no window here. Its video pipeline ends in a pipe, each picture
with a small header (GStreamer Data Protocol). The pipe is read straight into shared memory, without a copy in between.
"""

import contextlib
import ctypes
import ctypes.wintypes as W
import logging
import math
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from mirrorhand import store
from mirrorhand.frames import ASLEEP, CONNECTING, LIVE, LOST, NOBODY, NOW, SLOT_SIZE, SOON, WAITING, Publisher

log = logging.getLogger("airplay")

NAME = "MirrorHand"
DECODER = "d3d11h264dec"
SIZE, FPS = "2560x1440", 60  # what the PC offers; the iPhone fits its picture into it: 666 x 1440, sharp and still under 110 ms
GDP_HEADER = 62
BUFFER, CAPS = 1, 2  # packet types
BEAT = 0.5  # s
LOOK = 5.0  # s between two looks at the network
MDNS = "224.0.0.251", 5353
ANNOUNCE = 20.0  # s between two announcements. An iPhone forgets the address of this PC after 120, and a Wi-Fi loses some of what goes to everybody
GOODBYE = 5.0  # s for the threads to end
SLEPT = 30.0  # s; after such a gap between two beats the PC was asleep
# s. GStreamer makes a list of its plugins at the first start, while the virus scanner reads every file: 3 to 78 s on one PC, depending on its load.
# UxPlay needs the same list, so there is no use in going on without it.
FIRST_LOOK = 300.0
PREPARES = "it is getting ready, which can take minutes at the first start"
PATIENCE = 15.0  # s from choosing MirrorHand on the iPhone to the first picture; it takes 2
MSYS2 = Path(r"C:\msys64\ucrt64\bin")
FIRST = subprocess.HIGH_PRIORITY_CLASS  # the iPhone hangs up if nobody answers for some seconds, as happened on a PC that was busy for hours

_PRIVATE = re.compile(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}|\b\d{1,3}(\.\d{1,3}){3}\b|\b[0-9a-fA-F]{0,4}(:[0-9a-fA-F]{0,4}){4,}\b")
_CLIENT = re.compile(r"connection request from (.*?)\s+\(([^()]*)\) with deviceID(?: = ([^\s(]\S*))?")
_SOCKET = re.compile(r"(Accepted IPv\d client|Connection closed) on socket (\d+)")
_ANSWERED = re.compile(r"pair-setup-pin|pair-pin-setup")
_ENDED = re.compile("running is no longer true|raop_rtp_mirror stopping|lost connection with client")  # the last one alone if the PC has slept
_SILENT = re.compile(r"(\d+) seconds since last client feedback")


def find_uxplay():
    """The receiver in our folder. Only MirrorHand from its source, with start.cmd beside it, also takes the one in MSYS2: on a PC without MSYS2,
    every user may create that folder, and their program would then run in the name of this person."""
    own, root = os.environ.get("MIRRORHAND_UXPLAY"), Path(__file__).resolve().parents[1]
    source = (root / "start.cmd").exists()
    places = [Path(own)] if own else [root / "uxplay" / "bin", *[MSYS2] * source]
    for place in places:
        if (place / "uxplay.exe").exists():
            return place / "uxplay.exe"
    raise FileNotFoundError(f"UxPlay is missing: {places[0]}. {'Run build.cmd first' if source else 'Install MirrorHand again'}.")


def new_pin():
    return str(1000 + secrets.randbelow(9000))  # no leading zero: UxPlay reads the PIN as a number


def identity():
    """Random, lasting address of this receiver.

    Without it UxPlay takes the address of the first network adapter. With WSL or Hyper-V that is a virtual one that
    changes with every restart: the iPhone then takes the PC for a new one and asks for the PIN again.
    """
    known = store.load("receiver.json", {}).get("id", "")
    if re.fullmatch(r"02(:[0-9a-f]{2}){5}", known):
        return known
    new = ":".join(["02", *(f"{b:02x}" for b in secrets.token_bytes(5))])  # 02: self-assigned, belongs to no maker
    store.save("receiver.json", {**store.load("receiver.json", {}), "id": new})
    return new


def way_out():
    """This PC's address in the network it reaches the internet through, None without a network. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, contextlib.suppress(OSError):
        s.connect(("192.0.2.1", 9))  # an address reserved for examples
        return s.getsockname()[0]


def question(kind):
    """«Who offers this kind of service?», as in RFC 1035 and 6762."""
    name = b"".join(bytes([len(part)]) + part for part in (kind, b"_tcp", b"local"))
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + name + struct.pack(">BHH", 0, 12, 1)


def announce(address):
    """Lets UxPlay tell the whole network once more that it is there. By itself it does so only at its start and when somebody asks.
    So this PC asks, with a reach of 0: the questions stay inside it, only the answers go out."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, contextlib.suppress(OSError):  # the network may have gone meanwhile
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 0)
        for kind in b"_airplay", b"_raop":
            s.sendto(question(kind), MDNS)


def _free(port):
    for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        with socket.socket(socket.AF_INET, kind) as s:
            try:
                s.bind(("", port))
            except OSError:
                return False
    return True


def ports():
    """The first of three neighbouring ports, always the same ones.

    The iPhone remembers where it has found a receiver. UxPlay would take other ports after every start, and the next
    attempt to connect would go to the old ones and fail.
    """
    known = store.load("receiver.json", {}).get("port")
    for port in [known, *(20_000 + secrets.randbelow(20_000) for _ in range(50))]:
        if isinstance(port, int) and 1024 <= port <= 65_533 and all(_free(port + i) for i in range(3)):
            if port != known:
                store.save("receiver.json", {**store.load("receiver.json", {}), "port": port})
            return port
    raise OSError("no free network ports")


def environment(exe):
    """UxPlay finds its DLLs through PATH and keeps its key and the list of known iPhones in HOME: our folder, in which Receiver starts it. By its name
    it would not find that folder if a user is called Иван: it reads the name in the code page of Windows, which knows only some letters.

    Another GStreamer on this PC must not get in the way: it can name its own folders for plugins, and all of them share one list of plugins.
    """
    env = {name: value for name, value in os.environ.items() if not name.startswith(("GST_PLUGIN", "GST_REGISTRY"))}
    env["PATH"] = f"{exe.parent};{env.get('PATH', '')}"
    env["HOME"] = "."
    env["GST_REGISTRY_1_0"] = str(store.home() / "gstreamer.bin")
    return env


def _knows_an_iphone():
    """UxPlay writes down who has typed the PIN, and does not ask them again."""
    with contextlib.suppress(OSError):
        return (store.home() / ".uxplay.register").stat().st_size > 0
    return False


def has_fast_decoder(exe):
    """Ask first: without the decoder UxPlay keeps running without an error and never delivers a picture."""
    inspect = exe.with_name("gst-inspect-1.0.exe")
    try:
        ask = [str(inspect), "--exists", DECODER]
        return subprocess.run(ask, env=environment(exe), stdin=subprocess.DEVNULL, capture_output=True, timeout=FIRST_LOOK).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def command(exe, pin, pipe, fast=True, name=NAME, size=SIZE, fps=FPS, sound=True):
    # The usual decoder holds back several pictures. IceScreen Touch (MIT) measured 255 ms with it, 60 ms with this one.
    decoder = ["-vd", f"{DECODER} compliance=flexible"] if fast else []
    convert = "d3d11convert ! d3d11download" if fast else "videoconvert"
    # UxPlay appends «videoscale ! fakesink». The queue drops old pictures, so that a slow reader never delays new ones.
    tap = (f"{convert} ! video/x-raw,format=BGRx ! tee name=t ! queue leaky=downstream max-size-buffers=1 ! gdppay ! "
           f"filesink location=//./pipe/{pipe} buffer-mode=unbuffered sync=false async=false t. ! queue leaky=downstream max-size-buffers=1")
    return [
        str(exe), "-n", name, "-nh", "-m", identity(), "-pin", pin,
        "-reg",  # remembers the iPhone, so it needs the PIN only once
        "-key",  # random key; otherwise UxPlay derives it from the address, which everybody in the network sees
        "-p", str(ports()),
        "-s", f"{size}@{fps}", "-fps", str(fps), "-vsync", "no",  # show every picture at once instead of waiting for the sound
        *decoder, "-vc", tap, "-vs", "fakesink", *([] if sound else ["-as", "0"]),
    ]


class _Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [
        ("times", ctypes.c_int64 * 2), ("flags", W.DWORD), ("sizes", ctypes.c_size_t * 2), ("processes", W.DWORD),
        ("affinity", ctypes.c_size_t), ("classes", W.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
    ]


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.CreateNamedPipeW.restype = W.HANDLE
    k.SetInformationJobObject.argtypes = W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD
    k.AssignProcessToJobObject.argtypes = W.HANDLE, W.HANDLE
    k.CreateNamedPipeW.argtypes = W.LPCWSTR, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, ctypes.c_void_p
    k.ConnectNamedPipe.argtypes = W.HANDLE, ctypes.c_void_p
    k.ReadFile.argtypes = W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p
    k.CloseHandle.argtypes = (W.HANDLE,)
    return k


_k = _kernel()
ERROR_PIPE_CONNECTED = 535


_CTRL_C = """
import ctypes, sys
k = ctypes.windll.kernel32
k.FreeConsole()
sys.exit(not (k.AttachConsole(int(sys.argv[1])) and k.SetConsoleCtrlHandler(None, True) and k.GenerateConsoleCtrlEvent(0, 0)))
"""


def end(process, patience=3.0):
    """Let UxPlay say goodbye in the network, otherwise the iPhone goes on offering it for up to 75 minutes.

    It only listens to Ctrl+C in its own console, which has no window. A program can be in one console at a time, so
    another one sends it. Raises nothing: if Windows cannot end the process, that is in the log, and the next call tries it again.
    """
    if process.poll() is None:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run([sys.executable, "-c", _CTRL_C, str(process.pid)], creationflags=subprocess.CREATE_NO_WINDOW, timeout=patience, check=True)
            process.wait(patience)
    if process.poll() is None:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            process.terminate()
            process.wait(10)
    if process.poll() is None:  # for example while a driver holds it. That must not end MirrorHand
        log.error("UxPlay, process %d, does not end", process.pid)


def tie(process, children=True):
    """Windows ends the process together with this program, even if this program crashes. children: also what the process has started itself.

    Returns the handle that holds them together. Windows closes it when this program ends, and that ends the process. If it cannot be tied, it is ended.
    """
    job, limits = _k.CreateJobObjectW(None, None), _Limits(flags=0x2000 if children else 0x3000)  # KILL_ON_JOB_CLOSE, SILENT_BREAKAWAY_OK
    if not (job and _k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and _k.AssignProcessToJobObject(job, int(process._handle))):
        error = ctypes.WinError(ctypes.get_last_error())
        process.kill()
        _k.CloseHandle(job)
        raise error
    return job


def untie(job):
    """After the process has ended."""
    _k.CloseHandle(job)


class Pipe:
    """Reading end of a named pipe for one writer on this PC."""

    def __init__(self, name):
        inbound, bytes_no_remote, unlimited = 0x1, 0x8, 255
        self.handle = _k.CreateNamedPipeW(rf"\\.\pipe\{name}", inbound, bytes_no_remote, unlimited, 0, 1 << 20, 0, None)
        if self.handle == W.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

    def connect(self):
        """Wait for the writer. False if the pipe was closed meanwhile."""
        return bool(_k.ConnectNamedPipe(self.handle, None)) or ctypes.get_last_error() == ERROR_PIPE_CONNECTED

    def read_into(self, address, size):
        """Fill size bytes at address. False if the writer has gone."""
        done, got = 0, W.DWORD()
        while done < size:
            if not _k.ReadFile(self.handle, address + done, size - done, ctypes.byref(got), None) or not got.value:
                return False
            done += got.value
        return True

    def close(self):
        _k.CloseHandle(self.handle)


def caps_size(caps):
    """(width, height) from a GStreamer description such as video/x-raw, format=(string)BGRx, width=(int)500, …"""
    found = [re.search(rf"\b{key}=\(int\)(\d+)", caps) for key in ("width", "height")]
    if "format=(string)BGRx" not in caps or not all(found):
        raise ValueError(f"unexpected picture format: {caps[:120]}")
    return tuple(int(m[1]) for m in found)


def copy_pictures(pipe, publisher, lock):
    """Read packets until the writer goes. Returns the number of pictures."""
    since = time.monotonic()  # the writer has just opened the pipe
    try:
        return _copy_packets(pipe, publisher, lock, since)
    finally:
        publisher.closed(since)


def _copy_packets(pipe, publisher, lock, since):
    head, waste = ctypes.create_string_buffer(GDP_HEADER), ctypes.create_string_buffer(1 << 16)
    size, n = None, 0
    while pipe.read_into(ctypes.addressof(head), GDP_HEADER):
        kind, length = struct.unpack_from(">HI", head, 4)
        stride = length // size[1] if size and kind == BUFFER and size[1] else 0
        if stride and stride * size[1] == length <= SLOT_SIZE and stride >= size[0] * 4:
            with lock:  # a second pipeline of UxPlay may still finish while the next one starts
                if not pipe.read_into(publisher.begin(), length):
                    return n
                publisher.publish(*size, stride, since=since)
            n += 1
            continue
        text = b""
        while length:
            part = min(length, len(waste))
            if not pipe.read_into(ctypes.addressof(waste), part):
                return n
            text += waste.raw[:part] if kind == CAPS else b""
            length -= part
        if kind == CAPS:
            size = caps_size(text.decode("utf-8", "replace"))
            log.info("picture %d x %d", *size)
    return n


class Receiver:
    """Runs UxPlay until stop(). Starts it again when it ends, with growing pauses if that happens at once."""

    def __init__(self, publisher=None, make_command=None, **options):
        self.publisher = publisher or Publisher()
        self.pin = new_pin()
        self.options, self.stale = options, False  # for command(); stale: UxPlay still runs with other ones
        self.make_command = make_command or self._command
        self.process = None
        self.problem = PREPARES  # why there is no receiver
        self.asked = 0.0  # when an iPhone last chose this PC
        self.sender = None  # (id, name, model) of the iPhone that has asked to connect as the last one
        self.shown = None  # the same, but only while its picture is there: by then it has been let in
        self.began = 0.0  # when the picture of shown began, time.time(); 0.0 while there is none. A new time for each mirroring, also of the same iPhone
        self.asks_pin = None  # since when an iPhone waits for the PIN, time.monotonic(); None while none does
        self.sockets = set()  # the connections that are open, by their numbers
        self.on_pin = lambda: None  # called from a thread when an iPhone asks for the PIN
        self.on_change = lambda: None  # called from a thread whenever shown or began is another one
        self.announced = -math.inf  # when it was last announced
        self.stopping, self.threads = threading.Event(), []
        self.lock = threading.Lock()
        self.pipe_name = f"MirrorHand-{os.getpid()}-{secrets.token_hex(8)}"

    def _command(self, pipe):
        exe = find_uxplay()
        return command(exe, self.pin, pipe, fast=has_fast_decoder(exe), **self.options), environment(exe)

    def start(self):
        self.publisher.tell(state=WAITING, pin=self.pin)
        self._tell_pin()
        self.publisher.rest()  # whoever looks for this PC in the list of the iPhone now would not find it
        self.threads = [threading.Thread(target=work, name=f"airplay{work.__name__}", daemon=True) for work in (self._run, self._beat, self._listen)]
        for thread in self.threads:
            thread.start()

    def stop(self):
        self.stopping.set()
        if self.process:
            end(self.process)
        with contextlib.suppress(OSError), open(rf"\\.\pipe\{self.pipe_name}", "wb"):
            pass  # wakes the thread that waits for a writer
        for thread in self.threads:
            thread.join(GOODBYE)  # they still write into the shared memory

    def hang_up(self):
        """End the mirroring. The receiver is back a second later."""
        if self.process:
            end(self.process)

    def change(self, **options):
        """Other options for command(). They count at once, or if an iPhone is mirrored, as soon as it stops."""
        if options != self.options:
            self.options, self.stale = options, self.process is not None
            if self.stale and self.publisher.state == WAITING:
                self.hang_up()

    def _beat(self):
        here, last = way_out(), time.monotonic()
        looked, elsewhere = last, None  # elsewhere: the process of UxPlay that iPhones no longer find, because it has announced itself before a change
        while not self.stopping.wait(BEAT):
            if self.process:
                self.publisher.beat()
            with self.publisher.lock:  # otherwise heard() could change the sender in between
                began = self.publisher.began if self.sender else 0.0
                shown = self.sender if began else None
            if (shown, began) != (self.shown, self.began):
                self.began, self.shown = began, shown
                self.on_change()
            before, last = last, time.monotonic()
            if last - before > SLEPT:
                here = None  # iPhones have forgotten this PC meanwhile
            if last - looked > LOOK:  # also during a mirroring: afterwards the network can look as if it had never been away
                there, looked = way_out(), last
                if there != here:
                    elsewhere = self.process
                here = there
            if elsewhere and here and self.publisher.state == WAITING:  # UxPlay announces itself only when it starts, and only in the network of that moment
                log.info("this PC is in another network now, or in the same one again")
                # In a thread, because it takes seconds, too long between two beats. Not hang_up(): a new UxPlay may have started meanwhile
                threading.Thread(target=end, args=(elsewhere,), name="airplay_hang_up", daemon=True).start()
                elsewhere = None
            self._announce(here)
            with self.publisher.lock:
                if self.publisher.state == CONNECTING and time.monotonic() - self.asked > PATIENCE:
                    self.publisher.update(state=WAITING)  # not tell(): no mirroring has ended, so a first picture that comes after all counts at once

    def _announce(self, here):
        """Again and again while it waits, and at once when it begins to."""
        if not (here and self.process and self.publisher.state == WAITING):
            self.announced = -math.inf
        elif time.monotonic() - self.announced > ANNOUNCE:
            self.announced = time.monotonic()
            announce(here)

    def _listen(self):
        """One pipe end is always free: UxPlay opens a new one for each video pipeline."""
        while not self.stopping.is_set():
            pipe = Pipe(self.pipe_name)
            if pipe.connect() and not self.stopping.is_set():
                threading.Thread(target=self._copy, args=(pipe,), name="airplay_copy", daemon=True).start()
            else:
                pipe.close()

    def _copy(self, pipe):
        try:
            log.info("video ended after %d pictures", copy_pictures(pipe, self.publisher, self.lock))
        except ValueError as e:
            log.error("%s", e)
        finally:
            pipe.close()

    def _run(self):
        pause = 1.0
        while not self.stopping.is_set():
            began = time.monotonic()
            try:
                self.stale = False
                args, env = self.make_command(self.pipe_name)
                if self.stopping.is_set():  # the first command takes seconds on a busy PC
                    return
                _k.SetConsoleCtrlHandler(None, False)  # UxPlay inherits whether Ctrl+C counts, and end() needs it
                self.process = subprocess.Popen(args, cwd=store.home(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW | FIRST)
                job = tie(self.process)
                self.publisher.beat()
                self.problem = ""
                with self.process.stdout as out:
                    for line in out:
                        self.heard(line.decode("utf-8", "replace").rstrip())
                code = self.process.wait()
                untie(job)
                if not self.stopping.is_set():
                    log.warning("UxPlay ended with code %s", code)
            except OSError as e:
                self.problem = str(e)
                log.error("UxPlay does not start: %s", e)
            self.publisher.tell(state=WAITING)
            self.asks_pin, self.sockets = None, set()
            self._tell_pin()
            pause = 1.0 if time.monotonic() - began > 60 else min(pause * 2, 30.0)
            self.stopping.wait(pause)

    def _tell_pin(self):
        """For the window, which shows the PIN when it is needed. An iPhone asks for it before it connects, so nobody can wait for the question: until
        UxPlay has written down the first iPhone, there will be one."""
        self.publisher.tell(wants_pin=NOW if self.asks_pin else NOBODY if _knows_an_iphone() else SOON)

    def _hear_pin(self, line):
        """UxPlay says that it is asked for the PIN, but not by whom. The question counts until somebody answers it or nobody is connected any more."""
        if found := _SOCKET.search(line):
            (self.sockets.discard if "closed" in found[1] else self.sockets.add)(found[2])
        if "CLIENT MUST NOW ENTER PIN" in line:
            self.asks_pin = time.monotonic()
            log.info("an iPhone asks for the PIN")
            self.on_pin()
        elif not self.sockets or _ANSWERED.search(line) or _CLIENT.search(line):
            self.asks_pin = None

    def heard(self, line):
        """Read the state from what UxPlay prints."""
        self._hear_pin(line)
        self._tell_pin()
        if found := _CLIENT.search(line):
            self.asked = time.monotonic()
            with self.publisher.lock:  # together, because until then the picture was from another one
                self.publisher.tell(state=CONNECTING, name=found[1].strip(), model=found[2].strip())
                self.sender = found[3] and (found[3], found[1].strip(), found[2].strip())
            log.info("an iPhone connects")
        elif found := _SILENT.search(line):
            if int(found[1]) >= 2 and self.publisher.state == LIVE:
                self.publisher.tell(state=LOST)
                log.warning("nothing from the iPhone for %s s", found[1])
        elif "video paused by client" in line:  # this line and the next come from uxplay/asleep.patch
            self.publisher.tell(state=ASLEEP)
            log.info("the iPhone is locked")
        elif "video resumed by client" in line:
            self.publisher.tell(state=LIVE)
        elif found := _ENDED.search(line):
            self.publisher.tell(state=WAITING)
            log.info("the connection to the iPhone broke off" if "lost" in found[0] else "the iPhone stopped mirroring")
            if self.stale:
                self.hang_up()
        elif re.search(r"error|fail|warning|unable|cannot", line, re.IGNORECASE):
            log.warning("UxPlay: %s", _PRIVATE.sub("…", line)[:300])
