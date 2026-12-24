# SPDX-License-Identifier: FSL-1.1-MIT
"""Draws the symbol, the logo and every file made from them. Needs Pillow and NumPy.

    python brand/draw.py            writes the files
    python brand/draw.py --check    names the files that are not as drawn here

The symbol fills a square of ten units, and every unit counts: line 1, space 2, line 1, space 2, line 1, space 2, line 1.
So each of the two squares measures 7, and the front one stands 3 further right and 3 further down. All corners are
continuous, with the same formula as in the window program (app/src/geometry.rs).

Below 100 pixels a line that ends in the middle of a pixel looks blurred. For these sizes FITTED holds whole numbers.
"""

import io
import math
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
UNIT = 10  # of the SVG files, so that most of their numbers are whole
SMOOTH = 0.6  # 0 is a quarter circle

LIGHT = {"back": "#3D90FF", "front": "#0055F5", "pane": "#D8E9FF", "ink": "#0A1430"}
DARK = {"back": "#3D7DF0", "front": "#8ABEFF", "pane": "#28406B", "ink": "#F4F7FD"}
DEEP = {"back": "#9CCBFF", "front": "#FFFFFF", "pane": "#FFFFFF", "from": "#2E86FF", "to": "#0A3FC4"}
BEHIND, BEFORE = 0.30, 0.72  # how dense the panes are

# Edge length: line, space, space in the middle. Four lines and three spaces fill it.
FITTED = {16: (2, 3, 2), 20: (2, 4, 4), 24: (2, 5, 6), 30: (3, 6, 6), 32: (3, 7, 6), 36: (4, 7, 6), 40: (4, 8, 8), 48: (5, 9, 10), 64: (6, 13, 14),
          96: (10, 19, 18), 256: (26, 51, 50)}


# ---------- Shapes: lists of ("M" | "L" | "C" | "Z", points), y goes down ----------


def corner(radius, half):
    """Three curves of one corner, as distances from the corner point along both sides."""
    smooth = max(0.0, min(SMOOTH, half / radius - 1))
    reach = (1 + smooth) * radius
    lead, arc = math.radians(45 * smooth), math.radians(90 * (1 - smooth))
    x, y = radius - radius * math.sin(lead), radius - radius * math.cos(lead)
    meet = x + y / math.tan(lead) if lead else x
    near = meet + (reach - meet) / 3
    pull = 4 / 3 * math.tan(arc / 4) * radius
    a, b = x - math.cos(lead) * pull, y + math.sin(lead) * pull
    return reach, [((near, 0), (meet, 0), (x, y)), ((a, b), (b, a), (y, x)), ((0, meet), (0, near), (0, reach))]


def rounded(x, y, w, h, radius):
    """A rectangle with continuous corners, clockwise from the upper left one."""
    if radius <= 0:
        return [("M", (x, y)), ("L", (x + w, y)), ("L", (x + w, y + h)), ("L", (x, y + h)), ("Z",)]
    reach, curves = corner(radius, min(w, h) / 2)
    path = [("M", (x + reach, y))]
    for cx, cy, ax, ay in ((x + w, y, -1, 0), (x + w, y + h, 0, -1), (x, y + h, 1, 0), (x, y, 0, 1)):
        def at(p, cx=cx, cy=cy, ax=ax, ay=ay):  # p[0] back along the side we come from, p[1] along the next one
            return cx + ax * p[0] + ay * p[1], cy + ay * p[0] - ax * p[1]
        path.append(("L", at((reach, 0))))
        path += [("C", *map(at, curve)) for curve in curves]
    return [*path, ("Z",)]


def squares(line, space, middle):
    """Both squares as (x and y, edge length, radius) along the middle of their lines."""
    edge = 2 * line + space + middle  # the outer edge is one line longer
    return [(line / 2 + k * (line + space), edge, (edge + line) * 2 / 7 - line / 2) for k in (0, 1)]


