# SPDX-License-Identifier: FSL-1.1-MIT
"""The step language: what an AI agent, a skill or a person can write to use the iPhone.

    open Settings; tap Wi-Fi; expect "My network" t=5

Steps are separated by «;» or line breaks. All of them are checked before the first one runs.

A small model writes «Click on "Wi-Fi"», «tap(5)» or a list in JSON. That is taken as long as it can mean only one thing.
Whatever is not clear is refused, with one right step to copy.
"""

import difflib
import json
import math
import re
from dataclasses import dataclass, field, replace

from mirrorhand.model import WIDTH, PhoneError

MAX_WAIT = 60.0  # s
MAX_STEPS = 200


@dataclass(frozen=True)
class Target:
    """What to touch: visible text, a number from the last look, or a point."""

    text: str = ""
    n: int = 0
    at: tuple[float, float] | None = None
    nth: int = 0  # which one from the top, if the text is there several times; 0: not said, it must be clear

    def __str__(self):
        name = quote(self.text) if self.text else str(self.n) if self.n else f"{self.at[0]:g} {self.at[1]:g}"
        return name + (f" nth={self.nth}" if self.nth else "")


@dataclass(frozen=True)
class Step:
    name: str
    source: str  # as written
    target: Target | None = None
    to: Target | None = None  # where a drag ends
    text: str = ""
    texts: tuple[str, ...] = ()  # several, of which one is enough
    numbers: tuple[float, ...] = ()
    options: dict = field(default_factory=dict)

    def __str__(self):
        return self.source


# Name: (kind of arguments, options, what it does). The help text for agents is made from this table.
STEPS = {
    "open": ("text", (), "open an app by name, or a web address in Safari"),
    "home": ("none", (), "home screen"),
    "back": ("none", (), "previous page"),
    "apps": ("none", (), "app switcher"),
    "close": ("app", (), "close an app in the app switcher: close Notes; close alone: the app in front. Ends on the home screen"),
    "tap": ("target", ("nth",), "tap a number from look, a point «x y» or visible text; tap? goes on if it is not there: tap? Not now"),
    "hold": ("target", ("nth", "s"), "long press, s=0.8"),
    "double": ("target", ("nth",), "double tap"),
    "type": ("typed", (), "type the rest of the step as it is"),
    "paste": ("text", (), "put in a text over the clipboard, for emoji and other signs no keyboard has"),
    "clear": ("none", (), "empty the text field"),
    "key": ("keys", (), "press keys: enter, esc, cmd+l, shift+tab; delete takes away the character left of the cursor, "
                             "forwarddelete the one to the right; key keyboard shows or hides the keyboard of the iPhone"),
    "set": ("switch", ("nth",), "turn a switch on or off: set Wi-Fi on"),
    "pick": ("wheel", ("nth",), "turn the wheels to a time, a date or a text: pick 7:30, pick 24 December 2026, pick Finland. Presses no Save"),
    "scroll": ("scroll", ("nth",), "scroll down, scroll up 3, scroll to Text"),
    "flick": ("direction", (), "flick left, right, up or down: next page, dismiss"),
    "pinch": ("pinch", ("nth",), "zoom with two fingers: pinch out, pinch in, pinch out Map"),
    "swipe": ("line", ("ms",), "swipe x1 y1 x2 y2, stops without momentum"),
    "drag": ("drag", (), "drag A to B: press, move, let go"),
    "rotate": ("side", (), "turn an app: rotate left or right into landscape, rotate upright. Needs AssistiveTouch"),
    "expect": ("texts", ("t",), "wait until the text is there, t=6; or one of several: expect \"Sent\" \"Try again\""),
    "gone": ("texts", ("t",), "wait until the text is gone, t=6"),
    "wait": ("seconds", (), "wait for so many seconds"),
    "look": ("region", (), "list everything on the screen, or in x0 y0 x1 y1"),
    "read": ("read", ("t",), "only the text, as sentences; read all: the whole page, scrolls to its end, t=30; read all back: and up again"),
    "find": ("text", (), "position of a text"),
    "name": ("name", (), "teach an icon its name for good: name 12 Cart"),
    "skill": ("skill", None, "run a saved skill: skill name input=value"),
    "status": ("none", (), "what is connected, and what is missing"),
    "connect": ("none", (), "bring the picture of the iPhone back; MirrorHand asks the person first"),
    "pause": ("none", (), "stop using the iPhone until the person presses Resume"),
    "help": ("text?", (), "how to do something: help settings, help web, help write, help read, help find, help skills"),
}
ALIASES = {"tapt": "tap", "text": "type", "sleep": "wait"}
MAYBE = ("tap", "hold", "double", "set")  # with a «?» behind the name they go on if their target is not there
LIMITS = {"t": (0.0, MAX_WAIT), "s": (0.0, 5.0), "ms": (50.0, 3000.0), "nth": (1, 99)}
DIRECTIONS = ("up", "down", "left", "right")

