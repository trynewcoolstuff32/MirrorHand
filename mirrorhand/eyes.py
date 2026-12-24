# SPDX-License-Identifier: FSL-1.1-MIT
"""Sees the screen: waits until it holds still, reads it, and does neither twice for the same picture.

Measured on an iPhone: a touch shows its first effect after 120 to 300 ms, and a page slides in for 400 to 800 ms. A
still screen sends either equal pictures, up to 60 in a second, or none at all for a minute. So it holds still once
100 ms of pictures were the same, or once none has come for longer than any gap within a movement.
"""

import math
import time
from collections import deque

import numpy as np
from PIL import Image

from mirrorhand import devices, elements, ocr
from mirrorhand.frames import Frames
from mirrorhand.model import WIDTH, PhoneError, Screen

QUIET = 0.1  # s of equal pictures
REACT = 0.6  # s until a touch must have shown an effect
LIMIT = 3.0  # s to wait for a screen that moves all over
STEADY = 1.0  # s; what goes on moving in one place for so long is a film and no longer counts. An app that opens takes 0.8
GAP = 0.2  # s; within a movement the longest gap between two pictures was 65 ms
COARSE = 2  # units of WIDTH between two compared points
# Units at the upper edge in which a new minute, a running call and the bars of the music beside the camera say nothing about the page.
# The second is that of the models with a Home button
BAR, SHORT_BAR = 62, 27
LOUD = 20  # grey levels; less is noise of the video
FEW, NARROW = 6, 3  # points; a blinking cursor and a scroll bar are narrower, a digit and a tick are not
WHOLE = 0.6  # of the fields below: a film of this size is watched, not worked around. Or a list that glides on: it is no film, but few of its points change
SPINNER = 0.02  # of the screen: something this small that moves all the time says that a page is loading
BRIEF = 0.3  # s after which something this small counts as moving all the time; a switch takes less
CURSOR = 3, 5, 25  # points; the blinking line where one can write is at most so wide, at least and at most so high
GRID = 20, 10  # fields from top to bottom and from left to right
MUCH = 0.2  # of these fields: another page, or the same one moved. A button or a row that lights up touches fewer
SOME = 0.05  # of these fields between two pictures that hold still: another page too, there are some with next to nothing on them
APART = 5  # points without a change from top to bottom between two places that do not belong together
EMPTY = 3  # elements; an app that is starting shows fewer
LOADING = 2.0  # s to wait for its content
UNSEEN = 0.5  # s without a look; if the picture has changed meanwhile, somebody may have turned the iPhone from one side to the other
ALIKE = 0.08  # between long / short of a picture and of the display: AirPlay rounds to whole pixels, and a film as wide as a screen is 0.2 off


def shows_screen(model, width, height):
    """Whether a picture of this shape can be the screen of this iPhone, upright or on its side. True if the model is not known.

    An app such as Reddit takes the PC for a television and sends only its video. On the models with a Home button that has the same shape."""
    shape = max(width, height) / min(width, height)
    return model not in devices.MODELS or any(abs(d.points[1] / d.points[0] - shape) < ALIKE for d in devices.MODELS[model].displays)


def _small(pixels):
    step = max(1, round(COARSE * pixels.shape[1] / WIDTH))
    return pixels[::step, ::step, 1].astype(np.int16)


def _top(small):
    """So many rows belong to the bar with the time. There is none if the iPhone lies on its side."""
    h, w = small.shape
    return 0 if w > h else round((SHORT_BAR if h < 2 * w else BAR) * w / WIDTH)


def _matters(points):
    """Whether so many points differ, and next to each other, that it is more than a cursor."""
    return points.sum() >= FEW and np.convolve(points.any(0), np.ones(NARROW), "valid").max() >= NARROW


def _is_cursor(points):
    """Whether nothing differs but one thin upright line. At the right edge that is a scroll bar."""
    rows, columns = (np.flatnonzero(points.any(axis)) for axis in (1, 0))
    if not rows.size or columns[-1] > points.shape[1] - 2 * CURSOR[0]:
        return False
    high = rows[-1] - rows[0] + 1
    return columns[-1] - columns[0] < CURSOR[0] and CURSOR[1] <= high <= CURSOR[2] and rows.size > 0.8 * high


def _wider(points):
    """The same points and everything within 8 of them."""
    out = points.copy()
    for shift in (1, 2, 4, 1):
        for axis in (0, 1):
            out = out | np.roll(out, shift, axis) | np.roll(out, -shift, axis)
    return out


def _spread(points):
    """The part of the screen between the outermost of these points. A dark page that slides in changes few of them, but everywhere."""
    if not points.any():
        return 0.0
    rows, columns = (np.flatnonzero(points.any(axis)) for axis in (1, 0))
    return (rows[-1] - rows[0] + 1) * (columns[-1] - columns[0] + 1) / points.size


