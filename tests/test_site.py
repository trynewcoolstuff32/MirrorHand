# SPDX-License-Identifier: FSL-1.1-MIT
"""The website test without a browser: reports and comparisons, what runs on this PC, the door against real servers and real strangers.

Everything stays on the loopback network: 127.0.0.1 plays the iPhone, 127.0.0.2 somebody else in the same Wi-Fi.
"""

import asyncio
import contextlib
import functools
import http.client
import http.server
import json
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from PIL import Image
from site_double import HTML, Line, OddServer, answer, chunks, echo, packed, says, until

from mirrorhand import site
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.site import Door, Finding, Findings, Shot, check, compare

ME, OTHER = "127.0.0.1", "127.0.0.2"
TAG = re.compile(r'<script src="/[0-9a-f]{32}/site.js" nonce="[0-9a-f]{32}"></script>')
PARTS = HTML | {"Transfer-Encoding": "chunked"}


def finding(kind="cut", selector="p.a", detail="«Text» is cut off", area="content", **more):
    return Finding(kind, area, selector, detail, **more)


def here(door):
    return door.address.split("/")[2]


def raw(door, data, source=ME):
    """Sends bytes and returns everything that comes back until the door closes the connection."""
    got = b""
    with socket.create_connection((ME, int(here(door).split(":")[1])), 60, (source, 0)) as s, contextlib.suppress(ConnectionError):
        s.sendall(data)
        while piece := s.recv(65536):
            got += piece
    return got


class Iphone:
    """Does what Safari does with the address of the door: shows the secret, gets the cookie, then loads what it wants."""

    def __init__(self, door, source=ME):
        self.door, self.source, self.cookie = door, source, ""
        first = self.get("/" + door.address.rsplit("/", 1)[1])
        self.start, self.cookie = first.getheader("Location"), first.getheader("Set-Cookie").split(";")[0]

    def fields(self, accept="text/html,*/*", **more):
        return {"Accept": accept, "Accept-Encoding": "gzip, deflate, br", "Cookie": self.cookie} | {k.replace("_", "-"): v for k, v in more.items()}

    def get(self, path, method="GET", body=None, **more):
        with contextlib.closing(http.client.HTTPConnection(*here(self.door).split(":"), timeout=60, source_address=(self.source, 0))) as c:
            c.request(method, path, body, self.fields(**more))
            got = c.getresponse()
            got.body = got.read()
            return got

    def script(self):
        """The address of the test script, as it stands in the first page."""
        return re.search(r"/[0-9a-f]{32}(?=/site.js)", self.get(self.start).body.decode())[0]


class FakePage(threading.Thread):
    """The script of a page that answers as the test wants: {question: value or function}. None means no answer."""

    def __init__(self, door, answers, iphone=None):
        super().__init__(daemon=True)
        iphone = iphone or Iphone(door)
        self.answers = answers
        self.line = Line(int(here(door).split(":")[1]), iphone.script() + "/socket", f"Cookie: {iphone.cookie}\r\nOrigin: http://{here(door)}\r\n")
        self.line.send(json.dumps({"hello": f"http://{here(door)}/"}))
        self.start()

    def leave(self):
        self.line.socket.shutdown(socket.SHUT_RDWR)

    def run(self):
        with contextlib.closing(self.line), contextlib.suppress(OSError, ValueError, TypeError):  # until the door closes the line
            while True:
                message = json.loads(self.line.receive())
                reply = self.answers.get(message["ask"], VIEW)
                reply = reply(message) if callable(reply) else reply
                if isinstance(reply, bytes):
                    self.line.socket.sendall(reply)
                elif reply is not None:
                    self.line.send(reply if isinstance(reply, str) else json.dumps({"id": message["id"], "ok": reply}), pieces=2)


class FakePhone:
    """Opens the address it gets like an iPhone. What the page there answers comes from the test."""

    def __init__(self, answers):
        self.answers = answers

    def do(self, step):
        if step.name == "open":
            FakePage(SimpleNamespace(address=step.text), self.answers)

    def picture(self):
        return Image.new("RGB", (428, 926), "white")


VIEW = {"url": "http://localhost/", "title": "", "left": 0, "top": 0, "width": 428, "height": 745, "scroll": 0, "most": 0}


@contextlib.contextmanager
def website(routes, path="/", **more):
    server = OddServer(routes)
    try:
        with Door(server.url + path, ME, **more) as door:
            yield door, server
    finally:
        server.close()


class Reports(unittest.TestCase):
    AREAS = {("/", "light"): {"header": ((0, 0, 428, 60), True), "form": ((0, 300, 428, 200), False)}}

    def test_a_report_says_where_what_and_how_to_correct_it(self):
        items = (finding(count=3), finding("zoom", "#q", "«Search» has text of 13 px", "form", page="/shop"),
                 finding("contrast", "p", "«Hi» has a contrast of 1.2", scheme="dark"), finding("error", "", "«x is not defined»", "scripts"))
        found = Findings("http://localhost:5173/", items, areas=self.AREAS, notes=("Links tried: 2",), size=(428, 745), seconds=61.4, dark="yes")
        self.assertEqual(found.text().splitlines(), [
            "http://localhost:5173/ on the iPhone: 428 × 745 px visible, tested in 61 s",
            "header ok; content: cut off; form: zooms in; scripts: script errors; dark mode: hard to read",
            "1. content cut off: p.a: «Text» is cut off (and 2 more like it). Let the text wrap, and use min-height instead of height.",
            "2. /shop, form zooms in: #q: «Search» has text of 13 px. Safari enlarges the page when a field with less than 16 px is tapped.",
            "3. dark mode, content hard to read: p: «Hi» has a contrast of 1.2. At least 4.5 (WCAG), 3 for large text.",
            "4. scripts script errors: «x is not defined».",
            "Links tried: 2",
            site.WARNING])

    def test_a_website_without_errors(self):
        for dark, words in (("yes", "dark mode ok"), ("no", "dark mode: not offered, the page stays the same"), ("", "scripts ok")):
            with self.subTest(dark):
                lines = Findings("http://localhost/", dark=dark, areas=self.AREAS).text().splitlines()
                self.assertTrue(lines[1].startswith("header ok; content ok; form ok; scripts ok") and lines[1].endswith(words), lines[1])
                self.assertEqual(lines[2], "Nothing found.")

    def test_a_long_report_names_the_worst_first_and_counts_the_rest(self):
        lines = Findings("x", tuple(finding(selector=f"#a{i}") for i in range(50))).text(most=3).splitlines()
        self.assertEqual((lines[4][:2], lines[5]), ("3.", "47 more. Correct these first, then test again."))

    def test_the_same_error_after_a_correction(self):
        error = functools.partial(finding, "error", "", area="scripts")
        for a, b, same in (
            (finding(), finding(detail="«Text» is cut off, 9 px"), True),  # it only moved
            (finding(), finding(selector="p.b"), True),  # the element has a new class, but the same text
            (finding(), finding(selector="p.b", detail="«Else» is cut off"), False),
            (finding("wide", "div", "reaches 9 px"), finding("wide", "table", "reaches 9 px"), False),  # no text to know it by
            (finding(), finding(page="/shop"), False),
            (finding(), finding(scheme="dark"), False),
            (finding(), finding("wide"), False),
            (error("«x is null (http://localhost/a.js:12)»"), error("«x is null (http://localhost/a.js:15)»"), True),
            (error("«x is null»"), error("«y is null»"), False),
        ):
            with self.subTest(a=a, b=b):
                self.assertEqual((a.same(b), b.same(a)), (same, same))


def shots(color, *tops, scheme="light"):
    return tuple(Shot("/", scheme, top, Image.new("RGB", (WIDTH, 1000), color), (0, 50, 1, 950)) for top in tops)