# What others call it, and what they do not mean by it: «delete», «send» or «toggle» are not clear enough.
WHOLE = {  # the whole step, without «the» and «a»
    "back": "go back; navigate back; press back; back button; press back button; tap back button; previous page",
    "home": "go home; go to home; home screen; go to home screen; home button; press home button",
    "apps": "app switcher; open app switcher; recent apps; show recent apps",
    "clear": "clear field; clear text; clear text field; clear input; clear input field; empty field; empty text field",
    "key enter": "enter; press enter; hit enter; press return; hit return; press enter key; press return key; enter key",
    "scroll down": "scroll; page down; scroll page down", "scroll up": "page up; scroll page up",
    "scroll up 20": "scroll to top; scroll to top of page",
    "scroll down 20": "scroll to bottom; scroll to bottom of page; scroll to end; scroll to end of page",
    "pinch out": "zoom in", "pinch in": "zoom out",
    "look": "look at screen; screenshot; take screenshot; show screen; see screen; get screen",
    "read": "read screen; read text; read page",
    **{f"flick {d}": f"swipe {d}; swipe to {d}; flick to {d}" for d in DIRECTIONS},
}
BEGINS = {  # its first words
    "tap": "tap on; click; click on; press; press on; touch; touch on; select; choose; push; hit",
    "hold": "hold on; long press; long press on; long tap; long tap on; long click; press and hold; tap and hold",
    "double": "double tap; double tap on; double click; double click on",
    "open": "open app; open application; launch; launch app; start app; run app",
    "type": "text; type_text; input; input text; enter; enter text; write; write text",
    "key": "press key; hit key; key press",
    "drag": "drag and drop",
    "wait": "sleep; pause; wait for; wait until; wait for text",
    "expect": "verify; assert",
    "close": "quit; force quit; force close; kill",
    "scroll to": "scroll down to; scroll up to; scroll until",
    "skill": "run skill; use skill; start skill",
    "visit": "open url; open URL; open website; open web page; open page; open link; go to; goto; visit; navigate to; browse to",  # «open» if it is an address
}
SWITCH = re.compile(r"(?i)(?:(?:turn|switch)[ _](on|off)|(enable|activate)|(disable|deactivate))\b[ :]*(.+)|(?:turn|switch) (.+?) (on|off)")
STATES = {"on": "on", "true": "on", "enabled": "on", "off": "off", "false": "off", "disabled": "off"}
KEYS = re.compile(r"(\w+\+)+\S+|esc|escape|tab|backspace")  # behind «press» these are keys and no text
AROUND = "steps", "actions", "commands", "action", "command", "step"  # names of the list or the text with all steps, in an object
REMARKS = "reason", "description", "comment", "thought", "explanation", "id"  # and what is not part of a step
# What is not clear, and the step that it may be. It is only shown.
UNCLEAR = {
    "press home": "home", "select all": "key cmd+a", "toggle": "set {} on", "check": "set {} on", "send": "tap Send", "submit": "tap Send",
    "delete": "tap Delete", "remove": "tap Delete", "search": "tap Search", "exit": "home", "dismiss": "tap Close",
    "cancel": "tap Cancel", "confirm": "tap OK", "return": "back", "go to": "open {}", "goto": "open {}", "navigate to": "open {}", "visit": "open {}",
    "start": "open {}", "switch to": "open {}", "call": "tap Call", "buy": "tap Buy", "copy": "key cmd+c", "undo": "key cmd+z",
    "refresh": "swipe 250 300 250 800", "scroll right": "flick left", "scroll left": "flick right",
}
EXAMPLES = {
    "open": "open Settings", "tap": "tap Wi-Fi", "hold": "hold Photos", "double": "double Map", "type": "type Hello", "paste": "paste Hello", "key": "key esc",
    "set": "set Wi-Fi on", "scroll": "scroll down", "flick": "flick left", "pinch": "pinch out", "swipe": "swipe 250 800 250 300", "drag": "drag Milk to Bread",
    "rotate": "rotate left", "close": "close Notes", "pick": "pick 7:30",
    "expect": "expect Done", "gone": "gone Loading", "wait": "wait 2", "find": "find Total", "name": "name 12 Cart", "skill": "help skills",
}  # of the others the name alone
_OTHER = r"“([^”\n]*)”|„([^“”\n]*)[“”]|«([^»\n]*)»|‹([^›\n]*)›|‘((?:[^’\n]|’(?=\w))*)’|'((?:[^'\n]|'(?=\w))*)'|`([^`\n]*)`"  # quotes that mean the same as "…"
_TOKEN = re.compile(rf'\s*(?:"((?:[^"\\]|\\.)*)"|(?:{_OTHER})(?=\s|$)|(\S+))')
_QUOTED = re.compile(rf"(?:{_OTHER})(?=[\s;,)]|$)")
_CLOSES = re.compile(r'(?:[^"\\]|\\.)*"(?=[\s;,)]|$)', re.DOTALL)
_CALL = re.compile(r"\s*\w+\(")
_MARK = re.compile(r"(?:[-*•]|\d{1,2}[.)])\s+(?=\w)")  # of a list, before a step
_JOINS = r"(?:\s{0,3}(?:,|->|→)\s{0,3}(?:and\s{1,3})?(?:then\s{1,3})?|\s{1,3}(?:and then|and|then)\s{1,3})"  # with no end, many spaces take for ever
# Two steps in one: no app is called «Settings and tap Wi-Fi», and nothing belongs behind a number. In other texts the words may be meant
_JOINED = re.compile(rf"(?i)((?:open|launch|start)\s+[^\"“„«'`,]+?|(?:tap|click|click on|press|hold|double)\s+\d+){_JOINS}"
                     r"((?:tap|click|press|type|enter|write|scroll|swipe|set|turn|open|wait|expect)\s+\S.*)")
