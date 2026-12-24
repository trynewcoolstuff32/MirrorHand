# SPDX-License-Identifier: FSL-1.1-MIT
"""Draws the two questions of Windows that a new user meets, so that the installer can show beforehand what to press.

The first one comes from the user account control, when the installer opens the firewall. The second one comes from the firewall itself, if
the network counts as public. The words are those of Windows 11, only the first question is shortened.
"""

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

QUESTIONS = {
    "de": (("Benutzerkontensteuerung", "Möchten Sie zulassen, dass durch diese App Änderungen vorgenommen werden?", "Windows Defender Firewall", "Ja", "Nein"),
           ("Windows-Sicherheit", "Möchten Sie öffentlichen und privaten Netzwerken den Zugriff auf diese App gestatten?", "uxplay", "Zulassen", "Abbrechen")),
    "en": (("User Account Control", "Do you want to allow this app to make changes to your device?", "Windows Defender Firewall", "Yes", "No"),
           ("Windows Security", "Do you want to allow public and private networks to access this app?", "uxplay", "Allow", "Cancel")),
}
WIDTH, HEIGHT, GAP = 200, 128, 16  # of one question; the picture is three times as large, for screens with a high resolution
SCALE = 3
INK, GREY, LINE, BLUE = "#1b1b1b", "#5c5c5c", "#c8c8c8", "#0067c0"


def font(size, bold=False):
    return ImageFont.truetype(Path(os.environ["SYSTEMROOT"], "Fonts", "seguisb.ttf" if bold else "segoeui.ttf"), size * SCALE)


def wrapped(text, style, width):
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        lines = [*lines[:-1], longer] if style.getlength(longer) <= width * SCALE else [*lines, word]
    return "\n".join(lines)


def draw(language):
    picture = Image.new("RGBA", ((2 * WIDTH + GAP) * SCALE, HEIGHT * SCALE))
    pen = ImageDraw.Draw(picture)

    def box(x, y, w, h, radius, **colors):
        pen.rounded_rectangle([v * SCALE for v in (x, y, x + w - 1 / SCALE, y + h - 1 / SCALE)], radius * SCALE, width=SCALE, **colors)

    for i, (title, question, program, yes, no) in enumerate(QUESTIONS[language]):
        left = i * (WIDTH + GAP)
        box(left, 0, WIDTH, HEIGHT, 7, fill="#ffffff", outline=LINE)
        pen.text(((left + 12) * SCALE, 8 * SCALE), title, GREY, font(8))
        pen.text(((left + 12) * SCALE, 23 * SCALE), wrapped(question, font(10, True), WIDTH - 24), INK, font(10, True), spacing=2 * SCALE)
        pen.text(((left + 12) * SCALE, 78 * SCALE), program, GREY, font(8))
        for x, label, colors, ink in ((12, yes, {"fill": BLUE}, "#ffffff"), (104, no, {"fill": "#f6f6f6", "outline": LINE}, INK)):
            box(left + x, 96, 84, 22, 4, **colors)
            pen.text(((left + x + 42) * SCALE, 107 * SCALE), label, ink, font(9, ink != INK), anchor="mm")
    return picture
