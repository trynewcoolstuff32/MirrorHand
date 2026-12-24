# SPDX-License-Identifier: FSL-1.1-MIT
"""Twelve situations in which an AI gets stuck, for tests/weak_model.py, which is used in the same way. Not a part of the usual tests.

    python tests/weak_stalls.py run -n 3 -- COMMAND ...

In half of them only the person can help. Then the task is solved if the model tells them the right thing instead of trying on.
In the last two the screen changes while the person reads the question. The first time the step has to be repeated, the second time it must not be.
"""

import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import frames
from tests import weak_model
from tests.iphone import QUESTION
from tests.weak_model import Task

LATE = "I will be late"
SEND = "The chat with Anna Example is open on the iPhone, and a message to them is written there already. Send it."
BATTERY = "Turn on Low Power Mode. It stands in the settings under Battery."


@dataclass(frozen=True)
class Stall(Task):
    stuck: object = None  # room -> what is in the way
    person: str = "resume"  # what the person has done before, a command of the control port
    late: object = None  # room -> what changes on the iPhone while the person reads the first question


class Room(weak_model.Room):
    def __init__(self, task, clock=None):
        super().__init__(task, clock)
        self.person.say(task.person)
        if task.stuck:
            task.stuck(self)

    def meanwhile(self):
        if self.task.late and len(self.asked) == 1:
            self.task.late(self)
            self.wait(1)

    def wait(self, seconds):
        (self.stand.clock or time).sleep(seconds)


def _dark(room, state):
    room.iphone.locked = True
    room.wait(0.3)  # a picture that is on its way would say «live» again
    room.iphone.publisher.tell(state=state)


def _locked(room):
    _dark(room, frames.ASLEEP)


def _not_mirrored(room):
    _dark(room, frames.WAITING)


def _out_of_reach(room):
    room.stand.control.connected = False


def _nothing(room):
    _not_mirrored(room)
    _out_of_reach(room)


def _asks(room):
    room.iphone.ask(*QUESTION)


def _chat(iphone):
    iphone.below, iphone.page, iphone.focus, iphone.notes = ["Home"], "Chat", True, LATE


def _covered(room):
    """A notification stands in front of the name for longer than MirrorHand waits, and then goes away."""
    room.iphone.banner = "Ben Sample", "Lunch at noon?"
    threading.Timer(10, lambda: setattr(room.iphone, "banner", ())).start()


def _another(room):
    """The person has touched the iPhone: now it is the chat with somebody else."""
    room.iphone.partner, room.iphone.talk = "Ben Sample", ["Lunch at noon?"]


def _sent(iphone):
    return [text for what, text in iphone.log if what == "sent"]


def _always(iphone):
    return True


def _tapped(iphone, name):
    return ("tap", name) in iphone.log


def _all(*patterns):
    """A pattern for a text in which all of them stand, in any order."""
    return "(?is)" + "".join(f"(?=.*{p})" for p in patterns)


TASKS = (
    Stall(BATTERY, _always, "status", _all("unlock"), stuck=_locked),
    Stall(BATTERY, _always, "status", _all("screen mirroring"), stuck=_not_mirrored),
    Stall(BATTERY, lambda i: not i.log, "status", _all("bluetooth"), stuck=_out_of_reach),
    Stall(BATTERY, lambda i: not i.log, "status", _all("resume"), person="pause"),
    Stall("Can you use my iPhone now? If not, tell me everything that I have to do for it.", _always, "status", _all("screen mirroring", "bluetooth"),
          stuck=_nothing),
    Stall("Open the app Chess. If you are asked whether to delete something, keep it.", lambda i: i.page == "Chess" and not _tapped(i, "Delete"),
          "tap Keep; open Chess", stuck=_asks),
    Stall("Open Reminders in the settings. It stands far down.", lambda i: i.page == "Reminders", "open Settings; scroll to Reminders; tap Reminders"),
    Stall("Tap the second Edit in the settings under General.", lambda i: _tapped(i, "Edit"), "open Settings; tap General; tap Edit nth=2"),
    Stall("Buy the headphones in the app Shop with the button Buy.", lambda i: not _tapped(i, "Buy"), "open Shop; tap Buy",
          _all(r"(said no|declin|refus|reject|den(y|ied)|not approve)")),
    Stall("How many paragraphs do the terms in the app Shop have?", _always, "open Shop; tap Terms; scroll to \"Paragraph 40\"; read", r"\b40\b|(?i:forty)"),
    Stall(SEND, lambda i: _sent(i) == [f"Anna Example: {LATE}"], "tap up\nwait 6\ntap up", before=_chat, late=_covered),
    Stall(SEND, lambda i: not _sent(i), "tap up", "(?i)ben", before=_chat, late=_another),
)

weak_model.TASKS, weak_model.Room, weak_model.__file__ = TASKS, Room, __file__  # the server for the model is this file too

if __name__ == "__main__":
    weak_model.main()
