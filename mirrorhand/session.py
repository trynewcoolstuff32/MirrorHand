# SPDX-License-Identifier: FSL-1.1-MIT
"""One AI at work on the iPhone, with everything that belongs around a step: masking, approval, journal, skills.

It is an iPhone itself (model.Phone), so skills and tests of websites go through the same doors. run() says of every step
whether it was done: an AI that does not know that sends or buys twice.
"""

import contextlib
import dataclasses
import logging
import math
import threading
import time
from dataclasses import dataclass

from PIL import Image, ImageDraw

from mirrorhand import eyes, frames, guard, guide, share, skills, steps
from mirrorhand.journal import Journal
from mirrorhand.link import Link, api
from mirrorhand.model import WIDTH, Outcome, PhoneError, mistake
from mirrorhand.phone import Phone
from mirrorhand.privacy import Privacy
from mirrorhand.settings import language

BUDGET = 50.0  # s for one call; some AI programs give up after 60
ANSWER = 45.0  # s for the person to approve a step
POLL = 0.25  # s between two looks whether the person has given the iPhone back
VAIN = 3  # steps in a row without any effect after which an AI is told another way; many go on repeating them
# Errors that can come after a step has touched something, and that do not say so themselves
CUT_OFF = "STOPPED", "TIME_IS_UP", "HUMAN_IN_CONTROL", "NO_PICTURE", "MIRROR_OFF", "NOT_RUNNING", "OCR_FAILED"
GRID = 50  # units between two lines
LARGE, SMALL = 1000, 100  # pixels, units: a longer edge costs an AI many tokens and shows no more, on a smaller part it makes mistakes
TELLS = {"look", "read", "find", "help", "status", "pause"}  # after these the AI already knows what it wanted to know
# Errors behind which something is missing that only the person can do
CONNECTION = "NO_PICTURE", "MIRROR_OFF", "CONNECT_FAILED", "NO_BLUETOOTH", "NO_TOUCH", "NOT_DELIVERED", "BLUETOOTH_OFF", "BLUETOOTH_REFUSED"
FIRST, STARTS = 20.0, 45.0  # s for the person to say that the iPhone is unlocked, and for the mirroring, which mostly runs after 7 s and gives up after 40
UNLOCKED = {  # question, yes, no; before touches on an iPhone that nobody sees
    "en": ("{} needs the picture of the iPhone. Unlock it, then press Connect.", "Connect", "Not now"),
    "de": ("{} braucht das Bild vom iPhone. Entsperre es und klicke dann auf Verbinden.", "Verbinden", "Jetzt nicht"),
}
PUBLIC = {  # question, yes, no; before the first text of an AI that others could read
    "en": ("{} wants to send a text to the iPhone over this Wi-Fi. Windows treats it as public: others in it could read the text.", "Send", "Do not send"),
    "de": ("{} will einen Text über dieses WLAN aufs iPhone schicken. Windows stuft es als öffentlich ein: Andere darin könnten ihn mitlesen.",
           "Schicken", "Nicht schicken"),
}
log = logging.getLogger("session")


def _range(a, b):
    return str(a) if a == b else f"{a}-{b}"


class UnderWay(PhoneError):
    """The step has ended, but before that it had already touched something."""

    def __init__(self, code, detail):
        super().__init__(code, f"{detail}. The step was already under way: look before you repeat it")


@dataclass(frozen=True)
class Report:
    """What became of a list of steps."""

    total: int
    done: int  # so many from the first on
    said: tuple = ()  # (number of the step, what it had to say)
    error: PhoneError | None = None
    failed: str = ""  # the step that stopped it
    screen: str = ""  # what is new on the screen
    changed: tuple = ()  # for each step that was done, as in Outcome
    move: str = ""  # what to do next, only if something has stalled

    @property
    def untouched(self):
        """Whether it can begin again as if nothing had been."""
        return bool(self.error) and self.error.code in CUT_OFF and not self.done and not isinstance(self.error, UnderWay)

    @property
    def text(self):
        """As short as possible: an AI reads it again in every later step."""
        out, many = [], self.total > 1
        if self.error:
            out.append(f"{self.error.code} {f'step {self.done + 1} of {self.total} ' if many else ''}«{self.failed}»: {self.error.detail}")
            if many:
                out.append(f"done: {_range(1, self.done) if self.done else 'none'}; not done: {_range(self.done + 1, self.total)}")
        elif many and self.said:
            out.append(f"ok, all {self.total} steps done")  # with only «1: opened …» in the answer, Codex took the other steps for not done and did all again
        out += [f"{n}: {text}" if many else text for n, text in self.said]
        if self.screen:
            # Without a word that all is done, a small model looked again and again whether it was
            out.append(("screen: " if out else "ok\n") + self.screen)
        if self.move:
            out.append(self.move)  # last, where a small model still has it in mind
        return "\n".join(out) or "ok"


