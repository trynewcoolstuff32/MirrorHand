# SPDX-License-Identifier: FSL-1.1-MIT
"""The pages of the studio for automations and for what has happened, in the same way as test_studio_page.py tests the others."""

import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import test_studio_page as others
from studio_double import OURS
from test_studio_page import READY, WORKS, Case, EveryPage, setUpModule  # noqa: F401

from mirrorhand import api, skills, steps

ROWS = "[...document.querySelectorAll('.page a.row')].map((r) => r.innerText.split('\\n'))"
STEPS = "[...document.querySelectorAll('.page li .title')].map((t) => t.textContent)"
HEADING = "document.querySelector('.now h2')?.innerText"
CAT, NOTE, WIFI = "feed-the-cat", "new-note", "wifi-off"


class Flows(Case):
    def sheet(self, w, press):
        """Opens a sheet and waits until it can be used."""
        w.click(press)
        w.until("!!document.querySelector('dialog[open]')")

    def closed(self, w):
        w.until("!document.querySelector('dialog[open]')")

    def choose(self, w, value, which=0):
        """In a menu of the open sheet."""
        w.js(f"((menu) => {{ menu.value = {json.dumps(value)}; menu.dispatchEvent(new Event('change', {{ bubbles: true }})); }})"
             f"(document.querySelectorAll('dialog[open] select')[{which}])")

    def write(self, w, *texts):
        """Into the fields of the open sheet."""
        for i, text in enumerate(texts):
            w.js(f"((field) => {{ field.focus(); field.select(); }})(document.querySelectorAll('dialog[open] .field')[{i}])")
            w.type(text)

    def act(self, name):
        """The steps in the file of a skill, with the remarks."""
        return self.double.texts[name].split("```act\n")[1].split("\n```")[0].split("\n")