_SENDS = re.compile(rf"(?i)(\S.*?){_JOINS}(?:press|hit|tap|click|click on|key)\s+(?:the\s+)?(enter|return|send)(?:\s+(?:key|button))?[.!]?")
_SIGNS = {"n": "\n", "t": "\t"}  # behind a backslash. A new line is typed with Shift, so that no chat sends what stands there


def quote(text):
    """Text as it must be written in a step, so that parse() gives back the same text."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def _plain(text):
    return re.sub(r"\\(.)", lambda m: _SIGNS.get(m[1], m[1]), text)


def split(spec):
    """Cut at «;» and line breaks, but not inside quotes or after a backslash. # at the start of a step is a comment."""
    out, cur, quoted, i = [], "", False, 0
    while i < len(spec):
        c = spec[i]
        if c == "\\" and i + 1 < len(spec):
            cur += ";" if spec[i + 1] == ";" and not quoted else spec[i: i + 2]
            i += 2
            continue
        before = cur[-1:]
        begins = not before.strip() or before in "(," and _CALL.match(cur)
        if not quoted and begins and (m := _QUOTED.match(spec, i)):
            cur += m[0]
            i = m.end()
            continue
        if c == '"' and (quoted or begins or before == "=" and cur.lstrip().startswith("skill ")):
            quoted = not quoted  # an inch sign or a quote in the middle of a word is just a character
        if (c == ";" and not quoted) or c in "\r\n" and not (quoted and _CLOSES.match(spec, i)):  # else a quote was forgotten
            out, cur, quoted = [*out, cur], "", False
        else:
            cur += c
        i += 1
    lines = [_MARK.sub("", s.strip(), count=1) if _MARK.match(s.strip()) else s.strip() for s in [*out, cur]]
    return [s[1:-1] if s[0] == s[-1] == "`" else s for s in lines if s.strip("`") and not s.startswith(("#", "```"))]


def _tokens(rest):
    """[(text, was quoted)]"""
    return [(m[9], False) if m[9] is not None else (_plain(m[1]), True) if m[1] is not None else (next(t for t in m.groups()[1:8] if t is not None), True)
            for m in _TOKEN.finditer(rest)]


