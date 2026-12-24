# SPDX-License-Identifier: FSL-1.1-MIT
"""Sockets over Bluetooth without Bluetooth: the structures byte by byte, Winsock's connect() to a port of this PC, and errors by their numbers.

Nothing here talks to a device, and nothing is announced: what would do that is replaced by functions that read the same memory as Windows would.
"""

import ctypes
import socket
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import rfcomm
from mirrorhand.model import PhoneError
from tests.map_double import ADDRESS, OTHER, known


class Winsock:
    """Notes what it is asked. announced: {handle: record}"""

    def __init__(self, error=0):
        self.error, self.announced = error, {}

    def WSASetServiceW(self, query, what, flags):  # noqa: N802
        head = ctypes.string_at(ctypes.addressof(query._obj), 120)
        size, space, blob = struct.unpack_from("<L", head)[0], struct.unpack_from("<L", head, 40)[0], struct.unpack_from("<Q", head, 112)[0]
        length, data = struct.unpack("<L4xQ", ctypes.string_at(blob, 16))
        version, handle, count = struct.unpack("<QQ24xL", ctypes.string_at(data, 44))
        assert (size, space, flags, ctypes.c_ulong.from_address(version).value, length) == (120, 16, 0, 1, 44 + max(1, count))
        if self.error:
            ctypes.set_last_error(self.error)
            return -1
        handle = ctypes.c_uint64.from_address(handle)
        if what == rfcomm.REGISTER:
            handle.value = 0x1234
            self.announced[handle.value] = ctypes.string_at(data + 44, count)
        else:
            assert what == rfcomm.DELETE
            del self.announced[handle.value]
        return 0


def tcp():
    return socket.socket(socket.AF_INET, socket.SOCK_STREAM)


class Channel(socket.socket):
    """Says a number that a Bluetooth channel can have."""

    def getsockname(self):
        return super().getsockname()[0], 7


