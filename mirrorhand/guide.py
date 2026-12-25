# SPDX-License-Identifier: FSL-1.1-MIT
"""What an AI does next when something stalls: for each error code one move, to copy, or one sentence for the person.

    next: call act with: scroll to "Battery"; tap Battery
    next: tell the person: «Please unlock the iPhone.» When they have done it, call look

A small model repeats what has failed, or gives up, if an error only says what is wrong. If it gets several ways to
choose from, it often takes none. So there is exactly one. A step that works says nothing of this: an AI reads every
word again in each later step. scripts/rules.py fails if a code that an AI can get has no move here.
"""

import re
from collections import deque
from dataclasses import dataclass, field

from mirrorhand.model import WIDTH, Element
from mirrorhand.steps import STEPS, Step, quote, split

LONG = 300  # characters; the rest of a call is only repeated in a move up to here
SAME, STUCK = 3, 5  # so often the same call with the same result: first another way, then the person
CALLS = 12  # so many calls back it counts
HELP = "I cannot get any further here. Please help me on the iPhone."
FREE = 40  # units above and below a point where nothing stands, so that a touch there can only wake up a text field
BARS = 140  # units at the top and at the bottom where such a point would hit the title or a bar
TITLE = 160  # units from the top; what stands above is the clock, the bar and the title


@dataclass(frozen=True)
class Move:
    """say: a sentence for the person. steps: for act. tool: another call. Without a tool and steps the AI has to stop after saying it."""

    say: str = ""
    steps: str = ""
    tool: str = ""
    aim: str = ""  # for what it is good, if that is not clear from what the AI has just done
    after: str = ""  # a sentence for the person if it has not helped, where a picture would show nothing

    def __str__(self):
        call = f"call act with: {self.steps}" if self.steps else f"call {self.tool}" if self.tool else ""
        if not self.say:
            return f"next: {self.aim}{call}"
        say = self.say.replace("«", "‹").replace("»", "›")
        if not call:
            return f"next: stop here and tell the person: «{say}»"
        return f"next: tell the person: «{say}» {'Then' if self.steps else 'When they have done it,'} {call}"  # else it looks at once, and nothing is done yet


@dataclass(frozen=True)
class Stall:
    """What is known when a step has ended with an error, or a call without any step."""

    code: str
    detail: str = ""
    step: Step | None = None
    rest: tuple[str, ...] = ()  # the steps behind it, as written
    elements: tuple[Element, ...] = ()  # on the screen, as the AI may see them
    height: float = 0.0
    home: bool = False  # the home screen is in front
    missing: tuple[str, ...] = ()  # what the person has to do before there is a connection, from connection()
    known: bool = False  # MirrorHand can start the mirroring from the PC
    begun: bool = False  # the step had already touched something

    def again(self, *before):
        """Some steps, then the one that has failed and those behind it. Only the first ones if that gets too long to read."""
        whole = "; ".join([*before, *map(written, [self.step.source, *self.rest] if self.step else self.rest)])
        return whole if len(whole) <= LONG else "; ".join(before)


def written(source):
    """A step as it must be written in a call: split() has taken away the backslash before its «;»."""
    return source if split(source) == [source] else source.replace(";", "\\;")


SEEN = "no change: the last answer has shown everything, go on with act or answer the person"
LOOK, PICTURE, CONNECT = Move(tool="look with full: true"), Move(tool="zoom"), Move(steps="connect")


# ---------- What is missing for a connection ----------

START = "Please start MirrorHand on the PC."
RESTART = "Please end MirrorHand on the PC and start it again."
UNLOCK = "Please unlock the iPhone."
MIRROR = "On the iPhone, open the Control Center, tap Screen Mirroring, then MirrorHand. The PIN is in the window of MirrorHand on the PC."
RESUME = "Press Resume in the window of MirrorHand when I may go on."
PAIR = "On the iPhone, open Settings, then Bluetooth, turn it off and on, and tap the name of this PC."


