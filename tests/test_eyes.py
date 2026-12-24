# SPDX-License-Identifier: FSL-1.1-MIT
"""Seeing whether the screen holds still, on pictures in real shared memory that move as those of an iPhone do.

The time is that of tests/clock.py: it goes on only while the eyes wait, so a slow PC changes no result.
"""

import ctypes
import os
import sys
import unittest
from functools import cache
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand import devices, elements, eyes, ocr
from mirrorhand.eyes import Eyes
from mirrorhand.frames import ASLEEP, Publisher
from mirrorhand.model import PhoneError
from tests import drawn
from tests.clock import Clock, Frames

PICTURE = 1 / 30  # s between two pictures
WIDE, HIGH = 250, 541  # of a small picture; one of its points is two units
MIDDLE = 0, 300, 500, 580  # units: where a film runs in a page


def page(*boxes, ground=250, size=(WIDE, HIGH)):
    """A plain page. boxes: (left, top, right, bottom, grey) in units."""
    out = np.full((size[1], size[0], 3), ground, np.uint8)
    for *box, grey in boxes:
        x0, y0, x1, y1 = (max(round(v * size[0] / 500), 0) for v in box)
        out[y0:y1, x0:x1] = grey
    return out


def rows(ground=250, ink=0, first=120):
    """A list with short labels."""
    return page(*[(30, y, 130 + y % 90, y + 14, ink) for y in range(first, 1000, 56)], ground=ground)


def film(t, box, under=None):
    """Large spots that wander within box, over a page."""
    out = (rows() if under is None else under).copy()
    x0, y0, x1, y1 = (round(v / 2) for v in box)
    y, x = np.mgrid[y0:y1, x0:x1]
    out[y0:y1, x0:x1] = (127 + 120 * np.sin(x / 9 + t * 9) * np.cos(y / 11 - t * 7))[:, :, None]
    return out


@cache
def words(text, x=250, y=100, dark=False):
    page = drawn.Page(dark=dark)
    page.text(x, y, text, 20)
    return np.array(page.picture)


def slide(t, before, after, seconds=0.5):
    """The next page comes in from the right."""
    x = round(before.shape[1] * (1 - min(t / seconds, 1)) ** 2)
    return np.concatenate([before[:, :x], after[:, : before.shape[1] - x]], 1)


class Case(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"MIRRORHAND_FRAMES": rf"Local\MirrorHandEyes{os.getpid()}"}))
        self.clock = Clock()
        self.enterContext(self.clock.rules())
        self.publisher = Publisher()
        self.addCleanup(lambda: self.publisher.close())
        self.addCleanup(self.clock.every(PICTURE, self.send))
        self.frames = Frames(self.clock)
        self.addCleanup(self.frames.close)
        self.readings = 0
        self.eyes = Eyes(self.frames, self.read, elements.find)
        self.show(rows())
        self.clock.sleep(1)
        self.eyes.look()

    def read(self, picture):
        self.readings += 1
        return ocr.read(picture)

    def show(self, what):
        """what: a picture, or a function that gives one for every moment since now; None if nothing is sent."""
        self.what, self.start = what, self.clock.perf_counter()

    def send(self):
        self.publisher.beat()
        picture = self.what(self.clock.perf_counter() - self.start) if callable(self.what) else self.what
        if picture is None:
            return
        points = np.zeros((*picture.shape[:2], 4), np.uint8)
        points[:, :, :3] = picture[:, :, ::-1]
        ctypes.memmove(self.publisher.begin(), points.ctypes.data, points.nbytes)
        self.publisher.publish(picture.shape[1], picture.shape[0], picture.shape[1] * 4)

    def timed(self, call, *args, at_most=30, **more):
        """(what it returns, how long it took in s)"""
        begin = self.clock.perf_counter()
        with self.clock.at_most(at_most):
            return call(*args, **more), self.clock.perf_counter() - begin

    def assertShows(self, picture):
        """What the eyes take for the screen now is this picture."""
        small = eyes._small(picture)
        self.assertLessEqual(np.abs(self.eyes.still - small[eyes._top(small):]).max(), eyes.LOUD)


