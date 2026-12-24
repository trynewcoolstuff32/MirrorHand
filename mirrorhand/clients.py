# SPDX-License-Identifier: FSL-1.1-MIT
"""Enters MirrorHand as an MCP server in the settings of the AI programs on this PC, and takes it out again.

    clients(command)             # which programs there are, which are connected, what the person has to do afterwards
    connect("codex", command)    # command: own_command(), such as [r"C:\\...\\python.exe", "-m", "mirrorhand.mcp"]
    disconnect("codex")          # with a program as second argument only the entries that start this one

The settings belong to the person and to other programs. Only the own entry changes, everything else keeps every character. A file
that is damaged, in use or written in an unusual way stays as it is. Files, sources and reasons: docs/CLIENTS.md, docs/adr/0023.
"""

import _winapi
import codecs
import contextlib
import json
import os
import re
import secrets
import sys
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from mirrorhand import store
from mirrorhand.model import PhoneError

NAME = "mirrorhand"
SERVER = ["-m", "mirrorhand.mcp"]  # what the bundled Python starts
SCRIPT = [str(Path(__file__).resolve().parents[1] / "mcp_server.py")]  # what any other one starts, when MirrorHand runs from its source
UNUSUAL = "written in a way that MirrorHand cannot change safely"
OURS = re.compile(r"\bmirrorhand[./\\]+mcp\b|\bmcp_server\.py\b")  # in the command of an entry; the second one is from version 1
ABANDONED = 10  # s; after that, Claude Code takes over a lock that nobody has refreshed (measured with 2.1.354)
PATIENCE = 12  # s; longer than that, so that a lock left behind by a crash is not in the way
_one_by_one = threading.Lock()  # for a double click: the second one would take the copy of the first one away


@dataclass(frozen=True)
class _Client:
    name: str
    files: dict[Path, tuple[Path, ...]]  # settings file -> it is in use if one of these exists. Several can be in use
    restart: tuple[str, str]  # how the program notices the change, in English and German
    note: tuple[str, str] | None = None
    extra: dict = field(default_factory=dict)  # what the entry needs besides command and args
    skills: Path | None = None  # where it looks for skills of the person
    lock: bool = False


