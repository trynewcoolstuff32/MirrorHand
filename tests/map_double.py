# SPDX-License-Identifier: FSL-1.1-MIT
"""The Bluetooth side of an iPhone for tests: messages (MAP), contacts (PBAP) and reports of new messages, over TCP on this PC.

It speaks as the iPhone 13 did whose packets are in fixtures/map_session.jsonl, and test_messages.py compares the two. It shares no code with
mirrorhand/obex.py: a mistake there must not cancel itself out here. An IPhone stands in for mirrorhand.rfcomm as well.
"""

import contextlib
import json
import re
import socket
import struct
import threading
import time
import uuid
import winreg
from html import escape
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mirrorhand import rfcomm
from mirrorhand.model import mistake

ADDRESS, OTHER = "00:15:5d:00:00:01", "00:80:5f:9b:34:fb"
MAP, PBAP, REPORTS = (bytes.fromhex(f"{start}{end}") for start, end in (
    ("BB582B40420C11DB", "B0DE0800200C9A66"), ("796135F0F0C511D8", "09660800200C9A66"), ("BB582B41420C11DB", "B0DE0800200C9A66")))
SESSION = [json.loads(line) for line in (Path(__file__).parent / "fixtures/map_session.jsonl").read_text("utf-8").splitlines()]
LISTING, MESSAGE, STATUS, WANTS, BOOK = ("x-bt/MAP-msg-listing", "x-bt/message", "x-bt/messageStatus", "x-bt/MAP-NotificationRegistration",
                                         "x-bt/phonebook")


def known(case, *devices):
    """Windows knows these devices during this test: (kind, address, container), as in its registry. The kinds are BTHLE and BTHENUM."""
    root, place = winreg.HKEY_CURRENT_USER, rf"Software\MirrorHand Test {uuid.uuid4().hex}"
    made = [place]
    for kind, address, container in devices:
        path = place
        for name in kind, f"Dev_{rfcomm.number(address):012X}", "7&1&0":
            path += f"\\{name}"
            winreg.CloseKey(winreg.CreateKey(root, path))
            made.append(path)
        with winreg.OpenKey(root, path, 0, winreg.KEY_SET_VALUE) as key:
            if container:
                winreg.SetValueEx(key, "ContainerID", 0, winreg.REG_SZ, container)
    for path in dict.fromkeys(made):  # the last one is cleared first
        case.addCleanup(_forget, root, path)
    patch = mock.patch.object(rfcomm, "KNOWN", (root, place))
    patch.start()
    case.addCleanup(patch.stop)


def _forget(root, path):
    with contextlib.suppress(FileNotFoundError):
        winreg.DeleteKey(root, path)


def body(op_after, kind="rx"):
    """The body of the packets of the recorded session whose bytes contain this text."""
    found = next(bytes.fromhex(s["hex"]) for s in SESSION if s["kind"] == kind and op_after.encode() in bytes.fromhex(s["hex"]))
    return found[found.index(b"\x49", 3 if found[0] == 0xA0 else 40) + 3:]


def read(sock):
    """One packet: (code, content). None at the end."""
    data = b""
    while len(data) < 3 or len(data) < struct.unpack(">H", data[1:3])[0]:
        with contextlib.suppress(OSError):
            if piece := sock.recv(1):
                data += piece
                continue
        return None
    return data[0], data[3:]


def packet(code, content=b""):
    return struct.pack(">BH", code, len(content) + 3) + content


def heads(content):
    found = {}
    while content:
        kind = content[0]
        size = 5 if kind >= 0xC0 else 2 if kind >= 0x80 else struct.unpack(">H", content[1:3])[0]
        found[kind], content = content[1 if kind >= 0x80 else 3:size], content[size:]
    return found


def bare(kind, value):
    return struct.pack(">BH", kind, len(value) + 3) + value


def params(data):
    found = {}
    while data:
        found[data[0]], data = data[2:2 + data[1]], data[2 + data[1]:]
    return found


