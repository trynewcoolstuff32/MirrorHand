# SPDX-License-Identifier: FSL-1.1-MIT
"""OBEX: the packets of a real iPhone byte by byte, long bodies in pieces, and another side that lies, stops in the middle or says nothing."""

import contextlib
import random
import socket
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import obex
from mirrorhand.obex import Broken, Client, Refused, Server
from tests.map_double import MAP, REPORTS, SESSION, bare, heads, packet, read

SOON = 10.0  # s


class Case(unittest.TestCase):
    def pair(self):
        """Two connected sockets on this PC."""
        with socket.create_server(("127.0.0.1", 0)) as server:
            one = socket.create_connection(server.getsockname())
            other, _ = server.accept()
        for s in (one, other):
            self.addCleanup(s.close)
        other.settimeout(SOON)
        return one, other

    def client(self, *answers, connected=True):
        """A client, the other side of its socket, and the answers that lie ready there for the next requests."""
        mine, theirs = self.pair()
        client = Client(mine)
        if connected:
            theirs.sendall(packet(0xA0, b"\x10\0\1\0" + b"\xcb\0\0\0\7"))
            client.connect(MAP)
            read(theirs)
        for answer in answers:
            theirs.sendall(answer)
        return client, theirs


class Recorded(Case):
    """What went between a Windows PC and an iPhone 13."""

    def test_the_client_says_the_same_and_understands_the_answers(self):
        mine, theirs = self.pair()
        said = []

        def iphone():
            for asked, answer in zip(sent, answers, strict=True):
                code, content = read(theirs)
                said.append((packet(code, content).hex().upper(), asked["hex"]))
                theirs.sendall(bytes.fromhex(answer["hex"]))

        packets = [p for p in SESSION if p["source"] == "mas"]
        sent, answers = [p for p in packets if p["kind"] == "tx"], [p for p in packets if p["kind"] == "rx"]
        thread = threading.Thread(target=iphone)
        thread.start()
        client = Client(mine)
        client.connect(MAP)
        self.assertEqual((client.room, client.connection.hex()), (4000, "cb53264460"))
        client.go("telecom", "msg")
        self.assertEqual(client.get("x-obex/folder-listing").body.count(b"<folder "), 4)
        found = client.get("x-bt/MAP-msg-listing", "inbox", {1: (10, 2), 0x13: (64, 1)})
        self.assertEqual((found.body.count(b"<msg "), obex.read_parameters(found.headers[obex.PARAMETERS])[0x12]), (10, b"\0\n"))
        self.assertNotIn(b"<msg ", client.get("x-bt/MAP-msg-listing", "sent", {1: (5, 2), 0x13: (64, 1)}).body)
        client.put("x-bt/MAP-NotificationRegistration", b"0", given={0x0E: (1, 1)})
        names = [heads(bytes.fromhex(p["hex"])[3:]).get(1, b"").decode("utf-16-be").rstrip("\0") for p in sent]
        text = {0x0A: (0, 1), 0x14: (1, 1)}
        self.assertIn(b"BEGIN:MSG", client.get("x-bt/message", names[7], text).body)
        for name, value in zip(names[8:11], (0, 0, 1), strict=True):
            client.put("x-bt/messageStatus", b"0", name, {0x17: (0, 1), 0x18: (value, 1)})
        self.assertIn("👋".encode(), client.get("x-bt/message", names[11], text).body)
        client.put("x-bt/messageStatus", b"0", names[12], {0x17: (0, 1), 0x18: (1, 1)})
        message = bytes.fromhex(sent[-1]["hex"])
        message = message[message.index(b"BEGIN:BMSG"):]
        self.assertEqual(client.put("x-bt/message", message, "outbox", {0x14: (1, 1), 0x0B: (0, 1), 0x0C: (1, 1)})[obex.NAME], "6099C3D50857492")
        thread.join(SOON)
        self.assertEqual(len(said), len(sent))
        for ours, theirs_ in said:
            self.assertEqual(ours, theirs_)

    def test_the_server_answers_the_same_and_hears_the_reports(self):
        mine, theirs = self.pair()
        took = []
        server = threading.Thread(target=self.serve, args=(mine, took))
        server.start()
        packets = [p for p in SESSION if p["source"] == "mns"]
        for asked, answer in zip(packets[::2], packets[1::2], strict=True):
            theirs.sendall(bytes.fromhex(asked["hex"]))
            self.assertEqual(packet(*read(theirs)).hex().upper(), answer["hex"])
        theirs.close()
        server.join(SOON)
        self.assertEqual([(kind, given, b"<event " in body) for kind, given, body in took], [("x-bt/MAP-event-report", {15: b"\0"}, True)] * 3)

    @staticmethod
    def serve(sock, took):
        with contextlib.suppress(Broken):
            Server(sock, REPORTS, lambda *report: took.append(report)).run()


