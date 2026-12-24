# SPDX-License-Identifier: FSL-1.1-MIT
"""Skills: flows for the iPhone that a person, an AI agent and MirrorHand itself can read.

A skill is a folder with a SKILL.md, as Claude and Codex know it. One block in it, marked «act», holds the steps:

    tap "Wi-Fi"  # was at 90,420; then "My Networks"

The remark behind a step says what was there when it was recorded. run() waits for it, checks it, and finds a target that
has moved. It never guesses: if two targets fit equally well, it stops and says where it stands.
"""

from __future__ import annotations

import contextlib
import difflib
import functools
import json
import os
import re
import secrets
import shutil
import time
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image

from mirrorhand import store
from mirrorhand.model import WIDTH, Element, PhoneError, Screen
from mirrorhand.steps import MAX_STEPS, Step, Target, parse, quote

FILE = "SKILL.md"
MAX_BYTES, MAX_LINE = 100_000, 2_000  # a skill can come from anyone; nobody writes more than this
MAX_DEPTH = 10  # skills inside each other
START = "start_at"  # an input every skill has: the number of the step to begin with

PATIENCE = 8.0  # s that a target or the next page may take, if the file does not say more
CALM = 1.5  # s without any change until something counts as missing; before that the page may still be loading
BANNER = 5.5  # s, the same at the top of the screen, where a message covers everything for 5 s
REACT = 1.0  # s in which the iPhone shows that a step did something
PAUSE = 0.1  # s between two looks
LANDS = 0.3  # s that a list has to stand still before something on it is touched: at its end it springs back by about a row
SCREENS = 20  # how many times a list is moved on in search of a target, from where it stands and then from its top
TO_THE_TOP = "tap 355 10"  # a touch on the bar with the time, as mirrorhand.phone does it; its middle belongs to the camera
DEEP = 5  # pages that an app may be deeper inside than at the recording: it opens where it was left
PULL_DOWN = "swipe 250 110 250 700 ms=250"  # by its title, a sheet goes away with this
STATUS = 50  # height of the status bar: clock, network and battery are never part of a page
MARGIN = 120  # columns in which every step of a file begins; what stands further to the right is easily overlooked
TOP = 130  # down to here there is a title with its buttons, and as much at the bottom may be a bar too
NEAR = 12  # so far from its old place a target still counts as being there
ALIKE = 0.85  # correlation of two pictures of the same icon: 0.97 and more; of two icons in the same frame: up to 0.76
NEVER = "REFUSED", "FORBIDDEN"  # the person does not want this step, now or at all
REFUSED = "REFUSED", "NOT_APPROVED", "FORBIDDEN", "ONLY_ONCE"  # a no to a step, which comes before the iPhone does anything for it
BUNDLED = Path(__file__).with_name("starter")  # the skills that come with MirrorHand; nothing is ever written there
LOOKING = {"expect", "gone", "wait", "look", "read", "find", "help"}  # steps that do nothing on the iPhone
SKIPPED = "not there, skipped"  # what became of a step with a «?», in the words of mirrorhand.phone

# ---------- What a skill is ----------


@dataclass(frozen=True)
class Remark:
    """What stands behind the # of a step. All of it is optional; whatever else stands there is for people."""

    also: tuple[str, ...] = ()  # other names of the target, in another language or version of the app
    at: tuple[float, float] | None = None  # centre of the target when it was recorded
    field: bool = False  # it was a text field: what stands in it changes
    empty: bool = False  # and nothing stood in it but its hint
    beside: str = ""  # which of several equal targets; for a point: the text it moves with
    anchor: tuple[float, float] | None = None  # where that text was
    like: str = ""  # file with the picture of the target
    then: tuple[str, ...] = ()  # one of these texts is on the screen after the step
    within: float = 0  # s that this may take
    sends: bool = False  # what was typed before it went out with this step: a second run of the recording must not do that again


@dataclass(frozen=True)
class Line:
    step: Step
    remark: Remark = Remark()
    row: int = 0  # line in the file, from 0
    skill: Skill | None = None  # where it comes from, once the skill runs


@dataclass(frozen=True)
class Skill:
    name: str  # also the name of its folder
    description: str = ""
    inputs: dict[str, str] = field(default_factory=dict)  # name -> what it is for
    steps: tuple[Line, ...] = ()
    text: str = ""  # the whole file
    folder: Path | None = None  # where it was loaded from
    origin: str | None = None  # the file as it was loaded, to notice changes by someone else
    pictures: dict[str, Image.Image] = field(default_factory=dict)  # new ones, written by save()
    problem: str = ""  # why it cannot run; only in the list of all skills
    draft: bool = False  # recorded, but it has not yet shown that it works: see Report.proven
    does: str = ""  # «reads» or «writes», and when it was checked on which iPhone. Only of those that come with MirrorHand:
    checked: str = ""  # a file from a stranger can say anything about itself, and nobody has checked one that was changed

    @property
    def bundled(self):
        return self.folder is not None and self.folder.parent == BUNDLED


@dataclass(frozen=True)
class Fix:
    """A line that would fit the iPhone better than the one in the file."""

    skill: str
    row: int
    old: str
    new: str
    why: str


@dataclass(frozen=True)
class Done:
    """One step that has run."""

    step: str  # as it stands in the file, so the value of an input never shows up here
    note: str = ""  # what was different from the recording
    answer: str = ""  # what read, look or find returned
    elements: tuple[Element, ...] = ()  # on the screen when the next step began, without the status bar
    picture: Image.Image | None = None  # the same, WIDTH / 2 wide


@dataclass(frozen=True)
class Report:
    skill: str
    of: int  # how many steps there are, those of other skills included
    first: int = 1  # the step it began with
    done: tuple[Done, ...] = ()
    code: str = ""  # why it stopped, empty if it did not
    detail: str = ""
    stopped: str = ""  # the step where it stopped, empty if it came to its end
    sent: bool = False  # it may already have been done then, at least in part
    fixes: tuple[Fix, ...] = ()  # for mend()
    screen: Screen | None = None  # the last one seen
    proven: Skill | None = None  # a recorded skill, ready for save(): this was its second run, and nothing went wrong up to a step that is only done once

    @property
    def ok(self):
        return not self.code

    @property
    def answer(self):
        return "\n".join(d.answer for d in self.done if d.answer)

    def __str__(self):
        n = self.first + len(self.done)
        out = [f"{self.skill}: all {self.of} steps done" if self.ok else f"{self.skill}: {self.code} {self.detail}"]
        if self.stopped:
            here, following = f"{START}={n}", f"{START}={n + 1}" if n < self.of else ""
            go = f"To go on, run it with the same inputs and {here}" + (f", or {following} if you do this step yourself." if following else ".")
            if self.sent:  # who repeats it blindly sends or pays twice
                go = "This step may already have been done, so look first. " + (
                    f"If so, go on with the same inputs and {following}. " if following else "") + f"With {here} it is done once more."
            if self.code in NEVER:
                go = "The person does not want this step, so stop here."
            out = [f"{self.skill} stopped at step {n} of {self.of}, {self.stopped}: {self.code} {self.detail}".rstrip(), go]
        out += [f"step {i}, {d.step}: {d.note}" for i, d in enumerate(self.done, self.first) if d.note]
        return "\n".join([*out, self.answer]).strip()


# ---------- Read ----------