class IPhone:
    def __init__(self):
        self.inbox, self.cards, self.photos = [], [], False  # inbox: the latest first
        self.sent, self.marked, self.asked = [], [], []  # what has arrived: messages, (handle, value), and the kinds of all requests
        self.refuse, self.silent, self.gone = {}, set(), set()  # {kind: code}; kinds to which it says nothing; kinds at which it hangs up
        self.missing = {}  # {service: error of Windows}
        self.reports, self.outcome, self.early = True, "SendingSuccess", False  # early: it reports before it answers
        self.others = []  # addresses that connect to the service of the PC before the iPhone does
        self.room, self.wait, self.version = 4000, threading.Event(), "1.0"
        self.wait.set()  # cleared: it answers later
        self.wrong = []  # what the PC should not have done
        self.count, self.open, self.pc, self.news, self.id = 0, [], None, None, 0x0F0E0D0C
        self.lock = threading.Lock()

    # In place of mirrorhand.rfcomm

    def connect(self, address, service, wait=0):
        assert rfcomm.number(address) == rfcomm.number(ADDRESS), "another device"
        if service in self.missing:
            raise rfcomm.failure(self.missing[service], service)
        with socket.create_server(("127.0.0.1", 0)) as server:
            mine = socket.create_connection(server.getsockname())
            theirs, _ = server.accept()
        with self.lock:
            self.open.append(theirs)
        threading.Thread(target=self._serve, args=(theirs, MAP if service == rfcomm.MESSAGES else PBAP), daemon=True).start()
        return mine

    def Listener(self):  # noqa: N802, a class there
        if rfcomm.REPORTS in self.missing:
            raise rfcomm.failure(self.missing[rfcomm.REPORTS], rfcomm.REPORTS)
        server = socket.create_server(("127.0.0.1", 0))
        self.pc = server.getsockname()
        callers = {}

        def accept(wait):
            try:
                server.settimeout(wait)
                s, where = server.accept()
            except OSError:
                return None
            return s, callers.setdefault(where[1], self.callers.pop(0) if self.callers else ADDRESS)

        self.callers = list(self.others)
        return SimpleNamespace(accept=accept, close=server.close, channel=self.pc[1])

    number = staticmethod(rfcomm.number)

    # The iPhone

    def put(self, name, number, text, ago=0.0, read="no", report=True):
        """A message arrives."""
        self.count += 1
        stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(time.time() - ago))
        sms = SimpleNamespace(handle=f"{0xA00000000000000 + self.count:X}", name=name, number=number, text=text, stamp=stamp, read=read)
        self.inbox.insert(0, sms)
        if report:
            self.report("NewMessage", sms.handle, "inbox")
        return sms

    def report(self, kind, handle, folder="sent"):
        if self.news:
            text = (f"<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>\r\n<MAP-event-report version=\"1.0\"><event type=\"{kind}\" handle=\"{handle}\" "
                    f"folder=\"telecom/msg/{folder}\" msg_type=\"SMS_GSM\"/></MAP-event-report>").encode()
            self.say_to_pc(0x82, b"\xcb\0\0\0\1" + bare(0x42, b"x-bt/MAP-event-report\0") + bare(0x4C, b"\x0f\1\0") + bare(0x49, text))

    def say_to_pc(self, code, content):
        with self.lock:
            self.news.sendall(packet(code, content))
            return read(self.news)

    def leave(self):
        """Out of reach."""
        with self.lock:
            for s in (*self.open, *filter(None, [self.news])):
                with contextlib.suppress(OSError):
                    s.shutdown(2)
                s.close()
            self.open, self.news = [], None

    def _serve(self, sock, target):
        try:
            self._talk(sock, target)
        except OSError:
            pass  # the PC hangs up when it likes
        except AssertionError as e:
            self.wrong.append(mistake(e))
        sock.close()
        with self.lock:
            if target == MAP and self.news:  # it reports only as long as somebody reads
                self.news.close()
                self.news = None

    def _talk(self, sock, target):
        folder, given, content = [], {}, b""
        while request := read(sock):
            code, rest = request
            if code == 0x80:
                self.asked.append("connect")
                refused = self.refuse.get("connect")
                assert heads(rest[4:]) == {0x46: target}
                sock.sendall(packet(refused or 0xA0, b"\x10\0" + struct.pack(">H", self.room) + (
                    b"" if refused else struct.pack(">BI", 0xCB, self.id) + bare(0x4A, target))))
                continue
            found = heads(rest[2:] if code == 0x85 else rest)
            assert found.get(0xCB) == struct.pack(">I", self.id), "without the number of the connection"
            if code == 0x85:
                folder.append(found[1].decode("utf-16-be").rstrip("\0"))
                self.asked.append(f"folder {folder[-1]}")
                sock.sendall(packet(self.refuse.get("folder", 0xA0)))
                continue
            given = {**found, **given}
            content += found.get(0x48, b"") + found.get(0x49, b"")
            if code == 0x02:
                sock.sendall(packet(0x90))
                continue
            if not self._answer(sock, code, given, content, folder):
                return
            given, content = {}, b""

    def _answer(self, sock, code, given, content, folder):
        """False: it hangs up."""
        kind, name = given[0x42].decode().rstrip("\0"), given.get(1, b"").decode("utf-16-be").rstrip("\0")
        self.asked.append(kind)
        if kind in self.silent:
            return bool(read(sock))
        self.wait.wait(30)
        if kind in self.gone:
            return False
        if kind in self.refuse:
            sock.sendall(packet(self.refuse[kind]))
            return True
        if kind != BOOK:
            assert folder == ["telecom", "msg"]
        numbers = {k: int.from_bytes(v, "big") for k, v in params(given.get(0x4C, b"")).items()}
        if code == 0x82:
            return self._take(sock, kind, name, numbers, content)
        answer = {LISTING: self.listing, MESSAGE: self.message, BOOK: self.book, "x-obex/folder-listing": self.folders}[kind](name, numbers)
        if answer is None:
            sock.sendall(packet(0xC4))
            return True
        room = self.room - 6
        pieces = [answer[i:i + room] for i in range(0, len(answer), room)] or [b""]
        for piece in pieces[:-1]:
            sock.sendall(packet(0x90, bare(0x48, piece)))
            assert read(sock) == (0x83, struct.pack(">BI", 0xCB, self.id))
        sock.sendall(packet(0xA0, bare(0x49, pieces[-1])))
        return True

    def _take(self, sock, kind, name, numbers, content):
        if kind == WANTS:
            sock.sendall(packet(0xA0))
            if self.reports and numbers[0x0E] and not self.news:
                self._connect_to_pc()
            return True
        if kind == STATUS:
            assert (numbers[0x17], content) == (0, b"0")
            self.marked.append((name, numbers[0x18]))
            for sms in self.inbox:
                sms.read = "yes" if sms.handle == name else sms.read
            sock.sendall(packet(0xA0))
            return True
        assert (name, numbers[0x14]) == ("outbox", 1)
        self.sent.append(content.decode())
        self.count += 1
        handle = f"{0xB00000000000000 + self.count:X}"
        answer = packet(0xA0, bare(1, handle.encode("utf-16-be") + b"\0\0") + bare(0x49, b""))
        if not self.early:
            sock.sendall(answer)
        self.report("MessageShift", handle)
        if self.outcome:
            self.report(self.outcome, handle)
        if self.early:
            sock.sendall(answer)
        return True

    def _connect_to_pc(self):
        for _ in self.others:
            socket.create_connection(self.pc).close()
        self.news = socket.create_connection(self.pc)
        found = self.say_to_pc(0x80, b"\x10\0\x0f\xa0" + bare(0x46, REPORTS))
        assert found is None or found == (0xA0, b"\x10\0\xff\xfe\xcb\0\0\0\1" + bare(0x4A, REPORTS)), found

    # What it gives away

    @staticmethod
    def folders(name, numbers):
        return body("folder-listing")

    def listing(self, name, numbers):
        """The last ten, and none that were sent."""
        assert name == "inbox"
        some = self.inbox[:min(10, numbers[1])]
        return f'<MAP-msg-listing version="1.0">{"".join(self.row(sms, numbers[0x13]) for sms in some)}</MAP-msg-listing>'.encode()

    @staticmethod
    def row(sms, letters):
        name, subject = escape(sms.name), escape(sms.text.replace("\n", " ")[:letters])
        size = 22 + len(f"{sms.text}\r\n".encode())
        return (f'<msg handle="{sms.handle}" subject="{subject}" datetime="{sms.stamp}" sender_name="{name}" sender_addressing="{name}" recipient_name="" '
                f'recipient_addressing="" type="SMS_GSM" size="{size}" reception_status="complete" text="yes" attachment_size="0" read="{sms.read}" '
                'sent="no" />')

    def message(self, handle, numbers):
        assert numbers == {0x0A: 0, 0x14: 1}
        sms = next((s for s in self.inbox if s.handle == handle), None)
        if not sms:
            return None
        text = "BEGIN:MSG\r\n{}\r\nEND:MSG\r\n".format(re.sub("(?m)^(/*END:MSG)", r"/\1", sms.text).replace("\n", "\r\n"))
        utf8 = ";CHARSET=UTF-8"
        lines = ("BEGIN:BMSG", "VERSION:1.0", f"STATUS:{'READ' if sms.read == 'yes' else 'UNREAD'}", "TYPE:SMS_GSM", "FOLDER:telecom/msg/inbox",
                 "NOTIFICATION:1", "BEGIN:VCARD", "VERSION:2.1", f"FN{utf8}:{sms.name}", f"N{utf8}:{sms.name}", f"TEL:{sms.number}", "END:VCARD", "BEGIN:BENV",
                 "BEGIN:VCARD", "VERSION:2.1", f"N{utf8}:", f"TEL{utf8}:", "END:VCARD", "BEGIN:BBODY", "CHARSET:UTF-8", "LANGUAGE:UNKNOWN",
                 f"LENGTH:{len(text.encode())}", f"{text}END:BBODY", "END:BENV", "END:BMSG", "")
        return "\r\n".join(lines).encode()

    def book(self, name, numbers):
        assert (name, numbers[7], numbers[4]) == ("telecom/pb.vcf", 1, 0xFFFF)
        self.photos = numbers[6] != 0x87
        return "".join(f"BEGIN:VCARD\r\nVERSION:3.0\r\n{card}END:VCARD\r\n" for card in self.cards).encode()


def card(name, *numbers):
    """numbers: (number, kind as the iPhone writes it)"""
    family = name.rpartition(" ")
    return f"FN:{name}\r\nN:{family[2]};{family[0]};;;\r\n" + "".join(f"TEL;TYPE={kind}:{number}\r\n" for number, kind in numbers)