def _number(text, what="a number"):
    try:
        v = float(text)
    except ValueError:
        raise ValueError(f"{what} expected, not «{text}»") from None
    if not math.isfinite(v):
        raise ValueError(f"{what} expected, not «{text}»")
    return v


def _options(rest, allowed):
    """Cut «name=value» off the end."""
    found = {}
    names = [*(allowed or ()), *(["timeout"] if "t" in (allowed or ()) else [])]
    while names and (m := re.search(rf"(?:^|\s)({'|'.join(names)})=(\S+)\s*$", rest)):
        name = "t" if m[1] == "timeout" else m[1]
        low, high = LIMITS[name]
        v = _number(re.sub(r"(?<=\d)s$", "", m[2]), name)
        if not low <= v <= high:
            raise ValueError(f"{name} must be between {low:g} and {high:g}")
        found[name] = int(v) if name == "nth" else v
        rest = rest[: m.start()]
    return rest.strip(), found


def _text(rest):
    """The rest as it is; one pair of quotes around all of it does not belong to the text."""
    m = _TOKEN.fullmatch(rest)
    text = _tokens(rest)[0][0] if m and m[9] is None else rest
    if not text:
        raise ValueError("text expected")
    return text


def _typed(rest, _):
    if m := _SENDS.fullmatch(rest):  # not guessed: this may be a part of the text
        key = "tap Send" if m[2].lower() == "send" else "key enter"
        raise ValueError("the words behind the text would be typed as well", f"type {m[1]}; {key}")
    return {"text": _text(rest)}


def _texts(rest, _):
    """One text, or several in quotes."""
    tokens = _tokens(rest)
    if len(tokens) > 1 and all(quoted and text for text, quoted in tokens):
        return {"text": tokens[0][0], "texts": tuple(text for text, _ in tokens)}
    return {"text": _text(rest)}


def _target(rest, nth=0, words_only=False):
    tokens = _tokens(rest)
    if not tokens:
        raise ValueError("needs a number from look, a point «x y» or visible text")
    if not words_only and not any(quoted for _, quoted in tokens):
        if m := re.fullmatch(r"(?:#|(?:number|element|no\.?|nr\.?) )?(\d{1,3})\.?|\[(\d{1,3})\]|\((\d{1,3})\)", rest):
            n = int(m[1] or m[2] or m[3])
            return Target(n=n) if n else Target(text="0")
        if re.fullmatch(r"\d{1,3},\d{3}", rest):
            raise ValueError(f"is «{rest}» a text or a point", f"tap {rest.replace(',', ' ')}")
        if m := re.fullmatch(r"(?:at )?[(\[]?(?:x ?[=:] ?)?(-?\d+(?:\.\d+)?)(?:, ?| )(?:y ?[=:] ?)?(-?\d+(?:\.\d+)?)[)\]]?", rest):
            x, y = float(m[1]), float(m[2])
            if not (0 <= x <= WIDTH and y >= 0):
                raise ValueError(f"the point {x:g} {y:g} is outside the screen, which is {WIDTH} wide", "tap 250 300")
            return Target(at=(x, y))
    if len(tokens) == 1:
        return Target(text=_text(rest), nth=nth)
    return Target(text=rest, nth=nth)


def _switch(rest, nth):
    m = re.fullmatch(rf"(?i)(.+?)(?:\s+(?:to\s+)?|\s*[=:]\s*)\"?({'|'.join(STATES)})\"?", rest)
    if not m and (time := re.search(r"(?i)\b\d{1,2}:\d{2}(?: ?[ap]m)?$", rest)):
        raise ValueError("turns a switch, not a wheel", f"pick {time[0]}")
    if not m:
        raise ValueError("needs a name and on or off", f"set {rest} on" if rest else "set Wi-Fi on")
    return {"target": _target(m[1], nth), "text": STATES[m[2].lower()]}


def _drag(rest, _):
    m = re.fullmatch(r'("(?:[^"\\]|\\.)*"|.+?) to (.+)', rest)
    if not m:
        raise ValueError("needs two ends")
    return {"target": _target(m[1]), "to": _target(m[2])}