def connection(status, picture):
    """What the person has to do, in this order, from the answer of the control port to «status» and from Frames.info(). Empty if all is well."""
    out, trouble = [], str(status.get("trouble") or "")
    if trouble:
        out.append("Please turn on Bluetooth on the PC." if trouble.startswith("BLUETOOTH_OFF") else f"Bluetooth on the PC does not work: {trouble}")
    elif not status.get("bluetooth"):
        out.append(PAIR)
    state = picture.get("state")
    if state == "off":
        out.append(f"The PC cannot receive the picture: {status['receiver']}" if status.get("receiver") else RESTART)
    elif state == "asleep":
        out.append(UNLOCK)
    elif state == "lost":
        out.append(f"The iPhone has lost the Wi-Fi. {MIRROR}")
    elif state != "live":
        out.append(MIRROR)
    return tuple(out)


def state(status, picture, known=False):
    """The answer to the step «status»: how things are, and the one move if something is missing. known: as in Stall."""
    missing = () if known else connection(status, picture)
    who = "the person has paused you" if status.get("paused") else "you may go on"
    said = f"Bluetooth: {'connected' if status.get('bluetooth') else 'not connected'} | picture: {picture.get('state')} | {who}"
    if known and not status.get("paused"):
        return f"{said}\n{CONNECT}"
    if missing or status.get("paused"):
        return f"{said}\n{Move(' '.join(missing) or RESUME, tool='look')}"
    return said


# ---------- One move for each code ----------

def _own(s):
    """pick, close and rotate end an error with the one step that helps: «…: pick 7:05 pm». What was to come after it has to wait: a wheel goes only
    to 7:05, the person wanted 7:07, and the next step may save it."""
    if not s.step or s.step.name not in ("pick", "close", "rotate") or s.code not in ("NOT_FOUND", "AMBIGUOUS", "NO_EFFECT"):
        return None
    if s.step.name == "close" and s.code == "AMBIGUOUS":
        return Move(steps="apps")  # the name in the error is only an example, the cards show which ones there are
    found = re.search(r": ((\w+)(?: .+)?)$", s.detail)
    if not found or found[2] not in STEPS:
        return None
    return LOOK if found[2] == "look" else Move(steps=written(found[1]))


def _connect(s):
    if s.known:
        return CONNECT
    return Move(" ".join(s.missing) or MIRROR, tool="look")


def _no_picture(s):
    return LOOK if "faster than" in s.detail else _connect(s)


def _person(s):
    return LOOK if "your turn again" in s.detail else Move(RESUME, tool="look")


def _not_found(s):
    if not s.step:
        return LOOK
    if s.step.name == "open":
        return Move(f"I cannot find an app «{s.step.text}» on the iPhone.")
    text = s.step.target.text if s.step.target else ""
    if not text or s.step.name == "scroll" or s.step.name == "drag":
        return LOOK
    if s.home:  # nothing to scroll there, and what is on another page of it the search finds
        return Move(steps="; ".join([f"open {quote(text)}", *map(written, s.rest)]))
    return Move(steps=s.again(f"scroll to {quote(text)}"))


def _timeout(s):
    if s.step and s.step.name == "gone":
        return Move(steps=f"gone {quote(s.step.text)} t=30")
    return LOOK


def _not_typed(s):
    if not s.step or s.step.name not in ("type", "paste"):
        return LOOK
    if "keyboard has no" in s.detail:
        return Move(steps="; ".join([f"paste {quote(s.step.text)}", *map(written, s.rest)]))
    fields = [e for e in s.elements if e.kind == "field"]
    if len(fields) == 1 and fields[0].n:
        return Move(steps=s.again(f"tap {fields[0].n}"))
    spot = _empty(s.elements, s.height)
    return Move(steps=s.again(f"tap {spot[0]:.0f} {spot[1]:.0f}")) if spot and not fields else LOOK


def blank(elements, height):
    """For a page with nothing on it but its title, such as a new note: small models look at it again and again and do not see that they can write there."""
    own = [e for e in elements if e.y > TITLE]
    spot = _empty(elements, height) if not own else None
    return Move(steps=f"tap {spot[0]:.0f} {spot[1]:.0f}; type TEXT", aim="to write here, ") if spot else None


