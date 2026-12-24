# SPDX-License-Identifier: FSL-1.1-MIT
"""Sockets to the services of a paired iPhone, and a service of this PC that the iPhone connects to. Bluetooth Classic, through Winsock.

Python knows such sockets, but only by the number of their channel. The iPhone chooses it anew, so Windows has to look it up: connect() does
that by itself if it gets the service and no channel. For that, and to announce the own service, Winsock is called directly.
The structures are those of ws2bth.h and winsock2.h, https://learn.microsoft.com/windows/win32/bluetooth/bluetooth-and-connect
"""

import contextlib
import ctypes
import queue
import re
import socket
import struct
import threading
import uuid
import winreg
from ctypes import wintypes

from mirrorhand.model import PhoneError

MESSAGES, CONTACTS, REPORTS = 0x1132, 0x112F, 0x1133  # Message Access Server and Phonebook Access on the iPhone, Message Notification on this PC
PROFILE = 0x1134  # of both that have to do with messages
CONNECT = 12.0  # s; it took 40 ms on an iPhone 13, but looking up a service can take seconds
ANY = 0xFFFFFFFF  # as channel: Windows chooses
AF_BTH, NS_BTH = 32, 16
SOL_RFCOMM, ENCRYPT, AUTHENTICATE = 3, 2, 0x80000001 - (1 << 32)  # options; the last one as Python wants it, with a sign
REGISTER, DELETE = 0, 2
OFF = 10047, 10050  # no Bluetooth in this PC, or it is off
AWAY = 121, 10051, 10053, 10054, 10060, 10064, 10065
MISSING = 10049, 10061, 10108, 10110  # connected, but without this service
IN_USE = 10048  # 0x80072740: another program on this PC has this connection
NOT_OFFERED = {MESSAGES: "NO_MESSAGES", CONTACTS: "NO_CONTACTS", REPORTS: "NO_MESSAGES"}
KNOWN = winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum"  # every device that Windows knows
THIS_PC = "{00000000-0000-0000-ffff-ffffffffffff}"  # the container of everything that is built into the PC
winsock = ctypes.WinDLL("ws2_32", use_last_error=True)
winsock.connect.argtypes = ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.ULONG), ("data", ctypes.c_void_p)]


class _Query(ctypes.Structure):
    """WSAQUERYSETW. Of all its fields, announcing a service needs four."""

    _fields_ = [("size", wintypes.DWORD), ("name", wintypes.LPWSTR), ("service", ctypes.c_void_p), ("version", ctypes.c_void_p),
                ("comment", wintypes.LPWSTR), ("space", wintypes.DWORD), ("provider", ctypes.c_void_p), ("context", wintypes.LPWSTR),
                ("protocols", wintypes.DWORD), ("protocol", ctypes.c_void_p), ("query", wintypes.LPWSTR), ("addresses", wintypes.DWORD),
                ("address", ctypes.c_void_p), ("flags", wintypes.DWORD), ("blob", ctypes.POINTER(_Blob))]


winsock.WSASetServiceW.argtypes = ctypes.POINTER(_Query), ctypes.c_int, wintypes.DWORD


def place(address, service, channel=0):
    """SOCKADDR_BTH, 30 bytes without gaps. Channel 0: Windows looks it up."""
    return struct.pack("<HQ16sL", AF_BTH, number(address), uuid.UUID(f"{service:08x}-0000-1000-8000-00805f9b34fb").bytes_le, channel)


def number(address):
    """A Bluetooth address as a number, in whatever way it was written."""
    return int(address.replace(":", ""), 16)


def classic(address):
    """The address of the same iPhone over Bluetooth Classic, or the given one if Windows knows no other. Empty for what is no address.

    As a keyboard and as headphones, an iPhone can have two addresses. Windows puts both into one container: that is how its settings show one device."""
    if not re.fullmatch("[0-9A-Fa-f]{12}", address.replace(":", "")):
        return ""
    mine = _containers(rf"BTHLE\Dev_{number(address):012x}")
    others = (m[1].lower() for m in (re.fullmatch("Dev_([0-9A-F]{12})", name, re.I) for name in _below("BTHENUM")) if m)
    return next((other for other in others if mine & _containers(rf"BTHENUM\Dev_{other}")), address)


def _containers(device):
    found = set()
    for name in _below(device):
        with contextlib.suppress(OSError), winreg.OpenKey(KNOWN[0], rf"{KNOWN[1]}\{device}\{name}") as key:
            found.add(str(winreg.QueryValueEx(key, "ContainerID")[0]).lower())
    return found - {THIS_PC}


def _below(place):
    with contextlib.suppress(OSError), winreg.OpenKey(KNOWN[0], rf"{KNOWN[1]}\{place}") as key:
        return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    return []


def failure(error, service):
    """What an error of Windows means here, as PhoneError."""
    if error == IN_USE:
        return PhoneError("PHONE_LINK", "another program on this PC holds this connection, most likely Phone Link by Microsoft: quit it")
    if error in OFF:
        return PhoneError("BLUETOOTH_OFF", f"Bluetooth on this PC is off or missing (error {error})")
    if error in MISSING:
        return PhoneError(NOT_OFFERED[service], f"the iPhone does not offer this service (error {error})")
    return PhoneError("NO_BLUETOOTH", f"the iPhone {'is out of reach' if error in AWAY else 'did not let this PC connect'} (error {error})")


