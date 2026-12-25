# SPDX-License-Identifier: FSL-1.1-MIT
"""The schedule with a clock that is set by hand, in a real folder. What the clocks do in spring and autumn, and a crash, happen in real processes."""
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from mirrorhand import schedule, skills, store
from mirrorhand.model import PhoneError
from mirrorhand.schedule import Entry, Past, Watch

MONDAY = datetime(2026, 12, 21)
WEEKDAYS = "mon", "tue", "wed", "thu", "fri"
ASLEEP = "MirrorHand was closed, or this PC was asleep"


class Clock:
    def __init__(self):
        self.now = 0.0

    def time(self):
        return self.now

    def set(self, day, hour, minute=0, second=0.0):
        """day: 0 is the Monday."""
        self.now = (MONDAY + timedelta(day, hours=hour, minutes=minute)).timestamp() + second


class Planned(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"MIRRORHAND_HOME": folder.name}))
        self.file = Path(folder.name) / schedule.FILE
        self.clock = Clock()
        self.enterContext(mock.patch.object(schedule, "time", self.clock))
        self.clock.set(0, 7)
        for name in ("good-morning", "wifi-off"):
            self.skill(name)
        self.ran, self.busy, self.answer = [], "", {"done": True, "text": "good-morning: all 5 steps done\nstep 2: found after scrolling"}
        self.watch = Watch(self.run_, lambda: self.busy)

    @staticmethod
    def skill(name, steps="home", about=""):
        skills.save(skills.read(f"---\nname: {name}\ndescription: A test.\n---\n{about}\n```act\n{steps}\n```\n", name), replace_other=True)

    def run_(self, name, inputs, *, stop):
        self.ran.append((name, inputs))
        if callable(self.answer):
            return self.answer(stop)
        return self.answer

    def fails(self, code, *parts):
        case = self

        class Check:
            def __enter__(self):
                pass

            def __exit__(self, _, e, __):
                case.assertIsInstance(e, PhoneError)
                case.assertEqual(e.code, code, str(e))
                for part in parts:
                    case.assertIn(part, str(e))
                return True

        return Check()

    def look(self, day, hour, minute=0, second=0.0):
        """One look at this time. Returns the runs that it has started."""
        self.clock.set(day, hour, minute, second)
        self.ran.clear()
        self.watch.look()
        return [name for name, _ in self.ran]

    def past(self):
        return [(p.skill, p.code, p.text, p.times) for p in schedule.history()]


