# SPDX-License-Identifier: FSL-1.1-MIT
"""The connection doctor: what it says about a PC that is out of order, and what it would repair.

This PC is read for real but never changed: every place that would change it is replaced, and the tests look at what would
have happened. Control port, shared memory and text recognition are real too. Only the iPhone is drawn.
"""

import asyncio
import contextlib
import ctypes
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import airplay, api, bridge, desktop, doctor, frames, network, ocr, store, trial
from mirrorhand.control import Control
from mirrorhand.doctor import OK, PROBLEM, SKIPPED, WARNING, Doctor, Program
from mirrorhand.hands import Hands
from mirrorhand.link import PERSON, Link
from mirrorhand.model import PhoneError
from mirrorhand.network import Net
from tests import doctor_double as double
from tests.doctor_double import EXE, FIRST, LAUNCHER, PORT, RECEIVER, SERVICE, healthy, later, python, receiver, rule, service

PYTHON = getattr(sys, "_base_executable", sys.executable)  # a virtual environment would start the real Python as a child of a child
HOME, *_ = healthy()["networks"]
CABLE = Net("Ethernet Controller", 6, "192.0.2.8", True, "Home")
OPEN = {c: {"EnableFirewall": 1, "DoNotAllowExceptions": 0} for c in doctor.PROFILES}  # the switches of the firewall
PRIVATE = [rule(profiles=["Private"]), rule(protocol=17, profiles=["Private"])]
WAITING = {"picture": {"state": "waiting"}}
SLOW_RECEIVER = [*healthy()["programs"][:3], receiver(priority=8)]
WAITS = "import sys; print(1, flush=True); sys.stdin.read()"  # a program that lives until the test closes its input


def examine(one):
    """What this doctor finds, by id."""
    return {c.id: c for c in one._examine()[1]}


