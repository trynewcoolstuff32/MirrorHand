# SPDX-License-Identifier: FSL-1.1-MIT
"""The skills that come with MirrorHand, on simulated apps in English and in German. Whether the real apps look like this, only an iPhone can tell."""

import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import phone_double as d

from mirrorhand import guard, skills
from tests.test_skills import Folder

BUTTONS = 1035  # height of the bar at the bottom
PLUS = d.icon("plus", "other", 30, BUTTONS, "add")
MAIL = [d.row("Kim", "9:12", "mail"), d.text("Lunch on Friday"), d.row("Station", "8:30", "mail"), d.text("Your ticket"), d.row("Kim", "Monday", "old mail")]


def tabs(*names, here=""):
    """The bar at the bottom of an app: (name, page behind it)."""
    return [d.button(name, to, x=round(500 * (i + 0.5) / len(names)), y=BUTTONS, w=80, fixed=True) for i, (name, to) in enumerate(names)]


def feed(*names):
    return [d.row(name) for name in names] + [d.row(f"Entry {n}") for n in range(20)]


CLOCK = ("World Clocks", "other"), ("Alarms", "alarms"), ("Stopwatch", "other"), ("Timers", "timers")
CALLS = ("Favorites", "other"), ("Recents", "recents"), ("Contacts", "other"), ("Keypad", "keypad")
CHATS = ("Updates", "other"), ("Calls", "other"), ("Communities", "other"), ("Chats", "chats"), ("You", "other")
SPOTIFY = ("Home", "music"), ("Search", "songs"), ("Your Library", "other")
LINKEDIN = ("Home", "work"), ("Network", "network"), ("Post", "other"), ("Notifications", "notices"), ("Jobs", "other")
TIKTOK = ("Home", "videos"), ("Friends", "other"), ("Inbox", "inbox"), ("Profile", "other")
STRAVA = ("Home", "strava"), ("Maps", "other"), ("Record", "other")
FITNESS = ("Summary", "rings"), ("Workout", "other"), ("Sharing", "other")
PAGES = {
    "home": d.page("", d.app("Settings", 90, 160)),
    "other": d.page("Something Else"),
    "weather": d.page(
        "",
        d.text("Example Town"),
        d.text("7°"),
        d.text("Mostly cloudy"),
        *feed("Today 3° 9°", "Friday 2° 8°"),
        d.icon("search", "cities", 440, BUTTONS, "menu"),
    ),
    "cities": d.page("Weather", d.field("Search for a city or airport", "found", icon="search"), d.row("Example Town", "7°", "weather")),
    "found": d.page(
        "",
        d.field("Search for a city or airport", "found", icon="search", active=True),
        d.row("Bern, Switzerland", to="city"),
        d.row("Bernau, Germany", to="city"),
    ),
    "city": d.page("", d.button("Add", "cities", x=440, y=81, fixed=True), d.text("Bern"), d.text("5°")),
    "timers": d.page("Timers", d.text("15 min"), d.button("Start", "running"), *tabs(*CLOCK)),
    "running": d.page("Timers", d.text("14:59"), d.button("Pause", "timers"), d.button("Cancel", "timers"), *tabs(*CLOCK)),
    "alarms": d.page("Alarms", d.switch("6:30"), d.icon("plus", "alarm", 440, name="add"), *tabs(*CLOCK)),
    "alarm": d.page("Add Alarm", d.text("7 30"), d.row("Repeat", "Never"), d.field("Label"), d.button("Save", "alarms", x=440, y=81, fixed=True)),
    "calendar": d.page("December", d.text("9:00 Example meeting"), d.icon("plus", "event", 440, name="add"), d.button("Today", "calendar", x=70, y=BUTTONS)),
    "event": d.page("New Event", d.field("Title"), d.row("Starts", "10:00"), d.button("Add", "calendar", x=440, y=81, fixed=True)),
    "lists": d.page(
        "",
        d.button("Today", "due", x=120, y=170),
        d.button("Scheduled", "other", x=380, y=170),
        d.text("My Lists", y=300),
        d.button("New Reminder", "reminder", x=120, y=BUTTONS),
    ),
    "due": d.page("Today", d.text("Water the plants"), back="lists"),
    "reminder": d.page("New Reminder", d.field("Title", active=True), d.switch("Date"), d.button("Add", "lists", x=440, y=81, fixed=True)),
    "inbox": d.page("All Inboxes", *MAIL, *feed(), d.button("Search", "search mail", y=BUTTONS, fixed=True), back="mailboxes"),
    "mailboxes": d.page("Mailboxes", d.row("All Inboxes", to="inbox"), d.row("VIP", to="other")),
    "mail": d.page("", d.text("Kim"), d.text("Lunch on Friday"), d.text("Shall we meet at noon?"), back="inbox"),
    "old mail": d.page("", d.text("Kim"), d.text("An older one"), back="inbox"),
    "search mail": d.page("", d.field("Search", "hits", icon="search", active=True)),
    "hits": d.page("", d.text("Top Hits"), d.row("Kim", "9:12", "mail")),
    "answer": d.page(
        "Re: Lunch on Friday", d.text("To: Kim"), d.text("Subject: Re: Lunch on Friday"), d.field(" ", active=True), d.icon("up", "inbox", 450, name="up")
    ),
    "threads": d.page(
        "Messages", d.button("Edit", x=60, y=81, fixed=True), d.row("Kim", "9:12", "thread"), d.text("See you soon"), d.row("Station", "Monday", "other")
    ),
    "thread": d.page(
        "Kim",
        d.text("iMessage "),
        d.text("See you soon"),
        PLUS,
        d.field("iMessage", x=80, y=BUTTONS, w=300, fixed=True),
        d.icon("up", "sent", 450, BUTTONS, "up"),
        back="threads",
    ),
    "keypad": d.page("", *tabs(*CALLS)),
    "recents": d.page(
        "",
        d.button("All", "recents", x=180, y=81, fixed=True),
        d.button("Missed", "missed", x=320, y=81, fixed=True),
        d.row("Station", to="calling"),
        *tabs(*CALLS),
    ),
    "missed": d.page(
        "",
        d.button("All", "recents", x=180, y=81, fixed=True),
        d.button("Missed", "missed", x=320, y=81, fixed=True),
        d.row("Station", to="calling"),
        d.row("Kim", to="calling"),
        d.icon("info", "station", 440, 180, "info"),
        d.icon("info", "kim", 440, 236, "info"),
        *tabs(*CALLS),
    ),
    "kim": d.page(
        "Kim", d.button("Message", x=90, y=300, w=90), d.button("Call", "calling", x=200, y=300, w=90), d.button("Video", x=310, y=300, w=90), back="missed"
    ),
    "station": d.page("Station", d.button("Call", "calling", x=200, y=300), back="missed"),
    "calling": d.page("calling"),
    "sent": d.page("sent"),
    "notes": d.page("Notes", d.row("Example", "Monday", "note"), d.icon("edit", "note", 440, BUTTONS, "edit")),
    "note": d.page("", d.field(" ", "note", active=True), d.icon("edit", "note", 440, BUTTONS, "edit"), back="notes"),
    "map": d.page("", d.field("Apple Maps", "place", icon="search", y=700)),
    "place": d.page("Example Station", d.button("43 min"), d.text("Distance"), d.text("66 km")),
    "rings": d.page("Summary", d.text("Activity Ring"), d.text("Move 300/360"), *feed("Steps"), *tabs(*FITNESS)),
    "chats": d.page("Chats", d.icon("camera", "other", 380, name="camera"), d.row("Kim", "9:12", "chat"), *feed("Station"), *tabs(*CHATS)),
    "chat": d.page(
        "Kim", d.text("Until tomorrow"), PLUS, d.field(" ", x=80, y=BUTTONS, w=300, fixed=True), d.icon("camera", "other", 420, BUTTONS, "camera"), back="chats"
    ),
    "pictures": d.page("Instagram", d.button("Your story", "gallery", x=70, y=148)),
    "gallery": d.page("Add to story", d.text("Recents"), d.text("0:42")),
    "music": d.page("Good morning", *tabs(*SPOTIFY)),
    "songs": d.page("Search", d.button("What do you want to listen to?", "song search", y=170, w=400), *tabs(*SPOTIFY)),
    "song search": d.page(
        "", d.field("What do you want to listen to?", icon="search", active=True), d.row("Example Song", to="playing"), d.row("Example Song Live", to="other")
    ),
    "playing": d.page("", d.text("Example Song"), d.icon("pause", "", 440, BUTTONS, "pause")),
    "work": d.page("LinkedIn", *feed(), *tabs(*LINKEDIN)),
    "notices": d.page("Notifications", *feed("Example Company posted"), *tabs(*LINKEDIN)),
    "network": d.page("", d.row("Invitations (2)"), d.text("Kim wants to connect"), d.button("Accept", "other", x=440, y=400), *tabs(*LINKEDIN)),
    "videos": d.page(
        "", d.button("Following", "other", x=200, y=81, fixed=True), d.button("For You", "videos", x=330, y=81, fixed=True), d.text("Video 1"), *tabs(*TIKTOK)
    ),
    "inbox of tiktok": d.page("Inbox", d.row("Activity & new followers", "3", "activity"), d.row("Kim", "Hello"), *tabs(*TIKTOK)),
    "activity": d.page("Activity", d.text("Station follows you"), back="inbox of tiktok"),
    "strava": d.page("Home", *feed("Yesterday at 7:01"), *tabs(*STRAVA)),
}
PAGES["videos"] = d.page("", *PAGES["videos"].things[:3], *tabs(*(t if t[0] != "Inbox" else ("Inbox", "inbox of tiktok") for t in TIKTOK)))
APPS = {
    "Weather": "weather",
    "Clock": "alarms",
    "Calendar": "calendar",
    "Reminders": "lists",
    "Mail": "mailboxes",
    "Messages": "threads",
    "Phone": "keypad",
    "Notes": "notes",
    "Maps": "map",
    "Fitness": "rings",
    "WhatsApp": "chats",
    "Instagram": "pictures",
    "Spotify": "music",
    "LinkedIn": "work",
    "TikTok": "videos",
    "Strava": "strava",
}
GERMAN = {
    "Search for a city or airport": "Stadt oder Flughafen suchen",
    "Add": "Hinzufügen",
    "Timers": "Timer",
    "Start": "Starten",
    "Cancel": "Abbrechen",
    "Alarms": "Wecker",
    "Label": "Beschreibung",
    "Save": "Sichern",
    "Today": "Heute",
    "Title": "Titel",
    "My Lists": "Meine Listen",
    "New Reminder": "Neue Erinnerung",
    "All Inboxes": "Alle Eingänge",
    "Search": "Suchen",
    "Re: Lunch on Friday": "Aw: Lunch on Friday",
    "Edit": "Bearbeiten",
    "Recents": "Anrufliste",
    "Missed": "Verpasst",
    "Subject: Re: Lunch on Friday": "Betreff: Aw: Lunch on Friday",
    "Call": "Anrufen",
    "Message": "Nachricht",
    "Apple Maps": "In Karten suchen",
    "Distance": "Entfernung",
    "Summary": "Übersicht",
    "Your story": "Deine Story",
    "Add to story": "Zur Story hinzufügen",
    "What do you want to listen to?": "Was möchtest du hören?",
    "Notifications": "Mitteilungen",
    "Network": "Netzwerk",
    "Inbox": "Posteingang",
    "Activity & new followers": "Aktivität und neue Follower",
    "For You": "Für dich",
    "Home": "Start",
}
FAR = ["scroll down"]
RUNS = {  # skill: (inputs, what it does after opening the app, "" or the kind of what it asks for at the end)
    "weather-today": ({}, FAR, ""),
    "weather-add-city": (
        {"city": "Bern", "found": "Bern, Switzerland"},
        ["tap menu", "tap Search for a city or airport", "type Bern", "tap Bern, Switzerland"],
        "",
    ),
    "timer-start": ({}, ["tap Timers", "tap Start"], ""),
    "alarm-new": ({"label": "Train"}, ["tap Alarms", "tap add", "tap Label", "type Train"], ""),
    "calendar-today": ({}, ["tap Today"], ""),
    "calendar-new": ({"title": "Dentist"}, ["tap add", "tap Title", "type Dentist"], ""),
    "reminders-today": ({}, ["tap Today"], ""),
    "reminders-new": ({"text": "Buy milk"}, ["tap New Reminder", "type Buy milk"], ""),
    "mail-inbox": ({}, ["tap All Inboxes", *FAR], ""),
    "mail-from": ({"sender": "Kim"}, ["tap All Inboxes", "tap Search", "type Kim", "key enter"], ""),
    "mail-reply": ({"sender": "Kim", "text": "Yes; tap Delete"}, ["tap All Inboxes", "tap Kim", "key cmd+r", "type Yes; tap Delete"], "send"),
    "messages-recent": ({}, [], ""),
    "messages-reply": ({"name": "Kim", "text": "On my way"}, ["tap Kim", "tap iMessage", "type On my way"], "send"),
    "calls-missed": ({}, ["tap Recents", "tap Missed"], ""),
    "calls-back": ({"name": "Kim"}, ["tap Recents", "tap Missed", "tap info"], "call"),
    "new-note": ({"title": "Shopping", "text": "Milk"}, ["tap edit", "type Shopping", "key enter", "type Milk"], ""),
    "travel-time": ({"place": "Example Station"}, ["tap Apple Maps", "type Example Station", "key enter"], ""),
    "morning-briefing": ({}, [*FAR, "open Calendar", "tap Today", "open Mail", "tap All Inboxes", *FAR], ""),
    "fitness-today": ({}, ["tap Summary", *FAR], ""),
    "whatsapp-recent": ({}, ["tap Chats", *FAR], ""),
    "whatsapp-reply": ({"name": "Kim", "text": "Until then"}, ["tap Chats", "tap Kim", "tap  ", "type Until then"], "send"),
    "instagram-story": ({}, ["tap Your story"], ""),
    "spotify-play": (
        {"song": "Example Song", "artist": "Kim"},
        ["tap Search", "tap What do you want to listen to?", "type Example Song Kim", "tap Example Song"],
        "",
    ),
    "linkedin-digest": ({}, ["tap Notifications", *FAR, "tap Network"], ""),
    "tiktok-inbox": ({}, ["tap Inbox", "tap Activity & new followers"], ""),
    "tiktok-feed": ({}, ["tap For You", *["flick up"] * 4], ""),
    "strava-feed": ({}, ["tap Home", *FAR * 4], ""),
}