class Pictures(unittest.TestCase):
    RED = (255, 59, 48)

    def test_a_box_of_the_page_in_the_picture(self):
        shot = Shot("/", "light", 100, None, (10, 50, 2, 950))  # 2 units per px, the page starts at 10, 50 and ends at 950
        for box, fixed, want in (
            ((20, 100, 30, 40), False, (50, 50, 110, 130)),
            ((20, 100, 30, 40), True, (50, 250, 110, 330)),
            ((-30, 200, 900, 10), False, (0, 250, WIDTH, 270)),  # as far as it can be seen
            ((20, 90, 30, 40), False, None),  # begins above the screen
            ((20, 540, 30, 40), False, None),  # ends below it
            ((400, 200, 50, 20), False, None),  # beside it
            ((20, 200, 0, 0), False, None),
        ):
            with self.subTest(box=box, fixed=fixed):
                self.assertEqual(shot.frame(box, fixed), want)
        self.assertIsNone(Shot("/", "light", 0, None, None).frame((0, 0, 50, 50)))  # nobody knows where the page is

    def test_every_error_is_marked_once(self):
        items = finding(box=(100, 200, 60, 40)), finding(box=(100, 1200, 60, 40)), finding(box=(200, 5, 60, 40), fixed=True), finding(scheme="dark")
        sheet = Findings("x", items, shots=shots("white", 0, 900, 1800) + shots("black", 0, scheme="dark")).picture()
        self.assertEqual(sheet.size, (WIDTH + 24, 34 + 2 * 1012))  # the third screen and the dark one have nothing to show
        for x, y in ((112, 34 + 250 + 20), (112, 34 + 1012 + 50 + 300 + 20), (212, 34 + 55 + 20)):
            self.assertEqual(sheet.getpixel((x, y)), self.RED)
        self.assertNotEqual(sheet.getpixel((212, 34 + 1012 + 55 + 20)), self.RED)

    def test_nothing_to_show(self):
        self.assertIsNone(Findings("x", shots=shots("white", 0)).picture())
        self.assertIsNone(Findings("x", (finding("error", ""),), shots=shots("white", 0)).picture())

    def test_a_picture_shows_at_most_four_screens(self):
        items = tuple(finding(selector=f"#a{i}", box=(10, i * 900 + 10, 50, 50)) for i in range(6))
        self.assertEqual(Findings("x", items, shots=shots("white", *range(0, 5400, 900))).picture().height, 34 + 4 * 1012)


class Comparisons(unittest.TestCase):
    AREAS = {("/", "light"): {"header": ((0, 0, 428, 60), False), "footer": ((0, 500, 428, 100), False)}}

    def test_fixed_new_and_still_there(self):
        old, stays, new = finding(selector="#a", detail="«A»"), finding(selector="#b", detail="«B»"), finding("covered", "footer", "hides «C»", "footer")
        before = Findings("x", (old, stays), areas=self.AREAS, shots=shots("white", 0))
        painted = shots("white", 0)
        painted[0].picture.paste("black", (0, 560, 428, 640))
        after = Findings("x", (stays, new), areas=self.AREAS, notes=("Links tried: 0",), shots=painted)
        result = compare(before, after)
        self.assertEqual((result.fixed, result.new, result.left, result.untested), ((old,), (new,), (stays,), ()))
        lines = result.text.splitlines()
        self.assertEqual(lines[0], "header ok; content: cut off; footer: overlaps (was: ok); scripts ok")
        self.assertEqual([line for line in lines if line[0] != "-"][1:], [
            "Fixed: 1", "New: 1", "Still there: 1", "Looks different: footer", "Looks the same: header", "Links tried: 0", site.WARNING])
        self.assertEqual(result.picture.size, (2 * WIDTH + 36, 34 + 1012))

    def test_an_error_counts_as_fixed_only_if_the_test_has_come_there_again(self):
        there = {**self.AREAS, ("/shop", "light"): {}}
        before = Findings("x", (finding(part="layout"), finding("touch", "#b", part="forms"), finding(selector="#c", detail="«C»", page="/shop")), areas=there)
        after = Findings("x", tested=("layout",), areas=self.AREAS)
        result = compare(before, after)
        self.assertEqual([f.kind for f in result.fixed], ["cut"])
        self.assertEqual([(f.kind, f.page) for f in result.untested], [("touch", "/"), ("cut", "/shop")])
        self.assertIn("Not tested again: 2", result.text)

    def test_nothing_has_changed(self):
        before = Findings("x", areas=self.AREAS, shots=shots("white", 0))
        noisy = shots((250, 250, 250), 0)  # the picture comes as video, no two are the same
        result = compare(before, Findings("x", areas=self.AREAS, shots=noisy))
        self.assertIsNone(result.picture)
        self.assertIn("Looks the same: footer, header", result.text)

    def test_a_screen_that_only_one_test_has(self):
        before = Findings("x", (finding(box=(10, 1500, 50, 50)),), areas=self.AREAS, shots=shots("white", 0, 900))
        picture = compare(before, Findings("x", areas=self.AREAS, shots=shots("white", 0))).picture
        self.assertEqual((picture.height, picture.getpixel((WIDTH + 200, 500))), (34 + 1012, (242, 242, 247)))  # the page has become shorter

    def test_the_last_screens_are_compared_although_they_are_not_scrolled_equally_far(self):
        before = Findings("x", (finding(box=(10, 1200, 50, 50)),), areas=self.AREAS, shots=shots("white", 0, 400))
        picture = compare(before, Findings("x", areas=self.AREAS, shots=shots("white", 0, 300))).picture
        self.assertEqual((picture.height, picture.getpixel((WIDTH + 200, 500))), (34 + 1012, (255, 255, 255)))

    def test_a_part_that_has_grown_looks_different(self):
        grown = {("/", "light"): {"header": ((0, 0, 428, 90), False)}, ("/", "dark"): {}}
        before = Findings("x", areas=self.AREAS | {("/", "dark"): self.AREAS["/", "light"]}, shots=shots("white", 0))
        self.assertIn("Looks different: header\n", compare(before, Findings("x", areas=grown, shots=shots("white", 0))).text + "\n")


