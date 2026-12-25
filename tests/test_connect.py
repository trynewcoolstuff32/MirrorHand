# SPDX-License-Identifier: FSL-1.1-MIT
"""The drawn iPhone gets a Control Center with a list of receivers, and asks for them over a real network that does not leave this PC.
Whether a real one behaves like this, only a device can tell: where the symbol is, when it asks, how the list is sorted, what the swipe closes.
The time is that of tests/clock.py: what somebody says in the network has arrived before it goes on."""

import contextlib
import io
import logging
import math
import random
import select
import socket
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PIL import Image, ImageDraw

from mirrorhand import connect, exchange, eyes, frames, store
from mirrorhand.connect import Connector, Ear
from mirrorhand.exchange import Exchange
from mirrorhand.link import Link
from mirrorhand.model import Element, PhoneError, Screen
from tests import stand
from tests.clock import SECOND, Clock, Frames
from tests.iphone import IPhone, font
from tests.known import met

TILE, SIDE, NEXT = (96, 436), 146, 57.5  # as measured on an iPhone 14 Plus; SIDE: where the names stand, NEXT: how far the next row is
PC, PHONE, TELEVISION, OTHER = "127.0.0.1", "127.0.0.2", "127.0.0.3", "127.0.0.4"  # addresses of devices, all on this PC
OURS, HOME = {PC: "MirrorHand"}, {PC: "MirrorHand", TELEVISION: "Living Room"}
BELOW = {PC: "MirrorHand", TELEVISION: "Television"}  # the row of this PC comes first
logging.getLogger("control").addHandler(logging.NullHandler())


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((PC, 0))
        return s.getsockname()[1]


