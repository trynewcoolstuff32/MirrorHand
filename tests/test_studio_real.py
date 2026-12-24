# SPDX-License-Identifier: FSL-1.1-MIT
"""The studio with the real services and a drawn iPhone. What the stand-in of the other tests answers has to be true here as well."""

import sys
import time
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from share_edge import EDGE
from studio_double import OURS
from studio_window import Window

from tests.doctor_double import healthy
from tests.test_backend import Case, until
from tests.test_teach import SETTINGS, WIFI, Person

READY = "document.body.dataset.link === 'open' && !!document.querySelector('.page:not(.old)') && !document.querySelector('.waiting')"
STEPS = "[...document.querySelectorAll('.page li .title')].map((t) => t.innerText)"
HEADING = "document.querySelector('.now h2')?.innerText"


def setUpModule():
    if not EDGE:
        raise unittest.SkipTest("needs Microsoft Edge")
    Together.edge = Window.browser()
    unittest.addModuleCleanup(Together.edge.close)


class Together(Case):
    def begin(self):
        super().begin()
        self.backend._doctor._readers = {name: (lambda value=value: value) for name, value in healthy().items()}  # not what this PC is like
        self.call("PUT /v1/settings", {"language": "en"})
        self.w = Window.open(self.edge)
        self.addCleanup(lambda: self.assertEqual(self.w.leave(), []))
        self.w.go(self.call("POST /v1/studio", {"show": False})["url"])
        self.w.until(READY)

    def visit(self, page):
        self.w.js(f"document.querySelector('.page').classList.add('old'); location.hash = '#/{page}'")
        self.w.until(READY)

    def write(self, *texts):
        """Into the fields of the open sheet."""
        for i, text in enumerate(texts):
            self.w.until(f"((field) => field && (field.focus(), field.select(), true))(document.querySelectorAll('dialog[open] .field')[{i}])")
            self.w.type(text)

    def test_every_page_has_its_service(self):
        self.begin()
        w = self.w
        shown = w.js("[...document.querySelectorAll('.pages a')].map((a) => a.dataset.page)")
        self.assertEqual(shown, w.js("import('./pages.js').then(({ PAGES }) => PAGES.map((page) => page.id))"))
        for page in shown[1:] + shown[:1]:
            self.visit(page)
            for wrong in "Not Part of This Version", "That did not work.":
                self.assertNotIn(wrong, w.text(), page)
        self.assertEqual(w.js("document.querySelector('.phone-chip strong').innerText"), "Test phone")

    def test_from_showing_it_once_to_the_replay(self):
        self.begin()
        w, person = self.w, Person(self.stand)
        self.addCleanup(person.link.close)
        self.visit("skills")
        self.assertEqual(w.js("document.querySelectorAll('[data-row=\"skills.included\"] a.row').length"), len(OURS))
        w.click("Record an Automation")
        w.click("Record")
        w.until("!!document.querySelector('.records')")
        time.sleep(1)  # it begins with Home
        for place, page in (SETTINGS, "Settings"), (WIFI, "Wi-Fi"):
            person.tap(place, page)
            time.sleep(0.7)  # an app shows an empty page at first
        w.click("Done")
        self.write("See the Wi-Fi", "Shows the Wi-Fi")
        w.click("Next")
        w.until(f"location.hash === '#/skills/see-the-wi-fi' && {STEPS}.length > 0")
        self.assertEqual(w.js(STEPS), ["Open “Settings”", "Tap “Wi-Fi”"])
        w.click("Trial Run")
        w.until(f"{HEADING} === '“See the Wi-Fi” Is Saved'", 60)
        self.assertEqual(self.stand.iphone.page, "Wi-Fi")

        w.click("Add Schedule")
        w.click("dialog[open] .button.primary")
        w.until("document.querySelector('.page').innerText.includes('Every Day, 7:00')")
        (plan,) = self.call("GET /v1/schedule")["schedule"]
        self.assertEqual([plan[key] for key in ("skill", "at", "days", "every", "on")], ["see-the-wi-fi", "07:00", [], 0, True])
        w.click(".page .row .switch")
        until(lambda: not self.call("GET /v1/schedule")["schedule"][0]["on"])

        w.click("Edit")
        w.click(".edits li:nth-child(2) .words")
        self.write("Nonsense")
        w.key("Enter")
        w.click("Save")
        w.until("!document.querySelector('.edits')")
        self.assertIn('tap "Nonsense"', self.call("GET /v1/skills/see-the-wi-fi")["text"])
        w.click("Run")
        w.until(f"{HEADING} === 'Stopped at Step 2 of 2'", 60)
        self.assertEqual(w.js("document.querySelector('.now p.which').innerText"), "Tap “Nonsense”")

        self.visit("history")
        w.click(".page a.row")
        w.until(f"location.hash.startsWith('#/history/2') && {READY}")
        w.click("Bug Report")
        self.write("It found nothing")
        w.click("Write Draft")
        w.until("!!document.querySelector('dialog[open] pre')")
        self.assertIn('open "Settings"', w.js("document.querySelector('dialog[open] pre').innerText"))
        w.click("Done")


if __name__ == "__main__":
    unittest.main()
