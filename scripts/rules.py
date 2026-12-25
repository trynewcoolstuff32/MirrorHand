# SPDX-License-Identifier: FSL-1.1-MIT
"""Project rules as checks: architecture, privacy, documentation, prose, coverage.

Usage: rules.py [coverage.json]   Prints one line per violation; exit code 1 if there is any.
Every rule is a function that takes the project folder and returns a list of violations.
"""

import ast
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 1500
MAX_WORDS = 45  # per sentence
COMPLEX = 0

PACKAGE = "mirrorhand"
# Nothing leaves the PC and the own network: these modules would allow it.
NETWORK = {"urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "websockets", "telnetlib"}
# Which file may use what. Everything else is forbidden there.
ONLY_IN = {
    "socket": {f"mirrorhand/{name}.py" for name in ("link", "api", "share", "site", "doctor", "airplay", "bridge", "helper", "connect", "rfcomm")},
    "http": {f"mirrorhand/{name}.py" for name in ("api", "share", "site", "helper")},  # this PC and the own iPhone only
    "winrt.windows.devices.bluetooth": {f"mirrorhand/{name}.py" for name in ("bluetooth", "gatt", "doctor")},
    "winrt.windows.media.ocr": {"mirrorhand/ocr.py"},
}
# A module may import only these modules of the project. Those of the package are named without it.
LAYERS = {
    "mcp_server.py": {"mcp"},
    # Basis: words, files, keys, the step language
    "mirrorhand/__init__.py": set(),
    "mirrorhand/model.py": {"steps"},  # only for type checkers
    "mirrorhand/store.py": set(),
    "mirrorhand/network.py": {"store"},
    "mirrorhand/keymap.py": set(),
    "mirrorhand/steps.py": {"model", "keymap"},
    "mirrorhand/guide.py": {"model", "steps"},
    # Devices: Bluetooth, picture, text recognition
    "mirrorhand/hands.py": {"model", "keymap"},
    "mirrorhand/control.py": {"model", "link"},  # one table says what moves the iPhone
    "mirrorhand/bluetooth.py": {"model", "hands"},
    "mirrorhand/pin.py": {"model"},
    "mirrorhand/link.py": {"model", "store"},
    "mirrorhand/frames.py": {"model", "store"},
    "mirrorhand/airplay.py": {"model", "store", "frames"},
    "mirrorhand/ocr.py": {"model"},
    "mirrorhand/gatt.py": {"model", "store"},
    "mirrorhand/codes.py": set(),
    "mirrorhand/notices.py": {"model", "store", "gatt", "codes"},
    "mirrorhand/media.py": {"model", "gatt"},
    "mirrorhand/obex.py": set(),
    "mirrorhand/rfcomm.py": {"model"},
    "mirrorhand/contacts.py": {"model", "store", "gatt", "obex", "rfcomm"},  # gatt: which characters of a stranger nobody sees
    "mirrorhand/messages.py": {"model", "store", "gatt", "obex", "rfcomm", "contacts"},
    "mirrorhand/devices.py": {"model", "store"},
    "mirrorhand/connections.py": {"model", "store", "devices"},
    "mirrorhand/idle.py": {"model", "frames"},
    "mirrorhand/settings.py": {"model", "store", "setup"},  # setup: whether it starts with Windows
    # Understanding: what is on the screen, what is private, what is risky
    "mirrorhand/symbols.py": set(),
    "mirrorhand/elements.py": {"model", "symbols"},
    "mirrorhand/memory.py": {"model", "store"},
    "mirrorhand/privacy.py": {"model", "store"},
    "mirrorhand/guard.py": {"cards", "model", "store", "steps"},
    "mirrorhand/find.py": {"model"},
    "mirrorhand/cards.py": {"find"},
    "mirrorhand/pages.py": {"find"},
    "mirrorhand/wheels.py": {"find", "model", "ocr"},
    "mirrorhand/spotlight.py": {"model", "ocr"},
    "mirrorhand/marking.py": {"model", "ocr"},
    "mirrorhand/turning.py": {"model"},
    "mirrorhand/eyes.py": {"model", "frames", "ocr", "elements", "devices"},  # the model says how large things are on its screen
    # Built on top; they get the iPhone passed in and never reach for it themselves
    "mirrorhand/journal.py": {"model", "store", "steps"},
    "mirrorhand/report.py": {"model", "store", "steps", "journal"},
    "mirrorhand/skills.py": {"model", "store", "steps"},
    "mirrorhand/record.py": {"model", "store", "steps", "skills"},
    "mirrorhand/teach.py": {"model", "keymap", "link", "frames", "eyes", "record"},
    "mirrorhand/site.py": {"model", "store", "steps"},
    "mirrorhand/share.py": {"model", "store", "steps", "network"},
    "mirrorhand/pack.py": {"model", "share"},  # has the same limits
    "mirrorhand/desktop.py": {"model"},
    "mirrorhand/cast.py": {"model", "airplay"},  # airplay: ends other programs together with ours
    "mirrorhand/qr.py": set(),
    "mirrorhand/extend.py": {"model", "store", "steps", "share", "desktop", "cast", "qr"},
    "mirrorhand/ask.py": {"model", "store"},
    "mirrorhand/bridge.py": {"model", "store", "steps", "devices", "link", "share", "network"},  # what the shortcut does not do goes through share
    "mirrorhand/clipboard.py": {"model"},
    "mirrorhand/helper.py": {"model", "store", "link"},
    "mirrorhand/trial.py": {"model", "steps", "keymap", "devices", "find", "frames", "spotlight", "doctor"},
    # What belongs to the installed program
    "mirrorhand/setup.py": {"airplay", "clients"},
    "mirrorhand/update.py": {"model", "store"},
    "mirrorhand/clients.py": {"model", "store"},
    "mirrorhand/schedule.py": {"model", "store", "skills", "record"},
    "mirrorhand/consent.py": {"model", "settings", "link", "privacy", "gatt", "notices", "rfcomm", "contacts", "messages"},  # says who may have them
    "mirrorhand/studio.py": {"store"},  # knows only its files, its keys and the window
    "mirrorhand/chat.py": {"model", "store", "ask", "steps"},
}
TOP = {"phone", "session", "exchange", "connect", "api", "backend", "mcp", "doctor", "service", "__main__"}  # these put the parts together: all of them
# What a call of an AI passes through. For each error code from here, mirrorhand/guide.py has to say what the AI does next.
REACHED = tuple(f"mirrorhand/{name}.py" for name in ("mcp", "session", "steps", "phone", "eyes", "frames", "ocr", "find", "memory", "privacy", "guard",
                                                     "control", "link", "hands", "bluetooth", "skills", "share"))
GUIDE = "mirrorhand/guide.py"
TEST_NAMES = {"mcp_server": "mcp", "keymap": "keyboards", "__init__": "steps", "__main__": "main", "model": "steps", "link": "control"}
# Agent files and recordings stay local: others could change the first, the second show private screens.
NEVER_TRACKED = re.compile(r"(^|/)(CLAUDE(\.local)?\.md|\.claude/|\.(token|receiver)$|\.screen_[a-z]+\.json$|marks\.json$|f\d{5}\.jpg$)|\.log$|\.mov$")
# Written with one separator throughout, in Cisco's groups of four, or without any separator but with a letter in it.
MAC = re.compile(  # not the end of a random UUID: only those of other kinds contain an address
    r"(?<![0-9a-f])(?<!-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-)"
    r"(?:[0-9a-f]{2}([:_-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}|[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}|(?=[0-9]*[a-f])[0-9a-f]{12})(?![0-9a-f])", re.I)
EXAMPLE_MACS = {"00155d000001", "00805f9b34fb",  # invented; the end of every standard Bluetooth UUID
                "ffffffffffff",  # the end of the container in which Windows puts what is built into the PC
                "f6f92166d7dd", "defcd3f03186", "be9469677af4", "f524f22cfce2"}  # ends of the names that the Windows firewall has for its objects
ADR_PARTS = ("Status:", "## Context", "## Decision", "## Consequences", "## Limits")
SALES_TALK = re.compile(
    r"\b(seamless(ly)?|effortless(ly)?|powerful|cutting[- ]edge|state[- ]of[- ]the[- ]art|blazing(ly)?|game[- ]chang\w+|leverag\w+|"
    r"delv\w+|unleash\w*|supercharg\w+|revolutioni\w+|world[- ]class|next[- ]level|elevate[sd]?|robust|simply|just works|"
    r"it'?s worth noting|in today'?s)\b", re.I)
CODE = re.compile(r"([A-Z]{2,}(?:_[A-Z]+)+|[A-Z]{5,})(?= |$)")  # two parts or at least five letters, so that LEER (an answer) does not count
EMOJI = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf\u2b50\u2b06]")


