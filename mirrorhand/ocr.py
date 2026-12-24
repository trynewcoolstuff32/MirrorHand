# SPDX-License-Identifier: FSL-1.1-MIT
"""Reads text with the recognition built into Windows: nothing to download, nothing leaves the PC.

From 666 pixels of width on, the picture goes in as it is. On 12 pages with 267 known lines, making it larger gave no
better text and took up to five times as long; neither did more contrast or dark text on white. In narrower pictures
one in ten labels of a tab bar is missing, so they are enlarged a little.
"""

import math
import re
from functools import cache
from typing import NamedTuple

import numpy as np
from PIL import Image

from mirrorhand.model import WIDTH, PhoneError

GAP = 1.2  # heights of a line; words further apart belong to different things, such as the labels of a tab bar
TIMEOUT = 20  # s
FINE = 1.33  # pixels for each unit of WIDTH
LOUD = 40  # grey levels; a field with less contrast is empty
# For a single line in a field: pixels for each unit, the second if nothing was read, and white pixels around it. In 192 drawn search fields
# every word was read without an error, with 1.5 or 2 pixels one in fifty was not. With nothing around it, one in five was overlooked or misread.
LINES, MARGIN = (1.85, 1.5), 24


class Word(NamedTuple):
    """x and y are the top left corner."""

    x: float
    y: float
    w: float
    h: float
    text: str


class Line(NamedTuple):
    x: float
    y: float
    w: float
    h: float
    text: str
    words: tuple[Word, ...]


def _around(things):
    x, y = min(t.x for t in things), min(t.y for t in things)
    return x, y, max(t.x + t.w for t in things) - x, max(t.y + t.h for t in things) - y


@cache
def _engine():
    # The packages without a name here are needed by the types that the recognition returns.
    import winrt.windows.foundation
    import winrt.windows.foundation.collections
    import winrt.windows.storage.streams  # noqa: F401
    from winrt.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise PhoneError("NO_OCR_LANGUAGE", "Windows has no text recognition for its language: Settings > Time & language > add a language")
    return engine, OcrEngine.max_image_dimension


def _word(text):
    """Windows knows no percent sign: it reads 87% as 870/0."""
    return re.sub(r"[0oO]/[0oO]$", "%", text)


def _recognise(grey):
    """[[Word]], one list for each line, in pixels of grey."""
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap

    engine, _ = _engine()
    bitmap = SoftwareBitmap(BitmapPixelFormat.GRAY8, *grey.size)
    bitmap.copy_from_buffer(grey.tobytes())
    work = engine.recognize_async(bitmap)
    if not work.wait(TIMEOUT):
        work.cancel()
        raise PhoneError("OCR_FAILED", f"no answer from the text recognition of Windows within {TIMEOUT} s")
    result = work.get_results()
    turn = _upright(result.text_angle, *grey.size)
    return [[Word(*turn(r.x, r.y, r.width, r.height), _word(w.text)) for w in line.words for r in [w.bounding_rect]] for line in result.lines]


def _upright(angle, width, height):
    """With little text Windows takes a page for a slanted one, up to 2.5 degrees, and gives all places on the page it has turned: turn them back."""
    if not angle:
        return lambda x, y, w, h: (x, y, w, h)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def turn(x, y, w, h):
        dx, dy = x + (w - width) / 2, y + (h - height) / 2
        return (width - w) / 2 + dx * c - dy * s, (height - h) / 2 + dx * s + dy * c, w, h

    return turn


def _pieces(words):
    """Cut a line where the gap between two words is wide."""
    out = []
    for word in words:
        before = out[-1][-1] if out else None
        if before and 0 <= word.x - before.x - before.w <= GAP * max(word.h, before.h):
            out[-1].append(word)
        else:
            out.append([word])
    return out


def line(words):
    return Line(*_around(words), " ".join(w.text for w in words), tuple(words))


def words(picture):
    """Every word by itself, in pixels of this picture, which is read as it is."""
    return [word for line in _recognise(picture.convert("L")) for word in line]


def loudest(picture, unit):
    """The words with the most contrast: in a field what was typed, not the grey words around it. In pixels of picture, takes 3 ms.
    unit: so many of its pixels are one unit."""
    for fine in LINES:
        grow = fine / unit
        grey = np.asarray(picture.convert("L").resize((round(picture.width * grow), round(picture.height * grow)), Image.Resampling.BICUBIC), np.float32)
        contrast = np.abs(grey - np.median(grey))
        share = contrast / max(np.percentile(contrast, 99.7), LOUD)
        ink = np.pad(255 - 255 * np.clip((share - 0.6) / 0.25, 0, 1), MARGIN, constant_values=255)
        found = words(Image.fromarray(ink.astype(np.uint8)))
        if found:
            return [Word((w.x - MARGIN) / grow, (w.y - MARGIN) / grow, w.w / grow, w.h / grow, w.text) for w in found]
    return []


def read(picture, box=None):
    """All lines of text from top to bottom, in units of WIDTH. box: only this part."""
    k = picture.width / WIDTH
    left, top = 0, 0
    if box:
        left, top, right, bottom = (round(v * k) for v in box)
        left, top, right, bottom = max(0, left), max(0, top), min(picture.width, right), min(picture.height, bottom)
        if right - left < 2 or bottom - top < 2:
            return []
        picture = picture.crop((left, top, right, bottom))
    picture = picture.convert("L")  # on coloured ground the recognition leaves out whole paragraphs otherwise
    if k < FINE:
        grow = FINE / k
        picture = picture.resize((round(picture.width * grow), round(picture.height * grow)), Image.Resampling.BICUBIC)
        k, left, top = FINE, left * grow, top * grow
    try:
        try:
            lines = _recognise(picture)
        except OSError:  # seen twice on a fully busy PC; the next attempt went well
            lines = _recognise(picture)
    except OSError as e:
        raise PhoneError("OCR_FAILED", str(e)[:200]) from None
    out = []
    for found in lines:
        words = [Word((w.x + left) / k, (w.y + top) / k, w.w / k, w.h / k, w.text) for w in found]
        out += [line(piece) for piece in _pieces(words)]
    return sorted(out, key=lambda line: (line.y, line.x))