def _direction(rest, _):
    if rest.lower() not in DIRECTIONS:
        raise ValueError(f"goes {', '.join(DIRECTIONS)}")
    return {"text": rest.lower()}


def _side(rest, _):
    side = {"portrait": "upright"}.get(rest.lower(), rest.lower())
    if side not in ("left", "right", "upright"):
        raise ValueError("goes left, right or upright")
    return {"text": side}


def _app(rest, _):
    """No name for the app in front. A card is called like its app, and «close the dialog» must not close one."""
    name = re.sub(r"^(?:[Tt]he )?(?:app )?|(?<=\S) app$", "", _text(rest)) if rest else ""
    if _PART.fullmatch(name):
        raise ValueError("closes an app, not a part of its page", "tap Close")
    return {"text": "" if re.fullmatch(r"(?i)(?:this|it|current|front|app in front)?", name) else name}


def _wheel(rest, nth):
    """numbers: which wheel, if it was said."""
    return {"text": _text(rest), "numbers": (nth,) if nth else ()}


def _pinch(rest, nth):
    word, _, more = rest.partition(" ")
    if word.lower() not in ("in", "out"):
        raise ValueError("goes in or out")
    return {"text": word.lower(), "target": _target(more, nth) if more.strip() else None}


def _name(rest, _):
    m = re.fullmatch(r"(\d{1,3})\s+(.+)", rest)
    if not m:
        raise ValueError("needs a number from look and a name")
    if _text(m[2]).strip().lower() in STEPS:  # «back», and the next one takes a trash can for the way back
        raise ValueError(f"«{_text(m[2])}» is a step, choose another name", f"name {m[1]} Cart")
    return {"target": Target(n=int(m[1])), "text": _text(m[2])}


def _numbers(rest, counts):
    numbers = tuple(_number(t) for t in re.sub(r"[(),\[\]]|\b(from|to)\b", " ", rest).split())
    if len(numbers) not in counts:
        raise ValueError(f"needs {' or '.join(str(c) for c in counts)} numbers, not {len(numbers)}")
    return {"numbers": numbers}


def _seconds(rest, _):
    found = _numbers(rest, (1,))
    if not 0 <= found["numbers"][0] <= MAX_WAIT:
        raise ValueError(f"must be between 0 and {MAX_WAIT:g} s", f"wait {MAX_WAIT:g}")
    return found


def _region(rest, _):
    found = _numbers(rest, (0, 4))
    n = found["numbers"]
    if n and not (n[0] < n[2] and n[1] < n[3]):
        raise ValueError("a region is left top right bottom", "look 0 0 500 300")
    return found


def _read(rest, _):
    if m := re.fullmatch(r"(?i)(?:all|everything|(?:the )?(?:whole|entire|full|complete) (?:page|text))((?: and)?(?: go| scroll| come)? back)?", rest):
        return {"text": "all back" if m[1] else "all"}
    return _region(rest, _)


def _keys(rest, _):
    from mirrorhand.keymap import chord

    rest = re.sub(r"(?<=\w) ?\+ ?(?=\w)", "+", re.sub(r"(?i)\b(cmd|command|shift|ctrl|alt|option)-(?=\w)", r"\1+", rest))
    if not rest:
        raise ValueError("needs a key")
    if rest.lower() == KEYBOARD:
        return {"text": KEYBOARD}
    for combo in rest.split():
        try:
            chord(combo)
        except ValueError:
            raise ValueError(f"unknown key «{combo}»") from None
    return {"text": rest}


def _scroll(rest, nth):
    word, _, more = rest.partition(" ")
    if word == "to" and more.strip():
        return {"text": "to", "target": _target(more.strip(), nth, words_only=True)}
    m = re.fullmatch(r"(?i)(up|down)(?: by)?(?: (\S+?))?(?: ?(?:times|x|pages?|screens?))?", rest)
    if not m:
        raise ValueError("goes up, down, or to a text")
    n = _number(m[2]) if m[2] else 1.0
    if not 0 < n <= 20:
        raise ValueError("at most 20 screens", f"scroll {m[1].lower()} 3")
    return {"text": m[1].lower(), "numbers": (n,)}


