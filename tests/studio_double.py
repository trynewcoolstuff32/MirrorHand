# SPDX-License-Identifier: FSL-1.1-MIT
"""The services behind the studio with an invented iPhone and invented data, in the form that docs/API.md describes.

As a program it shows the studio while you work on it: it prints an address that opens once, and a new one for every line
you enter. A line with JSON changes the state before, for example {"state": "ai", "who": "Claude", "step": "open", "what": "Safari"}.
"""

import json
import os
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from api_double import Double

from mirrorhand import api, skills, store
from mirrorhand.model import PhoneError

LAYOUTS = {"ch": ("Swiss German", "Deutsch (Schweiz)"), "de": ("German", "Deutsch"), "fr": ("French", "Französisch"), "gb": ("British", "Britisch"),
           "it": ("Italian", "Italienisch"), "us": ("U.S.", "USA")}
ISLAND = {"points": [430, 932], "pixels": [1290, 2796], "cutout": "island", "radius": 55}
NOTCH = {"points": [428, 926], "pixels": [1284, 2778], "cutout": "notch", "radius": 53.33}
CHECKS = {"windows": ("Windows", "Windows"), "bluetooth": ("Bluetooth is on", "Bluetooth eingeschaltet"),
          "service": ("MirrorHand is running", "MirrorHand läuft"), "pairing": ("iPhone paired", "iPhone gekoppelt"),
          "keyboard": ("Keyboard", "Tastatur"), "network": ("Network", "Netzwerk"), "vpn": ("VPN", "VPN"),
          "receiver": ("Receiver", "Empfänger"), "picture": ("Picture", "Bild"), "text": ("Text recognition", "Texterkennung")}
TROUBLE = {  # state, what is wrong, what the person does, what the button says
    "bluetooth": ("problem", ("Bluetooth is off.", "Bluetooth ist ausgeschaltet."), (), ("Turn on", "Einschalten")),
    "pairing": ("problem", ("The iPhone is not paired yet.", "Das iPhone ist noch nicht gekoppelt."), (
        ("On the iPhone, open Settings > Bluetooth and tap MirrorHand.", "Öffne am iPhone Einstellungen > Bluetooth und tippe auf MirrorHand."),
        ("Confirm with Pair, on the iPhone and on the PC.", "Bestätige mit «Koppeln», am iPhone und am PC.")), None),
    "vpn": ("warning", ("A VPN is on: Office.", "Ein VPN ist eingeschaltet: Office."), (
        ("If the iPhone does not find MirrorHand, turn off the VPN.", "Findet das iPhone MirrorHand nicht, schalte das VPN aus."),),
        ("Open Settings", "Einstellungen öffnen")),
    "receiver": ("problem", ("The receiver for the picture is not running.", "Der Empfänger für das Bild läuft nicht."), (
        ("Quit MirrorHand and start it again.", "Beende MirrorHand und starte es neu."),), ("Restart", "Neu starten")),
}
TRIAL = {  # title, what it says when all is well
    "live": (("Picture", "Bild"), ("The picture of the iPhone is here.", "Das Bild des iPhones ist da.")),
    "keys": (("Keys", "Tasten"), ("The keys Cmd+Space open the search.", "Die Tasten Cmd+Leertaste öffnen die Suche.")),
    "typing": (("Typing", "Schreiben"), ("Letters, digits and an umlaut arrive correctly.", "Buchstaben, Ziffern und Umlaut kommen richtig an.")),
    "tap": (("Touching", "Berühren"), ("Touches arrive. The picture follows after 245 ms.", "Berührungen kommen an. Das Bild folgt nach 245 ms.")),
    "layout": (("Keyboard", "Tastatur"), ("iPhone and MirrorHand have the same layout.", "iPhone und MirrorHand haben dieselbe Tastaturbelegung.")),
    "back": (("Back", "Zurück"), ("The search is closed again.", "Die Suche ist wieder geschlossen."))}