def symbol(unit=UNIT):
    return [rounded(at, at, edge, edge, radius) for at, edge, radius in squares(unit, 2 * unit, 2 * unit)]


# ---------- Letters: cap height 700, y goes up ----------

LETTERS = {
    # width, space before and after, outline
    "M": (770, 0, 66, "M0 0L0 700L152 700L385 214L618 700L770 700L770 0L660 0L660 524L424 0L346 0L110 524L110 0Z"),
    "i": (104, 64, 64, "M0 0L0 512L104 512L104 0Z"),  # its dot is a small square of the symbol
    "r": (302, 62, 10, "M0 0L0 512L98 512L98 424C122 486 170 521 236 521C260 521 282 518 302 512L302 413C282 420 259 424 234 424"
                       "C152 424 104 370 104 286L104 0Z"),
    "o": (536, 36, 36, "M268 522C422 522 536 409 536 256C536 103 422 -10 268 -10C114 -10 0 103 0 256C0 409 114 522 268 522Z"
                       "M268 429C171 429 106 360 106 256C106 152 171 83 268 83C365 83 430 152 430 256C430 360 365 429 268 429Z"),
    "H": (668, 70, 72, "M0 0L0 700L110 700L110 404L558 404L558 700L668 700L668 0L558 0L558 306L110 306L110 0Z"),
    "n": (468, 62, 58, "M0 0L0 512L98 512L98 426C126 487 181 522 255 522C389 522 468 438 468 304L468 0L364 0L364 284"
                       "C364 376 322 428 242 428C158 428 104 372 104 284L104 0Z"),
    "d": (512, 36, 0, "M512 0L413 0L413 84C383 25 322 -10 244 -10C99 -10 0 96 0 256C0 416 99 522 244 522C319 522 378 491 408 434L408 730L512 730Z"
                      "M410 256C410 362 352 430 258 430C164 430 106 362 106 256C106 150 164 82 258 82C352 82 410 150 410 256Z"),
    "a": (460, 32, 60, "M460 0L362 0L362 80C332 24 272 -10 194 -10C78 -10 0 54 0 152C0 251 72 307 198 314L356 323L356 350C356 402 316 433 244 433"
                       "C180 433 139 408 129 364L27 364C33 459 116 522 248 522C382 522 460 460 460 350Z"
                       "M356 242L214 234C141 230 104 203 104 154C104 107 144 77 210 77C294 77 356 128 356 200Z"),
}
CAP = 700


def outline(text):
    """The outline of a letter as a shape."""
    shape = []
    for op, numbers in re.findall(r"([MLCZ])([^MLCZ]*)", text):
        n = [float(v) for v in numbers.split()]
        shape.append((op, *((x, -y) for x, y in zip(n[::2], n[1::2], strict=True))))
    return shape


def word(text="MirrorHand"):
    """Width and shape of a word. It stands on y = 0 and begins at x = 0."""
    x, shape = 0, []
    for letter in text:
        width, before, after, drawn = LETTERS[letter]
        x += before
        for part in [outline(drawn), rounded(-9, -720, 122, 122, 35) if letter == "i" else []]:
            shape += placed(part, x, 0)
        x += width + after
    return x, shape


def placed(shape, dx=0.0, dy=0.0, scale=1.0):
    return [(op, *((x * scale + dx, y * scale + dy) for x, y in points)) for op, *points in shape]


# ---------- SVG ----------


def number(value):
    return f"{value:.2f}".rstrip("0").rstrip(".").replace("-0.", "-.").removeprefix("0") or "0" if abs(value) >= .005 else "0"


def data(shape):
    """The text of a path, with short forms for lines along an axis."""
    out, pen = "", (None, None)
    for op, *points in shape:
        if op == "L":
            same = [abs(a - b) < .005 if b is not None else False for a, b in zip(points[0], pen, strict=True)]
            out += "" if all(same) else f"V{number(points[0][1])}" if same[0] else f"H{number(points[0][0])}" if same[1] else "L" + pair(points[0])
        else:
            out += op + " ".join(map(pair, points))
        pen = points[-1] if points else pen
    return out


