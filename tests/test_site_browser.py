# SPDX-License-Identifier: FSL-1.1-MIT
"""The website test in a real browser: the script finds what is wrong and changes nothing, and a whole test from the first tap to the report."""

import asyncio
import functools
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from PIL import Image, ImageChops
from site_double import EDGE, HTML, SCREEN, TOP, Browser, BrowserPhone, OddServer, answer, page, says, until

from mirrorhand import site
from mirrorhand.model import WIDTH, PhoneError
from mirrorhand.site import Door, Visit, check, compare

ME = "127.0.0.1"


@functools.cache
def edge():
    """One browser for all tests, because it takes a second to start."""
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    unittest.addModuleCleanup(folder.cleanup)
    browser = Browser(folder.name)
    unittest.addModuleCleanup(browser.close)
    return browser


def picture(kind="PNG"):
    data = io.BytesIO()
    Image.new("RGB", (400, 200), "teal").save(data, kind)
    return data.getvalue()


CLEAN = Path(__file__).with_name("site_clean.html").read_text("utf-8")
FILES = {
    "/pic.png": ("image/png", picture()), "/frame": ("text/html", page("<p>Frame</p><script>console.error('in the frame')</script>")),
    "/pic.svg": ("image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"><rect width="400" height="200" fill="teal"/></svg>'),
    "/about": ("text/html", page("<h1>About</h1><p>Fine.</p>", title="About")), "/news": ("text/html", page("<h1>News</h1><p>Fine.</p>")),
}


@unittest.skipUnless(EDGE, "Microsoft Edge is missing")
class InBrowser(unittest.TestCase):
    CALM = 60

    def setUp(self):
        self.enterContext(patch.multiple(site, LAG=0.03, CALM=self.CALM, LOADING=90, PATIENCE=30))  # on a busy PC, some steps have taken 20 s
        self.phone, self.js = BrowserPhone(edge()), edge().js
        self.server = OddServer(dict(FILES))
        self.addCleanup(self.server.close)

    def show(self, html, scheme="light", **fields):
        """Opens a page through a door. The same door serves all pages of a test."""
        self.server.routes["/"] = "text/html; charset=utf-8", html, fields
        if hasattr(self, "door"):
            self.door.scheme = scheme
            self.door.restart()
        else:
            self.door = Door(self.server.url, ME, test=True)
            self.door.scheme = scheme
            self.enterContext(self.door)
            self.visit = Visit(self.door, self.phone)
            self.assertTrue(self.visit.open())

    def survey(self, html, scheme="light", **fields):
        self.show(html, scheme, **fields)
        return self.door.ask("survey")

    def found(self, html, scheme="light", **fields):
        report = self.survey(html, scheme, **fields)
        return [(f["kind"], f["selector"], f["detail"]) for f in report["found"] + report["problems"]]

    def check(self, html, **more):
        self.server.routes["/"] = "text/html; charset=utf-8", html
        return check(self.server.url, self.phone, lan=ME, **more)


LONG = "<p style='height:1500px'>long</p>"


class Errors(InBrowser):
    """What is wrong in a page is found, with the element that causes it, and nothing else is reported."""

    CALM = site.CALM  # some of these pages change once more after they have opened

    def compare(self, name, html, *wanted):
        with self.subTest(name):
            found = self.found(html)
            for kind, at, words in wanted:
                self.assertTrue(any((kind, at) == f[:2] and words in f[2] for f in found), f"{kind} at {at}: {words}\nnot in {found}")
            self.assertEqual(len(found), len(wanted), found)

    def test_a_page_without_errors(self):
        for scheme in ("light", "dark"):
            self.compare(scheme, CLEAN)

    def test_the_page_as_a_whole(self):
        small = "<h1>Hi</h1><p style='font-size:9px'>small</p>"
        self.compare("no viewport", page(small, viewport=False), ("viewport", "html", "980 px wide"))
        self.compare("fixed width", page(small, '<meta name="viewport" content="width=1024">', viewport=False), ("viewport", "html", "1024 px wide"))
        self.compare("nothing", page("<div id=root></div><script>render()</script>"), ("blank", "html", "no text"), ("error", "", "render"))

    def test_too_wide(self):
        for name, body, at, words in (
            ("table", "<table class=prices style='width:612px'><tr><td>1</td></tr></table>", "table.prices", "reaches 192 px"),
            ("picture", "<img src=/pic.png alt=x width=600 height=300>", 'img[src="/pic.png"]', "reaches 180 px"),
            ("word", "<p class=url>https://example.com/" + "averylongaddress" * 5 + "</p>", "p.url", "reaches"),
            ("100vw", "<div class=row style='width:100vw;padding:0 20px;margin-left:-8px'>Row</div>", "div.row", "reaches 40 px"),
        ):
            self.compare(name, page(f"<main>{body}</main>"), ("wide", at, words))
        self.compare("hidden overflow", page("<h2 class=t style='white-space:nowrap'>A title that is much too long for the small screen of a phone</h2>",
                                             "<style>html,body{overflow-x:hidden}</style>"), ("cut", "h2.t", "off the screen"))

    def test_on_top_of_each_other(self):
        bar = "position:fixed;left:0;right:0;height:64px;background:#ddd"
        self.compare("footer", page(f"<main>{LONG}<p class=last>The last words</p></main><footer style='{bar};position:absolute;bottom:0'>Footer</footer>",
                                    "<style>body{margin:0;position:relative}</style>"), ("covered", "footer", "hides «The last words» (p.last)"))
        self.compare("bar", page(f"<main>{LONG}<button class=buy>Buy now</button></main><div class=bar style='{bar};bottom:0'>Bar</div>"),
                     ("covered", "div.bar", "«Buy now»"))
        self.compare("header", page(f"<header style='{bar};top:0'>Head</header><h1>Title</h1>{LONG}"), ("covered", "header", "«Title»"))
        ask = "<div class=ask style='position:fixed;inset:0;background:#fff'>Cookies?</div>"
        self.compare("dialog", page(f"<p>Text</p><a href=/about>About</a> <button>Buy</button>{ask}"),
                     ("covered", "div.ask", 'hides 3 elements, the first is «About» (a[href="/about"])'))
        self.compare("texts", page("<h1 style='margin:0'>A long title in the page</h1><p class=up style='margin:-30px 0 0'>The text that slipped up</p>"),
                     ("covered", "p.up", "lies on top of «A long title"))
        self.compare("below", page("<div style='height:830px;overflow:hidden;position:relative'><p>App</p><button class=next style='position:absolute;bottom:0;"
                                   "height:44px'>Next</button></div>", "<style>html,body{height:100%;overflow:hidden;margin:0}</style>"),
                     ("below", "button.next", "«Next» lies 85 px below"))

    def test_single_elements(self):
        text = "This text needs three lines on a phone, but somebody gave it a height that was right on the large screen where it was written."
        self.compare("all", page(f"""
            <p class=low style='height:30px;overflow:hidden'>{text}</p> <p class=side style='white-space:nowrap;overflow:hidden'>{text}</p>
            <button class=order style='width:90px;height:44px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis'>Order with payment</button>
            <p>{"".join(f"<a class=s href='#{i}' id={i}></a>" for i in "abc")}</p>
            <p class=tiny style='font-size:9px'>Conditions apply</p> <label for=q>Search</label> <input id=q style='font-size:13px;height:30px'>
            <p class=pale style='color:#aaa'>Can you read this?</p> <img src=/none.png alt=Shoe width=100 height=50>
            <img src=/pic.png alt=x style='width:100px;height:150px'> <p>Go <a href='#nowhere'>there</a></p> <h2><a href='#50%'>Half</a></h2>""",
                                 "<style>.s { display: inline-block; width: 16px; height: 16px; background: #08c; margin: 2px }</style>"),
            ("cut", "p.low", "in height"), ("cut", "p.side", "at the side"), ("cut", "button.order", "ends in …"), ("target", "#a", "16 × 16 px"),
            ("font", "p.tiny", "9 px: «Conditions apply»"), ("zoom", "#q", "«Search» has text of 13 px"), ("contrast", "p.pale", "contrast of 2.3"),
            ("image", 'img[src="/none.png"]', "/none.png did not load"),
            ("bent", 'img[src="/pic.png"]', "shown as 100 × 150 px, but the picture is 400 × 200"),
            ("link", 'a[href="#nowhere"]', "leads to #nowhere"), ("link", 'a[href="#50%"]', "«Half» leads to #50%"))

    def test_what_goes_wrong_while_the_page_runs(self):
        self.compare("scripts", page("""<p>Hi</p><script>console.error('Order %s failed', 7, {code: 3}); Promise.reject(new TypeError('late'));
            if (confirm('Cookies?')) document.body.innerHTML = ''; alert('Welcome'); console.error('again'); console.error('again')</script>
            <script src=/none.js></script><iframe src=/frame title=f></iframe>
            <script>fetch('/none.json'); fetch('http://192.0.2.1/x').catch(() => 0)</script>"""),
            ("error", "", 'Order 7 failed {"code":3}'), ("error", "", "not caught: TypeError: late"), ("dialog", "", "confirm(Cookies?)"),
            ("dialog", "", "alert(Welcome)"), ("error", "", "again"), ("request", 'script[src="/none.js"]', "/none.js: did not load"),
            ("error", "", "in the frame"), ("request", "", "http://192.0.2.1/x: Failed to fetch"))
        self.assertEqual(edge().dialogs, [])  # nobody would be there to close them
        self.assertEqual(self.door.failed["/none.json"], ("/", "status 404"))

    def test_content_that_comes_later_or_lies_deeper(self):
        inside = "<p class=in style=\"font-size:8px\">Inside</p>"
        self.compare("shadow DOM", page(f"<my-card id=card></my-card><script>card.attachShadow({{mode: 'open'}}).innerHTML = '{inside}'</script>"),
                     ("font", "#card >>> p.in", "8 px: «Inside»"))
        self.compare("after a moment", page(f"<div id=app>Loading</div><script>setTimeout(() => {{ app.innerHTML = '{inside}' }}, 200)</script>"),
                     ("font", "p.in", "«Inside»"))
        self.compare("fading in", page("<style>@keyframes in { from { opacity: 0 } } p { animation: in 700ms }</style><p>Fades in</p>"))
        self.compare("on scrolling", page(f"{LONG}<p class=io style='opacity:0;font-size:8px'>Below</p><script>new IntersectionObserver(e => e.forEach(x => "
                                          "{ if (x.isIntersecting) x.target.style.opacity = 1 })).observe(document.querySelector('.io'))</script>"),
                     ("font", "p.io", "«Below»"))
        end = "<p class=end style='font-size:8px'>End</p>"
        self.compare("own scrolling", page(f"<div style='position:fixed;inset:0;overflow:auto'><h1>App</h1>{LONG}{end}</div>"), ("font", "p.end", "«End»"))


class Unnoticed(InBrowser):
    """The page looks and works as it does without the test."""

    def test_the_page_looks_the_same(self):
        still = CLEAN.replace("animation: go 9s linear infinite", "")
        self.server.routes["/"] = "text/html", still
        facts = "JSON.stringify([document.documentElement.outerHTML, Object.getOwnPropertyNames(window).length, document.compatMode, scrollY])"
        edge()("Page.navigate", url=f"http://{ME}:{self.server.port}/")
        until(lambda: self.js("document.readyState + location.port") == f"complete{self.server.port}")
        looks, state = self.phone.picture(), self.js(facts)
        self.survey(still)
        self.assertEqual(self.js(facts), state)
        self.assertIsNone(ImageChops.difference(looks, self.phone.picture()).getbbox())

    def test_the_page_works_the_same(self):
        events = ["click", "mousedown", "mouseup", "pointerdown", "pointerup", "touchend", "touchstart"]
        self.show(page(f"""<button style="width:200px;height:200px">Touch</button><script>
            window.first = document.scripts.length; window.log = [];
            for (const type of {events}) addEventListener(type, () => log.push(type));
            addEventListener("error", e => log.push(e.message));</script>"""))
        self.assertEqual(self.js("log"), [])  # not even the touch that finds out where the page lies
        self.assertEqual(self.js("first"), 1)
        self.assertEqual(self.visit.tap("button"), "")
        self.assertEqual(sorted(self.js("log")), events)
        self.assertEqual(self.js("[console.error, fetch, alert].map(f => f.name + /native code/.test(f)).join()"), "errortrue,fetchtrue,alerttrue")
        self.assertEqual(self.js("fetch('/about').then(r => r.text())"), FILES["/about"][1])
        self.assertEqual(self.js("fetch('http://192.0.2.1/').catch(e => e.name)"), "TypeError")
        self.assertEqual(self.js("fetch().catch(e => e.name)"), "TypeError")
        self.assertEqual(self.js("""new Promise(done => {
            const x = new XMLHttpRequest(); x.open("GET", "/about"); x.onload = () => done(x.status); x.send() })"""), 200)

    def test_pages_that_replace_what_the_script_uses(self):
        names = ["fetch", "WebSocket", "JSON", "Promise", "setTimeout", "requestAnimationFrame", "Map", "Set", "Proxy", "Reflect", "performance"]
        found = self.found(page("<p class=tiny style='font-size:8px'>Hi</p>"
                                f"<script>for (const n of {names}) window[n] = null; console.error = () => 0; console = null</script>"))
        self.assertEqual([f[:2] for f in found], [("font", "p.tiny")])

    def test_strict_policies(self):
        body = "<p class=tiny style='font-size:8px'>Hi</p><script>document.body.innerHTML = 'inline scripts are not allowed'</script>"
        for name, fields, head in (
            ("head", {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}, ""),
            ("page", {}, "<meta http-equiv='Content-Security-Policy' content=\"upgrade-insecure-requests; default-src 'none'; style-src 'unsafe-inline'\">"),
        ):
            with self.subTest(name):
                found = self.found(page(body, head), **fields)
                self.assertEqual([f[:2] for f in found], [("font", "p.tiny"), ("error", "")])
                self.assertIn("Content-Security-Policy blocks inline", found[1][2])

    def test_a_page_whose_parts_come_late(self):
        async def build(request, reader, writer):
            await asyncio.sleep(6.5)
            writer.write(answer("200 OK", {"Content-Type": "text/javascript"}, b"document.body.append('Built')"))

        self.server.routes["/app.js"] = build
        self.show(page("<script type=module src=/app.js></script>"))
        self.assertEqual(self.js("document.body.innerText"), "Built")

    def test_a_page_that_never_rests(self):
        begin = time.monotonic()
        found = self.found(page("""<p id=clock>0</p><p class=tiny style='font-size:8px'>Hi</p><script>setInterval(() => { clock.textContent = Date.now() }, 20);
            console.error("x"); setInterval(() => console.error("tick", Math.random()), 10)</script>"""))
        self.assertEqual({f[0] for f in found}, {"font", "error"})
        self.assertLessEqual(len(found), 51)
        self.assertLess(time.monotonic() - begin, site.LOADING)  # it takes 6 s

    def test_a_page_of_many_screens_is_measured_in_part(self):
        report = self.survey(page("<p style='height:700px'>x</p>" * 60 + "<p class=tiny style='font-size:8px'>End</p>"))
        self.assertTrue(report["part"])
        report = self.survey(page("<b>x</b> " * 4000))
        self.assertTrue(report["part"])


class Touches(InBrowser):
    """The page tells where everything is, to a fraction of a point, also after zooming and scrolling."""

    SPOTS = "".join(f"<button id=b{i} style='position:absolute;left:{x}px;top:{y}px;width:90px;height:50px;border:0;"
                    f"background:rgb({i * 40},0,99)'>B{i}</button>" for i, (x, y) in enumerate(((10, 10), (300, 200), (150, 640), (20, 1500))))

    def colors(self):
        shot = self.phone.picture()
        for e in self.visit.elements():
            self.assertEqual((e.kind, e.state), ("button", ""))
            x, y = ((v + size / 2 - 3) * SCREEN[0] / WIDTH for v, size in ((e.x, e.w), (e.y, e.h)))  # the corner, where no letter is
            self.assertEqual(shot.getpixel((round(x), round(y))), (int(e.text[1:]) * 40, 0, 99))
            yield e.text, e.n

    def test_buttons_in_the_picture(self):
        self.show(page(self.SPOTS + "<p style='height:2000px'>"))
        self.assertEqual(list(self.colors()), [("B0", 1), ("B1", 2), ("B2", 3)])
        first = self.visit.elements()[0]
        for value, want in ((first.x, 55), (first.y, TOP + 35), (first.w, 90), (first.h, 50)):
            self.assertAlmostEqual(value, want * WIDTH / SCREEN[0], delta=0.1)
        self.js("scrollTo(0, 1200)")
        self.assertEqual(list(self.colors()), [("B3", 1)])
        self.js("scrollTo(0, 0)")
        edge()("Emulation.setPageScaleFactor", pageScaleFactor=1.6)
        self.addCleanup(edge(), "Emulation.setPageScaleFactor", pageScaleFactor=1)
        self.assertEqual([text for text, _ in self.colors()], ["B0"])
        self.assertEqual(self.visit.tap("#b1"), "")  # it has to be moved into the picture first

    def test_what_the_elements_are(self):
        self.show(page("""<label><input type=checkbox checked> News</label> <input type=radio aria-label=Red> <a href=/about aria-current=page>About</a>
            <input placeholder=Name> <button><img src=/pic.png alt=Cart width=30 height=30></button>
            <div role=switch aria-checked=true aria-label=Wi-Fi style='width:40px;height:40px'></div>
            <textarea aria-label=Note></textarea> <button style='visibility:hidden'>Hidden</button> <input type=submit value=Send>"""))
        self.assertEqual([(e.kind, e.text, e.state) for e in self.visit.elements()], [
            ("switch", "News", "on"), ("switch", "Red", "off"), ("button", "About", "selected"), ("field", "Name", ""), ("button", "Cart", ""),
            ("switch", "Wi-Fi", "on"), ("field", "Note", ""), ("button", "Send", "")])

    def test_a_touch_that_would_miss_has_no_effect(self):
        self.show(page("<button id=pay onclick='window.hit = 1'>Pay</button> <button id=other onclick='window.wrong = 1'>Other</button><p id=gone>x</p>"
                       "<div id=over style='position:fixed;inset:100px 0 0;z-index:1;background:#eee' onclick='window.wrong = 1'>Banner</div>"
                       "<button id=under style='position:absolute;top:300px'>Under</button>"))
        self.assertEqual(self.visit.tap("#nothing"), "it is not there")
        self.assertEqual(self.visit.tap("#under"), "something lies over it")
        cover = "Object.assign(document.querySelector('#over').style, {inset: '0'})"
        self.phone.before["tap"] = lambda step: self.js(cover)  # a banner slides over the button in the last moment
        self.assertEqual(self.visit.tap("#pay"), "something lies over it")  # known after the second look
        self.phone.before.clear()
        self.js("over.style.display = 'none'; pay.style.cssText = 'position:absolute;left:-90px;width:60px'")
        self.assertEqual(self.visit.tap("#pay"), "it lies outside the screen")
        self.js("pay.style.cssText = ''")
        self.phone.before["tap"] = lambda step: self.js("pay.style.cssText = `position:absolute;left:${window.x = 300 - (window.x || 0)}px;top:300px`")
        self.assertEqual(self.visit.tap("#pay"), "the touch reaches html instead")  # it runs away
        self.phone.before.clear()
        self.assertIsNone(self.js("window.wrong"))
        self.js("pay.style.cssText = ''")
        with patch.object(site, "PATIENCE", 0.3), patch.object(self.phone, "touch"):
            self.assertEqual(self.visit.tap("#pay"), "the page does not feel the touch")
        self.assertIsNone(self.js("window.hit"))
        self.assertEqual(self.visit.tap("#pay"), "")
        self.assertEqual(self.js("window.hit"), 1)

    def test_the_first_touch_meets_a_blank_page(self):
        """Over «Buy», a person would be asked whether the touch is allowed."""
        self.show(page("<button onclick='window.hit = 1' style='position:fixed;inset:0;background:#f00'>Buy</button>"))
        seen = []

        def look():
            return len(self.phone.picture().crop((0, TOP, SCREEN[0], TOP + 700)).getcolors(1 << 20))

        self.phone.before["tap"] = lambda step: seen.append(look())
        self.assertTrue(self.visit.open())
        self.assertEqual(seen, [1])
        self.assertGreater(look(), 1)
        self.assertIsNone(self.js("window.hit"))

    def test_the_first_touch_may_get_lost(self):
        self.show(page("<p>Hi</p>"))
        real, places = self.phone.touch, []

        def touch(x, y):
            places.append((x, y))
            if len(places) > 1:
                site.PATIENCE = 30
                real(x, y)

        with patch.object(site, "PATIENCE", 0.3), patch.object(self.phone, "touch", touch):
            self.assertTrue(self.visit.open())
        self.assertEqual(len(places), 2)

    def test_a_page_that_moves_to_the_next_one_at_a_touch(self):
        self.show(page("<a href=/about>About</a>"))
        self.door.load(lambda: self.assertEqual(self.visit.tap("a"), ""))
        self.assertEqual(self.door.ask("view")["title"], "About")
        self.door.load(lambda: self.js("history.back()"))
        self.assertEqual(self.door.ask("view")["title"], "Test")


class Checks(InBrowser):
    """The whole test, as the human or an agent starts it."""

    BROKEN = page("""<header><nav><a href="/about">About</a> <a href="/gone">Gone</a></nav></header>
        <main><h1>Shop</h1><table class="prices" style="width:612px"><tr><td>One</td><td>Two</td></tr></table>
        <form action="/order" method="post"><label>Email <input name="email" type="email" style="font-size:13px"></label><button>Send</button></form>
        <p class="low" style="height:12px;overflow:hidden">Cut because the box is far too low for this text, which needs several lines on a phone.</p>
        <img src="/none.png" alt="x" width="100" height="50"><p style="height:900px">long</p><p class="last">The last words</p></main>
        <footer style="position:absolute;bottom:0;left:0;right:0;height:80px;background:#ddd;color:#111">Footer</footer>
        <script>fetch("http://localhost:3999/api").catch(() => 0); undefinedFunction();</script>""",
        """<style>body { margin: 0; position: relative }
        @media (prefers-color-scheme: dark) { body { background: #111; color: #222 } a { color: #9cf } }</style>""")
    REPAIRS = (("width:612px", "width:100%"), ("font-size:13px", "font-size:16px"), ("height:12px;overflow:hidden", ""), ("/none.png", "/pic.png"),
               ("/gone", "/news"), ("position:absolute", "position:static"), ('"http://localhost:3999/api"', '"/about"'), (" undefinedFunction();", ""),
               ("color: #222", "color: #eee"))
    MENU = """<header><button aria-label="Menu" style="width:44px;height:44px" {how}>☰</button><nav{state}><a href="/about">About</a> <a href="/news">News</a>
        <a href="/logout">Log out</a></nav></header><p>Hi</p>"""

    def test_errors_are_found_repaired_and_gone(self):
        before = self.check(self.BROKEN)
        self.assertEqual({(f.kind, f.selector, f.scheme) for f in before.items}, {
            ("error", "", "light"), ("request", "", "light"), ("wide", "table.prices", "light"), ("covered", "footer", "light"), ("cut", "p.low", "light"),
            ("zoom", 'input[name="email"]', "light"), ("image", 'img[src="/none.png"]', "light"), ("link", 'a[href="/gone"]', "light"),
            *(("contrast", at, "dark") for at in ("h1", "tr > td:nth-of-type(1)", "label", "p.low", "main > p:nth-of-type(2)"))}, before.text())
        for words in ("On the iPhone, http://localhost:3999 is the iPhone itself", "the page grew by", "«Gone»: the address does not lead to a page",
                      "/none.png did not load (status 404)"):
            self.assertIn(words, before.text())
        self.assertEqual((before.tested, before.dark, before.size), (site.CHECKS, "yes", (428, 745)))
        self.assertGreater(before.picture().height, 1000)
        repaired = self.BROKEN
        for wrong, right in self.REPAIRS:
            self.assertIn(wrong, repaired)
            repaired = repaired.replace(wrong, right)
        after = self.check(repaired)
        self.assertEqual(after.items, (), after.text())
        result = compare(before, after)
        self.assertEqual((len(result.fixed), result.new, result.left, result.untested), (len(before.items), (), (), ()))
        self.assertIn("form ok (was: zooms in)", result.text)
        self.assertFalse(any(r.method == "POST" for r in self.server.requests))  # nothing has been sent
        self.assertNotIn(ME, before.text() + result.text)  # the report speaks of the addresses that the developer knows

    def test_a_website_without_errors(self):
        said = []
        with patch.object(site, "LINKS", 2):
            found = self.check(CLEAN, say=said.append, language="de")
        self.assertEqual(found.items, (), found.text())
        self.assertEqual(found.verdicts(), dict.fromkeys(("header", "navigation", "content", "form", "footer", "scripts", "dark mode"), "ok"))
        self.assertEqual((found.tested, found.dark), (site.CHECKS, "yes"))
        self.assertIn("Links tried: 2", found.notes)
        self.assertIn("Fields filled in: 5 of 6. Nothing was sent, the test never presses the button of a form.", found.notes)
        self.assertEqual(said, ["öffnet die Website", "misst die Seite", "öffnet das Menü", "folgt «About us»", "folgt «News»",
                                "füllt «Name» aus", "füllt «Email» aus", "füllt «Note» aus", "füllt «Send me the news» aus", "füllt «Fast» aus",
                                "wechselt in den Dunkelmodus"])
        self.assertIsNone(found.picture())
        self.assertFalse(any(r.method == "POST" for r in self.server.requests))

    def items(self, found):
        return [(f.kind, f.selector, f.detail) for f in found.items]

    def test_links(self):
        async def leave(request, reader, writer):
            writer.write(answer("302 Found", {"Location": "https://login.example/"}))

        self.server.routes |= {"/login": leave, "/lost": says(answer("404 Not Found", HTML, page("<h1>Lost</h1>").encode())),
                               "/wide": ("text/html", page("<h1>Wide</h1><img src=/pic.png alt=x width=500 height=250>")),
                               "/export": ("application/zip", b"PK")}
        links = "".join(f"<p style='margin:30px 0'><a {a}>{text}</a></p>" for a, text in (
            ("href=/wide", "Wide"), ("href=/lost", "Lost"), ("href=/pic.png", "Picture"), ("href=/login", "Sign in"),
            ("href=/dead onclick='return false'", "Dead"), ("href=/export", "Export"),
            ("href=/app onclick='history.pushState(0, 0, this.href); document.body.textContent = `App`; return false'", "App"),
            ("href=/news style='pointer-events:none'", "Covered"), ("href=#/tab", "Second tab"),
            ("href=/more aria-haspopup=true onclick='return false'", "More"),
            ("href=/logout", "Log out"), ("href=https://example.com/", "Elsewhere"), ("href=/a.zip download", "File"), ("href=mailto:a@example.com", "Mail"),
            ("href=#top", "Back to the top"), ("href=/about target=_blank", "New window")))
        app = "<script>onhashchange = () => document.body.innerHTML = '<p style=\"font-size:8px\">Tab</p>'</script>"
        with patch.object(site, "LINKS", 10):
            found = self.check(page(links + app), checks=("navigation",))
        self.assertEqual(self.items(found), [
            ("wide", 'img[src="/pic.png"]', "reaches 80 px beyond the right edge, the screen is 428 px wide"),
            ("touch", 'a[href="/dead"]', "a tap on «Dead» changes nothing"),
            ("touch", 'a[href="/news"]', "«Covered» cannot be tapped: something lies over it"),
            ("link", 'a[href="/lost"]', "«Lost» leads to /lost: status 404"),
            ("link", 'a[href="/pic.png"]', "«Picture»: the address does not lead to a page, but to image/png (status 200)"),
            ("link", 'a[href="/export"]', "«Export»: the address does not lead to a page, but to application/zip (status 200)"),
            ("font", "p", "8 px: «Tab»")])
        self.assertEqual([f.page for f in found.items], ["/wide", "/", "/", "/", "/", "/", "/#/tab"])
        self.assertIn("Links tried: 9", found.notes)
        self.assertIn("Not followed: «Sign in», the website leads to another address, https://login.example/", found.notes)
        self.assertEqual((found.tested, found.dark), (("layout", "navigation"), ""))
        self.assertFalse({"/logout", "/a.zip"} & {r.path for r in self.server.requests})

    def test_a_development_server_that_builds_a_page_only_when_it_is_wanted(self):
        async def build(request, reader, writer):
            await asyncio.sleep(5)
            writer.write(answer("200 OK", HTML, page("<h1>Built</h1>").encode()))

        self.server.routes |= {"/built": build, "/data": build}
        link = "<p style='margin:30px 0'><a href='/{0}' onclick='{1}'>Go to /{0}</a></p>"
        app = "fetch(`/data`).then(() => history.pushState(0, 0, `/app`)); return false"
        with patch.object(site, "REACTION", 4.0):
            found = self.check(page(link.format("built", "") + link.format("app", app)), checks=("navigation",))
        self.assertEqual((found.items, found.notes), ((), ("Links tried: 2",)), found.text())

    def test_a_request_without_an_answer_does_not_hold_up_the_test(self):
        async def wait(request, reader, writer):
            await asyncio.sleep(300)

        self.server.routes["/count"] = wait
        html = page("<a href=/x onclick='return false' style='display:block;padding:20px'>Dead</a><script>navigator.sendBeacon('/count')</script>")
        begin = time.monotonic()
        with patch.object(site, "REACTION", 0.5):
            found = self.check(html, checks=("navigation",))
        self.assertEqual(self.items(found), [("touch", 'a[href="/x"]', "a tap on «Dead» changes nothing")])
        self.assertLess(time.monotonic() - begin, 3 * site.LOADING)  # it takes 3 s

    def test_what_has_gone_when_its_turn_comes(self):
        def remove(text):
            if text != "opens the website" and text != "measures the page":
                self.js("document.querySelectorAll('button, input').forEach(e => e.remove())")

        found = self.check(page(self.MENU.format(how="", state=" hidden") + "<input id=q aria-label=Name style='font-size:16px'>"),
                           checks=("navigation", "forms"), say=remove)
        self.assertEqual(self.items(found), [("touch", "button", "the menu button cannot be tapped: it is not there"),
                                             ("touch", "#q", "«Name» cannot be tapped: it is not there")])
        self.assertEqual(found.tested, ("layout", "navigation", "forms"))

    def test_the_menu_of_a_small_screen(self):
        def menu(how, state=" hidden"):
            return page(self.MENU.format(how=how, state=state))

        opens, none = "onclick='document.querySelector(`nav`).hidden = false'", "The page has no visible link to another page of the website."
        with patch.object(site, "LINKS", 1):
            for name, html, want, tried in (
                ("works", menu(opens), [], "Links tried: 1"),
                ("does nothing", menu(""), [("touch", "button", "a tap on the menu button does not show the navigation")], none),
                ("lies under something", menu(opens) + "<div style='position:fixed;inset:0;opacity:0'></div>",
                 [("covered", "div", "hides «Menu» (button) wherever the page is scrolled to")], none),
                ("too small inside", menu(opens).replace(">About", " style='font-size:8px'>About"),
                 [("font", 'a[href="/about"]', "8 px: «About»")], "Links tried: 1"),
                ("is open anyway", menu(opens, ""), [], "Links tried: 1"),
            ):
                with self.subTest(name):
                    found = self.check(html, checks=("navigation",))
                    self.assertEqual(self.items(found), want, found.text())
                    self.assertIn(tried, found.notes)

    def test_fields(self):
        body = """<form action="/order" method="post" style="display:grid;gap:30px;font-size:16px">
            <input id="full" value="12345" maxlength="5"> <input id="short" maxlength="3"> <input id="fixed" readonly value="x"> <input id="off" disabled>
            <input id="deaf" onbeforeinput="event.preventDefault()"> <input id="shy" onfocus="this.blur()">
            <input type="date" id="date"> <input type="password" id="secret">
            <span><input type="checkbox" id="dead" onclick="return false"> <input type="checkbox" id="works"></span> <input type="hidden" name="h">
            <div style="position:relative"><input id="under"><div style="position:absolute;inset:0"></div></div><button>Send</button></form>
            <input type="checkbox" id="outside" onclick="window.sent = 1">"""
        typed = []
        self.phone.before["type"] = lambda step: typed.append(step.text)
        found = self.check(page(body, "<style>input { font-size: 16px; min-width: 24px; min-height: 24px }</style>"), checks=("forms",))
        self.assertEqual(self.items(found), [
            ("covered", "div > div", "hides (#under) wherever the page is scrolled to"),
            ("touch", "#deaf", "the field does not take what is typed"),
            ("touch", "#shy", "a tap does not put the cursor into the field"),
            ("touch", "#dead", "a tap does not switch the field")])
        self.assertEqual(typed, ["Tes", "Test"])
        self.assertEqual(self.js("[full.value, short.value, works.checked, window.sent].join()"), "12345,Tes,true,")
        self.assertIn("Fields not tried, because iOS opens something of its own for them or they may act at once: #date, #secret, #outside", found.notes)
        self.assertFalse(any(r.method == "POST" for r in self.server.requests))

    def test_dark_mode(self):
        dark = "<style>@media (prefers-color-scheme: dark) { body { background: #000; color: #fff } .bad { color: #333 } }</style>"
        body = "<p>Fine</p><p class=bad>Not fine</p>"
        for name, html, state, want in (
            ("offered", page(body, dark), "hard to read", [("contrast", "p.bad", "«Not fine» has a contrast of 1.7")]),
            ("by a class", page(body.replace("bad", "good"), "<style>.dark { background: #000; color: #fff }</style><script>if (matchMedia("
                                "'(prefers-color-scheme: dark)').matches) document.documentElement.className = 'dark'</script>"), "ok", []),
            ("not offered", page(body), "not offered, the page stays the same", []),
        ):
            with self.subTest(name):
                found = self.check(html, checks=("dark",))
                self.assertEqual((found.verdicts()["dark mode"], self.items(found)), (state, want))
        self.assertEqual({(s.scheme, s.page) for s in found.shots}, {("light", "/"), ("dark", "/")})

    def test_style_sheets_that_come_later_are_dark_too(self):
        self.server.routes["/a.css"] = "text/css", """@import '/b.css';
            @supports (color: red) { @media (prefers-color-scheme:dark) { h1 { color: rgb(1, 2, 3) } } }"""
        self.server.routes["/b.css"] = "text/css", "@media screen and (prefers-color-scheme: dark) { p { color: rgb(1, 2, 3) } }"
        self.show(page("""<h1>Hi</h1><p>Text</p><section>Shadow</section><i>Late</i>
            <picture><source media="(prefers-color-scheme: dark)" srcset=/pic.svg><img src=/pic.png alt=x></picture><script>
            const dark = "@media (prefers-color-scheme: dark)", ink = "{ color: rgb(1, 2, 3) }";
            document.head.insertAdjacentHTML("beforeend", "<link rel=stylesheet href=/a.css>");
            document.querySelector("section").attachShadow({mode: "open"}).innerHTML = `<style>${dark} { u ${ink} }</style><u>U</u>`;
            document.head.append(Object.assign(document.createElement("style"), {textContent:
                `${dark} { i ${ink} } @media (prefers-color-scheme: light) { i { color: red !important } }`}));</script>""",
            "<meta name=color-scheme content='light dark'>"), scheme="dark")
        self.door.ask("survey")
        self.assertEqual(self.js("""[...document.querySelectorAll("h1,p,i"), document.querySelector("section").shadowRoot.querySelector("u")]
            .map(e => getComputedStyle(e).color).join(" ")"""), " ".join(["rgb(1, 2, 3)"] * 4))
        self.assertEqual(self.js("getComputedStyle(document.documentElement).colorScheme + document.images[0].currentSrc.slice(-8)"), "dark/pic.svg")

    def test_what_was_found_so_far_is_kept_if_something_stops(self):
        html = page("<p class=tiny style='font-size:8px'>Hi</p><a href=/about style='display:block;padding:20px'>About</a><input id=q aria-label=Name>")
        tiny = ("font", "p.tiny", "8 px: «Hi»")

        def leave():
            raise PhoneError("NO_PHONE", "the iPhone has gone")

        def stop():
            self.server.routes = dict.fromkeys(("/", "/about"), says(b""))

        for act, words in ((leave, "NO_PHONE the iPhone has gone"), (stop, "SITE_SILENT the development server gave no proper answer")):
            with self.subTest(words):
                self.phone.steps.clear()
                self.phone.before["tap"] = lambda step, act=act: len(self.phone.steps) > 2 and act()  # opening takes two steps
                found = self.check(html)
                self.assertEqual(found.tested, ("layout",))
                self.assertIn(tiny, self.items(found))
                self.assertIn(f"Stopped at navigation: {words}", found.notes)
        self.phone.before.clear()
        self.server.routes |= FILES
        self.phone.before["type"] = lambda step: leave()
        self.assertIn("Stopped at forms: NO_PHONE the iPhone has gone", self.check(html, checks=("forms",)).notes)
        seen = Image.new("RGB", SCREEN)
        with patch.object(self.phone, "picture", side_effect=[seen, seen, PhoneError("NO_PHONE", "gone with the next page")]):
            self.assertIn("Stopped at navigation: NO_PHONE gone with the next page", self.check(html).notes)

    def test_what_the_person_does_not_allow_is_left_out(self):
        html = page("".join(f"<p style='margin:30px 0'><a href={at}>{at[1:]}</a></p>" for at in ("/about", "/news")) +
                    "<input id=a aria-label=First style='font-size:16px'><input id=b aria-label=Second style='font-size:16px'>")
        touches = []

        def ask(step):
            touches.append(step)
            if len(touches) in (2, 4):  # the first is the test touch
                raise PhoneError("REFUSED", "the person said no")

        self.phone.before["tap"] = ask
        found = self.check(html, checks=("navigation", "forms"))
        self.assertEqual((found.items, found.tested), ((), ("layout", "navigation", "forms")), found.text())
        for name in ("about", "First"):
            self.assertIn(f"Not tried: «{name}». REFUSED the person said no", found.notes)
        self.assertEqual(len(touches), 5)
        self.assertEqual(self.js("a.value + b.value"), "Test")

    def test_a_tap_that_became_a_long_press_is_repeated(self):
        """At the first try the page feels the finger, but no click comes."""
        html = page("""<a href=/about style='display:block;padding:20px'>About</a><form><input type=checkbox id=q style='width:30px;height:30px'></form>
            <script>addEventListener('click', e => {
                if (!e.target.felt) { e.target.felt = 1; e.stopImmediatePropagation(); e.preventDefault() }
            }, true)</script>""")
        with patch.object(site, "REACTION", 2.0):
            found = self.check(html, checks=("navigation", "forms"))
        self.assertEqual((found.items, found.tested), ((), ("layout", "navigation", "forms")), found.text())

    def test_a_part_that_stops_does_not_end_the_test(self):
        html = page("<a href=/about style='display:block;padding:20px'>About</a><input id=q aria-label=Name>")
        failed = []

        def break_once(step):
            if len(self.phone.steps) > 2 and not failed:
                failed.append(step)
                raise PhoneError("SITE_SILENT", "the page does not answer")

        self.phone.before["tap"] = break_once
        found = self.check(html)
        self.assertEqual(found.tested, ("layout", "forms", "dark"))
        self.assertIn("Stopped at navigation: SITE_SILENT the page does not answer", found.notes)

    def test_a_touch_that_does_not_arrive(self):
        with patch.object(site, "PATIENCE", 0.2), patch.object(self.phone, "touch"):
            found = self.check(page("<h1>Hi</h1>"), checks=("layout", "forms", "dark"))
        self.assertEqual((found.tested, found.items), (("layout", "dark"), ()))
        self.assertIn("Not tested: forms. The page did not feel the test touch. Does something lie over Safari?", found.notes)
        self.assertIsNone(found.shots[0].corner)

    def test_what_a_report_adds(self):
        script = "<script>console.error('crypto.randomUUID is not a function')</script>"
        found = self.check(page("<p style='height:700px'>x</p>" * 60 + script), checks=())
        self.assertIn("Too long, only the beginning was measured: /", found.notes)
        self.assertEqual([f.kind for f in found.items], ["error"])
        self.assertIn("This may be missing only here, because the test runs without https", found.items[0].detail)
        self.assertEqual((found.tested, len(found.shots)), (("layout",), site.SCREENS))

    def test_which_website(self):
        with self.assertRaises(PhoneError) as e:
            check(self.server.url, self.phone, checks=("layuot",))
        self.assertEqual((e.exception.code, self.phone.steps), ("BAD_STEP", []))
        one = site.Server(self.server.url, "Shop", "node.exe")
        for found, code, words in (([], "NO_SITE", "no development server runs"), ([one, one], "SEVERAL_SITES", f"{one.url} «Shop» (node.exe); ")):
            with self.subTest(code), patch.object(site, "servers", return_value=found):
                with self.assertRaises(PhoneError) as e:
                    check("", self.phone)
                self.assertEqual(e.exception.code, code)
                self.assertIn(words, e.exception.detail)
        self.server.routes["/"] = "text/html", page("<h1>Hi</h1>")
        with patch.object(site, "servers", return_value=[one]):
            found = check("", self.phone, checks=("forms",), lan=ME)
        self.assertEqual((found.url, found.items, found.notes), (self.server.url + "/", (), ()))

    def test_the_iphone_never_comes(self):
        self.server.routes["/"] = "text/html", page("<h1>Hi</h1>")
        with patch.object(site, "LOADING", 0.2), patch.object(self.phone, "do"), self.assertRaises(PhoneError) as e:
            check(self.server.url, self.phone, lan=ME)
        self.assertEqual(e.exception.code, "SITE_NOT_REACHED")


if __name__ == "__main__":
    unittest.main()
