# SPDX-License-Identifier: FSL-1.1-MIT
"""Uses the iPhone as a person does: look, touch, see whether something has happened.

Every step waits for its own effect and until the screen holds still, so the next one never hits a page that is still
sliding in. A step that names a text waits for it. A step that finds nothing, or several things, says so and touches
nothing. Nothing is ever sent without a live picture, and nothing is ever sent twice: it might buy twice.
"""

import contextlib
import dataclasses
import itertools
import math
import re
import time

from mirrorhand import cards, eyes, find, ocr, pages, spotlight, store, turning, wheels
from mirrorhand.eyes import Eyes
from mirrorhand.link import Link
from mirrorhand.memory import Memory
from mirrorhand.model import WIDTH, Element, Outcome, PhoneError
from mirrorhand.steps import KEYBOARD, Target, about, quote

TOP = 10_000  # touch coordinates of the control port
TICK = 0.012  # s between two points of a moving finger
STOP = 0.06  # s the finger rests before it lifts, so that the page does not roll on
SETS_OUT = 16, 4  # units, places: with this small step a finger begins to roll a page, and so long it stays there. iOS moves the page only from the
# first place on that it notices more than 10 points away. Whatever came before is lost, and that was up to 236 of 556 points
PAGE = 0.6  # of the height is one step of «scroll»: enough of the old page stays to go on reading
PAGES = 30  # «scroll to» gives up after so many in each direction
PART = 0.5  # of the height is one step of «read all»: a line has to be seen twice, both times away from the bars
READING, FORTH = 30.0, 0.6  # s for «read all», and the share of it for the way down if it has to go back up
MOST = 12_000  # characters of a page, about 3000 tokens; then an AI has to say whether it wants more
SHORT = 1.0  # s to wait for a text on a page that has long been there
FRESH = 1.5  # s to wait for it after something has last moved
LOADS = 5.0  # s after the last touch in which a page may still be loading
STAYS = 4  # units; what was read twice in a row and has moved no further is in its place
EDGE = 0.13  # of the height at the top and at the bottom, where bars may cover the page
TILE = 55  # units on the iPhone of devices.MEASURED; the icon of an app is larger, a symbol in a bar is smaller
ROW = 4  # icons side by side make a home screen
STEP = 112, 122  # units from one to the next, on every iPhone. Apps to share something with stand closer
DOCK = 0.85  # of the height; further down it is a home screen even with a single row
WAVE = 0.6  # s after a touch until the next page comes; before that the button only shows that it was pressed
HOME = 1.0  # s until the Home key has an effect: iOS waits whether it is pressed once more
HOMES = 4  # presses until the home screen is there: from the search over an app it takes two
_WHAT = re.compile(r"(?i)(?:the\s+)?(.*?)(?:(?:^|\s+)(button|icon|tab|field|box|switch|toggle|app|option|row|link|section|entry))?")
EARLY = 0.05  # s; the first effect of a touch or a key came after 100 to 300 ms, so what moves sooner is something else
BLIND = 1.0  # s to wait for an effect as long as not even an unchanged picture has come: maybe they are late
DEAF = 0.2  # s after closing the search in which the iPhone ignores the keys that open it
TYPING = 0.7  # s until a typed name stands in the search
OFFERS = 2.5  # s until it has found something
AGAIN, LEAVES = 0.4, 1.5  # s after the first and the second touch until it has made way for the app
SOON = 0.6  # s in which only its first row is read; most apps are there after 0.4
CORNER = 90, 0.15  # units, share of the height: here stands the arrow back
OFFER = 330, 48  # units as for TILE: a button right of here, and so close to a name above or below, is that of the App Store
MARKED = 0.4  # s until the marking of a text shows
SIDE = 10  # units; no text begins so close to the edge, but a marked row does
BLINK = 0.4  # s; for half a second the cursor is there, for the next one it is not
SHOWN = 0.6  # s after which it must have come or gone once
TINY = {*" .,:;'´`|!ilIjt1-_·"}  # signs that change as little of the picture as the cursor
TURNS = 0.7  # s more for a switch that turns only once its app has done its part
MISREAD, ELSEWHERE = 0.2, 0.6  # share of odd signs in a typed text: up to the first the recognition is to blame, from the second on it stands out of sight
CALLED = "apps.json"  # what the iPhone calls the apps that were asked for by their English names
COVERED = 7.0  # s; a notification stays for about 5 in front of the title of a page
PRESSES = re.compile(r"(?i)\b(enter|return|space|delete|del|backspace|forward_?delete|d)\b")  # keys that send, delete or press a button: not unseen
TOUCHES = {"tap", "hold", "double", "set", "drag", "swipe", "flick", "pinch", "scroll", "back", "rotate", "pick"}  # with a finger: it has to know how it lies
NUDGE = 60  # units by which a finger takes something along to find that out, on an iPhone on its side
HOLDS = 0.1  # s between two reports of a finger that holds it there; without any for a second, the service would lift it
SLIPS = 15  # units by which a page may have gone further or less far than the finger
LETS_GO = 82  # units; a finger that lifts so far from a button does not press it
TURNED = 2.5  # s until an app has turned
MENU = 2.0  # s until the next page of the menu of AssistiveTouch is there
CARDS = 12  # so many times «close» moves the cards in the app switcher to the right, to find an older app
CARD = 0.55  # of the height; here the finger lies on a card, below its name
LIFT = 90  # units by which it lifts a card to see which name goes along. A card that is let go there comes back
PICKING = 30.0  # s after which «pick» gives up. A wheel with years or countries needs some of them
RUN, PER_ROUND = 10, 40  # rows that a finger turns a wheel at most at once, and before it is read again
SNAPS = 0.15, 0.2  # s the finger rests on a wheel before it lifts, because a wheel that is thrown stops somewhere else; s until it slides into place
UNCLEAR = "the iPhone lies on its side and nothing shows which way, so nothing was pressed: home"
MOVED = "the page has changed by itself, and the iPhone may lie the other way now, so nothing was pressed: look"
NO_DOT = "nothing on the screen looks like the dot of AssistiveTouch, and only its menu turns an app: ask the person to turn it on, " \
    "Settings > Accessibility > Touch > AssistiveTouch"
KEYS = "as long as AssistiveTouch is on, the search, shortcuts and capital letters do not arrive"
NOTHING = "nothing changed"
WRITES = "a text field is active: type adds to its text, clear empties it"
OTHERWISE = "the screen has changed while the person was being asked, so a yes does not count: look, and if the step is still right, repeat it"
LATE = "the PC is very busy, so the key may have counted twice: look"
HELD = "the PC is very busy, so this may have counted as a long press: look"
ADDRESS = re.compile(r"(?i)https?://\S+|([\w-]+\.)+([a-z]{2,}|\d{1,3})(:\d+)?([/?#]\S*)?")


def glide(x1, y1, x2, y2, ms):
    """The way of a finger that slows down, so that the page stops where the finger does."""
    n = max(2, round(ms / 1000 / TICK))
    return [(x1 + (x2 - x1) * p, y1 + (y2 - y1) * p) for i in range(n + 1) for p in [1 - (1 - i / n) ** 2]]


def _brief(text):
    """Its first words, enough to find it again."""
    return text if len(text) <= 40 else text[:40].rpartition(" ")[0] or text[:40]