_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # what Claude and Codex allow; leaves no room for «..», «C:» or a dot at the end
_DEVICE = re.compile(r"con|prn|aux|nul|(com|lpt)[0-9]")  # Windows has a device under these names in every folder
_CONTROL = re.compile(  # keys, and what hides text from a reader: other directions, blank letters, a return without a new line
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u115f\u1160\u2028\u2029\u202a-\u202e\u2066-\u2069\u2800\u3164\ud800-\udfff\uffa0\U000e0000-\U000e007f]|\r(?!\n)")
_HTML = re.compile(r" {0,3}<(?![a-z][a-z0-9+.-]*:|!--[^<]*-->\s*$)[!?/a-z]", re.I)  # not <https://...>, and not a comment that ends in its line
_INPUT = r"[^\W\d][\w-]*"
_SLOT = re.compile(rf"\{{\{{({_INPUT})\}}\}}|\{{({_INPUT})\}}")  # {title} is an input, {{title}} the text {title}
_ABOUT = re.compile(rf"\s*[-*]\s+`?\{{({_INPUT})\}}`?[\s:]*(.*)")  # - `{title}`: first line of the note
_PIECE = re.compile(r'"(?:[^"\\]|\\.)*"|\S+')
_TEXT, _POINT = r'"((?:[^"\\]|\\.)*)"', r"(\d+(?:\.\d+)?),\s?(\d+(?:\.\d+)?)"
_ALSO = re.compile(rf"or {_TEXT}(?: or {_TEXT})*")
_AT = re.compile(rf"\b(was|(?:empty )?field) at {_POINT}")
_BESIDE = re.compile(rf"\bbeside {_TEXT}(?: at {_POINT})?")
_LIKE = re.compile(r"\blooks like (icon-[a-z0-9-]{1,60}\.png)")  # no way out of the folder, and no «con.png», which is a device
_THEN = re.compile(rf"\bthen {_TEXT}(?: or {_TEXT})*")
_WITHIN = re.compile(r"\bwithin (\d{1,3}) s\b")
SENDS = "sends what was typed"


def _bad(detail):
    return PhoneError("BAD_SKILL", detail)


def _allowed(name):
    if len(name) <= 64 and _NAME.fullmatch(name) and not _DEVICE.fullmatch(name):
        return name
    raise _bad(f"«{name[:80]}» cannot be the name of a skill. Use a to z, 0 to 9 and single hyphens, at most 64, for example wifi-off")


def slug(title):
    """«Wecker für Montag» -> «wecker-fuer-montag», which is allowed as a name everywhere."""
    plain = unicodedata.normalize("NFC", title).casefold().translate({ord("ä"): "ae", ord("ö"): "oe", ord("ü"): "ue"})
    plain = unicodedata.normalize("NFKD", plain).encode("ascii", "ignore").decode().lower()
    return _allowed(re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:64].strip("-"))


def _scalar(text):
    """A value from the head of the file, in one of the forms that YAML has for texts."""
    text = re.sub(r"^[>|][+-]?\s+", "", text.strip())
    if text[:1] == '"':
        try:
            return str(json.loads(text))
        except ValueError:
            return text.strip('"')
    return text.strip("'").replace("''", "'") if text[:1] == "'" else text.split(" #")[0].rstrip()


def _head(lines):
    """name, description and so on between the two --- at the top, and the row where the text begins."""
    if not lines or lines[0].rstrip() != "---":
        return {}, 0
    found, key = {}, ""
    for i, line in enumerate(lines[1:], 1):
        if line.rstrip() == "---":
            return {k: _scalar(v) for k, v in found.items()}, i + 1
        if m := re.match(r"([A-Za-z][\w-]*):(?:\s+(.*))?$", line):
            key = m[1]
            found[key] = m[2] or ""
        elif key:
            found[key] += " " + line.strip()  # a longer text goes on in the next line
    raise _bad("the head of the file does not end, the second --- is missing")


def _parts(lines, start):
    """The rows of each act block, and those outside of any code."""
    blocks, prose, fence, mine = [], [], "", False
    for row in range(start, len(lines)):
        m = re.match(r" {0,3}(`{3,}|~{3,})\s*(.*)", lines[row])
        if fence:
            if m and m[1].startswith(fence) and not m[2]:
                fence = ""
            elif mine:
                blocks[-1].append(row)
        elif m:
            fence, mine = m[1], m[2].split()[:1] == ["act"]
            if mine:
                blocks.append([])
        else:
            prose.append(row)
    return blocks, prose


def _seen(piece):
    """A part of a line as a reader sees it: a wide ＃ is a #, and what has no width is not there."""
    return "".join(c for c in unicodedata.normalize("NFKC", piece) if unicodedata.category(c) not in ("Cf", "Mn", "Me"))


def _cut(line):
    """Step and remark. A # inside quotes or in front of a word, as in «tap #1», belongs to the step."""
    if line.lstrip().startswith("#"):
        return "", line.lstrip()[1:].strip()
    for m in _PIECE.finditer(line):
        if _seen(m[0]) == "#":
            return line[: m.start()].strip(), line[m.end():].strip()
    return line.strip(), ""


def _unquote(text):
    return re.sub(r"\\(.)", r"\1", text)


def _remark(said):
    bare = re.sub(_TEXT, "", said)  # what stands in quotes is a text from the screen, not a word of the remark
    at, like, beside, then, within = _AT.search(bare), _LIKE.search(bare), _BESIDE.search(said), _THEN.search(said), _WITHIN.search(bare)
    also = _ALSO.match(said)
    return Remark(
        also=tuple(_unquote(t) for t in re.findall(_TEXT, also[0])) if also else (),
        at=(float(at[2]), float(at[3])) if at else None, field=bool(at) and at[1] != "was", empty=bool(at) and at[1] == "empty field",
        beside=_unquote(beside[1]) if beside else "", anchor=(float(beside[2]), float(beside[3])) if beside and beside[2] else None,
        like=like[1] if like else "", then=tuple(_unquote(t) for t in re.findall(_TEXT, then[0])) if then else (),
        within=float(within[1]) if within else 0, sends=SENDS in bare)


def _lines(text, row):
    """The steps in one line of an act block. The remark belongs to the last of them."""
    if len(text) > MAX_LINE:
        raise _bad(f"line {row + 1} has more than {MAX_LINE} characters")
    code, said = _cut(text)
    try:
        steps = parse(code)
    except PhoneError as e:
        raise _bad(f"line {row + 1}: {re.sub('^step 1:? ', '', e.detail)}") from None
    if steps and len(text[: text.index(code) + code.rfind(steps[-1].source)].expandtabs()) > MARGIN:
        raise _bad(f"line {row + 1} has a step behind column {MARGIN}, where a reader can overlook it. Give it a line of its own")
    for s in steps:
        if any(t and t.n for t in (s.target, s.to)):
            raise _bad(f"line {row + 1} «{s}»: numbers from look are only valid right after it. Write the text or a point")
        if s.name == "skill":
            _allowed(s.text)
    return [Line(s, _remark(said) if s is steps[-1] else Remark(), row) for s in steps]


def _retell(line, typed, sought):
    """The line with its texts changed: typed for those that go to the iPhone, sought for those that are looked for on its screen."""

    def aim(t):
        return replace(t, text=sought(t.text)) if t and t.text else t

    s, r = line.step, line.remark
    text = {"open": typed, "type": typed, "paste": typed, "expect": sought, "gone": sought, "find": sought}.get(s.name, str)(s.text)
    s = replace(s, target=aim(s.target), to=aim(s.to), text=text, texts=tuple(sought(t) for t in s.texts),
                options={k: typed(v) for k, v in s.options.items()} if s.name == "skill" else s.options)
    return replace(line, step=s, remark=replace(r, also=tuple(map(sought, r.also)), beside=r.beside and sought(r.beside), then=tuple(map(sought, r.then))))


def read(text, name=""):
    """The content of a SKILL.md as a Skill. The name is that of the folder and counts more than the one in the file."""
    if m := _CONTROL.search(text):
        raise _bad(f"contains the invisible character U+{ord(m[0]):04X}, which could hide what a step does")
    lines = text.splitlines()
    head, start = _head(lines)
    name = _allowed(name or head.get("name", ""))
    blocks, prose = _parts(lines, start)
    if len(blocks) != 1:
        raise _bad(f"needs one block that starts with ```act, not {len(blocks)}")
    if any(_HTML.match(lines[row]) for row in (*range(start), *prose) if row < min(blocks[0], default=0)):
        raise _bad("has HTML above its steps, and a page can hide what comes after it. Write it without")
    steps = [line for row in blocks[0] for line in _lines(lines[row], row)]
    if not 0 < len(steps) <= MAX_STEPS:
        raise _bad(f"has {len(steps)} steps, 1 to {MAX_STEPS} are possible")
    used = []

    def note(text):
        used.extend(m[2] for m in _SLOT.finditer(text) if m[2])
        return text

    for line in steps:
        _retell(line, note, note)
    if START in used:
        raise _bad(f"{{{START}}} already has a meaning, choose another name for the input")
    about = {m[1]: m[2].strip() for row in prose if (m := _ABOUT.fullmatch(lines[row]))}
    return Skill(name, head.get("description", ""), {i: about.get(i, "") for i in used}, tuple(steps), text)


