# SPDX-License-Identifier: FSL-1.1-MIT
"""When a mirroring has rested long enough to end, with pictures in a real shared memory and a clock that the test moves."""

import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mirrorhand.frames import ASLEEP, LOST, Publisher
from mirrorhand.idle import Idle
from tests.test_frames import put

MINUTES = 5


class Case(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"MIRRORHAND_FRAMES": rf"Local\MirrorHandTest{uuid.uuid4().hex}"}))
        self.publisher = Publisher()
        self.addCleanup(self.publisher.close)
        self.now, self.used, self.began = 1000.0, 1000.0, 1.0
        self.idle = Idle(lambda: self.now)
        self.idle.after = 60 * MINUTES
        self.screen = np.zeros((400, 200, 4), np.uint8)
        self.show()

    def show(self, rows=0, columns=200):
        """So much of the screen looks different from now on."""
        self.screen[100:100 + rows, :columns] ^= 255
        put(self.publisher, self.screen)

    def ends(self, seconds, each=lambda second: None):
        """After how many seconds the mirroring is to end, None if not in this time. each: what happens on the screen before each look."""
        for second in range(seconds):
            each(second)
            if self.idle.over(self.used, self.began):
                return second
            self.now += 1
        return None


class Resting(Case):
    def test_it_ends_after_the_time_that_was_set(self):
        self.assertEqual(self.ends(1000), 300)

    def test_it_says_so_only_once(self):
        """The receiver needs a moment until it has hung up."""
        self.ends(1000)
        self.now += 1
        self.assertIsNone(self.ends(290))

    def test_never_unless_the_person_wants_it(self):
        self.idle.after = 0.0
        self.assertIsNone(self.ends(5000))

    def test_not_without_a_mirroring(self):
        self.began = 0.0
        self.assertIsNone(self.ends(5000))

    def test_every_input_counts(self):
        def touches(second):
            if second in (200, 499):
                self.used = self.now
        self.assertEqual(self.ends(2000, touches), 799)

    def test_a_new_mirroring_begins_anew(self):
        """Also if nobody has touched the iPhone for hours before."""
        self.used = -1e9
        self.ends(250)
        self.began = 2.0
        self.assertEqual(self.ends(1000), 300)

    def test_a_new_setting_begins_anew(self):
        """Whoever sets it is there, and it must not end under their eyes."""
        self.idle.after = 0.0
        self.ends(5000)
        self.idle.after = 60.0 * MINUTES
        self.assertEqual(self.ends(1000), 300)

    def test_a_locked_iphone(self):
        self.publisher.tell(state=ASLEEP)
        self.assertEqual(self.ends(1000), 300)

    def test_a_pc_that_has_slept_begins_anew(self):
        self.ends(10)
        self.now += 8 * 3600
        self.assertEqual(self.ends(1000), 300)


class Moving(Case):
    def test_a_film_goes_on_and_the_time_counts_from_its_end(self):
        """Of a film in a page only a small part moves from second to second."""
        self.assertEqual(self.ends(4000, lambda second: second <= 3000 and self.show(rows=20, columns=40)), 3300)

    def test_a_film_with_still_scenes(self):
        self.assertIsNone(self.ends(3000, lambda second: second % 18 == 0 and self.show(rows=100)))

    def test_what_moves_without_a_film(self):
        """The clock, a cursor that blinks, and a banner that comes and goes."""
        def moves(second):
            self.show(rows=2, columns=20)
            if second in (270, 275):
                self.show(rows=60)
        self.assertEqual(self.ends(1000, moves), 300)

    def test_noise_of_the_video(self):
        def noise(second):
            self.screen[:] = second % 2 * 15
            self.show()
        self.assertEqual(self.ends(1000, noise), 300)

    def test_a_screen_that_turns(self):
        def turns(second):
            put(self.publisher, self.screen if second % 10 else self.screen.transpose(1, 0, 2))
        self.assertIsNone(self.ends(1000, turns))

    def test_a_picture_that_is_gone_meanwhile(self):
        """What comes after a gap is another page, not a movement."""
        def gaps(second):
            self.publisher.tell(state=LOST) if second % 2 else self.show(rows=100)
        self.assertEqual(self.ends(1000, gaps), 300)


if __name__ == "__main__":
    unittest.main()