def pair(point):
    return f"{number(point[0])} {number(point[1])}"


def panes(colours, unit=UNIT, solid=False):
    """Both squares with their glass. solid: nothing of the ground shines through, for icons on a ground nobody knows."""
    back, front = map(data, symbol(unit))
    under = f'<path d="{front}" fill="#fff"/>' if solid else ""
    first = f'fill="{mixed("#FFFFFF", colours["pane"], BEHIND)}"' if solid else f'fill="{colours["pane"]}" fill-opacity="{number(BEHIND)}"'
    return (f'{under}<path d="{back}" {first} stroke="{colours["back"]}" stroke-width="{unit}"/>'
            f'<path d="{front}" fill="{colours["pane"]}" fill-opacity="{number(BEFORE)}" stroke="{colours["front"]}" stroke-width="{unit}"/>')


def svg(width, height, content, label="MirrorHand"):
    size = f'width="{number(width)}" height="{number(height)}" viewBox="0 0 {number(width)} {number(height)}"'
    return f'<svg xmlns="http://www.w3.org/2000/svg" {size} role="img" aria-label="{label}">{content}</svg>\n'


def with_name(squares, colour):
    """Symbol and name. The capitals are 6 units high and stand in the middle of the symbol, 3 units to its right."""
    width, shape = word()
    scale = 6 * UNIT / CAP
    letters = data(placed(shape, 13 * UNIT, 8 * UNIT, scale))
    return svg(math.ceil(13 * UNIT + width * scale), 10 * UNIT, squares + f'<path d="{letters}" fill="{colour}"/>')


def logo(colours):
    return with_name(panes(colours), colours["ink"])


def tile(size=512):
    """For places that want a picture without transparent parts: the symbol on blue, 10 of 16 units wide."""
    unit = size / 16
    ground = (f'<linearGradient id="a" x2="1" y2="1"><stop stop-color="{DEEP["from"]}"/><stop offset="1" stop-color="{DEEP["to"]}"/></linearGradient>'
              f'<path d="{data(rounded(0, 0, size, size, size * .225))}" fill="url(#a)"/>')
    back, front = (data(placed(shape, 3 * unit, 3 * unit)) for shape in symbol(unit))
    line = f'stroke-width="{number(unit)}"'
    return svg(size, size, ground + f'<path d="{back}" fill="#fff" fill-opacity=".1" stroke="{DEEP["back"]}" {line}/>'
                                    f'<path d="{front}" fill="#fff" fill-opacity=".22" stroke="{DEEP["front"]}" {line}/>')


def lines():
    """Both squares without glass, in the colour of the text around them."""
    back, front = map(data, symbol())
    return f'<path d="{back}{front}" fill="none" stroke="currentColor" stroke-width="{UNIT}"/>'


# ---------- Pictures ----------

FINE = 16  # so many lines through each row of pixels


def rgb(colour):
    return tuple(int(colour[i: i + 2], 16) for i in (1, 3, 5))


def mixed(a, b, share):
    return "#" + "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(rgb(a), rgb(b), strict=True))


def cover(size, at, edge, radius):
    """How much of each pixel a square with its corner at (at, at) covers, from 0 to 1."""
    reach, curves = corner(radius, edge / 2)
    depth, inset, pen = [0.0], [reach], (reach, 0.0)  # how far the outline has moved in, so far below the upper edge
    for a, b, c in curves:
        for t in np.linspace(0, 1, 40)[1:]:
            x, y = ((1 - t) ** 3 * p + 3 * (1 - t) ** 2 * t * q + 3 * (1 - t) * t * t * r + t ** 3 * s for p, q, r, s in zip(pen, a, b, c, strict=True))
            depth.append(y)
            inset.append(x)
        pen = c
    y = (np.arange(size * FINE) + .5) / FINE - at
    y = np.minimum(y, edge - y)
    left = at + np.interp(y, depth, inset)[:, None]
    x = np.arange(size)
    row = np.clip(np.minimum(2 * at + edge - left, x + 1) - np.maximum(left, x), 0, 1) * (y >= 0)[:, None]
    return row.reshape(size, FINE, size).mean(axis=1)