class Still(Case):
    def test_after_a_tenth_of_a_second_of_equal_pictures(self):
        self.show(page((100, 100, 300, 200, 0)))
        self.clock.sleep(PICTURE)
        still, seconds = self.timed(self.eyes.settle)
        self.assertTrue(still)
        self.assertTrue(0.09 < seconds < 0.15, seconds)
        self.assertEqual(self.timed(self.eyes.settle), (True, 0))  # and it stays so

    def test_also_if_no_picture_comes_any_more(self):
        """A still iPhone may send none for a minute."""
        new = page((100, 100, 300, 200, 0))
        self.show(lambda t: new if t < 0.05 else None)
        self.clock.sleep(PICTURE)
        still, seconds = self.timed(self.eyes.settle)
        self.assertTrue(still)
        self.assertTrue(0.1 < seconds < 0.4, seconds)
        self.assertEqual(self.timed(self.eyes.reacts, self.clock.perf_counter(), 0.5)[0], False)

    def test_a_page_that_slides_in_is_waited_for_in_both_designs(self):
        for before, after in (rows(), rows(first=140)), (rows(0, 120), rows(0, 120, first=140)):
            self.show(before)
            self.clock.sleep(1)
            self.show(lambda t, before=before, after=after: slide(t, before, after))
            self.clock.sleep(PICTURE)
            still, seconds = self.timed(self.eyes.settle)
            self.assertTrue(still)
            self.assertTrue(0.5 < seconds < 0.7, seconds)  # a dark page with little text changes few points, but it is no spinner
            self.assertShows(after)

    def test_noise_of_the_video_is_no_movement(self):
        noise = np.random.default_rng(1)
        self.show(lambda t: np.clip(rows().astype(int) + noise.integers(-9, 9, (HIGH, WIDE, 1)), 0, 255).astype(np.uint8))
        since = self.clock.perf_counter()
        self.assertFalse(self.timed(self.eyes.reacts, since, 1.0)[0])