class Automations(Flows):
    def test_the_list(self):
        self.double.texts["broken"] = "# Broken\n"
        self.double.drafts = {NOTE}
        w = self.open("skills")
        rows = w.js(ROWS)
        self.assertEqual([r[:2] for r in rows], [
            ["Feed the Cat", "Gives the cat in the app its evening meal."], ["New Note", "Not saved yet: one trial run is missing"],
            ["Wi-Fi Off", "Turns Wi-Fi off until tomorrow."], ["Broken", "Cannot Run"]])
        self.assertRegex(rows[0][2], "^(Today|Tomorrow), ")  # when it runs by itself
        self.assertEqual([r[2] for r in rows[1:]], ["6 steps", "4 steps", "0 steps"])
        w.click("Wi-Fi Off")
        w.until(f"location.hash === '#/skills/wifi-off' && {READY} && document.querySelector('h1').innerText === 'Wi-Fi Off'")
        self.assertEqual(w.js(STEPS), ["Open “Settings”", "Tap “Wi-Fi”", "Turn off “Wi-Fi”", "Go to the Home Screen"])
        self.visit(w, "skills/feed-the-cat")
        self.assertEqual(w.js(STEPS), ["Open “Cat Feeder”", "Tap “Not now”", "Tap “Evening”", "Tap “Give 40 g”", "Wait for “Done” or “Enjoy your meal”"])
        self.assertEqual(w.js("document.querySelectorAll('.page li')[1].innerText"), "Tap “Not now”\nOnly If It Is There")
        self.visit(w, "skills/gone")
        self.assertIn("This Automation Is No Longer Here", w.text())

    def test_those_that_come_with_mirrorhand(self):
        self.double.included, self.double.checks = OURS, {"mail-inbox": "2026-12-24, iPhone 14 Plus, iOS 26.5", "mail-reply": ""}
        w = self.open("skills")
        self.assertEqual(w.js("[...document.querySelectorAll('.group h2')].map((h) => h.innerText)"), ["Yours", "Included"])
        rows = "[...document.querySelectorAll('[data-row=\"skills.%s\"] a.row')].map((r) => r.innerText.split('\\n'))"
        mine, ours = (w.js(rows % group) for group in ("mine", "included"))
        self.assertEqual(len(ours), len(OURS) - 1)  # the note of the person takes the place of ours
        self.assertEqual([r[0] for r in mine], ["Feed the Cat", "New Note", "Wi-Fi Off"])
        self.assertEqual({r[0]: r[-1] for r in ours if r[0] in ("Inbox", "Reply to a mail")}, {"Inbox": "reads only", "Reply to a mail": "writes"})
        self.assertIn(f"{len(ours) - 1} of {len(ours)} have not been checked on an iPhone yet.", w.text())
        for page, said in (("mail-inbox", "Included · reads only · Checked: 2026-12-24, iPhone 14 Plus, iOS 26.5"),
                           ("mail-reply", "Included · writes · Not checked on an iPhone yet.")):
            self.visit(w, f"skills/{page}")
            self.assertEqual(w.js("document.querySelector('.origin').innerText"), said)
            self.assertNotIn("Delete Automation", w.text())
        self.visit(w, "skills/wifi-off")
        self.assertFalse(w.js("document.querySelector('.origin').checkVisibility()"))
        w.click("nav input")
        w.type("whatsapp")
        w.until("[...document.querySelectorAll('.pages a')].some((a) => a.innerText.startsWith('Included'))")

    def test_a_copy_of_ones_own(self):
        """Ours stays as it is, and comes back once the copy is gone."""
        self.double.included = OURS
        w = self.open("skills/weather-today")
        w.click("Edit")
        self.assertIn("MirrorHand makes a copy of your own", w.text())
        w.click("Remove: Scroll down")
        w.click("Save")
        w.until("document.querySelector('.toast')?.innerText === 'Saved as your own copy.' && !document.querySelector('.origin').checkVisibility()")
        self.assertNotIn("scroll down", self.double.texts["weather-today"])
        w.click("Edit")
        self.assertNotIn("a copy of your own", w.text())
        w.click("Cancel")
        self.sheet(w, "Delete Automation")
        w.click("dialog[open] .danger")
        w.until("location.hash === '#/skills' && !!document.querySelector('[data-row=\"skills.included\"] a[href$=weather-today]')")

    def test_adapting_one_of_ours_makes_a_copy(self):
        self.double.included = OURS
        self.double.outcome = {"done": True, "text": "x", "fixes": [{"skill": "weather-today", "old": "scroll down", "new": "scroll up", "why": "x"}]}
        w = self.open("skills/weather-today")
        w.click("Run")
        w.click("Adapt")
        w.until("document.querySelector('.toast')?.innerText === 'Saved as your own copy.'")
        self.assertIn("scroll up", self.double.texts["weather-today"])

    def test_only_those_that_come_with_mirrorhand(self):
        self.double.texts, self.double.included = {}, OURS
        w = self.open("skills")
        self.assertIn("Show It Once, MirrorHand Repeats It", w.text())
        self.assertEqual(w.js("[...document.querySelectorAll('.group h2')].map((h) => h.innerText)"), ["Included"])
        for row in ("skills.mine", "teach"):  # what the search promises leads to the card that says how to begin
            self.visit(w, f"skills?row={row}")
            w.until("document.querySelector('.found')?.innerText.includes('Show It Once')")

    def test_ours_in_german(self):
        self.double.included = OURS
        w = self.open("skills", language="de")
        ours = [s for s in map(self.double.skill, OURS) if s["bundled"]]
        texts = {text for s in ours for text in (s["title"], s["description"], *s["inputs"].values())}
        texts |= {"New note", "Write a new note in the Notes app.", "first line of the note", "everything else, in one line"}  # behind the note of the person
        without = w.js(f"import('./starter.js').then(({{ known }}) => {json.dumps(sorted(texts))}.filter((text) => !known(text)))")
        self.assertEqual(without, [], "without German words in starter.js")
        rows = w.js("[...document.querySelectorAll('[data-row=\"skills.included\"] a.row')].map((r) => r.innerText.split('\\n'))")
        self.assertIn(["Wetter heute", "Liest in der Wetter-App das Wetter von heute und den nächsten Tagen.", "liest nur"], rows)
        self.visit(w, "skills/travel-time")
        self.sheet(w, "Ausführen")
        self.assertIn("Ein Name oder eine Adresse", w.js("document.querySelector('dialog').innerText"))
        w.click("Abbrechen")
        self.double.texts["weather-today"] = skills.load("weather-today").text.replace("# Weather today", "# constructor")  # the words of a person stay
        self.visit(w, "skills/weather-today")
        self.assertEqual(w.js("document.querySelector('h1').innerText"), "constructor")
        self.assertIn("Read the weather of today", w.text())

    def test_the_first_one_is_recorded(self):
        self.double.texts = {}
        w = self.open("skills")
        self.assertIn("Show It Once, MirrorHand Repeats It", w.text())
        self.sheet(w, "Record an Automation")
        self.assertEqual(w.js("document.querySelectorAll('dialog li').length"), 3)
        w.click("Cancel")
        self.closed(w)
        self.assertEqual(self.calls("record"), [])
        self.sheet(w, "Record an Automation")
        w.key("Enter")
        w.until("document.querySelector('.records')?.innerText.startsWith('Recording')")
        self.assertFalse(w.js("[...document.querySelectorAll('.page .button')].some((b) => b.checkVisibility() && b.innerText === 'Record an Automation')"))
        self.double.recording_ = {"started": self.double.recording_["started"] - 65}
        self.double.set()
        w.until("/^1:0[5-9]$/.test(document.querySelector('.clock').innerText)")
        self.sheet(w, "Done")
        w.click("Next")  # without a name
        self.assertEqual(w.js("[document.activeElement.placeholder, !!document.activeElement.closest('dialog[open]')]"), ["For example Wi-Fi Off", True])
        self.write(w, "Timers", "Shows the timers")
        self.assertEqual(w.flaws(360), [])
        w.click("Next")
        w.until("location.hash === '#/skills/timers' && document.querySelector('h1').innerText === 'Timers'")
        self.assertEqual(self.calls("recorded"), [("recorded", "Timers", "Shows the timers")])
        self.assertEqual(w.js(HEADING), "Now Without You")
        self.assertNotIn("Schedule", w.text())  # it is not saved yet
        self.double.outcome = {"done": False, "code": "ONLY_ONCE", "text": "x", "detail": "", "step": 3, "of": 3, "sent": False}
        w.click("Trial Run")
        w.until(f"{HEADING} === '“Timers” Is Saved'")
        self.assertIn("ended before a step that sends, buys or deletes", w.text())
        w.until("document.querySelector('.buttons.top').innerText.startsWith('Run') && document.body.innerText.includes('Add Schedule')")

    def test_a_trial_run_that_stops(self):
        self.double.drafts = {WIFI}
        self.double.outcome = {"done": False, "code": "NOT_FOUND", "detail": "«Wi-Fi»", "step": 2, "of": 4, "sent": False, "text": "x"}
        w = self.open("skills/wifi-off")
        w.click("Trial Run")
        w.until(f"{HEADING} === 'Stopped at Step 2 of 4'")
        self.assertIn("It is not saved yet.", w.text())
        self.double.outcome = {}
        w.click("Continue from Here")
        w.until(f"{HEADING} === 'It Works, but Not Yet in One Go'")  # MirrorHand saves it only after a whole run
        self.assertEqual(w.js("document.querySelector('.buttons.top').innerText.split('\\n')[0]"), "Trial Run")
        self.sheet(w, "Discard")
        self.assertIn("It has not been saved yet.", w.js("document.querySelector('dialog').innerText"))
        w.click("Discard")
        w.until("location.hash === '#/skills'")
        self.assertEqual(self.calls("delete"), [("delete", WIFI)])

    def test_a_name_that_is_taken(self):
        w = self.open("skills")
        self.double.start_recording()
        self.sheet(w, "Done")
        self.write(w, "WiFi off")
        w.key("Enter")
        w.until("document.querySelector('.toast.bad')?.innerText.startsWith('There already is an automation with this name.')")
        self.write(w, "WiFi off 2")
        w.key("Enter")
        w.until("location.hash === '#/skills/wifi-off-2'")

    def test_nothing_was_recorded(self):
        """MirrorHand refuses a name without letters in the same way, but then the recording goes on."""
        w = self.open("skills")
        self.double.start_recording()
        self.sheet(w, "Done")
        self.write(w, "!")
        refuse = api.PhoneError("BAD_SKILL", "the name needs a letter")

        def nothing(*_, **__):
            self.double.cancel_recording()
            raise refuse

        with mock.patch.object(self.double, "stop_recording", side_effect=refuse) as stop:
            w.click("Next")
            w.until("document.querySelector('.toast.bad')?.innerText === 'MirrorHand does not understand this.'")
            self.assertTrue(w.js("!!document.querySelector('dialog[open] .field')"))
            stop.side_effect = nothing
            w.click("Next")
            w.until("[...document.querySelectorAll('.toast.bad')].some((t) => t.innerText === 'Nothing was recorded.')")
        self.closed(w)

    def test_a_recording_that_ends_elsewhere(self):
        """The window with the iPhone can start and end one as well."""
        w = self.open("skills")
        self.double.start_recording()
        self.sheet(w, "Discard")
        w.click("Cancel")
        self.closed(w)
        self.assertIsNotNone(self.double.recording_)
        self.double.stop_recording("Timers")
        w.until("!document.querySelector('.records') && [...document.querySelectorAll('.page a.row')].at(-1).innerText.startsWith('Timers')")
        self.double.start_recording()
        self.sheet(w, "Discard")
        w.click("Discard")
        w.until("!document.querySelector('.records')")
        self.assertIsNone(self.double.recording_)

    # Run

    def test_what_comes_out(self):
        self.double.outcome = {"done": True, "text": f"{CAT}: all 5 steps done\nstep 2, tap? \"Not now\": left out"}
        w = self.open("skills/feed-the-cat")
        w.click("Run")
        w.until(f"{HEADING} === '“Feed the Cat” Is Done'")
        self.assertEqual(self.calls("run"), [("run", CAT, {})])
        self.assertEqual(w.js("document.querySelector('.now p').innerText"), "step 2, tap? \"Not now\": left out")
        self.visit(w, "skills")
        self.visit(w, "skills/feed-the-cat")
        self.assertFalse(w.js("!!document.querySelector('.now')"))  # seen

    def test_a_run_that_managed_although_the_app_has_changed(self):
        """The file changes only if the person wants it, and so does the one of a skill inside this one."""
        self.double.texts["both"] = '# Both\n\n```act\nhome\nskill wifi-off\ntap "Mail"  # was at 90,420\n```\n'
        fixes = [("both", 'tap "Mail"  # was at 90,420', 'tap "Mail (*)"  # was at 90,420'), (WIFI, "home", 'home  # then "Clock"'), (WIFI, "back", "apps")]
        self.double.outcome = {"done": True, "text": "x", "fixes": [{"skill": name, "old": old, "new": new, "why": "x"} for name, old, new in fixes]}
        w = self.open("skills/both")
        w.click("Run")
        w.until("!!document.querySelector('.fixes')")
        self.assertEqual(w.js("[...document.querySelectorAll('.fixes li')].map((li) => li.innerText)"),
                         ["Tap “Mail” → Tap “Mail (*)”", "Go to the Home Screen", "Go back → Open the App Switcher"])
        self.assertEqual((self.act("both")[2], self.act(WIFI)[3]), (fixes[0][1], "home"))
        w.click("Adapt")
        w.until(f"document.querySelector('.toast')?.innerText === 'Saved.' && !document.querySelector('.fixes') && {STEPS}[2] === 'Tap “Mail (*)”'")
        self.assertEqual((self.act("both")[2], self.act(WIFI)[3:]), (fixes[0][2], [fixes[1][2]]))  # the third one is gone from its file
        self.assertEqual(w.js(HEADING), "“Both” Is Done")

    def test_inputs(self):
        w = self.open("skills/new-note")
        self.sheet(w, "Run")
        self.assertIn("first line of the note", w.js("document.querySelector('dialog').innerText"))
        self.write(w, "Bread {now}")
        w.key("Enter")
        self.assertEqual(w.js("[...document.querySelectorAll('dialog .field')].indexOf(document.activeElement)"), 1)  # that one is still empty
        w.type("and butter")
        w.key("Enter")
        w.until(f"{HEADING} === '“New Note” Is Done'")
        self.assertEqual(self.calls("run"), [("run", NOTE, {"title": "Bread {now}", "text": "and butter"})])
        self.sheet(w, "Run")
        w.key("Escape")
        self.closed(w)
        self.assertEqual(len(self.calls("run")), 1)

    def test_a_password(self):
        self.double.texts["login"] = "# Sign In\n\n- `{password}`: of the test account\n\n```act\nopen Bank\ntype {password}\n```\n"
        w = self.open("skills/login")
        self.assertIn("Not Possible Here", w.text())  # by itself: the password would have to stand in a file
        self.sheet(w, "Run")
        self.assertEqual(w.js("(({ type, autocomplete }) => [type, autocomplete])(document.querySelector('dialog .field'))"), ["password", "one-time-code"])

    def test_stop(self):
        self.double.pause_ = 60
        w = self.open("skills/feed-the-cat")
        w.click("Run")
        w.until(f"{HEADING} === 'Running'")
        self.double.set(**WORKS)
        w.until("document.querySelector('.works').innerText === 'Claude opens Safari'")
        self.double.set(who="Skill feed-the-cat", step="tap", what="Evening")
        w.until("document.querySelector('.works').innerText === 'Taps “Evening”'")
        self.visit(w, "skills/wifi-off")
        w.click("Run")  # one iPhone, one hand
        w.until("document.querySelector('.toast.bad')?.innerText === '“Feed the Cat” is still running.'")
        self.visit(w, "skills/feed-the-cat")
        w.click("Stop")
        self.wait_for(lambda: "stopped" in self.double.calls)
        w.until("document.querySelector('.toast:not(.bad)')?.innerText === 'Stopped.' && !document.querySelector('.now')")
        self.assertEqual(self.calls("run"), [("run", CAT, {})])

    def test_it_asks_where_the_person_looks(self):
        w = self.open("skills/feed-the-cat")
        ask = {"id": 7, "text": "Give 40 g?", "yes": "Give", "no": "Wait"}
        self.double.set(state="approval", who="Skill feed-the-cat", step="tap", what="Give 40 g", ask=ask)
        w.until("document.querySelector('.asks')?.innerText.replace(/\\s+/g, ' ').startsWith('Automation “feed-the-cat” Asks Give 40 g?')")
        time.sleep(0.8)  # a click just when it appears does not count
        w.click("Give")
        self.wait_for(lambda: self.calls("answer") == [("answer", 7, True)])
        self.double.set(state="ai", ask=None)
        w.until("!document.querySelector('.asks')")

    def test_it_goes_on_behind_another_page(self):
        w = self.open("skills/feed-the-cat")
        stops = {"done": False, "code": "NOT_FOUND", "detail": "", "step": 1, "of": 5, "sent": False, "text": "x"}
        for page, outcome, said in ("about", {}, "“Feed the Cat” Is Done"), ("skills/wifi-off", stops, "“Feed the Cat” stopped before its end."):
            self.double.pause_, self.double.outcome = 1.0, outcome
            w.click("Run")
            self.visit(w, page)
            w.until(f"[...document.querySelectorAll('.toast')].some((t) => t.innerText === {json.dumps(said)})")
            self.visit(w, "skills/feed-the-cat")
        self.assertEqual(w.js(HEADING), "Stopped at Step 1 of 5")  # still there for whoever comes back

    def test_where_it_has_stopped_and_how_it_goes_on(self):
        for sent, first, second in ((False, "Skip This Step", "Continue from Here"), (True, "Do This Step Again", "Go On with the Next Step")):
            self.double.outcome = {"done": False, "code": "NOT_FOUND", "detail": "«Text»", "step": 3, "of": 6, "sent": sent, "text": "x"}
            w = self.open("skills/new-note")
            self.sheet(w, "Run")
            self.write(w, "a", "b")
            w.click("Run")
            w.until(f"{HEADING} === 'Stopped at Step 3 of 6'")
            self.assertEqual(w.js("[...document.querySelectorAll('.page li')].findIndex((li) => li.matches('.here'))"), 2)
            self.assertEqual(w.js("document.querySelector('.which').innerText"), "Type title")
            self.assertEqual(w.js("[...document.querySelectorAll('.now .buttons .button')].map((b) => b.innerText)"), [first, second])
            self.assertEqual("may already have been done" in w.text(), sent)
            for press, start in ((first, 3 if sent else 4), (second, 4 if sent else 3)):
                self.double.calls.clear()
                w.click(press)
                self.wait_for(lambda: self.calls("run"))
                self.assertEqual(self.calls("run"), [("run", NOTE, {"title": "a", "text": "b", "start_at": start})])
                w.until(f"{HEADING} === 'Stopped at Step 3 of 6'")
            self.sheet(w, "Start Over")
            w.key("Escape")
            self.closed(w)

    def test_a_stop_at_the_last_step_or_before_the_first(self):
        self.double.outcome = {"done": False, "code": "NOT_REACHED", "detail": "", "step": 4, "of": 4, "sent": True, "text": "x"}
        w = self.open("skills/wifi-off")
        w.click("Run")
        w.until(f"{HEADING} === 'Stopped at Step 4 of 4'")
        self.assertEqual(w.js("document.querySelector('.now .buttons').innerText"), "Do This Step Again")
        self.double.outcome = {"done": False, "code": "NO_PICTURE", "detail": "", "step": None, "of": 4, "sent": False, "text": "x"}
        w.click("Start Over")
        w.until(f"{HEADING} === 'This Did Not Work'")
        self.assertIn("No iPhone is connected.", w.text())
        self.assertFalse(w.js("!!document.querySelector('.now .buttons, .here')"))

    def test_from_a_run_to_its_replay(self):
        w = self.open("skills/wifi-off")
        self.assertNotIn("Replay", w.text())
        for who, page in ("Codex", "history"), ("Skill wifi-off", f"history/{self.double.past[3]['id']}"):
            self.double.past[3]["who"] = [who]
            self.visit(w, "skills/wifi-off")
            w.click("Run")
            w.click("Replay")
            w.until(f"location.hash === '#/{page}'")
        w.until(f"!!document.querySelector('.replay iframe') && {READY}")

    def test_steps_of_other_skills_count_as_well(self):
        """Then nobody knows which line has stopped, so none is marked."""
        self.double.texts["both"] = '# Both\n\n```act\nskill wifi-off\ntap "A"; tap "B"\n```\n'
        self.double.outcome = {"done": False, "code": "NOT_FOUND", "detail": "«B»", "step": 6, "of": 6, "sent": False, "text": "x"}
        w = self.open("skills/both")
        self.assertEqual(w.js(STEPS), ["Run “wifi-off”", "Tap “A” · Tap “B”"])
        w.click("Run")
        w.until(f"{HEADING} === 'Stopped at Step 6 of 6'")
        self.assertFalse(w.js("!!document.querySelector('.here, .which')"))

    def test_mirrorhand_refuses_the_run(self):
        w = self.open("skills/wifi-off")
        with mock.patch.object(self.double, "run_skill", side_effect=api.PhoneError("BAD_SKILL", "x")):
            w.click("Run")
            w.until("document.querySelector('.toast.bad')?.innerText.includes('MirrorHand does not understand this.')")
        self.assertFalse(w.js("!!document.querySelector('.now')"))

    def test_delete(self):
        w = self.open("skills/wifi-off")
        self.sheet(w, "Delete Automation")
        w.key("Escape")
        self.closed(w)
        self.assertEqual(self.calls("delete"), [])
        self.sheet(w, "Delete Automation")
        w.click("Delete Automation")
        w.until("location.hash === '#/skills' && document.querySelectorAll('.page a.row').length === 2")
        self.assertEqual(self.calls("delete"), [("delete", WIFI)])