def _skill(rest, _):
    name, *pairs = _tokens(rest.replace('="', '= "')) or [("", False)]
    inputs, wait = {}, None
    for text, quoted in pairs:
        if wait and quoted:
            inputs[wait], wait = text, None
            continue
        key, sep, value = text.partition("=")
        if not sep or wait:
            raise ValueError("write inputs as: name=value")
        wait = None if value else key
        inputs[key] = value
    if not name[0]:
        raise ValueError("needs the name of a skill")
    return {"text": name[0], "options": inputs}


# Each takes the rest of the step and which of several equal texts is meant, and returns the fields of Step.
KINDS = {
    "none": lambda rest, _: _numbers(rest, (0,)),
    "text": lambda rest, _: {"text": _text(rest)},
    "text?": lambda rest, _: {"text": _text(rest) if rest else ""},
    "typed": _typed,
    "target": lambda rest, nth: {"target": _target(rest, nth)},
    "line": lambda rest, _: _numbers(rest, (4,)),
    "keys": _keys, "switch": _switch, "scroll": _scroll, "drag": _drag, "direction": _direction, "pinch": _pinch, "side": _side,
    "app": _app, "wheel": _wheel, "seconds": _seconds, "region": _region, "read": _read, "skill": _skill, "name": _name, "texts": _texts,
}


def _pattern(phrase):
    """For the first words of a step: «long press», «long_press» and «Long-Press». Behind a name from STEPS a capital letter begins a text: «tap On»."""
    first, *more = phrase.split()
    case = "" if first in STEPS else "?i:"
    return re.compile(rf"(?i:{first})" + "".join(f"[ _-]?({case or '?:'}{word})" for word in more) + r"(?=$|[\s:({?])")


_WHOLE = {phrase: step for step, phrases in WHOLE.items() for phrase in phrases.split("; ")}
_NAMES = {phrase: step for step, phrases in BEGINS.items() for phrase in phrases.split("; ")} | {name: name for name in STEPS}
_BEGINS = [(_pattern(phrase), _NAMES[phrase]) for phrase in sorted(_NAMES, key=len, reverse=True)]
_UNCLEAR = [(_pattern(phrase), UNCLEAR[phrase]) for phrase in sorted(UNCLEAR, key=len, reverse=True)]


def _meant(source):
    """The step as it would be written here. None if it could mean several things, or nothing."""
    plain = re.sub(r"[\s_-]+", " ", source.rstrip(" .!").removesuffix("()"))
    first, _, more = plain.partition(" ")
    if first not in STEPS or more == more.lower():  # else a name begins behind it: «scroll to Top»
        whole = " ".join(w for w in plain.lower().split() if w not in ("the", "a"))
        if whole in _WHOLE or whole in UNCLEAR:
            return _WHOLE.get(whole)
    if m := SWITCH.fullmatch(source):
        state = (m[1] or m[6] or ("on" if m[2] else "off")).lower()
        return f"set {_unwrapped(m[4] or m[5], 'set')} {state}"
    m, name = next(((m, name) for pattern, name in _BEGINS if (m := pattern.match(source))), (None, ""))
    if not m:
        word = re.match(r"\w*", source)[0]
        return _meant(word.replace("_", " ") + source[len(word):]) if "_" in word.strip("_") else None
    rest = source[m.end():]
    maybe = "?" if rest[:1] == "?" and name in MAYBE else ""
    rest = re.sub(r"^:(?=\s|\w|[\"“„«'#])", "", rest.removeprefix(maybe))
    if rest[:1] == "(" or rest.lstrip()[:1] == "{" and name not in ("type", "paste"):
        rest = _unwrapped(rest.strip(), name)
    name, rest = _settled(name, m[0].lower(), rest.strip())
    return name and f"{name}{maybe} {rest}".strip()


def _settled(name, said, rest):
    """(step, its rest) where it depends on the rest which step is meant. said: the words that stood there."""
    if name == "tap" and said in ("press", "hit") and KEYS.fullmatch(rest):
        return "key", rest
    if name in ("wait", "pause"):
        if m := re.fullmatch(r"(?:for )?(\d+(?:\.\d+)?) ?(ms|milliseconds?|s|secs?|seconds?)?", rest.lower()):
            return "wait", f"{float(m[1]) / (1000 if (m[2] or '').startswith('m') else 1):g}"
        return ("expect", _shown(rest)) if "for" in said or "until" in said else (name, rest)
    if name == "scroll to":
        return name, _shown(rest)
    if name == "visit":
        return ("open" if re.fullmatch(r"\S+\.\S+", rest) else None), rest
    if name == "open" and rest != "app store":
        return name, re.sub(r"^(the )?(app )?(?=\S)|(?<=\S) app$", "", rest)
    return name, rest


