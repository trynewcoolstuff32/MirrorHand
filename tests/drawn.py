# SPDX-License-Identifier: FSL-1.1-MIT
"""Pages of an iPhone, drawn for tests with the sizes and colours of iOS in both designs, and read by the real recognition of Windows.

The icons come from the fonts of Windows. mirrorhand.elements compares with drawings of its own, so a test with these is a fair one.
"""

import io
import math
from functools import cache
from pathlib import Path

import numpy as np
import winrt.windows.foundation
import winrt.windows.foundation.collections
import winrt.windows.storage.streams  # noqa: F401
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine

SIZES = (666, 1440), (500, 1080), (832, 1800)  # the first is what MirrorHand gets by default
POINTS = 428  # width of the iPhone on which the sizes were measured. A third number in a size is the width of another one: there everything is larger
FONTS = Path(r"C:\Windows\Fonts")
SYMBOLS = next((FONTS / f for f in ("SegoeIcons.ttf", "segmdl2.ttf") if (FONTS / f).exists()), None)
ICONS = {"back": "\ue76b", "forward": "\ue76c", "close": "\ue711", "add": "\ue710", "more": "\ue712", "menu": "\ue700", "search": "\ue721", "share": "\ue72d",
         "delete": "\ue74d", "edit": "\ue70f", "settings": "\ue713", "heart": "\ueb51", "star": "\ue734", "home": "\ue80f", "person": "\ue77b",
         "camera": "\ue722", "microphone": "\ue720", "play": "\ue768", "pause": "\ue769", "send": "\ue724", "download": "\ue896", "check": "\ue73e",
         "info": "\ue946", "refresh": "\ue72c", "cart": "\ue7bf", "bell": "\uea8f", "chat": "\ue8bd"}
SWITCHES = {"iOS 18": (60, 36, 31.5, 2.3), "iOS 26": (74, 33, 45, 2.3)}  # width, height, width of the knob, margin around it
TINTS = {"blue": ("#007aff", "#0a84ff"), "yellow": ("#e0a800", "#ffd60a"), "green": ("#1daa61", "#21c063")}  # of handles: most apps, Notes, WhatsApp
SMOOTH = 3  # small shapes are drawn larger and then reduced, which gives them soft edges


@cache
def font(name, size):
    return ImageFont.truetype(str(name), size)