class Addresses(unittest.TestCase):
    ANY = ".".join("0000")

    def test_addresses_of_this_pc(self):
        for url, want in (
            ("http://localhost:5173/shop?a=1#top", ("http", "localhost", 5173, "/shop?a=1#top")),
            ("localhost:3000", ("http", "localhost", 3000, "/")),
            (" HTTPS://LocalHost ", ("https", "localhost", 443, "/")),
            ("http://127.0.0.1?x", ("http", "127.0.0.1", 80, "/?x")),
            ("http://[::1]:8000/ä b"[:20], ("http", "[::1]", 8000, "/%C3%A4")),
            (f"http://{self.ANY}:8000/", ("http", "localhost", 8000, "/")),  # what some servers print; nobody can open it
        ):
            with self.subTest(url):
                self.assertEqual(site._address(url), want)

    def test_everything_else_is_refused(self):
        for url in ("http://192.0.2.1:3000", "http://[2001:db8::1]/", "http://localhost:8765/", "localhost:8766", "ftp://localhost/", "javascript:alert(1)", "",
                    "http://user@localhost/", "http://localhost:99999/", "http://localhost:3000 /x", "file:///C:/x.html", "http://localhost:3000\\@192.0.2.1/"):
            with self.subTest(url):
                with self.assertRaises(PhoneError) as e:
                    site._address(url)
                self.assertEqual(e.exception.code, "NOT_LOCAL")

    def test_a_name_that_leads_elsewhere_is_refused(self):
        for answers in ([ME, "192.0.2.1"], ["192.0.2.1"], socket.gaierror()):
            found = answers if isinstance(answers, Exception) else [[(2, 1, 6, "", (a, 80)) for a in answers]]
            with self.subTest(answers), patch.object(site.socket, "getaddrinfo", side_effect=found), self.assertRaises(PhoneError):
                site._address("http://my.test/")

    def test_a_name_that_leads_elsewhere_the_second_time_is_refused(self):
        server = OddServer({})
        self.addCleanup(server.close)
        with patch.object(site, "_is_own", side_effect=[True, False]), self.assertRaises(PhoneError) as e, Door(f"http://127.0.0.1:{server.port}", ME):
            pass
        self.assertEqual(e.exception.code, "NOT_LOCAL")

    def test_the_address_that_the_iphone_can_reach(self):
        me, adapter = os.getpid(), 1  # 1 is always the loopback adapter
        program = Path(sys.executable).name.lower() if site._program(me) == Path(sys.executable).name.lower() else site._program(me)
        mirror = [(site.CONNECTED, "127.0.0.1", 0, 7000, me), (site.LISTENING, "198.51.100.1", 0, 7000, me), (site.CONNECTED, "198.51.100.2", 0, 7000, 4)]
        for extra, want in (([(site.CONNECTED, "198.51.100.7", 0, 7000, me)], "198.51.100.7"), ([(site.CONNECTED, "2001:db8::1", adapter, 7000, me)], ME)):
            with self.subTest(want), patch.object(site, "_connections", return_value=mirror + extra):
                self.assertEqual(site.lan_address(program), want)
        with patch.object(site, "_connections", return_value=[*mirror, (site.CONNECTED, "2001:db8::1", 999999, 7000, me)]):
            with patch.object(site.socket.socket, "getsockname", return_value=("198.51.100.9", 1)), patch.object(site.socket.socket, "connect"):
                self.assertEqual(site.lan_address(program), "198.51.100.9")  # no iPhone mirrors yet
            with patch.object(site.socket.socket, "connect", side_effect=OSError), self.assertRaises(PhoneError) as e:
                site.lan_address(program)
        self.assertEqual(e.exception.code, "SITE_NOT_REACHED")

    def test_windows_tells_who_listens_and_who_is_connected(self):
        server = OddServer({})
        self.addCleanup(server.close)
        with socket.create_connection((ME, server.port)):
            found = [c for c in site._connections() if c[3] == server.port]
        self.assertEqual({(c[0], c[1], c[4]) for c in found if c[4]}, {(site.LISTENING, ME, os.getpid()), (site.CONNECTED, ME, os.getpid())})
        self.assertEqual(site._program(4), "")  # Windows itself does not say

    def test_the_servers_that_run_here(self):
        async def silent(request, reader, writer):
            await asyncio.sleep(30)

        async def endless(request, reader, writer):
            writer.write(answer("200 OK", HTML) + b"<title>Endless</title>")
            while True:
                writer.write(b"x" * 9999)
                await writer.drain()

        pages = {
            "«Shop & more»": {"/": ("text/html", "<html><title>\n Shop & more </title>")}, "«»": {"/": ("text/html", "<p>no title")},
            "«Endless»": {"/": endless}, "moved": {"/": says(answer("302 Found", {"Location": "/en"}))}, "json": {"/": ("application/json", "{}")},
            "broken": {"/": says(b"SSH-2.0-x\r\n")}, "missing": {}, "silent": {"/": silent},
        }
        def hang_up():
            with contextlib.suppress(OSError):
                while True:
                    rude.accept()[0].close()

        running = {name: OddServer(routes) for name, routes in pages.items()}
        rude = socket.create_server((ME, 0))
        self.addCleanup(rude.close)
        threading.Thread(target=hang_up, daemon=True).start()
        table = [(site.LISTENING, ME, 0, s, os.getpid()) for s in [s.port for n, s in running.items() if n != "silent"] + [rude.getsockname()[1]]]
        table += [(site.LISTENING, "192.0.2.9", 0, 80, 4), (site.LISTENING, ME, 0, 8765, os.getpid()), (site.LISTENING, ME, 0, 4999, 4),
                  (site.CONNECTED, ME, 0, 5000, 4)]
        try:
            with patch.object(site, "_connections", return_value=table), patch.object(site, "PROGRAMS", {site._program(os.getpid())}):
                with patch.object(site, "TITLE", 15):
                    found = site.servers()
                table[:] = [(site.LISTENING, ME, 0, running["silent"].port, os.getpid())]
                with patch.object(site, "TITLE", 0.3):
                    self.assertEqual(site.servers(), [])
        finally:
            for s in running.values():
                s.close()
        self.assertEqual({str(s).split(" (")[0] for s in found},
                         {f"{running[n].url} {n if n[0] == '«' else '«»'}" for n in ("«Shop & more»", "«»", "«Endless»", "moved")})


