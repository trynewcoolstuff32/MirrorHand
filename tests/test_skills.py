# SPDX-License-Identifier: FSL-1.1-MIT
import _winapi
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from PIL import Image

from mirrorhand import skills, store
from mirrorhand.model import Element, PhoneError, Screen


def skill(steps, name="flow", about=""):
    return skills.read(f"---\nname: {name}\ndescription: A test.\n---\n\n{about}\n\n```act\n{steps}\n```\n", name)


def one(line):
    """The only step of a skill with this line."""
    [found] = skill(line).steps
    return found


class Fails(unittest.TestCase):
    def fails(self, code, *parts):
        """Raises this error, and says these things."""
        case = self

        class Check:
            def __enter__(self):
                return self

            def __exit__(self, _, e, __):
                case.assertIsInstance(e, PhoneError)
                case.assertEqual(e.code, code, str(e))
                for part in parts:
                    case.assertIn(part, str(e))
                return True

        return Check()


class TheFile(Fails):
    def test_a_file_as_a_person_writes_it(self):
        s = skills.read("""---
name: note-to-self
description: >
  Writes a note. Use it when someone says:
  remember this.
---

# Note to self

- `{title}`: first line of the note
- `{text}`: everything else, may be empty

```act
# start clean
open Notes  # then "Folders" or "Notes"
tap "New Note"  # was at 450,1020; looks like icon-3fa2c1.png
tap 440 81  # looks like icon-0a.png
type {title}; key enter
type {text}  # everything else
tap? Done  # if it is there

tap Edit nth=2  # beside "My \\"best\\" list"; was at 440,300.5
```

Afterwards: read the note aloud.
""", "note-to-self")
        self.assertEqual((s.name, s.description), ("note-to-self", "Writes a note. Use it when someone says: remember this."))
        self.assertEqual(s.inputs, {"title": "first line of the note", "text": "everything else, may be empty"})
        self.assertEqual([str(line.step) for line in s.steps], [
            "open Notes", 'tap "New Note"', "tap 440 81", "type {title}", "key enter", "type {text}", "tap? Done", "tap Edit nth=2"])
        r = [line.remark for line in s.steps]
        self.assertEqual(r[0].then, ("Folders", "Notes"))
        self.assertEqual((r[1].at, r[1].like), ((450, 1020), "icon-3fa2c1.png"))
        self.assertEqual((r[3], r[4], r[5]), (skills.Remark(),) * 3)  # a remark belongs to the last step of a line, and people may write one
        self.assertEqual([line.step.options.get("maybe") for line in s.steps], [None] * 6 + [True, None])
        self.assertEqual((r[7].beside, r[7].at), ('My "best" list', (440, 300.5)))

    def test_the_shortest_file(self):
        s = skills.read("```act\nhome\n```", "go-home")
        self.assertEqual((s.name, s.description, s.inputs, len(s.steps)), ("go-home", "", {}, 1))
        self.assertEqual(skills.read("---\nname: go-home\n---\n```act\nhome\n```").name, "go-home")

    def test_the_forms_in_which_a_text_can_stand_in_the_head(self):
        for written, text in (('plain text', "plain text"), ('"with: \\"quotes\\" \\u00fc"', 'with: "quotes" ü'), ("'it''s'", "it's"),
                              ("one # a comment", "one"),
                              ("C# notes", "C# notes"), ('"broken', "broken"), ("", ""), ("|\n  two\n  lines", "two lines")):
            self.assertEqual(skills.read(f"---\ndescription: {written}\nlicense: MIT\n---\n```act\nhome\n```", "x").description, text)

    def test_other_code_is_not_run(self):
        s = skills.read("```\ntap A\n```\n~~~act first\nhome\n~~~\n````sh\n```act\ntap B\n```\n````\n- `{no}`: not used\n    ```act\n", "x")
        self.assertEqual(([str(line.step) for line in s.steps], s.inputs), (["home"], {}))

    def test_what_is_wrong_is_said_with_its_line(self):
        head = "---\nname: x\ndescription: y\n---\n"
        for text, parts in (
            ("just text", ["not 0"]), (head + "```act\nhome\n```\n```act\nhome\n```", ["not 2"]), ("---\nname: x\n```act\nhome\n```", ["second ---"]),
            (head + "```act\n```", ["0 steps"]), (head + "```act\n# only a remark\n```", ["0 steps"]),
            (head + "```act\nhome\nfly away\n```", ["line 7", "unknown step «fly»"]), (head + "```act\nwait 100\n```", ["line 6", "between 0 and 60"]),
            (head + "```act\ntap 7\n```", ["line 6 «tap 7»", "only valid right after it"]), (head + "```act\nname 7 Cart\n```", ["line 6"]),
            (head + "```act\ntype {start_at}\n```", ["{start_at} already has a meaning"]),
            (head + "```act\n" + "home\n" * 201 + "```", ["201 steps"]), (head + "```act\ntype " + "x" * 2000 + "\n```", ["line 6 has more than 2000"]),
            (head + "```act\nskill ../x\n```", ["«../x» cannot be the name"]),
        ):
            with self.subTest(text[-40:]), self.fails("BAD_SKILL", *parts):
                skills.read(text, "x")

    def test_nothing_can_hide_from_the_reader(self):
        """Characters that turn the direction of a text around show another step than the one that runs."""
        for c in ("\u202e", "\u2066", "\x1b", "\x00", "\x85", "\u2028", "\r", "\u3164", "\u2800", "\U000e0041"):  # the last one: an A only for programs
            with self.subTest(hex(ord(c))), self.fails("BAD_SKILL", f"U+{ord(c):04X}"):
                skill(f"tap A  # {c} ")

    def test_what_looks_like_a_remark_is_one(self):
        """A # with something invisible behind it would be the start of a word, and the rest of the line would run."""
        for sign in ("#", "#\u200b", "#\u200d", "#\ufe0f", "\u2060#", "#\u00ad", "\uff03"):
            with self.subTest(ascii(sign)):
                self.assertEqual([str(line.step) for line in skill(f'type hello  {sign} a remark; tap "Delete"').steps], ["type hello"])

    def test_no_step_is_out_of_sight(self):
        """Far to the right, or on a page that shows less than there is in the file."""
        far = " " * 150
        for steps in (f'type a{far}; tap "Delete"', f'type "a{far}"; tap "Delete"', "type a" + "\t" * 20 + ';tap "Delete"', f'{far}tap "Delete"'):
            with self.subTest(steps), self.fails("BAD_SKILL", "line 9", "column 120"):
                skill(steps)
        self.assertEqual([str(line.step) for line in skill(f'type {"a" * 150}\ntap B{far}# {far}x').steps], [f'type {"a" * 150}', "tap B"])
        block = "```act\nhome\n```\n"
        for above in ("<!--\n", "text\n   <!-- a --> <div hidden>\n\n", "<style>\n", "<?x\n", "---\nname: x\ndescription: y\n<!--\n---\n"):
            with self.subTest(above), self.fails("BAD_SKILL", "HTML"):
                skills.read(above + block, "x")
        for above in ("<!-- License: MIT -->\n", "<https://example.com>\n", "a < b, a <b\n", "```\n<!--\n```\n"):
            with self.subTest(above):
                self.assertEqual(len(skills.read(above + block + "<!-- nothing to hide here\n", "x").steps), 1)

    def test_a_remark_is_never_mistaken_for_a_part_of_the_step(self):
        for line, step, remark in (('tap "a # b"', 'tap "a # b"', ""), ("tap #1", "tap #1", ""), ("type C# is fine", "type C# is fine", ""),
                                   ("type a # b", "type a", "b"), ('tap "A"# b', 'tap "A"', "b"), ("tap A  #", "tap A", ""), ("#tap A", "", "tap A")):
            self.assertEqual(skills._cut(line), (step, remark))
        self.assertEqual(one("tap A  # then or beside; was at the top; looks like icon-../x.png or like con.png").remark, skills.Remark())
        self.assertEqual(one('tap A  # beside "was at 5,5"; beside "B"').remark, skills.Remark(beside="was at 5,5"))
        self.assertEqual(one('tap A  # then "within 9 s"').remark, skills.Remark(then=("within 9 s",)))
        self.assertEqual(one("key enter  # sends what was typed; was at 5,5").remark, skills.Remark(at=(5, 5), sends=True))
        self.assertEqual(one('tap A  # then "sends what was typed"').remark, skills.Remark(then=("sends what was typed",)))

    def test_any_text_survives_the_file(self):
        rng = random.Random(7)
        for _ in range(500):
            text = "".join(rng.choice('ab "\\#;{}()*=:|0Ωü`') for _ in range(rng.randint(1, 14)))
            found = one(f"tap {skills.written(text)}  # beside {skills.written(text)}; then {skills.written(text)} or {skills.written('x' + text)}")
            filled = skills._retell(found, str, lambda t: skills._fill(t, {}))
            self.assertEqual((filled.step.target.text, filled.remark.beside, filled.remark.then), (text, text, (text, "x" + text)))

    def test_no_file_makes_the_reader_stumble(self):
        """Whatever stands in it: a skill or a BAD_SKILL, never another error."""
        rng, pieces = random.Random(3), ["---", "\n", "```act", "```", "name: ", "tap ", '"', "#", "then ", "was at 1,", "{a}", ";", " ", "home", "\\",
                                         "- `{a}`: b", "skill x a=", "~~~"]
        good = 0
        for _ in range(1000):
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 25)))
            for t in (text, f"```act\n{text}\n```"):
                try:
                    good += bool(skills.read(t, "x").steps)
                except PhoneError as e:
                    self.assertEqual(e.code, "BAD_SKILL")
        self.assertGreater(good, 20)