class Asking(Case):
    def test_a_long_body_goes_out_in_pieces_that_fit(self):
        client, theirs = self.client(*[packet(0x90)] * 2, packet(0xA0, bare(1, "A1\0".encode("utf-16-be"))))
        client.room = 255
        text = bytes(range(256)) * 2
        self.assertEqual(client.put("x-bt/message", text, "outbox", {0x14: (1, 1)}), {obex.NAME: "A1"})
        pieces = [read(theirs) for _ in range(3)]
        self.assertEqual([code for code, _ in pieces], [0x02, 0x02, 0x82])
        self.assertLessEqual(max(len(content) + 3 for _, content in pieces), 255)
        found = [heads(content) for _, content in pieces]
        self.assertEqual([{k for k in f if k not in (0x48, 0x49)} for f in found], [{0xCB, 0x42, 1, 0x4C}, {0xCB}, {0xCB}])
        self.assertEqual(found[0][0x48] + found[1][0x48] + found[2][0x49], text)

    def test_headers_that_do_not_fit_go_nowhere(self):
        client, theirs = self.client()
        client.room = 40
        with self.assertRaises(ValueError):
            client.put("x-bt/message", b"text", "a name that is longer than a packet")
        theirs.settimeout(0.05)
        self.assertIsNone(read(theirs))

    def test_a_long_answer_is_put_together(self):
        client, theirs = self.client(packet(0x90, bare(0x4C, b"\x12\2\0\1") + bare(0x48, b"one ")), packet(0x90, bare(0x48, b"two ")),
                                     packet(0xA0, bare(0x49, b"three") + bare(0x4C, b"\x12\2\0\2")))
        found = client.get("x-bt/phonebook", "telecom/pb.vcf")
        self.assertEqual((found.body, found.headers), (b"one two three", {0x4C: b"\x12\2\0\1"}))
        asked = [read(theirs) for _ in range(3)]
        self.assertEqual([code for code, _ in asked], [0x83] * 3)
        self.assertEqual(asked[1][1], b"\xcb\0\0\0\7")  # only the number of the connection

    def test_without_a_number_of_the_connection_there_is_none_in_the_requests(self):
        client, theirs = self.client(packet(0xA0, b"\x10\0\0\x10"), packet(0xA0), connected=False)
        client.connect(MAP)
        self.assertEqual(client.room, 255)  # less than that no device may ask for
        client.get("x")
        read(theirs)
        self.assertEqual(read(theirs), (0x83, bare(0x42, b"x\0")))

    def test_no_is_an_answer(self):
        client, _ = self.client(packet(0xC3, b"\x10\0\1\0"), connected=False)
        with self.assertRaises(Refused) as said:
            client.connect(MAP)
        self.assertEqual((said.exception.code, str(said.exception)), (obex.FORBIDDEN, "0xC3 forbidden"))
        client, _ = self.client(packet(0xC4), packet(0xD1), packet(0xC6), packet(0xCF), packet(0xA0))
        for work in (lambda: client.go("telecom"), lambda: client.get("x"), lambda: client.put("x", b"y"), lambda: client.put("x", b"y" * 300)):
            with self.assertRaises(Refused):
                work()
        self.assertEqual(client.get("x").body, b"")  # and the conversation goes on

    def test_nonsense_ends_the_conversation(self):
        for name, answer in {
            "a packet that is shorter than its own head": b"\xa0\0\2",
            "a header with a length of zero": packet(0xA0, b"\x49\0\0"),
            "a header that ends after the packet": packet(0xA0, b"\x49\0\x50abc"),
            "half a length": packet(0xA0, b"\x49\0"),
            "half a number": packet(0xA0, b"\xcb\0\0"),
            "a byte without its value": packet(0xA0, b"\x97"),
            "more headers than anybody needs": packet(0xA0, b"\x97\1" * 501),
        }.items():
            with self.subTest(name):
                client, _ = self.client(answer)
                with self.assertRaises(Broken) as said:
                    client.get("x")
                self.assertNotIn("abc", str(said.exception))
        client, _ = self.client(packet(0xA0, b"\x10"), connected=False)
        with self.assertRaisesRegex(Broken, "too short"):
            client.connect(MAP)
        client, _ = self.client(packet(0xA0))
        with self.assertRaisesRegex(Broken, "wrong place"):
            client.put("x", b"y" * 300)

    def test_an_answer_without_end_ends(self):
        client, theirs = self.client()
        stop = threading.Event()

        def flood():
            with contextlib.suppress(OSError):
                while not stop.is_set():
                    theirs.sendall(packet(0x90, bare(0x48, b"x" * 1000)))

        thread = threading.Thread(target=flood)
        thread.start()
        with self.assertRaisesRegex(Broken, "too large"):
            client.get("x", most=50_000)
        stop.set()
        client.close()
        thread.join(SOON)

    def test_silence_and_single_bytes_do_not_hold_it_up(self):
        client, theirs = self.client()
        start = time.monotonic()
        with self.assertRaisesRegex(Broken, "no answer in time"):
            client.get("x", wait=0.2)
        self.assertLess(time.monotonic() - start, 5)
        client, theirs = self.client(b"\xa0\1\0")
        stop = threading.Event()

        def drip():
            with contextlib.suppress(OSError):
                while not stop.wait(0.05):
                    theirs.sendall(b"\0")

        thread = threading.Thread(target=drip)
        thread.start()
        start = time.monotonic()
        with self.assertRaisesRegex(Broken, "no answer in time"):
            client.get("x", wait=0.3)
        self.assertLess(time.monotonic() - start, 5)
        stop.set()
        thread.join(SOON)
        with self.assertRaisesRegex(Broken, "no answer in time"):
            client.get("x", wait=-1)

    def test_the_other_side_hangs_up_or_takes_nothing(self):
        client, theirs = self.client()
        theirs.shutdown(socket.SHUT_WR)
        with self.assertRaisesRegex(Broken, "hung up"):
            client.get("x")
        client, theirs = self.client()
        client.room = 1 << 16
        client.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 0)
        with self.assertRaisesRegex(Broken, "takes nothing|no answer in time"):
            client.put("x", b"y" * 60_000, wait=0.2)

    def test_closing_wakes_whoever_waits(self):
        client, _ = self.client()
        said = []

        def wait():
            try:
                client.get("x", wait=60)
            except Broken as e:
                said.append(str(e))

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.1)
        client.close()
        thread.join(SOON)
        self.assertRegex(said[0], "the connection has gone, error|hung up")
        client.close()  # once more does no harm
        with self.assertRaisesRegex(Broken, "the connection has gone"):
            client.get("x")

    def test_it_notices_when_the_other_side_has_gone(self):
        client, theirs = self.client()
        client.must_be_there()
        theirs.sendall(packet(0xA0))
        self.assertEqual(client.get("x").body, b"")  # it can still wait for an answer
        theirs.close()
        with self.assertRaisesRegex(Broken, "hung up"):
            for _ in range(1000):
                client.must_be_there()
                time.sleep(0.01)
        client.close()
        with self.assertRaisesRegex(Broken, "hung up"):
            client.must_be_there()

    def test_a_socket_that_takes_nothing_any_more(self):
        full = mock.Mock(**{"sendall.side_effect": TimeoutError})
        with self.assertRaisesRegex(Broken, "takes nothing"):
            Client(full).connect(MAP)