def connect(address, service, wait=CONNECT):
    """A socket to this service of a paired device, encrypted. Raises PhoneError. Not for an event loop: it can take as long as wait."""
    try:
        s = _socket()
    except OSError as e:
        raise failure(e.errno, service) from None
    error = reach(s, place(address, service), wait)
    if error:
        s.close()
        raise failure(error, service)
    return s


def reach(s, where, wait):
    """connect() of Winsock with a time limit. Returns the number of the error, 0 without one.

    Windows looks up the service inside of this call, and nothing can interrupt that. So a thread waits for it, and is left alone if need be."""
    done, handle = queue.SimpleQueue(), s.fileno()
    threading.Thread(target=lambda: done.put(winsock.connect(handle, where, len(where)) and ctypes.get_last_error()), name="rfcomm", daemon=True).start()
    try:
        return done.get(timeout=wait)
    except queue.Empty:
        s.close()  # ends the attempt in Windows as well
        return 10060


def _socket():
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        s.setsockopt(SOL_RFCOMM, ENCRYPT, 1)  # Windows then refuses everything that is not paired and encrypted
        s.setsockopt(SOL_RFCOMM, AUTHENTICATE, 1)
    except OSError:
        s.close()
        raise
    return s


class Listener:
    """The service of this PC to which the iPhone reports new messages. Windows forgets it when the program ends."""

    def __init__(self, open_socket=_socket, anywhere=(socket.BDADDR_ANY, ANY - (1 << 32))):
        """Raises PhoneError. open_socket, anywhere: tests listen on 127.0.0.1"""
        self._announced = None
        try:
            self.socket = open_socket()
        except OSError as e:
            raise failure(e.errno, REPORTS) from None
        try:
            self.socket.bind(anywhere)
            self.socket.listen(1)
            self.channel = self.socket.getsockname()[1]
            self._announced = announce(record(self.channel))
        except OSError as e:
            self.close()
            raise failure(e.errno, REPORTS) from None

    def accept(self, wait):
        """(socket, address) of the next one that connects, None if nobody does in time or this has been closed."""
        try:
            self.socket.settimeout(wait)
            s, where = self.socket.accept()
        except OSError:  # TimeoutError is one of them
            return None
        return s, where[0]

    def close(self):
        self.socket.close()
        if self._announced:
            with contextlib.suppress(OSError):
                withdraw(self._announced)
            self._announced = None


# ---- What this PC tells about its service, in the format of the Service Discovery Protocol


def _element(kind, content):
    """kind: the byte for a type whose length follows in one byte"""
    return bytes((kind, len(content))) + content


def _sequence(*elements):
    return _element(0x35, b"".join(elements))


def _id(number):
    return struct.pack(">BH", 0x19, number)


def record(channel):
    """The entry of the service for reports: what it is, on which channel it listens, and which version it speaks."""
    attributes = (
        (0x0001, _sequence(_id(REPORTS))),
        (0x0004, _sequence(_sequence(_id(0x0100)), _sequence(_id(0x0003), bytes((0x08, channel))), _sequence(_id(0x0008)))),  # L2CAP, RFCOMM, OBEX
        (0x0005, _sequence(_id(0x1002))),  # can be found by everybody who browses
        (0x0006, _sequence(b"\x09en", b"\x09\x00\x6a", b"\x09\x01\x00")),  # the name is English, in UTF-8, and has the number 0x0100
        (0x0009, _sequence(_sequence(_id(PROFILE), b"\x09\x01\x04"))),  # version 1.4
        (0x0100, _element(0x25, b"MirrorHand")),
        (0x0317, b"\x0a" + (0x7F).to_bytes(4, "big")),  # what it understands: the first seven features
    )
    return _sequence(*(struct.pack(">BH", 0x09, number) + value for number, value in attributes))


def announce(entry):
    """Windows tells every paired device about this service from now on. Returns what withdraw() needs."""
    handle = wintypes.HANDLE()
    _set_service(REGISTER, handle, entry)
    return handle


def withdraw(handle):
    _set_service(DELETE, handle, b"")


def _set_service(what, handle, entry):
    version = wintypes.ULONG(1)
    # BTH_SET_SERVICE without gaps: where the version and the handle are, five numbers that stay 0, the length of the record, and the record.
    head = struct.pack("<QQ24xL", ctypes.addressof(version), ctypes.addressof(handle), len(entry))
    data = ctypes.create_string_buffer(head + entry)  # with one zero more at the end: the structure has room for at least one byte
    blob = _Blob(size=len(head) + max(1, len(entry)), data=ctypes.addressof(data))
    query = _Query(size=ctypes.sizeof(_Query), space=NS_BTH, blob=ctypes.pointer(blob))
    if winsock.WSASetServiceW(ctypes.byref(query), what, 0):
        raise OSError(ctypes.get_last_error(), "WSASetService")