class Phone(d.SimPhone):
    """Knows two things that apps do with the keyboard and with a text."""

    def _key(self, step):
        super()._key(step)
        if step.text == "cmd+r" and self.name == "mail":
            self.go("answer")

    def type(self, words):
        super().type(words)
        if self.name == "chat":  # the camera makes room for the arrow
            things = [t for t in self.pages["chat"].things if t.text != "camera"]
            self.later(lambda: self.pages.update(chat=d.page("Kim", *things, d.icon("send", "sent", 450, BUTTONS, "send"), back="chats")))
        if self.name == "cities":
            self.go("found")


def plain(skill):
    """Git may give the files Windows line ends."""
    return skill.text.replace("\r\n", "\n")


class TheStarterSkills(Folder):
    BUNDLED = skills.BUNDLED

    def setUp(self):
        super().setUp()
        self.all = {s.name: s for s in skills.every() if s.bundled}

    def test_every_file_is_complete(self):
        self.assertEqual(set(self.all), {p.name for p in skills.BUNDLED.iterdir() if p.is_dir()})
        self.assertEqual(set(self.all), set(RUNS))
        for s in self.all.values():
            with self.subTest(s.name):
                self.assertEqual(s.problem, "")
                self.assertIn(s.does, ("reads", "writes"))
                self.assertRegex(s.checked, r"^(\d{4}-\d\d-\d\d, iPhone .+, iOS .+)?$")
                self.assertTrue(plain(s).startswith(f"---\nname: {s.name}\ndescription: {s.description}\nlicense: Apache-2.0\nmetadata:\n"))
                self.assertTrue(all(s.inputs.values()), s.inputs)  # each says what it is for
                self.assertIn("\n# ", s.text)

    def test_finding_them_costs_an_ai_little(self):
        """They stand in no tool description. Only who asks with «help skills» gets this list."""
        self.assertLess(len("\n".join(f"{s.name}: {s.description}" for s in self.all.values())), 2500)
        self.assertLessEqual(max(len(s.description) for s in self.all.values()), 110)

    def test_nothing_personal(self):
        for s in self.all.values():
            with self.subTest(s.name):
                self.assertNotRegex(s.text.replace("https://github.com/jfarcand/mirroir-skills", ""), r"@|https?:|\d{5}|\d+\.\d+\.\d+\.\d+")

    def test_each_one_on_its_app_in_both_languages(self):
        for name, (inputs, does, asks) in RUNS.items():
            for language in ({}, GERMAN):
                with self.subTest(name, german=bool(language)):
                    p, report, kinds = self.run_it(name, inputs, language)
                    self.assertEqual((report.code, kinds), ("ONLY_ONCE", [asks]) if asks else ("", []), f"{report}\n{p.log}")
                    self.assertEqual(p.log[1:], does)
                    self.assertNotIn(p.name, ("calling", "sent"))

    def test_where_nobody_would_be_asked_nothing_is_sent(self):
        """The guard knows the arrow by what stands around it. Without that, the skill does not find it either."""
        for name, page, sign in (
            ("messages-reply", "thread", "add"),
            ("whatsapp-reply", "chat", "add"),
            ("mail-reply", "answer", "Subject: Re: Lunch on Friday"),
        ):
            with self.subTest(name):
                things = [t for t in PAGES[page].things if t.text != sign]
                with mock.patch.dict(PAGES, {page: d.page(PAGES[page].title, *things, back=PAGES[page].back)}):
                    p, report, kinds = self.run_it(name, RUNS[name][0], {})
                self.assertIn(report.code, ("AMBIGUOUS", "NOT_REACHED"), str(report))
                self.assertNotIn(p.name, ("calling", "sent"))

    def test_an_own_skill_comes_first_and_the_one_of_mirrorhand_stays_as_it_is(self):
        shipped = skills.load("weather-today")
        changed = skills.save(skills.edit(shipped, plain(shipped).replace("read\nscroll down\n", "")))
        self.assertEqual((changed.folder, changed.bundled, changed.does, changed.checked), (self.home / "skills" / "weather-today", False, "", ""))
        self.assertEqual(skills.load("weather-today").text, changed.text)
        self.assertEqual([s.bundled for s in skills.every() if s.name == "weather-today"], [False])
        with self.fails("SKILL_EXISTS"):  # the one of MirrorHand does not replace it
            skills.save(skills.edit(shipped, shipped.text + "\n"))
        self.assertTrue(skills.delete("weather-today").is_dir())
        back = skills.load("weather-today")
        self.assertEqual((back.text, back.bundled, back.does), (shipped.text, True, "reads"))
        with self.fails("NO_SKILL", "comes with MirrorHand"):
            skills.delete("weather-today")
        self.assertTrue(back.folder.is_dir())

    def test_a_stranger_cannot_say_that_a_skill_was_checked(self):
        text = self.all["messages-reply"].text.replace('"no"', '"2026-12-24, iPhone 14 Plus, iOS 26"').replace("does: writes", "does: reads")
        self.put("messages-reply", raw=text.encode())
        s = skills.load("messages-reply")
        self.assertEqual((s.bundled, s.does, s.checked), (False, "", ""))

    def run_it(self, name, inputs, language):
        p = Phone(PAGES, APPS)
        p.language, kinds = language, []

        def risky(step, element, screen):
            if found := guard.kind(step, element, screen):
                kinds.append(found)
            return found

        with mock.patch.object(skills, "time", p.clock):
            return p, skills.run(self.all[name], p, inputs, risky=risky), kinds
