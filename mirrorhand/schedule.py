# SPDX-License-Identifier: FSL-1.1-MIT
"""Skills that run by themselves, at a time of day or every so many minutes, as long as MirrorHand runs.

    save(Entry(skill="good-morning", at="07:30", days=("mon", "fri")))
    Watch(run, busy).start()

A run is noted in the file before it begins. What cannot be noted does not run, so a crash never leads to a second run.
"""

import contextlib
import ctypes
import itertools
import logging
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from typing import get_origin

from mirrorhand import record, skills, store
from mirrorhand.model import PhoneError

FILE = "schedule.json"
DAYS = "mon", "tue", "wed", "thu", "fri", "sat", "sun"
DAY = 24 * 60  # min
LATE = 300  # s after its time that a run may still begin, because the iPhone was in use or another run was not over
LOOK = 2.0  # s between two looks at the clock
BACK = 7 * DAY * 60  # s; what was missed longer ago does not count any more
KEPT = 200  # lines of the history
MOST = 100  # entries
MISSED = "MISSED"
RUNNING = "RUNNING"
CUT = "it has begun, but its end was not noted. Perhaps MirrorHand was closed meanwhile"

_KINDS = {str: "a text", int: "a whole number", bool: "true or false", tuple: "a list", dict: "names with their values"}
_SECRET = re.compile(r"(?:.*[-_])?(?:password|passcode|code|pin)[0-9]*", re.I)

log = logging.getLogger("schedule")
_turn = threading.Lock()  # the API and the watch both change the file


@dataclass(frozen=True)
class Entry:
    """When a skill runs by itself: either at a time of day or every so many minutes."""

    id: str = ""  # a new entry gets one from save()
    skill: str = ""
    inputs: dict[str, str] = field(default_factory=dict)
    at: str = ""  # «07:30» by the clock of this PC
    days: tuple[str, ...] = ()  # only on these of DAYS. Empty: on all of them
    every: int = 0  # min
    on: bool = True
    since: int = 0  # Unix time up to which everything is settled


@dataclass(frozen=True)
class Past:
    """What became of a run."""

    time: int  # Unix time when it was due
    id: str  # of the entry
    skill: str
    code: str  # "" done, MISSED not begun, RUNNING not over, otherwise why it has stopped
    text: str
    times: int = 1  # so many in a row went the same way. Then time is that of the last one


# ---------- The file ----------


def every():
    """All entries, the oldest first."""
    return _read()[0]


def history():
    """What became of the last runs, the newest first."""
    return _read()[1]


def save(entry):
    """Keeps an entry and returns it as it is now. Without an id it is a new one. If its times are new, they count from now on."""
    entry = _valid(entry)
    if entry.on:  # one that is off can be kept even if its skill is gone
        _runs_alone(entry)
    with _changing() as (entries, _):
        i = _place(entries, entry.id) if entry.id else len(entries)
        if i >= MOST:
            raise _bad(f"there are {MOST} entries already")
        old = entries[i] if entry.id else None
        same = old and (old.at, old.days, old.every, old.on) == (entry.at, entry.days, entry.every, entry.on)
        entry = replace(entry, id=entry.id or secrets.token_hex(4), since=old.since if same else int(time.time()))
        entries[i: i + 1] = [entry]
    return entry


def delete(id):
    """Its lines in the history stay."""
    with _changing() as (entries, _):
        del entries[_place(entries, id)]


def _bad(detail):
    return PhoneError("BAD_SCHEDULE", detail)


def _place(entries, id):
    for i, entry in enumerate(entries):
        if entry.id == id:
            return i
    raise PhoneError("NO_SCHEDULE", f"no entry has the id «{id}»")