# ---------- Files ----------


def _folders(project):
    """Where skills are. Those of the project come first, because they belong to the work at hand. Those that come along are last, so they never
    take the place of another one."""
    return list(dict.fromkeys(((Path(project) if project else Path.cwd()) / ".mirrorhand" / "skills", store.home() / "skills", BUNDLED)))


def _place(folder, name):
    """The file of a skill."""
    file = folder / _allowed(name) / FILE
    if any(p.is_symlink() or p.is_junction() for p in (file, file.parent)):
        raise _bad(f"«{name}» is a link, and a link in a skill from someone else can lead anywhere. Copy the files instead")
    return file


def _content(folder, name):
    """The text of a skill in this folder, None without one."""
    file = _place(folder, name)
    if not file.is_file():
        return None

    def fetch():
        with file.open("rb") as f:
            return f.read(MAX_BYTES + 1)

    try:
        raw = store._patiently(fetch)
    except FileNotFoundError:  # just deleted
        return None
    except OSError as e:
        raise _bad(f"«{name}» cannot be read: {e.strerror}") from None
    if len(raw) > MAX_BYTES:
        raise _bad(f"«{name}» is larger than {MAX_BYTES // 1000} kB")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _bad(f"«{name}» is not stored as UTF-8") from None


def _from(folder, name):
    text = _content(folder, name)
    if text is None:
        return None
    skill = replace(read(text, name), folder=folder / name, origin=text)
    if skill.bundled:
        does, checked = (re.search(rf'^  {key}: "?(.+?)"?\s*$', text, re.M)[1] for key in ("does", "checked-on-iphone"))
        skill = replace(skill, does=does, checked="" if checked == "no" else checked)
    return skill


def load(name, project=None, first=None):
    """A skill by its name, from the project (default: the current folder) or from the own ones."""
    for folder in [first, *_folders(project)] if first else _folders(project):
        if skill := _from(folder, name):
            return skill
    names = ", ".join(s.name for s in sorted(every(project), key=lambda s: s.bundled)[:30])
    raise PhoneError("NO_SKILL", f"«{name}». There are: {names or 'none yet'}")


def every(project=None):
    """All skills by name. One that cannot run says why in problem, instead of hiding or breaking the list."""
    found = {}
    for folder in _folders(project):
        for file in folder.glob(f"*/{FILE}"):
            name = file.parent.name
            if name in found:
                continue
            try:
                skill = _from(folder, name)
            except PhoneError as e:
                skill = Skill(name, folder=file.parent, problem=e.detail)
            if skill:  # another program may have deleted it just now
                found[name] = skill
    return [found[name] for name in sorted(found)]


def _write(file, data):
    """In one go: a crash leaves the old file, never half of a new one."""
    fresh = file.with_name(f"{file.name}.{secrets.token_hex(4)}.new")
    try:
        fresh.write_bytes(data)
        store._patiently(lambda: os.replace(fresh, file))
    finally:
        fresh.unlink(missing_ok=True)


def save(skill, replace_other=False):
    """Write a skill to its folder, a new one and a changed one of MirrorHand to the own skills. Returns it as loaded.

    A file that this skill does not come from, or that someone has changed since, is only replaced after a clear yes.
    A recorded skill comes from the report of its second run, see Report.proven.
    """
    if skill.draft:
        raise PhoneError("SKILL_NOT_SAVED", f"«{skill.name}» was only recorded so far. It is saved once a second run has gone well")
    folder = skill.folder.parent if skill.folder and not skill.bundled else store.home() / "skills"
    file = _place(folder, skill.name)
    if not replace_other and _content(folder, skill.name) not in (None, skill.origin):
        raise PhoneError("SKILL_EXISTS", f"there is already another «{skill.name}». Choose a new name, or replace it on purpose")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        for name, picture in skill.pictures.items():
            picture.save(file.with_name(name), "PNG")
        _write(file, skill.text.encode("utf-8"))  # last, so that it never names a picture that is not there
    except OSError as e:
        raise PhoneError("SKILL_NOT_SAVED", f"«{skill.name}»: {e.strerror}") from None
    return load(skill.name, first=folder)


def delete(name, project=None):
    """Put a skill aside, with everything in its folder. Returns where it is now."""
    for skill in every(project):
        if skill.name == name and skill.bundled:
            raise PhoneError("NO_SKILL", f"«{name}» is not one of your own. It comes with MirrorHand and stays")
        if skill.name == name:
            aside = store.home() / "deleted" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
            try:
                aside.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(skill.folder, aside)
            except OSError as e:
                raise PhoneError("SKILL_NOT_SAVED", f"«{name}» stays where it is: {e.strerror}") from None
            return aside
    raise PhoneError("NO_SKILL", f"«{name}»")


def edit(skill, text):
    """The same skill with another text. Nothing is saved: that takes save()."""
    return replace(read(text, skill.name), folder=skill.folder, origin=skill.origin, pictures=skill.pictures, draft=skill.draft)


def mend(skill, report):
    """The skill with its targets where a run has found them. A person should see report.fixes before it is saved."""
    lines = skill.text.splitlines(keepends=True)
    for fix in report.fixes:
        if fix.skill == skill.name and fix.row < len(lines) and lines[fix.row].rstrip("\r\n") == fix.old:
            lines[fix.row] = lines[fix.row].replace(fix.old, fix.new)
    return edit(skill, "".join(lines))


# ---------- Inputs ----------


def _values(skill, given):
    """The inputs as texts. Whatever is wrong with them is said before the first step runs."""
    missing = [n + (f" ({about})" if about else "") for n, about in skill.inputs.items() if n not in given]
    unknown = [n for n in given if n not in skill.inputs]
    if missing or unknown:
        raise PhoneError("BAD_INPUT", "; ".join(
            [f"«{skill.name}» needs {', '.join(missing)}"] * bool(missing)
            + [f"«{skill.name}» has no input {', '.join(unknown)}, it takes: {', '.join(skill.inputs) or 'none'}"] * bool(unknown)))
    for name, value in given.items():
        if not isinstance(value, str | int | float):
            raise PhoneError("BAD_INPUT", f"{name} must be a text or a number")
        if re.search(r"[\t\r\n]", str(value)) or _CONTROL.search(str(value)):
            raise PhoneError("BAD_INPUT", f"{name} contains a line break or another control character. Typed, it would press a key")
    return {name: str(value) for name, value in given.items()}


def _fill(text, values):
    return _SLOT.sub(lambda m: f"{{{m[1]}}}" if m[1] else values[m[2]], text)


def ready(skill, inputs=None):
    """Raises the PhoneError with which run() would refuse the file or these inputs. No iPhone is needed for that."""
    _plan(skill, dict(inputs or {}))


def _blank(step):
    """Would it look for nothing, or open nothing? That happens when an input is empty. Only typing nothing is fine."""
    if any(t and not t.at and not t.text.strip() for t in (step.target, step.to)):
        return True
    return step.name in ("open", "expect", "gone", "find") and not all(t.strip() for t in step.texts or (step.text,))


def _plan(skill, given, above=()):
    """All steps in order, those of other skills included, with the inputs filled in.

    The steps are taken apart before the values come in. So a value is always just a text, whatever it contains.
    """
    if skill.problem:
        raise _bad(skill.problem)
    if skill.name in above or len(above) >= MAX_DEPTH:
        raise _bad(f"goes in circles or too deep: {' > '.join((*above, skill.name))}")
    values, out = _values(skill, given), []
    plain = {name: value.replace("*", "") for name, value in values.items()}  # * stands for any text only where the file says so
    for line in skill.steps:
        full = _retell(line, lambda t: _fill(t, values), lambda t: _fill(t, plain))
        if _blank(full.step):
            raise PhoneError("BAD_INPUT", f"an empty input leaves nothing to look for in «{line.step}»")
        if line.step.name == "skill":  # first from where this skill is: a project must not slip its own into those of the person
            out += _plan(load(full.step.text, first=skill.folder and skill.folder.parent), full.step.options, (*above, skill.name))
        else:
            out.append(replace(full, skill=skill))
            if full.remark.like and full.step.target and full.step.target.at:
                _picture(out[-1])  # without it this step would stop the run halfway
        if len(out) > MAX_STEPS:
            raise _bad(f"«{skill.name}» has more than {MAX_STEPS} steps, together with the skills it uses")
    return out