class Page:
    """All places and sizes are in units: the picture is 500 wide, less on an iPhone with fewer points."""

    def __init__(self, size=SIZES[0], dark=False, ground=None):
        wide, high, points = (*size, POINTS)[:3]
        self.k, self.dark = wide / 500 * POINTS / points, dark
        self.width, self.height = wide / self.k, high / self.k
        self.ground = ground or ("#000000" if dark else "#f2f2f7")
        self.surface, self.ink, self.grey = ("#1c1c1e", "#ffffff", "#8e8e93") if dark else ("#ffffff", "#000000", "#85858b")
        self.tint, self.rule, self.pale = ("#0a84ff", "#38383a", "#5a5a5f") if dark else ("#007aff", "#d1d1d6", "#c4c4c7")
        self.picture = Image.new("RGB", (wide, high), self.ground)
        self.pen = ImageDraw.Draw(self.picture)

    def text(self, x, y, words, size=20, ink=None, bold=False, anchor="lm"):
        letters = font(FONTS / ("segoeuib.ttf" if bold else "segoeui.ttf"), round(size * self.k))
        self.pen.text((x * self.k, y * self.k), words, ink or self.ink, letters, anchor=anchor)

    def icon(self, x, y, name, size=24, ink=None):
        # The font has thinner lines than iOS, about a tenth of the size
        self.pen.text((x * self.k, y * self.k), ICONS[name], ink or self.ink, font(SYMBOLS, round(size * self.k)), "mm", stroke_width=size * self.k / 60)

    def box(self, x0, y0, x1, y1, fill, radius=0, outline=None, line=1):
        self.pen.rounded_rectangle([v * self.k for v in (x0, y0, x1, y1)], radius * self.k, fill, outline, round(line * self.k))

    def smooth(self, x0, y0, x1, y1, draw):
        """draw(pen, scale) on an enlarged part of the page."""
        x0, y0, x1, y1 = (round(v * self.k) for v in (x0, y0, x1, y1))
        part = self.picture.crop((x0, y0, x1, y1)).resize(((x1 - x0) * SMOOTH, (y1 - y0) * SMOOTH), Image.Resampling.NEAREST)
        draw(ImageDraw.Draw(part), self.k * SMOOTH)
        self.picture.paste(part.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS), (x0, y0))

    def switch(self, y, on, form="iOS 26", right=0):
        w, h, knob, edge = SWITCHES[form]
        right = right or self.width - 36
        track = ("#30d158" if self.dark else "#34c759") if on else ("#39393d" if self.dark else "#e9e9eb")
        at = w - edge - knob if on else edge

        def draw(pen, k):
            pen.rounded_rectangle((4 * k, 4 * k, (4 + w) * k, (4 + h) * k), h / 2 * k, track)
            pen.rounded_rectangle(((4 + at) * k, (4 + edge) * k, (4 + at + knob) * k, (4 + h - edge) * k), (h / 2 - edge) * k, "#ffffff")

        self.smooth(right - w - 4, y - h / 2 - 4, right + 4, y + h / 2 + 4, draw)

    def status_bar(self):
        self.text(72, 28, "9:41", 20, bold=True, anchor="mm")
        self.box(self.width - 75, 20, self.width - 45, 34, None, 4, self.ink, 1.5)

    def bar(self, title, right="", back=True):
        """The top bar of a page."""
        if back:
            self.icon(34, 80, "back", 22)
        self.text(self.width / 2, 80, title, 20, bold=True, anchor="mm")
        self.text(self.width - 24, 80, right, 20, self.tint, anchor="rm")

    def tick(self, x, y, on, size=18, round=False):
        """A box or a circle to tick."""
        def draw(pen, k):
            shape = (2 * k, 2 * k, (2 + size) * k, (2 + size) * k)
            pen.rounded_rectangle(shape, size * k / (2 if round else 4), self.tint if on else None, self.tint if on else self.grey, int(1.6 * k))

        self.smooth(x - size / 2 - 2, y - size / 2 - 2, x + size / 2 + 2, y + size / 2 + 2, draw)
        if on:
            self.icon(x, y, "check", size * .62, "#ffffff")

    def rows(self, y, rows, height=52):
        """A card with rows (label, what is on the right): text, True or False for a switch, None for nothing. Returns its lower edge."""
        right = self.width - 16
        self.box(16, y, right, y + height * len(rows), self.surface, 12)
        for i, (label, value) in enumerate(rows):
            middle = y + (i + .5) * height
            self.text(36, middle, label)
            if i:
                self.pen.line([v * self.k for v in (36, y + i * height, right, y + i * height)], self.rule, max(round(self.k), 1))
            if isinstance(value, bool):
                self.switch(middle, value)
            elif value is not None:
                self.text(right - 38, middle, value, 20, self.grey, anchor="rm")
                self.icon(right - 22, middle, "forward", 14, self.pale)
        return y + height * len(rows)

    def photo(self, x0, y0, x1, y1, seed=1, contrast=1.0, light=105):
        """Like a photograph: large areas differ a lot, small ones a little, and more in brightness than in colour."""
        x0, y0, x1, y1 = (round(v * self.k) for v in (x0, y0, x1, y1))
        random, size, points = np.random.default_rng(seed), (x1 - x0, y1 - y0), 0
        for step in (3, 6, 12, 25, 50, 100, 200):
            shape = max(size[1] // step, 2), max(size[0] // step, 2)
            for share in ((1, 1, 1), (.4, 0, -.4)):
                grid = Image.fromarray(random.normal(0, 4 * step ** .5, shape).astype(np.float32)).resize(size, Image.Resampling.BICUBIC)
                points = points + np.asarray(grid)[:, :, None] * share
        self.picture.paste(Image.fromarray(np.clip(points * contrast + light, 0, 255).astype(np.uint8)), (x0, y0))

    def disc(self, x, y, size, fill, icon="", ink=None):
        """A round button."""
        self.smooth(x - size / 2 - 2, y - size / 2 - 2, x + size / 2 + 2, y + size / 2 + 2,
                    lambda pen, k: pen.ellipse((2 * k, 2 * k, (2 + size) * k, (2 + size) * k), fill))
        if icon:
            self.icon(x, y, icon, size * .45, ink)

    def glass(self, x, y, size, icon, share=.8):
        """A round button of iOS 26: what is behind it shines through blurred, and its rim hardly differs from the page."""
        x0, y0, x1, y1 = (round(v * self.k) for v in (x - size / 2, y - size / 2, x + size / 2, y + size / 2))
        behind = self.picture.crop((x0, y0, x1, y1))
        face = Image.blend(behind.filter(ImageFilter.GaussianBlur(5 * self.k)), Image.new("RGB", behind.size, "#1c1c1e" if self.dark else "#ffffff"), share)
        disc = Image.new("L", [n * SMOOTH for n in behind.size])
        ImageDraw.Draw(disc).ellipse((0, 0, *disc.size), 255)
        self.picture.paste(face, (x0, y0), disc.resize(behind.size, Image.Resampling.LANCZOS))
        self.icon(x, y, icon, size * .5)

    def tab_bar(self, tabs, selected):
        """tabs: [(icon, name)] at the lower edge."""
        for i, (icon, name) in enumerate(tabs):
            x, ink = (i + .5) * self.width / len(tabs), self.tint if i == selected else self.grey
            self.icon(x, self.height - 72, icon, 28, ink)
            self.text(x, self.height - 44, name, 14, ink, anchor="mm")

    def bubble(self, y, lines, mine):
        """A message. Returns its lower edge."""
        wide = max(font(FONTS / "segoeui.ttf", 200).getlength(line) for line in lines) / 10 + 32
        x0, h = self.width - 16 - wide if mine else 16, 26 * len(lines) + 18
        self.box(x0, y, x0 + wide, y + h, "#0a7cff" if mine else "#26262a" if self.dark else "#e9e9eb", 20)
        for i, line in enumerate(lines):
            self.text(x0 + 16, y + 22 + 26 * i, line, ink="#ffffff" if mine else None)
        return y + h

    def keyboard(self, rows=("qwertyuiop", "asdfghjkl", "zxcvbnm")):
        """Returns its upper edge."""
        top, key = self.height - 330, "#6b6b6f" if self.dark else "#ffffff"
        self.box(0, top, 500, self.height, "#2b2b2f" if self.dark else "#d1d4da")
        for i, row in enumerate(rows):
            for j, letter in enumerate(row):
                x, y = 250 + (j - (len(row) - 1) / 2) * 49, top + 45 + i * 66
                self.box(x - 21, y - 26, x + 21, y + 26, key, 7)
                self.text(x, y, letter, 28, anchor="mm")
        for x0, x1, name in ((6, 116, "123"), (124, 376, "space"), (384, 494, "return")):
            self.box(x0, top + 217, x1, top + 269, key, 7)
            self.text((x0 + x1) / 2, top + 243, name, 20, anchor="mm")
        return top

    def app(self, x, y, name, colour, icon=""):
        """An app icon with its name; x, y is its middle."""
        self.box(x - 38, y - 38, x + 38, y + 38, colour, 18)
        if icon:
            self.icon(x, y, icon, 40, "#ffffff")
        # iOS puts a soft shadow behind the name
        x0, y0 = round((x - 56) * self.k), round((y + 40) * self.k)
        part = self.picture.crop((x0, y0, x0 + round(112 * self.k), y0 + round(26 * self.k)))
        shadow = Image.new("L", part.size)
        letters, place = font(FONTS / "segoeui.ttf", round(15 * self.k)), (part.width / 2, part.height / 2)
        ImageDraw.Draw(shadow).text(place, name, 130, letters, "mm")
        part.paste("#000000", mask=shadow.filter(ImageFilter.GaussianBlur(2 * self.k)))
        ImageDraw.Draw(part).text(place, name, "#ffffff", letters, "mm")
        self.picture.paste(part, (x0, y0))

    def dim(self, share=.5):
        """What iOS does with a page behind a dialog."""
        self.picture = Image.blend(self.picture, Image.new("RGB", self.picture.size, "black"), share).filter(ImageFilter.GaussianBlur(.4))
        self.pen = ImageDraw.Draw(self.picture)


@cache
def _engine():
    return OcrEngine.try_create_from_user_profile_languages()


def read(sheet):
    """Every word on a picture as (x, y, width, height, text) in its points."""
    grey = sheet.convert("L")
    bitmap = SoftwareBitmap(BitmapPixelFormat.GRAY8, *grey.size)
    bitmap.copy_from_buffer(grey.tobytes())
    work = _engine().recognize_async(bitmap)
    work.wait(20)
    result, out = work.get_results(), []
    # With few words Windows often takes the page for a slanted one and gives the places on a page that it has turned upright
    turn, x0, y0 = math.radians(result.text_angle or 0), grey.width / 2, grey.height / 2
    for word in (w for line in result.lines for w in line.words):
        r = word.bounding_rect
        x, y = r.x + r.width / 2 - x0, r.y + r.height / 2 - y0
        x, y = x0 + x * math.cos(turn) - y * math.sin(turn), y0 + x * math.sin(turn) + y * math.cos(turn)
        out.append((x - r.width / 2, y - r.height / 2, r.width, r.height, word.text))
    return out


def words(picture):
    """The same in units, as mirrorhand.elements wants it. Small pictures are enlarged first."""
    k = picture.width / 500
    grow = max(1.33 / k, 1)
    if grow > 1:
        picture = picture.resize((round(picture.width * grow), round(picture.height * grow)), Image.Resampling.BICUBIC)
    return [(x / k / grow, y / k / grow, w / k / grow, h / k / grow, text) for x, y, w, h, text in read(picture)]


# ---------- Whole pages ----------

def settings(size=SIZES[0], dark=False, hotspot=True):
    p = Page(size, dark)
    p.status_bar()
    p.bar("Settings", "Edit")
    y = p.rows(130, [("Airplane Mode", False), ("Wi-Fi", "Home network"), ("Bluetooth", "On"), ("Personal Hotspot", hotspot)])
    p.text(36, y + 20, "Other devices see this phone while the settings", 15, p.grey)
    p.text(36, y + 39, "are open, and only then.", 15, p.grey)
    p.rows(y + 70, [("Notifications", ""), ("Battery", "87"), ("Sign out", None)])
    return p


LIST = ("Airplane Mode", "Wi-Fi", "Bluetooth", "Cellular", "Battery", "General", "Accessibility", "Camera", "Control Center", "Display",
        "Home Screen", "Search", "Siri", "Passcode", "Wallpaper", "Notifications", "Sounds", "Focus", "Screen Time")


def scrolled(size=SIZES[0], dark=False, soft=3.0):
    """A list that goes on under the bars at both edges, where iOS 26 blurs and fades it. Also returns the rows there, as if they had been read."""
    p = Page(size, dark)
    p.rows(-24.5, [(name, i % 2 == 1 if i < 2 or i > 16 else "On" if i == 2 else None) for i, name in enumerate(LIST)], 59.5)
    under = [(36, 5 + i * 59.5 - 8, 10 * len(name), 18, name) for i, name in enumerate(LIST) if i < 2 or i == 18]
    if soft:
        faded = Image.blend(p.picture.filter(ImageFilter.GaussianBlur(soft * p.k)), Image.new("RGB", size, p.ground), .4)
        edge = np.minimum(np.arange(size[1]), np.arange(size[1])[::-1]) / p.k  # units to the nearer edge: 88 of them are blurred, 24 more a little
        share = np.clip((112 - edge) / 24, 0, 1) * 255
        p.picture.paste(faded, (0, 0), Image.fromarray(np.repeat(share.astype(np.uint8)[:, None], size[0], 1)))
    p.status_bar()
    p.text(250, 82, "Settings", 20, bold=True, anchor="mm")
    p.box(34, p.height - 82, 466, p.height - 38, "#2c2c2e" if dark else "#ffffff", 22)
    p.icon(62, p.height - 60, "search", 20)
    p.text(88, p.height - 60, "Find", 20, p.grey)
    return p, under


def start(size=SIZES[0], dark=False, selected=0):
    p = Page(size, dark, None if dark else "#ffffff")
    p.status_bar()
    p.bar("Today", back=False)
    p.icon(p.width - 30, 80, "add", 24, p.tint)
    p.text(24, 150, "Good morning", 34, bold=True)
    p.text(24, 196, "Three things are due before noon today.", 20, p.grey)
    p.tab_bar([("home", "Home"), ("search", "Search"), ("bell", "Alerts"), ("person", "Profile")], selected)
    return p


TALK = (("Are you coming tonight?",), ("Yes, I will be there at", "seven. Shall I bring", "something to drink?")),


def chat(size=SIZES[0], dark=False, name="Anna", talk=TALK):
    p = Page(size, dark, None if dark else "#ffffff")
    p.status_bar()
    p.bar(name)
    p.icon(p.width - 34, 80, "camera", 26, p.tint)
    y = 128
    for theirs, mine in talk:
        y = p.bubble(y + 12, theirs, False)
        y = p.bubble(y + 12, mine, True)
    y = p.height - 60
    p.disc(40, y, 44, "#2c2c2e" if dark else "#e9e9eb", "add")
    p.box(76, y - 22, p.width - 16, y + 22, None, 22, p.rule, 1.5)
    p.text(96, y, "Message", 20, p.grey)
    p.icon(p.width - 40, y, "microphone", 22, p.grey)
    return p


def photos(size=SIZES[0], dark=False, across=3, gap=2.5, picker=False):
    """Photos edge to edge. Also returns the middle of those that are whole: a picker shows them in a sheet, the library under its title and tabs."""
    p, side = Page(size, dark, None if dark else "#ffffff"), (500 - gap * (across - 1)) / across
    top = 190 if picker else -40
    whole = []
    for i in range(across * int((p.height - top) // (side + gap) + 1)):
        x, y = i % across * (side + gap), top + i // across * (side + gap)
        p.photo(x, max(y, 0), min(x + side, 500), min(y + side, p.height), i, 1 + i % 3 / 2, 60 + i * 37 % 110)
        if y > 130 and y + side < p.height - 110:
            whole.append((x + side / 2, y + side / 2))
    p.status_bar()
    if picker:
        p.text(40, 90, "Cancel", 20, p.tint)
        p.text(250, 90, "Photos", 20, bold=True, anchor="mm")
        p.box(20, 120, 480, 164, p.surface, 14)
        p.icon(44, 142, "search", 20, p.grey)
        p.text(66, 142, "People, places", 20, p.grey)
    else:
        p.text(24, 90, "Library", 34, "#ffffff", bold=True)
        p.disc(460, 88, 44, "#5a5a60", "more", "#ffffff")
        p.box(60, p.height - 92, 440, p.height - 30, p.surface, 31)
        for x, name in (110, "Library"), (250, "Albums"), (390, "Search"):
            p.text(x, p.height - 61, name, 17, bold=True, anchor="mm")
    return p, whole


def video(size=SIZES[0], dark=False, seed=3):
    """A film with round buttons on it, and what belongs to it below."""
    p = Page(size, dark, None if dark else "#ffffff")
    p.status_bar()
    p.photo(0, 62, 500, 343, seed)
    p.disc(250, 200, 72, "#333338", "play", "#ffffff")
    p.disc(40, 100, 44, "#333338", "close", "#ffffff")
    p.text(20, 380, "How bridges are built", 24, bold=True)
    p.text(20, 412, "1.2 million views", 17, p.grey)
    for x, name in (40, "heart"), (110, "share"), (180, "download"):
        p.icon(x, 460, name, 26)
    return p


def dialog(size=SIZES[0], dark=False, dimmed=True):
    p = Page(size, dark)
    p.bar("Settings")
    p.rows(130, [("Airplane Mode", False), ("Wi-Fi", "Home network"), ("Bluetooth", "On"), ("Battery", "87"), ("Privacy", "")])
    p.rows(420, [("General", ""), ("Sounds", ""), ("Display", "")])
    if dimmed:
        p.dim(.48 if dark else .2)
    p.status_bar()  # iOS never dims it
    pill = "#48484a" if dark else "#e9e9eb"
    p.box(80, 440, 420, 650, "#2c2c2e" if dark else "#ffffff", 34)
    p.text(250, 480, "Delete this photo?", 21, bold=True, anchor="mm")
    p.text(250, 512, "You cannot undo it.", 17, anchor="mm")
    p.box(100, 560, 244, 616, pill, 28)
    p.box(256, 560, 400, 616, pill, 28)
    p.text(172, 588, "Cancel", 20, anchor="mm")
    p.text(328, 588, "Delete", 20, "#ff6961" if dark else "#d70015", anchor="mm")
    return p


def privacy(size=SIZES[0], dark=False, bright=True, wide=True):
    """A page of the settings with a card at the top: symbol, title, a longer text that ends with a link.

    bright: with a title, a back button and rows in full brightness. Without them the card is the brightest thing on the page.
    wide: the card is as wide as cards are, else as narrow as a dialog.
    """
    p = Page(size, dark)
    p.status_bar()
    if bright:
        p.disc(49, 80, 50, "#1c1c1e" if dark else "#ffffff")
        p.icon(48, 80, "back", 24)
    x, y = (24, 158) if wide else (60, 380)
    p.box(x, y, 500 - x, y + 254, p.surface, 26)
    p.box(x + 23, y + 18, x + 93, y + 88, "#8e8e93", 16)
    p.icon(x + 58, y + 53, "person", 44, "#ffffff")
    p.text(x + 23, y + 121, "Privacy & Security", 25, bold=True)
    first = "Decide which apps may use your data," if wide else "Decide which apps may use"
    for i, line in enumerate((first, "your place, your camera or your", "microphone, and manage the")):
        p.text(x + 23, y + 152 + 25 * i, line, 19, p.grey)
    p.text(x + 23, y + 227, "protections.", 19, p.grey)
    p.text(x + 130, y + 227, "More about this ...", 19, p.tint)
    rows = [("Location", "3 always"), ("Tracking", ""), ("Calendar", "1 app")]
    if bright:
        p.rows(y + 294, rows)
    else:
        p.text(36, 700 if wide else 330, "All settings of this page are", 17, p.grey)
        p.text(36, 724 if wide else 354, "managed by your school.", 17, p.grey)
    return p


PLACES = ("Bern", "2", 6, -2), ("Oslo", "-4", 0, -8), ("Cairo", "19", 24, 13), ("Lima", "30", 31, 20), ("Rome", "7", 11, 3)


def weather(size=SIZES[0], dark=True):
    """Places with their temperature: single digits and a small ring, which recognition likes to take for a zero."""
    p = Page(size, dark)
    p.status_bar()
    p.text(24, 84, "Weather", 32, bold=True)
    p.disc(452, 84, 48, p.surface, "more")
    for i, (place, now, high, low) in enumerate(PLACES):
        y = 124 + i * 130
        p.box(16, y, 484, y + 118, "#33415c", 22)
        p.text(36, y + 30, place, 25, "#ffffff", bold=True)
        p.text(36, y + 94, "Cloudy", 16, "#ffffff")
        p.text(466, y + 38, f"{now}°", 54, "#ffffff", anchor="rm")
        p.text(464, y + 94, f"H:{high}° L:{low}°", 16, "#ffffff", bold=True, anchor="rm")
    return p


def forecast(size=SIZES[0], now="3", dark=True):
    """One place, with its temperature in very large digits."""
    p = Page(size, dark)
    p.status_bar()
    p.text(250, 120, "Bern", 40, anchor="mm")
    p.text(256, 206, f"{now}°", 118, anchor="mm")
    p.text(250, 288, "Cloudy", 24, p.grey, anchor="mm")
    return p


def date(size=SIZES[0], dark=False, step=58):
    """A month to choose a day from, in the lower half: small signs in even rows, like a keyboard."""
    p = Page(size, dark)
    p.status_bar()
    p.bar("New event", "Add")
    p.rows(130, [("Title", None), ("Starts", "4 May")])
    top = p.height - 460
    p.box(16, top, 484, top + 420, p.surface, 24)
    p.text(40, top + 34, "May 2026", 20, bold=True)
    for i, name in enumerate(("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")):
        p.text(250 + (i - 3) * step, top + 78, name, 13, p.grey, bold=True, anchor="mm")
    for day in range(1, 32):
        i = day + 3
        p.text(250 + (i % 7 - 3) * step, top + 124 + i // 7 * 56, str(day), 22, p.tint if day == 4 else None, anchor="mm")
    return p


def note(size=SIZES[0], dark=False):
    p = Page(size, dark, None if dark else "#ffffff")
    p.status_bar()
    p.bar("New note", "Done")
    p.text(24, 150, "Milk, bread and apples")
    p.keyboard()
    return p


def calculator(size=SIZES[0], result="1284"):
    p = Page(size, True)
    p.status_bar()
    p.text(470, 330, result, 80, anchor="rm")
    for i, row in enumerate(["C±%÷", "789×", "456−", "123+", "+0.="]):
        for j, key in enumerate(row):
            x, y, light = 68 + j * 121, 460 + i * 121, i == 0 and j < 3
            p.disc(x, y, 106, "#ff9f0a" if j == 3 else "#a5a5a5" if light else "#333336")
            p.text(x, y, key, 48, "#000000" if light else "#ffffff", anchor="mm")
    return p


def browser(size=SIZES[0], dark=False):
    p = Page(size, dark, None if dark else "#ffffff")
    p.status_bar()
    surface = "#1c1c1e" if dark else "#e9e9eb"
    p.box(16, 64, 400, 108, surface, 14)
    p.icon(40, 86, "search", 20, p.grey)
    p.text(62, 86, "Search in all chats", 20, p.grey)
    p.icon(376, 86, "microphone", 20, p.grey)
    p.text(420, 86, "Cancel", 19, p.tint)
    y = p.height - 60
    p.box(80, y - 24, 420, y + 24, surface, 24)
    p.text(250, y, "example.com", 20, anchor="mm")
    p.icon(392, y, "refresh", 20)
    p.icon(40, y, "back", 22)
    p.icon(460, y, "more", 24)
    return p


def with_corner_button(size=SIZES[0], dark=False, behind="", share=.8, icon="back", y=81):
    """The round button of glass in the corner. Once a page is scrolled a little, there is something else under it.

    behind: «large title», «title» (scrolled under the button and blurred by the bar), «list», «photo», «app» (the picture of an app
    in a card), «bright» or «colours», else an even page.
    """
    p = Page(size, dark)
    if behind == "title":
        p.text(36, 62, "Accessibility", 34, bold=True)
        bar = 0, 0, p.picture.width, round(112 * p.k)
        p.picture.paste(p.picture.crop(bar).filter(ImageFilter.GaussianBlur(4 * p.k)), bar)
        p.rows(150, [("Airplane Mode", False), ("Wi-Fi", "Home"), ("Bluetooth", "On")])
    if behind == "photo":
        p.photo(0, 0, p.width, 320, 4)
    if behind == "list":
        p.rows(100, [("Airplane Mode", False), ("Wi-Fi", "Home"), ("Bluetooth", "On")])
    if behind == "large title":
        p.text(36, 150, "Accessibility", 34, bold=True)
    if behind in ("app", "bright", "colours"):
        p.box(16, -40, p.width - 16, 330, p.surface, 30)
        p.box(48, 68, 118, 138, "#8e8e93" if behind == "app" else "#f4f4f6", 16)
        for i, colour in enumerate(("#ff3b30", "#ff9500", "#34c759", "#5856d6") if behind == "colours" else ()):
            p.box(20 + i * 18, 52, 38 + i * 18, 112, colour)
        p.icon(83, 103, "person", 44, "#ffffff" if behind == "app" else "#1c1c1e")
    p.glass(49, y, 50, icon, share)
    if y > 60:
        p.status_bar()
    else:  # with a home button the clock is in the middle of a lower bar
        p.text(p.width / 2, 12, "9:41", 14, bold=True, anchor="mm")
    return p


GOODS = ["Apples", "Bread", "Butter", "Cheese", "Coffee", "Flour", "Honey", "Lemons", "Onions", "Pasta", "Pepper", "Rice", "Sugar", "Tomatoes"]


def article(size=SIZES[0], dark=False, shift=0, small=True):
    """A long list in Safari that goes on under its bar. While somebody scrolls the bar is small, a pill of glass with only the address.
    In full it has buttons, and the page ends a little above it.

    Also returns the rows that can surely be read in full, and those that surely cannot.
    """
    p = Page(size, dark, "#000000" if dark else "#ffffff")
    glass, rim = ("#1d1d1f", "#48484a") if dark else ("#fafafa", "#f0f0f0")
    middle, half, wide = (p.height - 35, 18, 68) if small else (p.height - 67, 32, p.width / 2 - 36)
    top = middle - half - (0 if small else 17)
    free, cut = [], []
    for i, goods in enumerate(GOODS):
        y, text = 160 + shift + i * 70, f"{goods} from the corner shop"
        p.text(20, y, text)
        p.box(20, y + 34, p.width - 20, y + 35, p.rule)
        if y + 18 < top or small and middle + half + 10 < y < p.height - 18:
            free.append(text)
        elif top - 4 < y < p.height + 4:
            cut.append(text)
    if not small:
        p.box(0, top, p.width, p.height, "#000000" if dark else "#ffffff")
    p.box(p.width / 2 - wide, middle - half, p.width / 2 + wide, middle + half, glass, half, rim)
    p.text(p.width / 2, middle, "example.com", 14 if small else 20, anchor="mm")
    if not small:
        p.icon(66, middle, "back", 22)
        p.icon(p.width - 66, middle, "more", 24)
    p.status_bar()
    return p, free, cut


APPS = [("Mail", "#1e88ff", "send"), ("Calendar", "#e04a3c", "check"), ("Photos", "#f5f5f5", ""), ("Camera", "#8a8a90", "camera"),
        ("Maps", "#34b45a", "forward"), ("Clock", "#202024", "refresh"), ("Weather", "#3fa0f0", "star"), ("Notes", "#f0c040", "edit"),
        ("Stocks", "#101014", ""), ("Books", "#ff8a1e", ""), ("Wallet", "#303034", ""), ("Settings", "#7a7a80", "settings")]


def search_field(p, sign="", typed="", offer="", marked=False, cursor=False, hint="Search", y=0):
    """The field of the search of iOS at the lower edge, or with its middle at y. sign: another icon instead of its magnifier, as in the fields of apps."""
    y, x = y or p.height - 71, 76.5
    p.box(33, y - 25, p.width - 33, y + 25, "#3a3c44" if p.dark else "#ffffff", 25)
    if sign in ICONS:
        p.icon(57, y, sign, 24)
    elif not sign:
        def lens(pen, k):
            pen.ellipse((2 * k, 2 * k, 16 * k, 16 * k), outline=p.ink, width=round(2.4 * k))
            pen.line((14 * k, 14 * k, 20.5 * k, 20.5 * k), p.ink, round(2.6 * k))

        p.smooth(46, y - 11, 69, y + 12, lens)
    end = x + font(FONTS / "segoeui.ttf", round(20 * p.k)).getlength(typed) / p.k
    if marked:  # with a round handle at the upper left and at the lower right
        p.box(x - 1, y - 14, end + 1, y + 14, "#2f4f7f" if p.dark else "#c5dcfb")
        for at, up in (x - 1, -18), (end + 1, 18):
            p.box(at - 1, y - 15, at + 1, y + 15, p.tint)
            p.disc(at, y + up, 11, p.tint)
    p.text(x, y, typed or hint, 20, p.ink if typed else p.grey)
    p.text(end, y, offer if typed else "", 20, p.grey)
    p.icon(p.width - 55, y, "close" if typed else "microphone", 16 if typed else 22, p.grey)
    if cursor:
        p.box(end, y - 13, end + 2.5, y + 13, p.tint)


def search(size=SIZES[0], dark=False, found=(), y=0, **field):
    """The search of the iPhone, opened with the keys: the apps it has found in a row, its field at the lower edge.
    y: the field has its middle here, near the upper edge, and everything else begins below it."""
    p = Page(size, dark, "#23252c" if dark else "#d8d8de")
    p.status_bar()
    top = 52 if y else 0
    p.text(24, 80 + top, "Top hits" if found else "Suggestions", 15, p.grey, bold=True)
    for i, name in enumerate(found):
        x = 87 + i * (p.width - 52) / 4
        p.app(x, 160 + top, "", "#5577cc")
        p.text(x, 213 + top, name, 15, anchor="mm")
    search_field(p, y=y, **field)
    return p


def todo(size=SIZES[0], dark=False, round=False, done=(1,)):
    """A list to tick off, as in a widget."""
    p = Page(size, dark)
    p.status_bar()
    p.box(16, 72, 484, 330, p.surface, 26)
    p.icon(46, 102, "back", 14)
    p.text(66, 102, "Groceries", 18, bold=True)
    p.icon(452, 102, "add", 22, p.tint)
    for i, name in enumerate(("Bread", "Milk and butter for the cake", "Six apples", "Coffee")):
        p.tick(50, 146 + i * 46, i in done, 22 if round else 18, round)
        p.text(76, 146 + i * 46, name, 18)
    return p


def home(size=SIZES[0], seed=1, contrast=1.0, apps=APPS, dock=4):
    """The home screen on a photo: three rows of apps, and the dock without names."""
    p = Page(size, True)
    p.photo(0, 0, p.width, p.height, seed, contrast)
    p.status_bar()
    for i, app in enumerate(apps):
        p.app(p.width / 2 + (i % 4 - 1.5) * p.width * .23, 110 + i // 4 * 124, *app)
    if dock:  # on a pale panel that lets the photo through
        k, y = p.k, p.height
        place = [round(v * k) for v in (12, y - 142, p.width - 12, y - 38)]
        part = p.picture.crop(place).filter(ImageFilter.GaussianBlur(24 * k))
        mask = Image.new("L", part.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, part.width - 1, part.height - 1), 36 * k, 255)
        p.picture.paste(Image.blend(part, Image.new("RGB", part.size, "white"), .25), place[:2], mask)
    for i, colour, icon in zip(range(dock), ("#2fc05a", "#2a7cf0", "#f04a6a", "#3a3a40"), ("person", "search", "play", "chat"), strict=False):
        p.app(p.width / 2 + (i - (dock - 1) / 2) * p.width * .23, p.height - 90, "", colour, icon)
    return p


def over_the_air(picture, quality=70):
    """As it comes over the air: with less colour than brightness, and a little blurred."""
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=quality, subsampling=2)
    return Image.open(out).convert("RGB")


def _wrapped(words, letters, wide):
    lines = [[]]
    for word in words:
        if lines[-1] and letters.getlength(" ".join([*lines[-1], word])) > wide:
            lines.append([])
        lines[-1].append(word)
    return lines


def marked_page(paragraphs, first, last, *, size=SIZES[0], dark=False, tint="blue", share=.2, letters=20, ground=None, left=24, right=476, top=150, tight=False,
                into=0, knob=19, short=0):
    """A page with a text that is marked from the first to the last of these words, counted over all paragraphs. Measured with iOS 26: the marking
    covers the line, a handle of 2 stands at both ends, with a knob of 19 above the first and below the last one, a fifth of it over the line. The
    bar is a little darker. Without the soft shadow of the knob. knob: another size, assumed for an older iOS.
    tight: marked only as far as the writing goes, as in Safari. into: it begins after so many letters of the first word. short: without
    so many signs at the end of the last one.
    -> Page, the marked text"""
    page = Page(size, dark, ground or ("#000000" if dark else "#ffffff"))
    page.status_bar(), page.bar("Notes")
    k, writing, high, tint = page.k, font(FONTS / "segoeui.ttf", round(letters * page.k)), letters * 1.32, TINTS[tint][dark]
    fill = tuple(round(g + share * (t - g)) for g, t in zip(ImageColor.getrgb(page.ground), ImageColor.getrgb(tint), strict=True))
    rows, marks, text, n, y = [], [], "", 0, top
    for paragraph in paragraphs:
        for line in _wrapped(paragraph.split(), writing, (right - left) * k):
            a, b = max(first - n, 0), min(last - n, len(line) - 1)
            if a <= b:
                x0 = left + writing.getlength(" ".join([*line[:a], ""]) if a else "") / k + (writing.getlength(line[a][:into]) / k if first >= n else 0)
                begins, ends = first >= n, last < n + len(line)
                part = " ".join(line[:b + 1])
                x1 = left + writing.getlength(part[:-short] if short and ends else part) / k
                marks.append((y, x0, x1 if ends or tight else right, begins, ends))
                text += (" " if text and not text.endswith("\n") else "") + " ".join(line[a:b + 1])
            rows.append((y, line))
            n, y = n + len(line), y + high
        text += "\n" if text and last >= n else ""
    for y, x0, x1, *_ in marks:
        page.box(x0, y - high / 2, x1, y + high / 2, fill)
    for y, line in rows:
        page.text(left, y, " ".join(line), letters)
    half, room = knob / 2, knob + 3
    dim = tuple(round(.85 * c) for c in ImageColor.getrgb(tint))
    for y, x0, x1, begins, ends in marks:
        for shown, x, middle in (begins, x0, room - .3 * knob), (ends, x1, room + high + .3 * knob):
            if shown:
                def draw(pen, s, middle=middle):
                    pen.rectangle(((room - 1) * s, room * s, (room + 1.3) * s, (room + high) * s), dim)
                    pen.ellipse(((room - half) * s, (middle - half) * s, (room + half) * s, (middle + half) * s), tint)

                page.smooth(x - room, y - high / 2 - room, x + room, y + high / 2 + room, draw)
    return page, text.strip()