def _valid(entry):
    """The entry as it is kept. Over the API and from a file that somebody has edited, anything can come."""
    if isinstance(entry.days, list):
        entry = replace(entry, days=tuple(entry.days))
    for f in fields(entry):
        kind = get_origin(f.type) or f.type
        if type(getattr(entry, f.name)) is not kind:
            raise _bad(f"{f.name} must be {_KINDS[kind]}")
    clock = re.fullmatch("([01]?[0-9]|2[0-3]):([0-5][0-9])", entry.at)
    if entry.at and not clock:
        raise _bad(f"«{entry.at}» is no time of day. Write it like 07:30")
    if bool(entry.at) == bool(entry.every) or not 0 <= entry.every <= DAY:
        raise _bad(f"needs either a time of day, like 07:30, or a number of minutes from 1 to {DAY}")
    if unknown := [day for day in entry.days if day not in DAYS]:
        raise _bad(f"«{unknown[0]}» is no day. The days are {', '.join(DAYS)}")
    return replace(entry, at=f"{clock[1]:0>2}:{clock[2]}" if clock else "", days=tuple(day for day in DAYS if day in entry.days))


def _runs_alone(entry):
    """Is the skill there, and does it get along with these inputs?"""
    skill = skills.load(entry.skill)
    skills.ready(skill, entry.inputs)
    secret = [name for name, about in skill.inputs.items() if about.startswith(record.UNSAVED) or _SECRET.fullmatch(name)]
    if secret:
        raise _bad(f"«{entry.skill}» needs {', '.join(secret)}. It would stand in a file that every program of yours can read, so run this skill yourself")


def _read(to_change=False):
    """Entries and history. A damaged file counts as empty. One that is only busy must not, if it is about to be replaced: that raises OSError."""
    raw = store.load(FILE)
    if raw is None and to_change:
        with contextlib.suppress(FileNotFoundError):
            (store.home() / FILE).read_bytes()
    lists = [raw.get(name) if isinstance(raw, dict) else None for name in ("entries", "history")]
    entries, past = ([_known(kind, line) for line in found] if isinstance(found, list) else [] for kind, found in zip((Entry, Past), lists, strict=True))
    return [entry for entry in entries if entry], [line for line in past if line]


def _known(kind, raw):
    """A line of the file. None if it makes no sense, because somebody has edited it."""
    with contextlib.suppress(TypeError, ValueError, PhoneError):
        line = kind(**{f.name: raw[f.name] for f in fields(kind) if f.name in raw})
        return _valid(line) if kind is Entry else replace(line, time=int(line.time), times=int(line.times))
    return None


@contextlib.contextmanager
def _changing():
    """Entries and history, to be changed. They are written at the end if nothing has gone wrong."""
    with _turn:
        try:
            entries, past = _read(to_change=True)
            yield entries, past
            store.save(FILE, {"entries": [asdict(entry) for entry in entries], "history": [asdict(line) for line in past[:KEPT]]})
        except OSError as e:
            raise PhoneError("SETTINGS_BUSY", f"{FILE} cannot be changed: {e.strerror}") from None


def _settle(entry, since, line):
    """Nothing is due any more up to this time, and the history says why. Returns the entry as it is now, None if somebody has changed it meanwhile."""
    with _changing() as (entries, past):
        if entry not in entries:
            return None
        i = entries.index(entry)
        entries[i] = replace(entry, since=since)
        if line:
            _add(past, line)
        return entries[i]


def _add(past, line):
    """The newest one comes first. The same as the time before is counted there: a run every few minutes would soon fill the history."""
    last = next((old for old in past if old.id == line.id), None)
    if last and (last.skill, last.code, last.text) == (line.skill, line.code, line.text):
        past.remove(last)
        line = replace(line, times=last.times + line.times)
    past.insert(0, line)


# ---------- The clock ----------


def next_run(entry):
    """Unix time when it is due next, None if it is switched off."""
    now = int(time.time())
    return _after(entry, max(_settled(entry, now), now)) if entry.on else None


def _settled(entry, now):
    """Up to here nothing is due. If the clock was set back a little, that is still ahead, and nothing runs twice.
    If it is further ahead than one turn, the clock was wrong, and waiting for that day would take too long."""
    return entry.since if entry.since - now <= 60 * (entry.every or DAY) else now