class Restless(Case):
    """What moves for ever does not keep it waiting for ever."""

    def forever(self, draw, most, busy=False):
        self.show(draw)
        self.clock.sleep(PICTURE)
        still, seconds = self.timed(self.eyes.settle)
        self.assertTrue(still)
        self.assertLess(seconds, most)
        self.assertEqual((self.eyes.busy, self.eyes.restless), (busy, False))
        since = self.clock.perf_counter()
        self.assertFalse(self.timed(self.eyes.reacts, since, 1.5)[0], "it no longer counts")

    def test_a_blinking_cursor(self):
        self.forever(lambda t: page((100, 200, 102.5, 226, 90 if t % 1 < .5 else 250)), 0.2)

    def test_a_scroll_bar(self):
        self.forever(lambda t: page((492, 200 + 150 * t % 400, 495.5, 300 + 150 * t % 400, 120)), 0.2)

    def test_a_spinner_which_says_that_the_page_is_loading(self):
        """It turns in eight steps a second or without any: between two steps the picture may be still for 125 ms.
        The large one has 37 points of the iPhone, on the narrowest that is a tenth of the width."""
        def spinner(t, far=17, dark=90):
            spokes = [(250 + far * np.sin(np.pi * i / 4), 520 - far * np.cos(np.pi * i / 4), dark + round((240 - dark) * ((i / 8 - t) % 1))) for i in range(8)]
            return page(*[(x - 5, y - 5, x + 5, y + 5, grey) for x, y, grey in spokes])

        for draw in spinner, lambda t: spinner(int(t * 8) / 8), lambda t: spinner(t, 22, 0):
            self.forever(draw, 0.6, busy=True)
            self.show(rows())
            self.clock.sleep(2)
            self.eyes.look()

    def test_a_film_in_a_page(self):
        self.forever(lambda t: film(t, MIDDLE), 1.3)

    def test_a_film_all_over_the_screen(self):
        self.show(lambda t: film(t, (0, 0, 500, 2 * HIGH)))
        self.clock.sleep(PICTURE)
        still, seconds = self.timed(self.eyes.settle)
        self.assertEqual((still, self.eyes.restless), (False, True))
        self.assertTrue(2.9 < seconds < 3.1, seconds)
        self.assertLess(self.timed(self.eyes.settle)[1], 1.1)  # it does not wait for so long every time
        self.show(rows())
        self.clock.sleep(PICTURE)
        self.assertEqual((self.eyes.settle(), self.eyes.restless), (True, False))

    def test_an_empty_page_that_shimmers_is_not_waited_for_for_ever(self):
        """Some apps show one until their content comes, and without the internet it never does."""
        _, x = np.mgrid[:HIGH, :WIDE]
        self.show(lambda t: np.repeat((190 + 50 * np.sin(x / 40 - 6 * t))[:, :, None], 3, 2).astype(np.uint8))
        self.clock.sleep(PICTURE)
        self.assertLess(self.timed(self.eyes.screen)[1], 8)

    def test_a_list_that_glides_on_is_no_film(self):
        """Few points of a dark page with thin letters change, but everywhere. Taken for a film, nothing on it would count from then on."""
        def lines(t):
            way = 300 * (1 - (1 - min(t / 2.2, 1)) ** 2)
            return page(*[(x, y - way, x + 8, y - way + 14, 230) for y in range(120, 1400, 56) for x in range(20, 480, 24)], ground=0)

        self.show(lines(0))
        self.clock.sleep(1)
        self.eyes.settle()
        self.show(lines)
        self.assertTrue(self.eyes.reacts(self.clock.perf_counter()))
        still, seconds = self.timed(self.eyes.settle)
        self.assertTrue(still)
        self.assertTrue(1.8 < seconds < 2.6, seconds)
        self.assertShows(lines(9))

    def test_a_line_that_fades_in_is_no_spinner(self):
        """It is as small, but it comes to rest. The time in which it already stood still counted as well."""
        before, after = page(), page((30, 200, 230, 214, 0))
        self.show(lambda t: np.uint8(before + (after.astype(int) - before) * min(t / 0.27, 1)))
        self.assertTrue(self.eyes.reacts(self.clock.perf_counter()))
        still = self.eyes.still
        self.assertTrue(self.eyes.settle())
        self.assertFalse(self.eyes.busy)
        self.assertTrue(self.eyes.differs(still))

    def test_a_film_that_has_ended_counts_again(self):
        ended = film(3.0, MIDDLE)
        self.show(lambda t: film(t, MIDDLE) if t < 3 else ended)
        self.clock.sleep(PICTURE)
        self.eyes.screen()
        self.clock.sleep(4)
        self.eyes.screen()
        self.assertEqual(self.readings, 2, "what stands there now is new")
        self.show(lambda t: page((200, 400, 300, 450, 0)) if t > .3 else ended)
        self.assertTrue(self.timed(self.eyes.reacts, self.clock.perf_counter())[0])

    def test_another_page_ends_the_film(self):
        self.show(lambda t: film(t, MIDDLE))
        self.clock.sleep(PICTURE)
        self.eyes.settle()
        moving = film(1.0, MIDDLE)
        self.show(lambda t: slide(t, moving, rows(first=150)))
        self.clock.sleep(1)
        self.eyes.settle()
        self.show(page((200, 400, 300, 450, 0)))  # where the film was
        self.assertTrue(self.timed(self.eyes.reacts, self.clock.perf_counter())[0])

    def test_typing_and_then_an_app_that_opens_are_no_film(self):
        """Each of them alone is short. Together they move for longer than a film needs to be one."""
        def typing(t):
            return page(*[(40 + 14 * i, 1000, 50 + 14 * i, 1016, 0) for i in range(int(t / .09))])

        def opens(t):
            p = min(t / .6, 1)
            return typing(9) if not p else page((250 - 250 * p, 540 - 540 * p, 250 + 250 * p, 540 + 542 * p, 60), (250 - 90 * p, 500, 250 + 90 * p, 540, 200))

        self.show(lambda t: typing(min(t, 1.2)))
        self.clock.sleep(PICTURE)
        while self.clock.perf_counter() < self.start + 1.2:
            self.eyes.look()
            self.clock.sleep(PICTURE)
        since = self.clock.perf_counter() + 0.05
        self.eyes.expect(since)
        self.show(lambda t: typing(9) if t < .15 else opens(t - .15))
        self.assertTrue(self.eyes.reacts(since))
        self.assertTrue(self.eyes.settle())
        self.assertShows(opens(1))