# ---------- Same text, same picture ----------

_ALIKE = str.maketrans("l10", "iio")  # what text recognition mixes up. No two digits become one, so two numbers never do
_IN_WORDS = str.maketrans("58", "sb")  # not in a single character: «Gate B» is not «Gate 8»
_CLOSE = {frozenset(pair) for pair in ("ce", "co", "eo", "uv", "nh", "hb", "tf", "ij", "gq", "vy", "li", "1i", "1l", "0o")}  # mixed up less often
_COUNT = re.compile(r"^\s*[\d*][\d.,'’]*\s+(?=[^\d\s]+\s\D+$)")  # «3 new messages», but not «3 GB» or «5 May 2027»: there the number is the name
_IN_BRACKETS = re.compile(r"(?<!\s)\s*\([\d*]+\)\s*$")  # «Cart (3)»
_NUMBER = re.compile(r"(?<![^\W_])\d[\d.,:'’]*(?![^\W_])")  # not the misread letter in «E1se»
_CLOCK = re.compile(r"\b\d{1,2}[:.]\d{2}\b(\s?[ap]m\b)?", re.I)
_NOW = re.compile(r"(^|: )(now|jetzt|maintenant|à l.instant|adesso|ora|ahora)$", re.I)  # stands beside the sender of a message that has just come in
_UNSPACED = re.compile("[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff]")  # Thai, Japanese and Chinese have no spaces between words


@functools.lru_cache(4096)
def _core(text):
    """The text without all that does not count: case, accents, spaces, ornaments. Look-alikes become one, so «Wl-Fi >» is «Wi-Fi»."""
    text = re.sub(r"\bL\b", "\u029f", text)  # a small l looks like an I, but «Size L» is not «Size I»
    plain = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text.casefold()))
    plain = re.sub(r"(?<!\S)[-–−](?=\d)", "=", re.sub(r"(?<=\d)[.,:](?=\d)", "_", plain))  # a minus and a decimal point do count
    plain = re.sub(r"[|!](?=\w)", "i", plain)
    words = ("".join(c for c in w if c in "_=+%#$€£" or unicodedata.category(c)[0] in "LNM") for w in plain.split())
    return "".join(w if len(w) < 2 else w.translate(_IN_WORDS) for w in words).translate(_ALIKE)


def _fits(parts, key):
    """Do these parts, which stood around the stars of «* new messages», follow each other in the key?"""
    first, *middle, last = parts
    start, end = len(first), len(key) - len(last)
    if not any(parts) or start > end or not (key.startswith(first) and key.endswith(last)):
        return False
    for part in middle:
        if (i := key.find(part, start, end)) < 0:
            return False
        start = i + len(part)
    return True


def says(want, have):
    """Is this the text of an element? It may go on with a value, as in «Wi-Fi: Home». A * in want stands for any text."""
    parts = [_core(p) for p in want.split("*")]
    keys = [_core(t) or t.strip() for t in (have, have.split(": ")[0])]
    return (parts[0] or want.strip()) in keys if len(parts) == 1 else any(_fits(parts, key) for key in keys)


def _misread(a, b, letters):
    """The same, apart from at most one mistaken letter in so many?"""
    if a == b or len(a) != len(b):
        return a == b
    wrong = [frozenset(pair) for pair in zip(a, b, strict=True) if pair[0] != pair[1]]
    return len(wrong) * letters <= len(a) and _CLOSE.issuperset(wrong)


def _related(a, b):
    """«new messages» and «new message», but not «messages» and «members»."""
    a, b = a.casefold().split(), b.casefold().split()
    return len(a) == len(b) > 0 and all(
        p == q or len(os.path.commonprefix((p, q))) >= max(3, len(p) - 3, len(q) - 3) for p, q in zip(a, b, strict=True))


def _resembles(want, have, near=False, exact=False):
    """Another text, but probably the same thing: with another count, cut off, or with a letter misread.

    near: it is also at the same place. exact: the count matters, because someone has asked for it."""
    for count in () if exact else (_COUNT, _IN_BRACKETS) if near else (_COUNT,):  # elsewhere, «Report (2)» is another file than «Report (1)»
        if count.search(want) and count.search(have):
            return _related(count.sub("", want), count.sub("", have))
    a, b = _core(want), _core(have)
    for whole, part, text in ((a, b, have), (b, a, want)):
        if text.rstrip().endswith(("…", "...")) and len(part) >= 6 and whole.startswith(part):
            return True
    single = [[_core(w) for w in t.split() if len(w) == 1] for t in (want, have)]  # «Gate C» was not misread, it is not «Gate O»
    return single[0] == single[1] and _misread(a, b, 4 if near else 8)


def there(want, screen, count=True):
    """Is this text on the screen, as whole words? It may run over several lines, and one letter in eight may be misread.

    With count=False other numbers do not matter: the page with «3 new messages» is also the one with «5 new messages».
    """
    texts = [e.text for e in screen.elements if e.text]
    if not count:
        want, *texts = (_NUMBER.sub("0", t) for t in (want, *texts))
    if "*" in want:
        return any(says(f"*{want}*", t) for t in texts)
    key, page, edges = _core(want), "", [0]
    if not key:
        return any(want.strip() in t for t in texts)
    for word in " ".join(texts).split():
        page += _core(word)
        edges.append(len(page))
    if _UNSPACED.search(want):
        return key in page
    ends = set(edges)
    return any(i + len(key) in ends and _misread(key, page[i: i + len(key)], 8) for i in edges)


def plain(text):
    """Without the characters that a file may not contain. No keyboard has them."""
    return _CONTROL.sub("", text.replace("\r\n", "\n"))


def one_line(text):
    return plain(" ".join(text.split()))


def clean(text):
    """A text from the screen without line breaks, without arrows and dots at its ends, and without a * that would mean any text."""
    label = re.sub(r"^[\s<>‹›«»•·|]+|[\s<>‹›«»•·|:]+$", "", one_line(text.replace("*", "")))
    return label if label.strip("….") else ""  # «…» stands for a text that could not be read


def written(text):
    """A text as it has to stand in the file, so that reading it gives back this text and never an input or another step."""
    return quote(_SLOT.sub(lambda m: f"{{{m[0]}}}", text))