class TheList(Planned):
    def test_an_entry_is_kept_changed_and_deleted(self):
        a = schedule.save(Entry(skill="good-morning", at="7:30", days=["fri", "mon", "mon"]))
        b = schedule.save(Entry(skill="wifi-off", every=90, on=False))
        self.assertEqual((a.at, a.days, a.every, a.on, a.inputs), ("07:30", ("mon", "fri"), 0, True, {}))
        self.assertEqual(schedule.every(), [a, b])
        self.assertNotEqual(a.id, b.id)
        self.clock.set(0, 8)
        changed = schedule.save(replace(a, at="06:00"))
        self.assertEqual((changed.id, changed.at, changed.since), (a.id, "06:00", int(self.clock.now)))
        self.assertEqual(schedule.every(), [changed, b])
        schedule.delete(a.id)
        self.assertEqual(schedule.every(), [b])
        for act in (lambda: schedule.delete(a.id), lambda: schedule.save(changed)):
            with self.fails("NO_SCHEDULE", a.id):
                act()
        self.assertEqual(schedule.every(), [b])

    def test_what_makes_no_sense_is_refused(self):
        self.skill("note", "type {title}", "- `{title}`: first line")
        for more, code, part in (
            ({}, "BAD_SCHEDULE", "either a time of day"), ({"at": "07:30", "every": 5}, "BAD_SCHEDULE", "either"), ({"at": "24:00"}, "BAD_SCHEDULE", "«24:00»"),
            ({"at": "7.30"}, "BAD_SCHEDULE", "like 07:30"), ({"at": "07:30\n"}, "BAD_SCHEDULE", "no time"), ({"at": 730}, "BAD_SCHEDULE", "at must be a text"),
            ({"every": -5}, "BAD_SCHEDULE", "from 1 to 1440"), ({"every": 1441}, "BAD_SCHEDULE", "1440"), ({"every": True}, "BAD_SCHEDULE", "whole number"),
            ({"every": 1.5}, "BAD_SCHEDULE", "whole number"),
            ({"at": "07:30", "days": ("monday",)}, "BAD_SCHEDULE", "«monday» is no day. The days are mon, tue"),
            ({"at": "07:30", "days": "mon"}, "BAD_SCHEDULE", "days must be a list"), ({"at": "07:30", "days": [["mon"]]}, "BAD_SCHEDULE", "no day"),
            ({"at": "07:30", "on": 1}, "BAD_SCHEDULE", "on must be true or false"), ({"at": "07:30", "inputs": None}, "BAD_SCHEDULE", "inputs must be"),
            ({"at": "07:30", "inputs": {"title": "Milk"}}, "BAD_INPUT", "title"), ({"at": "07:30", "skill": "gone"}, "NO_SKILL", "gone"),
            ({"at": "07:30", "skill": "../x"}, "BAD_SKILL", "name of a skill"), ({"at": "07:30", "skill": "note"}, "BAD_INPUT", "needs title"),
            ({"at": "07:30", "skill": "note", "inputs": {"title": "a\nb"}}, "BAD_INPUT", "line break")):
            with self.subTest(more), self.fails(code, part):
                schedule.save(Entry(**{"skill": "good-morning", **more}))
        self.assertEqual(schedule.every(), [])
        with mock.patch.object(schedule, "MOST", 1):
            entry = schedule.save(Entry(skill="note", at="07:30", inputs={"title": "Milk"}))
            with self.fails("BAD_SCHEDULE", "1 entries already"):
                schedule.save(Entry(skill="wifi-off", at="07:30"))
            schedule.save(entry)

    def test_no_password_gets_into_the_file(self):
        for name, about in (("password", ""), ("sim-pin2", ""), ("Code", "from the bank"), ("text", "typed here, but not saved: the screen did not show it")):
            self.skill("secret", f"type {{{name}}}", f"- `{{{name}}}`: {about}")
            with self.subTest(name), self.fails("BAD_SCHEDULE", f"needs {name}", "run this skill yourself"):
                schedule.save(Entry(skill="secret", at="07:30", inputs={name: "hunter2"}))
        self.assertFalse(self.file.exists())
        self.skill("secret", "type {postcode}; type {shopping}")
        schedule.save(Entry(skill="secret", at="07:30", inputs={"postcode": "8000", "shopping": "Milk"}))

    def test_one_whose_skill_is_gone_can_be_switched_off(self):
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        skills.delete("good-morning")
        off = schedule.save(replace(entry, on=False))
        self.assertIsNone(schedule.next_run(off))
        with self.fails("NO_SKILL"):
            schedule.save(entry)
        self.assertEqual(schedule.every(), [off])

    def test_a_file_that_is_busy_is_not_replaced(self):
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        with mock.patch.object(store, "PATIENCE", 0.05), open(self.file, encoding="utf-8") as file:
            with self.fails("SETTINGS_BUSY", "schedule.json cannot be changed"):
                schedule.delete(entry.id)
            self.assertIn(entry.id, file.read())
        busy = mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "in use"))
        with mock.patch.object(store, "load", return_value=None), busy, self.fails("SETTINGS_BUSY", "in use"):
            schedule.save(Entry(skill="good-morning", at="08:00"))
        self.assertEqual(schedule.every(), [entry])
        self.assertEqual([p.name for p in self.file.parent.glob("*.new")], [])

    def test_a_file_that_somebody_has_edited(self):
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        good = json.loads(self.file.read_text("utf-8"))["entries"][0]
        line = {"time": 5, "id": entry.id, "skill": "good-morning", "code": "", "text": "done", "color": "red"}
        store.save(schedule.FILE, {"entries": [{**good, "at": "25:00"}, 7, "x", None, {}, {**good, "color": "red"}, {**good, "since": "now"}],
                                   "history": [{**line, "time": "x"}, {"id": 5}, [], line]})
        self.assertEqual((schedule.every(), schedule.history()), ([entry], [Past(5, entry.id, "good-morning", "", "done")]))
        for damaged in ("", "{", "[]", '{"entries": 5, "history": {}}'):
            self.file.write_text(damaged, "utf-8")
            self.assertEqual((schedule.every(), schedule.history()), ([], []), damaged)
            self.watch.look()

    def test_two_that_save_at_once(self):
        threads = [threading.Thread(target=schedule.save, args=(Entry(skill="good-morning", every=n),)) for n in range(1, 21)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual({entry.every for entry in schedule.every()}, set(range(1, 21)))


class TheNextTime(Planned):
    def next(self, **times):
        due = schedule.next_run(schedule.save(Entry(skill="good-morning", **times)))
        return f"{datetime.fromtimestamp(due):%a %H:%M:%S}"

    def test_a_time_of_day(self):
        self.assertEqual(self.next(at="07:30"), "Mon 07:30:00")
        self.assertEqual(self.next(at="07:00"), "Tue 07:00:00")  # it is seven now
        self.assertEqual(self.next(at="06:59", days=("mon",)), "Mon 06:59:00")
        self.assertEqual(schedule.next_run(schedule.every()[-1]) - self.clock.now, 7 * 86400 - 60)
        self.assertEqual(self.next(at="00:00", days=("sun", "thu")), "Thu 00:00:00")

    def test_every_so_many_minutes(self):
        self.clock.now += 5.7
        self.assertEqual(self.next(every=45), "Mon 07:45:05")
        self.assertEqual(self.next(every=1440), "Tue 07:00:05")
        self.assertEqual(self.next(every=50, days=("tue",)), "Tue 00:30:05")
        self.clock.now += 3600
        self.assertEqual([f"{datetime.fromtimestamp(schedule.next_run(e)):%a %H:%M:%S}" for e in schedule.every()],
                         ["Mon 08:30:05", "Tue 07:00:05", "Tue 00:30:05"])

    def test_it_is_the_same_as_going_through_all_the_minutes(self):
        rng = random.Random(3)
        for _ in range(60):
            days = tuple(rng.sample(schedule.DAYS, rng.randint(0, 3)))
            minutes = rng.choice((0, 1, 7, 45, 60, 1000, 1440))
            at = "" if minutes else f"{rng.randint(0, 23):02}:{rng.randint(0, 59):02}"
            entry = Entry("x", "y", at=at, days=days, every=minutes, since=int(self.clock.now))
            t = int(self.clock.now) + 60 * rng.randint(0, 3000)
            due = next(m for m in range(t + 60, t + 16 * 86400, 60) if (then := datetime.fromtimestamp(m)) and (
                not days or schedule.DAYS[then.weekday()] in days) and ((m - entry.since) % (60 * minutes) == 0 if minutes else f"{then:%H:%M}" == entry.at))
            self.assertEqual(schedule._after(entry, t), due, entry)

    def child(self, code, zone):
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "TZ": zone}, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()

    def test_the_clocks_go_forward_and_back(self):
        """In New York on 8 March and 1 November 2026. Every day once, also at a time that does not exist or comes twice."""
        code = """
from datetime import datetime
from unittest import mock
from mirrorhand import schedule
from mirrorhand.schedule import Entry
for begin, more in (((2026, 3, 7), {"at": "02:30"}), ((2026, 10, 31), {"at": "01:30"}),
                    ((2026, 3, 7), {"every": 1440, "days": ("sun",)}), ((2026, 3, 8), {"every": 60})):
    t = int(datetime(*begin).timestamp()) - 1800 * ("days" in more)
    entry = Entry("x", "y", since=t, **more)
    for _ in range(4):
        with mock.patch.object(schedule, "time", mock.Mock(time=lambda: t)):
            t = schedule.next_run(entry)
        print(datetime.fromtimestamp(t).strftime("%d.%m.%H:%M"))
"""
        self.assertEqual(self.child(code, "EST5EDT"), [
            "07.03.02:30", "08.03.03:30", "09.03.02:30", "10.03.02:30", "31.10.01:30", "01.11.01:30", "02.11.01:30", "03.11.01:30",
            "15.03.00:30", "22.03.00:30", "29.03.00:30", "05.04.00:30", "08.03.01:00", "08.03.03:00", "08.03.04:00", "08.03.05:00"])

    def test_the_laptop_travels(self):
        """The time zone changes while MirrorHand runs: half past seven is the one of the new place."""
        code = """
import os
from datetime import datetime
from mirrorhand import schedule
from mirrorhand.schedule import Entry
entry = Entry("x", "y", at="07:30", since=int(datetime.now().timestamp()))
first = schedule.next_run(entry)
os.environ["TZ"] = "PST8PDT"
schedule.Watch(None, None).look()
print((schedule.next_run(entry) - first) // 3600 % 24)
"""
        self.assertEqual(self.child(code, "EST5EDT"), ["3"])