class Effects(Case):
    def test_only_what_moves_after_the_touch_is_its_effect(self):
        button = page((100, 500, 300, 560, 0))
        self.show(button)
        self.clock.sleep(PICTURE)
        since = self.clock.perf_counter() + PICTURE
        self.clock.sleep(PICTURE)
        effect, seconds = self.timed(self.eyes.reacts, since)
        self.assertFalse(effect)
        self.assertTrue(0.55 < seconds < 0.7, seconds)
        self.show(lambda t: button if t < .3 else rows())
        effect, seconds = self.timed(self.eyes.reacts, self.clock.perf_counter())
        self.assertTrue(effect)
        self.assertTrue(0.25 < seconds < 0.4, seconds)

    def test_a_button_that_lights_up_is_an_effect_but_no_new_page(self):
        before = self.eyes.still
        lit = rows()
        lit[250:270, 60:190] = 120
        since = self.clock.perf_counter()
        self.show(lit)
        self.assertTrue(self.timed(self.eyes.reacts, since)[0])
        self.assertFalse(self.timed(self.eyes.reacts, since, much=True)[0])
        self.assertEqual((self.eyes.differs(before), self.eyes.differs(before, eyes.MUCH)), (True, False))
        self.show(rows(first=150))
        self.assertTrue(self.timed(self.eyes.reacts, self.clock.perf_counter(), much=True)[0])
        self.assertTrue(self.eyes.differs(before, eyes.MUCH))
        self.show(rows())  # and everything is as before
        self.clock.sleep(PICTURE)
        self.eyes.look()
        self.assertFalse(self.eyes.differs(before))

    def test_a_cursor_that_appears_shows_that_one_can_write(self):
        """With a keyboard connected, iOS shows none on the screen, so nothing else tells that a touch has made a field active."""
        def seen(draw):
            self.show(rows())
            self.clock.sleep(1)
            self.eyes.look()
            before = self.eyes.still
            self.show(draw)
            return self.timed(self.eyes.blinks, before, 0.6)

        def line(*box):
            return lambda t: np.minimum(rows(), page(box) if t % 1 > .4 else 255)

        self.assertFalse(seen(rows())[0])
        found, seconds = seen(line(300, 500, 302.5, 526, 90))
        self.assertTrue(found)
        self.assertTrue(0.35 < seconds < 0.55, seconds)
        for other in (492, 500, 495.5, 600, 90), (300, 500, 302.5, 700, 90), (300, 500, 340, 503, 90), (300, 500, 330, 526, 90):
            self.assertFalse(seen(line(*other))[0], other)  # a scroll bar, a long line, a flat one, a button
        self.assertFalse(seen(page((100, 50, 200, 90, 0), size=(HIGH, WIDE)))[0], "it lies on its side now")

    def test_a_number_that_goes_up_by_one_has_changed(self):
        """A «5» that becomes a «6» differs in one short stroke. Whoever is told that nothing has changed would press again."""
        missed = []
        for dark in (False, True):
            for n in range(20):
                self.show(words(str(n), dark=dark))
                self.clock.sleep(1)
                self.eyes.look()
                before, since = self.eyes.still, self.clock.perf_counter()
                self.show(words(str(n + 1), dark=dark))
                if not (self.eyes.reacts(since, 0.3) and self.eyes.differs(before)):
                    missed.append((n, "dark" if dark else "light"))
        self.assertEqual(missed, [])

    def test_the_clock_at_the_upper_edge_and_what_plays_beside_it_are_no_effect(self):
        """Once a minute a touch without any effect would look like a success otherwise, and as long as music plays every page like one that is loading."""
        self.show(words("9:41", 60, 32))
        self.clock.sleep(1)
        self.eyes.look()
        before, since = self.eyes.still, self.clock.perf_counter()
        self.show(words("9:42", 60, 32))
        self.assertFalse(self.timed(self.eyes.reacts, since)[0])
        self.assertFalse(self.eyes.differs(before))
        self.show(lambda t: page(*[(300 + 8 * i, 34 - 8 * abs(np.sin(5 * t + i)), 304 + 8 * i, 34 + 8 * abs(np.sin(5 * t + i)), 0) for i in range(6)]))
        self.clock.sleep(PICTURE)
        self.assertTrue(self.timed(self.eyes.settle)[0])
        self.clock.sleep(1)
        self.assertEqual((self.eyes.settle(), self.eyes.busy), (True, False))

    def test_a_turned_iphone_is_another_page(self):
        before, height = self.eyes.still, self.eyes.height
        since = self.clock.perf_counter()
        self.show(page((100, 50, 200, 90, 0), size=(HIGH, WIDE)))
        self.assertTrue(self.timed(self.eyes.reacts, since, much=True)[0])
        self.assertTrue(self.eyes.settle())
        self.assertEqual((self.eyes.differs(before), self.eyes.differs(before, eyes.MUCH)), (True, True))
        self.assertAlmostEqual(self.eyes.height, 500 * 500 / height, delta=1)