def _after(entry, t):
    """The first time after t when it is due. It goes by the days of the calendar, because one of them has 23 hours and another one 25."""
    today, step = date.fromtimestamp(t), 60 * entry.every
    for n in itertools.count():
        day = today + timedelta(n)
        if entry.days and DAYS[day.weekday()] not in entry.days:
            continue
        begin = _clock(day, entry.at or "00:00")
        if step:
            due = entry.since + step * max((t - entry.since) // step + 1, -((entry.since - begin) // step))
            if due < _clock(day + timedelta(1), "00:00"):
                return due
        elif begin > t:
            return begin


def _clock(day, at):
    """Unix time of a time of day. One that the clock leaves out in spring is an hour later, and of one that comes twice in autumn the first counts."""
    return int(datetime.fromisoformat(f"{day} {at}").timestamp())


# ---------- The watch ----------


class Watch:
    """Looks at the clock and starts what is due, one after the other.

    run(name, inputs, stop=Event) does a skill and returns {"text"}, and also "code" if it has stopped. It may raise a PhoneError.
    busy() says in one sentence why no run may begin now, or "" if one may.
    """

    def __init__(self, run, busy):
        self._run, self._busy = run, busy
        self._stop, self._thread = threading.Event(), threading.Thread(target=self._loop, name="schedule", daemon=True)
        self._why = {}  # id -> (when it was due, why it has not begun yet)
        self._over = 0.0  # when the last run was over

    def start(self):
        self._thread.start()

    def stop(self):
        """For good. It stops a run as well, but waits 1 s for it at most."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(1)

    def _loop(self):
        said = None
        while not self._stop.wait(LOOK):
            try:
                self.look()
                wrong = None
            except Exception as e:  # for example a file that is locked: the next look may go well
                wrong = getattr(e, "code", type(e).__name__)
            if wrong and wrong != said:
                log.warning("cannot look at the schedule: %s", wrong)
            said = wrong

    def look(self):
        """One look at the clock."""
        with contextlib.suppress(AttributeError, OSError):  # only on Windows
            ctypes.cdll.ucrtbase._tzset()  # otherwise the time zone stays that of the start, and a laptop travels
        entries, past = _read()
        if any(line.code == RUNNING for line in past):  # nothing is running now
            with _changing() as (_, past):
                past[:] = [replace(line, code="STOPPED", text=CUT) if line.code == RUNNING else line for line in past]
        for entry in entries:
            if entry.on and not self._stop.is_set():
                self._see(entry)

    def _see(self, entry):
        now = time.time()
        settled = _settled(entry, int(now))
        t, due = max(settled, int(now) - BACK), []
        while (t := _after(entry, t)) <= now:
            due.append(t)
        ready = [due.pop()] if due and now - due[-1] <= LATE else []
        if due or settled != entry.since:
            missed = Past(due[-1], entry.id, entry.skill, MISSED, self._reason(entry, due), len(due)) if due else None
            entry = _settle(entry, due[-1] if due else settled, missed)
        if entry and ready:
            why = self._blocked()
            if why:
                self._why[entry.id] = ready[0], why
            else:
                self._do(entry, ready[0])

    def _reason(self, entry, due):
        """Why a run has not begun."""
        when, why = self._why.pop(entry.id, (0, ""))
        if when in due:
            return why
        return "another run was not over yet" if due[-1] <= self._over else "MirrorHand was closed, or this PC was asleep"

    def _blocked(self):
        try:
            return self._busy()
        except Exception as e:  # whoever cannot say that the iPhone is free does not let a run begin
            return f"it is not clear whether the iPhone is free: {getattr(e, 'code', type(e).__name__)}"

    def _do(self, entry, due):
        line = Past(due, entry.id, entry.skill, RUNNING, "it has begun")
        if not _settle(entry, due, line):
            return
        try:
            answer = self._run(entry.skill, dict(entry.inputs), stop=self._stop)
            code, text = answer.get("code", ""), answer.get("text", "")
        except PhoneError as e:
            code, text = e.code, e.detail
        except Exception as e:  # a mistake in one run must not end the schedule
            log.error("a run has failed: %s", type(e).__name__)  # its message may hold what is on the screen
            code, text = "INTERNAL", type(e).__name__
        self._over = time.time()
        with _changing() as (_, past):
            past[:] = [old for old in past if old.code != RUNNING]
            _add(past, replace(line, code=code, text=text.partition("\n")[0][:300]))