class Connecting(unittest.TestCase):
    def test_the_address_is_that_of_the_header(self):
        found = rfcomm.place("00:15:5D:00:00:01", rfcomm.MESSAGES)
        self.assertEqual(found.hex(" "), "20 00 01 00 00 5d 15 00 00 00 32 11 00 00 00 00 00 10 80 00 00 80 5f 9b 34 fb 00 00 00 00")
        self.assertEqual(rfcomm.place("00155d000001", rfcomm.MESSAGES), found)

    def test_an_iphone_with_two_addresses(self):
        one, two = (f"{{0000000{n}-1111-2222-3333-00805f9b34fb}}" for n in (1, 2))
        known(self, ("BTHLE", OTHER, one), ("BTHENUM", "ff:ff:ff:ff:ff:ff", two), ("BTHENUM", ADDRESS, one.upper()))
        for written in OTHER, OTHER.replace(":", "").upper():
            self.assertEqual(rfcomm.number(rfcomm.classic(written)), rfcomm.number(ADDRESS))

    def test_windows_knows_no_second_address(self):
        one = "{00000001-1111-2222-3333-00805f9b34fb}"
        for devices in ((), (("BTHLE", OTHER, one),), (("BTHLE", OTHER, one), ("BTHENUM", ADDRESS, "")), (("BTHENUM", ADDRESS, one),),
                        (("BTHLE", OTHER, rfcomm.THIS_PC), ("BTHENUM", ADDRESS, rfcomm.THIS_PC))):
            with self.subTest(devices=devices):
                known(self, *devices)
                self.assertEqual(rfcomm.classic(OTHER), OTHER)
        for nothing in "", "phone", "12", ":":  # a file may say anything
            self.assertEqual(rfcomm.classic(nothing), "")

    def test_connect_of_winsock_and_its_errors(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            where = struct.pack("<H", socket.AF_INET) + struct.pack(">H", port) + socket.inet_aton("127.0.0.1") + bytes(8)
            with tcp() as s:
                self.assertEqual(rfcomm.reach(s, where, 20), 0)
                self.assertEqual(s.getpeername(), ("127.0.0.1", port))
        with tcp() as s:
            self.assertEqual(rfcomm.reach(s, where, 20), 10061)

    def test_what_does_not_answer_is_given_up(self):
        slow = mock.Mock(**{"connect.side_effect": lambda *_: time.sleep(0.3)})
        s, start = tcp(), time.monotonic()
        with mock.patch.object(rfcomm, "winsock", slow):
            self.assertEqual(rfcomm.reach(s, b"", 0.02), 10060)
        self.assertLess(time.monotonic() - start, 0.29)
        self.assertEqual(s.fileno(), -1)

    def test_a_connection_to_a_service(self):
        with mock.patch.object(rfcomm, "_socket", tcp), mock.patch.object(rfcomm, "reach", return_value=0) as reach:
            s = rfcomm.connect(ADDRESS, rfcomm.CONTACTS, 3)
        self.addCleanup(s.close)
        reach.assert_called_once_with(s, rfcomm.place(ADDRESS, rfcomm.CONTACTS), 3)

    def test_what_the_errors_mean(self):
        for error, service, code in ((10048, rfcomm.MESSAGES, "PHONE_LINK"), (10049, rfcomm.MESSAGES, "NO_MESSAGES"), (10108, rfcomm.CONTACTS, "NO_CONTACTS"),
                                     (10060, rfcomm.CONTACTS, "NO_BLUETOOTH"), (10050, rfcomm.MESSAGES, "BLUETOOTH_OFF"), (1, rfcomm.MESSAGES, "NO_BLUETOOTH")):
            with self.subTest(error), mock.patch.object(rfcomm, "_socket", tcp), mock.patch.object(rfcomm, "reach", return_value=error):
                with self.assertRaises(PhoneError) as said:
                    rfcomm.connect(ADDRESS, service)
                self.assertEqual(said.exception.code, code)
                self.assertNotIn("5d", str(said.exception).lower())  # the address stays out of it

    def test_a_pc_without_bluetooth(self):
        for work in (lambda: rfcomm.connect(ADDRESS, rfcomm.MESSAGES), lambda: rfcomm.Listener()):
            with mock.patch.object(socket, "AF_BLUETOOTH", 99), self.assertRaises(PhoneError) as said:
                work()
            self.assertEqual(said.exception.code, "BLUETOOTH_OFF")

    def test_only_what_is_paired_and_encrypted(self):
        made = mock.Mock()
        with mock.patch.object(socket, "socket", return_value=made):
            self.assertIs(rfcomm._socket(), made)
        self.assertEqual([c.args for c in made.setsockopt.call_args_list], [(3, 2, 1), (3, -0x7FFFFFFF, 1)])
        made.setsockopt.side_effect = OSError(10042, "no")
        with mock.patch.object(socket, "socket", return_value=made), self.assertRaises(OSError):
            rfcomm._socket()
        made.close.assert_called_once_with()


class Listening(unittest.TestCase):
    def listener(self, windows):
        with mock.patch.object(rfcomm, "winsock", windows):
            return rfcomm.Listener(Channel, ("127.0.0.1", 0))

    def test_it_is_announced_as_long_as_it_listens(self):
        windows = Winsock()
        listener = self.listener(windows)
        self.assertEqual((listener.channel, list(windows.announced.values())), (7, [rfcomm.record(7)]))
        self.assertIsNone(listener.accept(0.01))
        where = socket.socket.getsockname(listener.socket)
        with socket.create_connection(where):
            s, address = listener.accept(5)
            s.close()
        self.assertEqual(address, "127.0.0.1")
        with mock.patch.object(rfcomm, "winsock", windows):
            listener.close()
            listener.close()
        self.assertEqual(windows.announced, {})
        self.assertIsNone(listener.accept(1))

    def test_windows_does_not_want_it(self):
        with self.assertRaises(PhoneError) as said:
            self.listener(Winsock(error=10050))
        self.assertEqual(said.exception.code, "BLUETOOTH_OFF")

    def test_it_closes_although_windows_has_forgotten_it(self):
        windows = Winsock()
        listener = self.listener(windows)
        windows.error = 10022
        with mock.patch.object(rfcomm, "winsock", windows):
            listener.close()

    def test_the_record_is_well_formed(self):
        def read(data):
            """[(kind, content)] of the elements in it."""
            found = []
            while data:
                kind = data[0]
                size = {0x35: 2 + data[1], 0x25: 2 + data[1], 0x19: 3, 0x09: 3, 0x08: 2, 0x0A: 5}[kind]
                self.assertLessEqual(size, len(data))
                content = data[2:size] if kind in (0x35, 0x25) else data[1:size]
                found.append(read(content) if kind == 0x35 else content)
                data = data[size:]
            return found

        (attributes,) = read(rfcomm.record(5))
        table = dict(zip([int.from_bytes(n, "big") for n in attributes[::2]], attributes[1::2], strict=True))
        self.assertEqual(list(table), sorted(table))  # Windows takes no other order
        self.assertEqual(table[1], [b"\x11\x33"])
        self.assertEqual(table[4], [[b"\1\0"], [b"\0\3", b"\5"], [b"\0\x08"]])
        self.assertEqual(table[9], [[b"\x11\x34", b"\1\4"]])
        self.assertEqual(table[0x100], b"MirrorHand")


if __name__ == "__main__":
    unittest.main()
