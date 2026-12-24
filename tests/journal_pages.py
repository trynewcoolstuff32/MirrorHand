# SPDX-License-Identifier: FSL-1.1-MIT
"""Invented iPhone pages with exactly known contents. Real screenshots are private and do not belong in the repository."""

from PIL import Image, ImageDraw, ImageFont

from mirrorhand.model import WIDTH, Element, Screen

GREEN, GREY, RED, BLUE = (52, 199, 89), (142, 142, 147), (255, 59, 48), (0, 122, 255)


class Drawing:
    """Draws in units of WIDTH and remembers what the text recognition would find."""

    def __init__(self, height=1082, dark=False, scale=1.0):
        self.height, self.scale = height, scale
        self.back, self.card, self.ink = ((0, 0, 0), (28, 28, 30), (255, 255, 255)) if dark else ((242, 242, 247), (255, 255, 255), (0, 0, 0))
        self.picture = Image.new("RGB", (round(WIDTH * scale), round(height * scale)), self.back)
        self.pen = ImageDraw.Draw(self.picture)
        self.found = []

    def area(self, left, top, right, bottom, colour, radius=0):
        self.pen.rounded_rectangle([v * self.scale for v in (left, top, right, bottom)], radius * self.scale, colour)

    def text(self, x, y, text, size=20, colour=None, anchor="lm"):
        font = ImageFont.truetype("segoeui.ttf", size * self.scale)
        at = (x * self.scale, y * self.scale)
        left, top, right, bottom = (v / self.scale for v in self.pen.textbbox(at, text, font, anchor=anchor))
        self.pen.text(at, text, colour or self.ink, font, anchor=anchor)
        self.found.append(Element("text", (left + right) / 2, (top + bottom) / 2, right - left, bottom - top, text))

    def switch(self, y, on):
        self.area(383, y - 16, 456, y + 16, GREEN if on else GREY, 16)
        self.area(*((411, y - 14, 454, y + 14) if on else (385, y - 14, 428, y + 14)), (255, 255, 255), 14)
        self.found.append(Element("switch", 419, y, 73, 32, state="on" if on else "off"))

    def screen(self, **more):
        return Screen(tuple(sorted(self.found, key=lambda e: e.y)), self.height, self.picture, **more)


def page(rows, title="Settings", clock="9:41", battery="80", top=140, height=1082, dark=False, scale=1.0, **more):
    """A page of settings. rows: (name, value), where True and False are drawn as a switch and "" leaves the row's right side empty."""
    d = Drawing(height, dark, scale)
    d.text(47, 30, clock, 21)
    d.text(443, 30, battery, 17, anchor="mm")
    d.text(250, 81, title, 21, anchor="mm")
    for i, (name, value) in enumerate(rows):
        y = top + 30 + 70 * i
        d.area(24, y - 30, 476, y + 30, d.card, 20)
        d.text(47, y, name)
        if isinstance(value, bool):
            d.switch(y, value)
        elif value:
            d.text(453, y, value, colour=GREY, anchor="rm")
    return d.screen(**more)


def alert(screen, *lines, buttons=("OK",)):
    """The same page with a message in front of it, as iOS shows it: a title, the text, the buttons."""
    d = Drawing(screen.height, scale=screen.picture.width / WIDTH)
    d.picture.paste(screen.picture.point(lambda v: v * 0.6))
    d.found = [e for e in screen.elements if not 440 < e.y < 640]  # the others are behind it
    d.area(65, 440, 435, 640, (250, 250, 250), 40)
    for i, line in enumerate(lines):
        d.text(100, 485 + 25 * i, line, 20 if not i else 17, (0, 0, 0))
    for i, button in enumerate(buttons):
        d.area(82 + 175 * i, 575, 245 + 175 * i, 630, (225, 225, 230), 27)
        d.text(163 + 175 * i, 602, button, 19, BLUE, "mm")
    return d.screen()