def says(group, content, address=PHONE):
    """A device says something to everybody."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((address, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(PC))
        s.sendto(content, group)


def answer(name, seconds=4500):
    """«I am a receiver», with a reference to the first name as real devices write it."""
    label = bytes([len(name)]) + name.encode() + b"\xc0\x0c"
    return struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + connect.QUESTION[12:-4] + struct.pack(">HHIH", 12, 1, seconds, len(label)) + label


class Network:
    """Every device in names ({address: name}) answers when somebody looks for receivers. direct: only to whoever asks from another port, and
    there. lost: so many questions reach nobody, as in a Wi-Fi.
    It also takes the place of the module select, because the clock may go on only when everybody has answered."""

    def __init__(self, names, clock):
        self.names, self.clock, self.group = names, clock, (connect.MDNS[0], free_port())
        self.direct, self.lost = False, 0
        self.ear = Ear(PC, self.group)

    def select(self, sockets, _, __, seconds):
        end = self.clock.now + (max(round(seconds * SECOND), 1) if seconds else 0)  # as Clock.sleep
        while True:
            self._answer()
            found = select.select(sockets, [], [], 0)[0]  # inside this PC a packet has arrived as soon as it is sent
            if found or self.clock.now >= end:
                return found, [], []
            self.clock.step(end)

    def _answer(self):
        while select.select([self.ear.socket], [], [], 0)[0]:
            content, asker = self.ear.socket.recvfrom(9000)
            aside = asker[1] != self.group[1]
            if content != connect.QUESTION or self.direct and not aside:
                continue
            if self.lost:
                self.lost -= 1
                continue
            for address, name in list(self.names.items()):
                says(asker if self.direct else self.group, answer(name), address)

    def close(self):
        self.ear.close()


class Closed(threading.Event):
    """Whether MirrorHand ends. While somebody waits for it, the clock goes on."""

    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def wait(self, seconds):
        self.clock.sleep(seconds)
        return self.is_set()


class Mirrored(IPhone):
    """mirrored: whether it sends its picture. stubborn: the Control Center does not open. silent: it does not ask for receivers.
    comes: whether the mirroring starts when it is chosen.
    The list has the places that were measured with 2 and 8 receivers beside a picture, and with 5 and 7 without one."""

    mirrored, stubborn, silent, comes, tile, network, closes = True, False, False, True, TILE, None, 0
    shows = None  # the devices in its list if they are not those that answer: it still knows the others
    both = False  # whether the first swipe closes the list and the Control Center

    def _tap(self, x, y, seconds):
        self.places.append((round(x), round(y)))
        super()._tap(x, y, seconds)

    def _touch(self, down, x, y):
        if not down and self.finger and not self.stubborn:
            _, x0, y0, _ = self.finger
            if x0 > 400 and y0 < 20 and y - y0 > 200:
                self.under, self.finger = self.page if self.page not in ("Control Center", "List") else self.under, None
                self._show("Control Center")
                return
            if y0 > self.h - 20 and y0 - y > 300:
                self.finger, self.closes = None, self.closes + 1
                under = getattr(self, "under", "Home")
                self._show({"List": under if self.both else "Control Center", "Control Center": under}.get(self.page, "Home"))
                self.both = False
                return
        super()._touch(down, x, y)

    def _show(self, page):
        self._change("fade")
        self.page = page

    def _receivers(self):
        """[(height, name)] of the rows."""
        names = sorted((self.shows or self.network.names).values())
        first = self.h / 2 + (54.5 if self.mirrored else 83.5) - NEXT / 2 * max(4, len(names))
        return [(first + i * NEXT, name) for i, name in enumerate(names)]

    def _spots(self):
        x, y = self.tile
        if self.page == "Control Center":
            return [((x - 30, y - 30, x + 30, y + 30), "mirroring", self._list)]
        if self.page == "List":
            return [((60, y - 25, 440, y + 25), name, lambda name=name: self._chosen(name)) for y, name in self._receivers()]
        return super()._spots()

    def _list(self):
        self._show("List")
        if not self.silent:
            says(self.network.group, connect.QUESTION)

    def _chosen(self, name):
        if name == "MirrorHand" and not self.mirrored:
            self.publisher.tell(state=frames.CONNECTING)
            self.mirrored = self.comes

    def _draw_page(self, pen, text, box, blink):
        if self.page == "Control Center":
            x, y = self.tile
            box(x - 30, y - 30, x + 30, y + 30, "#e4e4ea", 30)
            for left, top, fill in ((x - 15, y - 13, None), (x - 6, y - 5, "#e4e4ea")):
                pen.rounded_rectangle([v * self.k for v in (left, top, left + 21, top + 17)], 4 * self.k, fill, "black", round(2.4 * self.k))
            text(300, 200, "Playlist", 16)
        elif self.page == "List":
            rows = self._receivers()
            pen.text((250 * self.k, (rows[0][0] - 59) * self.k), "Screen Mirroring", "black", font(round(20 * self.k), True), "mm")
            for y, name in rows:
                text(SIDE - 40, y, name, 18)
            if self.mirrored:
                pen.text((250 * self.k, (rows[0][0] + NEXT * max(4, len(rows))) * self.k), "Stop Mirroring", "red", font(round(18 * self.k)), "mm")
        else:
            super()._draw_page(pen, text, box, blink)

    def _publish(self, picture):
        if self.mirrored:
            super()._publish(picture)


class Timed(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.enterContext(self.clock.rules(connect, sys.modules[__name__]))

    def meet(self, names):
        """These devices are in the network."""
        self.network = Network(names, self.clock)
        self.addCleanup(self.network.close)
        self.enterContext(mock.patch.object(connect, "select", self.network))
        self.group = self.network.group


class Case(Timed):
    def setUp(self):
        super().setUp()
        for module, name, value in ((stand, "IPhone", Mirrored), (connect, "STILL", 0.2), (connect, "ANSWERS", (0.1, 0.1)), (connect, "AGAIN", 0.2),
                                    (connect, "ASKS", 1.5), (connect, "RUNS", 0.3), (exchange, "language", lambda: "en"),
                                    (eyes, "Frames", lambda: Frames(self.clock))):
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.stand = stand.Stand(model="iPhone14,8", clock=self.clock)
        self.addCleanup(self.stand.close)
        self.meet(dict(HOME))
        self.iphone = self.stand.iphone
        self.iphone.network, self.iphone.places = self.network, []
        self.phone_id = met("bluetooth", "an iPhone")["id"]
        store.save("settings.json", {"auto_connect": True})
        self.exchange = Exchange(lambda *_: None, lambda *_: None)
        self.greeted = []
        self.connector = Connector(self.exchange.phone, lambda: Ear(PC, self.group), lambda: self.greeted.append(self.iphone.page))
        self.addCleanup(self.connector._frames.close)
        self.connector._closed = Closed(self.clock)
        self.connector.near(True)

    def known(self):
        return connect._known(self.phone_id)

    def places(self):
        """What is known of the receivers that are there now."""
        with contextlib.closing(Ear(PC, self.group)) as ear:
            return self.known()["places"].get(connect._key(ear, {name.encode() for address, name in self.network.names.items() if address != PC}))

    def look(self, seconds=0.0):
        """As its thread does it, again and again."""
        end = time.monotonic() + seconds
        while True:
            self.connector._look()
            if time.monotonic() >= end:
                return
            time.sleep(0.05)

    def chosen(self):
        """The names of what was touched."""
        return [name for what, name in self.iphone.log if what == "tap"]

    def mirrored(self, on):
        self.iphone.mirrored = on
        time.sleep(0.1)  # a picture may just be on its way, and it would count as a sign that all is well
        self.iphone.publisher.tell(state=frames.LIVE if on else frames.WAITING)

    def runs(self):
        """The picture runs long enough to count, also after a look at the network, which takes a moment."""
        self.look(connect.STILL + 0.1)
        end = time.monotonic() + 10
        while time.monotonic() - self.connector._awake > 0.1:
            self.assertLess(time.monotonic(), end)
            self.look()
            time.sleep(0.02)

    def returns(self):
        """Both connections break off, and Bluetooth is back at once."""
        self.runs()
        self.connector.near(False)
        self.mirrored(False)
        self.look()
        self.connector.near(True)


class Learning(Case):
    def test_where_one_has_to_touch(self):
        self.iphone._go("Notes")
        self.look(4)
        places = self.places()
        self.assertEqual((places["from"], round(places["height"])), (PHONE, round(self.iphone.h)))
        self.iphone.mirrored = False  # the list stands elsewhere then
        for found, real in (places["tile"], TILE), (places["row"], (SIDE, self.iphone._receivers()[1][0])):  # below the television
            self.assertLess(max(abs(a - b) for a, b in zip(found, real, strict=True)), 12, (found, real))
        self.iphone.mirrored = True
        self.assertEqual((self.iphone.page, self.chosen()), ("Notes", ["mirroring"]))
        self.assertNotIn("Living", (store.home() / connect.FILE).read_text("utf-8"))
        self.iphone.log.clear()
        self.connector._looked = False
        self.look(2)
        self.assertEqual((self.iphone.log, self.iphone.closes), ([], 2))  # once is enough
        self.network.names = OURS  # the television is off: another list, another place
        self.connector._looked = False
        self.look(4)
        self.assertLess(abs(self.places()["row"][1] - 509.4), 12)
        self.network.names = HOME
        self.assertEqual(self.places(), places)
        self.assertEqual(self.known()["missed"], 0)

    def test_a_television_below_may_be_missing_later(self):
        """On 25 December 2026 one on standby did not answer for some seconds, and the known way counted as unknown."""
        for names, covered in ({**BELOW, OTHER: "Office"}, (OURS, BELOW, {PC: "MirrorHand", OTHER: "Office"})), (HOME, ()):
            with self.subTest(names):
                store.save(connect.FILE, {})
                self.network.names, self.connector._looked = names, False
                self.look(4)
                places = self.places()
                self.assertEqual(places["first"], bool(covered))
                self.iphone.log.clear()
                for self.network.names in covered:
                    with contextlib.closing(Ear(PC, self.group)) as ear:
                        self.assertEqual(connect._place(self.phone_id, connect._key(ear, ear.receivers()[1]))[1], places)
                    self.connector._looked = False
                    self.look(1)
                self.assertEqual(self.iphone.log, [], "nothing new to learn")

    def test_in_a_list_that_grows_nobody_may_be_missing(self):
        """From five rows on, each one more moves the first one up."""
        def list_of(number):
            rows = [Element("text", 250, 480 + 57.5 * i, text="a receiver") for i in range(number)]
            title, stop = (Element("text", 250, y, text=name) for y, name in ((421, "Screen Mirroring"), (480 + 57.5 * max(4, number), "stop")))
            return Screen((title, *rows, stop), 1082), rows

        for number, first in (1, True), (4, True), (5, False):
            with self.subTest(number):
                screen, rows = list_of(number)
                self.assertEqual([connect._is_first(screen, row) for row in rows], [first and row is rows[0] for row in rows])

    def test_a_network_that_changes_does_not_count_as_a_look(self):
        def who_asks(ear, real=Ear.who_asks):
            self.network.names = OURS
            return real(ear)

        with mock.patch.object(Ear, "who_asks", who_asks), self.assertRaises(PhoneError), self.assertLogs("mirrorhand.connect"):
            self.look(5)
        self.assertEqual(self.known(), {"missed": connect.CHANGED, "places": {}, "version": connect.VERSION})  # but it must not go on for ever

    def test_a_house_full_of_loudspeakers(self):
        """They answer too, but are not in the list. With so many, nobody knows how high it would be."""
        real = Ear.receivers
        with mock.patch.object(Ear, "receivers", lambda ear: (real(ear)[0], {b"%d" % i for i in range(20)})):
            self.look(4)
        [places] = self.known()["places"].values()
        self.assertEqual((places["from"], places["first"]), (PHONE, False))

    def test_a_list_that_does_not_close_at_once(self):
        """Its title looks like the tile in the Control Center."""
        self.mirrored(False)
        self.look()
        self.iphone.under = "Notes"
        self.iphone._show("List")
        real, lost = connect._up, [True]
        with mock.patch.object(connect, "_up", lambda *args: lost.pop() if lost else real(*args)):
            self.mirrored(True)
            self.look(connect.RESTS)
        self.assertEqual((self.iphone.page, lost), ("Notes", []))

    def test_the_list_in_which_the_person_has_just_chosen_this_pc(self):
        """It is what stands on the iPhone after every beginning. On 24 December 2026 two looks were wasted on it."""
        for both, new in (False, True), (True, True), (False, False):  # whether one swipe closes the Control Center as well, and whether the way is new
            with self.subTest((both, new)):
                if new:
                    store.save(connect.FILE, {})
                self.mirrored(False)
                self.look()
                self.iphone._go("Notes")
                self.iphone.under, self.iphone.both = "Notes", both
                self.iphone._show("List")
                self.mirrored(True)
                self.look(1.5)
                self.assertEqual((self.iphone.page, self.chosen(), self.known()["missed"]), ("Notes", [], 0), "it waits until the iPhone would ask again")
                self.look(connect.RESTS + 4)
                self.assertEqual((self.places()["from"], self.known()["missed"], self.iphone.page, self.chosen()),
                                 (PHONE, 0, "Notes", ["mirroring"] * new))
                self.iphone.log.clear()

    def test_that_list_also_if_it_has_given_up_looking(self):
        connect._note(self.phone_id, missed=connect.LOOKS)
        self.iphone.under, self.iphone.both = "Notes", True
        self.iphone._show("List")
        self.look(connect.RESTS + 4)
        self.assertEqual((self.iphone.page, self.chosen(), self.known()["missed"]), ("Notes", [], connect.LOOKS))

    def test_behind_that_list_only_the_control_center_is_closed(self):
        """An app that has a similar symbol would go home."""
        behind = Screen((), 1082, "Shop")
        for tiles, closed in ([], 1), ([TILE], 0), ([TILE, (250, 700)], 1):
            with self.subTest(tiles), mock.patch.object(connect, "_close") as close, mock.patch.object(connect, "_up") as up, \
                    mock.patch.object(self.connector, "_opened", lambda _: (behind, [252, 702])):
                self.connector._tidied = False
                self.connector._tidy(None, behind, tiles)
                self.assertEqual((close.call_count, up.call_count), (closed, 1))

    def test_a_list_that_the_person_opens_again_is_left_to_them(self):
        self.connector._tidied = True
        self.iphone._show("List")
        self.look(connect.RESTS + 2)
        self.assertEqual((self.iphone.page, self.iphone.closes, self.known()["missed"]), ("List", 0, 0))

    def test_what_an_older_version_has_learned_is_learned_anew(self):
        """It had the rows as they stand with a picture. Without one, a television can stand there."""
        old = {"home": {"height": 1082, "tile": TILE, "row": [250, 509], "from": PHONE}, "away": None}
        store.save(connect.FILE, {self.phone_id: {"missed": 3, "places": old}})
        self.assertEqual(self.known(), {"missed": 0, "places": {}, "version": connect.VERSION})
        self.look(4)
        self.assertEqual(len(self.known()["places"]), 1)

    def test_not_without_a_wish(self):
        store.save("settings.json", {})
        self.look(1)
        store.save("settings.json", {"auto_connect": True})
        self.connector.near(False)
        self.look(1)
        self.assertEqual((self.places(), self.iphone.page, self.iphone.closes), (None, "Home", 0))

    def test_not_while_something_moves(self):
        self.iphone._go("Cinema")
        self.look(1.5)
        self.assertEqual((self.iphone.page, self.iphone.places, self.iphone.closes), ("Cinema", [], 0))

    def test_not_while_an_ai_is_at_work(self):
        with contextlib.closing(Link("Claude")) as ai:
            ai("activity", step="think")
            self.look(1)
            self.assertEqual(ai("status")["state"], "ai")  # and it can go on
            self.assertEqual((self.places(), self.iphone.page), (None, "Home"))
        self.look(4)
        self.assertEqual(self.places()["from"], PHONE)  # later, with the same picture

    def test_not_without_our_own_announcement(self):
        self.network.names = {TELEVISION: "MirrorHand"}  # somebody else's
        self.look(2)
        self.assertEqual((self.known()["places"], self.iphone.closes), ({}, 0))

    def test_after_some_looks_without_success_it_stays_quiet(self):
        self.iphone.tile = 900, 436
        for i in range(5):
            self.connector._looked = False
            with self.assertRaises(PhoneError) if i < connect.LOOKS else contextlib.nullcontext():
                self.look(3)
        self.assertEqual((self.known()["missed"], self.iphone.closes), (connect.LOOKS, connect.LOOKS))
        self.iphone.tile = TILE
        for on in False, True:  # the person tries it once more
            store.save("settings.json", {"auto_connect": on})
            self.look(4 * on)
        self.assertEqual(self.places()["from"], PHONE)

    def test_nothing_is_kept_that_could_lead_astray(self):
        """No symbol, no list, a question that nobody hears, a list that changes: the Control Center closes again, and there is only one try
        for each picture."""
        def who_asks(ear, real=Ear.who_asks):
            self.network.names = {**HOME, OTHER: "Attic"}
            return real(ear)

        self.iphone._go("Notes")
        for change in (mock.patch.object(self.iphone, "tile", (900, 436)), mock.patch.object(self.iphone, "silent", True),
                       mock.patch.object(Ear, "who_asks", who_asks)):
            with self.subTest(change.attribute), change:
                self.connector._looked = False
                with self.assertRaises(PhoneError), self.assertLogs("mirrorhand.connect") as logs:
                    self.look(5)
                self.assertNotRegex(" ".join(logs.output), "Notes|Television|MirrorHand|192|10\\.", "how it looked, and no name")
                self.assertEqual((self.known()["places"], self.iphone.page), ({}, "Notes"))
                self.iphone.log.clear()
                self.look(1)
                self.assertEqual(self.iphone.log, [])

    def test_where_the_rows_are_without_a_picture(self):
        """What the recognition read on an iPhone 14 Plus. Beside it, touches without a picture: with 5 receivers 481 hit the first row and
        510 the second one, with 7 receivers 509 hit the third one."""
        def list_of(rows, title, stop, k=1.0, label="Bildschirmsynchronisierung"):
            places = [(title, label), *((y, "a receiver") for y in rows), (stop, "stop")]
            icons = [Element("icon", 60, y * k, text="tv") for y in (*rows, 100)] + [Element("icon", 252, (title - 42) * k, text=label)]
            return Screen((*icons, *(Element("text", 250, y * k, text=name) for y, name in places)), 1082)

        eight, two = [395, 452, 509, 568, 625, 683, 740], [480, 538]
        for rows, title, stop, number, first in (eight, 336, 800, 7, 424), (two, 421, 713, 2, 509), ([452, 509, 568, 625, 683], 393, 741, 5, 481):
            for k in 1.0, 428 / 375, 428 / 440:  # the same list on a narrow and on a wide iPhone
                with self.subTest(number=number, k=k):
                    self.assertAlmostEqual(rows[0] * k + connect._lower(list_of(rows, title, stop, k)), first * k, delta=2)
        for what, screen in {"no title": list_of(two, 421, 713, label="AirPlay"), "nothing below it": list_of([], 421, 300),
                             "one row not read": list_of(eight[:3] + eight[4:], 336, 800), "no last row": list_of(two, 421, 600),
                             "another list": list_of([480, 525], 421, 713), "too large": list_of(two, 421, 713, 1.5)}.items():
            with self.subTest(what):
                self.assertIsNone(connect._lower(screen))

    def test_a_row_whose_name_is_not_read_still_counts(self):
        """So it was on an iPhone 14 Plus with a television in the second row: only its symbol was found.."""
        def seen(*rows):
            things = [("text", 422.2, "Bildschirmsynchronisierung"), ("text", 480.5, "MirrorHand"), *rows, ("text", 713.3, "stop")]
            return Screen(tuple(Element(kind, 250, y, text=name) for kind, y, name in things), 1082)

        def picture(*rows):
            drawn = Image.new("RGB", (832, 1800), "#3a3a44")
            for y in rows:
                ImageDraw.Draw(drawn).text((200, y * 1.664), "Television", "white", font(30), "lm")
            return drawn

        only_symbol, nothing = seen(("icon", 538.0, "")), seen()
        self.assertEqual(connect._rows(only_symbol)[2], 2)
        self.assertTrue(connect._is_empty(picture(480.5, 538, 713.3), only_symbol))
        self.assertTrue(connect._is_empty(picture(480.5, 713.3), nothing))
        self.assertFalse(connect._is_empty(picture(480.5, 538, 713.3), nothing), "there is one that was overlooked")
        four = seen(*(("text", 480.5 + 57.5 * i, "a receiver") for i in (1, 2, 3)))
        self.assertTrue(connect._is_empty(picture(), four), "the button follows at once")

    def test_after_a_break_it_waits_anew(self):
        """The same page as before the break would otherwise count as still at its first picture, while the person is about to use the iPhone."""
        info = {"state": "live", "count": 1}
        pixels = np.zeros((1800, 832, 4), np.uint8)
        self.connector._frames = mock.Mock(info=lambda: info, latest=lambda: (0, 0.0, 1), read=lambda: mock.Mock(pixels=pixels.copy()))
        self.connector._seen, self.connector._picture = 0, None
        self.assertFalse(self.connector._is_still(1000.0))
        self.assertTrue(self.connector._is_still(1011.0))
        info["state"] = "waiting"
        self.connector._look()
        self.assertFalse(self.connector._is_still(1012.0), "not one pixel is different")
        self.assertTrue(self.connector._is_still(1023.0))

    def test_a_symbol_that_never_stands_is_not_touched(self):
        places = iter(range(100, 1000, 50))
        with mock.patch.object(connect, "_tile", lambda screen: [96, next(places)]), mock.patch.object(self.connector, "_closed", mock.Mock()):
            self.assertIsNone(self.connector._opened(mock.Mock())[1])
        with mock.patch.object(connect, "_tile", lambda screen: [96, 436]), mock.patch.object(self.connector, "_closed", mock.Mock()):
            self.assertEqual(self.connector._opened(mock.Mock())[1], [96, 436])

    def test_a_widget_that_never_stands_still(self):
        """On a home screen with a clock whose hand turns, it waited for hours for a moment without a movement. Whoever scrolls is not disturbed."""
        def waited(change, seconds=30):
            pixels, seen = np.zeros((1800, 832, 4), np.uint8), 0
            self.connector._frames = mock.Mock(latest=lambda: (seen, 0.0, seen), read=lambda: mock.Mock(pixels=pixels.copy()))
            self.connector._seen, self.connector._picture = 0, None
            for i in range(round(seconds / connect.EVERY)):
                seen, now = seen + 1, 1000.0 + i * connect.EVERY
                change(pixels, i)
                if self.connector._is_still(now):
                    return now - 1000
            return None

        def widget(pixels, i):
            pixels[300:340, 100:160] = 255 * (i % 2)

        def scrolls(pixels, i):
            pixels[:] = 0
            pixels[i * 40 % 1700:][:60] = 255

        def writes(pixels, i):
            pixels[1200:1240, i * 40 % 800:][:, :40] = 200
            pixels[600 + 40 * (i // 20):][:30, i % 20 * 40:][:, :30] = 255

        with mock.patch.object(connect, "STILL", 3.0):
            self.assertAlmostEqual(waited(widget), connect.CALM, delta=1)
            self.assertIsNone(waited(scrolls))
            self.assertIsNone(waited(writes))

    def test_two_that_look_like_it(self):
        both = [Element("icon", x, 100, text="copy") for x in (100, 200)]
        self.assertIsNone(connect._tile(Screen(tuple(both), 1082)))
        named = Element("text", 100.4, 300, text="Bildschirmsynchronisierung")
        self.assertEqual(connect._tile(Screen((*both, named), 1082)), [100, 300])

    def test_what_does_not_close_is_left_alone(self):
        phone = mock.Mock()
        phone.screen.return_value = Screen((Element("text", SIDE, 481, text="MirrorHand"),), 1082)
        connect._close(phone, TILE)
        self.assertEqual(phone.do.call_count, 3)

    def test_only_the_latest_sets_are_kept(self):
        for i in range(connect.SETS + 2):
            connect._note(self.phone_id, str(i), {"tile": TILE})
        connect._note(self.phone_id, "5", {"tile": (1, 1)})
        self.assertEqual([*self.known()["places"]], [*map(str, (2, 3, 4, 6, 7, 8, 9, 10, 11, 5))])


class Knowing(Case):
    """It has been shown the way before."""

    def setUp(self):
        super().setUp()
        self.teach()

    def teach(self, row=(SIDE, 566.9)):  # below the television
        with contextlib.closing(Ear(PC, self.group)) as ear:
            key = connect._key(ear, {name.encode() for address, name in self.network.names.items() if address != PC})
        connect._note(self.phone_id, key, {"height": self.iphone.h, "tile": TILE, "row": row, "from": PHONE, "first": False})

    def quiet(self, seconds=1.0):
        """Nothing has touched the iPhone, not even once."""
        self.look(seconds)
        self.assertEqual((self.iphone.log, self.iphone.page, self.iphone.closes), ([], "Home", 0))


class Returning(Knowing):
    def test_the_picture_comes_back(self):
        self.iphone._go("Notes")
        self.returns()
        self.look()
        self.assertEqual(self.chosen(), ["mirroring", "MirrorHand"])
        self.assertEqual((self.connector._state(), self.iphone.page), ("live", "Notes"))
        self.assertTrue(self.places())
        self.assertEqual(self.stand.control.state()["state"], "ready")

    def test_never_without_a_sign_that_it_is_unlocked(self):
        with self.subTest("nothing is known"):  # MirrorHand has just started, or the iPhone comes home in a pocket
            self.mirrored(False)
            self.quiet()
        with self.subTest("it was locked"):
            self.mirrored(True)
            self.runs()
            self.iphone.mirrored = False
            self.iphone.publisher.tell(state=frames.ASLEEP)
            self.look()
            self.connector.near(False)
            self.look()
            self.iphone.publisher.tell(state=frames.WAITING)
            self.connector.near(True)
            self.quiet()
        with self.subTest("the PC has slept"), mock.patch.object(connect, "FRESH", 0.3):
            """The receiver still says «live» then, and a picture from before may be on its way."""
            self.mirrored(True)
            self.runs()
            self.iphone.mirrored = False
            self.look(0.6)
            self.iphone.publisher.publish(8, 8, 32)
            self.look()
            self.connector.near(False)
            self.iphone.publisher.tell(state=frames.WAITING)
            self.look()
            self.connector.near(True)
            self.quiet()
        with self.subTest("too long ago"), mock.patch.object(connect, "FRESH", 0.3):
            self.mirrored(True)
            self.returns()
            time.sleep(0.4)
            self.quiet()

    def test_not_if_the_person_has_ended_it(self):
        with mock.patch.object(connect, "TOGETHER", 0.3):
            self.runs()
            self.mirrored(False)
            self.look(0.6)
            self.connector.near(False)
            self.look()
            self.connector.near(True)
            self.quiet()

    def test_only_when_it_comes_back(self):
        """If only the picture breaks off, or comes back by itself, there is nothing to do."""
        self.runs()
        self.mirrored(False)
        self.quiet(0.5)
        self.mirrored(True)
        self.returns()
        self.mirrored(True)
        self.quiet(0.5)

    def test_the_wifi_breaks_off(self):
        """Bluetooth stays, and the receiver waits for a while before it gives up."""
        for pause, back in (connect.FRESH + 2, True), (connect.LOST + 2, False):
            with self.subTest(pause):
                self.iphone._show("Home")
                self.mirrored(True)
                self.runs()
                self.iphone.mirrored = False
                self.iphone.publisher.tell(state=frames.LOST)
                self.look(pause)
                self.iphone.log.clear()
                self.iphone.publisher.tell(state=frames.WAITING)
                self.look(1)
                self.assertEqual(self.chosen(), ["mirroring", "MirrorHand"] if back else [])

    def test_not_without_a_wish(self):
        store.save("settings.json", {"auto_connect": "yes"})
        self.returns()
        self.quiet()

    def test_only_with_the_receivers_from_before(self):
        for names in OURS, {**HOME, OTHER: "Attic"}, {PC: "MirrorHand", TELEVISION: "Bedroom"}, {TELEVISION: "Living Room"}, {}:
            with self.subTest(names):
                self.network.names = HOME
                self.mirrored(True)
                self.returns()
                self.network.names = names
                self.quiet()
        self.assertEqual(len(self.known()["places"]), 1)  # and they are still known when the television is back

    def test_not_while_an_ai_is_at_work(self):
        self.returns()
        with contextlib.closing(Link("Claude")) as ai:
            ai("activity", step="think")
            self.quiet()

    def test_two_tries_and_no_second_touch_without_the_question(self):
        self.iphone.stubborn = True
        self.returns()
        self.look(10)
        self.assertEqual(self.iphone.places, [TILE] * 2)  # and never where the list would be
        self.assertEqual(self.places()["missed"], 1)
        self.assertEqual(self.stand.control.state()["state"], "ready")  # an AI does not have to wait for it

    def test_a_television_below_does_not_answer(self):
        """Neither before the list opens nor afterwards, or only at one of the two."""
        self.network.names = BELOW
        store.save(connect.FILE, {})
        self.look(4)
        for before, after in (OURS, OURS), (OURS, BELOW), (BELOW, OURS):
            def asks(ear, address, real=Ear.asks, after=after):
                self.network.names = after
                return real(ear, address)

            with self.subTest((before, after)), mock.patch.object(Ear, "asks", asks):
                self.iphone._show("Home")
                self.mirrored(True)
                self.iphone.log.clear()
                self.returns()
                self.network.names = before
                with self.assertLogs("mirrorhand.connect", "INFO") as logs:
                    self.look(4)
                self.assertEqual(self.chosen(), ["mirroring", "MirrorHand"])
                self.assertRegex(" ".join(logs.output), r"connected in \d+\.\d s$")
        self.assertEqual(len(self.known()["places"]), 1)

    def tries(self, learned, before, after, shown, comes=True):
        """Learns all these sets. Then before is what answers first, after is what answers when the list is open, and shown stands in it."""
        def asks(ear, address, real=Ear.asks):
            self.network.names = after
            return real(ear, address)

        store.save(connect.FILE, {})
        for self.network.names in learned:
            self.connector._looked, self.iphone.shows = False, None
            self.iphone._show("Home")
            self.mirrored(True)
            self.look(4)
            self.assertTrue(self.places())
        self.iphone.log.clear()
        self.returns()
        self.network.names, self.iphone.shows, self.iphone.comes = before, shown, comes
        with mock.patch.object(Ear, "asks", asks), mock.patch.multiple(connect, STARTS=0.5, PICTURE=0.5):
            self.look(2)
        return self.chosen()

    def test_receivers_that_answer_in_turn(self):
        """Each of them alone leaves this PC in the second row, but the iPhone shows both, and there it is the third."""
        attic = {PC: "MirrorHand", OTHER: "Attic"}
        self.assertEqual(self.tries((attic, HOME), attic, HOME, {**attic, **HOME}), ["mirroring"])
        self.assertEqual(self.tries((HOME, OURS), HOME, OURS, HOME), ["mirroring"], "the row is another one without the television")
        both = {**attic, **BELOW}
        self.assertEqual(self.tries((both, BELOW), OURS, OURS, both), [], "one of the two may stand above")
        with contextlib.closing(Ear(PC, self.group)) as ear:
            locked = connect._key(ear, {b"Attic", b"Television"})
        with mock.patch.object(connect, "_known", lambda id, real=connect._known: {**(k := real(id)), "places": {**k["places"], locked: None}}):
            self.assertEqual(self.tries((BELOW,), OURS, OURS, both), [], "also if that set is never tried again")
        zoo = {PC: "MirrorHand", OTHER: "Zoo"}
        self.assertEqual(self.tries((BELOW, zoo, {**BELOW, **zoo}), BELOW, zoo, {**BELOW, **zoo}, comes=False), ["mirroring", "MirrorHand"])
        self.assertEqual({*self.known()["places"].values()}, {None})

    def test_one_mistake_beside_a_television_is_enough_even_if_it_is_silent(self):
        for before, after in (BELOW, BELOW), (BELOW, OURS), (OURS, BELOW), (OURS, OURS):
            with self.subTest((before, after)):
                self.assertEqual(self.tries((BELOW,), before, after, BELOW, comes=False), ["mirroring", "MirrorHand"])
                self.assertEqual({*self.known()["places"].values()}, {None})
                for self.network.names in before, after:
                    self.assertEqual(self.places(), None)
                    self.iphone._show("Home")
                    self.connector._looked = False
                    self.mirrored(True)
                    self.iphone.log.clear()
                    self.look(1)
                    self.assertEqual(self.iphone.log, [], "not even a new look")

    def test_a_question_of_somebody_else_does_not_count(self):
        self.iphone.silent = True

        def forget(ear, real=Ear.forget):
            real(ear)
            says(self.group, connect.QUESTION, OTHER)

        with mock.patch.object(Ear, "forget", forget):
            self.returns()
            self.look()
        self.assertEqual(self.chosen(), ["mirroring"])
        self.assertEqual(self.places()["from"], PHONE)

    def test_a_receiver_that_comes_or_goes_while_the_list_is_open(self):
        for names in {**HOME, OTHER: "Attic"}, OURS, {TELEVISION: "Living Room"}:
            def asks(ear, address, real=Ear.asks, names=names):
                self.network.names = names
                return real(ear, address)

            def receivers(ear, real=Ear.receivers, names=names):
                changed, self.network.names = self.network.names != HOME, HOME  # they are as before again when a second try would begin
                return (PC in names, {name.encode() for address, name in names.items() if address != PC}) if changed else real(ear)

            with self.subTest(names), mock.patch.object(Ear, "asks", asks), mock.patch.object(Ear, "receivers", receivers):
                self.network.names = HOME
                self.iphone._show("Home")
                self.mirrored(True)
                self.iphone.log.clear(), self.iphone.places.clear()
                self.returns()
                self.look(4)
                self.assertEqual((self.chosen(), self.iphone.places), (["mirroring"], [TILE]))  # no second try either: a row may be where the symbol was

    def test_what_leads_nowhere_is_not_repeated(self):
        for names, comes, then in (OURS, True, 0), (OURS, False, 0), (HOME, True, 1), (HOME, False, 1):
            with self.subTest((names, comes)), mock.patch.multiple(connect, STARTS=0.5, PICTURE=0.5):
                store.save(connect.FILE, {"x": {}})
                self.network.names = names
                self.iphone._show("Home")
                self.mirrored(True)
                self.iphone.log.clear()
                self.iphone.comes = comes
                self.teach((SIDE, 900 if comes else 566.9 if names is HOME else 509.4))
                self.returns()
                self.look(3)
                self.assertEqual(len(self.chosen()), 2)  # one try only: the list was open
                self.assertEqual([*self.known()["places"].values()], [None] * then)  # None: beside a television, one mistake is enough
                self.assertEqual(store.load(connect.FILE)["x"], {})
        self.iphone.comes = True
        self.iphone._show("Home")
        self.mirrored(True)
        self.iphone.log.clear()
        self.look(2)
        self.assertEqual(self.iphone.log, [])  # not even a new look

    def test_a_picture_that_breaks_off_at_once(self):
        self.returns()
        with mock.patch.object(connect, "_close", lambda *_: self.mirrored(False)):
            self.look(4)
        self.assertEqual(self.chosen(), ["mirroring", "MirrorHand"])  # the list may still be open, so no second try

    def test_the_person_is_quicker(self):
        self.returns()
        with mock.patch.object(Ear, "forget", lambda _: self.iphone.publisher.tell(state=frames.CONNECTING)), self.assertRaises(PhoneError):
            self.look()
        self.mirrored(False)
        self.iphone._show("Home")
        self.look(1)
        self.assertEqual(self.chosen(), [])  # and no second try after that

    def test_mirrorhand_ends(self):
        self.returns()
        self.connector.close()
        with self.assertRaises(PhoneError):
            self.look()
        self.assertEqual(self.chosen(), [])
        self.assertFalse(self.connector._until(("live",), 5, mock.Mock()))


class Greeting(Knowing):
    """The iPhone comes home, locked and in a pocket: the person hears that one click is enough. Nothing touches it."""

    def setUp(self):
        super().setUp()
        for name, value in ("AWAY", 3.0), ("GREETS", (0.0, 0.8, 1.6)):  # away for longer than one look takes
            patch = mock.patch.object(connect, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.mirrored(False)
        self.connector.near(False)
        self.look(3.5)

    def comes(self, seconds=2.5):
        self.connector.near(True)
        self.quiet(seconds)

    def test_once_for_each_time_it_comes_home(self):
        self.comes()
        self.assertEqual(self.greeted, ["Home"])
        for away, greeted in (0.1, 1), (3.5, 2):  # out of reach for a moment, and for long
            self.connector.near(False)
            self.look(away)
            self.comes()
            self.assertEqual(len(self.greeted), greeted)

    def test_when_the_pc_has_slept(self):
        """Windows says only afterwards that Bluetooth was gone, and for a second. On 25 December 2026 nobody heard anything after ten hours."""
        for late, old in (True, False), (False, False), (True, True), (False, True):  # whether Bluetooth breaks off at all, and the picture still says «live»
            with self.subTest((late, old)):
                self.greeted.clear()
                self.connector.near(True)
                self.mirrored(True)
                self.look(0.2)
                self.mirrored(old)
                self.look()
                self.iphone.mirrored = False  # nobody has said it yet
                time.sleep(3.5)  # nothing runs meanwhile
                self.iphone.log.clear()
                self.look()
                self.assertEqual(self.greeted, [], "perhaps the iPhone has gone, and Windows does not know it yet")
                self.look(0.2)
                self.mirrored(False)
                for near in (False, True) if late else ():
                    self.connector.near(near)
                    self.look(0.1)
                self.look(2.5)
                self.assertEqual((len(self.greeted), self.iphone.log), (1, []))

    def test_also_when_the_pc_has_just_been_started(self):
        connector = Connector(self.exchange.phone, lambda: Ear(PC, self.group), lambda: self.greeted.append("start"))
        self.addCleanup(connector._frames.close)
        connector.near(True)
        connector._look()
        self.assertEqual(self.greeted, ["start"])

    def test_only_if_the_button_would_work(self):
        """In a café, or as long as the Wi-Fi is not there yet."""
        self.network.names = {**HOME, OTHER: "Attic"}
        self.connector.near(True)
        self.quiet(0.2)
        self.assertEqual(self.greeted, [])
        self.network.names = HOME
        self.quiet(2)
        self.assertEqual(len(self.greeted), 1)

    def test_not_later(self):
        """The receiver starts long after the iPhone has come."""
        self.iphone.publisher.tell(state=frames.CONNECTING)
        self.comes(0.2)
        with mock.patch.object(connect, "AGAIN", -1.5):
            self.mirrored(False)
            self.quiet(1)
        self.assertEqual(self.greeted, [])

    def test_not_if_it_is_connected_already(self):
        self.mirrored(True)
        self.connector.near(True)
        self.look(0.2)
        self.mirrored(False)
        self.connector._awake = -math.inf
        self.look(2)
        self.assertEqual(self.greeted, [])

    def test_not_without_the_wish_to_connect(self):
        store.save("settings.json", {"auto_connect": False})
        self.comes()
        self.assertEqual(self.greeted, [])


class Wanted(Knowing):
    """The person has pressed a button."""

    def connect(self, **more):
        self.connector.connect(threading.Event(), **more)

    def refused(self, code="CONNECT_FAILED"):
        with self.assertRaises(PhoneError) as e:
            self.connect()
        self.assertEqual(e.exception.code, code)
        self.assertNotIn("Living Room", str(e.exception))

    def test_long_after_the_last_picture(self):
        self.mirrored(False)
        self.look()
        self.assertTrue(self.connector.ready("waiting"))
        self.connect()
        self.assertEqual((self.chosen(), self.connector._state()), (["mirroring", "MirrorHand"], "live"))
        self.assertFalse(self.connector.ready("live"))
        self.connect()  # nothing to do
        self.assertEqual(len(self.iphone.log), 2)

    def test_an_ai_makes_way(self):
        self.mirrored(False)
        with contextlib.closing(Link("Claude")) as ai:
            ai("activity", step="think")
            self.connect()
            self.assertTrue(ai("status")["paused"])
        self.assertEqual(self.connector._state(), "live")

    def test_not_if_there_is_no_way(self):
        self.mirrored(False)
        for name, change in (("not near", lambda: self.connector.near(False)), ("locked", lambda: self.iphone.publisher.tell(state=frames.ASLEEP)),
                             ("no way", lambda: store.save(connect.FILE, {}))):
            with self.subTest(name):
                self.teach()
                self.connector.near(True)
                self.mirrored(False)
                change()
                self.refused()
        self.assertFalse(self.connector.ready("waiting"))
        self.assertEqual(self.iphone.places, [])

    def test_two_tries(self):
        self.mirrored(False)
        self.iphone.stubborn = True
        self.refused()
        self.assertEqual(self.iphone.places, [TILE] * 2)

    def test_a_locked_iphone_does_not_cost_the_way(self):
        """The list does not open then. On 25 December 2026 one press of the button at the wrong moment was enough to forget it."""
        self.mirrored(False)
        self.iphone.stubborn = True
        for missed in range(1, connect.MISSES):
            self.refused()
            self.assertEqual(self.places()["missed"], missed)
        self.assertTrue(self.connector.ready("waiting"))
        self.iphone.stubborn = False
        self.connect()
        self.assertEqual((self.connector._state(), self.places()["missed"]), ("live", 0))
        self.mirrored(False)
        self.iphone.stubborn = True
        for _ in range(connect.MISSES):
            self.refused()
        self.assertIsNone(self.places())  # the next picture shows where it is now

    def test_one_try_if_the_list_was_open(self):
        self.mirrored(False)
        self.iphone.comes = False
        with mock.patch.multiple(connect, STARTS=0.5, PICTURE=0.5):
            self.refused()
        self.assertEqual(self.chosen(), ["mirroring", "MirrorHand"])

    def test_cancelled(self):
        self.mirrored(False)
        stop = threading.Event()
        with mock.patch.object(Ear, "forget", lambda _: stop.set()), self.assertRaises(PhoneError) as e:
            self.connector.connect(stop)
        self.assertEqual((e.exception.code, self.iphone.places), ("STOPPED", []))


class Hearing(Timed):
    def setUp(self):
        super().setUp()
        self.meet({})
        self.ear = Ear(PC, self.group)
        self.addCleanup(self.ear.close)

    def test_who_asks(self):
        known = connect.QUESTION[:6] + b"\0\1" + connect.QUESTION[8:] + answer("Living Room")[12:]  # what it knows already is no answer
        for content in b"", b"\0" * 12, answer("Living Room"), connect.QUESTION.replace(b"airplay", b"printer"):
            says(self.group, content)
        self.assertEqual(self.ear.who_asks(0.2), set())
        says(self.group, connect.QUESTION), says(self.group, known, OTHER), says(self.group, connect.QUESTION, PC)
        self.assertEqual(self.ear.who_asks(0.2), {PHONE, OTHER})
        for kind in b"\x05_raop", b"\x0c_airplay-bds":  # all that iOS 26 asks when its list opens and it knows the receivers already
            says(self.group, connect.QUESTION.replace(b"\x08_airplay", kind))
            self.assertEqual(self.ear.who_asks(0.2), {PHONE})
        says(self.group, connect.QUESTION)
        self.assertTrue(self.ear.asks(PHONE, 5))
        says(self.group, connect.QUESTION)
        self.ear.forget()
        self.assertFalse(self.ear.asks(PHONE, 0.1))

    def test_somebody_who_never_stops(self):
        for _ in range(1200):
            says(self.group, connect.QUESTION)
        self.ear.forget()  # comes back

    def test_who_is_there(self):
        for self.network.direct in False, True:
            with self.subTest(direct=self.network.direct):
                self.network.names = {}
                self.assertEqual(self.ear.receivers(), (False, set()))
                self.network.names = HOME
                self.assertEqual(self.ear.receivers(), (True, {b"Living Room"}))
                self.network.names = {TELEVISION: "MirrorHand"}  # the one of somebody else
                self.assertEqual(self.ear.receivers(), (False, {b"MirrorHand"}))
                self.network.names = {**OURS, PC: "Another program"}
                self.assertEqual(self.ear.receivers(), (False, {b"Another program"}))

    def test_a_wifi_that_loses_questions(self):
        self.network.names, self.network.direct, self.network.lost = HOME, True, len(connect.ANSWERS) - 1
        self.assertEqual(self.ear.receivers(), (True, {b"Living Room"}))
        self.network.lost = len(connect.ANSWERS)
        self.assertEqual(self.ear.receivers(), (False, set()))

    def test_a_receiver_says_goodbye(self):
        says(self.group, answer("Living Room"), TELEVISION), says(self.group, answer("Living Room", 0), TELEVISION)
        self.assertEqual(self.ear.receivers(), (False, set()))

    def test_anybody_can_send_anything(self):
        """Each byte changed or cut off, references in a circle, noise."""
        whole, dice = answer("Living Room"), random.Random(1)
        circle = whole[:12] + b"\xc0\x0c" + whole[14:]
        contents = [whole[:i] for i in range(len(whole))] + [whole[:i] + bytes([dice.randrange(256)]) + whole[i + 1:] for i in range(len(whole))]
        contents += [circle, whole[:4] + b"\xff" * 8 + whole[12:], *(dice.randbytes(dice.randrange(200)) for _ in range(200))]
        for content in contents:
            with contextlib.suppress(struct.error, IndexError, ValueError):
                connect._read(content)
        says(self.group, circle), says(self.group, whole)
        self.assertEqual([names for _, _, names in self.ear._hear(0.3)], [{b"Living Room": True}])

    def test_no_network(self):
        with self.assertRaises(OSError):
            Ear("192.0.2.1", self.group)

    def test_what_a_person_can_try(self):
        """It says how many there are, and no name."""
        def forget(ear, real=Ear.forget):
            real(ear)
            says(self.group, connect.QUESTION)

        for names, code in (HOME, 0), ({}, 1):
            self.network.names = names
            with (mock.patch.object(connect, "Ear", lambda _: Ear(PC, self.group)), mock.patch.object(Ear, "forget", forget),
                  mock.patch.object(Ear, "who_asks", lambda ear, _, real=Ear.who_asks: real(ear, 0.3)),
                  mock.patch.object(connect.share, "own_address"), contextlib.redirect_stdout(io.StringIO()) as out):
                self.assertEqual(connect.main(), code)
            self.assertIn(f"beside {len(names) // 2} other", out.getvalue())
            self.assertIn("asked: 1", out.getvalue())
            self.assertNotIn("Living Room", out.getvalue())


class Life(unittest.TestCase):
    def test_it_goes_on_after_an_error_and_says_nothing_private(self):
        connector = Connector(None, None)
        looks = []

        def look():
            looks.append(1)
            if len(looks) == 9:
                connector.close()
            raise PhoneError("NOT_FOUND", "Living Room") if len(looks) == 2 else OSError("192.0.2.1")

        with mock.patch.object(connect, "EVERY", 0.01), mock.patch.object(connector, "_look", look), self.assertLogs("mirrorhand.connect") as logs:
            connector.start()
            end = time.monotonic() + 10
            while len(looks) < 9 and time.monotonic() < end:
                time.sleep(0.01)
            time.sleep(0.1)
        self.assertEqual([line.split(": ")[-1] for line in logs.output], ["OSError", "NOT_FOUND", "OSError"])

    def test_the_network_of_this_pc(self):
        """Only up to the socket: nothing goes out."""
        with mock.patch.object(connect.share, "own_address", return_value=PC), mock.patch.object(connect, "Ear") as ear:
            Connector(None)._ear()
        ear.assert_called_once_with(PC)


if __name__ == "__main__":
    unittest.main()