def icon(size):
    """The symbol pixel by pixel, with panes that let nothing of the ground through."""
    line, space, middle = FITTED[size]
    picture = Image.new("RGBA", (size, size))

    def paint(covered, colour, dense=1.0):
        layer = Image.new("RGBA", picture.size, rgb(colour))
        layer.putalpha(Image.fromarray(np.rint(covered * dense * 255).astype(np.uint8)))
        picture.alpha_composite(layer)

    both = []
    for at, edge, radius in squares(line, space, middle):
        outer, pane, inner = (cover(size, at + d, edge - 2 * d, radius - d) for d in (-line / 2, 0, line / 2))
        both.append((pane, outer - inner))
    (back, back_line), (front, front_line) = both
    paint(front, "#FFFFFF")
    paint(back, mixed("#FFFFFF", LIGHT["pane"], BEHIND))
    paint(back_line, LIGHT["back"])
    paint(front, LIGHT["pane"], BEFORE)
    paint(front_line, LIGHT["front"])
    return picture


def png(picture):
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=True)
    return out.getvalue()


def ico(sizes):
    """An icon file with one PNG for each size."""
    pictures = [png(icon(size)) for size in sizes]
    head, at = struct.pack("<3H", 0, 1, len(sizes)), 6 + 16 * len(sizes)
    for size, picture in zip(sizes, pictures, strict=True):
        head += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(picture), at)
        at += len(picture)
    return head + b"".join(pictures)


def files():
    """Path: content of every file that is made here."""
    square = 10 * UNIT
    light, dark = logo(LIGHT), logo(DARK)
    return {
        "brand/symbol.svg": svg(square, square, panes(LIGHT)),
        "brand/symbol-dark.svg": svg(square, square, panes(DARK)),
        "brand/symbol-mono.svg": svg(square, square, lines()),
        "brand/logo.svg": light,
        "brand/logo-dark.svg": dark,
        "brand/logo-mono.svg": with_name(lines(), "currentColor"),
        "brand/icon.svg": tile(),
        "brand/mirrorhand.ico": ico(FITTED),
        "website/pictures/logo.svg": light,
        "website/pictures/logo-dark.svg": dark,
        "website/favicon.svg": svg(square, square, panes(LIGHT, solid=True)),
        "website/favicon.ico": ico([16, 32, 48]),
    }


def pictures(content):
    """The pictures in an icon file, each as (size, pixels). Two versions of zlib pack the same pixels differently."""
    count = struct.unpack_from("<H", content, 4)[0]
    places = [struct.unpack_from("<2I", content, 14 + 16 * i) for i in range(count)]
    drawn = [Image.open(io.BytesIO(content[at: at + length])) for length, at in places]
    return [(picture.size, picture.convert("RGBA").tobytes()) for picture in drawn]


def same(name, drawn, root):
    path = root / name
    if not path.is_file():
        return False
    if isinstance(drawn, str):
        return path.read_text(encoding="utf-8") == drawn
    return pictures(path.read_bytes()) == pictures(drawn)


def main(argv, root=ROOT):
    made = files()
    if "--check" in argv:
        wrong = [name for name, drawn in made.items() if not same(name, drawn, root)]
        print("\n".join(f"not as drawn in brand/draw.py: {name}" for name in wrong) or "All files are as drawn.")
        return 1 if wrong else 0
    for name, drawn in made.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(drawn if isinstance(drawn, bytes) else drawn.encode())
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