class Formats(unittest.TestCase):
    def test_headers_there_and_back(self):
        some = [(obex.NAME, "Zoë 👋"), (obex.NAME, ""), (obex.TYPE, b"x\0"), (0x97, 1), (obex.CONNECTION, 7)]
        self.assertEqual(obex.headers(b"".join(obex.header(*one) for one in some)), some)
        self.assertEqual(obex.header(obex.NAME, ""), b"\1\0\3")

    def test_parameters_there_and_back(self):
        data = obex.parameters({1: (50, 2), 0x10: b"text"})
        self.assertEqual(obex.read_parameters(data), {1: b"\0\x32", 0x10: b"text"})
        self.assertEqual(obex.read_parameters(data[:-1]), {1: b"\0\x32"})
        self.assertEqual(obex.read_parameters(b"\1"), {})

    def test_random_bytes_are_read_or_refused(self):
        dice = random.Random(1)
        for _ in range(3000):
            data = dice.randbytes(dice.randrange(40))
            obex.read_parameters(data)
            with contextlib.suppress(Broken):
                obex.headers(data)


class Answering(Case):
    def serve(self, *packets, took=None):
        """What the server answers to these, and how it ends."""
        mine, theirs = self.pair()
        ended, reports = [], []

        def run():
            try:
                Server(mine, REPORTS, took or (lambda *report: reports.append(report))).run()
                ended.append("")
            except Broken as e:
                ended.append(str(e))
            mine.close()

        thread = threading.Thread(target=run)
        thread.start()
        answers = []
        for one in packets:
            theirs.sendall(one)
            answers.append(read(theirs))
        theirs.close()
        thread.join(SOON)
        return [a and a[0] for a in answers], reports, ended[0]

    HELLO = packet(0x80, b"\x10\0\x0f\xa0" + bare(0x46, REPORTS))

    def test_a_report_in_pieces(self):
        codes, reports, ended = self.serve(self.HELLO, packet(0x02, bare(0x42, b"kind\0") + bare(0x48, b"a")), packet(0x02, bare(0x48, b"b")),
                                           packet(0x82, bare(0x49, b"c")), packet(0x82, bare(0x49, b"d")), packet(0x81))
        self.assertEqual((codes, reports, ended), ([0xA0, 0x90, 0x90, 0xA0, 0xA0, 0xA0], [("kind", {}, b"abc"), ("", {}, b"d")], ""))

    def test_what_was_broken_off_does_not_get_into_the_next_one(self):
        codes, reports, _ = self.serve(self.HELLO, packet(0x02, bare(0x48, b"old")), packet(0xFF), packet(0x82, bare(0x49, b"new")))
        self.assertEqual((codes, reports), ([0xA0, 0x90, 0xA0, 0xA0], [("", {}, b"new")]))

    def test_nothing_else_is_taken(self):
        report = packet(0x82, bare(0x49, b"x"))
        for name, packets, codes in (
            ("nobody has said hello", [report], [0xD3]),
            ("another service", [packet(0x80, b"\x10\0\x0f\xa0" + bare(0x46, MAP)), report], [0xC6, 0xD3]),
            ("no service at all", [packet(0x80, b"\x10\0\x0f\xa0")], [0xC6]),
            ("it wants to have something", [self.HELLO, packet(0x83, bare(0x42, b"x\0")), packet(0x85, b"\0\0")], [0xA0, 0xD1, 0xD1]),
        ):
            with self.subTest(name):
                answers, reports, _ = self.serve(*packets)
                self.assertEqual((answers, reports), (codes, []))

    def test_too_much_ends_it(self):
        for name, packets in (
            ("bytes", [packet(0x02, bare(0x48, b"x" * 60_000))] * 2),
            ("packets", [packet(0x02)] * 101),
        ):
            with self.subTest(name):
                answers, reports, ended = self.serve(self.HELLO, *packets)
                self.assertEqual((answers[-1], reports, ended), (0xCD, [], "too much for one report"))

    def test_nonsense_ends_it(self):
        for nonsense in packet(0x80, b"\x10"), b"\x82\0\1", packet(0x82, b"\x49\xff\xffsecret"):
            answers, reports, ended = self.serve(self.HELLO, nonsense)
            self.assertEqual((answers, reports), ([0xA0, None], []))
            self.assertNotIn("secret", ended)

    def test_random_bytes_do_not_bring_it_down(self):
        dice = random.Random(2)
        for _ in range(30):
            mine, theirs = self.pair()
            theirs.sendall(self.HELLO + b"".join(struct.pack(">BH", dice.choice((0x02, 0x82, 0x81, 0xFF, dice.randrange(256))), len(data) + 3) + data
                                                 for data in (dice.randbytes(dice.randrange(30)) for _ in range(5))))
            theirs.shutdown(socket.SHUT_WR)
            with contextlib.suppress(Broken):
                Server(mine, REPORTS, lambda *report: None).run()

    def test_half_a_packet_does_not_hold_it_for_good(self):
        mine, theirs = self.pair()
        theirs.sendall(b"\x82\1\0abc")
        with mock.patch.object(obex, "STEP", 0.1), self.assertRaisesRegex(Broken, "no answer in time"):
            Server(mine, REPORTS, None).run()


if __name__ == "__main__":
    unittest.main()