class Editor(Flows):
    # What is pressed or written, the line that comes out, and what the list says
    KINDS = (
        ("tap", ["Sign up"], 'tap "Sign up"', "Tap “Sign up”"), ("open", ["maps.example"], 'open "maps.example"', "Open “maps.example”"),
        ("type", ['He said "hi" \\ {name}'], 'type "He said \\"hi\\" \\\\ {name}"', 'Type “He said "hi" \\ name”'),
        ("set", ["Wi-Fi", "Off"], 'set "Wi-Fi" off', "Turn off “Wi-Fi”"), ("scroll", ["Up"], "scroll up", "Scroll up"),
        ("scroll", ["To a Text", "Privacy"], 'scroll to "Privacy"', "Scroll to “Privacy”"), ("expect", ["Done"], 'expect "Done"', "Wait for “Done”"),
        ("gone", ["Loading"], 'gone "Loading"', "Wait until “Loading” is gone"), ("wait", ["+"], "wait 2", "Wait 2 s"),
        ("key", ["cmd+a"], "key cmd+a", "Press cmd+a"), ("home", [], "home", "Go to the Home Screen"), ("back", [], "back", "Go back"),
        ("apps", [], "apps", "Open the App Switcher"), ("hold", ["Photo", "Only If It Is There"], 'hold? "Photo"', "Touch and hold “Photo”"),
        ("double", ["Map"], 'double "Map"', "Double-tap “Map”"), ("clear", [], "clear", "Clear the text field"), ("paste", ["x"], 'paste "x"', "Paste “x”"),
        ("other", ["swipe 250 800 250 300"], "swipe 250 800 250 300", "Swipe across the screen"))

    def edit(self, page):
        w = self.open(f"skills/{page}")
        w.click("Edit")
        return w

    def step(self, w, n):
        self.sheet(w, f".edits li:nth-child({n}) .words")

    def save(self, w):
        w.click("Save")
        w.until("[...document.querySelectorAll('.toast')].at(-1)?.innerText === 'Saved.' && !document.querySelector('.edits')")

    def test_every_kind_of_step(self):
        w = self.edit(WIFI)
        for kind, does, _, _ in self.KINDS:
            self.sheet(w, "Add Step")
            self.choose(w, kind)
            for what in does:
                if what in ("Off", "Up", "To a Text"):
                    w.click(what)
                elif what == "+":
                    w.click("dialog[open] .stepper button:last-of-type")
                elif what == "Only If It Is There":
                    w.click("dialog[open] .switch")
                else:
                    self.write(w, what)
            w.click("Done")
            self.closed(w)
        self.assertEqual(w.js(STEPS)[4:], [said for *_, said in self.KINDS])
        self.assertEqual(w.flaws(360), [])
        self.save(w)
        self.assertEqual(self.act(WIFI)[4:], [line for _, _, line, _ in self.KINDS])  # the stand-in reads it with the same function as MirrorHand

    def test_a_warning_behind_a_step_outlives_a_new_target(self):
        """The trial run ends before a step that sends something. Without this remark it would send it twice."""
        self.double.texts["send"] = '# Send\n\n```act\ntap "Send"  # was at 460,1010; beside "Mum" at 90,80; sends what was typed; then "Delivered"\n```\n'
        w = self.edit("send")
        self.step(w, 1)
        self.write(w, "Send Now")
        w.key("Enter")
        self.closed(w)
        self.save(w)
        self.assertEqual(self.act("send"), ['tap "Send Now"  # sends what was typed; then "Delivered"'])

    def test_only_what_was_changed_changes(self):
        before = self.act(CAT)
        w = self.edit(CAT)
        self.step(w, 3)
        self.assertEqual(w.js("document.querySelector('dialog[open] .field').value"), "Evening")
        w.click("Done")  # nothing was changed
        self.closed(w)
        self.step(w, 3)
        self.write(w, "Night")
        w.key("Enter")
        self.closed(w)
        self.step(w, 2)
        w.click("dialog[open] .switch")
        w.click("Done")
        self.closed(w)
        self.save(w)
        self.assertEqual(self.act(CAT), [before[0], 'tap "Not now"', 'tap "Night"  # then "Give 40 g"', *before[3:]])  # the place belonged to the old text

    def test_remove_and_move(self):
        w = self.edit(WIFI)
        w.click("Remove: Tap “Wi-Fi”")
        self.assertEqual(w.js(STEPS), ["Open “Settings”", "Turn off “Wi-Fi”", "Go to the Home Screen"])
        w.js("document.querySelectorAll('.grip')[2].focus()")
        w.key("ArrowUp")
        w.key("ArrowUp")
        self.assertEqual(w.js(STEPS), ["Go to the Home Screen", "Open “Settings”", "Turn off “Wi-Fi”"])
        self.assertEqual(w.js("document.activeElement.ariaLabel"), "Move: Go to the Home Screen")
        self.visit(w, "about")
        self.visit(w, "skills/wifi-off")
        self.assertEqual(w.js(STEPS)[0], "Go to the Home Screen")  # nothing is lost on the way
        w.click("Cancel")
        self.assertEqual(len(w.js(STEPS)), 4)
        self.assertEqual(self.calls("save"), [])

    def test_a_step_with_everything_in_it(self):
        self.double.texts["rare"] = '# Rare\n\n```act\ntap "A" #2; wait 1  # later\nswipe 250 800 250 300 ms=400\ntap 90 420\n```\n'
        w = self.edit("rare")
        self.assertEqual(w.js(STEPS)[1:], ["Swipe across the screen", "Tap a place on the screen"])
        self.step(w, 1)
        self.assertEqual(w.js("['select', '.field'].map((s) => document.querySelector(`dialog[open] ${s}`).value)"), ["other", 'tap "A" #2; wait 1'])
        for wrong in ("# only a remark", "```"):
            self.write(w, wrong)
            w.click("Done")
            self.assertTrue(w.js("!!document.querySelector('dialog[open]')"), wrong)
        self.write(w, "wait one")
        w.click("Done")
        self.closed(w)
        w.click("Save")
        w.until("document.querySelector('.toast.bad')?.innerText.includes('MirrorHand does not understand this.')")
        self.assertTrue(w.js("!!document.querySelector('.edits')"))  # so that it can be put right
        self.step(w, 1)  # the stepper would make «wait 1» of it
        self.choose(w, "other")
        self.write(w, "wait 3")
        w.click("Done")
        self.closed(w)
        self.save(w)
        self.assertEqual(self.act("rare"), ["wait 3  # later", "swipe 250 800 250 300 ms=400", "tap 90 420"])

    def test_another_kind_keeps_what_fits(self):
        w = self.edit(WIFI)
        self.step(w, 2)
        field = "document.querySelector('dialog[open] .field').value"
        self.choose(w, "expect")
        self.assertEqual(w.js(field), "Wi-Fi")
        self.choose(w, "other")
        self.assertEqual(w.js(field), 'expect "Wi-Fi"')
        self.choose(w, "wait")
        self.assertEqual(w.js("document.querySelector('dialog[open] .number').innerText"), "1 s")
        self.choose(w, "scroll")
        w.click("To a Text")
        self.assertEqual(w.js(field), "")
        w.click("Down")
        w.click("Done")
        self.closed(w)
        self.assertEqual(w.js(STEPS)[1], "Scroll down")

    def test_a_file_that_mirrorhand_does_not_understand(self):
        self.double.texts["broken"] = '# Broken\n\n```act\ntapp "x"\n```\n'
        self.double.texts["empty"] = "# Empty\n"
        w = self.open("skills/empty")
        self.assertEqual(w.js(HEADING), "Cannot Run")
        self.assertFalse(w.js("[...document.querySelectorAll('.button')].some((b) => b.innerText === 'Edit')"))
        self.visit(w, "skills/broken")
        self.assertIn("unknown step «tapp»", w.js("document.querySelector('.now').innerText"))
        w.click("Edit")
        self.step(w, 1)
        self.write(w, 'tap "x"')
        w.click("Done")
        self.closed(w)
        self.save(w)
        w.until("!document.querySelector('.now') && document.querySelector('.buttons.top').innerText.startsWith('Run')")

    def test_the_file_comes_back_as_it_was(self):
        """Whatever is around the steps, and every line that nobody has touched."""
        odd = {"# A\r\n\r\n~~~act\r\ntap A # was at 1,2\r\n  # own line\r\nhome\r\n\r\n~~~\r\n\r\nEnd\r\n": 2, "# B\n\n````act x\nhome\n```\nback\n````": 3}
        texts = {**{text: len(skills.read(text, name).steps) for name, text in self.double.texts.items()}, **odd}
        w = self.open("skills")
        found = w.js(f"import('./steps.js').then(({{ open, close }}) => {json.dumps(list(texts))}.map((t) => [close(open(t)), open(t).steps.length]))")
        self.assertEqual(found, [[text.replace("\r\n", "\n"), count] for text, count in texts.items()])
        nothing = ["", "# A\n\n```\nhome\n```\n", "```act\nhome", "```js\n```act\n```\n"]
        self.assertEqual(w.js(f"import('./steps.js').then(({{ open }}) => {json.dumps(nothing)}.map(open))"), [None] * 4)

    def test_there_are_words_for_every_step(self):
        w = self.open("skills")
        for name in steps.STEPS.keys() - {"help"}:
            known = f"import('./words.js').then(({{ known }}) => ['', '.on', '.up', '.in', '.left'].some((way) => known('step.{name}' + way)))"
            self.assertTrue(w.js(known), name)