class Case(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        env = {"MIRRORHAND_HOME": home.name, "MIRRORHAND_CONTROL": str(PORT), "MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{uuid.uuid4().hex}"}
        for patch in mock.patch.dict(os.environ, env), mock.patch.object(frames, "DEAD", 60):  # on a busy PC, a heartbeat may come late
            patch.start()
            self.addCleanup(patch.stop)
        self.pc = healthy()  # what the doctor reads: values, functions, or errors
        self.did = []  # what would have changed the real PC

    def patch(self, name, value):
        patch = mock.patch.object(doctor, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def read(self, name):
        value = self.pc[name]
        if isinstance(value, Exception):
            raise value
        return value() if callable(value) else value

    def record(self, *names):
        return {name: lambda *given, n=name: self.did.append((n, *given)) for name in names}

    def doctor(self, kind=double.AtOnce, **options):
        facts = {name: partial(self.read, name) for name in self.pc}
        return kind(**{"facts": facts, "language": "en", **self.record("switch_on", "end", "show"), **options})

    def cure(self, *names, **values):
        """A repair that works: it makes these readings as they should be."""
        def repair(*given):
            self.did.append((names, *given))
            self.pc |= {name: healthy()[name] for name in names} | values
        return repair

    def able(self, **options):
        """One that has all functions for repairing."""
        return self.doctor(**{**self.record("restart_service", "restart_receiver", "allow_receiver"), **options})

    def checks(self, **changes):
        self.pc = {**healthy(), **changes}
        return examine(self.able())


WITH_PHONE_LINK = [*healthy()["programs"], Program(7, 1, "PhoneExperienceHost.exe")]
FINE = {"messages": {"problem": ""}, "contacts": {"problem": ""}}
HELD = {"wanted": ["messages"], "messages": {**FINE, "messages": {"problem": "PHONE_LINK"}}}

# what is different on this PC; the first check that is not fine; its state; words of the English and the German sentence; name of the repair
SICK = [
    ({"windows": 17_763}, "windows", PROBLEM, "too old, build 17763", "zu alt, Build 17763", "Open Settings"),
    ({"windows": 19_045}, "windows", WARNING, "Only Windows 11 is tested", "Getestet ist nur Windows 11", ""),
    ({"disk": 20e6}, "disk", PROBLEM, "almost full, 0.0 GB", "fast voll, frei sind 0,0 GB", "Open Settings"),
    ({"disk": 400e6}, "disk", WARNING, "almost full, 0.4 GB", "fast voll, frei sind 0,4 GB", "Open Settings"),
    ({"memory": (900e6, "game.exe", True)}, "memory", WARNING, "only 0.9 GB of memory left", "nur noch 0,9 GB Speicher", ""),
    ({"radio": None, "adapter": None}, "bluetooth", PROBLEM, "has no Bluetooth", "hat kein Bluetooth", ""),
    ({"radio": doctor.RADIO_OFF, "adapter": None}, "radio", PROBLEM, "Bluetooth is off", "Bluetooth ist ausgeschaltet", "Turn on"),
    ({"radio": doctor.RADIO_LOCKED, "adapter": None}, "radio", PROBLEM, "airplane mode", "Flugzeugmodus", ""),
    ({"adapter": (True, False)}, "role", PROBLEM, "cannot be a keyboard", "kann keine Tastatur sein", ""),
    ({"adapter": (False, True)}, "role", PROBLEM, "cannot be a keyboard", "kann keine Tastatur sein", ""),
    ({"adapter": None}, "role", WARNING, "only known once Bluetooth is on", "erst mit eingeschaltetem Bluetooth", ""),
    ({"networks": []}, "wifi", PROBLEM, "neither Wi-Fi nor a network port", "weder WLAN noch einen Netzwerkanschluss", ""),
    ({"networks": [Net("Virtual Ethernet Adapter", 6), Net("Bluetooth Device", 6)]}, "wifi", PROBLEM, "neither Wi-Fi", "weder WLAN", ""),
    ({"service": "off"}, "service", PROBLEM, "MirrorHand is not running", "MirrorHand läuft nicht", "Start"),
    ({"service": "silent"}, "service", PROBLEM, "running but does not answer", "läuft, antwortet aber nicht", "Start"),
    ({"service": "silent", "ports": {}}, "service", PROBLEM, "running but does not answer", "läuft, antwortet aber nicht", "Start"),
    ({"service": "silent", "programs": [Program(SERVICE, 1, "other.exe")]}, "service", PROBLEM, "other.exe has taken port", "other.exe belegt", ""),
    ({"service": "silent", "programs": [Program(SERVICE, 1, "python.exe", session=2), Program(os.getpid(), 1, "python.exe", session=1)]}, "service", PROBLEM,
     "for another user of this PC", "bei einem anderen Benutzer", ""),
    ({"service": "silent", "programs": [Program(SERVICE, 1, "other.exe", session=0), Program(os.getpid(), 1, "python.exe", session=1)]}, "service", PROBLEM,
     "other.exe has taken port", "other.exe belegt", ""),
    ({"api": False}, "api", WARNING, "does not answer. Settings, chat", "antwortet nicht. Einstellungen, Chat", "Start"),
    ({"api": False, "service": {**healthy()["service"], "api": "it ended with code 1: OSError"}}, "api", WARNING,
     "not answer (it ended with code 1: OSError).", "nicht (it ended with code 1: OSError).", "Start"),
    ({"service": {"advertising": ["STARTED", "ABORTED"]}}, "visible", PROBLEM, "cannot find this PC", "kann diesen PC nicht", "Start"),
    ({"service": {"advertising": [], "trouble": "BLUETOOTH_REFUSED service 1812"}}, "visible", PROBLEM,
     "keyboard (BLUETOOTH_REFUSED service 1812).", "finden (BLUETOOTH_REFUSED service 1812).", "Start"),
    ({"service": {}, "settings": True, **WAITING}, "settings", WARNING, "Windows Settings are open", "Windows-Einstellungen sind offen", ""),
    ({"service": {}, "paired": (0, False, False)}, "pairing", PROBLEM, "No iPhone is paired", "Noch ist kein iPhone", ""),
    ({"service": {}, "paired": (0, False, True)}, "pairing", PROBLEM, "only the way headphones are", "nur wie ein Kopfhörer", ""),
    ({"service": {}}, "keyboard", PROBLEM, "The pairing is stale", "Die Koppelung ist veraltet", ""),
    ({"service": {}, "paired": (1, False, False)}, "keyboard", PROBLEM, "not connected right now", "gerade nicht verbunden", ""),
    ({"service": {"keyboard": 1, "touch": 1, "media": 0}}, "keyboard", PROBLEM, "media keys", "Medientasten", ""),
    ({"service": {"keyboard": 1, "why_not": "another"}}, "keyboard", PROBLEM, "Only another iPhone", "nur ein anderes iPhone", ""),
    ({"service": {"keyboard": 2, "why_not": "unclear"}}, "keyboard", PROBLEM, "Several iPhones", "Mehrere iPhones", ""),
    ({"service": {"keyboard": 1, "touch": 0}}, "touch", PROBLEM, "does not know the touch screen", "kennt den Touchscreen noch nicht", ""),
    ({"delay": 300.4}, "delay", WARNING, "slow, 300 ms for each key. Normal is 2 to 14 ms. The processor is at 12 %", "Normal sind 2 bis 14 ms. Der", ""),
    ({**HELD, "programs": WITH_PHONE_LINK}, "messages", WARNING, "Phone Link by Microsoft is running", "Smartphone-Link von Microsoft läuft",
     "Quit Phone Link"),
    ({"wanted": ["messages"], "programs": WITH_PHONE_LINK}, "messages", WARNING, "Phone Link by Microsoft", "Smartphone-Link", "Quit Phone Link"),
    ({"wanted": ["notices"], "programs": WITH_PHONE_LINK, "service": {**healthy()["service"], "notices": "NO_NOTICES not shared"}, "messages": FINE},
     "messages", WARNING, "Phone Link by Microsoft", "Smartphone-Link", "Quit Phone Link"),
    (HELD, "messages", WARNING, "Another program holds", "Ein anderes Programm belegt", ""),
    ({"wanted": ["messages"], "messages": {**FINE, "messages": {"problem": "NO_MESSAGES"}}}, "messages", WARNING, "(NO_MESSAGES)", "(NO_MESSAGES)", ""),
    ({"wanted": ["contacts"], "messages": {**FINE, "contacts": {"problem": "NO_CONTACTS"}}}, "messages", WARNING, "(NO_CONTACTS)", "(NO_CONTACTS)", ""),
    ({"wanted": ["messages"], "messages": {**FINE, "messages": {"problem": "NO_BLUETOOTH"}}}, "messages", WARNING, "do not arrive now (NO_BLUETOOTH)",
     "kommen gerade nicht an (NO_BLUETOOTH)", ""),
    ({"networks": [Net("Wireless Adapter", 71)], **WAITING}, "network", PROBLEM, "not connected to any network", "mit keinem Netzwerk", "Open Settings"),
    ({"networks": [Net("Wireless Adapter", 71), Net("Virtual Ethernet Adapter", 6, "192.0.2.9", True)], **WAITING}, "network", WARNING,
     "only through a virtual adapter", "nur über einen virtuellen Adapter", "Open Settings"),
    ({"networks": [Net("Wireless Adapter", 71, "192.0.2.7", True, "Hotel Guest")], **WAITING}, "network", WARNING,
     "looks like a guest network", "sieht nach einem Gastnetz aus", "Open Settings"),
    ({"networks": [HOME, Net("WireGuard Tunnel", 53, "192.0.2.77")], **WAITING}, "vpn", WARNING,
     "A VPN is on: WireGuard Tunnel", "Ein VPN ist eingeschaltet: WireGuard Tunnel", "Open Settings"),
    ({"picture": {"state": "off"}, "service": {**healthy()["service"], "receiver": airplay.PREPARES}, "programs": healthy()["programs"][:3]}, "receiver",
     PROBLEM, "is being prepared", "wird vorbereitet", ""),  # no button: a restart would begin it anew
    ({"receiver": None}, "receiver", PROBLEM, "is missing: uxplay.exe", "fehlt: uxplay.exe", ""),
    ({"picture": {"state": "off"}, "service": {**healthy()["service"], "receiver": "[WinError 5] No access."}}, "receiver", PROBLEM,
     "is not running ([WinError 5] No access).", "läuft nicht ([WinError 5] No access).", "Restart"),
    ({"programs": healthy()["programs"][:3]}, "receiver", PROBLEM, "is not running", "läuft nicht", "Restart"),
    ({"ports": {PORT: SERVICE}}, "receiver", PROBLEM, "accepts no connection", "nimmt keine Verbindung an", "Restart"),
    ({"decoder": False}, "receiver", WARNING, "without the fast decoder", "ohne den schnellen Decoder", ""),
    ({"programs": SLOW_RECEIVER}, "receiver", WARNING, "uxplay.exe runs without high priority", "uxplay.exe läuft ohne Vorrang", "Restart"),
    ({"programs": SLOW_RECEIVER, "picture": {"state": "lost"}}, "receiver", PROBLEM, "and the picture breaks off", "und das Bild bricht ab", "Restart"),
    ({"programs": [replace(p, priority=8) for p in healthy()["programs"]]}, "receiver", WARNING, "MirrorHand runs without high priority",
     "MirrorHand läuft ohne Vorrang", "Start"),
    ({"programs": [*healthy()["programs"], Program(7, 1, "AirServer.exe")], **WAITING}, "rivals", WARNING,
     "AirServer.exe receives AirPlay too", "AirServer.exe empfängt auch AirPlay", ""),
    ({"programs": [*healthy()["programs"], receiver(7, 1, name="Other")], **WAITING}, "rivals", WARNING,
     "uxplay.exe receives AirPlay too", "uxplay.exe empfängt auch AirPlay", ""),
    ({"programs": [*healthy()["programs"], Program(7, 1, "game.exe")], "ports": {PORT: SERVICE, FIRST: RECEIVER, FIRST + 2: 7}, **WAITING}, "rivals",
     WARNING, "game.exe receives AirPlay too, or has taken the port", "game.exe empfängt auch AirPlay oder belegt", ""),
    ({"firewall": ([], OPEN), **WAITING}, "firewall", PROBLEM, "does not let the iPhone through to uxplay.exe", "nicht zu uxplay.exe durch", "Allow"),
    ({"firewall": ([rule("Block")], OPEN), **WAITING}, "firewall", PROBLEM,
     "when somebody cancels the question of Windows", "wenn jemand die Frage von Windows abbricht", "Open Settings"),
    ({"firewall": ([rule(), rule(protocol=17)], {doctor.PUBLIC: {"DoNotAllowExceptions": 1}}), **WAITING}, "firewall", PROBLEM,
     "blocks all incoming connections", "blockiert alle eingehenden Verbindungen", "Open Settings"),
    ({"firewall": (PRIVATE, OPEN), **WAITING}, "firewall", PROBLEM, "marked as public", "gilt als öffentlich", "Open Settings"),
    ({"firewall": ([], OPEN)}, "firewall", WARNING, "clipboard do not work. The firewall does not let the iPhone through to python.exe",
     "Dateien und Zwischenablage gehen nicht. Die Firewall lässt das iPhone nicht zu python.exe durch", "Allow"),
    ({"firewall": ([*healthy()["firewall"][0], rule("Block", app=double.PYTHON)], OPEN), **WAITING}, "firewall", WARNING,
     "do not work. A rule of the firewall blocks python.exe", "gehen nicht. Eine Regel der Firewall sperrt python.exe", "Open Settings"),
    ({"firewall": ([rule(app=double.PYTHON, profiles=["Private"])], OPEN)}, "firewall", WARNING, "do not work. This network is marked as public",
     "gehen nicht. Dieses Netzwerk gilt als öffentlich", "Open Settings"),
    (WAITING, "mirroring", PROBLEM, "does not show its screen here yet", "zeigt sein Bild noch nicht hier", ""),
    ({"picture": {"state": "asleep"}}, "lock", PROBLEM, "The iPhone is locked", "Das iPhone ist gesperrt", ""),
    ({"picture": {"state": "connecting"}}, "picture", PROBLEM, "no picture has come yet", "es kam noch kein Bild", ""),
    ({"picture": {"state": "lost"}}, "picture", PROBLEM, "No picture comes from the iPhone", "Vom iPhone kommt kein Bild mehr", ""),
    ({"text": "NO_OCR_LANGUAGE"}, "text", PROBLEM, "lacks text recognition", "fehlt die Texterkennung", "Open Settings"),
    ({"text": "unread"}, "text", PROBLEM, "does not read correctly", "liest nicht richtig", "Open Settings"),
]


class Judging(Case):
    def test_a_healthy_pc(self):
        checks = self.checks()
        self.assertEqual([*checks], list(doctor.CHECKS))
        for c in checks.values():
            with self.subTest(c.id):
                self.assertEqual((c.state, c.todo, c.fix), (OK, (), ""))
                self.assertTrue(all(c.title) and all(c.detail))
                self.assertNotEqual(*c.detail)

    def test_every_illness_is_found_at_its_place(self):
        """Everything before it is fine, and after a problem nothing else is said."""
        for changes, id, state, english, german, label in SICK:
            with self.subTest(english):
                checks = self.checks(**changes)
                first = next(c for c in checks.values() if c.state != OK)
                self.assertEqual((first.id, first.state), (id, state))
                self.assertIn(german, first.detail[0])
                self.assertIn(english, first.detail[1])
                self.assertEqual(first.told("en")["fix"], label)
                self.assertTrue(first.todo or state == WARNING)
                rest = [(c.state, c.detail, c.todo, c.fix) for c in checks.values()][list(checks).index(id) + 1:]
                if state == PROBLEM:
                    self.assertLessEqual(set(rest), {(SKIPPED, doctor.NOT_YET, (), "")})
                elif "picture" not in changes:
                    self.assertEqual({r[0] for r in rest}, {OK})

    def test_what_only_waits(self):
        """Then nothing is broken: it is the turn of the person, or it takes a moment. A window that guides them must not show it as an error."""
        waits = set()
        for changes, id, _, english, *_ in SICK:
            if self.checks(**changes)[id].told("en")["waits"]:
                waits.add((id, english))
        self.assertEqual(waits, {("pairing", "No iPhone is paired"), ("receiver", "is being prepared"),
                                 ("mirroring", "does not show its screen here yet")})  # and the keyboard, in the test of one that has just started
        self.assertFalse(any(c.told("en")["waits"] for c in self.checks().values()))

    def test_what_is_fine_all_the_same(self):
        listens = {"keyboard": 1, "touch": 1}
        for changes, id, english in (
            ({"windows": 22_000}, "windows", "Windows 11, build 22000"), ({"disk": 1.5e9}, "disk", "1.5 GB are free"),
            ({"radio": None}, "radio", "Bluetooth is on"), ({"radio": 0}, "radio", "Bluetooth is on"),  # Windows does not know the radio, but it works
            ({"radio": OSError()}, "bluetooth", "has Bluetooth"), ({"networks": [CABLE]}, "wifi", "a cable to the same router"),
            ({"settings": True}, "settings", "not in the way"),
            ({"service": listens, "paired": (0, False, False)}, "pairing", "is paired"),  # it listens, so it must be paired
            ({"service": {**listens, "advertising": ["ABORTED"]}}, "visible", "can find this PC"),
            ({"networks": [replace(HOME, network="Guest"), Net("Tunnel", 131, "192.0.2.77")]}, "network", "in the same network"),
            ({"networks": [HOME, Net("Tunnel", 131, "192.0.2.77")]}, "vpn", "No VPN"), ({"networks": [HOME, Net("Tunnel", 131)], **WAITING}, "vpn", "No VPN"),
            ({"firewall": ([rule(app=double.PYTHON)], OPEN)}, "firewall", "lets the iPhone through"), ({"decoder": OSError()}, "receiver", "is running"),
            ({"programs": [*healthy()["programs"], receiver(7, 1, name="Other", priority=8)]}, "receiver", "is running"),  # that one is not ours
            ({"picture": {"state": "connecting"}}, "mirroring", "has chosen MirrorHand"),
            ({"programs": WITH_PHONE_LINK}, "messages", "are switched off"), ({"wanted": ["messages"]}, "messages", "Nothing is in the way"),
            ({"wanted": ["messages"], "messages": FINE, "programs": WITH_PHONE_LINK}, "messages", "Nothing is in the way"),  # it runs, but holds nothing
            ({"wanted": ["contacts"], "programs": WITH_PHONE_LINK}, "messages", "Nothing is in the way"),  # they come all the same
            ({"picture": {"state": "live", "fps": 0, "age": 41.7}}, "picture", "holds still. The last one came 42 s ago, which is normal"),
            ({"picture": {"state": "live", "fps": 37, "age": 0.0}}, "picture", "37 pictures in the last second"),
        ):
            with self.subTest(english):
                check = self.checks(**changes)[id]
                self.assertEqual(check.state, OK)
                self.assertIn(english, check.detail[1])

    def test_a_delay_that_was_not_measured_holds_nothing_up(self):
        checks = self.checks(delay=None)
        self.assertEqual((checks["delay"].state, checks["delay"].told("en")["ok"]), (SKIPPED, None))
        self.assertIn("somebody is using the iPhone", checks["delay"].detail[1])
        self.assertEqual(checks["text"].state, OK)

    def test_why_bluetooth_is_slow(self):
        """The largest program is named and only named."""
        busy, full, closer = (99.6, "game.exe", True), (500e6, "sql.exe", False), "Put the iPhone closer"
        close, wait = "Close programs you do not need right now. game.exe uses the most processor time.", "sql.exe uses the most memory, a service"
        for changes, *words in (({}, closer), ({"processor": busy}, close), ({"memory": full}, wait), ({"processor": busy, "memory": full}, close, wait),
                                ({"processor": OSError(), "memory": OSError()}, closer)):
            with self.subTest(changes):
                check = self.checks(delay=300, **changes)["delay"]
                self.assertEqual((check.state, check.fix, check.todo[-1]), (WARNING, "", doctor.KEY_REPEAT))
                for step, start in zip(check.todo[:-1], words, strict=True):
                    self.assertTrue(step[1].startswith(start), step)
        self.assertNotIn("processor", self.checks(delay=300, processor=OSError())["delay"].detail[1])

    def test_a_busy_processor_does_no_harm_if_the_iphone_answers_quickly(self):
        for delay, state in (8.0, OK), (0.0, OK), (300, WARNING), (None, WARNING), (OSError(), WARNING):
            check = self.checks(processor=(97.4, "game.exe", True), delay=delay)["processor"]
            self.assertEqual((check.state, len(check.todo)), (state, 2 * (state == WARNING)))
        self.assertIn("Der PC ist sehr beschäftigt, der Prozessor zu 97 % belegt.", check.detail[0])
        self.assertIn("The PC is very busy, its processor is at 97 %.", check.detail[1])
        self.assertIn("Keyboards & Typing > Key Repeat on the iPhone and turn it off", check.todo[1][1])  # the person does it, never the doctor

    def test_ai_programs(self):
        on, off = double.client("Claude Code", connected=True), double.client("Codex")
        for programs, state, english in (([off, on, double.client("Cursor", connected=True)], OK, "Connected: Claude Code, Cursor."),
                                         ([on, {**off, "outdated": True}], WARNING, "The entry of MirrorHand in Codex is outdated or off."),
                                         ([off, {**off, "problem": "SETTINGS_DAMAGED: line 4."}], WARNING, "yet (SETTINGS_DAMAGED: line 4)."),
                                         ([], WARNING, "No AI program is connected with MirrorHand yet.")):
            check = self.checks(clients=programs)["ai"]
            self.assertEqual((check.state, check.fix), (state, ""))
            self.assertTrue(check.detail[1].endswith(english), check.detail)

    def test_one_that_has_just_started_gets_time(self):
        """The iPhone comes back by itself in half a minute."""
        check = self.checks(service={}, programs=[service(SERVICE, 1, age=4), receiver(age=3)])["keyboard"]
        self.assertRegex(check.detail[1], r"MirrorHand started \d+ s ago")
        self.assertTrue(check.waits)
        self.assertIn("Wait half a minute", check.todo[0][1])
        self.assertIn("stale", self.checks(service={}, programs=OSError())["keyboard"].detail[1])  # as if it had been running for long

    def test_a_stale_pairing_is_explained_but_never_removed(self):
        for listens, id in ({}, "keyboard"), ({"keyboard": 1}, "touch"):
            check = self.checks(service=listens)[id]
            english = " ".join(step[1] for step in check.todo)
            places = [english.index(words) for words in ("choose Remove device", "Forget This Device", "close Windows Settings", "under Other Devices", "Pair")]
            self.assertEqual(places, sorted(places))
            self.assertEqual(check.fix, "")

    def test_the_name_of_the_network_helps_to_compare(self):
        self.assertIn("The PC is in «Home»", self.checks(**WAITING)["mirroring"].todo[-1][1])
        for networks in OSError(), [replace(HOME, network="")]:
            self.assertTrue(self.checks(networks=networks, **WAITING)["mirroring"].todo[-1][1].endswith("in another Wi-Fi."))

    def test_a_name_from_outside_steers_nothing(self):
        checks = self.checks(networks=[replace(HOME, network="Guest\x1b[2J\r\n\u202e")], **WAITING)
        self.assertIn("«Guest[2J» looks like", checks["network"].told("en")["detail"])
        self.assertIn("«Guest[2J»", checks["mirroring"].told("de")["todo"][-1])

    def test_the_texts(self):
        """Sentences of at most 45 words, no dashes, German in Swiss spelling."""
        for changes, id, *_ in SICK:
            found = doctor._judge(doctor.CHECKS[id][-1], doctor._Facts({**healthy(), **changes}))
            for text in (*found.detail, *(words for step in found.todo for words in step)):
                with self.subTest(text):
                    self.assertRegex(text, r"^[\w«].*[.:]$")
                    self.assertNotRegex(text, r"[–—ß]| - |\b(None|nan)\b")
                    self.assertLessEqual(max(len(s.split()) for s in re.split(r"[.:] ", text)), 45)


class Chain(Case):
    def test_what_cannot_be_read_is_a_warning_and_the_rest_goes_on(self):
        for error, words in ((OSError(5, "no"), "(OSError)"), (PhoneError("OCR_FAILED", "x"), "(OCR_FAILED)"), (ZeroDivisionError(), "(ZeroDivisionError)"),
                             (TimeoutError(), "Windows does not answer")):
            with self.subTest(words):
                checks = self.checks(disk=error)
                self.assertIn(words, checks["disk"].detail[1])
                self.assertEqual(checks.pop("disk").state, WARNING)
                self.assertEqual({c.state for c in checks.values()}, {OK})

    def test_odd_values_do_not_break_it(self):
        for odd in None, "", "x", -1, [], {}, (1,), object():
            for name in healthy():
                facts = doctor._Facts({**healthy(), name: odd})
                for id, (*_, judge) in doctor.CHECKS.items():
                    with self.subTest(name=name, odd=odd, id=id):
                        self.assertIsInstance(doctor._judge(judge, facts), doctor.Finding)

    def test_nothing_can_be_read(self):
        self.assertEqual({c.state for c in self.checks(**dict.fromkeys(healthy(), OSError())).values()}, {WARNING})

    def test_nobody_waits_for_what_hangs(self):
        self.patch("LIMIT", 0.4)
        asked, free = [], threading.Event()
        self.addCleanup(free.set)

        def hangs():
            asked.append(1)
            free.wait(60)
            return "off"

        self.pc["service"] = hangs
        one = self.doctor()
        one.but = "service",
        for _ in range(3):
            began = time.monotonic()
            checks = examine(one)
            self.assertLess(time.monotonic() - began, 15)
            self.assertIn("Windows does not answer", checks["service"].detail[1])
            self.assertEqual(checks["network"].state, OK)
        self.assertEqual(len(asked), 1)  # a second one would only hang too
        free.set()
        one._work["service"].result(60)
        self.patch("LIMIT", 60)
        self.assertIn("not running", examine(one)["service"].detail[1])
        self.assertEqual(len(asked), 2)

    def test_no_thread_can_begin(self):
        """Windows starts none while it loads a program file, and that takes long if an antivirus program is looking at it."""
        self.patch("LIMIT", 0.4)
        free = threading.Event()
        self.addCleanup(free.set)
        self.pc["windows"] = lambda: double.hold_loader(free, 60)
        one = self.doctor(kind=Doctor)
        for _ in range(2):  # the second time it is certainly loading already
            began = time.monotonic()
            self.assertIn("Windows does not answer", examine(one)["windows"].detail[1])
            self.assertLess(time.monotonic() - began, 30)

    def test_no_memory_for_a_thread(self):
        self.patch("LIMIT", 60)
        one = self.doctor(kind=Doctor)
        with mock.patch("_thread.start_new_thread", side_effect=RuntimeError("can't start new thread")):
            self.assertEqual({c.state for c in examine(one).values()}, {WARNING})
        self.assertEqual({c.state for c in examine(one).values()}, {OK})

    def test_several_at_once(self):
        self.patch("LIMIT", 60)
        self.pc["service"] = "off"
        one, found = self.able(kind=Doctor), []
        threads = [threading.Thread(target=lambda: found.append(json.dumps(one.report()))) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual((len(found), len(set(found))), (8, 1))

    def test_the_report(self):
        self.pc["service"] = "off"
        for language, *words in (("de", "MirrorHand läuft", "MirrorHand läuft nicht.", ["Starte MirrorHand mit «start.cmd» in seinem Ordner."], "Starten"),
                                 ("en", "MirrorHand is running", "MirrorHand is not running.", ["Start MirrorHand with start.cmd in its folder."], "Start")):
            checks = self.able(language=language).report()["checks"]
            said = dict(zip(("title", "detail", "todo", "fix"), words, strict=True))
            self.assertEqual(checks[9], {"id": "service", "ok": False, "state": PROBLEM, **said, "waits": False})
            self.assertEqual([c["ok"] for c in checks], [True] * 9 + [False] + [None] * (len(checks) - 10))

    def test_it_speaks_the_language_of_windows(self):
        self.assertIn(doctor.windows_language(), ("de", "en"))
        self.assertEqual(Doctor(facts={}).language, doctor.windows_language())


class Hardware(Case):
    def test_whether_this_pc_can_do_it_at_all(self):
        for changes, able, wrong in (
            ({}, True, []), ({"windows": 17_763}, False, ["windows"]), ({"adapter": None, "radio": None}, False, ["bluetooth"]),
            ({"adapter": (True, False)}, False, ["role"]), ({"networks": []}, False, ["wifi"]), ({"disk": 0}, False, ["disk"]),
            ({"radio": doctor.RADIO_OFF, "adapter": None}, None, ["radio"]), ({"radio": doctor.RADIO_OFF}, True, ["radio"]),
            ({"adapter": TimeoutError()}, None, []), ({"windows": 17_763, "networks": []}, False, ["windows", "wifi"]),
        ):
            with self.subTest(changes):
                self.pc = {**healthy(), **changes}
                told = self.doctor().hardware()
                self.assertIs(told["able"], able)
                self.assertEqual([c["id"] for c in told["checks"]], ["windows", "disk", "bluetooth", "radio", "role", "wifi"])
                self.assertEqual([c["id"] for c in told["checks"] if c["ok"] is False], wrong)

    def test_it_asks_only_what_works_before_the_installation(self):
        for name in set(self.pc) - {"windows", "disk", "radio", "adapter", "networks"}:
            self.pc[name] = partial(self.did.append, name)
        self.assertTrue(self.doctor().hardware()["able"])
        self.assertEqual(self.did, [])


class Copies(Case):
    """Programs of ours that are in the way. The real list of programs is never used here, because end() would mean them."""

    def setUp(self):
        super().setUp()
        self.patch("OVERLAP", 600)  # on a busy PC this test can take longer than the 10 s

    def strays(self, *programs, ports=None):
        """Whom the repair would end."""
        self.patch("RETURN", 0)
        self.did.clear()
        self.pc |= {"programs": list(programs), "ports": {PORT: SERVICE} if ports is None else ports}
        self.able().fix("copies")
        return [program.pid for _, program in self.did]

    def finding(self):
        return examine(self.able())["copies"]

    def test_what_is_left_alone(self):
        self.assertEqual(self.strays(*healthy()["programs"]), [])
        for other in (Program(7, 1, "notepad.exe"), python(7, 1, "-m", "pylint", "hid_peripheral.py"), python(7, 1, "-c", "hid_peripheral.py"),
                      python(7, 1, r"C:\elsewhere\mirror.py"), python(7, 1, "mirror.py"), python(7, 1), python(7, 1, "-m", "mirrorhand.mcp"),
                      receiver(7, 1, name="Other"), service(7, 1, age=3)):  # one that has just started may be about to replace the old one
            with self.subTest(other.words):
                self.assertEqual(self.strays(*healthy()["programs"], other), [])

    def test_version_1(self):
        folder = self.home / "old"
        (folder / ".venv" / "Scripts").mkdir(parents=True)
        for name in ("hid_peripheral.py", "mirror.py"):
            (folder / name).touch()
        inside = Program(23, 1, "python.exe", time.time(), path=str(folder / ".venv" / "Scripts" / "python.exe"), words=("python", "mirror.py"))
        old = [python(21, 1, "hid_peripheral.py", "--touch"), python(22, 1, str(folder / "mirror.py")), inside, receiver(24, 23, age=-1, name="Test")]
        self.assertEqual(sorted(self.strays(*healthy()["programs"], *old)), [21, 22, 23, 24])
        self.pc["programs"] = [python(SERVICE, 1, "hid_peripheral.py")]  # it holds the port of the new one
        self.assertIn("old version 1", self.finding().detail[1])
        self.assertEqual(self.finding().told("en")["fix"], "Quit")

    def test_the_second_service_goes_with_all_it_has_started(self):
        second = [service(31, 1, age=900), service(32, 31, age=899), receiver(33, 32, age=890)]
        self.assertEqual(self.strays(*healthy()["programs"], *second), [31, 32, 33])
        self.assertIn("running twice", self.finding().detail[1])
        self.assertEqual(self.strays(*healthy()["programs"], *second, ports={}), [LAUNCHER, SERVICE, RECEIVER])  # nobody has the port: the newest one stays
        self.assertEqual(self.strays(service(os.getpid(), 1), service(SERVICE, 1)), [])  # the doctor may be part of a service

    def test_a_receiver_whose_service_is_gone(self):
        for others in [], [Program(99, 1, "newer.exe", time.time())]:  # the number of the parent may belong to another program by now
            self.assertEqual(self.strays(*healthy()["programs"], receiver(41, 99), *others), [41])
            self.assertIn("A receiver from earlier", self.finding().detail[1])


class Firewall(Case):
    def test_verdicts(self):
        both = rule(), rule(protocol=17)
        for rules, verdict in (
            ((), "missing"), (both, "allowed"), ((rule(protocol=0),), "allowed"), ((rule(),), "missing"), ((*both, rule("Block")), "blocked"),
            ((*both, rule("Block", 17)), "blocked"), ((*both, rule("Block", 1)), "allowed"), ((*both, rule("Block", active="FALSE")), "allowed"),
            ((*both, rule("Block", way="Out")), "allowed"), ((*both, rule("Block", profiles=["Domain"])), "allowed"),
            ((*both, rule("Block", profiles=[])), "blocked"), ((rule(profiles=[]), rule(protocol=17, profiles=[])), "allowed"), (PRIVATE, "missing"),
            ((rule("Block", app=r"D:\other\uxplay.exe"),), "missing"), ((rule("Block", app=str(EXE).upper()),), "blocked"),
            ((rule("Block", app=str(EXE).replace(r"C:\Program Files", "%ProgramFiles%")),), "blocked"),
            (("", "uxplay.exe", "|||uxplay.exe", "Action=Block|App=uxplay.exe"), "missing"),
        ):
            with self.subTest(verdict=verdict, last=rules[-1:]):
                self.assertEqual(doctor._verdict(rules, EXE, "Public", ("6", "17")), verdict)
        for rules, verdict in ((rule(),), "allowed"), ((rule(protocol=17),), "missing"), ((rule(), rule("Block", 17)), "allowed"):
            self.assertEqual(doctor._verdict(rules, EXE, "Public", ("6",)), verdict)  # for a program that needs only one of them

    def look(self, rules, *networks, switches=OPEN):
        return self.checks(firewall=([*rules, rule(app=double.PYTHON, profiles=[])], switches), networks=list(networks), **WAITING)["firewall"]

    def test_the_receiver_needs_both_protocols(self):
        for protocol in 6, 17:
            self.assertIn("not let the iPhone through to uxplay.exe", self.look([rule(protocol=protocol)], HOME).detail[1])

    def test_it_can_be_off(self):
        self.assertEqual(self.look([], HOME, switches={doctor.PUBLIC: {"EnableFirewall": 0}}).state, OK)

    def test_only_the_networks_of_this_pc_count(self):
        trusted = replace(HOME, category=doctor.PRIVATE)
        self.assertEqual(self.look(PRIVATE, trusted).state, OK)
        self.assertEqual(self.look(PRIVATE, trusted, CABLE).state, PROBLEM)
        self.assertEqual(self.look(PRIVATE, trusted, Net("VPN", 53, "192.0.2.77", True)).state, OK)

    def test_a_rule_that_blocks_is_explained_and_never_changed(self):
        """Somebody has pressed Cancel. Only a person changes that back, even if a function for the rules is there."""
        check = self.look([rule(), rule(protocol=17), rule("Block")], HOME)
        self.assertEqual(check.fix, doctor.ALLOWED_APPS)
        self.assertIn(f"add it with Allow another app: «{EXE}».", check.todo[1][1])
        self.assertIn("Tick Private next to uxplay, not Public", check.todo[2][1])
        self.assertIn("«Privat», nicht bei «Öffentlich»", check.todo[2][0])
        told = self.able().fix_all()
        self.assertEqual((self.did, told["fixed"]), ([("show", doctor.ALLOWED_APPS)], []))

    def test_how_to_make_the_own_wifi_private_if_it_is_not(self):
        """The tick alone would not help there."""
        for category, more in (doctor.PUBLIC, 1), (doctor.PRIVATE, 0):
            with self.subTest(category=category):
                todo = self.look([], replace(HOME, category=category)).todo
                self.assertEqual(len(todo), 3 + more)
                self.assertEqual("Network profile type > Private network" in todo[-1][1], bool(more))

    def test_the_shortcut_stays_outside_in_a_public_network(self):
        cafe, trusted = replace(HOME, id="a"), replace(HOME, category=doctor.PRIVATE)
        for networks, allowed, state in (
            ([cafe], [], WARNING), ([cafe], ["b"], WARNING), ([cafe], ["a"], OK), ([trusted], [], OK), ([cafe, replace(trusted, address="192.0.2.8")], [], OK),
            ([cafe], None, OK), ([replace(HOME, gateway=False)], [], OK),  # nobody uses the shortcut; no network at all
        ):
            with self.subTest(networks=networks, allowed=allowed):
                self.assertEqual(self.checks(networks=networks, allowed=allowed)["firewall"].state, state)
        check = self.checks(networks=[cafe], allowed=[])["firewall"]
        self.assertIn("The shortcut on the iPhone cannot reach this PC", check.detail[1])
        self.assertIn("Private network", check.todo[0][1])

    def test_who_has_the_shortcut(self):
        self.assertIsNone(doctor.READERS["allowed"]())
        store.save(bridge.FILE, {"an iPhone": {}})
        self.assertEqual(doctor.READERS["allowed"](), [])
        store.save(network.FILE, {"allowed": ["a"]})
        self.assertEqual(doctor.READERS["allowed"](), ["a"])

    def test_files_need_a_rule_for_the_python_that_windows_sees(self):
        """In a virtual environment that is not sys.executable, which only starts the real one."""
        seen, hidden = healthy()["programs"], [replace(p, path="") for p in healthy()["programs"]]
        for programs, app, state in (seen, double.PYTHON, OK), (seen, sys.executable, WARNING), (hidden, sys.executable, OK), (hidden, double.PYTHON, WARNING):
            with self.subTest(app=app, state=state):
                self.assertEqual(self.checks(programs=programs, firewall=([rule(app=app)], OPEN))["firewall"].state, state)

    def test_only_the_person_knows_whether_a_network_is_their_own(self):
        """The new rule is for private networks and this one is public. No program changes that, but the page for it opens."""
        self.pc |= {"firewall": ([], OPEN), **WAITING}
        told = self.able(allow_receiver=self.cure(firewall=(PRIVATE, OPEN))).fix_all()
        self.assertEqual((self.did, told["fixed"], told["failed"]), ([((), EXE), ("show", "ms-settings:network")], [], ""))
        self.assertIn("If it is your own: Windows Settings > Network", next(c for c in told["checks"] if not c["ok"])["todo"][0])


class Repairing(Case):
    def setUp(self):
        super().setUp()
        self.patch("RETURN", 2.0)

    @staticmethod
    def first_bad(told):
        return next(c for c in told["checks"] if not c["ok"])

    def test_each_repair_calls_exactly_its_function(self):
        self.patch("RETURN", 0.1)
        for changes, id, did in (
            ({"radio": doctor.RADIO_OFF, "adapter": None}, "radio", ("switch_on",)), ({"service": "off"}, "service", ("restart_service",)),
            ({"picture": {"state": "off"}}, "receiver", ("restart_receiver",)), ({"firewall": ([], OPEN), **WAITING}, "firewall", ("allow_receiver", EXE)),
        ):
            with self.subTest(id):
                self.pc, self.did = {**healthy(), **changes}, []
                told = self.able().fix(id)
                self.assertEqual((self.did, told["fixed"], told["failed"]), ([did], [], "The repair has changed nothing."))  # and it is not tried twice
                self.assertEqual(self.first_bad(told)["id"], id)
        self.assertEqual(self.able(language="de").fix("firewall")["failed"], "Die Reparatur hat nichts geändert.")

    def test_without_a_function_the_right_page_opens(self):
        for changes, id, page in (({"service": "off"}, "service", ""), ({"firewall": ([], OPEN), **WAITING}, "firewall", doctor.ALLOWED_APPS),
                                  ({"text": "NO_OCR_LANGUAGE"}, "text", "ms-settings:regionlanguage")):
            with self.subTest(id):
                self.pc, self.did = {**healthy(), **changes}, []
                told = self.doctor().fix(id)
                self.assertEqual((self.did, told["fixed"]), ([("show", page)] if page else [], []))

    def test_one_button_works_through_the_chain(self):
        stray = service(31, 1, age=900)
        self.pc |= {"radio": doctor.RADIO_OFF, "adapter": None, "programs": [*healthy()["programs"], stray], "service": "off", "api": False,
                    "picture": {"state": "off"}, "firewall": ([], OPEN)}
        told = self.able(switch_on=self.cure("radio", "adapter"), end=self.cure("programs"), restart_service=self.cure("service", "api"),
                         restart_receiver=self.cure(**WAITING), allow_receiver=self.cure("firewall")).fix_all()
        self.assertEqual(self.did, [(("radio", "adapter"),), (("programs",), stray), (("service", "api"),), ((),), (("firewall",), EXE)])
        self.assertEqual((told["fixed"], told["failed"]), (["radio", "copies", "service", "receiver", "firewall"], ""))
        first = self.first_bad(told)  # and here a person has to go on
        self.assertEqual((first["id"], first["fix"]), ("mirroring", ""))
        self.assertIn("swipe down from the top right to Control Center", first["todo"][0])

    def test_it_stops_where_a_person_has_to_do_something(self):
        self.pc |= {"service": {}, "paired": (0, False, False), "firewall": ([], OPEN), "picture": {"state": "off"}}
        told = self.able().fix_all()
        self.assertEqual((self.did, told["fixed"]), ([], []))
        self.assertIn(f"tap {socket.gethostname()} under Other Devices", " ".join(self.first_bad(told)["todo"]))

    def test_phone_link_ends_only_on_the_click_for_it(self):
        own = Program(os.getpid(), 1, "python.exe")
        others = Program(8, 1, "PhoneExperienceHost.exe", session=2)  # of somebody else who uses this PC
        self.pc |= {**HELD, "programs": [*WITH_PHONE_LINK, own, others]}
        for id in "all", "copies", "text":
            self.assertEqual((self.able().fix(id)["fixed"], self.did), ([], []))
        told = self.able(end=self.cure("programs", messages=FINE)).fix("messages")
        self.assertEqual((self.did, told["fixed"], told["failed"]), ([(("programs",), WITH_PHONE_LINK[-1])], ["messages"], ""))

    def test_nothing_is_wrong(self):
        for id in "all", "service", "text":
            told = self.able().fix(id)
            self.assertEqual((self.did, told["fixed"], told["failed"], {c["state"] for c in told["checks"]}), ([], [], "", {OK}))

    def test_a_warning_is_only_repaired_if_asked_for(self):
        self.pc |= {"disk": 400e6}
        self.able().fix_all()
        self.assertEqual(self.did, [])
        self.able().fix("disk")
        self.assertEqual(self.did, [("show", "ms-settings:storagesense")])

    def test_a_warning_that_stays_is_not_called_fixed(self):
        self.patch("RETURN", 0.1)
        for value, id, did in ("api", "api", "restart_service"), ("programs", "receiver", "restart_receiver"), ("firewall", "firewall", "allow_receiver"):
            for works in False, True:
                with self.subTest(id, works=works):
                    self.pc, self.did = {**healthy(), "api": False, "programs": SLOW_RECEIVER, "firewall": ([], OPEN)}, []
                    told = self.able(**{did: self.cure(*[value] * works)}).fix(id)
                    self.assertEqual(([names for names, *_ in self.did], told["fixed"], bool(told["failed"])), ([(value,) * works], [id] * works, not works))

    def test_a_picture_that_breaks_off(self):
        """After the restart the receiver has its high priority again. Then the person chooses MirrorHand once more."""
        self.pc |= {"programs": SLOW_RECEIVER, "picture": {"state": "lost"}}
        told = self.able(restart_receiver=self.cure("programs", **WAITING)).fix_all()
        self.assertEqual((self.did, told["fixed"], self.first_bad(told)["id"]), ([(("programs",),)], ["receiver"], "mirroring"))

    def test_an_earlier_problem_is_shown_and_not_repaired_behind_the_back(self):
        self.pc |= {"radio": doctor.RADIO_OFF, "adapter": None}
        told = self.able().fix("firewall")
        self.assertEqual((self.did, told["fixed"], self.first_bad(told)["id"]), ([], [], "radio"))

    def test_an_unknown_check(self):
        for id in "", "nothing", "ALL", None:
            with self.assertRaises(PhoneError) as e:
                self.doctor().fix(id)
            self.assertEqual(e.exception.code, "NO_CHECK")

    def test_after_a_restart_the_rest_comes_back_by_itself(self):
        asked = []

        def coming():
            asked.append(1)
            return {"state": "off"} if len(asked) < 5 else healthy()["picture"]

        self.patch("RETURN", 60)
        self.pc |= {"service": "off", "picture": coming}
        told = self.able(restart_service=self.cure("service")).fix_all()
        self.assertEqual((len(self.did), told["fixed"]), (1, ["service"]))
        self.assertTrue(all(c["ok"] for c in told["checks"]))

    def test_a_repair_that_fails_says_why(self):
        self.pc |= {"service": "off"}
        for error, why in ((PermissionError(13, "Access is denied"), "Access is denied"), (PhoneError("NOT_RUNNING", "gone"), "NOT_RUNNING gone"),
                           (ValueError(), "ValueError")):
            told = self.able(restart_service=mock.Mock(side_effect=error)).fix_all()
            self.assertEqual((told["failed"], told["fixed"], self.first_bad(told)["id"]), (why, [], "service"))

    def test_a_repair_that_hangs(self):
        self.patch("REPAIR", 0.3)
        free = threading.Event()
        self.addCleanup(free.set)
        self.pc |= {"service": "off"}
        one = self.able(restart_service=lambda: self.did.append("begun") or free.wait(20))
        one.but = "repair service",
        for _ in range(2):
            self.assertIn("takes too long", one.fix_all()["failed"])
        self.assertEqual(self.did, ["begun"])  # Windows may still be asking the person, so there is no second question

    def test_the_person_stops_it(self):
        self.patch("RETURN", 60)
        for when, did, fixed in ("before", 0, []), ("while it runs", 1, []), ("while the rest comes back", 1, ["service"]):
            with self.subTest(when):
                stop, end, self.did = threading.Event(), threading.Event(), []
                self.addCleanup(end.set)

                def answers(when=when, stop=stop):
                    if self.did and when == "while the rest comes back":
                        stop.set()
                    return {"state": "off"}

                def restart(when=when, stop=stop, end=end):
                    self.did.append(when)
                    if when == "while it runs":
                        stop.set()
                        end.wait(60)
                    self.pc["service"] = healthy()["service"]

                self.pc = {**healthy(), "service": "off", "picture": answers}
                if when == "before":
                    stop.set()
                began = time.monotonic()
                one = self.able(restart_service=restart)
                one.but = "repair service",
                told = one.fix_all(stop)
                self.assertLess(time.monotonic() - began, 50)
                self.assertEqual((len(self.did), told["fixed"]), (did, fixed))

    def test_two_clicks_repair_once(self):
        self.pc |= {"service": "off"}
        one, told = self.able(restart_service=lambda: time.sleep(0.3) or self.cure("service")()), []
        clicks = [threading.Thread(target=lambda: told.append(one.fix_all())) for _ in range(3)]
        for c in clicks:
            c.start()
        for c in clicks:
            c.join(20)
        self.assertEqual((len(self.did), sorted(len(t["fixed"]) for t in told)), (1, [0, 0, 1]))
        self.assertTrue(all(c["ok"] for t in told for c in t["checks"]))


class ThisPc(Case):
    """The real readings. They only look, so all that is known here is what must hold on every PC."""

    def start(self, *words, flags=0):
        p = subprocess.Popen([PYTHON, *words], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=flags)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.stdin.close)  # that ends it
        p.stdout.readline()
        return p

    def test_values(self):
        self.assertGreater(doctor.READERS["windows"](), 10_000)
        self.assertGreater(doctor._read_disk(), 0)
        self.assertIn(doctor._read_radio(), (None, 0, 1, 2, 3))
        self.assertIn(doctor._read_adapter(), (None, (True, True), (True, False), (False, True), (False, False)))
        count, connected, classic = doctor._read_paired()
        self.assertTrue(count >= 0 and connected in (False, True) and classic in (False, True))

    def test_what_is_wanted_from_the_iphone(self):
        self.assertEqual(doctor.READERS["wanted"](), [])
        store.save("settings.json", {"notices": True, "messages": 1, "contacts": True})
        self.assertEqual(doctor.READERS["wanted"](), ["notices", "contacts"])
        store.save("settings.json", [])
        self.assertEqual(doctor.READERS["wanted"](), [])

    def test_free_space_of_a_folder_that_is_not_there_yet(self):
        os.environ["MIRRORHAND_HOME"] = str(self.home / "a" / "b")
        self.assertGreater(doctor._read_disk(), 0)
        with mock.patch.object(Path, "exists", return_value=False), self.assertRaises(FileNotFoundError):  # a drive that is gone
            doctor._read_disk()

    def test_firewall(self):
        rules, switches = doctor._read_firewall()
        self.assertTrue(rules and all(r.startswith("v2") for r in rules))
        self.assertEqual(set(switches), set(doctor.PROFILES))
        self.assertEqual((doctor._keys(r"SOFTWARE\MirrorHand\nothing"), doctor._values(r"SOFTWARE\MirrorHand\nothing")), ([], {}))

    def test_which_paired_device_is_an_iphone(self):
        for told, iphone in (({"VID": 0x4C, "COD": 0x7A020C}, True), ({"VID": 0x4C, "COD": 0x240418}, False), ({"VID": 0x75, "COD": 0x5A020C}, False),
                             ({}, False)):
            with (mock.patch.object(doctor, "_keys", return_value=["Dev_x", "other"]), mock.patch.object(doctor, "_values", return_value=told),
                  mock.patch("mirrorhand.gatt.paired", return_value=[])):
                self.assertEqual(doctor._read_paired(), (0, False, iphone))

    def test_ports(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
            self.assertEqual(doctor._read_ports()[port], os.getpid())
        self.assertNotIn(port, doctor._read_ports())

    def test_text(self):
        self.assertEqual(doctor._read_text(), "")
        for answer, told in ({"side_effect": PhoneError("NO_OCR_LANGUAGE")}, "NO_OCR_LANGUAGE"), ({"return_value": []}, "unread"):
            with mock.patch.object(ocr, "read", **answer):
                self.assertEqual(doctor._read_text(), told)

    def test_receiver(self):
        os.environ["MIRRORHAND_UXPLAY"] = str(self.home)
        self.assertIsNone(doctor._read_receiver())
        with self.assertRaises(FileNotFoundError):
            doctor._read_decoder()
        (self.home / "uxplay.exe").touch()
        with self.assertRaisesRegex(FileNotFoundError, "still makes the list"):
            doctor._read_decoder()
        store.home().mkdir(parents=True, exist_ok=True)
        (store.home() / "gstreamer.bin").touch()
        self.assertEqual((doctor._read_receiver(), doctor._read_decoder()), (self.home / "uxplay.exe", False))
        self.assertEqual(doctor.READERS["receiver_port"](), 0)
        store.save("receiver.json", {"port": 21_000})
        self.assertEqual(doctor.READERS["receiver_port"](), 21_000)

    def test_open_settings_of_windows(self):
        """With another program: these must not open on the PC of whoever runs the tests."""
        self.assertIn(doctor.READERS["settings"](), (True, False))
        with mock.patch.object(desktop, "shows", side_effect=lambda pids: pids):
            self.assertEqual(doctor._read_settings("no such program.exe"), set())
            self.assertIn(os.getpid(), doctor._read_settings("python.exe"))

    def test_the_settings_of_ai_programs(self):
        places = {"USERPROFILE": "", "APPDATA": "roaming", "LOCALAPPDATA": "local"}
        env = {**{name: str(self.home / folder) for name, folder in places.items()}, "CLAUDE_CONFIG_DIR": "", "CODEX_HOME": "", "COPILOT_HOME": ""}
        settings = self.home / ".codex" / "config.toml"
        settings.parent.mkdir()
        with mock.patch.dict(os.environ, env):
            for command, words in ("", "No AI program is connected"), (PYTHON, "Connected: Codex."), ("gone.exe", "in Codex is outdated or off"):
                entry = f"[mcp_servers.mirrorhand]\ncommand = '{command}'\nargs = ['-m', 'mirrorhand.mcp']\ntool_timeout_sec = 180\n"
                settings.write_text(entry if command else "", "utf-8")
                self.assertIn(words, doctor._check_ai(doctor._Facts({"clients": doctor.READERS["clients"]()})).detail[1])

    def test_a_program_is_seen_with_its_command_line(self):
        words = WAITS, "with space", 'a "quote"', "grün", ""
        p = self.start("-c", *words, flags=subprocess.HIGH_PRIORITY_CLASS)
        found = {q.pid: q for q in doctor._read_programs()}
        one = found[p.pid]
        self.assertEqual((one.words[1:], one.parent, one.name.lower()), (("-c", *words), os.getpid(), "python.exe"))
        self.assertEqual(one.priority, doctor.HIGH)
        self.assertTrue(os.path.samefile(one.path, PYTHON))
        self.assertLess(abs(time.time() - one.started), 60)
        self.assertEqual((one.after("-c"), one.after("-x"), one.after("")), (words[0], "", ""))
        self.assertGreater(found[os.getpid()].busy, 0)
        self.assertEqual(doctor._words(None), ())  # one that does not tell
        self.assertEqual(doctor._look(Program(2**31, 0, "gone")), Program(2**31, 0, "gone"))

    def test_windows_does_not_list_the_programs(self):
        with mock.patch.object(doctor, "_nt", SimpleNamespace(NtQuerySystemInformation=lambda *_: -1)), self.assertRaisesRegex(OSError, "0xffffffff"):
            doctor._programs()

    def test_who_uses_the_processor(self):
        idle, system = Program(0, 0, "", busy=100.0, session=0), Program(4, 0, "System", busy=50.0, session=0)
        before = [idle, system, Program(7, 1, "a.exe", busy=5), Program(8, 1, "b.exe", busy=9)]
        after = [replace(idle, busy=101.0), replace(system, busy=54.0), Program(7, 1, "a.exe", busy=6), Program(8, 1, "b.exe", busy=9.5),
                 Program(9, 1, "a.exe", busy=1.5), Program(8, 1, "new.exe", 7.0, busy=2.0)]
        load, *who = doctor._busiest(before, after)
        self.assertEqual((round(load), who), (90, ["System", False]))
        load, *who = doctor._busiest(before, [*after, Program(10, 1, "a.exe", busy=2.0)])  # it runs three times and uses more only together
        self.assertEqual((round(load), who), (92, ["a.exe", True]))
        load, *who = doctor._busiest(before, [*after, Program(os.getpid(), 1, "doctor.exe", busy=10.0)])  # that is over in a moment
        self.assertEqual((round(load), who), (45, ["System", False]))
        load, name, closable = doctor._read_processor()
        self.assertTrue(0 < load <= 100 and name and closable in (False, True))

    def test_who_has_the_memory(self):
        p = self.start("-c", f"much = bytes(100_000_000)\n{WAITS}")
        self.assertGreater(next(q.memory for q in doctor._programs() if q.pid == p.pid), 100_000_000)
        free, name, closable = doctor._read_memory()
        self.assertTrue(0 < free < 2**45 and name and closable in (False, True))
        with mock.patch.object(doctor, "_k", SimpleNamespace(GlobalMemoryStatusEx=lambda _: 0)), self.assertRaises(OSError):
            doctor._read_memory()

    def test_ends_exactly_this_program(self):
        p = self.start("-c", WAITS)
        one = next(q for q in doctor._programs() if q.pid == p.pid)
        doctor.end_program(replace(one, started=one.started - 1))  # the same number, but an earlier program
        self.assertIsNone(p.poll())
        doctor.end_program(one)
        self.assertEqual(p.wait(5), 1)
        doctor.end_program(one)  # it has ended, but its number is still taken
        doctor.end_program(replace(one, pid=0x7FFFFFFC))  # and here it is not

    def test_a_program_that_may_not_be_ended(self):
        p = self.start("-c", WAITS)
        one = next(q for q in doctor._programs() if q.pid == p.pid)

        def refuse(*_):
            ctypes.set_last_error(5)
            return 0

        for name in "OpenProcess", "TerminateProcess":
            kernel = SimpleNamespace(**{n: getattr(doctor._k, n) for n in ("OpenProcess", "TerminateProcess", "WaitForSingleObject", "CloseHandle")})
            setattr(kernel, name, refuse)
            with self.subTest(name), mock.patch.object(doctor, "_k", kernel), self.assertRaises(PermissionError):
                doctor.end_program(one)
        self.assertIsNone(p.poll())


class Radios(Case):
    """Objects of Windows made of Python, because the radio of this PC stays as it is."""

    def windows(self, *radios, access=1, answer=1):
        """What radios() returns. radios: their states"""
        self.states = list(radios)

        def switch(i, state):
            self.did.append((i, state))
            return later(answer)

        self.things = [double.Thing({6: partial(self._one_input, switch, i), 9: partial(self.states.__getitem__, i)}) for i in range(len(radios))]
        self.every = double.Thing({9: lambda: later(access)})
        patch = mock.patch.object(doctor._Objects, "radios", lambda _: (self.every.address, [t.address for t in self.things]))
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def _one_input(switch, i, state):
        return switch(i, state)

    def test_the_state(self):
        for states, state in ((), None), ((2,), 2), ((2, 1), 1), ((3,), 3), ((0,), 0):
            self.windows(*states)
            self.assertEqual(doctor._read_radio(), state)

    def test_only_what_is_off_is_switched_on(self):
        self.windows(1, 2, 3)
        doctor.switch_on_bluetooth()
        self.assertEqual(self.did, [(1, 1), (2, 1)])

    def test_windows_does_not_allow_it(self):
        self.windows(2, access=2)
        with self.assertRaisesRegex(PermissionError, "Privacy"):
            doctor.switch_on_bluetooth()
        self.assertEqual(self.did, [])
        self.windows(2, answer=3)
        with self.assertRaises(PermissionError):
            doctor.switch_on_bluetooth()

    def test_work_in_the_background(self):
        for states, seconds, error in ((0, 0, 1), 20, None), ((3,), 20, OSError), ((0,) * 999, 0.05, TimeoutError):
            work = later(7, *states)
            with doctor._Objects() as o, self.assertRaises(error) if error else contextlib.nullcontext():
                self.assertEqual(o.number(o.finished(work.address, seconds), 8), 7)
            self.assertEqual((work.info.handed, work.info.released), (1, 1))  # everything is given back, even after an error


class Service(Case):
    """Against a control port of its own, with hands whose radio answers as slowly as a test wants."""

    def setUp(self):
        super().setUp()
        self.took, self.sent, self.told = 0.004, [], {"keyboard": 1}
        self.meanwhile = lambda: None  # what happens while a report is on its way
        ready = threading.Event()

        async def send(kind, data):
            self.sent.append((kind, bytes(data)))
            self.meanwhile()
            await asyncio.sleep(self.took)

        async def serve():
            self.loop, self.stopping = asyncio.get_running_loop(), asyncio.Event()
            self.control = Control(Hands(send), "token", lambda: self.told)
            self.control.connected = True
            self.server = await self.control.serve(0)
            os.environ["MIRRORHAND_CONTROL"] = str(self.server.sockets[0].getsockname()[1])
            ready.set()
            async with self.server:
                await self.stopping.wait()

        thread = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
        thread.start()
        ready.wait(10)
        self.addCleanup(thread.join, 5)
        self.addCleanup(lambda: self.loop.call_soon_threadsafe(self.stopping.set))
        (self.home / "token").write_text("token", "ascii")
        self.patch("WATCH", 0.01)

    def test_status(self):
        status = doctor._read_service()
        self.assertEqual((status["state"], status["keyboard"]), ("ready", 1))
        self.assertEqual(self.sent, [])

    def test_nobody_is_there_or_somebody_who_says_nothing(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            os.environ["MIRRORHAND_CONTROL"] = str(s.getsockname()[1])
            self.assertEqual(doctor._read_service(), "silent")
        self.assertEqual(doctor._read_service(), "off")
        self.assertIsNone(doctor._read_delay())

    def test_another_token(self):
        (self.home / "token").write_text("other", "ascii")
        self.assertEqual(doctor._read_service(), "silent")

    def test_the_delay(self):
        self.assertTrue(3 < doctor._read_delay() < 3000)
        both = ("keys", bytes([0, 0, 1, 0, 0, 0, 0, 0])), ("keys", bytes(8))  # neither is a key
        self.assertIn(self.sent, [[*both] * times for times in range(1, 6)])  # 5 times, unless this PC is so busy that half a second is over
        self.assertEqual(self.control.state(), {**self.control.state(), "state": "ready", "who": ""})
        self.took = 0.2
        self.assertTrue(150 <= doctor._read_delay() < 3000)
        self.assertLessEqual(len(self.sent), 10 + 8)  # half a second of slow ones is enough

    def test_a_radio_that_hardly_answers(self):
        self.took = 4
        self.assertTrue(1000 <= doctor._read_delay() < 3900)  # it gives up after 1 s

    def test_nothing_is_sent_while_an_ai_is_at_work(self):
        ai = Link("Claude")
        self.addCleanup(ai.close)
        ai("activity", text="reading")
        self.assertIsNone(doctor._read_delay())
        self.control.connected = False
        self.assertIsNone(doctor._read_delay())
        self.assertEqual(self.sent, [])

    def test_an_ai_that_starts_meanwhile_is_not_stopped(self):
        def starts():
            if len(self.sent) == 2:
                self.control.ai, self.control.ai_time = "Claude", self.control.clock()

        self.meanwhile = starts
        self.assertIsNone(doctor._read_delay())
        self.assertEqual((len(self.sent), self.control.state()["state"]), (2, "ai"))

    def test_a_touch_of_the_person_just_before(self):
        person = Link(PERSON)
        self.addCleanup(person.close)
        person("finger", id=1, phase="down", x=5000, y=5000)
        self.sent.clear()
        self.assertLess(doctor._read_delay(), 1400)  # an AI would have had to wait 1500
        self.assertEqual({kind for kind, _ in self.sent}, {"keys"})  # the finger stays where it is

    def test_the_iphone_goes_meanwhile(self):
        self.meanwhile = mock.Mock(side_effect=PhoneError("NO_BLUETOOTH", "gone"))
        with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH"):
            doctor._read_delay()

    def test_the_service_ends_meanwhile(self):
        def dies():
            self.server.close()
            for client in self.control.clients:
                client.writer.transport.abort()

        self.meanwhile = dies
        with self.assertRaisesRegex(PhoneError, "NOT_RUNNING"):  # an answer that breaks off at once is not a fast one
            doctor._read_delay()

    def test_the_local_api(self):
        self.assertFalse(doctor._read_api())
        served = api.serve(mock.Mock(spec=api.Services, status=lambda: {"state": "ready"}), 0)
        self.addCleanup(served.close)
        self.assertTrue(doctor._read_api())
        entry = store.load("api.json")
        for other in {**entry, "token": "other"}, {"port": entry["port"]}, {}, [1], "x":
            with self.subTest(other):
                store.save("api.json", other)
                self.assertFalse(doctor._read_api())

    def test_something_else_at_the_port_of_the_api(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            store.save("api.json", {"port": s.getsockname()[1], "token": "t"})
            for answer in b"", b"\r\n", b"HTTP/1.1\r\n", None:
                def answers(answer=answer):
                    with s.accept()[0] as c:
                        c.recv(500)
                        c.sendall(answer) if answer is not None else time.sleep(2.5)

                t = threading.Thread(target=answers)
                t.start()
                self.assertFalse(doctor._read_api())
                t.join(10)


class Pictures(Case):
    def setUp(self):
        super().setUp()
        self.patch("WATCH", 0.3)

    def test_without_a_receiver(self):
        self.assertEqual(doctor._read_picture(), {"state": "off"})

    def test_states(self):
        publisher = frames.Publisher()
        self.addCleanup(publisher.close)
        for state, name in frames.NAMES.items():
            if state != frames.LIVE:  # that one needs a picture
                publisher.tell(state=state)
                self.assertEqual(doctor._read_picture(), {"state": name})

    def test_a_still_iphone_and_one_that_moves(self):
        publisher = frames.Publisher()
        self.addCleanup(publisher.close)
        publisher.begin()
        publisher.publish(8, 8, 32)
        time.sleep(0.2)
        still = doctor._read_picture()
        self.assertEqual((still["state"], still["fps"]), ("live", 0))
        self.assertGreater(still["age"], 0.4)
        over, rolling = threading.Event(), threading.Event()
        self.addCleanup(over.set)

        def film():
            while not over.wait(0.01):
                publisher.begin()
                publisher.publish(8, 8, 32)
                rolling.set()

        film = threading.Thread(target=film)
        film.start()
        rolling.wait(60)
        moving = doctor._read_picture()
        over.set()
        film.join()
        self.assertGreater(moving["fps"], 3)
        self.assertLess(moving["age"], 1)

    def test_it_ends_meanwhile(self):
        publisher = frames.Publisher()
        self.addCleanup(publisher.close)
        publisher.begin()
        publisher.publish(8, 8, 32)
        threading.Timer(0.1, partial(publisher.tell, state=frames.ASLEEP)).start()
        self.assertEqual(doctor._read_picture(), {"state": "asleep"})


class CommandLine(Case):
    def main(self, *words, **options):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = doctor.main(words, self.able(**options))
        return code, out.getvalue()

    def test_all_checks(self):
        code, out = self.main()
        self.assertEqual((code, out.count("  ok  ")), (0, len(doctor.CHECKS)))
        self.assertTrue(out.endswith("Everything is fine.\n"))
        self.pc["service"] = "off"
        code, out = self.main(language="de")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"  X   MirrorHand läuft +MirrorHand läuft nicht\.\n +1\. Starte MirrorHand mit «start\.cmd» in seinem Ordner\.\n"
                              r"  -   Schnittstelle +Noch")
        self.assertTrue(out.endswith("Oben steht, was zu tun ist.\n"))
        self.assertEqual(self.did, [])  # it only says what is wrong

    def test_for_programs(self):
        code, out = self.main("--json")
        self.assertEqual((code, json.loads(out)), (0, self.able().report()))

    def test_the_hardware(self):
        for changes, code, words in (({}, 0, "This PC can use MirrorHand."), ({"windows": 7601}, 1, "This PC cannot use MirrorHand as it is."),
                                     ({"radio": doctor.RADIO_OFF, "adapter": None}, 3, "Not known yet. Check again once Bluetooth is on.")):
            self.pc = {**healthy(), **changes}
            told, out = self.main("--hardware")
            self.assertEqual((told, out.splitlines()[-1]), (code, words))
        self.assertIs(json.loads(self.main("--hardware", "--json")[1])["able"], None)

    def test_repairs_only_if_asked_to(self):
        self.pc["radio"] = doctor.RADIO_OFF
        self.assertEqual((self.main()[0], self.did), (1, []))
        code, out = self.main("--fix", switch_on=self.cure("radio"))
        self.assertEqual((code, out.splitlines()[-1], self.did), (0, "Everything is fine.", [(("radio",),)]))
        self.pc["radio"] = doctor.RADIO_OFF
        code, out = self.main("--fix", switch_on=mock.Mock(side_effect=PermissionError("Windows does not let programs switch radios")))
        self.assertEqual((code, out.splitlines()[-1]), (1, "Windows does not let programs switch radios"))

    def test_a_wrong_option(self):
        for words in ["--repair"], ["--fix", "--hardware"]:
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                doctor.main(words)
            self.assertEqual(e.exception.code, 2)

    def test_as_a_program(self):
        """All real readings of this PC together. Nothing listens at the control port, so it stays with looking."""
        words = [sys.executable, "-m", "mirrorhand.doctor", "--json", "--language", "de"]
        run = subprocess.run(words, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual((run.returncode, run.stderr), (1, b""))
        checks = {c["id"]: c for c in json.loads(run.stdout.decode("utf-8"))["checks"]}
        self.assertEqual(checks["visible"]["title"], "Sichtbar für das iPhone")
        self.assertIsNone(checks["text"]["ok"])

    def test_it_ends_although_something_hangs(self):
        code = ("import _thread, runpy, sys, threading, time; import mirrorhand.doctor; from tests.doctor_double import hold_loader; "
                "_thread.start_new_thread(hold_loader, (threading.Event(), 300)); time.sleep(0.5); "
                "sys.argv = ['doctor', '--language', 'en']; runpy.run_module('mirrorhand.doctor', run_name='__main__')")
        run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout.decode("utf-8").count("Windows does not answer"), len(doctor.CHECKS))


class Guide(unittest.TestCase):
    def test_every_check_is_explained(self):
        text = (ROOT / "docs" / "DOCTOR.md").read_text("utf-8")
        for id in doctor.CHECKS:
            self.assertIn(f"| `{id}` |", text)

    def test_the_first_start_names_only_what_there_is(self):
        """docs/API.md: a window relies on these names. A check that is called otherwise from now on would never be shown."""
        text = (ROOT / "docs" / "API.md").read_text("utf-8")
        start = text[text.index("## First start"):text.index("## Long work")]
        shown = {name for row in re.findall(r"^\| [123] \| (.+) \|$", start, re.M) for name in re.findall(r"`(\w+)`", row)}
        self.assertGreater(len(shown), 10)
        self.assertLessEqual(shown, set(doctor.CHECKS))
        for cause in trial.CAUSES.values():
            self.assertIn(f"`{cause}`", text)


if __name__ == "__main__":
    unittest.main()