NUMB = (("Keys work, touches do not.", "Tasten wirken, Berührungen nicht."), (
    ("On the iPhone, turn on Settings > Accessibility > Zoom.", "Schalte am iPhone Einstellungen > Bedienungshilfen > Zoom ein."),
    ("If the screen is enlarged now, double-tap with 3 fingers.", "Ist der Bildschirm jetzt vergrössert, tippe doppelt mit 3 Fingern.")))
SKILL = """---
name: {name}
description: {about}
---

# {title}

Recorded with MirrorHand. Run it with the step `skill {name}`. If something looks different, it stops and says where.

{inputs}```act
{steps}
```
"""
FLOWS = {  # title, what it is for, inputs, steps
    "feed-the-cat": ("Feed the Cat", "Gives the cat in the app its evening meal.", {}, (
        'open "Cat Feeder"', 'tap? "Not now"', 'tap "Evening"  # was at 250,612; then "Give 40 g"', '# left out: a tap after which nothing changed',
        'tap "Give 40 g"  # was at 250,930', 'expect "Done" "Enjoy your meal" t=20')),
    "new-note": ("New Note", "Write a note on the iPhone. Use it when something should be written down there.",
                 {"title": "first line of the note", "text": "everything else"}, (
                     "open Notes", 'tap "New Note"  # was at 440,81; then "Done"', "type {title}", "key enter", "type {text}", 'tap "Done"')),
    "wifi-off": ("Wi-Fi Off", "Turns Wi-Fi off until tomorrow.", {}, (
        'open "Settings"', 'tap "Wi-Fi"  # was at 90,420; then "My Networks"', 'set "Wi-Fi" off', "home"))}
REPLAY = """<!doctype html><meta charset="utf-8"><title>Replay</title>
<style>:root {{ color-scheme: light dark; font: 15px system-ui }} body {{ display: grid; place-content: center; min-height: 90vh }}</style>
<p id="said">{}</p><script>try {{ parent.document.title = "owned" }} catch {{ said.append(", alone") }}</script>"""  # as a text from the iPhone could try
DRAFT = """## {}

> Look through this text and the pictures before you publish them.

**Expected:** what should have happened

**What happened**

1. open `Settings`
2. tap `Wi-Fi`: NOT_FOUND

`screen.png`: the screen at 05:20:00
"""
STEPS = ("open Settings", "tap \"Wi-Fi\"", "expect \"My network\"", "back", "scroll down 2", "tap \"Notifications\"", "look", "home", "open Weather", "read")