class Schedule(Flows):
    ENTRY = "[...document.querySelectorAll('.page .row')].find((r) => r.querySelector('.switch'))?.innerText.replace(/[\\u00a0\\u202f]/g, ' ')"

    def test_without_the_service_nothing_shows(self):
        self.double.schedule = None
        w = self.open("skills/feed-the-cat")
        self.assertNotIn("Schedule", w.text())
        self.visit(w, "skills")
        self.assertEqual(w.js(ROWS)[0][2], "5 steps")

    def test_a_time_and_days(self):
        w = self.open("skills/wifi-off")
        self.sheet(w, "Add Schedule")
        w.js("document.querySelector('dialog[open] .field').value = '21:15'")
        w.click("Sat")
        w.touch("Sun")
        w.click("Done")
        self.closed(w)
        self.assertEqual({k: self.double.planned[-1][k] for k in ("skill", "at", "days", "every", "inputs")},
                         {"skill": WIFI, "at": "21:15", "days": ["mon", "tue", "wed", "thu", "fri"], "every": 0, "inputs": {}})
        w.until(f"{self.ENTRY}?.startsWith('On Weekdays, 9:15 PM')")

    def test_change_stop_and_delete(self):
        w = self.open("skills/feed-the-cat")
        self.assertRegex(w.js(self.ENTRY), "^Every Day, 6:30 PM\nNext: (Today|Tomorrow), .*\nLast: ")
        w.click(".page .row .switch")
        self.wait_for(lambda: not self.double.planned[0]["on"])
        self.assertRegex(w.js("document.querySelector('.page .row .button').ariaLabel"), "^Change: Every Day, 6:30\\sPM$")
        self.sheet(w, ".page .row .button")
        w.click("Again and Again")
        self.choose(w, "60")
        for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
            w.click(day)
        w.click("Done")  # on no day?
        self.assertEqual(w.js("[document.activeElement.ariaLabel, !!document.querySelector('dialog[open]')]"), ["Monday", True])
        w.click("Sun")
        w.click("Done")
        self.closed(w)
        self.assertEqual({k: self.double.planned[0][k] for k in ("at", "days", "every")}, {"at": "", "days": ["sun"], "every": 60})
        w.until(f"/^Every 1 hr, Sun/.test({self.ENTRY})")
        self.sheet(w, ".page .row .button")
        w.click("Delete")
        self.closed(w)
        self.assertEqual(self.double.planned, [])
        w.until(f"!{self.ENTRY}")

    def test_what_happened_last(self):
        last = {"time": time.time() - 60, "id": "k3f9", "skill": CAT, "times": 1}
        w = self.open("overview")
        for code, text, said in (("MISSED", "no iPhone is mirrored", "did not run. no iPhone is mirrored"),
                                 ("NOT_FOUND", "«Evening»", "stopped. This is not on the screen. «Evening»")):
            self.double.planned[0].update(on=False, next=None, last={**last, "code": code, "text": text})
            self.visit(w, "skills/feed-the-cat")
            self.assertIn(said, w.js(self.ENTRY))

    def test_inputs_are_asked_for_once(self):
        w = self.open("skills/new-note")
        self.sheet(w, "Add Schedule")
        w.click("Done")  # the inputs are empty
        self.assertEqual(w.js("[...document.querySelectorAll('dialog .field')].indexOf(document.activeElement)"), 1)
        w.type("Bread")
        w.key("Tab")
        w.type("and butter")
        w.click("Done")
        self.closed(w)
        self.assertEqual(self.double.planned[-1]["inputs"], {"title": "Bread", "text": "and butter"})

    def test_a_refusal_keeps_the_sheet(self):
        w = self.open("skills/wifi-off")
        with mock.patch.object(self.double, "add_schedule", side_effect=api.PhoneError("BAD_SCHEDULE", "too often")):
            self.sheet(w, "Add Schedule")
            w.click("Done")
            w.until("document.querySelector('.toast.bad')?.innerText.startsWith('This schedule does not work.')")
            self.assertTrue(w.js("!!document.querySelector('dialog[open]')"))