def _known():
    """All programs with their places. Where these come from, with date: docs/adr/0023."""
    home, moved = Path.home(), os.environ.get("CLAUDE_CONFIG_DIR")
    roaming, local, claude, codex, copilot = (Path(os.environ.get(variable) or home / folder) for variable, folder in (
        ("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local"),
        ("CLAUDE_CONFIG_DIR", ".claude"), ("CODEX_HOME", ".codex"), ("COPILOT_HOME", ".copilot")))
    older, claude_json = claude / ".config.json", (claude if moved else home) / ".claude.json"
    desktop = [roaming / "Claude", local / "Claude-3p"]
    for package in ("Claude_pzs8sxrjxfjjc", "AnthropicPBC.Claude_fnn82j28hfe8t"):  # Windows or the app itself moves the folder of a Store app
        desktop += [local / "Packages" / package / "LocalCache" / "Roaming" / "Claude", local / "Claude-Data" / package]
    minutes = {"tool_timeout_sec": 180}  # Codex gives up after 60 s, a long call takes up to 3 minutes
    return {
        "claude-code": _Client(
            "Claude Code", {older if older.exists() else claude_json: (claude, claude_json)},
            ("Start a new session. One that is already open does not notice.", "Eine neue Sitzung beginnen. Eine offene bemerkt nichts davon."),
            skills=claude / "skills", lock=True),
        "claude-desktop": _Client(
            "Claude Desktop", {(file := folder / "claude_desktop_config.json"): (file, folder / "Local State") for folder in desktop},
            ("Quit Claude completely: right-click its icon next to the clock, then Quit. Start it again.",
             "Claude ganz beenden: Rechtsklick auf das Symbol neben der Uhr, dann Beenden. Neu starten."),
            ("If the entry is gone after a start of Claude: quit Claude, connect again, start Claude.",
             "Fehlt der Eintrag nach einem Start von Claude: Claude beenden, nochmals verbinden, Claude starten.")),
        "codex": _Client(
            "Codex", {codex / "config.toml": (codex,)},
            ("Start Codex again. In an editor, reload the window.", "Codex neu starten. In einem Editor das Fenster neu laden."),
            extra=minutes, skills=home / ".agents" / "skills"),
        "chatgpt": _Client(
            "ChatGPT", {codex / "config.toml": (local / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0",)},
            ("Quit ChatGPT completely and start it again.", "ChatGPT ganz beenden und neu starten."),
            ("The ChatGPT app shares its settings with Codex: both are connected or neither. ChatGPT Classic and the website cannot use "
             "programs on this PC.",
             "Die ChatGPT-App teilt ihre Einstellungen mit Codex: Beide sind verbunden oder keines. ChatGPT Classic und die Website können "
             "keine Programme auf diesem PC nutzen."),
            extra=minutes, skills=home / ".agents" / "skills"),
        "vscode": _Client(
            "VS Code (GitHub Copilot)", {copilot / "mcp-config.json": (home / ".vscode", copilot)},
            ("Start a new chat. If MirrorHand is missing there, reload the window.",
             "Einen neuen Chat beginnen. Fehlt MirrorHand dort, das Fenster neu laden."),
            ("Needs VS Code 1.143 or newer. GitHub Copilot on the command line uses the same settings.",
             "Braucht VS Code 1.143 oder neuer. GitHub Copilot in der Befehlszeile nutzt dieselben Einstellungen."),
            extra={"type": "stdio", "tools": ["*"], "timeout": 180_000}),  # without tools there are none, without timeout it gives up after 30 s
        "cursor": _Client(
            "Grok Build (Cursor)", {home / ".cursor" / "mcp.json": (home / ".cursor",)}, ("Start the app again.", "Die App neu starten."),
            ("Cursor has been called Grok Build since 30 November 2026.", "Cursor heisst seit dem 30. November 2026 Grok Build."),
            extra={"type": "stdio"}),
        "windsurf": _Client(
            "Devin Desktop (Windsurf)", {roaming / "devin" / "mcp_config.json": (roaming / "devin",),
                                         home / ".codeium" / "windsurf" / "mcp_config.json": (home / ".codeium" / "windsurf",)},
            ("Start the app again.", "Die App neu starten."),
            ("Windsurf has been called Devin Desktop since 2 June 2026.", "Windsurf heisst seit dem 2. Juni 2026 Devin Desktop.")),
        "antigravity": _Client(
            "Antigravity", {home / ".gemini" / "config" / "mcp_config.json": tuple(home / ".gemini" / n for n in ("config", "antigravity", "antigravity-cli"))},
            ("Start Antigravity again. On the command line, /mcp is enough.", "Antigravity neu starten. In der Befehlszeile genügt /mcp.")),
        "gemini": _Client(
            "Gemini CLI", {(file := home / ".gemini" / "settings.json"): (file,)}, ("Start Gemini CLI again.", "Gemini CLI neu starten."),
            ("For private Google accounts, Antigravity replaced Gemini CLI on 18 June 2026.",
             "Für private Google-Konten hat Antigravity am 18. Juni 2026 Gemini CLI abgelöst.")),
        "kiro": _Client(
            "Kiro", {home / ".kiro" / "settings" / "mcp.json": (home / ".kiro",)},
            ("Nothing to do: Kiro notices it by itself.", "Nichts zu tun: Kiro bemerkt es von selbst.")),
        "lmstudio": _Client(
            "LM Studio", {home / ".lmstudio" / "mcp.json": (home / ".lmstudio",)}, ("Start LM Studio again.", "LM Studio neu starten.")),
    }


def own_command():
    """How an AI program starts the MCP server of this MirrorHand. It does that in the folder of the project it works in, where an ordinary Python
    with -m would look for modules first. With a script it looks in the folder of the script instead, and the bundled one knows its own only."""
    return [sys.executable, *(SERVER if _is_bundled(Path(sys.executable)) else SCRIPT)]


def _is_bundled(program):
    return bool([*program.parent.glob("python*._pth")])


def clients(command=None):
    """All known programs, as dicts for the API.

    installed: it has been started on this PC. connected: MirrorHand is entered wherever this program looks. outdated: an entry of ours
    has another path, lacks something or is switched off, and connect() puts it right. Without command, only a missing program counts.
    skills: None if share_skills() does not know this program. problem: an error code with its explanation, or empty.
    """
    return [_public(id, client, list(command or ())) for id, client in _known().items()]


def connect(id, command):
    """Enters MirrorHand, or puts an older entry right. Returns the program like clients().

    The AI program will start this command with the rights of the person. So it comes from MirrorHand itself, never from a request.
    """
    command, client = list(command), _client(id)
    program = Path(*command[:1])
    if not (program.is_absolute() and program.is_file() and command[1:] in (SERVER, SCRIPT)):
        raise ValueError(f"the command has to be the full path of a Python that exists, then {' '.join(SERVER)} or {SCRIPT[0]}")
    if command[1:] == SERVER and not _is_bundled(program):
        raise ValueError(f"AI programs start it in the folder of the project, and this Python would run modules from there: let it start {SCRIPT[0]}")
    for file in _installed(client):
        _change(client, file, command)
    return _public(id, client, command)


def disconnect(id, program=None):
    """Takes MirrorHand out. If nobody else has changed the file since connect(), it is the old one again, byte for byte.

    program: only the entries that start this one. Those of another MirrorHand on this PC stay.
    """
    client = _client(id)
    for file in _files(client):
        _change(client, file, program=program)
    return _public(id, client, [])


def tidy():
    """Deletes the copies of settings in which MirrorHand is no longer entered, such as when the person has thrown the entry away by hand."""
    needed = {_copy(file) for client in _known().values() for file in _files(client) if _has_us(file)}
    for copy in (store.home() / "backup").glob("*"):
        if copy not in needed:
            copy.unlink()


def connect_all(command):
    """Connects all installed programs. One that fails does not stop the others; its problem says why."""
    failed = {}
    for entry in clients(command):
        if entry["installed"]:
            try:
                connect(entry["id"], command)
            except PhoneError as e:
                failed[entry["id"]] = str(e)
    return [entry | {"problem": failed.get(entry["id"], entry["problem"])} for entry in clients(command)]


def share_skills(id, on=True):
    """Lets the program use the skills of MirrorHand: a link for each one in its own folder. on=False takes the links away.

    Only for a click of the person. Call it again when skills come or go. Returns the names that another skill has there already.
    """
    client = _client(id)
    if not client.skills:
        raise PhoneError("NOT_AVAILABLE", f"{client.name} gets no skills from MirrorHand")
    skills = {file.parent.name for file in _skills().glob("*/SKILL.md")} if on and _installed(client) else set()
    taken = []
    with _one_by_one, _in_words(client.skills):
        linked = _links(client.skills)
        for name in linked - skills:
            os.rmdir(client.skills / name)  # the link, not what it leads to
        for name in sorted(skills - linked):
            if os.path.lexists(client.skills / name):
                taken.append(name)
            else:
                client.skills.mkdir(parents=True, exist_ok=True)
                _winapi.CreateJunction(str(_skills() / name), str(client.skills / name))  # other links need an administrator
    return taken


def _skills():
    return (store.home() / "skills").absolute()


def _links(folder):
    """Names of the links there that lead to a skill of MirrorHand, even if that is gone."""
    with contextlib.suppress(OSError):  # usually there is no such folder yet
        return {p.name for p in folder.iterdir() if p.is_junction() and Path(os.readlink(p).removeprefix("\\\\?\\")).parent == _skills()}
    return set()


def _client(id):
    client = _known().get(id)
    if not client:
        raise PhoneError("NO_CLIENT", "no AI program with this id")
    return client


def _files(client):
    return [file for file, signs in client.files.items() if any(sign.exists() for sign in signs)]


def _installed(client):
    files = _files(client)
    if not files:
        raise PhoneError("AI_NOT_INSTALLED", f"{client.name}: install it and start it once")
    return files


def _public(id, client, command):
    files, connected, outdated, problem = _files(client), True, False, ""
    for file in files:
        try:
            with _in_words(file):
                form = _form(file)
                data = _parse(form, (_bytes(file) or b"").decode("utf-8-sig"))
                own = _own(data, form)
                _free(data, form, own)
        except PhoneError as e:
            connected, problem = False, str(e)
            continue
        connected = connected and (form.table, NAME) in own
        for entry in (_get(data, place) for place in own):
            outdated = outdated or bool(_lacks(entry, client, command)) or not (command or Path(str(entry.get("command"))).is_file())
    return {"id": id, "name": client.name, "installed": bool(files), "connected": bool(files) and connected, "outdated": outdated,
            "problem": problem, "files": [str(file) for file in files], "skills": bool(_links(client.skills)) if client.skills else None,
            "restart": _both(client.restart), "note": client.note and _both(client.note)}


def _both(texts):
    return dict(zip(("en", "de"), texts, strict=True))


# What the settings say about us


def _parse(form, text):
    data = form.read(text)
    if not isinstance(data, dict) or not isinstance(data.get(form.table, {}), dict):
        raise ValueError(f"{form.table} is not a table of servers")
    return data


def _has_us(file):
    """Yes also if nobody can read the settings: then their copy may be the last good version."""
    form = _form(file)
    try:
        return bool(_own(_parse(form, (_bytes(file) or b"").decode("utf-8-sig")), form))
    except (OSError, ValueError):
        return True


def _get(data, path):
    for name in path:
        data = data.get(name) if isinstance(data, dict) else None
    return data


def _own(data, form, program=None):
    """The paths of our entries, or of those that start this program. Claude Code can have one for a single folder too: claude mcp add makes such
    a one, and there it wins."""
    projects = data.get("projects")
    places = [(form.table, NAME), *(("projects", folder, form.table, NAME) for folder in (projects if isinstance(projects, dict) else ()))]
    entries = [(place, _get(data, place)) for place in places]
    starts = [(place, str([entry.get("command"), entry.get("args")])) for place, entry in entries if isinstance(entry, dict)]
    return [place for place, start in starts if OURS.search(start)
            and (not program or os.path.normcase(program) in os.path.normcase(start).replace("\\\\", "\\"))]


def _free(data, form, own):
    """The name must not belong to a server of somebody else."""
    if (form.table, NAME) not in own and _get(data, (form.table, NAME)) is not None:
        raise PhoneError("NAME_TAKEN", f"the settings already have another server with the name {NAME}")


def _lacks(entry, client, command):
    """What has to be set in an entry of ours. Everything else in it is up to the person."""
    right = {"command": command[0], "args": command[1:]} if command else {}
    right |= {key: value for key, value in client.extra.items() if key not in entry}
    right |= {key: on for key, on in (("enabled", True), ("disabled", False)) if entry.get(key, on) != on}
    return {key: value for key, value in right.items() if entry.get(key) != value}


def _rest(text, form, program=None):
    """The settings without us."""
    data = form.read(text)
    for *place, name in _own(data, form, program):
        del _get(data, place)[name]
    if not data.get(form.table, True):
        del data[form.table]
    return data


def _joined(text, form, client, command):
    """The text of the settings with us."""
    data = _parse(form, text)
    own, main = _own(data, form), (form.table, NAME)
    _free(data, form, own)
    new = text if main in own else form.put(text, main, {"command": command[0], "args": command[1:]} | client.extra)
    for place in own:
        for key, value in _lacks(_get(data, place), client, command).items():
            new = form.put(new, (*place, key), value)
    _checked(text, new, form)
    return new


def _parted(text, form, before, program=None):
    """The text of the settings without us. before: what the file was like without us, if that is known."""
    data, new = _parse(form, text), text
    for place in _own(data, form, program):
        new = form.cut(new, place)
    if before is not None and form.table not in form.read(before) and form.read(new).get(form.table) == {}:
        new = form.cut(new, (form.table,))
    after = _checked(text, new, form, program)
    if _own(after, form, program):
        raise ValueError(UNUSUAL)
    if before is not None and after == form.read(before) and _dense(new) == _dense(before):
        return before  # only line ends and spaces are different, and those are from us
    return new


def _checked(old, new, form, program=None):
    """What the new text says. The last safety net: it must be readable, and nothing but our entry may be different."""
    with contextlib.suppress(ValueError):
        if _rest(old, form, program) == _rest(new, form, program):
            return _parse(form, new)
    raise ValueError(UNUSUAL)


def _dense(text):
    return "".join(text.split()) or "{}"


# Two ways to write settings. Each one can read a text, put a value into it and cut an entry out of it


def _form(file):
    return _Toml if file.suffix == ".toml" else _Json


def _dump(value, unit=None, margin=""):
    return json.dumps(value, ensure_ascii=False, indent=unit).replace("\n", margin)


def _line(text):
    return "\r\n" if "\r\n" in text else "\n"


class _Json:
    """JSON, also with comments and with a comma behind the last value."""

    table = "mcpServers"
    _quoted = r'"(?:[^"\\]++|\\.)*+"'
    _comment = re.compile(_quoted + r"|//[^\n]*|/\*.*?\*/", re.S)
    _needless = re.compile(_quoted + r"|,(?=\s*[}\]])", re.S)

    @classmethod
    def read(cls, text):
        plain = cls._plain(text)
        return json.loads(plain) if plain.strip() else {}

    @classmethod
    def put(cls, text, path, value):
        """What is missing on the way to the value is created, behind everything else."""
        if not cls._plain(text).strip():
            text += "{}\n"
        plain, line, way = cls._plain(text), _line(text), list(path)
        unit = (re.search(r"\n([ \t]+)\S", plain) or ("", "  "))[1]
        at = cls._skip(plain, 0)
        members, close = cls._members(plain, at)
        while way[0] in members:
            _, at, end = members[way.pop(0)]
            if not way:
                return text[:at] + _dump(value, unit if "\n" in text[at:end] else None, line + cls._margin(text, at)) + text[end:]
            members, close = cls._members(plain, at)
        for name in reversed(way[1:]):
            value = {name: value}
        flat = bool(members) and "\n" not in text[at:close]
        last = max((end for _, _, end in members.values()), default=at + 1)
        margin = line + (cls._margin(text, max(begin for begin, _, _ in members.values())) if members else cls._margin(text, at) + unit)
        gap, comma = text[last:close], "," in cls._blank(cls._comment, text)[last:close]
        notes = gap.rstrip()  # comments behind the last member stay there
        member = f"{_dump(way[0])}: {_dump(value, None if flat else unit, margin)}"
        return "".join((text[:last], "," * (bool(members) and not comma), notes, " " if flat else margin, member, "," * comma,
                        gap[len(notes):] if members else line + cls._margin(text, at), text[close:]))

    @classmethod
    def cut(cls, text, path):
        """Takes one comma along. Comments around the entry stay."""
        plain, bare = cls._plain(text), cls._blank(cls._comment, text)
        at = cls._skip(plain, 0)
        for name in path[:-1]:
            at = cls._members(plain, at)[0][name][1]
        begin, _, end = cls._members(plain, at)[0][path[-1]]
        behind = cls._skip(bare, end)
        comma = behind if bare[behind] == "," else bare.rfind(",", at, begin)
        if comma > 0:
            text = text[:comma] + text[comma + 1:]
            begin, end = begin - (comma < begin), end - (comma < begin)
        then = re.compile(r"[ \t]*").match(text, end).end()
        if text[then] in "\r\n":
            text = text[:begin].rstrip() + text[end:]
        elif text[then] == "}":
            text = text[:begin].rstrip(" \t") + text[end:]
        else:  # another entry or a comment in the same line
            text = text[:begin] + text[then:]
        return text[:at] + re.sub(r"\A\{\s+\}", "{}", text[at:])

    @staticmethod
    def _blank(pattern, text):
        """Whatever the pattern finds outside of strings turns into spaces. All positions stay the same."""
        return pattern.sub(lambda m: m[0] if m[0][0] == '"' else re.sub(r"[^\r\n]", " ", m[0]), text)

    @classmethod
    def _plain(cls, text):
        """The same text as strict JSON."""
        try:
            json.loads(text)
            return text  # as most programs write it, and large settings take a tenth of the time this way
        except ValueError:
            return cls._blank(cls._needless, cls._blank(cls._comment, text))

    @staticmethod
    def _skip(plain, at):
        return re.compile(r"\s*").match(plain, at).end()

    @staticmethod
    def _margin(text, at):
        """The spaces at the start of this line."""
        return re.compile(r"[ \t]*").match(text, text.rfind("\n", 0, at) + 1)[0]

    @classmethod
    def _members(cls, plain, at):
        """The object that opens at this position: name -> (begin of the name, begin of the value, end), and where it closes."""
        decode, found = json.JSONDecoder().raw_decode, {}
        at = cls._skip(plain, at + 1)
        while plain[at] != "}":
            name, end = decode(plain, at)
            value = cls._skip(plain, cls._skip(plain, end) + 1)
            _, end = decode(plain, value)
            found[name] = at, value, end
            at = cls._skip(plain, end)
            if plain[at] == ",":
                at = cls._skip(plain, at + 1)
        return found, at


class _Toml:
    """TOML, as Codex uses it. An entry is a table of its own, with other tables below it."""

    table = "mcp_servers"
    read = staticmethod(tomllib.loads)
    _token = re.compile(r'"""(?:[^\\]|\\.)*?"{3,5}|' r"'''.*?'{3,5}|" r'"(?:[^"\\\n]|\\.)*+"|' r"'[^'\n]*'|#[^\n]*|[][{}\n]", re.S)

    @classmethod
    def put(cls, text, path, value):
        line = _line(text)
        if isinstance(value, dict):  # a new table at the end is in nobody's way
            text += "" if not text or text.endswith("\n") else line
            text += line if text.strip() and not text.endswith(line * 2) else ""
            return text + line.join([f"[{'.'.join(path)}]", *(f"{key} = {_dump(v)}" for key, v in value.items()), ""])
        head = None
        for begin, stop, end, table, names in cls._statements(text):
            if table == path[:-1] and names == ():
                head = end
            elif table == path[:-1] and path[-1] in (names or ()):
                old = text[begin:stop]
                return text[:begin] + re.match(r"[^=]*=[ \t]*", old)[0] + _dump(value) + old[len(old.rstrip()):] + text[stop:]
        if head is None:
            raise ValueError(UNUSUAL)
        return text[:head] + f"{path[-1]} = {_dump(value)}{line}" + text[head:]

    @classmethod
    def cut(cls, text, path):
        kept = waiting = ""
        for begin, _, end, table, names in cls._statements(text):
            if table[:len(path)] != path:
                kept, waiting = kept + waiting + text[begin:end], ""
            else:  # empty lines and comments belong to the entry only if more of it follows
                waiting = waiting + text[begin:end] if names is None else ""
        return kept + waiting

    @classmethod
    def _statements(cls, text):
        """Everything in the file: (begin, end without a comment behind it, end, table, names). Names: () for the head of a table, None for empty lines."""
        table, depth, begin, stop = (), 0, 0, None
        for token in cls._token.finditer(text + "\n"):
            depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(token[0], 0)
            if depth or token[0][0] not in "#\n":
                continue
            if token[0] != "\n":
                stop = token.start()
                continue
            content = tomllib.loads(text[begin:token.end()])
            names = tuple(content) or None
            if text[begin:token.end()].lstrip().startswith("["):
                table, names = tuple(cls._names(content)), ()
            yield begin, token.start() if stop is None else stop, token.end(), table, names
            begin, stop = token.end(), None

    @staticmethod
    def _names(content):
        while content:
            if isinstance(content, list):  # [[name]]
                content = content[0]
                continue
            (name, content), = content.items()
            yield name


# Files that others write too


def _bytes(file):
    """None if there is no such file. One that is only busy is worth waiting for."""
    try:
        return store._patiently(file.read_bytes)
    except FileNotFoundError:
        return None


def _copy(file):
    """Where the settings from before our first change are."""
    return store.home() / "backup" / re.sub(r"[:\\/]+", "+", str(file))


def _before(copy, form):
    """The text of the copy, None if there is none or somebody has damaged it."""
    with contextlib.suppress(OSError, ValueError):
        text = copy.read_bytes().decode("utf-8-sig")
        form.read(text)
        return text
    return None


def _change(client, file, command=None, program=None):
    """Enters us with this command, or takes us out without one, if program is given only where it starts that. Begins again if somebody else has
    changed the file meanwhile."""
    form, kept, end = _form(file), _copy(file), time.monotonic() + PATIENCE
    with _one_by_one, _in_words(file), _locked(file) if client.lock else contextlib.nullcontext():
        while True:
            raw = _bytes(file)
            text = (raw or b"").decode("utf-8-sig")
            new = _joined(text, form, client, command) if command else _parted(text, form, _before(kept, form), program)
            mark = codecs.BOM_UTF8 if raw and raw.startswith(codecs.BOM_UTF8) else b""
            first = command and not (kept.exists() and _own(form.read(text), form))
            if new == text or _replace(file.resolve(), raw, mark + new.encode(), kept if first else None):
                break
            if time.monotonic() > end:
                raise PhoneError("SETTINGS_BUSY", f"{file} keeps changing")
        if not command and not (program and _has_us(file)):  # the settings of others do not stay with us longer than we are in them
            store._patiently(lambda: kept.unlink(missing_ok=True))


def _replace(file, old, new, kept):
    """Puts the new content in place in one go, or takes the file away if it is empty. False if the old content is no longer there.

    kept: where a copy of the old content goes, or None. It stays only if the new content is in place.
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh, done = file.with_name(f"{file.name}.{secrets.token_hex(4)}.new"), False

    def place():  # Windows refuses while anybody has the file open, so nobody who is just writing it loses the text
        if _bytes(file) != old:
            return False
        if new:
            os.replace(fresh, file)
        else:
            file.unlink()
        return True

    try:
        if kept:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(old or b"")
        with fresh.open("xb") as out:
            out.write(new)
            out.flush()
            os.fsync(out.fileno())  # otherwise a power cut can leave the new name with nothing behind it
        done = store._patiently(place)
        return done
    finally:
        fresh.unlink(missing_ok=True)
        if kept and not done:
            kept.unlink(missing_ok=True)


@contextlib.contextmanager
def _locked(file):
    """The lock of Claude Code itself, a folder next to its settings. Its open sessions write them every few seconds."""
    lock, end = file.with_name(file.name + ".lock"), time.monotonic() + PATIENCE
    while True:
        try:
            lock.mkdir()
            break
        except (FileExistsError, PermissionError):  # the second while Windows is still removing it
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > ABANDONED:
                    lock.rmdir()
            if time.monotonic() > end:
                raise PhoneError("SETTINGS_BUSY", f"{file} is locked by Claude Code") from None
            time.sleep(0.005)
    taken = time.monotonic()
    try:
        yield
    finally:
        if time.monotonic() - taken < ABANDONED:  # on a busy PC it can take longer, and then the lock may be somebody else's
            with contextlib.suppress(OSError):
                lock.rmdir()


@contextlib.contextmanager
def _in_words(file):
    """Turns what can go wrong with a file into an error code. Nothing has changed then."""
    try:
        yield
    except (ValueError, RecursionError) as e:
        raise PhoneError("SETTINGS_DAMAGED", f"{file}: {e}") from None
    except OSError as e:
        raise PhoneError("SETTINGS_BUSY", f"{file}: {e}") from None
