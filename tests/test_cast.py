# SPDX-License-Identifier: FSL-1.1-MIT
"""The sender. Once with the real Edge, which sends a picture that the test has drawn, never the screen of this PC. What goes wrong
is played by a small program that speaks the same language over the same two pipes."""

import _winapi
import contextlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import share_edge
from share_edge import EDGE, Edge, Tab

from mirrorhand import cast
from mirrorhand.cast import Cast, flag, with_address
from mirrorhand.desktop import Source
from mirrorhand.model import PhoneError

HERE = "127.0.0.1"
SCREEN, LETTER = Source("screen", 0, "Entire screen", 800, 600), Source("window", 77, "Letter", 800, 600)
LOOPBACK = "--allow-loopback-in-peer-connection"  # so that the tests need no network
TITLE = "Picture of the tests"
# Four colours, so that a turned or mirrored picture would be noticed, and something that moves
PICTURE = f"""<!doctype html><title>{TITLE}</title><style>* {{ margin: 0 }} canvas {{ width: 100vw; height: 100vh; display: block }}</style>
<canvas width="800" height="600"></canvas>
<script>
const paint = document.querySelector("canvas").getContext("2d");
(function draw(ms) {{
  ["#e00000", "#00b000", "#0000e0", "#e0e000"].forEach((color, i) => {{ paint.fillStyle = color; paint.fillRect(i % 2 * 400, (i >> 1) * 300, 400, 300); }});
  paint.fillStyle = "#fff";
  paint.fillRect(ms / 4 % 760, 290, 40, 20);
  requestAnimationFrame(draw);
}})(0);
</script>"""
# Which of the four colours is in which corner of the picture that has arrived
CORNERS = """(() => {
  const paint = document.createElement("canvas").getContext("2d");
  paint.canvas.width = paint.canvas.height = 40;
  paint.drawImage(document.querySelector("video"), 0, 0, 40, 40);
  return [[5, 5], [35, 5], [5, 35], [35, 35]].map(([x, y]) => {
    const [r, g, b] = paint.getImageData(x, y, 1, 1).data;
    return r > 150 ? (g > 150 ? "yellow" : "red") : g > 120 ? "green" : b > 150 ? "blue" : "other";
  }).join();
})()"""
# Stands in for Edge: answers as the test wants it, by the name of the method or by the start of the script
PROGRAM = """
import json, msvcrt, os, sys, time
theirs, mine = next(a for a in sys.argv if a.startswith("--remote-debugging-io-pipes=")).split("=")[1].split(",")
inn, out = msvcrt.open_osfhandle(int(theirs), os.O_RDONLY), msvcrt.open_osfhandle(int(mine), 0)
answers, rest = json.loads(sys.argv[1]), b""
usual = {"SystemInfo.getProcessInfo": {"processInfo": [{"id": os.getpid()}]}, "Target.createTarget": {"targetId": "t"},
         "Target.attachToTarget": {"sessionId": "s"}, "Runtime.evaluate": {"result": {"value": "screen:0:0"}}}
while block := os.read(inn, 65536):
    *whole, rest = (rest + block).split(b"\\0")
    for message in map(json.loads, whole):
        method = message["method"]
        script = message["params"].get("expression", "").split("(")[0]
        reply = answers.get(script, answers.get(method, {"result": usual.get(method, {})}))
        if reply == "ends":
            sys.exit()
        if reply != "silence":
            os.write(out, json.dumps({"id": message["id"], **reply}).encode() + b"\\0")
        if method == "Browser.close" and reply != "silence":
            sys.exit()
"""


def end(edge):
    """The browser in place of the iPhone. On a busy PC it once did not answer for 60 s. Windows ends it with the tests in any case."""
    with contextlib.suppress(queue.Empty):
        edge.close()


def drawn(source):
    """Instead of a screen or a window, Edge records the page with the picture."""
    return f"--auto-select-tab-capture-source-by-title={TITLE}"


def with_picture(folder):
    """The options of Edge, for a sender that has the picture in a page of its own."""
    page = Path(folder) / "picture.html"
    page.write_text(PICTURE, "utf-8")
    return mock.patch.object(cast, "FLAGS", (*cast.FLAGS[:-1], LOOPBACK, page.as_uri()))  # Edge takes one page only


