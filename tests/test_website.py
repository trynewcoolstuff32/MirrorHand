# SPDX-License-Identifier: FSL-1.1-MIT
"""The website: both languages alike, every target exists, nothing comes from another server, everything can be read."""

import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rules

SITE = ROOT / "website"
PAGES = {"en": SITE / "index.html", "de": SITE / "de/index.html"}
STYLES = SITE / "style.css", SITE / "scene.css"
PROJECT = "https://github.com/trynewcoolstuff32/MirrorHand"
ADDRESS = "https://trynewcoolstuff32.github.io/MirrorHand/"
EMPTY = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
MOST = 500_000  # bytes for a page with everything it loads
# MirrorHand is source available, and nobody can know whether somebody else was earlier or does the same.
FORBIDDEN = {
    "en": r"open[- ]source|\bfirst\b|\b(the|our) only\b|\bonly one\b|\bunique\b|revolution\w*|\bbest\b|\bperfectly\b|\bmagic\w*|\binstant(ly)?\b",
    "de": r"open[- ]source|quelloffen|\berst(e[nrsm]?|mals|malig\w*)\b|\beinzig\w*|revolution\w*|\bbeste[nrsm]?\b|\bperfekt\w*|nahtlos\w*|mühelos\w*"
          r"|kinderleicht|bahnbrechend\w*|blitzschnell|ß",
}


class Page(HTMLParser):
    """The elements of a page with their attributes and what stands above them, and every text that a person sees or hears."""

    def __init__(self, path):
        super().__init__()
        self.path, self.elements, self.texts, self.open = path, [], [], []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.elements.append((tag, attrs, list(self.open)))
        self.texts += [attrs[a] for a in ("alt", "aria-label", "title") if attrs.get(a)]
        if attrs.get("name") == "description" or attrs.get("property") in ("og:title", "og:description", "og:image:alt"):
            self.texts.append(attrs["content"])
        if tag not in EMPTY and tag not in ("path", "circle", "rect", "ellipse", "use"):
            self.open.append((tag, attrs))

    def handle_endtag(self, tag):
        if tag not in ("path", "circle", "rect", "ellipse", "use"):
            assert self.open.pop()[0] == tag, f"{self.path.name}: </{tag}> closes something else"

    def handle_data(self, data):
        if data.strip():
            self.texts.append(" ".join(data.split()))

    def all(self, tag):
        return [(attrs, above) for name, attrs, above in self.elements if name == tag]

    def ids(self):
        return [attrs["id"] for _, attrs, _ in self.elements if "id" in attrs]