class History(Flows):
    def test_the_list_and_a_replay(self):
        w = self.open("history")
        self.assertEqual(len(w.js(ROWS)), 7)
        self.assertEqual(w.js(ROWS)[0][0], "Turn on Do Not Disturb")
        self.assertRegex(w.js(ROWS)[0][1], r"^\d+:\d\d\s[AP]M · ")
        self.assertRegex(w.js("[...document.querySelectorAll('.page h2')].map((h) => h.innerText).join()"), "^(Today,)?Yesterday,")
        self.double.calls.clear()
        w.click("Turn on Do Not Disturb")
        w.until(f"!!document.querySelector('.replay iframe') && {READY}")
        now = self.double.past[0]["id"]
        self.assertEqual(self.calls("replay"), [("replay", now, "")])
        self.assertEqual(w.js("document.title"), "Turn on Do Not Disturb · MirrorHand")  # the replay could not change it
        self.assertIsNone(w.js("document.querySelector('.replay iframe').contentDocument"))
        w.click("Usage & Speed")
        w.until(f"location.hash === '#/usage' && {READY}")
        w.click("Turn on Do Not Disturb")
        w.until(f"location.hash === '#/usage/{now}' && {READY}")
        w.click("Replay")
        w.until(f"!!document.querySelector('.replay iframe') && {READY}")

    def test_who_it_was(self):
        for past, who in zip(self.double.past, (["Skill wifi-off"], ["Website test"], ["human"], ["Codex", "human"], ["Skill a", "Claude"]), strict=False):
            past.update(title="", who=who)
        w = self.open("history")
        self.assertEqual([r[0] for r in w.js(ROWS)][:5], [
            "Automation “wifi-off”", "Website Test", "Your Session", "Session with Codex, You", "Session with Automation “a”, Claude"])

    def test_two_runs_side_by_side(self):
        """The same task comes first, and the older one is always the one that the newer is compared with."""
        newer, older = self.double.past[2]["id"], self.double.past[6]["id"]
        for page, other in ((newer, older), (older, newer)):
            w = self.open(f"history/{page}")
            self.sheet(w, "Compare")
            self.assertEqual(w.js("document.querySelectorAll('dialog[open] .row').length"), 6)
            w.click("dialog[open] .row")
            w.until(f"location.hash === '#/history/{page}?with={other}' && {READY} && document.querySelector('.buttons.top').innerText.startsWith('End')")
            self.assertEqual(self.calls("replay")[-1], ("replay", newer, older))
            w.click("End Comparison")
            w.until(f"location.hash === '#/history/{page}' && {READY} && document.querySelector('.buttons.top').innerText.startsWith('Compare')")
        self.sheet(w, "Compare")
        w.click("Cancel")
        self.closed(w)

    def test_a_bug_report(self):
        w = self.open(f"history/{self.double.past[0]['id']}")
        self.sheet(w, "Bug Report")
        w.click("Cancel")
        self.closed(w)
        self.sheet(w, "Bug Report")
        self.write(w, "Wi-Fi is missing")
        w.click("dialog[open] .switch")
        w.click("Write Draft")
        w.until("document.querySelector('dialog[open] pre')?.innerText.startsWith('## Wi-Fi is missing')")
        self.assertEqual(self.calls("report"), [("report", "Wi-Fi is missing", self.double.past[0]["id"], True)])
        self.assertEqual(w.flaws(360), [])
        w.click("Copy Text")
        w.until("window.copied?.startsWith('## Wi-Fi is missing') && document.querySelector('.toast').innerText === 'Copied.'")
        w.click("Open Folder")
        self.wait_for(lambda: self.calls("show report") == [("show report", "2026-12-23_05-20-00")])
        w.click("Done")
        self.closed(w)

    def test_nothing_there(self):
        w = self.open("history/gone")
        self.assertIn("This Session Is No Longer Here", w.text())
        self.double.past = self.double.past[:1]
        self.visit(w, f"history/{self.double.past[0]['id']}")
        self.assertNotIn("Compare", w.text())  # with what?
        self.double.past = []
        self.visit(w, "history")
        self.assertIn("No Sessions Yet", w.text())

    def test_a_mirrorhand_without_these_parts_shows_no_way_to_them(self):
        self.double.replay = self.double.skills = None
        w = self.open()
        self.assertEqual({"skills", "history"} & set(others.studio_pages(w)), set())
        self.assertIn("#/usage/", w.js("document.querySelector('[data-row=recent] a').hash"))
        w.click("nav input")
        w.type("automation")
        w.until("document.querySelector('.nothing')?.checkVisibility()")
        w.click("Clear Search")
        self.assertEqual({"skills", "history"} & set(others.studio_pages(w)), set())
        self.visit(w, f"usage/{self.double.past[0]['id']}")
        self.assertNotIn("Replay", w.text())