class OnTime(Planned):
    def test_it_runs_once_when_it_is_time(self):
        self.skill("note", "type {title}", "- `{title}`: first line")
        entry = schedule.save(Entry(skill="note", at="07:30", inputs={"title": "Milk"}, days=WEEKDAYS))
        self.assertEqual(self.look(0, 7, 29, 59.9), [])
        self.assertEqual(self.look(0, 7, 30, 1.2), ["note"])
        self.assertEqual(self.ran, [("note", {"title": "Milk"})])
        due = int((MONDAY + timedelta(hours=7, minutes=30)).timestamp())
        self.assertEqual(schedule.history(), [Past(due, entry.id, "note", "", "good-morning: all 5 steps done")])
        for minute in (30, 31, 45):
            self.assertEqual(self.look(0, 7, minute, 3), [])
        self.assertEqual(self.look(1, 7, 30), ["note"])
        self.assertEqual(self.past(), [("note", "", "good-morning: all 5 steps done", 2)])  # the same as before is one line
        schedule.save(replace(schedule.every()[0], on=False))
        self.assertEqual(self.look(2, 7, 30), [])
        self.assertEqual(len(self.past()), 1)  # what is switched off is not missed

    def test_the_iphone_is_in_use(self):
        schedule.save(Entry(skill="good-morning", at="07:30"))
        self.busy = "an AI is using the iPhone"
        self.assertEqual(self.look(0, 7, 30), [])
        self.assertEqual(self.past(), [])
        self.busy = ""
        self.assertEqual(self.look(0, 7, 34), ["good-morning"])  # it can begin a little later
        self.busy = "somebody has just touched the iPhone"
        for minute in (30, 33, 35):
            self.assertEqual(self.look(1, 7, minute), [])
        self.busy = ""
        self.assertEqual(self.look(1, 7, 35, 1), [])  # but it is not made up
        self.assertEqual(self.past()[0], ("good-morning", "MISSED", "somebody has just touched the iPhone", 1))
        self.assertEqual(self.look(3, 9), [])  # the reason of another day is not the one of today
        self.assertEqual(self.past()[0], ("good-morning", "MISSED", ASLEEP, 2))

    def test_nobody_knows_whether_the_iphone_is_free(self):
        schedule.save(Entry(skill="good-morning", at="07:30"))
        for wrong, said in ((PhoneError("NO_BLUETOOTH", "not running"), "NO_BLUETOOTH"), (ZeroDivisionError("secret"), "ZeroDivisionError")):
            self.watch = Watch(self.run_, mock.Mock(side_effect=wrong))
            self.clock.set(0, 7)
            schedule.save(replace(schedule.every()[0], on=False))
            schedule.save(replace(schedule.every()[0], on=True))
            self.assertEqual(self.look(0, 7, 30) + self.look(0, 7, 36), [])
            self.assertEqual(self.past()[0], ("good-morning", "MISSED", f"it is not clear whether the iPhone is free: {said}", 1))

    def test_what_was_missed_is_counted_and_not_made_up(self):
        a = schedule.save(Entry(skill="good-morning", at="07:30", days=WEEKDAYS))
        b = schedule.save(Entry(skill="wifi-off", every=30))
        self.assertEqual(self.look(4, 12), ["wifi-off"])  # MirrorHand was closed until Friday noon, and right then one is due
        self.assertEqual([(p.id, p.code, p.text, p.times) for p in schedule.history()], [
            (b.id, "", "good-morning: all 5 steps done", 1), (b.id, "MISSED", ASLEEP, 4 * 48 + 9), (a.id, "MISSED", ASLEEP, 5)])
        self.assertEqual(schedule.history()[2].time, int((MONDAY + timedelta(4, hours=7, minutes=30)).timestamp()))
        self.assertEqual(self.look(4, 12, 1), [])
        self.assertEqual(self.look(400, 12, 6), [])  # a year in the drawer: only the last week counts, and that is quickly done
        self.assertEqual([p.times for p in schedule.history()][:2], [7 * 48, 5 + 5])

    def test_two_at_the_same_time_run_one_after_the_other(self):
        def slow(stop):
            self.clock.now += 60 * minutes
            return {"text": "done"}

        for name in ("good-morning", "wifi-off"):
            schedule.save(Entry(skill=name, at="07:30"))
        self.answer, minutes = slow, 4
        self.assertEqual(self.look(0, 7, 30), ["good-morning", "wifi-off"])
        minutes = 6
        self.assertEqual(self.look(1, 7, 30), ["good-morning"])
        self.assertEqual(self.past()[0], ("wifi-off", "MISSED", "another run was not over yet", 1))

    def test_one_that_is_due_again_before_it_is_over(self):
        def slow(stop):
            self.clock.now += 150
            return {"text": "done"}

        schedule.save(Entry(skill="good-morning", every=1))
        self.answer = slow
        self.assertEqual(self.look(0, 7, 1), ["good-morning"])
        self.watch.look()
        self.assertEqual([p[1:] for p in self.past()], [("", "done", 1), ("MISSED", "another run was not over yet", 1), ("", "done", 1)])

    def test_the_clock_is_corrected(self):
        schedule.save(Entry(skill="good-morning", at="07:30"))
        schedule.save(Entry(skill="wifi-off", every=30))
        self.assertEqual(self.look(0, 7, 30), ["good-morning", "wifi-off"])
        self.assertEqual(self.look(0, 7, 29, 59) + self.look(0, 7, 30) + self.look(0, 7, 31), [])  # a second back
        self.assertEqual(f"{datetime.fromtimestamp(schedule.next_run(schedule.every()[0])):%a %H:%M}", "Tue 07:30")
        self.look(3000, 9)  # the clock was wrong by years …
        self.look(0, 9)
        self.assertEqual([f"{datetime.fromtimestamp(schedule.next_run(e)):%a %H:%M}" for e in schedule.every()], ["Tue 07:30", "Mon 09:30"])
        self.assertEqual(self.look(0, 9, 30) + self.look(1, 7, 30), ["wifi-off", "good-morning", "wifi-off"])  # … and nobody waits until then

    def test_it_is_changed_while_the_watch_looks(self):
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        with mock.patch.object(self.watch, "_busy", side_effect=lambda: schedule.delete(entry.id) or ""):
            self.assertEqual(self.look(0, 7, 30), [])
        self.assertEqual((schedule.every(), self.past()), ([], []))
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        self.clock.set(2, 9)
        with mock.patch.object(schedule, "_read", side_effect=[schedule._read(), ([], [])]):
            self.watch.look()
        self.assertEqual(self.past(), [])

    def test_it_is_deleted_during_its_run(self):
        entry = schedule.save(Entry(skill="good-morning", at="07:30"))
        self.answer = lambda stop: schedule.delete(entry.id) or {"text": "done"}
        self.assertEqual(self.look(0, 7, 30), ["good-morning"])
        self.assertEqual((schedule.every(), self.past()), ([], [("good-morning", "", "done", 1)]))

    def test_a_run_that_fails_does_not_end_the_schedule(self):
        def raising(e):
            def run(stop):
                raise e
            return run

        for name in ("good-morning", "wifi-off"):
            schedule.save(Entry(skill=name, at="07:30"))
        for day, (answer, code, text) in enumerate((
                (raising(PhoneError("NO_SKILL", "there is no «good-morning»")), "NO_SKILL", "there is no «good-morning»"),
                (raising(ValueError("hunter2")), "INTERNAL", "ValueError"),
                ({"text": "x stopped at step 2 of 5\nmore", "code": "NOT_FOUND"}, "NOT_FOUND", "x stopped at step 2 of 5"),
                ({"text": "a" * 999}, "", "a" * 300))):
            self.answer = answer
            with self.assertLogs("schedule") if code == "INTERNAL" else self.assertNoLogs("schedule"):
                self.assertEqual(self.look(day, 7, 30), ["good-morning", "wifi-off"])
            self.assertEqual([p[1:] for p in self.past()[:2]], [(code, text, 1)] * 2)

    def test_what_cannot_be_noted_does_not_run(self):
        schedule.save(Entry(skill="good-morning", at="07:30"))
        with mock.patch.object(store, "PATIENCE", 0.05):
            with open(self.file, encoding="utf-8"), self.fails("SETTINGS_BUSY"):
                self.look(0, 7, 30)
            self.assertEqual(self.ran, [])
            self.assertEqual(self.look(0, 7, 31), ["good-morning"])
            self.answer = lambda stop: files.append(open(self.file, encoding="utf-8")) or {"text": "done"}  # noqa: SIM115 - it stays open longer than the run
            files = []
            with self.fails("SETTINGS_BUSY"):
                self.look(1, 7, 30)
            self.assertEqual(self.past()[0][1], "RUNNING")
            files[0].close()
        self.assertEqual(self.look(1, 7, 31), [])  # it has run, even if nobody has noted how it ended
        self.assertEqual(self.past()[0], ("good-morning", "STOPPED", schedule.CUT, 1))

    def test_the_history_does_not_grow_for_ever(self):
        schedule.save(Entry(skill="good-morning", every=1))
        with mock.patch.object(schedule, "KEPT", 5):
            for minute in range(1, 9):
                self.answer = {"text": f"run {minute}"}
                self.look(0, 7, minute)
        self.assertEqual([p.text for p in schedule.history()], [f"run {n}" for n in (8, 7, 6, 5, 4)])

    def test_a_crash_in_the_middle_of_a_run(self):
        """The run may have sent something, so it is not begun again."""
        schedule.save(Entry(skill="good-morning", at="07:30"))
        self.clock.set(0, 7, 30)
        code = f"""
import time
from unittest import mock
from mirrorhand import schedule
def run(name, inputs, stop):
    print("begun", flush=True)
    time.sleep(60)
with mock.patch.object(schedule, "time", mock.Mock(time=lambda: {self.clock.now})):
    schedule.Watch(run, lambda: "").look()
"""
        with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True) as child:
            self.assertEqual(child.stdout.readline().strip(), "begun")
            self.assertEqual(self.past(), [("good-morning", "RUNNING", "it has begun", 1)])
            child.kill()
        self.assertEqual(self.look(0, 7, 31), [])
        self.assertEqual(self.past(), [("good-morning", "STOPPED", schedule.CUT, 1)])