def luminance(colour):
    parts = [int(colour[i: i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= .04045 else ((p + .055) / 1.055) ** 2.4 for p in parts)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + .05) / (dark + .05)


def colours(css, selector):
    """{name: (light, dark)} of the colours that one block defines."""
    block = re.search(rf"^{re.escape(selector)} {{(.*?)}}", css, re.S | re.M)[1]
    found = {m[1]: (m[2], m[3]) for m in re.finditer(r"--([\w-]+): light-dark\((#\w{6}), (#\w{6})\)", block)}
    return found | {m[1]: (m[2], m[2]) for m in re.finditer(r"--([\w-]+): (#\w{6});", block)}


class Website(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {language: Page(path) for language, path in PAGES.items()}
        cls.css = {path: path.read_text(encoding="utf-8") for path in STYLES}

    def test_nothing_comes_from_another_server(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                for tag, attrs, _ in page.elements:
                    self.assertNotIn(tag, ("script", "iframe", "object", "embed", "form", "base", "style"))
                    self.assertFalse([a for a in attrs if a.startswith("on") or a in ("ping", "style", "action")], attrs)
                    for name in ("src", "srcset", "href", "poster", "data", "xlink:href"):
                        target = attrs.get(name, "")
                        if tag == "a" and name == "href" and "://" in target:
                            self.assertRegex(target, rf"^{re.escape(PROJECT)}(/|$)")
                        elif (tag, name) == ("link", "href") and attrs["rel"] in ("canonical", "alternate"):  # for search engines, never loaded
                            self.assertTrue(target.startswith(ADDRESS), target)
                        else:
                            self.assertNotRegex(target, r"^\s*(\w+:|//)", f"<{tag}> loads {target}")
                for attrs, _ in page.all("meta"):  # a browser does not load these, but whoever shows a preview of the page does
                    if "://" in attrs.get("content", ""):
                        self.assertTrue(attrs["content"].startswith(ADDRESS))
                        target = SITE / attrs["content"].removeprefix(ADDRESS)
                        self.assertTrue(target.exists(), target)
        for path in (*STYLES, *SITE.rglob("*.svg")):
            text = path.read_text(encoding="utf-8").replace('xmlns="http://www.w3.org/2000/svg"', "")
            self.assertNotRegex(text, r"@import|https?:|url\([\"']?(//|data:)|<script|<foreignObject", path.name)

    def test_every_target_exists(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                for tag, attrs, _ in page.elements:
                    for name in ("href", "src", "srcset"):
                        if not (target := attrs.get(name)):
                            continue
                        if target.startswith(PROJECT + "/blob/main/"):
                            self.assertTrue((ROOT / target.removeprefix(PROJECT + "/blob/main/")).is_file(), target)
                        elif target.startswith(ADDRESS):
                            self.assertTrue((SITE / target.removeprefix(ADDRESS) / "index.html").is_file(), target)
                        elif "://" not in target:
                            self.assertFalse(target.startswith("/"), f"{target}: the site lives in a folder")
                            parts = urlsplit(target)
                            file = (page.path.parent / parts.path).resolve() if parts.path else page.path
                            self.assertTrue(file.is_file(), f"{target}: names the file, so that the page also works from a folder on the PC")
                            if parts.fragment:
                                self.assertIn(parts.fragment, page.ids() if file == page.path else Page(file).ids(), f"<{tag}> {target}")
                ids = page.ids()
                self.assertEqual(len(ids), len(set(ids)), "an id is there twice")
        for path, css in self.css.items():
            for target in re.findall(r"url\([\"']?([^\"')]+)", css):
                self.assertTrue((path.parent / target).is_file(), target)

    def test_both_languages_have_the_same_parts(self):
        def shape(page):
            return [(tag, attrs.get("class"), attrs.get("id"), attrs.get("d")) for tag, attrs, _ in page.elements]
        self.maxDiff = None
        self.assertEqual(shape(self.pages["en"]), shape(self.pages["de"]))
        sections = [attrs["id"] for attrs, _ in self.pages["en"].all("section")]
        self.assertEqual(sections, ["start", "yourself", "ai", "install", "setup", "safety", "limits", "measured", "developers", "questions"])
        code = [[t for t in page.texts if "curl.exe" in t] for page in self.pages.values()]
        self.assertEqual((code[0], len(code[0])), (code[1], 1))

    def test_each_page_names_its_language_and_leads_to_the_other_one(self):
        for language, other, way in (("en", "de", "de/index.html"), ("de", "en", "../index.html")):
            page = self.pages[language]
            self.assertTrue(page.all("html")[0][0]["lang"].startswith(language))
            self.assertEqual({a["href"] for a, _ in page.all("a") if a.get("hreflang") == other and a.get("lang") == other}, {way})
            links = {a.get("hreflang", a["rel"]): a["href"].removeprefix(ADDRESS) for a, _ in page.all("link") if a["rel"] in ("canonical", "alternate")}
            self.assertEqual(links, {"canonical": "" if language == "en" else "de/", "en": "", "de": "de/", "x-default": ""})

    def test_the_order_of_headings_landmarks_and_names(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                levels = [int(tag[1]) for tag, _, _ in page.elements if re.fullmatch("h[1-6]", tag)]
                self.assertEqual((levels[0], levels.count(1)), (1, 1))
                self.assertTrue(all(b <= a + 1 for a, b in zip(levels, levels[1:], strict=False)), levels)
                self.assertEqual([len(page.all(tag)) for tag in ("header", "main", "footer")], [1, 1, 1])
                sections = [attrs for attrs, _ in page.all("section")]
                heads = [part["id"] for level in ("h1", "h2") for _, above in page.all(level) for tag, part in above if tag == "section"]
                self.assertEqual(sorted(heads), sorted(attrs["id"] for attrs in sections), "one large heading in each section")
                self.assertFalse([a["id"] for a in sections if a.keys() & {"aria-label", "aria-labelledby"}], "headings lead there, not ten more landmarks")
                self.assertEqual(len(page.all("caption")), len(page.all("table")))
                self.assertTrue(all(attrs.get("aria-label") for attrs, _ in page.all("nav")))
                self.assertTrue(all(attrs.get("alt") for attrs, _ in page.all("img")))
                for attrs, above in page.all("svg"):
                    self.assertTrue(any(a.get("aria-hidden") == "true" for _, a in [*above, ("svg", attrs)]), attrs)
                drawn = [attrs for _, attrs, above in page.elements if above and above[-1][1].get("role") == "img"]
                self.assertEqual({attrs.get("aria-hidden") for attrs in drawn}, {"true"}, "one hears the description, not every word in the drawing")
                for attrs, _ in page.all("pre"):
                    self.assertEqual((attrs.get("role"), attrs.get("tabindex"), bool(attrs.get("aria-label"))), ("group", "0", True))

    def test_all_colours_can_be_read(self):
        root = colours(self.css[STYLES[0]], ":root")
        deep = {name: (dark, dark) for name, (_, dark) in root.items()} | colours(self.css[STYLES[0]], ".deep")
        grounds = [(root, "paper"), (root, "tint"), (root, "raised"), (deep, "deep")]
        pairs = [(scheme[text], scheme[ground], 4.5) for scheme, ground in grounds for text in ("ink", "soft", "link")]
        pairs += [(root["mild"], root[ground], 3) for ground in ("paper", "tint")]
        pairs += [(("#FFFFFF", "#FFFFFF"), root[ground], 4.5) for ground in ("button", "pressed")]
        for text, ground, least in pairs:
            for a, b in zip(text, ground, strict=True):
                self.assertGreaterEqual(contrast(a, b), least, f"{a} on {b}")

    def test_no_word_that_promises_too_much(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                for text in page.texts:
                    self.assertNotRegex(text, re.compile(FORBIDDEN[language], re.I))
                    self.assertNotRegex(text, rules.SALES_TALK)
                    self.assertNotRegex(text, rules.EMOJI)
                    self.assertNotRegex(text, "—| – ")

    def test_the_facts_that_must_be_there(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                text = " ".join(page.texts)
                marks = {"en": "MirrorHand is not connected with Apple, Microsoft, Anthropic or OpenAI.",
                         "de": "MirrorHand ist nicht mit Apple, Microsoft, Anthropic oder OpenAI verbunden."}
                for part in (marks[language], "Apple Inc.", "Cisco", "FSL-1.1-MIT", "iPhone 14 Plus", "iOS 26", "GitHub", "0.33", "106"):
                    self.assertIn(part, text)
                steps = [above[-1][1].get("class") for _, above in page.all("li")].count("steps")
                self.assertEqual(steps, 3, "three steps on the iPhone")
                safety = [a["href"] for a, above in page.all("a") if ("section", "safety") in [(tag, b.get("id")) for tag, b in above]]
                self.assertEqual(safety, [PROJECT + "/blob/main/docs/PRIVACY.md"], "how much the questions overlook")

    def test_one_line_switches_the_download(self):
        hidden = re.findall(r"^\.(ready|soon) { display: none !important; }$", self.css[STYLES[0]], re.M)
        self.assertEqual(len(hidden), 1)
        for language, page in self.pages.items():
            with self.subTest(language):
                buttons = {attrs["class"]: attrs["href"] for attrs, _ in page.all("a") if attrs.get("class") in ("button ready", "button soon")}
                self.assertEqual(buttons, {"button ready": PROJECT + "/releases/latest", "button soon": "#install"})
                around = {a.get("class") for _, above in page.all("a") for _, a in above if ("section", "install") in [(t, b.get("id")) for t, b in above]}
                self.assertLessEqual({"ready", "soon"}, around, "the section about the installer changes with the button")

    def test_the_page_is_light(self):
        for language, page in self.pages.items():
            with self.subTest(language):
                files = {page.path, *STYLES}
                for _, attrs, _ in page.elements:
                    files |= {(page.path.parent / attrs[name]).resolve() for name in ("src", "srcset") if attrs.get(name)}
                files |= {(path.parent / target).resolve() for path, css in self.css.items() for target in re.findall(r"url\([\"']?([^\"')]+)", css)}
                files |= {(page.path.parent / attrs["href"]).resolve() for attrs, _ in page.all("link") if attrs["rel"] == "icon"}
                self.assertLess(sum(path.stat().st_size for path in files), MOST)


if __name__ == "__main__":
    unittest.main()