class Names(Fails):
    BAD = ("", ".", "..", "../x", "..\\x", "a/b", "a\\b", "C:", "c:x", "/etc", "~", "x.", "x ", " x", "x..", "con", "aux", "nul", "com1", "lpt9", "CON",
           "Wifi", "ä", "a--b", "-a",
           "a-", "a" * 65, "a\n", "a\x00", "a:b", "a*", "%TEMP%", "$HOME", "\\\\server\\share", "x/../../y", "con.txt")

    def test_a_name_never_leaves_the_folder(self):
        for name in self.BAD:
            for use in (skills.load, lambda n: skills.save(replace(skill("home"), name=n)), lambda n: skills.read("```act\nhome\n```", n or "."),
                        lambda n: skills.read(f"---\nname: {json.dumps(n)}\n---\n```act\nhome\n```")):
                with self.subTest(repr(name)), self.fails("BAD_SKILL"):
                    use(name)
            with self.subTest(repr(name)), self.fails("NO_SKILL"):
                skills.delete(name)

    def test_a_title_becomes_a_name(self):
        for title, name in (("Wecker für Montag!", "wecker-fuer-montag"), ("  Wi-Fi -- off ", "wi-fi-off"), ("Crème brûlée №5", "creme-brulee-no5"),
                            ("x" * 63 + " y", "x" * 63)):
            self.assertEqual(skills.slug(title), name)
        for title in ("", "!!!", "日本語", "CON", "Com1"):
            with self.subTest(title), self.fails("BAD_SKILL"):
                skills.slug(title)


