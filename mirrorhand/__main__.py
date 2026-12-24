# SPDX-License-Identifier: FSL-1.1-MIT
"""python -m mirrorhand: everything except the window, which starts it by itself. With a command: what an AI program does, from the console.
«send» is also what «Send to > iPhone» of the Explorer runs, with pythonw.exe and so without a console."""

import argparse
import contextlib
import ctypes
import os
import sys
import time

from mirrorhand import settings
from mirrorhand.link import PERSON, Link, api
from mirrorhand.model import PhoneError

WAY = "on the iPhone: Control Center, Screen Mirroring, MirrorHand"
STATES = {"off": "there is no receiver", "waiting": f"waits for an iPhone; {WAY}", "connecting": "an iPhone connects",
          "lost": "the iPhone does not answer: check its Wi-Fi", "asleep": "the iPhone is locked: unlock it by hand"}
ME = "Console"  # so the person sees in the window who touches the iPhone
START = 10.0  # s until the local API must answer after everything else does
SENDING = 3600.0  # s; a large folder is packed first
ASLEEP = {"en": "MirrorHand does not start. Open it from the Start menu, then send again.",
          "de": "MirrorHand startet nicht. Öffne es im Startmenü und sende dann nochmals."}


def _status(_, link):
    from mirrorhand.frames import Frames

    service, picture = link("status", wait=5), Frames().info()
    radio = "connected" if service["bluetooth"] else "another iPhone is connected, not the one in use" if service.get("why_not") else \
        "waits for an iPhone; there: Settings, Bluetooth"
    parts = {
        "Bluetooth": service.get("trouble") or radio,
        "Picture": service.get("receiver") or STATES.get(picture["state"]) or f"{picture['size'][0]} x {picture['size'][1]}",
        "PIN": picture["pin"] if picture["state"] in ("waiting", "connecting") else "",
        "Local API": service.get("api") or "ready",
    }
    return "\n".join(f"{name}: {text}" for name, text in parts.items() if text)


def _look(options, link):
    with _session(link) as session:
        return session.look(options.region, options.full)


def _act(options, link):
    with _session(link) as session:
        report = session.run(" ".join(options.steps))
    if report.error:
        raise PhoneError("", report.text)
    return report.text


def _zoom(options, link):
    with _session(link) as session:
        picture, scale, box = session.zoom(options.region, options.grid)
    picture.save(options.file)
    return f"{options.file}: units {' '.join(f'{v:.0f}' for v in box)}, {scale:.3g} pixels for each"


def _studio(_, link):
    api("POST /v1/studio")
    return "it opens in a window of its own"


def _send(options, _):
    _wake()
    answer = api("POST /v1/share", SENDING, files=[os.path.abspath(file) for file in options.files], tell=True)  # once only: nobody wants it twice
    return answer["text"]


def _wake():
    """Starts MirrorHand if it is not running, and waits until its local API answers."""
    from mirrorhand import service

    end = None
    while True:
        try:
            return api("GET /v1/status")
        except PhoneError as e:
            if e.code != "NOT_RUNNING" or end and time.monotonic() > end or not end and not service.start():
                raise
        end = end or time.monotonic() + START
        time.sleep(0.1)


def _stop(_, link):
    with contextlib.closing(Link(PERSON)) as person:  # the service ends for nobody else
        person("quit", wait=5)
    return "MirrorHand ends"


@contextlib.contextmanager
def _session(link):
    from mirrorhand.session import Session

    session = Session(ME, link=link)
    with contextlib.closing(session.journal):  # the steps are on the disk when the command ends
        yield session


def _box(text):
    ctypes.windll.user32.MessageBoxW(None, text, "MirrorHand", 0x10040)  # with an «i», in front of the other windows


def _parser():
    parser = argparse.ArgumentParser(prog="python -m mirrorhand", description="Without a command: Bluetooth, screen mirroring and the local API, until Ctrl+C.")
    commands = parser.add_subparsers(title="commands, while MirrorHand is running")
    region = {"nargs": 4, "type": float, "metavar": ("LEFT", "TOP", "RIGHT", "BOTTOM"), "help": "only this part; the screen is 500 wide"}
    for name, work, text in (("status", _status, "what is connected, and the PIN"), ("look", _look, "the screen as text"),
                             ("act", _act, "touch and type, for example: act \"open Notes; tap New\""), ("zoom", _zoom, "save a picture of the screen"),
                             ("send", _send, "files and folders to the iPhone, a folder as a ZIP file"),
                             ("studio", _studio, "settings, skills and history in a window"), ("stop", _stop, "end MirrorHand, also in the background")):
        command = commands.add_parser(name, help=text)
        command.set_defaults(work=work)
        if name == "look":
            command.add_argument("--full", action="store_true", help="everything, not only what is new")
        if name == "act":
            command.add_argument("steps", nargs="+", help="separated by ; and all of them in quotation marks")
        if name == "send":
            command.add_argument("files", nargs="+", metavar="FILE")
        if name == "zoom":
            command.add_argument("file", help="for example screen.png")
            command.add_argument("--grid", action="store_true", help="lines with coordinates")
        if name in ("look", "zoom"):
            command.add_argument("--region", **region)
    return parser


def main(argv=None):
    options = _parser().parse_args(argv)
    if not hasattr(options, "work"):
        from mirrorhand import service

        service.main()
        return 0
    for stream in filter(None, (sys.stdout, sys.stderr)):  # pythonw.exe has none
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        with contextlib.closing(Link(ME)) as link:
            print(options.work(options, link))
    except PhoneError as e:
        if sys.stderr:
            print(str(e).strip(), file=sys.stderr)
        elif e.code == "NOT_RUNNING":  # everything else has been told by the window
            _box(ASLEEP[settings.language()])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