class Look(EveryPage, Case):
    BROKEN = {"broken": '# Eine Automation, die niemand versteht\n\n```act\ntapp "x"\n```\n', "login": "# Anmelden\n\n```act\ntype {password}\n```\n"}
    STOPPED = {"done": False, "code": "NOT_REACHED", "detail": "none of «My Networks» or «Other Networks» came", "step": 3, "of": 5, "sent": True, "text": "x",
               "fixes": [{"skill": CAT, "old": 'tap "Evening"', "new": 'tap "Evening*"', "why": "found as «Evening (2)»"}]}
    STATES = {
        "skills": ({}, {"texts": {}}, {"recording_": {"started": 1766460000}}, {"texts": BROKEN, "drafts": {"login"}}, {"press": "[data-row=teach] .button"},
                   {"included": OURS}),
        "skills/weather-today": ({"included": OURS},), "skills/weather-add-city": ({"included": OURS, "press": ".buttons.top .button"},),
        "skills/mail-reply": ({"included": OURS, "press": ".buttons.top .button:last-child"},),
        "skills/feed-the-cat": ({}, {"drafts": {CAT}}, {"press": ".page .row .button"}, {"outcome": STOPPED, "press": ".buttons.top .button"},
                                {"press": ".buttons.top .button:last-child"}),
        "skills/new-note": ({"press": ".buttons.top .button"},), "skills/gone": ({},),
        "skills/broken": ({"texts": BROKEN},), "skills/login": ({"texts": BROKEN},),
        "history": ({}, {"past": []}), "history/gone": ({},),
        "history/x": ({}, {"press": ".buttons.top .button"}, {"press": ".buttons.top .button:last-child"}),
    }


class WhatHasRun(others.WhatHasRun):
    SCRIPTS = others.WhatHasRun.ELSEWHERE


if __name__ == "__main__":
    unittest.main()