class ByItself(Planned):
    """With the thread."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(schedule, "LOOK", 0.01))
        self.addCleanup(lambda: self.watch.stop())

    def until(self, what):
        end = time.monotonic() + 20
        while not what():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.005)

    def test_it_starts_and_stops(self):
        self.watch.stop()  # it was never started
        self.watch = Watch(self.run_, lambda: self.busy)
        schedule.save(Entry(skill="good-morning", at="07:30"))
        self.watch.start()
        time.sleep(0.1)
        self.assertEqual(self.ran, [])
        self.clock.set(0, 7, 30)
        self.until(lambda: self.past() == [("good-morning", "", "good-morning: all 5 steps done", 1)])
        self.watch.stop()
        self.assertFalse(self.watch._thread.is_alive())
        self.clock.set(1, 7, 30)
        time.sleep(0.05)
        self.assertEqual(len(self.ran), 1)

    def test_the_end_of_mirrorhand_stops_a_run(self):
        def waits(stop):
            stop.wait(20)
            return {"text": "stopped at step 1 of 2", "code": "STOPPED"}

        for name in ("good-morning", "wifi-off"):
            schedule.save(Entry(skill=name, at="07:30"))
        self.answer = waits
        self.clock.set(0, 7, 30)
        self.watch.start()
        self.until(lambda: self.ran)
        self.watch.stop()
        self.assertEqual(([name for name, _ in self.ran], self.past()), (["good-morning"], [("good-morning", "STOPPED", "stopped at step 1 of 2", 1)]))

    def test_nobody_waits_for_a_run_that_hangs(self):
        free = threading.Event()
        self.addCleanup(free.set)
        self.answer = lambda stop: free.wait(20) and {"text": "done"}
        schedule.save(Entry(skill="good-morning", at="07:30"))
        self.clock.set(0, 7, 30)
        self.watch.start()
        self.until(lambda: self.ran)
        began = time.monotonic()
        self.watch.stop()
        self.assertLess(time.monotonic() - began, 5)
        self.assertTrue(self.watch._thread.is_alive())

    def test_a_mistake_is_said_once_and_the_watch_goes_on(self):
        schedule.save(Entry(skill="good-morning", at="07:30"))
        self.clock.set(0, 7, 30)
        with self.assertLogs("schedule") as logs:
            with mock.patch.object(self.watch, "look", side_effect=PhoneError("SETTINGS_BUSY", "x")) as look:
                self.watch.start()
                self.until(lambda: look.call_count > 5)
            self.until(lambda: self.ran)
        self.assertEqual([r.getMessage() for r in logs.records], ["cannot look at the schedule: SETTINGS_BUSY"])


if __name__ == "__main__":
    unittest.main()