def _empty(elements, height):
    """The middle of the largest gap between two rows. A page to write on often has nothing that shows where, and here is nothing to hit by mistake."""
    ends = sorted([(BARS, BARS), (height - BARS, height - BARS), *((e.box[1], e.box[3]) for e in elements)])
    best, low = (0, 0), BARS
    for top, bottom in ends:
        if top <= height - BARS and top - low > best[0]:
            best = top - low, (low + top) / 2
        low = max(low, bottom)
    return (WIDTH / 2, best[1]) if best[0] >= 2 * FREE else None


def _time_is_up(s):
    return LOOK if s.begun or not s.again() else Move(steps=s.again())


def _not_opened(s):
    return Move(steps=s.again("home")) if s.step else LOOK


def _no_effect(s):
    return LOOK if s.detail.startswith("not done") else PICTURE  # the step has to name what it touches, else a question may be in front


def _busy(s):
    return Move(steps=s.again("wait 20"))


def _no(s):
    if s.step and s.step.name == "paste" and "over Bluetooth instead" in s.detail:  # to this Wi-Fi, or to the text itself? Only the person knows
        return Move("You said no to sending the text over this Wi-Fi, so I have stopped. May I type it over Bluetooth instead?")
    return Move(f"You said no to «{s.step.source[:60]}», so I have stopped." if s.step else "You said no, so I have stopped.")


def _unanswered(s):
    step = s.again() or "look"
    return Move("Please press Yes or No in the window of MirrorHand on the PC. I will ask you once more now.", steps=step)


def _bad_step(s):
    """The detail shows one step that is written rightly, but only as an example: «tap Delete» for «delete the message». So it is not a move to copy."""
    word = re.search(r"; write: ([a-z]+)", s.detail)
    return Move(steps=f"help {word[1]}" if word and word[1] in STEPS else "help steps")


def _skill(s):
    return Move(steps=f"help {s.step.text}") if s.step and s.step.name == "skill" else Move(steps="help skills")


def _missing_part(s):
    if s.step and s.step.name == "rotate":
        return Move("On the iPhone, open Settings, Accessibility, Touch, AssistiveTouch, and turn it on. Only its menu turns an app.", tool="look")
    return _broken(s)


def _broken(s):
    return Move(f"This does not work, MirrorHand says: {s.code} {s.detail}"[:200])


MOVES = {
    # The call was wrong
    "BAD_STEP": _bad_step, "UNKNOWN_TOOL": LOOK, "BAD_REGION": PICTURE,
    "NO_SKILL": Move(steps="help skills"), "BAD_INPUT": _skill,
    # The screen is another one than expected
    "NOT_FOUND": _not_found, "AMBIGUOUS": LOOK, "NUMBER_GONE": LOOK, "NO_ICON": LOOK, "TIMEOUT": _timeout, "CHANGED": LOOK, "NO_EFFECT": _no_effect,
    "NOT_TYPED": _not_typed, "NOT_OPENED": _not_opened, "NO_SEARCH": LOOK,  # a question is in front, and nobody may answer it unread
    "SKILL_STOPPED": LOOK, "NOT_REACHED": LOOK, "NOTHING_DONE": LOOK, "ONLY_ONCE": LOOK,
    "CLIPBOARD_FAILED": LOOK, "PAGE_NOT_OPENED": Move("The iPhone and the PC have to be in the same Wi-Fi.", tool="look"),
    "NO_NETWORK": Move("Please connect the PC to the Wi-Fi of the iPhone.", tool="look"),
    # Nobody knows whether it was done, or the call has ended
    "UNKNOWN_RESULT": LOOK, "STOPPED": LOOK, "TIME_IS_UP": _time_is_up,
    # The person
    "HUMAN_IN_CONTROL": _person, "REFUSED": _no, "NOT_APPROVED": _unanswered, "BUSY": _busy,
    "NOT_SHOWN": Move("Please open the window of MirrorHand, so that I can ask you there."),
    "FORBIDDEN": Move("You do not allow this in the settings of MirrorHand, so I have stopped."),
    "HIDDEN": Move("Please type this yourself on the iPhone: I may not see it.", tool="look"),
    "LANDSCAPE": Move(steps="home", after="Please hold the iPhone upright."),  # nobody knows which way it lies; the home screen stands upright
    # Such an app takes the PC for a television. Nobody sees its buttons, but the way out needs no finger
    "VIDEO_ONLY": Move(steps="home", after="This app sends only its video to the PC, so I cannot operate it. May I use its website in Safari?"),
    # The connection
    "NO_PICTURE": _no_picture, "MIRROR_OFF": _connect, "NO_BLUETOOTH": _connect, "NO_TOUCH": _connect, "NOT_DELIVERED": _connect,
    "BLUETOOTH_OFF": _connect, "BLUETOOTH_REFUSED": _connect, "CONNECT_FAILED": _connect,
    "NOT_RUNNING": Move(START, tool="look"), "NO_ANSWER": Move(RESTART, tool="look"),
    "OCR_FAILED": LOOK,
    "NOT_AVAILABLE": _missing_part,
    # Nothing that an AI could do about it
    **dict.fromkeys(("NO_OCR_LANGUAGE", "BAD_SKILL", "INTERNAL", "ERROR", "BAD_COMMAND", "NOT_ALLOWED", "TOO_LATE", "TOO_LARGE",
                     "FILE_NOT_READABLE", "SKILL_EXISTS", "SKILL_NOT_SAVED"), _broken),
}