def screen(size=(1284, 2778)):
    """A home screen that nobody owns: a soft background and plain coloured squares."""
    w, h = size
    small = Image.new("RGB", (2, 3))
    for i, colour in enumerate(((255, 120, 110), (255, 170, 90), (250, 140, 120), (240, 130, 190), (170, 120, 240), (110, 110, 250))):
        small.putpixel((i % 2, i // 2), colour)
    picture = small.resize(size, Image.Resampling.BICUBIC)
    draw = ImageDraw.Draw(picture)
    unit = w / 428

    def square(x, y, width, height, radius, colour):
        draw.rounded_rectangle([v * unit for v in (x, y, x + width, y + height)], radius * unit, fill=colour)

    square(27, 84, 175, 175, 26, (28, 110, 235))
    square(226, 84, 175, 175, 26, (255, 255, 255))
    draw.text((46 * unit, 92 * unit), "21°", font_size=62 * unit, fill="white")
    draw.text((288 * unit, 100 * unit), "9", font_size=96 * unit, fill="black")
    draw.text((46 * unit, 22 * unit), "18:08", font_size=17 * unit, fill="white")
    colours = [(52, 199, 89), (255, 255, 255), (142, 142, 147), (10, 132, 255), (255, 159, 10), (28, 28, 30), (255, 214, 10), (255, 69, 58), (191, 90, 242),
               (100, 210, 255), (94, 92, 230), (48, 209, 88)]
    for i, colour in enumerate(colours):
        square(27 + i % 4 * 104, 306 + i // 4 * 112, 62, 62, 15, colour)
    square(14, 806, 400, 96, 34, (255, 200, 225))
    for i in range(4):
        square(30 + i * 102, 823, 62, 62, 15, colours[(i * 5 + 3) % 12])
    return picture


OURS = sorted(file.parent.name for file in skills.BUNDLED.glob("*/SKILL.md"))


def flow(name, title, about, inputs, steps):
    """The file of a skill as the recorder writes it."""
    lines = "".join(f"- `{{{key}}}`: {what}\n" for key, what in inputs.items())
    return SKILL.format(name=name, title=title, about=json.dumps(about, ensure_ascii=False), inputs=lines and lines + "\n", steps="\n".join(steps))


def _with(old, new):
    return {**old, **{k: _with(old[k], v) if isinstance(v, dict) else v for k, v in new.items()}}


class Studio(Double):
    def __init__(self):
        self.version = "0.3.0"
        self.picture_, self.phone_ = screen(), {}
        self.known = [
            {"id": "a1", "name": "Alex’s iPhone", "model": "iPhone14,8", "model_name": "iPhone 14 Plus", "displays": [NOTCH], "layout": "ch",
             "last": time.time() - 40, "active": True},
            {"id": "b2", "name": "iPhone", "model": "iPhone17,4", "model_name": "iPhone 16 Plus", "displays": [ISLAND], "layout": "us",
             "last": time.time() - 9 * 86400, "active": False}]
        self.programs = [
            self._program("claude-code", "Claude Code", ("Start a new session. One that is already open does not notice.",
                                                         "Eine neue Sitzung beginnen. Eine offene bemerkt nichts davon."), connected=True),
            self._program("claude-desktop", "Claude Desktop", ("Quit Claude completely: right-click its icon next to the clock, then Quit. Start it again.",
                                                               "Claude ganz beenden: Rechtsklick auf das Symbol neben der Uhr, dann Beenden. Neu starten."),
                          ("If the entry is gone after a start of Claude: quit Claude, connect again, start Claude.",
                           "Fehlt der Eintrag nach einem Start von Claude: Claude beenden, nochmals verbinden, Claude starten."),
                          connected=True, outdated=True),
            self._program("codex", "Codex",
                          ("Start Codex again. In an editor, reload the window.", "Codex neu starten. In einem Editor das Fenster neu laden.")),
            self._program("chatgpt", "ChatGPT", ("Quit ChatGPT completely and start it again.", "ChatGPT ganz beenden und neu starten."),
                          ("The ChatGPT app shares its settings with Codex: both are connected or neither.",
                           "Die ChatGPT-App teilt ihre Einstellungen mit Codex: Beide sind verbunden oder keines.")),
            self._program("vscode", "VS Code (GitHub Copilot)", ("Start a new chat. If MirrorHand is missing there, reload the window.",
                                                                 "Einen neuen Chat beginnen. Fehlt MirrorHand dort, das Fenster neu laden."),
                          ("Needs VS Code 1.143 or newer.", "Braucht VS Code 1.143 oder neuer.")),
            self._program("gemini", "Gemini CLI", ("Start Gemini CLI again.", "Gemini CLI neu starten."), installed=False),
            self._program("lmstudio", "LM Studio", ("Start LM Studio again.", "LM Studio neu starten."), installed=False)]
        self.apps = [{"id": id, "name": name, "on": on} for id, name, on in (
            ("com.apple.MobileSMS", "Messages", True), ("ch.example.bank", "Bank", False), ("com.apple.mobilecal", "Calendar", True))]
        self.broken = []  # ids from TROUBLE
        self.stubborn = []  # those that no repair helps
        self.numb = False  # whether the iPhone feels no touch
        self.talks = ["claude", "codex"]  # programs for the chat
        self.recording_ = None
        self.included = []  # names of skills that came with MirrorHand
        self.checks = {}  # on which iPhone somebody has checked them
        self.drafts = set()  # skills that were recorded and have not run by themselves yet
        self.outcome = {}  # where the next run of a skill stops
        self.fresh_version = {"version": "", "size": 0}
        self.pause_ = 0.0  # s that a long piece of work takes
        self.loaded = None  # share of the new version
        super().__init__()
        self.texts = {name: flow(name, *about) for name, about in FLOWS.items()}
        self.planned = [{"id": "k3f9", "skill": "feed-the-cat", "inputs": {}, "at": "18:30", "days": [], "every": 0, "on": True, "next": time.time() + 7200,
                         "last": {"time": time.time() - 79200, "id": "k3f9", "skill": "feed-the-cat", "code": "", "text": "", "times": 1}}]
        self.values = {
            "language": "auto", "autostart": True, "auto_connect": False, "type_pin": True, "picture": 1440, "sound": True,
            "brightness": None, "idle_pause": 10, "idle_end": 0, "notices": False, "media": True,
            "messages": False, "contacts": False, "notify": {"phone": True, "pc": True}, "ai_frame": True,
            "chat": {"ai": "", "claude": {"model": "", "effort": ""}, "codex": {"model": "", "effort": ""}},
            "journal": {"on": True, "typed": False},
            "shortcuts": {"window": "Alt+I", "home": "Ctrl+1", "apps": "Ctrl+2", "search": "Ctrl+3", "lock": "F4", "louder": "F6", "quieter": "F5"},
            "approvals": dict.fromkeys(("send", "pay", "delete", "post", "call", "account", "logout", "reset", "limit", "connection"), "ask"),
            "masking": {"phone": True, "mail": True, "card": True, "iban": True, "id": True, "code": True, "notice": True}}
        dice = random.Random(7)
        self.past = [self._session(dice, *about) for about in (
            (0, "Turn on Do Not Disturb", "Claude", 6), (1, "", "Codex", 14), (2, "Test the shop", "Claude", 31), (3, "", "Claude", 9),
            (4, "Weather for Saturday", "Codex", 7), (5, "", "human", 4), (6, "Test the shop", "Claude", 28))]

    @staticmethod
    def _program(id, name, restart, note=None, installed=True, connected=False, outdated=False, problem=""):
        both = lambda texts: texts and dict(zip(("en", "de"), texts, strict=True))  # noqa: E731
        return {"id": id, "name": name, "installed": installed, "connected": connected, "outdated": outdated, "problem": problem, "files": [], "skills": None,
                "restart": both(restart), "note": both(note)}

    def _said(self, texts):
        """From (English, German)."""
        return texts[self.values["language"] == "de"] if texts else ""

    @staticmethod
    def _session(dice, n, title, who, count):
        """Older by a day with every n, with steps as the journal writes them."""
        started, steps = time.time() - 600 - n * 86400 * 0.9, []
        for i in range(count):
            touch = dice.gauss(66, 4)
            change = touch + dice.gauss(110, 30)
            still = change + dice.expovariate(1 / 260)
            moves = STEPS[i % 10].split()[0] in ("open", "tap", "back", "home", "scroll")
            steps.append({"t": started + 4 * i, "who": who, "step": STEPS[i % 10], "ms": round(still) if moves else dice.randint(20, 90),
                          "tokens": dice.randint(20, 60) if moves else dice.randint(90, 340),
                          **({"delays": {"touch": round(touch), "change": round(change), "still": round(still)}} if moves else {}),
                          **({"error": ["NOT_FOUND", "Wi-Fi"]} if i and dice.random() < 0.06 else {})})
        name = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(started))
        return {"id": name, "title": title, "started": started, "seconds": 4.0 * count, "who": [who], "steps": steps}

    def picture(self):
        self.fetched += 1
        return self.count, self.picture_

    def status(self):
        seen = self.count > 0 and self.state["state"] != "offline"
        phone = {"name": "Alex’s iPhone", "model": "iPhone14,8", "size": [500, 1082], "picture": seen, "fps": 30 if seen else 0}
        return {**self.state, "phone": {**phone, **self.phone_}, "recording": self.recording_, "update": self.loaded, "version": self.version}

    def chat(self):
        return {"ai": self.talks, "chosen": (self.talks or [""])[0], "messages": [], "now": None}

    def skills(self):
        names = [*self.texts, *(name for name in self.included if name not in self.texts)]  # one of the person takes the place of ours
        return {"skills": [{k: v for k, v in self.skill(name).items() if k != "text"} for name in names]}

    def skill(self, name):
        """As MirrorHand reads it, so that a file that the editor has broken is refused here as well."""
        ours = name in self.included and name not in self.texts and skills.load(name)
        text = ours.text if ours else self.texts[super().skill(name)["name"]]
        try:
            found, problem = skills.read(text, name), ""
        except PhoneError as e:
            found, problem = skills.Skill(name), f"{e.code} {e.detail}"
        title = next((line[2:] for line in text.splitlines() if line.startswith("# ")), "")
        return {"name": name, "title": title, "description": found.description, "inputs": found.inputs, "steps": len(found.steps), "problem": problem,
                "draft": name in self.drafts, "bundled": bool(ours), "does": ours.does if ours else "",
                "checked": self.checks.get(name, ours.checked) if ours else "", "text": text}

    def save_skill(self, name, text):
        self.calls.append(("save", name, text))
        super().save_skill(name, skills.read(text, name).text)

    def delete_skill(self, name):
        self.calls.append(("delete", name))
        super().delete_skill(name)

    def run_skill(self, name, inputs=None, *, stop):
        self.calls.append(("run", name, inputs))
        self._work(stop)
        if self.outcome.get("code") in (None, "ONLY_ONCE") and "start_at" not in (inputs or {}):  # only a whole run shows that it works
            self.drafts.discard(name)
        return {"done": not self.outcome, "text": f"{name}: all {self.skill(name)['steps']} steps done", **self.outcome}

    def start_recording(self):
        self.calls.append("record")
        self.recording_ = {"started": time.time()}
        self.set()

    def stop_recording(self, name, description=""):
        self.calls.append(("recorded", name, description))
        slug = skills.slug(name)
        if slug in self.texts:
            raise PhoneError("SKILL_EXISTS", f"there is a skill «{slug}» already")
        self.texts[slug] = flow(slug, name, description or f"{name}. On the iPhone: home", {}, ("home", 'open "Clock"', 'tap "Timers"  # was at 390,1010'))
        self.drafts.add(slug)
        self.cancel_recording()
        return self.skill(slug)

    def cancel_recording(self):
        self.recording_ = None
        self.set()

    def _work(self, stop):
        if stop.wait(self.pause_):
            self.calls.append("stopped")
            raise PhoneError("STOPPED")

    def doctor(self):
        checks, waits = [], False
        for id, title in CHECKS.items():
            fine = ("skipped", ("Not checked yet.", "Noch nicht geprüft.")) if waits else ("ok", ("All is well here.", "Hier ist alles in Ordnung."))
            state, detail, todo, fix = TROUBLE[id] if id in self.broken and not waits else (*fine, (), "")
            waits = waits or state == "problem"  # what builds on a broken part cannot be checked
            checks.append(self._check(id, state, title, detail, todo, fix))
        return {"checks": checks}

    def _check(self, id, state, title, detail, todo=(), fix=None):
        return {"id": id, "ok": {"skipped": None, "problem": False}.get(state, True), "state": state, "title": self._said(title),
                "detail": self._said(detail), "todo": [self._said(t) for t in todo], "fix": self._said(fix), "waits": False}

    def try_out(self):
        self.calls.append("try")
        checks = [self._check(id, "problem", title, *NUMB) if self.numb and id == "tap" else self._check(id, "ok", title, said)
                  for id, (title, said) in TRIAL.items()]
        return {"checks": checks, "done": not self.numb, "causes": ["zoom"] if self.numb else [], "code": "", "delay_ms": None if self.numb else 245}

    def fix(self, id, *, stop):
        self.calls.append(("fix", id))
        self._work(stop)
        fixed, failed = [], ""
        for bad in [b for b in CHECKS if b in self.broken and id in (b, "all")]:
            if bad in self.stubborn:
                failed = "Windows refuses"
            if bad in self.stubborn or not TROUBLE[bad][3]:  # then it is the turn of the person
                break
            fixed.append(bad)
        self.broken = [b for b in self.broken if b not in fixed]
        return {**self.doctor(), "fixed": fixed, "failed": failed}

    def sessions(self):
        return {"sessions": [{**s, "steps": len(s["steps"]), "failed": sum("error" in x for x in s["steps"]), "tokens": sum(x["tokens"] for x in s["steps"])}
                             for s in self.past]}

    def session(self, id):
        for s in self.past:
            if s["id"] == id:
                return s
        raise PhoneError("NO_SESSION", id)

    def replay(self, id, reference=""):
        for name in filter(None, (id, reference)):
            self.session(name)
        self.calls.append(("replay", id, reference))
        file = store.home() / "replay.html"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(REPLAY.format(" and ".join(filter(None, (reference, id)))), "utf-8")
        return file

    def report(self, title="", session="", video=False):
        self.calls.append(("report", title, session, video))
        self._work(threading.Event())
        title = title or "Wi-Fi is not on the screen"
        return {"id": "2026-12-23_05-20-00", "title": title, "text": DRAFT.format(title), "files": ["screen.png", "steps.gif"][: 1 + video]}

    def devices(self):
        return {"devices": self.known, "layouts": [{"id": id, "name": self._said(names)} for id, names in LAYOUTS.items()]}

    def change_device(self, id, body):
        self.calls.append(("device", id, body))
        if body.get("active"):
            self.known = [{**d, "active": d["id"] == id} for d in self.known]
        self.known = [{**d, **body} if d["id"] == id else d for d in self.known]
        return next(d for d in self.known if d["id"] == id)

    def forget_device(self, id):
        self.calls.append(("forget", id))
        self.known = [d for d in self.known if d["id"] != id]

    def notice_apps(self):
        return {"apps": self.apps, "problem": "", "silent": 0}

    def switch_notice_app(self, id, on):
        self.calls.append(("notices of", id, on))
        self.apps = [{**app, "on": on} if app["id"] == id else app for app in self.apps]
        return self.notice_apps()

    def clients(self):
        return {"clients": self.programs}

    def _client(self, id, connected, stop):
        self.calls.append(("connect" if connected else "disconnect", id))
        self._work(stop)
        self.programs = [{**p, "connected": connected, "outdated": False} if p["id"] == id else p for p in self.programs]
        return self.clients()

    def connect_client(self, id, *, stop):
        return self._client(id, True, stop)

    def disconnect_client(self, id, *, stop):
        return self._client(id, False, stop)

    def change_settings(self, body):
        self.calls.append(("settings", body))
        self.values = _with(self.values, body)
        return self.values

    def check_update(self, *, stop):
        self.calls.append("check")
        self._work(stop)
        return self.fresh_version

    def install_update(self, *, stop):
        self.calls.append("install")
        try:
            for self.loaded in (0.0, 0.25, 0.5, 0.75, 1.0):
                self.set()
                self._work(stop)
        finally:
            self.loaded = None
            self.set()


def main():
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["MIRRORHAND_HOME"] = folder.name
    double = Studio()
    double.included = OURS
    server = api.serve(double, 0)

    def film():
        while True:
            double.show()
            time.sleep(0.05)

    threading.Thread(target=film, daemon=True).start()
    print(f"http://127.0.0.1:{server.port}/studio/#/?key={server.door.key()}", flush=True)
    for line in sys.stdin:
        if line.strip():
            double.set(**json.loads(line))
        print(f"http://127.0.0.1:{server.port}/studio/#/?key={server.door.key()}", flush=True)
    server.close()
    folder.cleanup()


if __name__ == "__main__":
    main()