def _shown(rest):
    """«Wi-Fi is visible» -> «Wi-Fi»"""
    return re.sub(r"(?<=\S) (is |to be |to )?(visible|shown|there|appears?)$", "", rest)


def _unwrapped(rest, name):
    """The arguments of a call or an object as they are written behind a step: «(text="Wi-Fi")» -> «"Wi-Fi"»."""
    if rest[:1] == "{":
        try:
            return written({name: json.loads(rest)}).partition(" ")[2]
        except ValueError:
            return rest
    if rest[:1] != "(" or rest[-1:] != ")":
        return rest
    parts = [rest[1:-1]] if name in ("type", "paste") else re.findall(r'(?:"(?:[^"\\]|\\.)*"|[^,"])+', rest[1:-1])
    if name != "skill":
        parts = [re.sub(rf"^\s*(?!(?:{'|'.join(LIMITS)}|timeout)\b)[a-z_]\w*\s*[=:]\s*(?=\S)", "", part) for part in parts]
    return (" to " if name == "drag" and len(parts) == 2 else " ").join(part.strip() for part in parts)


def written(given):
    """Steps as text, from what an AI program may send instead: a list of steps, objects, or either of them as JSON in a text."""
    if isinstance(given, str):
        try:
            inside = json.loads(given) if given.strip()[:1] in ("[", "{", '"') else None
        except (ValueError, RecursionError):
            return given
        return written(inside) if isinstance(inside, (list, dict, str)) else given
    if isinstance(given, list):
        return "\n".join(written(one) for one in given)
    fields = {k: v for k, v in given.items() if k not in REMARKS and not (k == "step" and isinstance(v, int))} if isinstance(given, dict) else {}
    around = next((k for k in AROUND if k in fields and (k == "steps" or len(fields) == 1)), None)
    if around and isinstance(fields[around], (list, dict, str)):
        return written(fields[around])
    if around or not fields:
        raise PhoneError("BAD_STEP", "the steps are missing; write: tap Wi-Fi")
    said = next((k for k in ("action", "step", "command", "name", "type") if len(fields) > 1 and isinstance(fields.get(k), str)), None)
    if said:  # {"action": "tap", "text": "Wi-Fi"}
        name = fields.pop(said)
    else:  # {"tap": "Wi-Fi"}, {"tap": {"text": "Wi-Fi"}}
        name = next(iter(fields))
        value = fields.pop(name)
        fields = {**(value if isinstance(value, dict) else {"": value}), **fields}
    literal, allowed = _NAMES.get(name.lower()) in ("type", "paste"), STEPS.get(name.lower(), ("", (), ""))[1] or ()
    options = {"t" if k == "timeout" else k: v for k, v in fields.items() if k in allowed or k == "timeout" and "t" in allowed}
    values = [_value(v, literal) for k, v in fields.items() if v is not None and k not in allowed and k != "timeout"]
    return " ".join([name, (" to " if name.lower() == "drag" and len(values) == 2 else " ").join(values), *(f"{k}={v}" for k, v in options.items())]).strip()


def _value(v, literal):
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, (list, dict)):
        return " ".join(_value(one, literal) for one in (v.values() if isinstance(v, dict) else v))
    return quote(v) if isinstance(v, str) and (literal or re.search(r'[;"\n,]|->|→|\b(and|then)\b', v)) else str(v)


def _one(source, extra):
    """The Step. Raises ValueError with what is wrong, and sometimes with a right step."""
    word, _, rest = source.partition(" ")
    maybe = word.endswith("?") and word[:-1] in MAYBE
    word = word[:-1] if maybe else word
    name = ALIASES.get(word, word)
    if name not in STEPS and name not in extra:
        raise ValueError(f"unknown step «{word}»")
    kind, allowed, _ = STEPS.get(name, ("text?", (), ""))
    rest, options = _options(rest.strip(), allowed)
    nth = options.pop("nth", 0)
    if maybe:
        options["maybe"] = True
    more = {"target": _target(rest, nth, words_only=True)} if word == "tapt" else KINDS[kind](rest, nth)
    return Step(name, source, **{"options": options, **more})