def move(stall):
    """The one move after this error."""
    found = _own(stall) or MOVES.get(stall.code, _broken)
    return found if isinstance(found, Move) else found(stall)


def if_still_right(step, rest):
    """After CHANGED and a look: only now can the AI judge whether the step still does what it was meant for. The person is asked anew as well."""
    steps = Stall("CHANGED", step=step, rest=tuple(s.source for s in rest)).again()
    return Move(steps=steps, aim="only if the name, the text and the price on this page are still what the person wants, ")


# ---------- Going round in circles ----------

@dataclass
class Circles:
    """Notices that an AI sends the same call again and again and lands on the same screen each time."""

    calls: deque = field(default_factory=lambda: deque(maxlen=CALLS))

    def again(self, call, result):
        """How often this call has ended like this lately, this time included."""
        now = " ".join(call.casefold().split()), result
        self.calls.append(now)
        return self.calls.count(now)


def way_out(times, usual=None):
    """The usual move, or none. After so many equal calls another one: first a picture, then the person."""
    if times < SAME:
        return usual
    if usual and (usual.say or usual.after):  # it has told them already, now it has to wait for them
        return Move(usual.after or usual.say)
    return PICTURE if times < STUCK else Move(HELP)


# ---------- Help ----------

TOPICS = {  # name: (what for, how). Every line that begins with «act:» can be copied, tests run them through the parser
    "settings": ("change a setting", """\
act: open Settings; scroll to Battery; tap Battery; set "Low Power Mode" on
Put your names in place of Battery and "Low Power Mode". The answer shows the page afterwards."""),
    "web": ("look something up", """\
act: open duckduckgo.com/?q=weather+bern; read
Put + between the words. Then tap a result, and: read"""),
    "write": ("write a text, ask before it is sent", """\
act: open Notes; tap 250 500; type Milk and bread
Tap the text field first, then type. Is it a message? Do not tap Send. Show the person the text and wait for their yes."""),
    "read": ("read a long text", """\
act: read all
It scrolls by itself. If the answer says «write: read all», do that, until it says: this is the end of the page"""),
    "find": ("find something in a list", """\
act: scroll to Anna
It looks through the whole page, down and then from the top. Not there? Tap the search field, type the name."""),
}


def topics():
    """The answer to «help»."""
    lines = [f"help {name}: {what}" for name, (what, _) in TOPICS.items()]
    return "\n".join([*lines, "help skills: saved skills, start one with: skill NAME", "help steps: all steps", "status: what is connected, what is missing"])


def topic(name):
    """The answer to «help settings» or «help tap», None if it is neither a topic nor a step."""
    if name in TOPICS:
        return TOPICS[name][1]
    return f"{name}: {STEPS[name][2]}" if name in STEPS else None