def _reach(points):
    """In how many fields of the grid something differs. Counting points would not do: on a dark page that slides in they are few."""
    down, across = (size // n for size, n in zip(points.shape, GRID, strict=True))
    return points[: down * GRID[0], : across * GRID[1]].reshape(GRID[0], down, GRID[1], across).any((1, 3)).mean()


def _image(pixels):
    return Image.fromarray(pixels[:, :, 2::-1].copy())


class Eyes:
    def __init__(self, frames=None, read=ocr.read, find=elements.find):
        self.frames, self._read, self._find = frames or Frames(), read, find
        self.meanwhile = lambda: None  # called before each picture that is waited for; whatever it raises ends the waiting
        self.count, self.arrived = 0, 0.0  # of the newest picture
        self.moved = 0.0  # when something last moved
        self.turned = 0.0  # when much of the screen last changed at once
        self.restless = False  # the whole screen moves all the time, as in a film
        self._frame = None  # the newest one whose content was new
        self._all = None  # the screen in this frame
        self._now = self._then = None  # the same without the bar with the time, and how it was in the frame that last moved
        self._since = 0.0  # since when it has been moving without a pause
        self._trail = deque(maxlen=200)  # (when, which points) of the last movements
        self._film, self._filmed = None, 0.0  # points that move all the time and do not count, and when they last did
        self._small = False  # they are no more than a spinner
        self._screen, self._read_at, self._known_as = None, -1.0, None  # what was read, self.moved at that time, and (time, screen) of that frame
        self.fitted = 0.0  # of sizes: with this one something was where it was looked for
        self.turnable = 0.0  # when the iPhone was last upright, or may have been turned while nobody looked
        self._looked = -math.inf

    @property
    def height(self):
        """Of the screen, in units of WIDTH."""
        if not self._frame:
            self.look()
        h, w = self._frame.pixels.shape[:2]
        return h * WIDTH / w

    @property
    def scale(self):
        """Pixels of picture() for each unit."""
        return self._frame.pixels.shape[1] / WIDTH

    @property
    def sizes(self):
        """How much larger things may be here than on the iPhone they were measured on. Several answers if the model is not known, first what has fitted.
        On its side the same iPhone has more points across, so everything on it is smaller in units."""
        h, w = self._frame.pixels.shape[:2]
        sizes = tuple(size * min(1, h / w) for size in devices.larger(self.frames.info()["model"], w, h))
        return (self.fitted, *sizes) if len(sizes) > 1 and self.fitted else sizes

    @property
    def larger(self):
        """The one that counts."""
        sizes = self.sizes
        return sizes[0] if len(sizes) == 1 or self.fitted else 1.0

    @property
    def busy(self):
        """Something small has been moving all the time: probably the page is still loading."""
        return self._film is not None and self._small

    @property
    def only_video(self):
        """An app sends its video instead of the screen. What a touch would hit then, nobody sees."""
        h, w = self._frame.pixels.shape[:2]
        return not shows_screen(self.frames.info()["model"], w, h)

    def need_screen(self):
        """For everything that reads or touches: fails if the newest picture is only a video."""
        if self.only_video:
            raise PhoneError("VIDEO_ONLY", "the app sends only its video, so nobody sees the screen and nothing can be touched: home, or wait until it ends")

    # Movement

    def expect(self, since):
        """Something has been touched: what moves from now on is its effect. Else typing, a list and an app that opens would together look like a film."""
        self._since = max(self._since, since)

    def look(self):
        """Take in the newest picture."""
        now = time.perf_counter()
        self.count, self.arrived, changed = self.frames.latest()
        new = not self._frame or changed != self._frame.changed or self.count < self._frame.count
        if new:
            self._frame = self.frames.read()
            before, self._all = self._now, _small(self._frame.pixels)
            self._now = self._all[_top(self._all):]
            self._compare(before)
        elif self._film is not None and self._known() - self._filmed > STEADY:
            self._film = None  # it has ended: what stands there now counts
            self._compare(self._now)
        if self.height >= WIDTH or new and now - self._looked > UNSEEN:
            self.turnable = now
        self._looked = now

    def _compare(self, before):
        now, when = self._now, self._frame.time
        if self._then is None or self._then.shape != now.shape:
            self._film, self.fitted, what = None, 0.0, np.ones(now.shape, bool)
        else:
            what = self._differing(self._then)
            if self._film is not None and _matters(self._film & (np.abs(now - before) > LOUD)):
                self._filmed = when
            if not _matters(what):
                return
        if _reach(what) > MUCH:
            self.turned, self._film = when, None  # another page, or this one has been scrolled
        if when - self.moved > GAP:  # not QUIET: a spinner that turns in eight steps a second is still for a little longer than that
            self._since = when
        self._then, self.moved = now, when
        self._trail.append((when, what))

    def _differing(self, other):
        loud = np.abs(self._now - other) > LOUD
        return loud if self._film is None else loud & ~self._film

    def _known(self):
        """Until when we know what the screen looked like."""
        now = time.perf_counter()
        return now if now - self.arrived > GAP else self.arrived

    def _next(self):
        self.meanwhile()
        self.frames.wait(self.count, 0.1)
        self.look()

    def settle(self, limit=LIMIT):
        """Wait until the screen holds still, apart from a film on it. False if all of it goes on moving."""
        self.look()
        end = time.perf_counter() + (STEADY if self.restless else limit)
        while self._known() - self.moved < QUIET:
            if self.only_video:
                return False
            if self._is_film():
                break
            if time.perf_counter() > end:
                self.restless = True
                return False
            self._next()
        self.restless = False
        return True

    def _is_film(self):
        """Something has been moving in one place for a while. From now on it does not count."""
        for long, back, size, measure in (BRIEF, BRIEF, SPINNER, _spread), (STEADY, STEADY / 2, WHOLE, _reach):
            if self.moved - self._since < long:  # not self.arrived: a line that fades in stands still before anybody has seen that
                return False
            points = [p for t, p in self._trail if self.arrived - t < back and p.shape == self._now.shape]
            area = np.any(points, 0) if points else np.zeros(self._now.shape, bool)
            if measure(area) <= size:
                area = _wider(area)
                if measure is _spread:
                    area = _wider(area)  # of a spinner only some of the spokes have been seen turning
                self._small = measure is _spread and (self._film is None or self._small)  # not from its points: with those around it the large one is too large
                self._film = area if self._film is None else self._film | area
                self._filmed = self.arrived
                return True
        return False

    def reacts(self, since, timeout=REACT, much=False):
        """Wait until something moves in a picture that came after since. False if nothing does. much: only another page counts."""
        self.look()
        while (self.turned if much else self.moved) <= since:
            if self._known() >= since + timeout:
                return False
            self._next()
        return True

    @property
    def still(self):
        """The screen as it is now, for differs()."""
        return self._now

    def differs(self, before, share=0.0):
        """Whether it looks different than before. share: in more than so many of the fields, such as SOME."""
        if before.shape != self._now.shape:
            return True
        what = self._differing(before)
        return bool(_reach(what) > share if share else _matters(what))

    def blinks(self, before, seconds):
        """Whether within so many seconds a cursor comes or goes that was or was not there before, and nothing else happens."""
        end = time.perf_counter() + seconds
        while before.shape == self._now.shape:
            if _is_cursor(self._differing(before)):
                return True
            if time.perf_counter() >= end:
                break
            self._next()
        return False

    def places(self, before):
        """Where it looks different than before, from top to bottom: [(left, right)] in units."""
        what = self._differing(before)
        rows = np.flatnonzero(what.any(1))
        parts = np.split(rows, np.flatnonzero(np.diff(rows) > APART) + 1) if rows.size else ()
        columns = [np.flatnonzero(what[part].any(0)) for part in parts]
        return [(c[0] * WIDTH / what.shape[1], (c[-1] + 1) * WIDTH / what.shape[1]) for c in columns]

    # Reading

    def screen(self, limit=LIMIT, loaded=True):
        """What is on the screen once it holds still. Costs nothing if nothing has moved since the last call.
        loaded: if there is next to nothing on it, wait for its content."""
        self._see(limit)
        end = time.perf_counter() + limit  # an empty page can shimmer for ever
        while loaded and len(self._screen.elements) < EMPTY and time.perf_counter() < end and self.reacts(self.moved, LOADING):
            self._see(limit)
        return self._screen

    def _is_old(self):
        """Whether something has changed since the last reading that is no movement: a film, a number that goes up all the time, the clock."""
        when, seen = self._known_as
        return self._frame.time - when > STEADY and _matters(np.abs(self._all - seen) > LOUD)

    def forget(self):
        """The next screen() reads the newest picture anew, though nothing has moved that counts."""
        self._read_at = -1.0

    def _see(self, limit):
        self.settle(limit)
        self.need_screen()
        if self._read_at == self.moved and not self._is_old():
            return
        frame = self._frame
        self._read_at, self._known_as = self.moved, (frame.time, self._all)
        picture = _image(frame.pixels)
        lines = self._read(picture)
        found, notes = self._find(picture, [word for line in lines for word in line.words], ocr.words, self.larger)
        self._screen = Screen(found, self.height, picture, frame.count, time.time(), tuple(lines), notes)

    def picture(self, box=None):
        """The newest picture or a part of it, without waiting."""
        self.look()
        pixels = self._frame.pixels
        if box:
            k = pixels.shape[1] / WIDTH
            x0, y0, x1, y1 = (max(0, round(v * k)) for v in box)
            pixels = pixels[y0:y1, x0:x1]
        return _image(pixels)