def _advice(source, meant):
    """The one step that is shown to copy."""
    for pattern, step in _UNCLEAR:
        if not meant and (m := pattern.match(source)):
            return step.format(source[m.end():].strip(" :") or ("Settings" if step.startswith("open") else "Wi-Fi"))
    word = re.match(r"\w*", meant or source)[0]
    name = word if meant else next(iter(difflib.get_close_matches(word.lower(), STEPS, 1, 0.7)), "tap")
    if not meant and name != "tap" or word.lower().startswith("ta"):
        better = f"{name}{source[len(word):]}"  # only the name is wrong
        try:
            _one(better, ())
            return better
        except ValueError:
            pass
    return f"tap {source}" if not meant and name == "tap" and word[:1].isupper() else EXAMPLES.get(name, name)  # probably a text on the screen


def _apart(piece):
    while m := _JOINED.fullmatch(piece):
        yield m[1]
        piece = m[2]
    yield piece


def parse(spec, extra=()):
    """'tap Wi-Fi; wait 1' -> [Step, Step]. extra: names of more allowed steps, for callers that handle them themselves."""
    pieces = [one for piece in split(spec) for one in _apart(piece)]
    if len(pieces) > MAX_STEPS:
        raise PhoneError("BAD_STEP", f"{len(pieces)} steps, at most {MAX_STEPS}")
    out = []
    for i, source in enumerate(pieces, 1):
        meant = source if source.partition(" ")[0] in extra else _meant(source)
        try:
            out.append(replace(_one(meant or source, extra), source=source))
        except ValueError as e:
            better = e.args[1] if len(e.args) > 1 else _advice(source, meant)
            raise PhoneError("BAD_STEP", f"step {i} «{' '.join(source.split())[:60]}»: {e.args[0]}; write: {better}") from None
    if any(step.name == "pause" for step in out[:-1]):  # who wants to wait a moment would lock themselves out
        raise PhoneError("BAD_STEP", "«pause» leaves the iPhone to the person until they press Resume, so no step can follow it; to wait a moment: wait 1")
    return out


KEYBOARD = "keyboard"  # no key of a keyboard, but a button that shows or hides the one on the screen
# Keys that may leave no trace on the screen although they have done their part: they copy, save, move a cursor, or close what is not there
_SILENT = re.compile(r"(?i)(?:\w+\+)*(?:esc|escape|tab|left|right|up|down|home|end|pageup|pagedown|capslock)|(?:cmd|command)\+[cs]|" + KEYBOARD)
# What people close on a page: with a tap on a cross or «Close»
_PART = re.compile(r"(?i)(?:this |it |my )?(?:\S+ ){0,2}(?:dialog(?:ue)?|pop-?up|window|tabs?|sheet|menu|keyboard|banner|ad|overlay|message|alert|modal|page)")
_TOUCHES = "tap", "hold", "double", "drag"
_MOVES = "flick", "swipe", "back"  # whatever is there


def blind(step):
    """Whether it presses what happens to be there: a point, the active thing or the whole page. A text or a number would have to be found first."""
    points = any(target and target.at for target in (step.target, step.to))
    return (step.name in _MOVES or step.name in _TOUCHES and points or step.name == "pinch" and (points or not step.target)
            or step.name == "key" and shows(step) or step.name == "close" and not step.text)


def shows(step):
    """Whether something on the screen has to change if it has worked."""
    if step.name == "key":
        return not all(_SILENT.fullmatch(combo) for combo in step.text.split())
    return step.name in (*_TOUCHES, *_MOVES, "pinch", "apps", "scroll", "paste")


def about(step):
    """What a step is about, for the person who watches. Never what is typed: it may be a password."""
    if step.name in ("type", "paste"):
        return str(len(step.text))
    if step.target:
        return step.target.text[:40] or str(step.target.n or "")
    if step.name == "read":
        return step.text[:3]  # «all», whether it goes back or not
    return step.text[:40] if step.name in ("open", "close", "pick", "key", "expect", "gone", "skill") else ""


def describe():
    """All steps, one per line, for agents that ask for help."""
    return "\n".join(f"{name}: {text}" for name, (_, _, text) in STEPS.items())