class Reading(Case):
    def test_the_same_picture_is_never_read_twice(self):
        self.show(np.asarray(drawn.settings().picture))
        self.clock.sleep(1)
        first = self.eyes.screen()
        self.assertIn("Notifications", [e.text for e in first.elements])
        self.clock.sleep(5)
        self.assertIs(self.eyes.screen(), first)
        self.assertEqual(self.readings, 1)
        self.show(np.asarray(drawn.start().picture))
        self.clock.sleep(PICTURE)
        second = self.eyes.screen()
        self.assertIn("Good morning", second.elements[3].text)
        self.assertEqual((self.readings, second.height, second.picture.size), (2, self.eyes.height, (666, 1440)))
        self.assertGreater(second.frame, first.frame)

    def test_the_time_is_the_right_one_although_a_new_minute_is_no_movement(self):
        for time in "9:41", "9:42":
            self.show(words(time, 80, 28))
            self.clock.sleep(1.1)
            self.assertEqual(self.eyes.screen(loaded=False).elements[0].text, time)

    def test_what_changes_all_the_time_is_read_anew_after_a_while(self):
        """A download that goes from 7 to 60 % does not count as movement. Whoever looks ten seconds later still wants to know how far it is."""
        self.show(lambda t: words(f"{min(7 + int(6 * t), 60)} %"))
        self.clock.sleep(PICTURE)
        first = self.eyes.screen(loaded=False)
        self.assertIs(self.eyes.screen(loaded=False), first)
        self.clock.sleep(10)
        self.assertEqual(self.eyes.screen(loaded=False).elements[0].text, "60 %")

    def test_an_app_that_starts_empty_is_waited_for(self):
        empty, full = np.asarray(drawn.Page().picture), np.asarray(drawn.settings().picture)
        self.show(lambda t: empty if t < 1.2 else full)
        self.clock.sleep(PICTURE)
        self.assertLess(len(self.eyes.screen(loaded=False).elements), 3)  # whoever does not need its content does not wait
        screen, seconds = self.timed(self.eyes.screen)
        self.assertGreater(len(screen.elements), 5)
        self.assertLess(seconds, 1.4)

    def test_but_only_for_a_limited_time(self):
        self.show(np.asarray(drawn.Page().picture))
        self.clock.sleep(PICTURE)
        screen, seconds = self.timed(self.eyes.screen)
        self.assertLess(len(screen.elements), 3)
        self.assertTrue(1.8 < seconds < 2.3, seconds)
        self.assertEqual(self.timed(self.eyes.screen), (screen, 0))  # and only once

    def test_a_part_of_the_newest_picture(self):
        self.show(page((100, 200, 300, 260, 0)))
        self.clock.sleep(PICTURE)
        part = self.eyes.picture((100, 200, 300, 260))
        self.assertEqual((part.size, part.getextrema()), ((100, 30), ((0, 0),) * 3))
        self.assertEqual((self.eyes.picture().size, self.eyes.scale), ((WIDE, HIGH), 0.5))
        self.assertEqual(self.eyes.picture((-20, -20, 40, 40)).size, (20, 20))

    def test_a_receiver_that_was_started_again(self):
        self.publisher.close()
        with self.assertRaises(PhoneError) as e:
            self.eyes.look()
        self.assertEqual(e.exception.code, "MIRROR_OFF")
        self.publisher = Publisher()
        with self.assertRaises(PhoneError) as e:
            self.eyes.look()
        self.assertEqual(e.exception.code, "NO_PICTURE")
        new = page((0, 0, 500, 500, 30))
        self.show(new)
        self.clock.sleep(PICTURE)
        self.eyes.look()
        self.assertShows(new)
        self.publisher.tell(state=ASLEEP)
        with self.assertRaises(PhoneError) as e:
            self.eyes.look()
        self.assertIn("locked", e.exception.detail)