def tracked(root):
    """Files git knows or would add. Ignored files do not count. Without -z, git quotes names with umlauts."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-coz", "--exclude-standard"], capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p and (root / p).is_file()]


def text(root, name):
    return (root / name).read_text(encoding="utf-8")


def modules(root):
    return [p for p in tracked(root) if p.endswith(".py") and ("/" not in p or p.startswith(PACKAGE + "/"))]


def imports(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""
            yield from (f"{node.module}.{a.name}" for a in node.names)


def own_imports(names, own):
    """Modules of the project among the imported names, without the package."""
    short = {n.removeprefix(PACKAGE + ".") for n in names if n.startswith(PACKAGE + ".") or "." not in n}
    return {n.split(".")[0] for n in short} & own


def within(name, module):
    return name == module or name.startswith(module + ".")


def license_line(root):
    kinds, line = (".py", ".cmd", ".sh", ".ps1", ".rs", ".js", ".css", ".hlsl"), "SPDX-License-Identifier: FSL-1.1-MIT"
    return [f"{p}: SPDX line missing in the first three lines" for p in tracked(root)
            if p.endswith(kinds) and not any(line in x for x in text(root, p).splitlines()[:3])]


def architecture(root):
    bad, own = [], {Path(p).stem for p in modules(root)}
    for p in modules(root):
        names = set(imports(text(root, p)))
        bad += [f"{p}: imports {n}, but nothing may leave the PC" for n in sorted(names)
                if n.split(".")[0] in NETWORK and p not in ONLY_IN.get(n.split(".")[0], ())]
        if "curl.exe" in text(root, p) and p != "mirrorhand/update.py":
            bad.append(f"{p}: curl.exe reaches the internet, only mirrorhand/update.py may do that")
        for limited, allowed in ONLY_IN.items():
            if p not in allowed and limited not in NETWORK and any(within(n, limited) for n in names):
                bad.append(f"{p}: {limited} belongs only in {', '.join(sorted(allowed))}")
        if p.startswith(PACKAGE + "/") and Path(p).stem in TOP:
            continue
        if p not in LAYERS:
            bad.append(f"{p}: new module, add it to LAYERS in scripts/rules.py")
            continue
        extra = own_imports(names, own) - LAYERS[p]
        bad += [f"{p}: must not import {n}" for n in sorted(extra)]
    return bad


def local_only(root):
    """The control port listens on this PC only."""
    return [f"{p}:{i}: listens or connects beyond this PC" for p in modules(root)
            for i, line in enumerate(text(root, p).splitlines(), 1) if re.search(r"0\.0\.0\.0|INADDR_ANY|[\"']::[\"']", line)]


def quiet_logs(root):
    """A mistake is noted by its kind and place, see mistake() in model.py: its message may quote what somebody typed or what is on the screen."""
    bad = []
    for p in modules(root):
        nodes = list(ast.walk(ast.parse(text(root, p))))
        for call in (n for n in nodes if isinstance(n, ast.Call)):
            name = ast.unparse(call.func)
            if re.fullmatch(r"log(ger|ging)?\.exception|traceback\.(print|format)_\w+", name) or any(k.arg == "exc_info" for k in call.keywords):
                bad.append(f"{p}:{call.lineno}: {name} quotes the message of a mistake, use mistake() of model.py")
        for broad in (n for n in nodes if isinstance(n, ast.ExceptHandler) and n.name and "Exception" in ast.unparse(n.type).split(".")):
            for call in (n for n in ast.walk(broad) if isinstance(n, ast.Call) and re.match(r"log(ger|ging)?\.", ast.unparse(n.func))):
                if {broad.name, f"str({broad.name})", f"repr({broad.name})"} & {ast.unparse(a) for a in call.args}:
                    bad.append(f"{p}:{call.lineno}: this may be any mistake, and its message quotes too much: use mistake() of model.py")
    return bad


def complexity(root):
    """Long functions from before the limit. The number may only fall."""
    n = sum(text(root, p).count("# noqa: C901") for p in modules(root))
    return [f"{n} functions above the complexity limit, expected {COMPLEX}: split them or lower COMPLEX"] if n != COMPLEX else []


def size(root):
    return [f"{p}: {n} lines, at most {MAX_LINES}" for p in tracked(root) if p.endswith((".py", ".rs", ".js"))
            for n in [len(text(root, p).splitlines())] if n > MAX_LINES]


def tests_exist(root):
    known = set(tracked(root))
    names = {p: f"tests/test_{TEST_NAMES.get(Path(p).stem, Path(p).stem)}.py" for p in modules(root)}
    return [f"{p}: {t} is missing" for p, t in names.items() if t not in known]


def privacy(root):
    bad = [f"{p}: must not be in the repository" for p in tracked(root) if NEVER_TRACKED.search(p)]
    for p in tracked(root):
        content = (root / p).read_bytes().replace(b"\0", b"").decode("utf-8", "ignore")  # without zero bytes, UTF-16 is readable too
        found = {re.sub("[^0-9a-f]", "", m[0].lower()) for m in MAC.finditer(content)} - EXAMPLE_MACS
        bad += [f"{p}: contains a network address, use one from EXAMPLE_MACS" for _ in found]
    # Names and addresses of the author: the list itself is private and lives inside .git, which is never pushed.
    git = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-common-dir"], capture_output=True, text=True, check=True).stdout.strip()
    words = root / git / "info" / "private-words"  # a second working copy has its own .git, but shares this folder
    if words.is_file():
        terms = [w.strip().lower() for w in words.read_text(encoding="utf-8").splitlines() if w.strip()]
        for p in tracked(root):
            content = (root / p).read_bytes().decode("utf-8", "ignore").lower()
            bad += [f"{p}: contains private word no. {i}" for i, w in enumerate(terms, 1) if w in content or w in p.lower()]
    return bad


def messages(source):
    """Error codes in raised, returned and named texts: capitals at the start, alone or before a space. Those of a PhoneError may be short."""
    for node in ast.walk(ast.parse(source)):
        code = node.args[0] if isinstance(node, ast.Call) and ast.unparse(node.func) == "PhoneError" else None
        if isinstance(code, ast.Constant) and code.value:
            yield code.value
        if isinstance(node, ast.Raise | ast.Return):
            parts = [p for top in ast.iter_child_nodes(node) for p in ast.walk(top)]
        elif isinstance(node, ast.Assign):
            parts = [node.value]  # a named message, not the texts inside a call such as os.environ.get
        else:
            continue
        for part in parts:
            if isinstance(part, ast.Constant) and isinstance(part.value, str) and (m := CODE.match(part.value)):
                yield m[1]


def first_cells(root, heading):
    """The left column of all tables below this heading of AGENTS.md."""
    _, _, below = f"\n{text(root, 'AGENTS.md')}".partition(f"\n## {heading}\n")
    return "\n".join(re.findall(r"^\|([^|]*)\|", below.split("\n## ")[0], re.M))


def twice(root, heading):
    """A merge of two branches keeps both versions of a row, and an agent then reads two answers to one question."""
    names = re.findall(r"`([^`]+)`", first_cells(root, heading))
    return [f"AGENTS.md: `{name}` stands twice below «{heading}»" for name, n in Counter(names).items() if n > 1]


def codes(root, files):
    return {c for p in files for c in messages(text(root, p)) if not c.startswith("MIRRORHAND_")}  # those are environment variables


def next_moves(root):
    """A small model that gets an error without a next move repeats what has failed, or gives up."""
    if not (root / GUIDE).is_file():
        return []
    tables = [n.value for n in ast.parse(text(root, GUIDE)).body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "MOVES"]
    known = {c.value for table in tables for c in ast.walk(table) if isinstance(c, ast.Constant) and re.fullmatch("[A-Z_]{4,}", str(c.value))}
    mine = [p for p in modules(root) if p != GUIDE]
    return ([f"{GUIDE}: error code {c} has no next move" for c in sorted(codes(root, [p for p in mine if p in REACHED]) - known)]
            + [f"{GUIDE}: error code {c} no longer exists" for c in sorted(known - codes(root, mine))])


def error_codes(root):
    """Agents act on error codes, so every code is explained in AGENTS.md, and no explained code is gone."""
    used = codes(root, [p for p in modules(root) if p != GUIDE])  # it only names those of the others
    listed = set(re.findall(r"`([A-Z_]{4,})`", first_cells(root, "Error codes")))
    return ([f"AGENTS.md: error code {c} is not explained" for c in sorted(used - listed)]
            + [f"AGENTS.md: error code {c} no longer exists" for c in sorted(listed - used)] + twice(root, "Error codes"))


def step_table(root):
    """An agent uses only the steps it knows, so AGENTS.md has an example of each one, and of none that is gone."""
    source = root / PACKAGE / "steps.py"
    if not source.is_file():
        return []
    tables = [n.value for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "STEPS"]
    known = {key.value for table in tables for key in table.keys}
    listed = set(re.findall(r"`([a-z]+)", first_cells(root, "Steps")))
    return ([f"AGENTS.md: step {s} is missing in the table of steps" for s in sorted(known - listed)]
            + [f"AGENTS.md: step {s} no longer exists" for s in sorted(listed - known)])


def decisions(root):
    """A gap is a number that another branch has taken already. Two decisions with one number are a mistake."""
    bad, files = [], sorted(p for p in tracked(root) if re.match(r"docs/adr/\d", p))
    for before, p in zip(["", *files], files, strict=False):
        if not re.fullmatch(r"docs/adr/\d{4}-[a-z0-9-]+\.md", p):
            bad.append(f"{p}: a name is like 0042-what-was-decided.md")
        elif before[:13] == p[:13]:
            bad.append(f"{p}: {before} has this number too")
        bad += [f"{p}: «{part}» is missing" for part in ADR_PARTS if part not in text(root, p)]
        if Path(p).name not in text(root, "docs/adr/README.md"):
            bad.append(f"{p}: missing in docs/adr/README.md")
    return bad


def versions(root):
    """The window, the service and the extension are released together, so they have one number."""
    places = {"mirrorhand/__init__.py": r'^__version__ = "(.+)"', "app/Cargo.toml": r'^version = "(.+)"', "vscode/package.json": r'^  "version": "(.+)"'}
    found = {p: re.search(places[p], text(root, p), re.M)[1] for p in tracked(root) if p in places}
    return [f"different versions: {', '.join(f'{p} {v}' for p, v in found.items())}"] if len(set(found.values())) > 1 else []


def anchors(markdown):
    heads = re.findall(r"^#+ +(.+?)\s*$", re.sub(r"```.*?```", "", markdown, flags=re.S), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def links(root):
    bad = []
    for p in (p for p in tracked(root) if p.endswith(".md")):
        for target in re.findall(r"\]\((?!https?:|mailto:)([^)\s]+)\)", text(root, p)):
            name, _, anchor = target.partition("#")
            file = (root / p).parent / name if name else root / p
            if not file.exists():
                bad.append(f"{p}: link {target} leads nowhere")
            elif anchor and anchor not in anchors(file.read_text(encoding="utf-8")):
                bad.append(f"{p}: heading for {target} is missing")
    return bad


def named_files(root):
    """An agent opens the files that AGENTS.md names, so they have to be there."""
    there = {p.lower() for p in tracked(root)}
    named = re.findall(r"`(?:\.\\)?([\w./\\]+\.(?:py|cmd))`", text(root, "AGENTS.md"))
    return [f"AGENTS.md: there is no {n}" for n in named if n.replace("\\", "/").lower() not in there]


def prose(root):
    """Rules from docs/WRITING.md that a program can check."""
    bad = []
    for p in (p for p in tracked(root) if p.endswith(".md")):
        plain = re.sub(r"```.*?```", "", text(root, p), flags=re.S)
        body = re.sub(r"(?<=\])\([^)\s]*\)", "", re.sub(r"`[^`]*`", "x", plain))  # code, names and addresses may contain anything
        for i, line in enumerate(body.splitlines(), 1):
            if line.lstrip().startswith(">"):
                continue  # quoted license texts stay as they are
            if re.search(r"\u2014| \u2013 ", line):
                bad.append(f"{p}: dash as punctuation near line {i}")
            if EMOJI.search(line):
                bad.append(f"{p}: emoji near line {i}")
            if m := SALES_TALK.search(line):
                bad.append(f"{p}: «{m[0]}» near line {i}")
            if re.search(r"(?<!not )\bopen[- ]source\b(?! AirPlay receiver)", line, re.I):
                bad.append(f"{p}: MirrorHand is source available, not open source (near line {i})")
            if p != "CONTRIBUTING.md":  # the license agreement needs its long sentences
                bad += [f"{p}: sentence with {n} words near line {i}" for s in re.split(r"(?<=[.!?:])\s|\|", line)
                        for n in [len(s.split())] if n > MAX_WORDS]
    return bad


def coverage(root, report):
    floors = tomllib.loads(text(root, "pyproject.toml"))["tool"]["mirrorhand"]["coverage"]
    seen = {p.replace("\\", "/"): d["summary"]["percent_covered"] for p, d in json.loads(Path(report).read_text(encoding="utf-8"))["files"].items()}
    bad = [f"{p}: no coverage value in pyproject.toml" for p in sorted(set(seen) - set(floors))]
    for p, floor in floors.items():
        if p not in seen:
            bad.append(f"{p}: not measured")
        elif seen[p] < floor:
            bad.append(f"{p}: coverage {seen[p]:.1f} %, at least {floor} %")
        elif floor < 95 and seen[p] > floor + 2:
            bad.append(f"{p}: coverage rose to {seen[p]:.1f} %, raise the value in pyproject.toml")
    return bad


RULES = (license_line, architecture, local_only, quiet_logs, complexity, size, tests_exist, privacy, error_codes, next_moves, step_table, decisions, versions,
         links, named_files, prose)


def main(argv, root=ROOT):
    bad = [f"{rule.__name__}: {b}" for rule in RULES for b in rule(root)]
    if argv:
        bad += [f"coverage: {b}" for b in coverage(root, argv[0])]
    print("\n".join(bad) or "All project rules hold.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