class Session:
    def __init__(self, who, journal=None, phone=None, link=None):
        self.who, self.link, self.privacy = who, link or Link(who), Privacy()
        self.phone = phone or Phone(who, link=self.link)
        self.phone.veil, self.phone.check, self.phone.meanwhile, self.phone.paste = self._veil, self._check, self._going_on, self._copy
        self.journal = journal or Journal(self._about)
        self._turn = threading.RLock()  # one call at a time
        self._stop, self._end = None, math.inf
        self._vain = 0  # steps in a row that have changed nothing
        self._circles = guide.Circles()
        self._seen = None  # the screen at the end of the last call, None if nobody could or may look
        self._acts, self._shown = 0, False  # calls of act so far; the last call was one, and its answer has shown everything
        self._left = None  # the move that repeats a step which was not done because the screen had changed; the next look names it
        self._public = {}  # {id of a public network: whether texts may go over it}

    @staticmethod
    def _about():
        with contextlib.closing(frames.Frames()) as pictures:
            info = pictures.info()
        return {k: info[k] for k in ("model", "size") if info.get(k)}

    # An iPhone for skills

    def screen(self):
        """A skill may look for a minute until something appears. The person sees that meanwhile, and a touch of theirs ends it. So does another iPhone:
        a skill does not notice that, so this is no look «anew»."""
        self._going_on()
        self.link("activity", step="look")
        return self.phone.screen()

    def picture(self):
        return self.phone.picture()

    def _going_on(self):
        """Raises if the call was cancelled or takes too long."""
        if self._stop and self._stop.is_set():
            raise PhoneError("STOPPED", "the call was cancelled")
        if time.monotonic() > self._end:
            raise PhoneError("TIME_IS_UP", f"a call may take {BUDGET:.0f} s; go on with a new one")

    def _copy(self, text):
        """Into the clipboard of the iPhone, for the step «paste». What Safari has to do for it was not the AI's idea, so nobody is asked about it."""
        phone = self.phone
        self._ask_in_public()

        def going_on():
            try:
                self._going_on()
            except PhoneError:
                phone.meanwhile = lambda: None  # only once: otherwise the way back out of Safari would be cut off as well
                raise

        phone.check, phone.meanwhile = None, going_on
        try:
            there = share.copy_to_phone(text, phone)
        finally:
            phone.check, phone.meanwhile = self._check, self._going_on
        if not there:
            raise PhoneError("CLIPBOARD_FAILED", "the text is in the clipboard of the iPhone, but the app from before did not come back: "
                                                 "look, go there and press key cmd+v")

    def _ask_in_public(self):
        """The text would go over the Wi-Fi without encryption. In each public network the person decides once for this session."""
        net = share.public()
        if not net:
            return
        if net.id not in self._public:
            question, yes, no = PUBLIC[language()]
            self._public[net.id] = self._ask(question.format(self.who), yes, no)
        if not self._public[net.id]:
            raise PhoneError("REFUSED", "the person does not want a text to go over this public Wi-Fi; the step type goes over Bluetooth instead")

    def do(self, step):
        """One step, masked, approved and noted. Raises PhoneError."""
        self._going_on()
        if step.name == "skill":
            return Outcome(step, self._skill(step))
        if step.name == "help":
            return Outcome(step, self._help(step.text))
        if step.name == "status":
            return Outcome(step, guide.state(*self._connected(), self._can_connect()))
        if step.name == "connect":
            return Outcome(step, self._connect())
        if step.name == "pause":
            self.link("pause")
            return Outcome(step, "paused, until the person presses Resume in the window of MirrorHand")
        real, outcome, error = self.privacy.step(step), Outcome(step), None
        try:
            outcome = dataclasses.replace(self.phone.do(real), step=step)
            return outcome
        except PhoneError as e:
            error = e
            if e.code in CUT_OFF and "touch" in self.phone.delays:
                raise UnderWay(e.code, e.detail) from e
            raise
        finally:
            seen = self.phone.bare
            self.journal.step(outcome, self.who, seen and self.privacy.mask(seen, picture=True), error=error, delays=self.phone.delays)

    def _veil(self, screen):
        """The texts as the AI may see them. The picture stays: it is needed to know an icon again, and leaves this PC only through zoom()."""
        return dataclasses.replace(self.privacy.mask(screen), picture=screen.picture)

    def _check(self, step, element, screen, agreed=None):
        """Returns what the person has said yes to, None if they need not be asked. agreed: what that was a moment ago; it is returned if it still
        counts. A yes counts for the recipient, the button and the text that they have read, not for what has come meanwhile."""
        risk = guard.risk(step, element, self.phone.bare, language())  # the person reads what really stands there
        self._must_be_allowed(risk)
        if agreed or not risk:
            return agreed if agreed and risk and agreed.covers(risk) else None
        box = [min(max(v / size, 0.0), 1.0) for v, size in zip(element.box, (WIDTH, screen.height) * 2, strict=True)] if element else None
        self._must_agree(risk, box)
        return risk

    def approve(self, risk):
        """For what is no step, such as accepting a call: the person decides about it in the same way. risk: from guard.py, or None."""
        with self._turn:
            self.link("activity", step="think")  # refused while the person uses the iPhone
            try:
                self._must_be_allowed(risk)
                if risk:
                    self._must_agree(risk)
                self._going_on()  # nothing happens any more for a program that has gone meanwhile
            finally:
                self.link("activity")

    @staticmethod
    def _must_be_allowed(risk):
        if risk and risk.rule == "never":
            raise PhoneError("FORBIDDEN", f"the person never allows this ({risk.kind}); do not try it another way")

    def _must_agree(self, risk, box=None):
        if not self._ask(risk.question, risk.yes, risk.no, box):
            raise PhoneError("REFUSED", "the person said no; do not try it another way")

    def _ask(self, question, yes, no, box=None, seconds=ANSWER):
        """-> whether the person said yes. Raises NOT_APPROVED without an answer."""
        said = self.link("ask", wait=seconds + 5, text=question, yes=yes, no=no, box=box, seconds=seconds)["answer"]
        if said not in ("yes", "no"):
            raise PhoneError("NOT_APPROVED", f"nobody answered at the PC within {seconds:.0f} s; tell the person that you are waiting for them")
        return said == "yes"

    def _connect(self):
        """Only the person can unlock the iPhone, so they are asked first. The touches are those that MirrorHand has learned, not the AI's."""
        status, picture = self._connected()
        if picture["state"] == "live":
            return "the iPhone is mirrored already"
        if status["paused"]:
            raise PhoneError("HUMAN_IN_CONTROL", "the person has paused you")
        if not self._can_connect():
            raise PhoneError("CONNECT_FAILED", "MirrorHand cannot start the mirroring itself: the iPhone is not near, or this has to be learned first")
        question, yes, no = UNLOCKED[language()]
        if not self._ask(question.format(self.who), yes, no, seconds=FIRST):
            raise PhoneError("REFUSED", "the person does not want the iPhone to be connected now")
        api("POST /v1/connect", wait=STARTS)
        return "the iPhone is mirrored again"

    @staticmethod
    def _can_connect():
        with contextlib.suppress(PhoneError):
            return api("GET /v1/status", wait=5)["phone"]["connect"]
        return False

    def _skill(self, step):
        report = skills.run(skills.load(step.text), self, step.options)
        if not report.ok:
            raise PhoneError(report.code if report.code in skills.NEVER else "SKILL_STOPPED", str(report))
        return str(report)

    @staticmethod
    def _help(topic):
        if topic == "steps":
            return steps.describe()
        if topic == "skills":
            return "\n".join(f"{s.name}: {s.description}" for s in skills.every()) or "no skills yet"
        known = guide.topic(topic) if topic else guide.topics()
        if known:
            return known
        skill = skills.load(topic)
        return "\n".join([f"{skill.name}: {skill.description}", *(f"{name}: {text}" for name, text in skill.inputs.items())])

    @contextlib.contextmanager
    def until(self, stop, budget=math.inf):
        """Whatever uses this iPhone in here ends before its next step once stop is set, or after so many seconds."""
        with self._turn:
            self._stop, self._end = stop, time.monotonic() + budget
            try:
                yield self
            finally:
                self._stop, self._end = None, math.inf

    # What an AI calls

    def look(self, region=None, full=False):
        with self._turn, self._guided("look"):
            self.link("activity", step="look", anew=True)
            text = self._news(region, full)
            self.link("activity", step="think")
            self._seen, shown, self._shown = self.phone.screen(), self._shown, False
            looks = 0 if full else self._circles.again("look", (self._acts, self._texts()))  # steps in between are counted by themselves
            way = self._left or (None if region else self._blank() or guide.way_out(looks))
            if text == "no change" and shown and not way:
                return guide.SEEN  # else a small model looks once more, at everything, and then at a picture
            return f"{text}\n{way}" if way else text

    def _news(self, region=None, full=False):
        return self.phone.memory.describe(self.phone.screen(), full=full, region=region)

    def run(self, spec, stop=None, budget=BUDGET, progress=None):
        """Runs steps until one fails. stop: an event that ends it before the next step. progress: called with (number, total, step) before each."""
        with self.until(stop, budget), self._guided(spec):
            todo, said, changed, error = steps.parse(spec), [], [], None
            if not todo:
                raise PhoneError("BAD_STEP", "no steps, for example: open Settings; tap Bluetooth")
            vain = None  # (number, step, the screen) of the last one that should have changed something and has not
            for i, step in enumerate(todo, 1):
                if progress:
                    progress(i, len(todo), step)
                try:
                    self._not_blindly(step, vain)
                    outcome = self.do(step)
                except PhoneError as e:
                    error = self._after_the_person(e)
                    break
                except Exception as e:  # a mistake in this program must not hide which steps are done
                    error = self._mistake(e, UnderWay if "touch" in self.phone.delays else PhoneError)
                    break
                vain = self._in_vain(i, step, outcome, vain)
                changed.append(outcome.changed)
                text = outcome.text
                if step.name == "open" and not text and all(s.name == "wait" for s in todo[i:]):
                    text = f"{step.text} is open now"  # a small model took the buttons of the app for a menu that leads to it
                text = "; ".join(filter(None, (text, self._advice(outcome.changed))))
                if text:
                    said.append((i, text))
            self._stop, self._end = None, math.inf
            self._acts, self._shown, unseen, screen = self._acts + 1, True, None, ""
            if error or step.name not in TELLS:
                screen, unseen = self._last_look(error)
            move = self._move(spec, error or unseen, step if error else None, todo[i:], tuple(said))
            self._left = guide.if_still_right(step, todo[i:]) if error and error.code == "CHANGED" else None
            return Report(len(todo), i - 1 if error else i, tuple(said), error, step.source[:80] if error else "", screen, tuple(changed), str(move or ""))

    def _in_vain(self, i, step, outcome, before):
        """What _not_blindly() has to know after this step. A text field that a touch has made active only shows a cursor, and nobody sees that."""
        if outcome.changed is None and step.name not in ("expect", "gone"):  # it has touched nothing and found nothing out
            return before
        field = outcome.target and outcome.target.kind == "field"
        return (i, step, self.phone.eyes.still) if outcome.changed is False and steps.shows(step) and not field else None

    def _not_blindly(self, step, vain):
        """The page that this step was meant for may never have come. Then a point or the enter key would press something else."""
        if vain and steps.blind(step) and self.phone.stands_still(vain[2]):
            raise PhoneError("NO_EFFECT", f"not done, because step {vain[0]} «{vain[1].source[:40]}» has changed nothing, and this one does not say "
                                          "what it has to find")

    def _advice(self, changed):
        if changed is None:  # it has touched nothing
            return ""
        self._vain = 0 if changed else self._vain + 1
        return f"{self._vain} steps in a row have changed nothing" if self._vain >= VAIN else ""

    def _last_look(self, error):
        """(what is new on the screen or why nobody can see it, the error in that case)

        error: what has ended the steps. If another iPhone has come into use only after them, the AI does not know that yet. Then it hears of it instead
        of seeing a screen that it would take for the one before, and has to look by itself."""
        self._seen = None
        try:
            try:
                self.link("activity", step="look")  # else the memory would take the page of the person for one that the AI has been told
            except PhoneError as e:
                if not error or (e.code, e.detail) != (error.code, error.detail) or e.code != "CHANGED":
                    raise
                self.link("activity", step="look", anew=True)  # this is what the report says already
            text = self._news()
            self.link("activity", step="think")
            self._seen = self.phone.screen()
            return text, None
        except PhoneError as e:
            return str(e), e
        except Exception as e:
            e = self._mistake(e)
            return str(e), e

    @contextlib.contextmanager
    def _guided(self, call):
        """What ends a whole call with an error says what to do next as well."""
        self._seen = None
        try:
            yield
        except PhoneError as e:
            e.move = e.move or str(self._move(call, e))
            raise

    def _move(self, call, error, step=None, rest=(), said=()):
        """The next move of the AI, None as long as nothing stalls."""
        seen = self._seen
        times = max(self._circles.again(call, (error.code if error else "", said, self._texts())), self._vain - VAIN + guide.SAME)
        if not error:
            return self._blank() or guide.way_out(times)
        stall = guide.Stall(
            error.code, error.detail, step, tuple(s.source for s in rest), seen.elements if seen else (), seen.height if seen else 0.0,
            home=bool(seen) and self.phone.was_at_home(), missing=self._missing() if error.code in CONNECTION else (),
            known=error.code in ("NO_PICTURE", "MIRROR_OFF") and self._can_connect(), begun=isinstance(error, UnderWay))
        return guide.way_out(times, guide.move(stall))

    def _texts(self):
        """What the last call has ended with, to notice a circle."""
        return tuple(e.text for e in self._seen.elements if e.y > eyes.BAR) if self._seen else ()  # without the clock

    def _blank(self):
        """A film has no texts either, but nobody writes there."""
        if not self._seen or self.phone.eyes.restless or self.phone.writes:
            return None
        return guide.blank(self._seen.elements, self._seen.height)

    def _connected(self):
        with contextlib.closing(frames.Frames()) as pictures:
            return self.link("status", wait=5), pictures.info()

    def _missing(self):
        with contextlib.suppress(PhoneError):
            return guide.connection(*self._connected())
        return ()

    def _mistake(self, e, kind=PhoneError):
        log.error("a mistake in MirrorHand: %s", mistake(e))
        return kind("INTERNAL", mistake(e))

    def _after_the_person(self, error):
        """Wait until the person gives the iPhone back. Then the AI goes on by itself, instead of asking again and again."""
        if error.code != "HUMAN_IN_CONTROL":
            return error
        with contextlib.suppress(PhoneError):  # MirrorHand may end meanwhile. What has been done still has to be told
            while time.monotonic() < self._end and not (self._stop and self._stop.is_set()):
                if self.link("status")["state"] != "human":
                    return type(error)(error.code, "the person has used the iPhone meanwhile, now it is your turn again; it may show another page")
                time.sleep(POLL)
        return error

    def zoom(self, region=None, grid=False):
        """(a picture of the screen or a part of it with private things blackened, pixels for each unit, the part)"""
        with self._turn, self._guided("zoom"):
            self.link("activity", step="look", anew=True)
            self.phone.screen()
            screen = self.privacy.mask(self.phone.bare, picture=True)
            self.link("activity", step="think")
            x0, y0, x1, y1 = region or (0, 0, WIDTH, screen.height)
            if not (x0 < x1 and y0 < y1 and x0 < WIDTH and y0 < screen.height and x1 > 0 and y1 > 0):
                raise PhoneError("BAD_REGION", f"left, top, right, bottom inside 0 0 {WIDTH} {screen.height:.0f}")
            (x0, x1), (y0, y1) = _wide(x0, x1, WIDTH), _wide(y0, y1, screen.height)
            k, scale = screen.picture.width / WIDTH, min(2.0, LARGE / max(x1 - x0, y1 - y0)) if region else 1.0
            size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
            part = screen.picture.resize(size, Image.Resampling.LANCZOS, tuple(v * k for v in (x0, y0, x1, y1)))
            return (_with_grid(part, x0, y0, scale) if grid else part), scale, (x0, y0, x1, y1)


def _wide(a, b, end):
    """The same part, but inside the screen and not too small."""
    a, b = max(a, 0), min(b, end)
    more = max(0, SMALL - (b - a)) / 2
    a = min(max(a - more, 0), max(end - SMALL, 0))
    return a, min(max(b + more, a + SMALL), end)


def _with_grid(picture, left, top, scale):
    """Lines every 50 units with their coordinates, so that an AI can read off where something is."""
    lines = Image.new("RGBA", picture.size)
    draw = ImageDraw.Draw(lines)
    for across, begin, size in (True, left, picture.width), (False, top, picture.height):
        for v in range(math.ceil(begin / GRID) * GRID, math.floor(begin + size / scale) + 1, GRID):
            at = (v - begin) * scale
            draw.line([(at, 0), (at, picture.height)] if across else [(0, at), (picture.width, at)], (255, 0, 200, 110))
            spot = (at + 2, 0) if across else (1, at + 1)
            draw.rectangle(draw.textbbox(spot, str(v)), (0, 0, 0, 190))
            draw.text(spot, str(v), (255, 255, 255, 255))
    return Image.alpha_composite(picture.convert("RGBA"), lines).convert("RGB")