class OtherIPhones(Case):
    """How much larger things are on this one than on the iPhone they were measured on."""

    def test_the_model_says_it(self):
        for model, points in ("iPhone14,8", 428), ("iPhone14,7", 390), ("iPhone17,2", 440):
            self.publisher.tell(model=model)
            self.assertEqual((self.eyes.sizes, self.eyes.larger), ((428 / points,), 428 / points))

    def test_without_a_model_the_one_that_has_fitted_comes_first_until_the_picture_has_another_size(self):
        self.assertEqual(self.eyes.larger, 1)  # nobody knows yet
        self.assertEqual(len(self.eyes.sizes), 9)
        self.eyes.fitted = 428 / 390
        self.assertEqual((self.eyes.sizes[0], self.eyes.larger), (428 / 390, 428 / 390))
        self.assertIn(1.0, self.eyes.sizes)  # it may have been by chance
        self.show(page(size=(300, 534)))
        self.clock.sleep(PICTURE)
        self.eyes.look()
        self.assertEqual((self.eyes.sizes, self.eyes.larger), ((428 / 375,), 428 / 375))  # only the ones with a Home button are that short

    def test_on_its_side_everything_is_smaller_in_units(self):
        self.publisher.tell(model="iPhone14,8")
        self.show(page(size=(1440, 666)))
        self.clock.sleep(PICTURE)
        self.eyes.look()
        self.assertAlmostEqual(self.eyes.larger, 428 / 926, delta=0.001)

    def test_when_it_may_have_been_turned_from_one_side_to_the_other(self):
        """Between them the picture changes, if only on the way. Whoever looks sees that, else it is enough that it has changed."""
        def look(picture, unseen):
            self.show(picture)
            self.clock.sleep(unseen)
            self.eyes.look()
            return self.clock.perf_counter() - self.eyes.turnable

        wide, other = page((100, 100, 200, 200, 30), size=(1440, 666)), page((900, 100, 1000, 200, 30), size=(1440, 666))
        self.assertEqual(look(page(), PICTURE), 0)  # upright
        look(wide, PICTURE)
        began = self.clock.perf_counter()
        for picture, unseen in (wide, 20), (other, 0.1), (wide, 0.1), (wide, 60):  # nothing has changed, or somebody has looked
            self.assertGreaterEqual(look(picture, unseen), self.clock.perf_counter() - began)
        self.assertEqual(look(other, 2), 0)

    def test_a_picture_of_another_shape_is_only_a_video(self):
        for identifier, model in devices.MODELS.items():
            for display in model.displays:
                w, h = display.points
                for size in display.points, display.pixels, (round(1440 * w / h), 1440), (round(1080 * w / h), 1080), (1440, round(1440 * w / h)):
                    self.assertTrue(eyes.shows_screen(identifier, *size), (identifier, size))
        for model, w, h, screen in (
                ("iPhone14,8", 666, 1440, True), ("iPhone14,8", 1440, 666, True), ("iPhone14,8", 832, 1800, True), ("iPhone14,8", 998, 2160, True),
                ("iPhone14,8", 2560, 1440, False), ("iPhone14,8", 1440, 1440, False), ("iPhone17,1", 1080, 1920, False), ("iPhone17,1", 1920, 804, False),
                ("iPhone14,6", 810, 1440, True), ("iPhone14,6", 1440, 810, True), ("iPhone12,8", 1440, 1440, False), ("iPhone19,4", 1920, 1080, False),
                ("", 2560, 1440, True), ("iPhone99,1", 2560, 1440, True), ("iPad14,1", 1440, 1080, True)):
            self.assertEqual(eyes.shows_screen(model, w, h), screen, (model, w, h))


if __name__ == "__main__":
    unittest.main()