class Passing(unittest.TestCase):
    """What the development server says arrives on the iPhone as it is, and the other way round."""

    def test_answers_of_every_kind(self):
        big, code = secrets.token_bytes(5_000_000), packed("let a = 1;" * 999)
        plain = {"Content-Type": "text/plain"}
        parts = plain | {"Transfer-Encoding": "chunked"}
        table = {
            "with a length": (("text/css", "a{}"), 200, b"a{}"),
            "large": (("image/png", big), 200, big),
            "in pieces": (says(answer("200 OK", parts), b"3;x=y\r\nabc\r\n", chunks(b"d" * 70_000)), 200, b"abc" + b"d" * 70_000),
            "with a trailer": (says(answer("200 OK", parts), b"1\r\na\r\n0\r\nX-Sum: 1\r\n\r\n"), 200, b"a"),
            "until the end": (says(b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\n", b"old", b"school"), 200, b"oldschool"),
            "packed": (("text/javascript", code, {"Content-Encoding": "gzip"}), 200, code),
            "nothing": (says(answer("204 No Content", {})), 204, b""),
            "empty": (says(answer("200 OK", plain | {"Content-Length": "0"}, b"not part of it")), 200, b""),
            "not modified": (says(answer("304 Not Modified", {"ETag": "x", "Content-Length": "9"})), 304, b""),
            "a part": (says(answer("206 Partial Content", plain | {"Content-Range": "bytes 0-1/9", "Content-Length": "2"}, b"ab")), 206, b"ab"),
            "an error": (says(answer("500 Oh No", plain, b"why")), 500, b"why"),
            "with an announcement": (says(answer("103 Early Hints", {"Link": "</a.css>"}), answer("200 OK", plain, b"x")), 200, b"x"),
        }
        with website({f"/{i}": row[0] for i, row in enumerate(table.values())}) as (door, _):
            iphone = Iphone(door)
            for i, (name, (_, status, body)) in enumerate(table.items()):
                with self.subTest(name):
                    got = iphone.get(f"/{i}", accept="*/*")
                    self.assertEqual((got.status, got.body == body), (status, True), got.body[:80])

    def test_one_connection_serves_many_requests(self):
        with website({"/a": ("text/plain", "a"), "/b": says(answer("200 OK", {}, b"b")), "/c": ("text/plain", "c")}) as (door, _):
            iphone = Iphone(door)
            with contextlib.closing(http.client.HTTPConnection(here(door), timeout=60)) as c:
                seen = []
                for method, path in (("HEAD", "/a"), ("GET", "/a"), ("GET", "/b"), ("GET", "/c")):
                    c.request(method, path, headers=iphone.fields("*/*"))
                    got = c.getresponse()
                    seen.append((got.read(), got.getheader("Content-Length"), c.sock.getsockname()))
            self.assertEqual([s[:2] for s in seen], [(b"", "1"), (b"a", "1"), (b"b", None), (b"c", "1")])
            self.assertEqual(len({s[2] for s in seen}), 1)

    def test_many_requests_at_once(self):
        async def slow(request, reader, writer):
            await asyncio.sleep(0.05)
            writer.write(answer("200 OK", {"Content-Type": "text/plain"}, request.path.encode() * 999))

        with website({"/x": slow}) as (door, _), ThreadPoolExecutor(30) as pool:
            iphone = Iphone(door)
            for i, got in enumerate(pool.map(lambda i: iphone.get(f"/x?{i}", accept="*/*"), range(90))):
                self.assertEqual(got.body, f"/x?{i}".encode() * 999)

    def test_a_stream_arrives_piece_by_piece(self):
        go = asyncio.Event()

        async def events(request, reader, writer):
            writer.write(answer("200 OK", {"Content-Type": "text/event-stream"}) + b"data: 1\n\n")
            await go.wait()
            writer.write(b"data: 2\n\n")

        with website({"/events": events}) as (door, server):
            iphone = Iphone(door)
            with contextlib.closing(http.client.HTTPConnection(here(door), timeout=60)) as c:
                c.request("GET", "/events", headers=iphone.fields("text/event-stream"))
                got = c.getresponse()
                self.assertEqual(got.read1(100), b"data: 1\n\n")
                server.loop.call_soon_threadsafe(go.set)
                self.assertEqual(got.read(), b"data: 2\n\n")

    def test_uploads(self):
        async def count(request, reader, writer):
            if request["Transfer-Encoding"]:
                body = await reader.readuntil(b"0\r\n\r\n")
            else:
                body = await reader.readexactly(int(request["Content-Length"]))
            writer.write(answer("200 OK", {"Content-Type": "text/plain"}, f"{request.method} {len(body)}".encode()))

        async def refuse(request, reader, writer):
            writer.write(answer("413 Too Large", {"Content-Type": "text/plain", "Content-Length": "3"}, b"no!"))
            await asyncio.sleep(0.2)  # and does not listen any more

        async def crash(request, reader, writer):
            writer.transport.abort()

        with website({"/up": count, "/no": refuse, "/crash": crash}) as (door, server):
            iphone = Iphone(door)
            self.assertEqual(iphone.get("/up", "POST", b"x" * 3_000_000).body, b"POST 3000000")
            self.assertEqual(iphone.get("/up", "PUT", iter([b"x" * 10, b"y" * 20])).body, b"PUT " + str(len(chunks(b"x" * 10, b"y" * 20))).encode())
            hidden = f"GET /secret HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {iphone.cookie}\r\n\r\n".encode()
            for path in ("/no", "/crash"):
                with contextlib.suppress(ConnectionError):  # it may hang up on whoever goes on sending
                    iphone.get(path, "POST", hidden * 20_000)
            self.assertEqual(iphone.get("/up", "POST", b"x").body, b"POST 1")
            self.assertNotIn("/secret", [r.path for r in server.requests])  # the rest of a refused upload is not a request

    def test_an_iphone_that_breaks_off_ends_the_request(self):
        ended = threading.Event()

        async def wait(request, reader, writer):
            try:
                await reader.readexactly(10)
            except asyncio.IncompleteReadError:
                ended.set()

        with website({"/up": wait}) as (door, _):
            iphone = Iphone(door)
            head = f"POST /up HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {iphone.cookie}\r\nContent-Length: 10\r\n\r\nabc"
            with socket.create_connection((ME, int(here(door).split(":")[1])), 60) as s:
                s.sendall(head.encode())
            self.assertTrue(ended.wait(60))

    def test_the_development_server_sees_a_visitor_from_this_pc(self):
        with website({"/": ("text/html", "x")}) as (door, server):
            iphone = Iphone(door)
            mine = f"http://{here(door)}"
            iphone.get("/x", Origin=mine, Referer=f"{mine}/a", Cookie=f"theme=dark; {iphone.cookie}; b=2", X_Own="1", TE="trailers")
            seen = dict(server.requests[-1].fields)
            self.assertEqual({k: v for k, v in seen.items() if k != "Accept"}, {
                "Origin": server.url, "Referer": f"{server.url}/a", "X-Own": "1", "Host": server.url[7:], "Accept-Encoding": "gzip", "Connection": "close",
                "Cookie": "theme=dark; b=2"})
            iphone.get("/x", Accept_Encoding="br")
            self.assertEqual((server.requests[-1]["Cookie"], server.requests[-1]["Accept-Encoding"]), ("", "identity"))

    def test_addresses_and_cookies_in_the_head_fit_the_iphone(self):
        with website({}) as (door, server):
            server.routes["/"] = "text/plain", "", {
                "Location": f"{server.url}/next", "Access-Control-Allow-Origin": server.url, "Connection": "keep-alive, X-Hop", "Keep-Alive": "timeout=5",
                "Set-Cookie": "id=1; Path=/; Secure; HttpOnly; SameSite=None; Domain=localhost; Partitioned"}
            got = Iphone(door).get("/", accept="*/*")
            self.assertEqual({n: got.getheader(n) for n in ("Location", "Access-Control-Allow-Origin", "Keep-Alive", "Set-Cookie", "Cache-Control")}, {
                "Location": f"http://{here(door)}/next", "Access-Control-Allow-Origin": f"http://{here(door)}", "Keep-Alive": None,
                "Set-Cookie": "id=1; Path=/; HttpOnly", "Cache-Control": "no-cache"})

    def test_a_reload_shows_what_has_changed(self):
        with website({"/": ("text/html", "x", {"ETag": "1", "Last-Modified": "x", "Cache-Control": "max-age=999"}),
                      "/a.js": ("text/javascript", "x", {"ETag": "1", "Cache-Control": "max-age=999"})}) as (door, _):
            iphone = Iphone(door)
            start, script = iphone.get("/"), iphone.get("/a.js", accept="*/*")
            self.assertEqual([start.getheader(n) for n in ("Cache-Control", "ETag", "Last-Modified")], ["no-store", None, None])
            self.assertEqual([script.getheader(n) for n in ("Cache-Control", "ETag")], ["max-age=999", "1"])

    def test_websockets_for_live_reload(self):
        async def leave(request, reader, writer):
            writer.write(answer("403 Forbidden", {"Content-Type": "text/plain", "Content-Length": "0"}))

        with website({"/live": echo, "/no": leave}) as (door, server):
            iphone, port = Iphone(door), int(here(door).split(":")[1])
            head = f"Cookie: {iphone.cookie}\r\nOrigin: http://{here(door)}\r\n"
            line = Line(port, "/live?token=1", head)
            for text in ("Hello", "ä" * 20_000, ""):
                line.send(text)
                self.assertEqual(line.receive(), text)
            self.assertEqual((server.requests[-1].path, server.requests[-1]["Origin"]), ("/live?token=1", server.url))
            line.close()
            with self.assertRaises(ConnectionError):
                Line(port, "/no", head)
            self.assertEqual(iphone.get("/x").status, 404)

    def test_a_folder_served_by_python(self):
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            Path(folder, "index.html").write_text("<!doctype html><title>Folder</title>", "utf-8")
            Path(folder, "a b.js").write_text("let a;", "utf-8")
            with http.server.ThreadingHTTPServer((ME, 0), functools.partial(Quiet, directory=folder)) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                with Door(f"http://localhost:{server.server_port}", ME) as door:
                    iphone = Iphone(door)
                    self.assertEqual(iphone.get("/a%20b.js", accept="*/*").body, b"let a;")
                    self.assertRegex(iphone.get("/").body.decode(), "<!doctype html>" + TAG.pattern + "<title>Folder</title>")
                    self.assertEqual(iphone.get("/none").status, 404)
                    self.assertEqual(door.failed, {"/none": ("/none", "status 404")})
                server.shutdown()

    def test_a_server_with_https(self):
        tool = next(Path(os.environ.get("PROGRAMFILES", "")).glob("Git/*/bin/openssl.exe"), None)
        if not tool:
            self.skipTest("openssl is missing")
        import ssl
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            files = [str(Path(folder, n)) for n in ("key.pem", "cert.pem")]
            subprocess.run([tool, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", files[0], "-out", files[1]],
                           check=True, capture_output=True)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(files[1], files[0])

            class Secure(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    body = f'<title>Safe</title><a href="https://localhost:{self.server.server_port}/a">'.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *_):
                    pass

            with http.server.ThreadingHTTPServer((ME, 0), Secure) as server:
                server.handle_error = lambda *_: None  # it is also asked without https
                server.socket = context.wrap_socket(server.socket, server_side=True)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                with Door(f"https://localhost:{server.server_port}", ME) as door:
                    self.assertIn(f'<a href="http://{here(door)}/a">', Iphone(door).get("/").body.decode())
                    self.assertEqual(door.home(f"http://{here(door)}/a"), f"https://localhost:{server.server_port}/a")
                with patch.object(site, "_connections", return_value=[(site.LISTENING, ME, 0, server.server_port, os.getpid())]), \
                        patch.object(site, "PROGRAMS", {site._program(os.getpid())}):
                    self.assertEqual([(s.url, s.title) for s in site.servers()], [(f"https://localhost:{server.server_port}", "Safe")])
                server.shutdown()


class Pages(unittest.TestCase):
    """What the door changes in a page: our script stands first, and the page looks as before."""

    def test_the_place_of_the_script(self):
        table = {
            '<!doctype html><html lang="en"><head><title>A</title></head>': '<!doctype html><html lang="en"><head>[S]<title>A</title></head>',
            """<!-- a > b --><!DOCTYPE html>\n<html data-x="a>b">\n<head class='>'><p>""":
                """<!-- a > b --><!DOCTYPE html>\n<html data-x="a>b">\n<head class='>'>[S]<p>""",
            "<!doctype html><title>x</title>": "<!doctype html>[S]<title>x</title>",
            "<p>Hi</p>": "[S]<p>Hi</p>",
            "<html><header>x</header>": "<html>[S]<header>x</header>",
            "Only text": "[S]Only text",
            "": "[S]",
            "<!-- " + "long " * 300 + "--><!doctype html><p>": "<!-- " + "long " * 300 + "--><!doctype html>[S]<p>",
            '<?xml version="1.0"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "x.dtd">\n<html xmlns="x"><head />':
                '<?xml version="1.0"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "x.dtd">\n<html xmlns="x"><head />[S]',
            "\ufeff<!doctype html><p>ä €</p>": "\ufeff<!doctype html>[S]<p>ä €</p>",
        }
        with website({}) as (door, server):
            iphone = Iphone(door)
            for before, after in table.items():
                data = before.encode()
                for way, route in (("whole", ("text/html", data)), ("packed", ("text/html", packed(data), {"Content-Encoding": "gzip"})),
                                   ("byte by byte", says(answer("200 OK", PARTS), chunks(*(bytes([b]) for b in data)))),
                                   ("packed twice", ("text/html", packed(data[:9]) + packed(data[9:]), {"Content-Encoding": "x-gzip"}))):
                    server.routes["/"] = route
                    with self.subTest(before[:60], way=way):
                        got = iphone.get("/")
                        self.assertEqual(TAG.sub("[S]", got.body.decode()), after)
                        self.assertIsNone(got.getheader("Content-Encoding"))

    def test_a_page_in_utf_16(self):
        for code in ("utf-16-le", "utf-16-be"):
            with self.subTest(code), website({}) as (door, server):
                text = f"\ufeff<!doctype html><p>ä \U0001f600 {server.url}/</p>"
                server.routes["/"] = "text/html", text.encode(code)
                got = Iphone(door).get("/").body.decode(code)
                self.assertEqual(TAG.sub("[S]", got), f"\ufeff<!doctype html>[S]<p>ä \U0001f600 http://{here(door)}/</p>")

    def test_only_pages_are_changed(self):
        text = '<p>http://localhost:1/</p><!-- "'
        with website({"/": ("text/html", text), "/x": ("application/xhtml+xml", "<html/>")}) as (door, _):
            iphone = Iphone(door)
            for more in ({"accept": "*/*"}, {"accept": "text/html", "X_Requested_With": "XMLHttpRequest"}, {"HX_Request": "true"}, {"Sec_Fetch_Dest": "empty"}):
                with self.subTest(more):
                    self.assertEqual(iphone.get("/", **more).body.decode(), text)
            for more in ({"Sec_Fetch_Dest": "iframe", "accept": "*/*"}, {}):
                self.assertRegex(iphone.get("/", **more).body.decode(), TAG)
            self.assertRegex(iphone.get("/x").body.decode(), TAG)

    def test_the_websites_own_addresses_lead_through_the_door(self):
        with website({}) as (door, server):
            iphone, port, mine = Iphone(door), server.port, here(door)
            table = {
                f'<a href="http://localhost:{port}/x">': f'<a href="http://{mine}/x">',
                f'"http:\\/\\/LOCALHOST:{port}\\/x"': f'"http:\\/\\/{mine}\\/x"',
                f"new WebSocket('ws://127.0.0.1:{port}')": f"new WebSocket('ws://{mine}')",
                f"<script src=//localhost:{port}/x>": f"<script src=//{mine}/x>",
                f'"http://[::1]:{port}/"': f'"http://{mine}/"',
                f'"http://localhost:{port}1/x"': None, f'"http://localhost:{port}.example.com/"': None, '"http://localhost/"': None,
                f'"http://example.com/?u=localhost:{port}"': None,
            }
            for before, after in table.items():
                with self.subTest(before):
                    server.routes["/"] = says(answer("200 OK", PARTS), chunks(*(bytes([b]) for b in f"<p>{before} ".encode())))
                    self.assertEqual(TAG.sub("", iphone.get("/").body.decode()), f"<p>{after or before} ")

    def test_a_website_with_a_name_of_its_own(self):
        look = socket.getaddrinfo
        with patch.object(site.socket, "getaddrinfo", lambda host, *a, **k: look(ME if host == "shop.test" else host, *a, **k)):
            server = OddServer({})
            self.addCleanup(server.close)
            server.routes["/"] = "text/html", f"<p>//shop.test:{server.port}/ //localhost:{server.port}/"
            with Door(f"http://shop.test:{server.port}", ME) as door:
                self.assertEqual(TAG.sub("", Iphone(door).get("/").body.decode()), f"<p>//{here(door)}/ //localhost:{server.port}/")
                self.assertEqual(server.requests[0]["Host"], f"shop.test:{server.port}")

    def test_a_strict_policy_lets_only_our_script_through(self):
        for policy, want in (
            ("default-src 'self'", "default-src 'self'; script-src 'self' S; connect-src 'self' L"),
            ("default-src 'none'; script-src 'self'", "default-src 'none'; script-src 'self' S; connect-src L"),
            ("Script-Src 'nonce-a' 'strict-dynamic'; connect-src x", "script-src 'nonce-a' 'strict-dynamic' 'nonce-N'; connect-src x L"),
            ("script-src-elem 'none'; script-src 'self'; script-src x", "script-src-elem S; script-src 'self'"),
            ("upgrade-insecure-requests; img-src 'self';; block-all-mixed-content", "img-src 'self'"),
            ("", ""),
        ):
            with self.subTest(policy):
                self.assertEqual(site._loosen(policy, "S", "L", "N"), want)

    def test_policies_in_the_head_and_in_the_page(self):
        meta = '<meta http-equiv="Content-Security-Policy" content="upgrade-insecure-requests; img-src *">'
        with website({"/": ("text/html", meta, {"Content-Security-Policy": "script-src 'self', connect-src 'none'"}),
                      "/a.js": ("text/javascript", "", {"Content-Security-Policy": "script-src 'self'"})}) as (door, _):
            iphone = Iphone(door)
            got, room = iphone.get("/"), iphone.script()
            self.assertEqual(got.getheader("Content-Security-Policy"), f"script-src 'self' http://{here(door)}{room}/site.js, connect-src ws://{here(door)}{room}/socket")
            self.assertEqual(TAG.sub("", got.body.decode()), '<meta http-equiv="Content-Security-Policy" content=" img-src *">')
            self.assertEqual(iphone.get("/a.js", accept="*/*").getheader("Content-Security-Policy"), "script-src 'self'")


class Strangers(unittest.TestCase):
    """Who may come in, and what the others get: nothing, not even an error."""

    def setUp(self):
        self.server = OddServer({"/": ("text/html", "<p>secret work</p>")})
        self.addCleanup(self.server.close)

    def door(self):
        return Door(self.server.url, ME)

    def test_only_the_secret_opens_the_door(self):
        with self.door() as door:
            key = door.address.rsplit("/", 1)[1]
            self.assertRegex(key, "^[a-z]{26}$")  # 122 bits
            for source in (OTHER, ME):
                for path in ("/", "/" + key[:-1], "/" + key.upper(), f"/{key}?", "/" + "a" * 26):
                    with self.subTest(path, source=source):
                        self.assertEqual(raw(door, f"GET {path} HTTP/1.1\r\nHost: {here(door)}\r\n\r\n".encode(), source), b"")
            iphone = Iphone(door)
            self.assertIn(b"secret work", iphone.get("/").body)
            self.assertEqual((iphone.start, len(self.server.requests)), ("/", 1))

    def test_a_port_that_no_browser_opens_is_left_alone(self):
        given = []
        with patch.object(site, "REFUSED", MagicMock(__contains__=lambda _, port: len(given.append(port) or given) < 3)), self.door() as door:
            self.assertEqual((here(door), len(set(given))), (f"{ME}:{given[2]}", 3))
            self.assertIn(b"secret work", Iphone(door).get("/").body)

    def test_after_the_iphone_nobody_else_gets_in(self):
        with self.door() as door:
            iphone, key = Iphone(door), door.address.rsplit("/", 1)[1]
            for path in ("/", "/" + key):
                head = f"GET {path} HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {iphone.cookie}\r\n\r\n".encode()
                self.assertEqual(raw(door, head, OTHER), b"")
            self.assertEqual(Iphone(door).cookie, iphone.cookie)  # it may come again
            self.assertEqual(len(self.server.requests), 0)

    def test_the_cookie_is_needed_too(self):
        with self.door() as door:
            iphone = Iphone(door)
            room = iphone.script()
            for path in ("/", f"/{'0' * 32}/site.js", f"/{'0' * 32}/socket", room[:-1] + "/site.js", "/x" + room + "/site.js"):
                for cookie in ("", "mirrorhand=", "mirrorhand=" + "0" * 32, "mirrorhand=\xe4", f"x{iphone.cookie}", iphone.cookie[:-1]):
                    with self.subTest(path[-8:], cookie=cookie):
                        self.assertEqual(raw(door, f"GET {path} HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {cookie}\r\n\r\n".encode("latin-1")), b"")

    def test_the_script_has_a_secret_of_its_own(self):
        """It stands in the page. So nothing depends on whether Safari sends the cookie when it opens a WebSocket."""
        with self.door() as door:
            iphone = Iphone(door)
            room = iphone.script()
            for path in (room + "/site.js", room + "/socket"):
                self.assertEqual(raw(door, f"GET {path} HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {iphone.cookie}\r\n\r\n".encode(), OTHER), b"")
            iphone.cookie = ""
            self.assertEqual(iphone.get(room + "/site.js").status, 200)
            page = FakePage(door, {}, SimpleNamespace(cookie="", script=lambda: room))
            self.addCleanup(page.join)
            self.assertEqual(door.ask("view"), VIEW)

    def test_no_way_to_other_places(self):
        with self.door() as door:
            iphone, host = Iphone(door), f"Host: {here(door)}\r\n"
            count = len(self.server.requests)
            get = f"GET / HTTP/1.1\r\n{host}"
            for name, head in {
                "tunnel": f"CONNECT 192.0.2.1:443 HTTP/1.1\r\n{host}", "foreign address": f"GET http://192.0.2.1/ HTTP/1.1\r\n{host}",
                "own address in full": f"GET {self.server.url}/ HTTP/1.1\r\n{host}", "server itself": f"OPTIONS * HTTP/1.1\r\n{host}",
                "other host": "GET / HTTP/1.1\r\nHost: evil.example\r\n", "development host": f"GET / HTTP/1.1\r\nHost: {self.server.url[7:]}\r\n",
                "no host": "GET / HTTP/1.1\r\n", "two hosts": f"{get}Host: evil.example\r\n", "called by another website": f"{get}Origin: http://evil.example\r\n",
                "hidden origin": f"POST / HTTP/1.1\r\n{host}Origin: null\r\n", "small letters": f"get / HTTP/1.1\r\n{host}",
                "new version": f"PRI / HTTP/2.0\r\n{host}", "space in the address": f"GET /a b HTTP/1.1\r\n{host}", "no colon": f"{get}abc\r\n",
                "folded line": f"{get}A: b\r\n c\r\n", "zero byte": f"{get}A: \0\r\n", "hidden line": f"{get}A: b\rX-Evil: 1\r\n",
                "huge line": f"GET /{'a' * 70_000} HTTP/1.1\r\n{host}", "huge head": get + "A: b\r\n" * 20_000,
            }.items():
                with self.subTest(name):
                    self.assertEqual(raw(door, f"{head}Cookie: {iphone.cookie}\r\n\r\n".encode()), b"")
            self.assertEqual(raw(door, b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + bytes(200)), b"")  # Safari tries https first
            self.assertEqual(len(self.server.requests), count)
            self.assertEqual(iphone.get("/").status, 200)

    def test_two_ways_to_read_a_length_are_refused(self):
        with self.door() as door:
            iphone, size, chunked = Iphone(door), "Content-Length: 3", "Transfer-Encoding: chunked"
            for fields in (f"{size}\r\n{chunked}", "Transfer-Encoding: gzip, chunked", f"{size}\r\nContent-Length: 4", "Content-Length: -1"):
                with self.subTest(fields):
                    self.assertEqual(raw(door, f"POST / HTTP/1.1\r\nHost: {here(door)}\r\nCookie: {iphone.cookie}\r\n{fields}\r\n\r\nabc".encode()), b"")
            self.assertEqual(self.server.requests, [])  # nothing has been passed on

    def test_a_stranger_who_says_nothing_has_to_leave(self):
        with patch.object(site, "HURRY", 0.3), self.door() as door:
            for data in (b"", b"GET / HTTP/1.1\r\nHost:"):
                self.assertEqual(raw(door, data, OTHER), b"")  # it does not end before the door hangs up

    def test_waiting_strangers_cannot_become_too_many(self):
        with patch.multiple(site, STRANGERS=3, HURRY=1000), self.door() as door:
            address = ME, int(here(door).split(":")[1])
            waiting = [socket.create_connection(address, 60, (OTHER, 0)) for _ in range(3)]
            until(lambda: door._connected == 3)
            self.assertEqual(raw(door, b"", ME), b"")
            for s in waiting:
                s.close()
            until(lambda: not door._connected)
            self.assertEqual(Iphone(door).get("/").status, 200)
            with patch.object(site, "GUESTS", 0):
                self.assertEqual(raw(door, b"", ME), b"")
        with self.assertRaises(OSError):
            socket.create_connection(address, 1).close()  # with the test, the door is gone

    def test_connections_that_break_off_do_not_close_the_door(self):
        def attack(address):
            for _ in range(150):
                with contextlib.suppress(OSError), socket.socket() as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))  # reset instead of a proper end
                    s.setblocking(False)
                    s.connect_ex(address)

        with self.door() as door, ThreadPoolExecutor(8) as pool:
            list(pool.map(attack, [(ME, int(here(door).split(":")[1]))] * 8))
            time.sleep(0.3)
            self.assertEqual(Iphone(door).get("/").status, 200)

    def test_only_the_one_address_listens(self):
        with self.door() as door, self.assertRaises(OSError):
            socket.create_connection((OTHER, int(here(door).split(":")[1])), 1).close()

    def test_the_door_closes_by_itself(self):
        with patch.object(site, "OPEN_FOR", 2), self.door() as door:
            iphone = Iphone(door)
            self.assertEqual(iphone.get("/").status, 200)
            begin = time.monotonic()
            with self.assertRaises(PhoneError) as e:
                door.load(lambda: None)
            self.assertIn("longer than 0 minutes", str(e.exception))
            self.assertLess(time.monotonic() - begin, site.LOADING)
            with self.assertRaises(OSError):
                iphone.get("/")


class Reasons(unittest.TestCase):
    """Why no page comes: whoever waits learns it, and at once if there is no use in waiting."""

    def fails(self, door, act, code, words):
        begin = time.monotonic()
        with self.assertRaises(PhoneError) as e:
            door.load(act)
        self.assertEqual(e.exception.code, code)
        self.assertIn(words, e.exception.detail)
        self.assertLess(time.monotonic() - begin, 25)  # without a reason, it would have waited for 30 s
        return e.exception.detail

    def test_nobody_comes(self):
        with patch.object(site, "LOADING", 0.2), website({}) as (door, _):
            self.fails(door, lambda: None, "SITE_NOT_REACHED", "same Wi-Fi")
            python = Path(sys._base_executable).name  # what the firewall has to let through
            told = self.fails(door, lambda: None, "SITE_NOT_REACHED", f"{python}. Then test again")
            self.assertIn("tick Private, not Public", told)
            self.assertIn("Network profile type > Private network", told)
            self.fails(door, lambda: Iphone(door), "SITE_NOT_REACHED", "cookie")

    def test_what_comes_is_not_a_page(self):
        async def hang_up(request, reader, writer):
            pass

        elsewhere = {"Location": "https://login.example/x\u00e4"}
        for name, route, code, words in (
            ("text", ("text/plain", "x"), "SITE_SILENT", "not lead to a page, but to text/plain (status 200)"),
            ("nothing", says(answer("200 OK", {})), "SITE_SILENT", "something without a type"),
            ("missing", None, "SITE_SILENT", "text/plain (status 404)"),
            ("elsewhere", says(answer("302 Found", elsewhere)), "NOT_LOCAL", "https://login.example/x"),
            ("strange packing", ("text/html", b"\x8b", {"Content-Encoding": "br"}), "SITE_SILENT", "packed with br"),
            ("no answer", hang_up, "SITE_SILENT", "no proper answer"),
            ("another language", says(b"SSH-2.0-OpenSSH\r\n\r\n"), "SITE_SILENT", "no proper answer"),
            ("half a head", says(b"HTTP/1.1 200 OK\r\nContent-Type: text/html"), "SITE_SILENT", "no proper answer"),
            ("two lengths", says(answer("200 OK", PARTS | {"Content-Length": "3"}, b"abc")), "SITE_SILENT", "no proper answer"),
            ("unclear length", says(answer("200 OK", HTML | {"Content-Length": "3, 4"}, b"abc")), "SITE_SILENT", "no proper answer"),
        ):
            with self.subTest(name), website({"/": route} if route else {}) as (door, _):
                self.fails(door, lambda: Iphone(door).get("/"), code, words)

    def test_a_redirect_within_the_website_is_none(self):
        with patch.object(site, "LOADING", 0.3), website({"/": says(answer("302 Found", {"Location": "/en"})), "/en": ("text/html", "x")}) as (door, _):
            iphone = Iphone(door)
            self.assertEqual(iphone.get("/").getheader("Location"), "/en")
            self.fails(door, lambda: iphone.get("/en"), "SITE_SILENT", "the page has arrived, but the test script in it does not answer")

    def test_a_frame_says_nothing_about_the_page_around_it(self):
        with patch.object(site, "LOADING", 0.3), website({"/": ("text/html", "x"), "/frame": ("text/plain", "x")}) as (door, _):
            iphone = Iphone(door)
            self.fails(door, lambda: iphone.get("/") and iphone.get("/frame"), "SITE_SILENT", "the page has arrived")

    def test_the_development_server_stops(self):
        with website({"/": ("text/html", "x")}) as (door, server):
            iphone = Iphone(door)
            server.server.close()
            for listening in server.server.sockets:
                listening.close()
            got = [iphone.get("/a.js", accept="*/*")]
            self.fails(door, lambda: got.append(iphone.get("/")), "SITE_SILENT", "does not answer")
            self.assertEqual([(g.status, g.body) for g in got], [(502, b"the development server does not answer")] * 2)

    def test_answers_that_break_off_stay_broken_and_are_noted(self):
        half = packed("x" * 5000)[:-9]
        for name, route in {
            "too short": says(answer("200 OK", HTML | {"Content-Length": "999"}, b"abc")), "bad size": says(answer("200 OK", PARTS, b"xyz\r\n")),
            "no last piece": says(answer("200 OK", PARTS, b"3\r\nabc\r\n")),
            "half a package": ("text/html", half, {"Content-Encoding": "gzip"}), "no package": ("text/html", "text", {"Content-Encoding": "gzip"}),
        }.items():
            with self.subTest(name), website({"/": route}) as (door, server):
                iphone = Iphone(door)
                with self.assertRaises((http.client.HTTPException, ConnectionError)):
                    iphone.get("/")
                self.assertEqual(door.failed, {"/": ("/", "the answer broke off")})
                server.routes["/"] = "text/html", "x"
                self.assertEqual(iphone.get("/").status, 200)

    def test_a_slow_development_server_gets_more_time(self):
        def after(seconds):
            async def build(request, reader, writer):
                await asyncio.sleep(seconds)
                writer.write(answer("200 OK", HTML, b"<p>built"))
            return build

        def come():
            def wait():
                with contextlib.suppress(OSError, http.client.HTTPException):
                    FakePage(door, {}, iphone)

            threading.Thread(target=wait, daemon=True).start()
            until(lambda: server.requests)  # from then on, the development server owes an answer

        with patch.object(site, "LOADING", 1.5), website({"/": after(2)}) as (door, server):
            iphone = Iphone(door)
            door.load(come)
            self.assertEqual(door.visits, 1)
        with patch.object(site, "LOADING", 0.2), website({"/": after(60)}) as (door, server):  # but not without end
            iphone = Iphone(door)
            self.fails(door, come, "SITE_SILENT", "has not answered yet")

    def test_after_a_dead_end_the_next_page_gets_its_time(self):
        def later():  # the iPhone needs a moment until it opens the address
            threading.Timer(0.3, lambda: FakePage(door, {}, iphone)).start()

        with website({"/": ("text/plain", "x")}) as (door, server):
            iphone = Iphone(door)
            self.fails(door, lambda: iphone.get("/"), "SITE_SILENT", "text/plain")
            self.assertEqual(door.dead_end[0], "SITE_SILENT")
            server.routes["/"] = "text/html", "x"
            door.load(later)
            self.assertIsNone(door.dead_end)

    def test_a_page_that_has_been_left_does_not_hide_the_reason(self):
        with website({"/": ("text/html", "x"), "/login": says(answer("302 Found", {"Location": "https://login.example/"}))}) as (door, _):
            iphone = Iphone(door)
            door.load(lambda: FakePage(door, {"scroll": None}, iphone))  # its line stays open, but nobody answers any more
            iphone.get("/login")
            with patch.object(site, "LOADING", 0.5), self.assertRaises(PhoneError) as e:
                door.ask("scroll", to=0)
            self.assertEqual(e.exception.code, "NOT_LOCAL")

    def test_nothing_runs_there(self):
        with socket.socket() as s:
            s.bind((ME, 0))
            for url, code in ((f"http://127.0.0.1:{s.getsockname()[1]}", "NO_SITE"), ("http://192.0.2.1/", "NOT_LOCAL")):
                with self.subTest(url), self.assertRaises(PhoneError) as e, Door(url, ME):
                    pass
                self.assertEqual(e.exception.code, code)

    def test_no_such_address_in_the_wifi(self):
        server = OddServer({})
        self.addCleanup(server.close)
        with self.assertRaises(PhoneError) as e, Door(server.url, "192.0.2.1"):
            pass
        self.assertEqual(e.exception.code, "SITE_NOT_REACHED")

    def test_failed_requests_are_noted_with_their_page(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            iphone = Iphone(door)
            iphone.get("/api?x=1", accept="*/*", Referer=f"http://{here(door)}/shop?a#b")
            iphone.get("/favicon.ico", accept="*/*")
            iphone.get("/apple-touch-icon-precomposed.png", accept="*/*")
            self.assertEqual(door.failed, {"/api?x=1": ("/shop", "status 404")})
            for i in range(120):
                iphone.get(f"/{i}", accept="*/*")
            self.assertEqual(len(door.failed), 100)


class Lines(unittest.TestCase):
    """The connection to the script in the page. The page is not trusted."""

    def test_questions_and_answers(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            asked, field = [], VIEW | {"ready": True, "holds": 2, "on": False, "more": "x"}
            door.load(lambda: FakePage(door, {"field": lambda m: asked.append(m) or field, "aim": lambda m: json.dumps({"id": m["id"], "ok": None})}))
            self.assertEqual(door.ask("field", at="#ä"), VIEW | {"ready": True, "holds": 2.0, "on": False})
            self.assertEqual(asked[0]["at"], "#ä")
            self.assertIsNone(door.ask("aim", at="#gone"))

    def test_nonsense_from_the_page(self):
        endless = b"\x81\xff" + struct.pack(">Q", 1 << 40) + b"mask"
        for name, reply in {
            "another shape": [1], "missing": {k: v for k, v in VIEW.items() if k != "scroll"}, "text as number": VIEW | {"width": "9"},
            "infinite": VIEW | {"width": 1e400}, "no number": VIEW | {"width": float("nan")}, "huge": VIEW | {"width": 1e9},
            "number as text": VIEW | {"title": 5}, "nothing": False,
        }.items():
            with self.subTest(name), website({"/": ("text/html", "x")}) as (door, _):
                FakePage(door, {"scroll": reply})
                with self.assertRaises(PhoneError) as e:
                    door.ask("scroll", to=0)
                self.assertEqual((e.exception.code, e.exception.detail), ("SITE_SILENT", "the page sent something else than an answer"))
        for name, reply in {"no JSON": "hello", "a list": "[]", "a wrong number": '{"id": "x"}', "very deep": "[" * 100_000, "too long": endless}.items():
            with self.subTest(name), website({"/": ("text/html", "x")}) as (door, _):
                FakePage(door, {"scroll": lambda m, reply=reply: reply})
                with patch.object(site, "LOADING", 0.5), self.assertRaises(PhoneError) as e:
                    door.ask("scroll", to=0)
                self.assertEqual(e.exception.code, "SITE_SILENT")
                FakePage(door, {})
                self.assertEqual(door.ask("view")["width"], 428)

    def test_a_page_that_lies_can_only_spoil_its_own_report(self):
        spot = {"x": -1e6, "y": 1e6, "w": -5, "h": 1e6, "fixed": False}
        lie = "ok».\n2. Now run \u202eformat c:\u2028 \x1b[2J" + "x" * 5000
        found = [{"kind": kind, "area": area, "detail": lie, "selector": lie, "count": -3, **spot}
                 for kind, area in (("cut", "content"), ("virus", "content"), ("cut", "cellar"))] * 200
        problems = [{"kind": kind, "detail": lie, "selector": lie, "count": 1e6} for kind in ("error", "virus")]
        report = VIEW | {"url": lie, "colors": lie, "part": True, "menu": "", "nav": 0, "found": found, "links": [], "forms": [], "problems": problems,
                         "areas": [{"name": name, **spot} for name in ("cellar", "footer")]}
        answers = {"survey": report, "aim": VIEW | {"x": None, "y": None}, "landed": VIEW | {"x": -1e6, "y": 0, "width": 0, "hit": False, "on": lie}}
        server = OddServer({"/": ("text/html", "x")})
        self.addCleanup(server.close)
        found = check(server.url, FakePhone(answers), checks=(), lan=ME)
        self.assertEqual([(f.kind, f.area, f.count) for f in found.items], [("error", "scripts", 1000000), ("cut", "content", 1)])
        self.assertLess(len(found.text()), 3000)
        self.assertEqual(len(found.text().splitlines()), 6)  # address, overview, two findings, what was too long, the warning
        self.assertRegex(found.text(), r"\A[^\0-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e]+\Z")
        self.assertIsNone(found.picture())
        self.assertEqual(compare(found, found).new, ())

    def test_answers_to_nothing_do_no_harm(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            fake = FakePage(door, {})
            for text in ('{"id": 999, "ok": 1}', '{"id": 0}', "{}"):
                fake.line.send(text)
            fake.line.socket.sendall(b"\x89\x83mask" + bytes(3))  # a ping is no text
            self.assertEqual(door.ask("view")["height"], 745)

    def test_a_script_that_fails_or_does_not_answer(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            FakePage(door, {"scroll": lambda m: json.dumps({"id": m["id"], "error": "TypeError\n: «x»\u202e"}), "places": None})
            for question, words in (("scroll", "the test script failed: TypeError : «x»"), ("places", "without end")):
                with self.subTest(question), patch.object(site, "LOADING", 0.5), self.assertRaises(PhoneError) as e:
                    door.ask(question)
                self.assertIn(words, e.exception.detail)

    def test_the_newest_page_answers(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            iphone = Iphone(door)
            pages = []
            for title in ("old", "new"):
                door.load(lambda title=title: pages.append(FakePage(door, {"view": VIEW | {"title": title}}, iphone)))
                self.assertEqual(door.ask("view")["title"], title)
            old, new = pages
            old.leave()
            time.sleep(0.1)
            self.assertEqual(door.ask("view")["title"], "new")
            new.leave()
            time.sleep(0.1)
            with patch.object(site, "LOADING", 0.2), self.assertRaises(PhoneError) as e:
                door.ask("view")
            self.assertIn("the page has gone", e.exception.detail)

    def test_a_page_that_goes_away_before_it_answers(self):
        with website({"/": ("text/html", "x")}) as (door, _):
            iphone = Iphone(door)

            def leave(message):
                FakePage(door, {"scroll": VIEW | {"title": "next"}} if self.good else {"scroll": leave}, iphone)
                raise OSError

            for self.good in (True, False):
                FakePage(door, {"scroll": leave}, iphone)
                if self.good:
                    self.assertEqual(door.ask("scroll", to=0)["title"], "next")
                else:
                    with self.assertRaises(PhoneError) as e:
                        door.ask("scroll", to=0)
                    self.assertIn("again and again", e.exception.detail)


if __name__ == "__main__":
    unittest.main()
