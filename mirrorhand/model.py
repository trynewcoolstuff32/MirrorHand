# SPDX-License-Identifier: FSL-1.1-MIT
"""What every part agrees on: what is on the screen, what a step returns, what can go wrong."""

from __future__ import annotations

import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from PIL import Image

    from mirrorhand.steps import Step

WIDTH = 500  # every coordinate refers to the mirrored picture, scaled to this width; the origin is the top left corner
# No browser opens these ports, on the PC as on the iPhone (https://fetch.spec.whatwg.org/#port-blocking), and Windows may give one of them away.
REFUSED = {1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080}


@dataclass(frozen=True)
class Element:
    """One thing on the screen. x and y are its centre."""

    kind: str  # "text", "icon", "switch", "button", "field", "image"
    x: float
    y: float
    w: float = 0.0
    h: float = 0.0
    text: str = ""  # what it says; for an icon its name, such as "back" or "close"
    state: str = ""  # "on" or "off" for a switch, "selected" for the active tab
    n: int = 0  # short number from the last look, 0 without one

    @property
    def box(self):
        """Left, top, right, bottom."""
        return self.x - self.w / 2, self.y - self.h / 2, self.x + self.w / 2, self.y + self.h / 2


@dataclass(frozen=True)
class Screen:
    """One still picture and everything recognised in it, from top to bottom."""

    elements: tuple[Element, ...]
    height: float  # of the picture, in units of WIDTH
    picture: Image.Image | None = None  # RGB, may be larger than WIDTH: scale = picture.width / WIDTH
    frame: int = 0  # running number of the picture
    time: float = 0.0  # time.time() when it arrived
    lines: tuple = ()  # as text recognition returned them (mirrorhand.ocr.Line), to find a single word in a paragraph
    notes: tuple[str, ...] = ()  # what the elements do not say, such as «more below»

    def texts(self):
        return [e.text for e in self.elements if e.text]


@dataclass(frozen=True)
class Outcome:
    """What a step did."""

    step: Step
    text: str = ""  # answer for the caller, empty if there is nothing to say
    target: Element | None = None  # what was touched
    ms: float = 0.0
    changed: bool | None = None  # whether anything on the screen has changed; None if the step has touched nothing


class PhoneError(Exception):
    """code is for programs and AI agents and never changes, detail explains it: «NOT_FOUND Send»."""

    move = ""  # what an AI does next, from mirrorhand.guide

    def __init__(self, code, detail=""):
        super().__init__(f"{code} {detail}".strip())
        self.code, self.detail = code, str(detail)


def mistake(e):
    """The kind and the place of a mistake in this program, for a log or an answer. Its message stays away: it may hold what somebody
    typed or what is on the screen."""
    place = traceback.extract_tb(e.__traceback__)[-1]
    return f"{type(e).__name__} in {Path(place.filename).name}, line {place.lineno}"


class Phone(Protocol):
    """The iPhone as all higher parts see it. mirrorhand.phone has the real one, tests bring their own."""

    def screen(self) -> Screen:
        """The current screen, once it holds still. Free of charge if nothing has changed since the last call."""

    def do(self, step: Step) -> Outcome:
        """Run one step. Raises PhoneError."""

    def picture(self) -> Image.Image:
        """The newest picture, without waiting and without recognition."""