class Folder(Fails):
    """Own skills and those of a project, in a folder that is gone afterwards. Without those that come with MirrorHand."""
    BUNDLED = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home, self.project = self.tmp / "höme", self.tmp / "project"
        self.project.mkdir()
        bundled = mock.patch.object(skills, "BUNDLED", self.BUNDLED or self.tmp / "none")
        for patch in (bundled, mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)})):
            patch.start()
            self.addCleanup(patch.stop)
        old = Path.cwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.project)

    def put(self, name, steps="home", base=None, raw=None):
        file = (base or self.home / "skills") / name / "SKILL.md"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(raw if raw is not None else skill(steps, name).text.encode())
        return file

    def bomb(self):
        """A PNG file of 100 bytes that says it has 3,600 million pixels."""
        parts = (b"IHDR", struct.pack(">IIBBBBB", 60_000, 60_000, 8, 0, 0, 0, 0)), (b"IDAT", zlib.compress(b"")), (b"IEND", b"")
        return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(b)) + a + b + struct.pack(">I", zlib.crc32(a + b)) for a, b in parts)


class Files(Folder):
    def test_save_and_load(self):
        s = replace(skill("tap 10 100  # looks like icon-1.png\ntype ünï  # ok"), pictures={"icon-1.png": Image.new("RGB", (52, 52), (9, 8, 7))})
        saved = skills.save(s)
        self.assertEqual((saved.text, saved.steps), (s.text, s.steps))
        self.assertEqual(sorted(f.name for f in (self.home / "skills" / "flow").iterdir()), ["SKILL.md", "icon-1.png"])
        self.assertEqual(skills._picture(replace(saved.steps[0], skill=saved)).getpixel((0, 0)), (9, 8, 7))

    def test_files_from_other_editors(self):
        text = skill("home\ntap Ä").text
        for raw in (b"\xef\xbb\xbf" + text.encode(), text.replace("\n", "\r\n").encode()):
            self.put("flow", raw=raw)
            s = skills.load("flow")
            self.assertEqual([str(line.step) for line in s.steps], ["home", "tap Ä"])
            skills.save(skills.edit(s, s.text))
        self.assertIn(b"\r\n", self.put("flow", raw=raw).read_bytes())

    def test_skills_of_the_project_come_first(self):
        self.put("a")
        self.put("b")
        mine = self.put("b", "back", self.project / ".mirrorhand" / "skills")
        self.assertEqual([(s.name, str(s.steps[0].step)) for s in skills.every()], [("a", "home"), ("b", "back")])
        self.assertEqual(skills.load("b").folder, mine.parent)
        self.assertEqual(str(skills.load("b", self.tmp).steps[0].step), "home")

    def test_a_broken_skill_does_not_hide_the_others(self):
        self.put("good")
        self.put("bad", raw=b"nothing")
        self.put("latin", raw="tap Zürich".encode("latin-1"))
        self.put("huge", raw=b"x" * 100_001)
        self.put("Not A Name", raw=b"```act\nhome\n```")
        (self.home / "skills" / "empty").mkdir()
        (self.home / "skills" / "stray.txt").write_text("x")
        (self.home / "skills" / "folder" / "SKILL.md").mkdir(parents=True)
        found = {s.name: s.problem for s in skills.every()}
        self.assertEqual(sorted(found), ["Not A Name", "bad", "good", "huge", "latin"])
        self.assertEqual([n for n, p in found.items() if not p], ["good"])
        self.assertIn("UTF-8", found["latin"])
        self.assertIn("100 kB", found["huge"])
        with self.fails("BAD_SKILL", "block"):
            skills.run(next(s for s in skills.every() if s.name == "bad"), None)
        with self.fails("BAD_SKILL", "block"):
            skills.load("bad")
        skills.delete("bad")
        self.assertNotIn("bad", [s.name for s in skills.every()])

    def test_a_link_is_not_followed(self):
        secret = self.tmp / "elsewhere"
        self.put("x", base=self.tmp / "elsewhere")
        (self.home / "skills").mkdir(parents=True)
        _winapi.CreateJunction(str(secret / "x"), str(self.home / "skills" / "flow"))
        with self.fails("BAD_SKILL", "link"):
            skills.load("flow")
        self.assertIn("link", skills.every()[0].problem)
        for on_purpose in (False, True):
            with self.fails("BAD_SKILL", "link"):
                skills.save(skill("back"), on_purpose)
        with self.fails("BAD_SKILL", "cannot be the name"):
            skills.save(replace(skill("back"), name="../flow"), True)
        self.assertEqual((secret / "x" / "SKILL.md").read_text("utf-8"), skill("home", "x").text)

    def test_nothing_is_replaced_by_mistake(self):
        first = skills.save(skill("home"))
        with self.fails("SKILL_EXISTS", "«flow»"):
            skills.save(skill("back"))
        mine = skills.save(skills.edit(first, skill("apps").text))  # the one it was loaded from may change
        self.put("flow", "wait 1")  # but not if somebody else was faster
        with self.fails("SKILL_EXISTS"):
            skills.save(skills.edit(mine, skill("wait 2").text))
        self.assertEqual(str(skills.save(skill("wait 3"), replace_other=True).steps[0].step), "wait 3")
        skills.save(skills.load("flow"))

    def test_deleted_skills_can_be_brought_back(self):
        file = self.put("flow")
        (file.parent / "icon-1.png").write_bytes(b"x")
        aside = skills.delete("flow")
        self.assertEqual(skills.every(), [])
        self.assertEqual(sorted(f.name for f in aside.iterdir()), ["SKILL.md", "icon-1.png"])
        self.assertFalse(aside.is_relative_to(self.home / "skills"))
        with self.fails("NO_SKILL", "«flow»", "none yet"):
            skills.load("flow")
        with self.fails("NO_SKILL"):
            skills.delete("flow")

    def hold(self, file):
        """Another program opens the file and lets nobody else in, until its input ends."""
        code = "import sys, _winapi\nh = _winapi.CreateFile(sys.argv[1], 0x80000000, 0, 0, 3, 0, 0)\nprint('held', flush=True)\nsys.stdin.read()"
        p = subprocess.Popen([sys.executable, "-c", code, str(file)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(p.communicate)
        p.stdout.readline()
        return p

    def test_a_file_that_another_program_holds(self):
        file = self.put("flow")
        other = self.hold(file)
        threading.Timer(0.2, other.stdin.close).start()
        with mock.patch.object(store, "PATIENCE", 60):  # this PC may be busy
            self.assertEqual(len(skills.load("flow").steps), 1)  # it waits a moment
        other.wait()
        self.hold(file)
        with mock.patch.object(store, "PATIENCE", 0.1):
            with self.fails("BAD_SKILL", "cannot be read"):
                skills.load("flow")
            with self.fails("SKILL_NOT_SAVED"):
                skills.save(skill("back"), replace_other=True)
            with self.fails("SKILL_NOT_SAVED", "stays where it is"):
                skills.delete("flow")
        self.assertEqual([f.name for f in file.parent.iterdir()], ["SKILL.md"])

    def test_two_that_save_at_once_leave_one_whole_file(self):
        self.enterContext(mock.patch.object(store, "PATIENCE", 60))  # this PC may be busy
        code = ("import sys\nfrom mirrorhand import skills, store\nstore.PATIENCE = 60\n"
                "for i in range(8): skills.save(skills.read('```act\\nhome\\n```\\n' + sys.argv[1] * 90_000, 'flow'), True)")
        self.put("flow", raw=b"```act\nhome\n```\n" + b"0" * 90_000)
        writers = [subprocess.Popen([sys.executable, "-c", code, n], cwd=ROOT) for n in "12"]
        while any(w.poll() is None for w in writers):
            tail = skills.load("flow").text[16:]
            self.assertEqual((len(tail), len(set(tail))), (90_000, 1))
        self.assertEqual([w.returncode for w in writers], [0, 0])
        self.assertEqual([f.name for f in (self.home / "skills" / "flow").iterdir()], ["SKILL.md"])

    def test_pictures_from_someone_else(self):
        """Only small PNG files are opened, whatever they are called."""
        self.put("flow", "tap 10 100  # looks like icon-1.png")
        line = replace(skills.load("flow").steps[0], skill=skills.load("flow"))
        file = self.home / "skills" / "flow" / "icon-1.png"
        for write in (lambda: None, lambda: file.write_bytes(b"\x89PNG\r\n\x1a\nbroken"), lambda: file.write_bytes(self.bomb()),
                      lambda: Image.new("L", (30, 30)).save(file, "BMP"),
                      lambda: Image.new("L", (201, 30)).save(file),
                      lambda: (Image.effect_noise((99, 99), 50).save(file), file.write_bytes(file.read_bytes()[:900]))):
            write()
            with self.fails("BAD_SKILL", "icon-1.png is missing or not a small PNG"):
                skills._picture(line)
        with self.fails("BAD_SKILL"):
            skills._picture(replace(line, skill=skill("home")))  # never saved, so there is no folder
        with self.fails("BAD_SKILL", "icon-1.png is missing"):  # said before the first step
            skills.run(replace(line.skill, steps=(*skill("home").steps, line)), None)


class Inputs(Fails):
    def plan(self, steps, **given):
        return skills._plan(skill(steps), given)

    def test_all_that_is_wrong_is_said_at_once_and_before_the_start(self):
        with self.fails("BAD_INPUT", "«flow» needs a (your name), b", "has no input d, it takes: a, b, c"):
            skills._plan(skill("type {a}\ntap {b}\ntype {c}", about="- `{a}`: your name"), {"c": "x", "d": 1})
        for value in ("a\nb", "a\tb", "a\rb", "\x1b[A", "\u202e", None, ["x"], b"x"):
            with self.subTest(repr(value)), self.fails("BAD_INPUT", "a "):
                self.plan("type {a}", a=value)
        for steps in ("tap {a}", 'expect "{a}"', "open {a}", 'drag X to "{a}"', "find {a}"):
            for value in ("", " ") if "open" in steps else ("", " ", "*"):
                with self.subTest(steps), self.fails("BAD_INPUT", "leaves nothing to look for"):
                    self.plan(steps, a=value)

    def test_a_value_never_becomes_a_step_or_part_of_one(self):
        for value in ("; home", 'x"; tap "Delete', "\\", '\\"', "{b}", "{{b}}", "100 200", "7", "x nth=2", "a # b", "to down", "x on", "*", "../..",
                      "a=b c=d", "--", "{start_at}"):
            for steps, get in (("type {a}", lambda s: s.text), ("open {a}", lambda s: s.text), ('open "{a}"', lambda s: s.text),
                               ("paste {a}", lambda s: s.text), ("skill x a={a}", lambda s: s.options["a"])):
                with self.subTest(steps, value=value), mock.patch.object(skills, "load", return_value=skill("type {a}", "x")):
                    [line] = self.plan(steps, a=value)
                    self.assertEqual((line.step.name, get(line.step) if line.step.name == "open" else line.step.text),
                                     (steps.split()[0].replace("skill", "type"), value))
            for steps in ("tap {a}", 'tap "{a}"', "scroll to {a}", "set {a} on", "hold {a}", "pinch out {a}"):
                with self.subTest(steps, value=value):
                    try:
                        [line] = self.plan(steps, a=value)
                    except PhoneError as e:
                        self.assertEqual((e.code, value), ("BAD_INPUT", "*"))
                        continue
                    self.assertEqual((line.step.name, line.step.target.text, line.step.target.at, line.step.target.n),
                                     (steps.split()[0], value.replace("*", ""), None, 0))
                    self.assertEqual(line.step.text, {"scroll": "to", "set": "on", "pinch": "out"}.get(line.step.name, ""))

    def test_the_value_goes_everywhere_the_name_stands(self):
        [line] = self.plan('tap "{a} & {b}"  # beside "{a}"; then "{b}!" or "{{a}}"', a="*1", b="2*")
        self.assertEqual((line.step.target.text, line.remark.beside, line.remark.then), ("1 & 2", "1", ("2!", "{a}")))
        self.assertEqual(self.plan("type {{a}} {a}", a=5)[0].step.text, "{a} 5")
        self.assertEqual(str(self.plan("type {a}", a="secret")[0].step), "type {a}")  # what others get to see of it
        self.assertEqual(self.plan("type {a}", a="")[0].step.text, "")


class Together(Folder):
    """Skills that use other skills."""

    def plan(self, name, /, **given):
        return [(line.skill.name, line.step.text or str(line.step)) for line in skills._plan(skills.load(name), given)]

    def test_steps_and_inputs_of_the_other_skill(self):
        self.put("outer", 'home\nskill inner who="{name}!" n=5\nback')
        self.put("inner", "type {who} {n}")
        self.assertEqual(self.plan("outer", name="Kim; home"), [("outer", "home"), ("inner", "Kim; home! 5"), ("outer", "back")])

    def test_what_is_wrong_in_it_is_said_before_the_start(self):
        for steps, code, part in (("skill inner", "BAD_INPUT", "«inner» needs who"), ("skill inner who=x start_at=2", "BAD_INPUT", "no input start_at"),
                                  ("skill nobody", "NO_SKILL", "inner, outer")):
            self.put("inner", "type {who}")
            self.put("outer", steps)
            with self.subTest(steps), self.fails(code, part):
                self.plan("outer")

    def test_no_skill_starts_itself(self):
        self.put("a", "home\nskill b")
        self.put("b", "skill a")
        with self.fails("BAD_SKILL", "a > b > a"):
            self.plan("a")
        self.put("me", "skill me")
        with self.fails("BAD_SKILL", "me > me"):
            self.plan("me")

    def test_small_skills_cannot_add_up_to_something_endless(self):
        for i in range(30):
            self.put(f"s{i}", f"skill s{i + 1}\nskill s{i + 1}" if i < 9 else f"skill s{i + 1}")
        self.put("s30")
        with self.fails("BAD_SKILL", "too deep"):
            self.plan("s0")
        self.put("s9")
        start = time.process_time()
        with self.fails("BAD_SKILL", "more than 200 steps"):
            self.plan("s0")
        self.assertLess(time.process_time() - start, 5)

    def test_a_project_cannot_slip_its_own_into_those_of_the_person(self):
        self.put("outer", "skill inner")
        self.put("inner", "type mine")
        self.put("inner", "type theirs", self.project / ".mirrorhand" / "skills")
        self.assertEqual(self.plan("outer"), [("inner", "mine")])
        self.put("other", "skill inner\nskill outer", self.project / ".mirrorhand" / "skills")
        self.assertEqual(self.plan("other"), [("inner", "theirs"), ("inner", "mine")])


def seen(*texts, height=1080):
    """A screen with these texts, one below the other."""
    return Screen(tuple(Element("text", 100, 100 + 40 * i, 80, 18, t) for i, t in enumerate(texts)), height)


class SameText(unittest.TestCase):
    def test_what_counts_as_the_same(self):
        for a, b in (("Wi-Fi", "Wl-Fl"), ("Wi-Fi", "WI-FI >"), ("Wi-Fi", "Wi-Fi: Home >"), ("Café", "Cafe"), ("Öffnen", "Offnen"), ("Back", "< Back"),
                     ("Hello", "HeIIo"),
                     ("50 items", "5O items"), ("Line 1", "Line l"), ("Size 0", "Size O"), ("* new messages", "12 new messages"),
                     ("Page * of *", "Page 3 of 9"),
                     ("Kim*", "Kim Meier"), ("-5 °C", "−5 °C"), ("1,5", "1.5"), ("👍", "👍"), ("設定", "設定")):
            with self.subTest(a, other=b):
                self.assertTrue(skills.says(a, b))

    def test_what_does_not(self):
        for a, b in (("Wi-Fi", "Wi-Fi Calling"), ("Delete", "Delete All"), ("Allow", "Don't Allow"), ("On", "Online"), ("1.5", "15"), ("5", "-5"),
                     ("10", "100"), ("3 GB", "8 GB"),
                     ("Gate B", "Gate 8"), ("Row 5", "Row S"), ("$5", "€5"), ("C", "C++"), ("C", "C#"), ("08:15", "08:45"), ("*", "anything"),
                     ("* *", "any thing"), ("👍", "👎"),
                     ("A * C", "A B"), ("ab*ba", "aba"), ("", "x"), ("設定", "設定を開く"), ("Size L", "Size I")):
            with self.subTest(a, other=b):
                self.assertFalse(skills.says(a, b))

    def test_what_may_stand_in_for_a_missing_text(self):
        for a, b, near, anywhere in (
            ("3 new messages", "5 new messages", True, True), ("1 new message", "12 new messages", True, True),
            ("3 neue Nachrichten", "1 neue Nachricht", True, True),
            ("Cart (3)", "Cart (12)", True, False), ("Software Update Available", "Software Upd…", True, True),
            ("Long title of a no...", "Long title of a note", True, True),
            ("Bluetooth", "Bluefooth", True, True), ("Save", "Sove", False, False), ("Send", "Senb", False, False), ("Music", "Musio", True, False),
            ("App 0", "App C", False, False),
            ("3 new messages", "3 new members", False, False), ("3 GB", "8 GB", False, False), ("10 min", "30 min", False, False),
            ("22 December 2026", "23 December 2026", False, False),
            ("Room 3", "Room 5", False, False), ("2 adults", "3 adults", False, False), ("Kim", "Tim", False, False), ("Ab…", "Absent", False, False),
            ("Delete", "Delete All", False, False),
        ):
            with self.subTest(a, other=b):
                self.assertEqual((skills._resembles(a, b, near=True), skills._resembles(a, b)), (near, anywhere))

    def test_whether_a_text_is_on_the_screen(self):
        screen = seen("Do you really want to", "delete «Trip to Rome»?", "3 items", "Networks", "Wi-Fi設定を開く", "Today: 10:30", "👍 4")
        for want in ("really want to delete", "Trip to Rome", "3 items", "Networks", "networks", "設定", "Trip * Rome", "10:30", "👍", "Nefworks"):
            with self.subTest(want):
                self.assertTrue(skills.there(want, screen))
        for want in ("Work", "Net", "4 items", "want delete", "10:31", "Trip * Paris", "👎", "really want to keep", "定を閉"):
            with self.subTest(want):
                self.assertFalse(skills.there(want, screen))
        for want, found in (("8 items", True), ("12:45", True), ("8 things", False), ("Item 5", False)):
            self.assertEqual(skills.there(want, screen, count=False), found, want)

    def test_no_text_takes_forever(self):
        page = seen(*["ab (12) … l1I| " * 5] * 60)
        start = time.process_time()  # what else runs on this PC does not count
        for want in ("*" * 20_000, "a*" * 10_000 + "c", "ab " * 30_000, '"' * 50_000, "(1" * 20_000, "9" * 50_000, " " * 50_000 + "x", "1 " * 20_000,
                     "<" * 50_000 + "x"):
            skills.there(want, page)
            skills.there(want, page, count=False)
            skills._resembles(want, page.elements[0].text, near=True)
            skills.clean(want)
        self.assertLess(time.process_time() - start, 5)


class Landmarks(unittest.TestCase):
    def test_what_is_new_and_stays(self):
        before = seen("Settings", "Wi-Fi", "Bluetooth")
        after = Screen((Element("text", 60, 30, 40, 16, "9:41"), Element("text", 250, 81, 60, 21, "Wi-Fi"), Element("icon", 49, 81, 44, 44, "back"),
                        Element("text", 105, 180, 114, 18, "My Networks"), Element("text", 100, 240, 100, 18, "Room 12"),
                        Element("text", 90, 300, 80, 18, "Office: 3 bars"), Element("text", 100, 270, 100, 18, "kim@example.com"),
                        Element("text", 90, 360, 80, 18, "OK"), Element("button", 250, 900, 200, 50, "Join * Network >")), 1080)
        self.assertEqual(skills.landmarks(before, after), ("Join Network", "My Networks"))
        self.assertEqual(skills.landmarks(before, after, avoid=("join network", "my networks")), ("Office",))
        self.assertEqual(skills.landmarks(None, after)[0], "Wi-Fi")
        self.assertEqual(skills.landmarks(before, seen("1", "22:15", "Settings")), ())
        self.assertEqual(skills.landmarks(before, Screen((), 1080)), ())

    def test_they_are_there_in_the_next_run(self):
        """What landmarks() finds, there() must find again, whatever the text looks like."""
        rng = random.Random(5)
        for _ in range(300):
            after = seen(*("".join(rng.choice("abIl1 0-:.*…>«é") for _ in range(rng.randint(3, 12))) for _ in range(4)))
            for text in skills.landmarks(seen("x"), after):
                self.assertTrue(skills.there(skills.parse(f"expect {skills.written(text)}")[0].text, after, count=False), (text, after.texts()))


if __name__ == "__main__":
    unittest.main()