class Descriptions(unittest.TestCase):
    def test_only_the_way_through_the_own_wifi(self):
        head, tail = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n", "a=end-of-candidates\r\n"

        def line(protocol, place, kind, more=""):
            return f"a=candidate:1 1 {protocol} 2130706431 {place} 50000 typ {kind}{more} generation 0\r\n"

        keep = line("udp", "192.0.2.7", "host"), line("UDP", "0c1d.local", "host")
        drop = (line("udp", "198.51.100.9", "host"), line("tcp", "192.0.2.7", "host", " tcptype active"), line("udp", "fe80::1", "host"),
                line("udp", "192.0.2.7", "srflx", " raddr 0.0.0.0 rport 0"), line("udp", "192.0.2.7", "relay"))
        self.assertEqual(with_address(head + "".join([keep[0], *drop, keep[1]]) + tail, "192.0.2.7"),
                         head + keep[0] + keep[1].replace("0c1d.local", "192.0.2.7") + tail)

    def test_how_edge_learns_what_to_record(self):
        for title, part in ("Letter", "Letter"), ("Übersicht – Word", "bersicht"), ("Без имени – Notepad", "Notepad"), ("a – b", "a"):
            self.assertEqual(flag(Source("window", 77, title, 1, 1)), f"--auto-select-window-capture-source-by-title={part}")
        with self.assertRaisesRegex(PhoneError, "CAST_FAILED"):
            Cast(Source("window", 77, "無題 – ", 1, 1), print, print)
        self.assertEqual(flag(SCREEN), "--auto-select-desktop-capture-source=Entire screen")
        self.assertEqual(flag(Source("extra", 3, "Screen 2", 1, 1)), "--auto-select-desktop-capture-source=Screen 2")