def landmarks(before, after, avoid=()):
    """What tells this page from the one before: its title, otherwise up to two other texts.

    Titles and buttons stay. The names, values and messages below them change from day to day, and are nobody else's business.
    """
    sizes = sorted(e.h for e in after.elements if e.text and e.kind == "text") or [1]
    top = max((e.y + 50 for e in after.elements if e.y < TOP and e.box[2] > 400 and _NOW.search(e.text)), default=STATUS)  # a message covers the title

    def worth(e):
        size = 2 if e.kind == "button" and e.w < WIDTH / 2 else min(e.h / max(sizes[len(sizes) // 2], 1), 1.5)  # a wider one is a row of a list
        return (size + 1.5 * (e.y < TOP) + 0.5 * (abs(e.x - WIDTH / 2) < 60 and e.w < WIDTH / 2)  # a heading is large, at the top or in the middle
                - (e.box[0] > WIDTH / 2 and e.kind != "switch") - (len(e.text.split()) > 6) - e.y / after.height)

    found = {}
    for e in after.elements:
        text = clean(e.text.split(": ")[0])
        if (e.y > top and e.kind in ("text", "button", "switch") and 3 <= len(_core(text)) <= 40 and not re.search(r"[\d@]", text)
                and not (before and there(text, before)) and not any(says(text, t) for t in avoid)):
            found.setdefault(text, worth(e))
    best = sorted(found, key=found.get, reverse=True)
    return tuple(best[: 1 if best and found[best[0]] > 2 else 2])


def _grey(picture, width):
    height = max(round(picture.height * width / picture.width), 1)
    return np.asarray(picture.convert("L").resize((width, height), Image.Resampling.BOX), np.float64)


def change(a, b, width=125):
    """Which share of two screens differs, from 0 to 1. The status bar and the noise of the video do not count."""
    if a is b or a.frame == b.frame != 0:
        return 0.0
    if a.picture is None or b.picture is None:
        p, q = ([(e.text, e.state, round(e.x), round(e.y)) for e in s.elements if e.y > STATUS] for s in (a, b))
        return float(p != q)
    p, q = (_grey(s.picture, width)[STATUS * width // WIDTH:] for s in (a, b))
    return float((np.abs(p - q) > 24).mean()) if p.shape == q.shape else 1.0


def _still(a, b):
    return change(a, b) < 0.002  # a blinking cursor is less, a word that changes is more


def _sums(a, h, w):
    """Sum over every window of this size."""
    s = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]


def _spots(picture, icon, near=None):
    """Where the picture shows this icon, in units of WIDTH, near a place or anywhere. Several, if several look equally good.

    Only the shape counts, by correlation. So a dark design, a tint or a dimmed screen makes no difference.
    """
    big, small, dx, dy = _grey(picture, WIDTH), np.asarray(icon.convert("L"), np.float64), 0, 0
    h, w = small.shape
    if near:
        dx, dy = max(int(near[0] - w / 2 - NEAR), 0), max(int(near[1] - h / 2 - NEAR), 0)
        big = big[dy: dy + h + 2 * NEAR, dx: dx + w + 2 * NEAR]
    if big.shape[0] < h or big.shape[1] < w or small.std() < 4:
        return []
    big, small = big - big.mean(), small - small.mean()
    size = [n + -n % 64 for n in (big.shape[0] + h, big.shape[1] + w)]
    fit = np.fft.irfft2(np.fft.rfft2(big, size) * np.conj(np.fft.rfft2(small, size)), size)[: big.shape[0] - h + 1, : big.shape[1] - w + 1]
    spread = _sums(big * big, h, w) - _sums(big, h, w) ** 2 / (h * w)
    fit = np.where(spread > 16 * h * w, np.abs(fit) / np.sqrt(np.maximum(spread, 1) * (small * small).sum()), 0)
    best, found = max(float(fit.max()) - 0.08, ALIKE), []
    while fit.max() >= best and len(found) < 9:
        y, x = np.unravel_index(fit.argmax(), fit.shape)
        found.append((float(x + dx + w / 2), float(y + dy + h / 2)))
        fit[max(y - h // 2, 0): y + h // 2 + 1, max(x - w // 2, 0): x + w // 2 + 1] = 0
    return found


# ---------- Find the target ----------


def is_at(e, place):
    left, _, right, _ = e.box
    return abs(e.y - place[1]) <= NEAR and left - NEAR <= place[0] <= right + NEAR


def _switch(label, screen):
    """The switch in the row of this label."""
    row = [e for e in screen.elements if e.kind == "switch" and abs(e.y - label.y) < 24]
    return label if label.kind == "switch" else min(row, key=lambda e: abs(e.x - label.x), default=None)


def _turned(line, switch, screen):
    """Is the switch that was touched now as the step says? If its page has grown, it is no longer at the same place."""
    now = [e for e in screen.elements if e.kind == "switch" and is_at(e, (switch.x, switch.y))] or [_switch(e, screen) for e in _hits(line, screen)]
    return any(e and e.state == line.step.text for e in now)


def way_back(screen):
    """The button at the top left that leads to the page before."""
    return next((e for e in screen.elements if e.kind == "icon" and e.text == "back" and e.x < 100 and e.y < TOP), None)


def held(e, label):
    """What stands in a text field besides its name on the left. Its hint is there only as long as it is empty."""
    name, _, value = e.text.partition(": ")
    return value if says(label, name) else e.text


def entered(text, label, place, screen):
    """The text field at this place, if nothing stands in it but this text or as much of it as there is room for. label: its hint or its name."""
    for e in screen.elements:
        left, top, _, bottom = e.box
        inside = _core(held(e, label))
        if e.kind != "icon" and inside and inside in _core(text) and left - NEAR <= place[0] and top - NEAR <= place[1] <= bottom + NEAR:
            return e
    return None


def beside(found, text, screen):
    """The one of several that belongs to this text: in its row or right below it. Nothing if that is not clear."""
    marks = [e for e in screen.elements if e.text and says(text, e.text)]

    def far(e):  # a text below its target is unusual, there it belongs to the next one
        return min(0.1 * abs(e.x - m.x) + (0 if abs(e.y - m.y) <= NEAR else max(e.y - m.y, 2.5 * (m.y - e.y))) for m in marks)

    ranked = sorted((far(e), i) for i, e in enumerate(found)) if marks else []
    if not ranked or ranked[0][0] > 130 or (len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 20):
        return []
    return [found[ranked[0][1]]]


def one_thing(a, b):
    """The same element, or an icon and its label."""
    return (a.x, a.y) == (b.x, b.y) or ((a.kind == "icon") != (b.kind == "icon") and abs(a.x - b.x) <= 100 and abs(a.y - b.y) <= 45)


def _names(line):
    return line.step.target.text, *line.remark.also


def _named(line, screen):
    """Every element with the text of the target, or else with its next name, from top to bottom. Of an icon and its label only the icon: the
    label can be a title."""
    named = ([e for e in screen.elements if e.text and says(text, e.text)] for text in _names(line))
    found = next(filter(None, named), [])
    icons = [e for e in found if e.kind == "icon"]
    return [e for e in found if e.kind == "icon" or not any(one_thing(e, i) for i in icons)]


def _point(line, screen):
    """A target without a text: a point that moves with the text beside it, and must look like its picture."""
    (x, y), said = line.step.target.at, line.remark
    if said.beside:
        marks = [e for e in screen.elements if e.text and says(said.beside, e.text)]
        if len(marks) != 1:
            return []
        if said.anchor:
            x, y = x + marks[0].x - said.anchor[0], y + marks[0].y - said.anchor[1]
        if not (0 <= x <= WIDTH and 0 <= y <= screen.height):
            return []
    if said.like:
        icon = _picture(line)
        return [Element("icon", *spot, *icon.size) for spot in _spots(screen.picture, icon, (x, y))[:1]] if screen.picture else []
    return [Element("point", x, y)]


def _hits(line, screen):
    """What the step can mean on this screen. One: clear. Several: not clear."""
    step, said = line.step, line.remark
    if not step.target.text:
        return _point(line, screen)
    found = _named(line, screen)
    if step.name == "set":  # the title of a page often has the same text as the row with the switch
        found = [e for e in found if _switch(e, screen)]
    if said.beside:
        return beside(found, said.beside, screen)
    if not found and said.field:
        return [e for e in screen.elements if e.kind == "field" and is_at(e, said.at)]
    if len(found) < 2:
        return found
    if said.at:
        low = [e for e in found if said.at[1] > screen.height - TOP < e.y]  # the bar at the bottom is there on every iPhone, only not at the same height
        return [e for e in found if is_at(e, said.at)] or (low if len(low) == 1 else found)
    if step.target.nth:
        return found[step.target.nth - 1: step.target.nth]
    for better in (lambda e: e.kind in ("button", "field", "switch", "icon"), lambda e: e.text.isupper() == step.target.text.isupper()):
        if len(few := [e for e in found if better(e)]) == 1:  # «Sign in» on the button, not in the title; «Sign in», not «SIGN IN»
            return few
    return found


def finds(text, screen, pictures=()):
    """What a line of a skill would touch on this screen. None if that is nothing, or not clear."""
    line = replace(_lines(text, 0)[0], skill=Skill("", pictures=dict(pictures)))
    hits = _hits(line, screen)
    return hits[0] if len(hits) == 1 else None


_DAMAGED = OSError, ValueError, SyntaxError, Image.DecompressionBombError  # what Pillow raises for a file that is no picture, or a trap


def _open(file, limit):
    """A picture from a file that may come from a stranger: nothing but a PNG of a sensible size is read."""
    with Image.open(file, formats=["PNG"]) as picture:
        if max(picture.size) > limit:
            raise ValueError("too large")
        return picture.convert("RGB")


def _picture(line):
    """The recorded picture of the target."""
    name = line.remark.like
    if name in line.skill.pictures:
        return line.skill.pictures[name]
    file = line.skill.folder and line.skill.folder / name
    with contextlib.suppress(*_DAMAGED):
        if file and not file.is_symlink():
            return _open(file, 200)
    raise _bad(f"«{line.skill.name}»: {name} is missing or not a small PNG")


def _alike(line, screen):
    """Places anywhere on the screen that show the recorded picture."""
    if not (line.remark.like and screen.picture):
        return []
    icon = _picture(line)
    return [Element("icon", *spot, *icon.size) for spot in _spots(screen.picture, icon)]


# ---------- Run ----------


def _rewrite(text, source, label="", at=None, then=()):
    """A line of the file with a new target or a new sign of arrival. The same line if it is not clear how to write it."""
    code, said = _cut(text)
    step, new = parse(source)[0], source
    if code.count(source) != 1 or step.to or (label and _SLOT.search(step.target.text)):  # where the file names an input, that has to stay
        return text
    if at:
        said = _AT.sub(lambda m: f"{m[1]} at {at[0]:.0f},{at[1]:.0f}", said)
    if then:
        said = _THEN.sub(lambda _: "then " + " or ".join(map(written, then)), said)
    if label or (at and step.target.at):
        place = written(label) if label else f"{at[0]:.0f} {at[1]:.0f}"
        new = " ".join([source.split()[0], *[step.text] * (step.name in ("scroll", "pinch")), place, *[step.text] * (step.name == "set"),
                        *(f"{k}={v:g}" for k, v in step.options.items() if k != "maybe")])  # that one is the «?» behind the name
    return text[: len(text) - len(text.lstrip())] + code.replace(source, new) + (f"  # {said}" if said else "")


class _Run:
    """One run through a plan."""

    def __init__(self, phone, risky=None):
        self.phone, self.risky = phone, risky
        self.screen = None  # the last one seen
        self.following = None  # the line after this one
        self.sent = False  # may this step already have been done?
        self.deep = 0  # so many pages the app may still be too deep inside
        self.old = ""  # what stands in the text field that was just touched, though it was empty at the recording
        self.done, self.notes = [], []
        self.found = {}  # (skill, row) -> the line, reasons, {step: what is new about it}

    def watch(self, seconds, calm=CALM):
        """The screen, again and again, and whether it has been standing still for so long that nothing more is to be expected."""
        start = since = time.monotonic()
        last = None
        while True:
            self.screen = screen = self.phone.screen()
            now = time.monotonic()
            if last is None or not _still(last, screen):
                last, since = screen, now
            yield screen, now - since >= calm
            if time.monotonic() - start >= seconds:
                return
            time.sleep(PAUSE)

    def changed(self, before):
        """Wait until a step shows, because the old page could pass for the new one."""
        return any(not _still(before, screen) for screen, _ in self.watch(REACT))

    def move(self, step):
        """Do something that is not in the file. False if nothing has moved."""
        before = self.screen
        self.phone.do(parse(step)[0])
        return self.changed(before)

    def steady(self, e, screen):
        """Is the target still where it was recognised? Meanwhile something may have loaded above it, or an alert or a banner covers it."""
        now = self.phone.picture() if screen.picture else None
        if now is screen.picture:
            return True
        scale, w, h = now.width / WIDTH, max(e.w, 40) + 8, max(e.h, 24) + 8
        box = tuple(round(v * scale) for v in (e.x - w / 2, e.y - h / 2, e.x + w / 2, e.y + h / 2))
        a, b = (np.asarray(p.crop(box).convert("L"), np.int16) for p in (screen.picture, now))
        return now.size == screen.picture.size and bool((np.abs(a - b) > 40).mean() < 0.05)

    def photograph(self):
        """The page that the step before has left behind. Not until now, because the next step shows whether it has loaded."""
        if self.done and self.screen and not self.done[-1].elements:
            s = self.screen
            small = s.picture and s.picture.convert("RGB").resize(
                (WIDTH // 2, round(s.picture.height * WIDTH / 2 / s.picture.width)), Image.Resampling.BOX)
            self.done[-1] = replace(self.done[-1], elements=tuple(e for e in s.elements if e.y > STATUS), picture=small)

    def fix(self, line, why, **new):
        """Remember what the line should say. It is only offered: a file never changes by itself."""
        self.notes.append(why)
        _, reasons, steps = self.found.setdefault((line.skill.name, line.row), (line.skill.text.splitlines()[line.row], [], {}))
        reasons.append(why)
        steps.setdefault(line.step.source, {}).update(new)

    def fixes(self):
        for (skill, row), (old, reasons, steps) in self.found.items():
            text = old
            for source, new in steps.items():
                text = _rewrite(text, source, **new)
            if text != old:
                yield Fix(skill, row, old, text, ", ".join(reasons))

    def missing(self, line, hits=()):
        step, said = line.step, line.remark
        name = " or ".join(f"«{n}»" for n in (step.target.text or said.like or said.beside, *said.also))
        hits = hits or (_named(line, self.screen) if step.target.text else ())
        places = " and ".join(f"{e.x:.0f},{e.y:.0f}" for e in hits)
        if step.target.nth > len(hits):
            return PhoneError("NOT_FOUND", f"{name} number {step.target.nth}, there are {len(hits)}" if hits else name)
        if said.beside and step.target.text and hits:
            return PhoneError("AMBIGUOUS", f"{name} is at {places}, but it is not clear which one belongs to «{said.beside}»")
        if step.name == "set" and hits:
            return PhoneError("NOT_FOUND", f"a switch in the row of {name}")
        if len(hits) > 1:
            return PhoneError("AMBIGUOUS", f"{name} is there {'twice' if len(hits) == 2 else f'{len(hits)} times'}, at {places}")
        longer = next((e.text for e in self.screen.elements if e.text and there(step.target.text, replace(self.screen, elements=(e,)))), "")
        return PhoneError("NOT_FOUND", name + (f", only as a part of «{longer}». If that is meant, write \"{step.target.text}*\"" if longer else ""))

    def up(self):
        """Go back a page, if nothing was done yet in the app that was opened. A page without a button for it may be a sheet: from its beginning, it is
        pulled down. That can also refresh a list instead, so it counts twice. False if there is no way."""
        button = way_back(self.screen)
        self.deep -= 1 if button else 2
        if self.deep >= 0 and not button:
            self.move(TO_THE_TOP)
        before = self.screen.texts()
        if self.deep < 0 or not (self.move("back" if button else PULL_DOWN) or self.screen.texts() != before):  # two short pages can look very much alike
            self.deep = 0
            return False
        self.notes.append("went back, because the app was still where it had been left")
        return True

    def aim(self, line):
        """Where the target is now, None if the step can be left out."""
        searched, tried, shaky, scrolling, at, maybe = False, None, 0, line.step.name == "scroll", line.remark.at, line.step.options.get("maybe")
        lifted = not at or at[1] < TOP
        for screen, calm in self.watch(PATIENCE, 0 if scrolling else BANNER if at and at[1] < TOP else CALM):
            hits = _hits(line, screen)
            if not lifted and len(hits) == 1 and at[1] < screen.height - TOP < hits[0].y:  # it was not down there, so a bar may lie on top of it now
                lifted = True
                self.move("scroll down 0.5")
                continue
            if len(hits) == 1 or (hits and scrolling):
                shaky += 1
                if shaky > 3 or self.steady(hits[0], screen):  # after that it is a moving background, not a moving target
                    return hits[0]
                continue
            if not calm:
                continue
            self.photograph()  # before anything is scrolled
            if maybe and not hits:
                return None
            if way_back(screen) and self.up():
                return self.aim(line)
            if hits:
                break
            if screen is not tried:
                tried = screen
                if hit := self.almost(line, screen):
                    return hit
            if not searched:
                searched = True
                if hit := self.search(line):
                    return hit
                if self.up():
                    return self.aim(line)
        if maybe and not hits:  # on a page that never stands still
            return None
        raise self.missing(line)

    def similar(self, line, near=False):
        """What probably says the same as the target. Who asks for {n} minutes does not want another number of them."""
        want, exact = line.step.target.text, any(m[2] for m in _SLOT.finditer(line.step.source))
        return [e for e in self.screen.elements if want and e.text and any(_resembles(name, e.text, near, exact) for name in _names(line))]

    def almost(self, line, screen):
        """Another text at the old place, or the same picture at another one. In a text field also what an earlier run has typed there."""
        said = line.remark
        if said.empty and (own := entered(self.typed(), line.step.target.text, said.at, screen)):
            return own
        if said.at:
            same = [e for e in self.similar(line, near=True) if is_at(e, said.at)]
            same = beside(same, said.beside, screen) if said.beside else same  # «Delete» in the row of somebody else can stand there now
            if len(same) == 1:
                self.relabel(line, same[0].text)
                return same[0]
        spots = _alike(line, screen)
        if len(spots) > 1:
            raise self.missing(line, spots)
        if spots:
            self.fix(line, f"found by its picture at {spots[0].x:.0f},{spots[0].y:.0f}", at=(spots[0].x, spots[0].y))
        return spots[0] if spots else None

    def relabel(self, line, text):
        """A count changes again and again, so the file gets a * for it."""
        self.fix(line, f"found as «{text}»", label=_IN_BRACKETS.sub(" (*)", _COUNT.sub("* ", clean(text))))

    def search(self, line):
        """Page through the list. Only when the text is nowhere may a similar one stand in, and only if there is just one."""
        similar = {}
        if hit := self.scroll(line, similar):
            return hit
        if len(similar) != 1:
            return None
        [text] = similar.values()
        other = replace(line, step=replace(line.step, target=Target(text=text), source=""), remark=Remark(beside=line.remark.beside))
        hits = _hits(other, self.screen)
        hit = hits[0] if len(hits) == 1 else self.scroll(other, {})
        if hit:
            self.relabel(line, text)
        return hit

    def scroll(self, line, similar):
        """On to the end, then once more from the top, until the target shows up. Never back with the finger: that closes a sheet."""
        began = self.screen
        for way in ("scroll down", TO_THE_TOP):
            for _ in range(SCREENS):
                similar |= {_core(e.text): e.text for e in self.similar(line)}
                if not self.move(way) or (way == TO_THE_TOP and _still(began, self.screen)):  # it has begun there
                    break
                way = "scroll down"
                hits = self.landed(line)
                if len(hits) == 1 and hits[0].y > self.screen.height - TOP and self.move("scroll down 0.5"):  # a bar may lie on top of it there
                    hits = self.landed(line)
                if len(hits) > 1:
                    raise self.missing(line, hits)
                if hits:
                    self.notes.append("found after scrolling")
                    return hits[0]
        return None

    def arrive(self, line, before, switch=None):
        """Wait for what was there after this step when it was recorded, or until the switch has turned."""
        then = line.remark.then
        if not self.changed(before) and switch and not _turned(line, switch, self.screen):  # a busy PC lifts the finger late, and it does not turn
            self.phone.do(parse(f"tap {switch.x:.0f} {switch.y:.0f}")[0])  # as long as it shows the old state, a second touch is safe
        if line.step.name == "open":
            self.opened(line)
            return
        for screen, calm in self.watch(max(PATIENCE, line.remark.within)) if then or switch else ():
            shown = sum(there(t, screen, count=False) for t in then)
            if 0 < shown < len(then) and self.caught(before):
                if calm:
                    raise PhoneError("NOT_REACHED", "a question has come up just before the touch, and behind it is still the page from before")
            elif shown or (switch and _turned(line, switch, screen)):
                return
            elif calm and not then:
                break
        if switch and not self.asks(before):
            raise PhoneError("NO_EFFECT", f"«{line.step.target.text or switch.text or f'{switch.x:.0f},{switch.y:.0f}'}» is not {line.step.text} after it")
        if then and not switch and not self.goes_on(line, before):
            raise PhoneError("NOT_REACHED", f"«{'» or «'.join(then)}» did not appear after it")

    def opened(self, line):
        """An app opens where it was left, and another page can have the same buttons: in the chat with somebody else, the text would go to them.
        So go back to the page that came at the recording. If it does not come, the next step looks for itself."""
        then, within = line.remark.then, line.remark.within
        while then:
            for screen, calm in self.watch(max(PATIENCE, within)):
                button = way_back(screen)  # its name is that of the page before
                page = replace(screen, elements=tuple(e for e in screen.elements if not (button and one_thing(e, button))))
                if any(there(t, page, count=False) for t in then):
                    return
                if calm and not within:
                    break
            if not button or not self.up():
                return

    def asks(self, before):
        """Has a question come up that the next step answers? Then its button was not there before."""
        following = self.following
        return bool(following and following.step.target) and not _hits(following, before) and len(_hits(following, self.screen)) == 1

    def caught(self, before):
        """Has a question got the touch that was meant for the page? Then this page has not changed, though something new was behind the question
        at the recording."""
        was, now = before.texts(), self.screen.texts()
        return self.asks(before) and bool(self.following.step.options.get("maybe")) and 2 * sum(text in now for text in was) > len(was)

    def goes_on(self, line, before):
        """The sign of arrival has not come in all its time. That is no harm if the page has changed and the next step finds its target there."""
        following = self.following
        if line.step.name == "type" or not following or not following.step.target or _still(before, self.screen):
            return False
        if following.step.name != "scroll" and len(_hits(following, self.screen)) != 1:
            return False
        self.fix(line, f"«{line.remark.then[0]}» did not appear, but the next step fits", then=landmarks(before, self.screen))
        return True

    def expect(self, step):
        """One of several texts is enough, and the note says which, as it stands in the file."""
        seconds, wanted, texts = step.options.get("t", 6.0), step.name == "expect", step.texts or (step.text,)
        for screen, _ in self.watch(seconds):
            for i, text in enumerate(texts):
                if there(text, screen) == wanted:
                    self.notes += [f"«{t}»" for t in parse(step.source)[0].texts[i: i + 1]]
                    return
        raise PhoneError("NOT_REACHED", f"«{'», «'.join(texts)}» {'did not appear' if wanted else 'is still there'} after {seconds:g} s")

    def send(self, step, place, once=False):
        """The iPhone does a step of the file. Returns what it had to say about it."""
        if self.risky and (once or self.risky(step, place, self.screen)):
            raise PhoneError("ONLY_ONCE", "it may send, buy or delete something, so the second run of a recorded skill ends here")
        self.sent = True  # even if this fails: a person can take over in the middle of a text
        if step.name not in LOOKING:
            self.deep = DEEP if step.name == "open" else 0
        told = self.phone.do(step).text
        if told and step.name in ("type", "paste"):  # something else stands there, or nothing, and the next step might send it
            raise PhoneError("NO_EFFECT", told)
        return told

    def typed(self):
        """What the next step types."""
        return self.following.step.text if self.following and self.following.step.name in ("type", "paste") else ""

    def left(self, line, place):
        """What stands in a text field that was empty at the recording. An old search can go, and so can the text that is to be typed now, from an
        earlier run. Anything else may be the draft of a person: nobody deletes it, and nobody adds to it."""
        label = next((name for name in _names(line) if says(name, place.text)), line.step.target.text)
        own = entered(self.typed(), label, line.remark.at, self.screen)
        old = held(own or place, label)
        if not old or _resembles(label, old, near=True):
            return ""
        if not own and place.kind != "field":
            raise PhoneError("NOT_FOUND", f"an empty text field «{label}», there it says «{old}»")
        return old

    def wipe(self, step, old):
        """Empty the text field before typing. The new text goes in once before that, which shows that the cursor stands there: in a list,
        «clear» could mark everything and delete it."""
        end = _core(step.text)[-12:]
        if end:
            before = self.screen
            self.send(step, None)
            self.changed(before)
        if not end or end not in "".join(_core(e.text) for e in self.screen.elements):
            raise PhoneError("NO_EFFECT", f"«{old}» still stands in the text field")
        self.move("clear")
        self.notes.append(f"deleted «{old}», which still stood in the text field")

    def landed(self, line):
        """What fits on the page that was just scrolled to, and is not moving any more."""
        for screen, calm in self.watch(PATIENCE, LANDS):
            hits = _hits(line, screen) or _alike(line, screen)
            if calm or not hits:
                break
        return hits

    def step(self, line):
        """Do one step and return its answer."""
        step, said, switch = line.step, line.remark, None
        old, self.old = self.old, ""
        if step.name in ("expect", "gone"):
            self.expect(step)
            return ""
        if step.name == "swipe" and said.beside:  # it moves with this text, like a point does
            step = replace(step, target=Target(at=step.numbers[:2]))
        if step.target:
            place = self.aim(replace(line, step=step))
            self.photograph()
            if place is None:
                self.notes.append(SKIPPED)
                return ""
            self.deep = 0  # it is the right page
            if step.name == "scroll":
                return ""
            if said.empty:
                self.old = self.left(line, place)
            if step.name == "set":
                place = switch = _switch(place, self.screen) or place
                if switch.state == step.text:
                    self.notes.append(f"was already {step.text}")
                    return ""
                step = replace(step, name="tap")
            step = _put(step, place)
        else:
            self.screen, place = self.phone.screen(), None
            self.photograph()
        if step.to and step.to.text:
            end = replace(line, step=replace(line.step, target=step.to), remark=Remark())
            if len(hits := _hits(end, self.screen)) != 1:
                raise self.missing(end, hits)
            step = replace(step, to=Target(at=(hits[0].x, hits[0].y)))
        before, asks = self.screen, step.name in ("look", "read", "find", "help")
        if old and step.name in ("type", "paste"):
            self.wipe(step, old)
        if step.name in ("type", "paste") and not step.text:
            return ""
        told = self.send(step, place, said.sends)
        if told and not asks and not switch:
            self.notes.append(told)
        if said.then or not (asks or step.name == "wait"):
            self.arrive(line, before, switch)
        return told if asks else ""


def _put(step, place):
    """The step with its target where that is now. The end of a swipe or a drag moves along with its start."""
    if step.target.at:
        dx, dy, end = place.x - step.target.at[0], place.y - step.target.at[1], step.to and step.to.at
        step = replace(step, numbers=tuple(n + d for n, d in zip(step.numbers, (dx, dy, dx, dy), strict=False)),
                       to=Target(at=(end[0] + dx, end[1] + dy)) if end else step.to)
    return replace(step, target=Target(text=step.target.text, at=(place.x, place.y)))


def _idle(plan, done):
    """Code and detail if all steps were left out that do something on the iPhone. The page or its language is a wrong one, and who hears «done» believes it."""
    doing = [d for line, d in zip(plan, done, strict=True) if line.step.name not in LOOKING]
    if doing and all(SKIPPED in d.note for d in doing):
        return "NOTHING_DONE", "nothing was done: none of its targets is there"
    return "", ""


def run(skill, phone, inputs=None, on_step=None, risky=None):
    """Run a skill, without any AI. Wrong inputs raise a PhoneError before the first step; what happens after that is in the Report.

    on_step(number, of how many, step) is called before each step. str(step) never contains the value of an input, step.text does.
    risky(step, element, screen) says whether a step sends, buys or deletes something: then the run ends before it. The second run of a
    recorded skill cannot do without, because the person has just done all this for real.
    A target reaches phone.do() as a point, with its text for the person who watches: it has been found and checked here,
    and no second search can come to another result.
    """
    if skill.draft and not risky:
        raise ValueError("a recorded skill must not send, buy or delete anything in its second run: say what is risky")
    given = dict(inputs or {})
    first = str(given.pop(START, 1))
    plan = _plan(skill, given)
    if not re.fullmatch("[0-9]{1,3}", first) or not 0 < int(first) <= len(plan):
        raise PhoneError("BAD_INPUT", f"{START} must be a number from 1 to {len(plan)}")
    me, first, code, detail, stopped = _Run(phone, risky), int(first), "", "", ""
    me.deep = DEEP * (first > 1 and plan[first - 2].step.name == "open")
    for n, line in enumerate(plan[first - 1:], first):
        if on_step:
            on_step(n, len(plan), line.step)
        me.notes, me.sent, me.following = [], False, plan[n] if n < len(plan) else None
        try:
            answer = me.step(line)
        except PhoneError as e:
            code, detail, stopped = e.code, "; ".join(dict.fromkeys(filter(None, (e.detail, *me.notes)))), str(line.step)
            break
        me.done.append(Done(str(line.step), "; ".join(dict.fromkeys(me.notes)), answer))
    else:
        if first == 1:
            code, detail = _idle(plan, me.done)
    me.photograph()
    proven = replace(skill, draft=False) if skill.draft and first == 1 and code in ("", "ONLY_ONCE") else None
    return Report(skill.name, len(plan), first, tuple(me.done), code, detail, stopped, bool(stopped) and me.sent and code not in REFUSED,
                  tuple(me.fixes()), me.screen, proven)


# ---------- As a test ----------


def keep(report, folder):
    """Save a run as the reference for later ones. Its screens can show private things, so it goes nowhere but to this folder."""
    folder = Path(folder).resolve()
    steps = [{"step": d.step, "elements": [[e.kind, e.x, e.y, e.w, e.h, e.text, e.state] for e in d.elements]} for d in report.done]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for n, d in enumerate(report.done, report.first):
            if d.picture:
                d.picture.save(folder / f"step-{n}.png")
        store.save(folder / "run.json", {"skill": report.skill, "of": report.of, "first": report.first, "steps": steps})
    except OSError as e:
        raise PhoneError("SKILL_NOT_SAVED", f"the run of «{report.skill}» as a reference: {e.strerror}") from None


def kept(folder):
    """A run saved with keep(), None if there is none or it is damaged."""
    folder = Path(folder).resolve()
    try:
        raw = store.load(folder / "run.json")
        done = []
        for n, s in enumerate(raw["steps"], raw["first"]):
            file = folder / f"step-{n}.png"
            picture = _open(file, 2000) if file.exists() else None
            done.append(Done(s["step"], elements=tuple(Element(*e) for e in s["elements"]), picture=picture))
        return Report(raw["skill"], raw["of"], raw["first"], tuple(done))
    except (*_DAMAGED, TypeError, KeyError, RecursionError):
        return None


def _texts(was, now):
    """What is missing, new or different among the texts and switches. Times of day do not count."""
    old, new = ([_CLOCK.sub("0:00", e.text) for e in d.elements if e.text] for d in (was, now))
    for text in list(old):
        if same := next((t for t in new if _misread(_core(text), _core(t), 8)), None):
            old.remove(text)
            new.remove(same)
    for text in old:
        if close := difflib.get_close_matches(text, new, 1):
            new.remove(close[0])
            yield f"«{text}» is now «{close[0]}»"
        else:
            yield f"«{text}» is missing"
    yield from (f"«{text}» is new" for text in new)
    for e in was.elements:
        other = next((o for o in now.elements if o.kind == e.kind and is_at(o, (e.x, e.y)) and o.state != e.state), None)
        if e.state and other:
            yield f"the {e.kind} at {e.x:.0f},{e.y:.0f} is now {other.state or 'neutral'}, it was {e.state}"


def _pictures(was, now):
    """Where the pictures differ outside of the texts, which are compared as texts."""
    if not (was.picture and now.picture and was.picture.size == now.picture.size):
        return
    a, b = (np.asarray(d.picture, np.int16) for d in (was, now))
    hot = np.abs(a - b).max(2) > 32
    hot[: STATUS // 2] = False
    for e in (*was.elements, *now.elements):
        if e.text and e.kind not in ("icon", "image"):
            left, top, right, bottom = (max(int(v / 2), 0) for v in e.box)
            hot[max(top - 2, 0): bottom + 3, 0 if e.kind == "switch" else max(left - 2, 0): right + 3] = False  # its label is on the left
    h, w = (n // 8 for n in hot.shape)
    ys, xs = np.nonzero(hot[: h * 8, : w * 8].reshape(h, 8, w, 8).mean((1, 3)) > 0.2)
    if len(ys) > 1:  # one block can be a cursor
        yield f"the picture is different between {xs.min() * 16},{ys.min() * 16} and {(xs.max() + 1) * 16},{(ys.max() + 1) * 16}"


def check(report, reference):
    """What is different from an earlier run, a sentence each. Nothing: everything as before. The clock and the battery do not count."""
    out, earlier = [] if report.ok else [str(report).splitlines()[0]], dict(enumerate(reference.done, reference.first))
    for n, now in enumerate(report.done, report.first):
        was = earlier.get(n)
        if was and was.step != now.step:
            return [*out, f"step {n} is «{now.step}», it was «{was.step}». From here on the skill has changed, so save a new reference"]
        if was and (now.elements or now.picture):
            out += [f"step {n}, {now.step}: {text}" for text in (*_texts(was, now), *_pictures(was, now))]
    return out