def _on_time(text):
    """The name without the hourglass that iOS puts in front of it when Screen Time keeps the app closed. It is read as «X», perhaps as another sign.
    A digit or another letter belongs to the name."""
    return re.sub(r"^(?:[xX]|[^\w\s])\s+", "", text)


def _bare(text):
    """(the name, what it is) in «the Wi-Fi button». A small model writes it so, although only the name stands on the screen."""
    m = _WHAT.fullmatch(text)
    return (m[1], (m[2] or "").lower()) if m else (text, "")


class Phone:
    """model.Phone for a real iPhone. Not for several threads at once."""

    def __init__(self, who="AI", eyes=None, link=None, veil=None, check=None, paste=None):
        """who: the name a person sees. veil: Screen -> Screen, hides what this user of the iPhone may not see.
        check: (step, element, screen, agreed), called before every touch. Raises PhoneError if a person does not want it, and returns
        what they have agreed to, if they had to be asked. With agreed it asks nobody, and returns None if that is something else by now.
        paste: puts a text into the clipboard of the iPhone."""
        self.eyes, self.link, self.memory = eyes or Eyes(), link or Link(who), Memory()
        self.veil, self.check, self.paste = veil or (lambda screen: screen), check, paste
        self._called = store.load(CALLED, {})
        self.meanwhile = lambda: None  # called again and again while a step waits; whatever it raises ends the step
        self.eyes.meanwhile = lambda: self.meanwhile()
        self.delays = {}  # ms of the last step until the touch was delivered, the picture changed and held still
        self.changed = None  # whether the last step has changed anything on the screen, None if it has touched nothing
        self.writes = False  # the last touch has made a text field active
        self._cursor = False  # one has been blinking since before the last step
        self._began = 0.0
        self._acted = -math.inf  # when something was last touched
        self._raw = self._screen = None
        self._looked = False
        self._lies, self._side = turning.Side(), ""  # which way it lies, and what counts for the step that runs now

    # What others use

    @property
    def bare(self):
        """What the last step has seen, without the veil. None if it did not look."""
        return self._raw if self._looked else None

    def screen(self, loaded=True):
        raw, self._looked = self.eyes.screen(loaded=loaded), True
        if raw is not self._raw:
            self._raw, self._screen = raw, self.memory.see(self.veil(raw))
        return self._screen

    def picture(self):
        return self.eyes.picture()

    def was_at_home(self):
        """Whether the home screen was in front the last time somebody looked. at_home() looks anew, and that can fail."""
        return self._raw is not None and self._is_home(self._raw)

    def stands_still(self, before, seconds=SHORT):
        """Whether the screen still looks as in this picture of eyes.still, also after so many seconds more: an effect may be late."""
        return not self._until(lambda: self.eyes.differs(before), seconds)

    def do(self, step):
        self._began = began = time.perf_counter()  # the step «paste» needs others in between
        self.delays, self.changed, self._looked, self._side = {}, None, False, ""
        work = getattr(self, f"_do_{step.name}", None)
        if not work:
            raise PhoneError("BAD_STEP", f"«{step.name}» is not something the iPhone can do")
        self._doing = {"step": step.name, "what": self._about(step)}
        self._still_mine()
        if step.name in TOUCHES or step.name == "read" and step.text:
            self._find_side(step)
        try:
            text, element = work(step) or ("", None)
        except PhoneError as e:
            if e.code != "NOT_FOUND" or not step.options.get("maybe"):
                raise
            text, element = "not there, skipped", None
        if self.changed and step.name not in ("tap", "type", "paste", "clear"):  # another page may have come
            self._cursor = False
        return Outcome(step, text, element, (time.perf_counter() - began) * 1000, self.changed)

    def _still_mine(self):
        """Fails while the person uses the iPhone: then an AI may not even look. A step that waits asks before each picture."""
        try:
            self.link("activity", **self._doing)
        except PhoneError:
            self._lies.forget()  # whoever has it in their hands may turn it
            raise

    def _about(self, step):
        """For the person who watches: a number means nothing to them."""
        with contextlib.suppress(PhoneError):
            if step.target and step.target.n:
                return self.memory.element(step.target.n).text[:40]
        return about(step)

    # Sending and watching

    def _send(self, cmd, wait=True, much=False, within=eyes.REACT, small=False, **fields):
        """Do something and wait until its effect holds still. False if the screen looks as before.
        much: the effect is another page. small: it is not, so do not wait whether one follows."""
        self.writes = False
        moved = self._sent(cmd, wait, much, within, small, fields)
        self.changed = self.changed or moved
        return moved

    def _sent(self, cmd, wait, much, within, small, fields):
        self.eyes.look()  # raises NO_PICTURE: nobody touches what nobody sees
        before, blind, sure = self.eyes.still, self.eyes.only_video, self._sure()
        try:
            return self._watched(cmd, wait, much, within, small, fields, before, blind)
        finally:
            if sure:
                self._lies.mine(time.perf_counter())

    def _watched(self, cmd, wait, much, within, small, fields, before, blind):
        self._cmd, self.answer = cmd, self.link(cmd, **fields)
        self._acted = time.perf_counter()
        self._note("touch")
        if blind:  # a video moves all the time. An effect shows only once it has given way to the screen
            if not self._until(lambda: not self.eyes.only_video, within + BLIND):
                return False
            self.eyes.settle()
            return True
        since = (self.answer.get("landed") or self._acted) + EARLY
        self.eyes.expect(self._acted)  # until now the finger has moved it, on a busy PC for so long that it would look like a film
        late = self._acted - since
        if not self.eyes.reacts(since, late + within, much) and (
                self.eyes.arrived > self._acted or not self.eyes.reacts(since, late + max(within, BLIND), much)):
            return False
        self._note("change")
        if not wait:
            return True
        self.eyes.settle()
        if not small and self.eyes.turned <= since and self.eyes.reacts(since, self._acted - since + WAVE, much=True):
            self.eyes.settle()
        self._note("still")
        return self.eyes.differs(before)  # a button that lit up and did nothing, a page that gave a little and came back

    def _note(self, what):
        self.delays[what] = round((time.perf_counter() - self._began) * 1000)

    @property
    def _wide(self):
        """The picture lies on its side."""
        return self.eyes.height < WIDTH

    @property
    def _bar(self):
        """Units at the upper edge that belong to the clock. On its side the iPhone shows none."""
        return 0 if self._wide else eyes.BAR

    def _at(self, x, y, guess=""):
        """Where the finger has to go for this point of the picture. guess: a side, for a touch that is to show whether it is right."""
        self.eyes.look()  # it may have been turned a moment ago
        self.eyes.need_screen()
        height, side = self.eyes.height, self._wide and (guess or self._side)
        if self._wide and not side:
            raise PhoneError("LANDSCAPE", UNCLEAR)
        if self._wide and not guess and not self._sure():
            raise PhoneError("CHANGED", MOVED)
        if not (0 <= x <= WIDTH and 0 <= y <= height + 1):
            raise PhoneError("BAD_STEP", f"the point {x:g} {y:g} is outside the screen, which is {WIDTH} wide and {height:.0f} high")
        return tuple(min(max(round(v * TOP), 0), TOP) for v in turning.finger(x / WIDTH, y / height, side))

    def _touch(self, x, y, small=False, guess="", **hold):
        x, y = self._at(x, y, guess)
        return self._send("touch", x=x, y=y, small=small, **hold)

    def _path(self, points, rest=0.0, guess="", small=False):
        return self._send("path", points=[self._at(x, y, guess) for x, y in points], pause=TICK, rest=rest, small=small)

    # Finding

    def _spot(self, target, step=None, kind=""):
        return self._spots([target], step, kind)[0]

    def _spots(self, targets, step=None, kind=""):
        """Where they all are in one picture. Waits for them while the page may still be loading, and asks whether the first one may be touched."""
        if not self.check and not kind and all(target.at for target in targets):
            return [find.Spot(*target.at) for target in targets]
        spots, screen = self._look_for(targets, kind)
        while step and self.check:
            seen, begin, before = self.eyes.moved, time.perf_counter(), spots[0].element
            if agreed := self.check(step, before, screen, None):
                return self._as_agreed(step, agreed, lambda: self._look_for(targets, kind))
            self.eyes.look()
            asked = time.perf_counter() - begin > WAVE  # a person; else a film has only gone on
            if self.eyes.moved == seen or self.eyes.restless and not asked:
                break
            spots, screen = self._look_for(targets, kind)
            now = spots[0].element
            if (before and (before.kind, before.text)) != (now and (now.kind, now.text)):
                raise PhoneError("CHANGED", OTHERWISE)
        return spots

    def _as_agreed(self, step, agreed, look):
        """Reads the screen anew after a yes, and returns where things are now. Fails if the yes was for something else. What cannot be read counts
        as something else, but a notification that hides it goes away. look() returns (spots, screen)."""
        end = time.perf_counter() + COVERED
        self.eyes.forget()  # small things that move all the time do not count as a movement, and one of them may be beside the title
        while True:
            seen, spots, problem = self.eyes.moved, None, PhoneError("CHANGED", OTHERWISE)
            try:
                spots, screen = look()
            except PhoneError as e:
                if e.code != "NOT_FOUND":
                    raise
                problem = e
            holds = spots is not None and self.check(step, spots[0].element if spots else None, screen, agreed)
            self.eyes.look()
            if holds and (self.eyes.moved == seen or self.eyes.restless):
                return spots
            if not holds and not self.eyes.reacts(self.eyes.moved, end - self.eyes.moved) or time.perf_counter() > end:
                raise problem

    def _look_for(self, targets, kind):
        before, begin = None, time.perf_counter()
        for again in itertools.count():
            self._still_mine()
            screen, seen = self.screen(), self.eyes.moved
            spots = [self._find(target, screen, kind) for target in targets]
            missing = next((target for target, spot in zip(targets, spots, strict=True) if not spot), None)
            if not missing:
                self.eyes.look()
                if self.eyes.moved == seen or before and all(math.dist(now[:2], old[:2]) < STAYS for now, old in zip(spots, before, strict=True)):
                    return spots, screen
                if before and time.perf_counter() > begin + LOADS:
                    raise PhoneError("NOT_FOUND", f"{targets[0]} does not hold still")
                before = spots  # something has moved while it was being read. If that was something else, they are in their old places the next time
                continue
            busy = self._acted + LOADS
            until = max(begin + SHORT, busy if self.eyes.busy else min(seen + FRESH, busy))
            if not self.eyes.reacts(seen, until - seen) or again and self.eyes.moved > until:  # a film moves all the time
                raise PhoneError("NOT_FOUND", self._missing(missing, screen, kind))

    def _find(self, target, screen, kind=""):
        if target.at:
            x, y = target.at
            under = [e for e in screen.elements if e.box[0] <= x <= e.box[2] and e.box[1] <= y <= e.box[3] and kind in ("", e.kind)]
            return find.Spot(x, y, min(under, key=lambda e: e.w * e.h, default=None)) if under or not kind else None
        if target.n:
            e = self.memory.element(target.n)
            return find.Spot(e.x, e.y, e) if kind in ("", e.kind) else None
        return find.find(target, screen, kind) or (None if target.nth else self._described(target.text, screen, kind))

    def _described(self, text, screen, kind):
        """What nothing on the screen says in these words: «the Wi-Fi button», «text field», or «12 Wi-Fi» as it stands in the list."""
        n, _, line = text.partition(" ")
        if n.isdecimal() and line:
            with contextlib.suppress(PhoneError):  # NUMBER_GONE
                e, said = self.memory.element(int(n)), re.sub(r"\s*\[\w+\]", "", line).strip('"')
                same = any(find.likeness(said, t) >= find.ALIKE for t in (e.text, e.text.split(": ")[0])) if e.text else said in ("", e.kind)
                if same and kind in ("", e.kind):
                    return find.Spot(e.x, e.y, e)
        name, what = _bare(text)
        fields = [e for e in screen.elements if e.kind == "field"]
        if name.lower() in ("", "text", "input") and what in ("field", "box") and len(fields) == 1 and kind in ("", "field"):
            return find.Spot(fields[0].x, fields[0].y, fields[0])
        for wanted in {"field": "field", "switch": "switch", "toggle": "switch"}.get(what, kind), kind:
            if name != text and any(s.score >= find.ALIKE for s in find.spots(name, screen, wanted)):
                return find.find(Target(text=name), screen, wanted)
        return None

    def _missing(self, target, screen, kind=""):
        near = find.similar(target.text, screen)
        what = f"«{target.text}»" if target.text else str(target)
        what = f"no {kind} {what}" if kind else f"{what} is not on the screen"
        if target.nth > 1:
            what += f" {target.nth} times"
        return what + (f"; there is «{'», «'.join(near)}»" if near else "")

    # Steps: touching

    def _done(self, moved, spot=None):
        note = "" if not self.answer.get("late") else LATE if self._cmd in ("key", "type") else HELD
        return (note if moved else NOTHING), spot and spot.element

    def _do_tap(self, step):
        """With a keyboard connected, iOS shows none on the screen: that one can write now, only the cursor tells."""
        spot = self._spot(step.target, step)
        self.eyes.look()
        before = self.eyes.still
        moved = self._touch(spot.x, spot.y)
        if not (self.eyes.blinks(before, 0) if moved else self.eyes.blinks(before, SHOWN)):
            self._cursor = self._cursor and not moved
            return self._done(moved, spot)
        self.changed = not self._cursor  # one that was there before proves nothing
        if not self.changed:
            return self._done(False, spot)
        self.writes = self._cursor = True
        return WRITES, spot.element

    def _do_hold(self, step):
        spot = self._spot(step.target, step)
        return self._done(self._touch(spot.x, spot.y, hold=step.options.get("s", 0.8)), spot)

    def _do_double(self, step):
        spot = self._spot(step.target, step)
        x, y = self._at(spot.x, spot.y)
        return self._done(self._send("touch", x=x, y=y, times=2), spot)

    def _do_set(self, step):
        spot = self._spot(step.target, step, "switch")
        if spot.element.state == step.text:
            return f"was already {step.text}", spot.element
        for _ in range(2):  # a switch does not turn if a busy PC lifts the finger late; as long as it shows the old state, a second touch is safe
            self._touch(spot.x, spot.y, small=True)
            if self._until(lambda: self._state(step.target, spot) != spot.element.state, TURNS):
                break
        now = self._state(step.target, spot)
        if now == spot.element.state:
            raise PhoneError("NO_EFFECT", f"«{spot.element.text}» is still {now}")
        return ("" if now else "the page has changed, look whether it asks something"), spot.element

    def _state(self, target, was):
        """Of a switch: on or off. Empty if it is gone, or if there are several now. If the step does not say its name, the one in the same place."""
        try:
            return self._find(target if target.text else Target(at=(was.x, was.y)), self.screen(), "switch").element.state
        except (PhoneError, AttributeError):
            return ""

    def _do_drag(self, step):
        a, b = self._spots([step.target, step.to], step)
        lift = [(a.x, a.y)] * round(0.6 / TICK)  # a long press picks it up
        return self._done(self._path(lift + glide(a.x, a.y, b.x, b.y, 500), rest=0.3), a)

    def _do_swipe(self, step):
        self._ask(step)
        return self._done(self._path(glide(*step.numbers, step.options.get("ms", 300)), rest=STOP))

    def _do_flick(self, step):
        """Quick, and the finger lifts while it moves: the next page, the next film."""
        self._ask(step)
        h = self.eyes.height
        ways = {"left": (430, h / 2, 90, h / 2), "right": (70, h / 2, 410, h / 2), "up": (250, 0.7 * h, 250, 0.35 * h), "down": (250, 0.35 * h, 250, 0.7 * h)}
        x1, y1, x2, y2 = ways[step.text]
        return self._done(self._path([(x1 + (x2 - x1) * i / 6, y1 + (y2 - y1) * i / 6) for i in range(7)]))

    def _do_pinch(self, step):
        spot = self._spot(step.target, step) if step.target else find.Spot(WIDTH / 2, self.eyes.height / 2)
        x, y = self._at(spot.x, spot.y)
        return self._done(self._send("pinch", x=x, y=y, out=step.text == "out"), spot)

    def _ask(self, step):
        """For steps that aim at no single thing. A yes counts for what the person has seen, not for what stands there by now."""
        self.eyes.look()
        if self.eyes.only_video and step.name == "key" and not PRESSES.search(step.text):
            return
        self.eyes.need_screen()
        if not self.check:
            return
        if agreed := self.check(step, None, self.screen(), None):
            self._as_agreed(step, agreed, lambda: ([], self.screen()))

    # Steps: scrolling

    def _roll(self, units):
        """Move the page by so many units, down if positive. False at its end."""
        h = self.eyes.height
        way = self._slide(250, 0.8 * h if units > 0 else 0.8 * h - abs(units), -units)
        return self._path(way, rest=STOP) or self._path(way, rest=STOP)  # the first gesture on a fresh page sometimes gets lost

    def _slide(self, x, y, by):
        """The way of a finger that takes what lies under it along by so many units, down if positive."""
        step, places = SETS_OUT
        start = y + math.copysign(step * min(1, self.eyes.height / WIDTH), by)
        return [(x, y), *[(x, start)] * places, *glide(x, start, x, start + by, 150 + abs(by) * 0.3)]

    def _do_scroll(self, step):
        if step.text == "to":
            return self._scroll_to(step.target)
        self.eyes.settle()
        left, way = step.numbers[0], 1 if step.text == "down" else -1
        while left > 0:
            if not self._roll(way * min(left, 1) * PAGE * self.eyes.height):
                return f"this is the {'end' if way > 0 else 'top'} of the page", None
            left -= 1
        return None

    def _scroll_to(self, target):
        """Down to the end, then from the top to where it began. Never upwards with the finger: that closes a sheet."""
        first = set(self.screen().texts())

        def there():
            screen = self.screen()
            if target.nth:
                return find.find(target, screen)
            return next(iter(find.spots(target.text, screen) or find.spots(_bare(target.text)[0], screen)), None)

        for again in (False, True):
            if again and self._wide:  # no bar with the time there, and in its place there may be a button
                raise PhoneError("NOT_FOUND", f"«{target.text}» is not further down, and in landscape nothing leads straight to the top: scroll up 9")
            if again and not self._touch(WIDTH * 0.71, 10):  # a tap on the bar with the time leads to the top; not in the middle, there is the camera
                break
            for i in range(PAGES):
                screen, spot = self.screen(), there()
                if spot:
                    if spot.y > (1 - EDGE) * screen.height or i and spot.y < EDGE * screen.height:  # at the top of a page nothing is pulled down
                        away = spot.y - screen.height / 2
                        self._roll(math.copysign(max(60, min(abs(away), PAGE * screen.height)), away))
                        spot = there() or spot
                    return "", spot.element
                if again and i and len(first & set(screen.texts())) > len(first) * 0.7:
                    break
                if not self._roll(PAGE * screen.height):
                    break
        raise PhoneError("NOT_FOUND", f"«{target.text}» is nowhere on this page")

    # Steps: wheels

    def _do_pick(self, step):
        """Turns the wheels until the wanted time, date or text stands in their middle. They are read again after every turn."""
        want, nth, end = wheels.wanted(step.text), sum(step.numbers), time.perf_counter() + PICKING
        turned, search, before, stuck = set(), wheels.Search(step.text), None, 0
        while True:
            self._still_mine()
            self.eyes.settle()
            dials = wheels.read(self.eyes.picture())
            plan = wheels.plan(want, dials, nth, turned)  # the shorter way over the end has not worked if a wheel is still wrong
            says = "», «".join(dials[i].shows for i, _ in plan)
            if not any(rows != 0 for _, rows in plan):
                many = len(plan) > 1
                return f"the wheel{'s' * many} {'now' if turned else 'already'} show{'s' * (not many)} «{says}»", None
            stuck = stuck + 1 if says == before else 0
            if stuck == 2:
                raise PhoneError("NO_EFFECT", f"the wheel does not turn further than «{says}»: look")
            if time.perf_counter() > end:
                raise PhoneError("NO_EFFECT", f"after {PICKING:g} s the wheel shows «{says}» and not yet «{step.text}»: {step.source}")
            before = says
            for i, rows in plan:
                if rows is None and not (rows := search.next(dials[i])):
                    raise PhoneError("NOT_FOUND", f"no row of the wheel is called «{step.text}»; it now shows «{says}»: look")
                if rows:
                    self._turn(dials[i], max(-PER_ROUND, min(rows, PER_ROUND)))
                    turned.add(i)
            self._pause(SNAPS[1])

    def _turn(self, dial, rows):
        """Turns a wheel by so many rows, to later ones if positive. The finger may leave the wheel on its way, but not the screen."""
        room = dial.y - self._bar if rows > 0 else (1 - EDGE / 2) * self.eyes.height - dial.y
        most = max(1, min(RUN, int((room - SETS_OUT[0]) / dial.high)))
        while rows:
            part = int(math.copysign(min(abs(rows), most), rows))
            self._path(self._slide(dial.x, dial.y, -part * dial.high), rest=SNAPS[0], small=True)
            rows -= part

    # On its side

    def _sure(self):
        """The side, as long as nothing large has changed but by MirrorHand itself: whoever turns the iPhone changes the picture on the way."""
        return self._lies.known(time.perf_counter(), max(self.eyes.turnable, self.eyes.turned))

    def _find_side(self, step):
        """A wrong guess would press something else. So a finger first takes the dot of AssistiveTouch along, which shows whether it went the right
        way, and puts it back before it lifts."""
        self.eyes.look()
        self._side = self._sure()
        if not self._wide or self.eyes.only_video or self._side:
            return
        self.eyes.settle()
        self.screen()
        before, picture, guess = self.eyes.still, self.eyes.picture(), self._lies.last
        self._side = self._side_by_dot()
        if self._side:
            self._lies.learn(self._side, time.perf_counter())
            if self._side != guess and self.eyes.differs(before, eyes.SOME):  # the finger for the wrong guess may have taken the page along
                by = pages.shift(ocr.read(picture), ocr.read(self.eyes.picture()), self.eyes.height)
                if by and abs(by - NUDGE) < SLIPS:
                    self._roll(-by)
        elif self._wide:
            raise PhoneError("LANDSCAPE", UNCLEAR)
        if (step.name == "swipe" or any(t and t.at for t in (step.target, step.to))) and self.eyes.differs(before, eyes.SOME) and \
                not turning.stays(ocr.read(picture), ocr.read(self.eyes.picture())):
            raise PhoneError("CHANGED", "the page has moved while MirrorHand found out which way the iPhone lies: look")

    def _side_by_dot(self):
        """If the guess is wrong, the finger goes down at the opposite point and moves up from there: no sheet closes, and it lifts far from a button."""
        for guess in self._lies.last, turning.other(self._lies.last):
            dot = self._dot()  # again: a finger that saw no effect may have left it elsewhere
            if not dot or not self._wide or dot.y + NUDGE > self.eyes.height - STAYS or not self._harmless(WIDTH - dot.x, self.eyes.height - dot.y):
                break
            went, came = self._takes_along(dot, guess)
            if came:
                return guess
            if went:  # and did not come back. If that picture was only late, the next finger would take it for its own
                break
        return ""

    def _takes_along(self, dot, guess):
        """Whether the dot goes with a finger that takes it down, and whether it comes back with it. Only then the finger lifts where it began:
        it holds the dot. Else it may have a button under it, and lifts where it is far enough away to press nothing."""
        with self._finger(guess) as lead:
            def goes(way):
                lead(way)
                lead(way[-1:] * 5, HOLDS)
                now = self._dot()
                return now.y if now else math.nan  # nothing is true about that

            way = self._slide(*dot, NUDGE)
            far = way[-1][1]
            half, low = (dot.y + far) / 2, goes(way)
            went = low - dot.y > NUDGE / 2
            came = went and low - goes(glide(dot.x, far, dot.x, half, 150)) > turning.LEAST
            if went:
                end = dot.y if came else far
                lead([*glide(dot.x, half, dot.x, end, 150), *[(dot.x, end)] * 3])
        return went, came

    @contextlib.contextmanager
    def _finger(self, guess=""):
        """A finger that stays on the glass while somebody looks what it does. Gives the function that leads it along points."""
        phases = itertools.chain(["down"], itertools.repeat("move"))

        def lead(points, pause=TICK):
            for point in points:
                a, b = self._at(*point, guess)
                self.link("finger", phase=next(phases), x=a, y=b)
                self._pause(pause)

        try:
            yield lead
        finally:
            with contextlib.suppress(PhoneError):  # else it lifts by itself after a second
                self.link("finger", phase="up")
        self.eyes.expect(time.perf_counter())
        self.eyes.settle()

    def _harmless(self, x, y):
        """Whether a finger that sets out here and moves up or down by NUDGE presses nothing: a button may lie here if it leaves it far enough behind."""
        inside = NUDGE - LETS_GO * self.eyes.height / WIDTH
        return not any(e.box[0] - STAYS <= x <= e.box[2] + STAYS and e.box[1] - STAYS <= y <= e.box[3] + STAYS and
                       (e.kind not in ("text", "button") or max(y - e.box[1], e.box[3] - y) > inside) for e in self._raw.elements)

    def _dot(self):
        """The dot of AssistiveTouch, None if it is not there."""
        return turning.dot(self.eyes.picture(), self.eyes.sizes)

    def _do_rotate(self, step):
        """The menu behind the dot: Device > Rotate Screen > Left, Right or Portrait."""
        self._ask(step)
        wanted, wide = step.text, self._wide
        if wide and self._side == wanted:
            return "was already so", None
        if not (dot := self._dot()):
            raise PhoneError("NOT_AVAILABLE", NO_DOT)
        self._touch(*dot)
        for page in "device", "rotate", wanted:
            place = self._until(lambda page=page: self._item(page), MENU)
            if not place:
                self._close_menu()
                raise PhoneError("NOT_FOUND", f"the menu of AssistiveTouch does not show «{turning.PAGES[page][0][1]}»: look")
            self._touch(*place)
        turned = self._until(lambda: self._wide == (wanted != turning.UPRIGHT), TURNED)
        self.eyes.settle()
        if wanted != turning.UPRIGHT:
            self._lies.last = wanted
        self._close_menu(wanted)
        if not turned and wanted == turning.UPRIGHT:
            raise PhoneError("NO_EFFECT", "the picture still lies on its side: home")
        if self._wide:
            self._lies.forget()
            try:
                self._find_side(step)
            except PhoneError as e:
                if wide or e.code != "LANDSCAPE":  # from one side to the other the shape of the picture stays, so only the dot can tell
                    raise
                self._lies.learn(wanted, time.perf_counter())
            if self._side == turning.other(wanted):
                raise PhoneError("NO_EFFECT", "the picture lies the other way: rotate upright")
        return (KEYS if turned else f"this app stays upright, others may turn; {KEYS}"), None

    def _item(self, page):
        return turning.item(page, ocr.read(self.eyes.picture()), self.eyes.larger)

    def _close_menu(self, side=""):
        """It lies in the middle of the screen, and a touch beside it closes it. As long as it is open there is no dot."""
        if not self._dot() and turning.is_menu(ocr.read(self.eyes.picture())):
            self._touch(WIDTH * 0.93, self.eyes.height / 2, guess=side.replace(turning.UPRIGHT, ""))

    # Steps: keyboard

    def _do_type(self, step):
        self.eyes.settle()
        self._ask(step)
        if not self._send("type", text=step.text, whole=True, small=True):
            if TINY.issuperset(step.text):
                return "too small to see whether it has arrived", None
            raise PhoneError("NOT_TYPED", "nothing has changed, so no text field is active: tap it first")
        self._cursor = True
        odd, seen = self._typed_there(step.text)
        return (f"typed, but there it says «{seen}»" if 0 < odd < ELSEWHERE else LATE if self.answer.get("late") else ""), None

    def _typed_there(self, text, misread=MISREAD):
        """(share of odd signs in what stands there of the text that was typed just now, 0 if it is right; the line in which it ends).
        iOS corrects some words by itself, and repeats a key that a busy PC lets go too late."""
        for blink in range(3):
            screen = self.screen(loaded=False)
            odd, seen = find.typed(text, self._raw)
            if odd <= misread or blink == 2:
                break
            self._pause(BLINK)  # right behind the last word the cursor often hides it from the recognition
            self.eyes.forget()
        if odd <= misread and not self.answer.get("late"):
            return 0.0, ""
        return odd, next((e.text[-2 * find.TAIL:] for e in screen.elements if seen and (e.x, e.y) == (seen.x, seen.y)), "…")

    def _do_paste(self, step):
        if not self.paste:
            raise PhoneError("NOT_AVAILABLE", "the clipboard of the iPhone cannot be reached from here")
        self._ask(step)
        self.paste(step.text)
        return self._done(self._send("key", combo="cmd+v"))

    def _do_clear(self, step):
        """Until there is nothing left to mark: now and then a part of the old text stays."""
        self.eyes.settle()
        self._ask(step)
        for again in range(3):
            before = self.eyes.still
            if not self._send("key", combo="cmd+a", small=True, within=MARKED):
                return ("" if again else "nothing to delete: the field is empty, or none is active"), None
            if not self._is_text(self.eyes.places(before)):
                raise PhoneError("NO_EFFECT", "the keys have marked something that is not a text, so nothing was deleted; tap the field first")
            self._send("key", combo="backspace", small=True)
        raise PhoneError("NO_EFFECT", "the text does not go away; is a text field active?")

    @staticmethod
    def _is_text(marked):
        """Whether it is the text of one field that was marked, or every row of a list, which the next key would delete.
        A pale marking may only show at its two handles: the first one is at the left, the last one behind the last word."""
        left = [x for x, _ in marked]
        return bool(left) and min(left) > SIDE and (len(left) == 1 or len(left) == 2 and left[1] - left[0] > SIDE)

    def _do_key(self, step):
        self.eyes.settle()
        self._ask(step)
        return self._done(self._send("consumer", usage=KEYBOARD) if step.text == KEYBOARD else self._send("key", combo=step.text))

    # Steps: moving around

    def _do_home(self, step):
        """Cmd+H shows its effect after 220 ms. The Home key takes 580: iOS waits whether it is pressed twice.
        The search and the app switcher only know the Home key, and the search then gives way to the app behind it."""
        for _ in range(HOMES):
            moved = self._query() is None and self._send("key", combo="cmd+h", much=True)
            if not moved and not self._home_shows():
                moved = self._send("consumer", usage="home", much=True, within=HOME)
            if not moved or self._home_shows():
                break
        return ("" if self.changed or self._home_shows() else NOTHING), None

    def _shown(self):
        """The screen, None if an app sends only its video."""
        try:
            return self.screen(loaded=False)
        except PhoneError as e:
            if e.code != "VIDEO_ONLY":
                raise
            return None

    def at_home(self):
        """Whether the home screen is there, without a search, a menu or a question in front of it."""
        return self._home_shows()

    def _home_shows(self):
        screen = self._shown()
        return bool(screen) and self._is_home(screen)

    def _do_apps(self, step):
        return self._done(self._send("consumer", usage="apps", much=True, within=HOME))

    def _do_close(self, step):
        """Throws the card of an app out of the app switcher. Ends on the home screen, whatever has come of it."""
        self.eyes.look()
        if self._wide:
            raise PhoneError("LANDSCAPE", "which card belongs to which app is only clear on an upright iPhone, so nothing was closed: home")
        if not step.text:
            before = self.screen()
            if self._is_home(before):
                raise PhoneError("BAD_STEP", "no app is in front, so nothing was closed; say which one: close Notes")
            self._ask(step)
        if not self._send("consumer", usage="apps", much=True, within=HOME) or self._home_shows():
            raise PhoneError("NO_EFFECT", "the app switcher did not open, so nothing was closed: look")
        try:
            said = self._close(step, before if not step.text else None)
        except PhoneError as e:
            said = e
        self._do_home(step)
        if isinstance(said, PhoneError):
            raise said
        return said, None

    def _close(self, step, before):
        row, card, seen = self._card(step, before)
        if not card and step.text:
            others = f", only «{'», «'.join(seen)}»" if seen else ""
            return f"nothing was closed, because no app seen in the app switcher is called «{step.text}»{others}"
        if not card:
            raise PhoneError("AMBIGUOUS", "nothing on the cards shows which app was in front, so nothing was closed" + (
                f"; say which one: close {quote(row[-1].name)}" if row else ": look"))
        if self.check and step.text:
            spots, screen = self._on_top(card.name)
            if agreed := self.check(step, spots[0].element, screen, None):
                self._as_agreed(step, agreed, lambda: self._on_top(card.name))
                row = cards.names(self.screen())
                card = cards.named(row, card.name) or card
        for _ in range(2):  # a finger that sets out too slowly for iOS leaves the card there
            if not self._throw(row, card):
                raise PhoneError("NO_EFFECT", f"the finger did not take along the card «{card.name}» alone, so it put it back and nothing was closed: look")
            screen = self._shown()
            row = cards.names(screen) if screen and not self._is_home(screen) else []
            there = cards.named(row, card.name)
            if not there:
                return f"«{card.name}» is closed"
            card = there
        raise PhoneError("NO_EFFECT", f"the card «{card.name}» came back twice, so the app is still open: look")

    def _on_top(self, name):
        """([where the name of this card stands], screen)"""
        screen = self.screen()
        card = cards.named(cards.names(screen), name)
        if not card:
            raise PhoneError("NOT_FOUND", f"the card «{name}» is no longer there, so nothing was closed: look")
        e = next(e for e in screen.elements if (e.text, e.x) == card[:2])
        return [find.Spot(e.x, e.y, e)], screen

    def _card(self, step, before):
        """(the names in the app switcher, the card that is meant or None, all names seen). Older apps lie further to the left."""
        row, card, seen, y = [], None, {}, CARD * self.eyes.height
        for _ in range(CARDS):
            screen = self.screen()
            row = cards.names(screen)
            seen.update(dict.fromkeys(card.name for card in row))
            if not step.text:
                return row, cards.front(row, before, screen), seen
            card = next((card for name in self._names(step.text) if (card := cards.named(row, name))), None)
            self._still_mine()
            if card or not self._path(glide(130, y, 370, y, 300), rest=STOP):
                break
        return row, card, seen

    def _throw(self, row, card):
        """Lifts the card a little. Only if its name goes along, and no other, does the finger throw it. Whether it did."""
        self._still_mine()
        x, y = card.x, CARD * self.eyes.height
        with self._finger() as lead:
            lead(glide(x, y, x, y - LIFT, 300))
            lead([(x, y - LIFT)] * 5, HOLDS)
            picture, above = self.eyes.picture(), card.y - LIFT
            lines = ocr.read(picture) + ocr.read(picture, (0, above - LIFT / 2, WIDTH, above + LIFT / 2))  # a single word is easily left out
            alone = cards.lifted(row, card, lines, LIFT)
            lead([(x, y - LIFT - 40 * i) for i in range(1, 9)] if alone else [*glide(x, y - LIFT, x, y, 300), *[(x, y)] * 3])
        self.eyes.reacts(time.perf_counter() + EARLY, eyes.REACT, much=True)  # the card is on its way
        self.eyes.settle()
        self.changed = self.changed or alone
        return alone

    def _do_back(self, step):
        """The arrow at the top left, else a swipe from the left edge, else the only symbol at the top left, whatever it is.

        What an AI calls a symbol does not count here: with the name «back», a trash can would be the arrow."""
        height = self.screen().height
        corner = [e for e in self._raw.elements if e.kind in ("icon", "button") and e.x < CORNER[0] and e.y < CORNER[1] * height]

        def tap(e):
            to = Target(at=(e.x, e.y))
            spot = self._spot(to, dataclasses.replace(step, name="tap", target=to))  # may be refused, like every touch
            return self._done(self._touch(*spot[:2]), spot)

        arrow = next((e for e in corner if e.text == "back"), None)
        if arrow:
            return tap(arrow)
        y = height / 2
        before = self.eyes.still
        for x, ms in (330, 200), (430, 300):  # sometimes the page slips back
            self._path(glide(1, y, x, y, ms))
            if self.eyes.differs(before, eyes.SOME):
                return None
        if len(corner) == 1 and not corner[0].text:
            return tap(corner[0])
        return NOTHING, None

    def _do_open(self, step):
        if step.options.get("app") or not ADDRESS.fullmatch(step.text):  # app: it is the name of one, such as «Booking.com»
            return self._app(step.text)
        self._app("Safari")
        parts = math.ceil(len(step.text) / find.TAIL)  # of about the same length. No more is compared at once, and the field shows only the end
        ends = [len(step.text) * n // parts for n in range(parts + 1)]
        for careful in (False, True):  # a wrong address must not be opened
            if not self._send("key", combo="cmd+l"):  # while Safari is starting it does not listen yet
                self._send("key", combo="cmd+l")
            self.link("key", combo="cmd+a")  # with another address in it the field is active already, and Cmd+L marks nothing
            for begin, end in itertools.pairwise(ends):
                there = self._send("type", text=step.text[begin:end], whole=True, small=True, careful=careful)
                odd, seen = self._typed_there(step.text[:end], misread=0)  # one lost letter leads to somebody else
                if odd or not there:  # the page behind may say the same, for example its own address
                    break
            else:
                return self._done(self._send("key", combo="enter"))
        raise PhoneError("NOT_OPENED", "Safari does not take the address now, look what is there" if not 0 < odd < ELSEWHERE else
                         f"there it says «{seen}», so it was not opened" + ": if that is right all the same, press enter" * (end == len(step.text)))

    def _app(self, name):
        """Opens an app: its icon if that is on the home screen, else the search of the iPhone."""
        icon = self._from_home(name)
        if not icon:
            icon = self._search(name)
            self._start(icon, name)
        return ("" if find.likeness(name, icon.text) >= find.ALIKE else f"opened «{icon.text}»"), icon

    def _from_home(self, name):
        """Touches the icon if it is on the home screen in front. None if there is none."""
        for _ in range(2):
            screen = self.screen(loaded=False)
            icon = self._icon(self._names(name), screen) if self._is_home(screen) else None
            if not icon:
                return None
            x, y = self._at(icon.x, icon.y)
            self._send("touch", much=True, x=x, y=y)
            if not self._still_home(screen):
                return icon
            self._do_home(None)  # its menu has opened: close that before something is touched in it
        raise PhoneError("NOT_OPENED", f"«{icon.text}» is on the home screen, but does not open")

    def _still_home(self, before):
        """Whether two names on the home screen are still where they were. The menu of an icon covers most of them, an app all."""
        screen = self._shown()
        if not screen:  # some apps begin with a video
            return False
        names = [e for e in self._icons(before) if e.text]
        now = [e for e in screen.elements if e.text]
        stay = [e for e in names if any(abs(e.x - n.x) < 25 and abs(e.y - n.y) < 80 and find.likeness(e.text, n.text) >= find.ALIKE for n in now)]
        return len(stay) >= min(2, len(names)) > 0

    def _start(self, icon, name):
        """Touch what the search has found. If its list was just being laid out anew, the touch got lost and the search is still there: then once more."""
        def gone():
            there = self._query()  # the app may have a search field of its own at the same place
            return not there or not self._typed(name) and (there.text != spotlight.UNREAD or self.eyes.turned > self._acted)

        for patience in (AGAIN, LEAVES):
            self._touch(icon.x, icon.y)
            if self._until(gone, patience):
                self.eyes.settle()
                return
        self._send("key", combo="esc esc")  # the first empties the field, the second closes the search
        raise PhoneError("NOT_OPENED", f"the search has found «{icon.text}», but it does not open")

    def _icons(self, screen):
        tile = TILE * self.eyes.larger
        return [e for e in screen.elements if e.kind in ("icon", "frame") and tile < e.w < 2 * tile and abs(e.w - e.h) < 0.3 * e.w]

    def _is_home(self, screen):
        icons = self._icons(screen)

        def in_a_row(a):
            row = sorted(e.x for e in icons if abs(e.y - a.y) < 8 and abs(e.w - a.w) < 8)
            return len(row) >= ROW and all(STEP[0] < right - left < STEP[1] for left, right in itertools.pairwise(row))

        rows = [a.y for a in icons if in_a_row(a)]
        return bool(rows) and (max(rows) - min(rows) > TILE or max(rows) > DOCK * screen.height) and self._query() is None

    def _names(self, name):
        """What this iPhone called the app the last time, and the name as it was said: by now the iPhone may have another language."""
        return tuple(dict.fromkeys((self._called.get(find.fold(name), name), name)))

    def _icon(self, names, screen):
        """The icon with one of these names; one that says more, such as «Google Maps» for «Maps», only if there is no other."""
        fits = [(max(find.likeness(name, e.text) for name in names), e) for e in self._icons(screen)]
        best = max((score for score, _ in fits), default=0)
        found = [e for score, e in fits if score == best]
        return found[0] if best >= find.ALIKE or best >= find.WORDS and len({e.text for e in found}) == 1 else None

    def _query(self):
        """The search of the iPhone with what stands in it, None if it is not open. Takes 3 ms, a few times that if the model is not known."""
        picture = self.eyes.picture()
        there = None if self.eyes.only_video else spotlight.find(picture, self.eyes.height, self.eyes.sizes)
        if there:
            self.eyes.fitted = there.larger
        return there

    def _typed(self, name):
        """Whether the search has the whole name. The cursor behind it often looks like one more letter, or like another last one."""
        name, there = find.fold(name), self._query()
        return bool(there) and find.fold(there.text).startswith(name if len(name) < 4 else name[:-1])

    def _search(self, name):
        """Types a name into the search of the iPhone, and only there: text must never land in a chat behind it. Returns the icon found."""
        self._open_search()
        if self._typed(name):  # from the last time. The home screen still shines through, and an icon with this name on it would be touched
            self.eyes.settle()
        for careful, again in ((False, True), (True, True), (True, False)):
            self._send("type", wait=False, text=name.lower(), careful=careful)  # a capital letter takes four reports instead of one
            right = self._until(lambda: self._typed(name), TYPING)
            there = self._query()
            if not there:
                raise PhoneError("NO_SEARCH", "the search of the iPhone has closed while the name was being typed")
            if right or there.text == spotlight.UNREAD or not again:  # what it finds has to do then
                break
            self.link("key", combo="cmd+a")  # the first letters got lost: iOS marks the last search a moment after it has opened
        icon, typed, names = None, time.perf_counter(), self._names(name)

        def found():
            nonlocal icon
            icon = self._first(names)
            if icon or time.perf_counter() - typed < SOON:
                return icon
            screen = self.screen()
            icon = self._icon(names, screen) or self._meant(name, screen) or self._listed(name, screen)
            return icon

        if not self._until(found, OFFERS):
            offers = [e.text for e in self.screen().elements if e.text and e.y < 0.8 * self.eyes.height][:8]
            self._send("key", combo="cmd+space")
            raise PhoneError("NOT_FOUND", f"no app «{name}»; the search offers: {', '.join(offers)[:200]}")
        return icon

    def _first(self, names):
        """The first app that the search has found, if it has one of these names. Reads only those below the tiles: that takes 15 ms."""
        there, picture = self._query(), self.eyes.picture()
        lines = ocr.read(picture, there.names) if there else ()
        for line, says in [(line, line.text) for line in lines] + [(line, _on_time(line.text)) for line in lines]:  # «X Notes» may be an app too
            label = next((name for name in names if find.likeness(name, says) >= find.ALIKE), None)
            x, y = line.x + line.w / 2, line.y + line.h / 2 - there.icon
            if label and spotlight.is_tile(picture, x, y, there.side):
                return Element("icon", x, y, there.side, there.side, label)
        return None

    def _meant(self, name, screen):
        """iOS knows its own apps by their English names in every language, and then says in the field which one it takes: «settings — Einstellungen»."""
        there = self._query()
        if not there:
            return None
        left, top, right, bottom = there.field
        field = find.fold(" ".join(e.text for e in screen.elements if left < e.x < right and top < e.y < bottom))
        name = find.fold(name)
        for icon in self._icons(screen):
            label = find.fold(icon.text)
            if label and field.startswith(name) and field.endswith(f" {label}") and len(field) - len(name) - len(label) < 4:
                self._called[name] = icon.text
                store.save(CALLED, self._called)
                return icon
        return None

    def _listed(self, name, screen):
        """An app that is not the first hit stands in a list, icon at the left.
        A second line below the name means something else, such as the settings of this app."""
        there = self._query()
        low, high = there.column if there else (0, 0)
        for e, label in [(e, e.text) for e in screen.elements] + [(e, _on_time(e.text)) for e in screen.elements]:
            if low < e.box[0] < high and find.likeness(name, label) >= find.ALIKE and not self._offered(e, screen):
                return dataclasses.replace(e, text=label)
        return None

    def _offered(self, e, screen):
        """Whether the App Store offers this app, with a price, «Get» or a cloud beside it: then it is not installed."""
        right, near = (v * self.eyes.larger for v in OFFER)
        return any(o.x > right and abs(o.y - e.y) < near and (o.kind == "button" or o.kind == "icon" and o.text != "open") for o in screen.elements)

    def _open_search(self):
        """The same keys close it again, so look before and after each try."""
        self.eyes.look()
        if self._query():  # open already, or an app that has its own field at the same place
            self._do_home(None)
        for _ in range(3):
            if self._query():
                self.link("key", combo="cmd+a")
                return
            self._send("key", combo="cmd+space", wait=False)
            if self._until(self._query, 1.0):
                return
            time.sleep(DEAF)
        raise PhoneError("NO_SEARCH", "the search of the iPhone does not open; does something on the screen want an answer first?")

    def _until(self, true, seconds):
        """Check again after every movement. Returns what true() says, False if it is not true after so many seconds."""
        end = time.perf_counter() + seconds
        while True:
            seen = self.eyes.moved
            if found := true():
                return found
            now = time.perf_counter()
            if now >= end:
                return False
            self.eyes.reacts(seen, min(end, now + 0.1) - seen)

    # Steps: looking

    def _do_look(self, step):
        return self.memory.describe(self.screen(), region=step.numbers or None), None

    def _do_read(self, step):
        if step.text:
            return self._read_all(step.text == "all back", step.options.get("t", READING)), None
        x0, y0, x1, y1 = step.numbers or (0, 0, WIDTH, math.inf)
        return "\n".join(e.text for e in self.screen().elements if e.text and x0 <= e.x <= x1 and y0 <= e.y <= y1), None

    def _read_all(self, back, seconds):
        """From here to the end of the page, every line once. It only rolls: a tap could press something."""
        until, first = time.perf_counter() + seconds * (FORTH if back else 1), None
        why, there = None, ""
        try:
            page = pages.Page(self.screen(), self._raw.lines)
            first = self._raw.lines
            while not why:
                why = self._read_on(page, until, seconds)
            if back and why != pages.CHANGED:
                there = "; back where it began" if self._roll_back(page.way, first) else ""
        except PhoneError as e:
            if e.code != "TIME_IS_UP" or first is None:  # what has been read already must not get lost
                raise
            why = why or "stopped, because the call has no more time"
        self.changed = None  # it has only looked
        ends = [_brief(text) for text in page.ends()] or ["nothing", "nothing"]
        if back and not there:
            there = "; the page does not stand where it began"
        go_on = "read all" if not there else f"scroll to {quote(ends[1])}; read all"
        go_on = "" if why == pages.END else f"; write: {'look' if why == pages.CHANGED else go_on}"
        return "\n".join([f"from «{ends[0]}» to «{ends[1]}»: {why}{there}{go_on}", *page.texts()])

    def _read_on(self, page, until, seconds):
        """One screen further down. Why this was the last one, empty if it goes on."""
        self._still_mine()
        if len(page) > MOST:
            return f"stopped after {len(page)} characters, it goes on below"
        if time.perf_counter() > until:
            return f"stopped after {seconds:g} s, it goes on below"
        units = PART * self.eyes.height
        return page.add(self.screen(), self._raw.lines, units) if self._roll(units) else pages.END

    def _roll_back(self, way, first):
        """Up by as much as it has gone down. Whether the page stands there again."""
        for _ in range(3):  # the first time in several strokes, then what was missing
            while way > pages.SAME:
                part = min(way, PAGE * self.eyes.height)
                self._still_mine()
                self._roll(-part)
                way -= part
            self.screen()
            left = pages.shift(first, self._raw.lines, self.eyes.height)
            if left is None or left < pages.SAME:
                return left == 0
            way = left
        return False

    def _do_find(self, step):
        found = find.spots(step.text, self.screen())
        return "; ".join(f"«{s.element.text[:60]}» at {s.x:.0f} {s.y:.0f}" for s in found[:8]) or f"«{step.text}» is not on the screen", None

    def _do_name(self, step):
        self.screen()
        self.memory.name(step.target.n, step.text)
        self._raw = None  # the same picture now has this name on it

    def _do_expect(self, step):
        return self._wait_for(step, True, "did not appear")

    def _do_gone(self, step):
        return self._wait_for(step, False, "is still there")

    def _wait_for(self, step, wanted, problem):
        """Of several texts the first one that fits is enough, and the answer names it."""
        texts, seconds = step.texts or (step.text,), step.options.get("t", 6.0)
        end = time.perf_counter() + seconds
        while True:
            self._still_mine()
            screen, seen = self.screen(loaded=not wanted), self.eyes.moved  # a page without any text is looked at again anyway, and for no longer than t
            found = next((t for t in texts if bool(find.spots(t, screen)) == wanted), None)
            if found is not None:
                return (f"«{found}»" if len(texts) > 1 else ""), None
            if not self.eyes.reacts(seen, end - seen) or self.eyes.moved > end:
                near = find.similar(texts[0], screen) if wanted else ()
                raise PhoneError("TIMEOUT", f"«{'», «'.join(texts)}» {problem} within {seconds:g} s" + (f"; there is «{'», «'.join(near)}»" if near else ""))

    def _do_wait(self, step):
        self._pause(step.numbers[0])

    def _pause(self, seconds):
        end = time.perf_counter() + seconds
        while (left := end - time.perf_counter()) > 0:
            self.meanwhile()
            time.sleep(min(left, 0.1))