@unittest.skipUnless(EDGE, "needs Microsoft Edge")
class Real(unittest.TestCase):
    def test_the_picture_and_the_messages_arrive(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with mock.patch.object(share_edge, "FLAGS", (*share_edge.FLAGS, LOOPBACK)):
                edge = Edge()
            self.addCleanup(end, edge)
            heard, gone = [], []
            with with_picture(folder):
                sender = Cast(SCREEN, heard.append, gone.append, choice=drawn)
            self.addCleanup(lambda: sender._over or sender.stop())
            tab = Tab(edge)
            tab.js("document.body.innerHTML = '<video muted autoplay playsinline></video>'; window.got = []")
            for attempt in "first", "second":  # the page has lost the connection and comes again
                offer = tab.js("""(async () => {
                  window.peer = new RTCPeerConnection();
                  window.channel = peer.createDataChannel("hands");
                  channel.onmessage = event => got.push(event.data);
                  peer.addTransceiver("video", { direction: "recvonly" });
                  peer.ontrack = event => { document.querySelector("video").srcObject = new MediaStream([event.track]); };
                  await peer.setLocalDescription();
                  while (peer.iceGatheringState !== "complete") await new Promise(done => setTimeout(done, 20));
                  return peer.localDescription.sdp;
                })()""")
                answer = sender.answer(offer, HERE, HERE)
                tab.js(f"peer.setRemoteDescription({{ type: 'answer', sdp: {json.dumps(answer)} }}).then(() => 1)")
                tab.until("channel.readyState === 'open'")
                # On a busy PC the first picture can still be without its colours, although it already has its size
                tab.until(f"document.querySelector('video').videoWidth && {CORNERS} === 'red,green,blue,yellow'")
                sender.say(["control", True])
                tab.until("got.length")
                self.assertEqual(json.loads(tab.js("got.pop()")), ["control", True])
                tab.js(f"channel.send('{attempt} ü')")
                self.wait(lambda name=attempt: heard[-1:] == [f"{name} ü"])
            sender.stop()
            self.assertNotEqual(_winapi.GetExitCodeProcess(int(sender._process._handle)), _winapi.STILL_ACTIVE)
            self.assertEqual(gone, [])
            tab.close()

    def wait(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)


class Trouble(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.program = Path(folder.name) / "program.py"
        self.program.write_text(PROGRAM, "utf-8")
        self.gone, self.over = [], threading.Event()

    def start(self, source=SCREEN, **answers):
        with mock.patch.object(cast, "PLACES", [Path(sys.executable)]), mock.patch.object(cast, "FLAGS", (str(self.program), json.dumps(answers))):
            sender = Cast(source, lambda text: None, lambda problem: (self.gone.append(problem), self.over.set()))
        self.addCleanup(sender._process.kill)
        return sender

    def fails(self, words, sender):
        with self.assertRaisesRegex(PhoneError, words):
            sender.answer("v=0\r\n", HERE, HERE)

    def test_no_edge(self):
        with mock.patch.object(cast, "PLACES", [Path("C:/nowhere/msedge.exe")]), self.assertRaisesRegex(PhoneError, "CAST_FAILED .* not installed"):
            Cast(SCREEN, print, print)

    def test_edge_does_not_start(self):
        with mock.patch.object(cast, "PLACES", [self.program]), self.assertRaisesRegex(PhoneError, "CAST_FAILED"):
            Cast(SCREEN, print, print)

    def test_all_is_well(self):
        old = Path(tempfile.mkdtemp(prefix=cast.PROFILE))
        os.utime(old, (0, 0))
        sender = self.start()
        self.assertFalse(old.exists())
        self.assertEqual(sender.answer("v=0\r\n", HERE, HERE), "screen:0:0")
        [program] = sender._call("SystemInfo.getProcessInfo")["processInfo"]
        handle = cast._k.OpenProcess(0x400, False, program["id"])  # PROCESS_QUERY_INFORMATION
        self.addCleanup(cast._k.CloseHandle, handle)
        self.assertEqual(cast._k.GetPriorityClass(handle), subprocess.ABOVE_NORMAL_PRIORITY_CLASS)
        sender.stop()
        self.assertEqual((self.gone, sender._process.returncode, os.path.exists(sender._profile)), ([], 0, False))

    def test_edge_does_not_say_which_programs_it_has(self):
        sender = self.start(**{"SystemInfo.getProcessInfo": {"error": {"message": "no such method"}}})
        self.assertEqual(sender.answer("v=0\r\n", HERE, HERE), "screen:0:0")
        sender.stop()

    def test_the_last_sender_is_still_cleaning_up(self):
        with mock.patch.object(Path, "glob", lambda *_: [self.program.parent / "deleted a moment ago"]):
            sender = self.start()
        self.assertEqual(sender.answer("v=0\r\n", HERE, HERE), "screen:0:0")
        sender.stop()

    def test_another_window_has_that_title(self):
        sender = self.start(LETTER, begin={"result": {"result": {"value": "window:78:0"}}})
        self.fails("SOURCE_GONE", sender)
        right = self.start(LETTER, begin={"result": {"result": {"value": "window:77:0"}}})
        right.answer("v=0\r\n", HERE, HERE)
        for one in sender, right:
            one.stop()

    def test_edge_may_not_record(self):
        problem = {"description": "NotReadableError: Could not start video source\n    at begin"}
        sender = self.start(begin={"result": {"exceptionDetails": {"exception": problem}}})
        self.fails("CAST_FAILED NotReadableError: Could not start video source$", sender)
        self.fails("CAST_FAILED", sender)  # and it stays that way
        sender.stop()

    def test_edge_refuses_a_command(self):
        sender = self.start(**{"Runtime.addBinding": {"error": {"message": "no such method"}}})
        self.fails("CAST_FAILED no such method", sender)
        sender.stop()

    def test_edge_does_not_answer(self):
        with mock.patch.object(cast, "PATIENCE", 0.3), mock.patch.object(cast, "GOODBYE", 0.3), self.assertLogs("cast", "WARNING"):
            sender = self.start(begin="silence", **{"Browser.close": "silence"})
            self.fails("CAST_FAILED no answer to", sender)
            sender.stop()
        sender._process.wait(5)  # by force
        self.assertEqual(self.gone, [])

    def test_edge_ends_in_the_middle(self):
        sender = self.start(answer="ends")
        self.fails("CAST_FAILED Edge has ended", sender)
        self.assertTrue(self.over.wait(5))
        self.assertEqual(self.gone, ["CAST_FAILED"])
        began = time.monotonic()
        sender.say(["over"])  # nobody hears it, and nothing breaks
        sender.stop()
        self.assertLess(time.monotonic() - began, 10)  # no waiting for answers of a program that is gone

    def test_the_source_ends(self):
        sender = self.start()
        sender._take({"method": "Runtime.bindingCalled", "params": {"payload": '["gone", ""]'}})
        sender._take({"method": "Runtime.consoleAPICalled", "params": {}})
        sender._take({"id": 4711})  # too late: nobody waits for it any more
        self.assertEqual(self.gone, ["SOURCE_GONE"])
        sender.stop()


if __name__ == "__main__":
    unittest.main()
