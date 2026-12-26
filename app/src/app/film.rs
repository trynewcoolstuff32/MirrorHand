// SPDX-License-Identifier: FSL-1.1-MIT
//! When an app on the iPhone plays a video, the iPhone may take this PC for a television: instead of its screen it
//! sends only the video, in the shape of a television. The window keeps the shape of the iPhone then, and nothing goes
//! to a place on the glass that nobody can see.

use super::App;
use crate::anim::Time;
use crate::drawer::{Notice, Press};
use crate::geometry::{Point, Rect, point};
use crate::phone::contained;
use crate::theme::motion;
use crate::touch::Spot;

/// So long the hint stays the first time, and whenever a hand comes near.
const HINT_FOR: Time = 6.0;
const HINT_AGAIN: Time = 4.0;
/// Two pictures of one iPhone differ by the rounding to whole blocks of pixels, two models by far more than that, and a
/// television is a fifth shorter.
const SAME: f32 = 0.04;
/// Longer than any television: only an iPhone without a home button is that tall.
const TALL: f32 = 1.9;

/// What shape this iPhone has.
#[derive(Debug)]
struct Known {
    /// The long side divided by the short one.
    ratio: f32,
    name: String,
    /// Seen upright. No television stands upright, but a first picture that lies on its side may be one.
    sure: bool,
}

/// The video in the shape of an iPhone on its side.
#[derive(Debug)]
struct Large {
    /// Where the middle of the phone was before, and what it and the size are now. If nobody has touched the window
    /// since, it goes back to exactly there.
    before: Point,
    at: Point,
    size: f32,
}

#[derive(Debug)]
pub(super) struct Film {
    known: Option<Known>,
    /// This connection has not shown a picture yet.
    fresh: bool,
    /// Size of the last picture, whatever it showed.
    last: (u32, u32),
    runs: bool,
    large: Option<Large>,
    hint_until: Time,
}

impl Default for Film {
    fn default() -> Film {
        Film { known: None, fresh: true, last: (0, 0), runs: false, large: None, hint_until: 0.0 }
    }
}

impl Film {
    /// Whether a picture of this size shows the screen of the iPhone. Learns from it if it does.
    fn is_iphone(&mut self, (w, h): (u32, u32), name: &str) -> bool {
        let ratio = w.max(h) as f32 / w.min(h).max(1) as f32;
        let upright = h > w;
        let fresh = std::mem::take(&mut self.fresh);
        if let Some(known) = self.known.as_mut().filter(|k| !fresh || k.name == name) {
            if (ratio / known.ratio - 1.0).abs() < SAME {
                known.sure |= upright;
                return true;
            }
            // Another iPhone of the same name, or the first picture was a television after all.
            if !upright || known.sure && !fresh && ratio < TALL {
                return false;
            }
        }
        self.known = Some(Known { ratio, name: name.into(), sure: upright });
        true
    }
}

impl App {
    /// A picture of this size has come. False if the window has nothing to do because of it.
    pub(super) fn is_screen(&mut self, size: (u32, u32), now: Time) -> bool {
        if size == self.film.last && !self.film.fresh {
            return false;
        }
        self.film.last = size;
        let name = self.header.name.clone();
        if self.film.is_iphone(size, &name) {
            return true;
        }
        if !self.film.runs {
            self.film.runs = true;
            self.film.hint_until = now + HINT_FOR;
            // What lay on the glass lay on something that nobody sees any more.
            self.hand.lift(now);
            self.pointer.let_go();
        }
        false
    }

    pub(super) fn film_runs(&self) -> bool {
        self.film.runs
    }

    /// The iPhone shows its screen again. Where the phone was before the video was large, if it shall go back there.
    pub(super) fn film_ends(&mut self, now: Time) -> Option<Point> {
        if std::mem::take(&mut self.film.runs) {
            self.hand.lift(now);
            self.pointer.let_go();
        }
        let (center, size) = (self.center, self.settings.size);
        self.film.large.take().filter(|l| l.at == center && l.size == size).map(|l| l.before)
    }

    /// The iPhone has left, perhaps in the middle of a video. The screen that waits for it stands upright.
    pub(super) fn film_leaves(&mut self, now: Time) {
        self.film.fresh = true;
        let was = self.form();
        let back = self.film_ends(now);
        let (w, h) = self.shape;
        self.shape = (w.min(h), w.max(h));
        if self.form() != was {
            self.reform(back, now);
        }
    }

    /// The shape of the window: that of the iPhone, on its side if somebody wants to see the video large.
    pub(super) fn form(&self) -> (u32, u32) {
        let (w, h) = self.shape;
        if self.film.large.is_some() && w < h { (h, w) } else { (w, h) }
    }

    /// The window takes another shape, around its middle or in the place where it was once before.
    pub(super) fn reform(&mut self, back: Option<Point>, now: Time) {
        // A finger that was pulling to the left would now pull up.
        self.hand.lift(now);
        // A phone that stands aside for the chat takes its new shape where it belongs, and then makes room again.
        let mut old = self.now_screen(now);
        if !self.small {
            let aside = self.center;
            self.step_back();
            old = old.moved(point(self.center.x - aside.x, self.center.y - aside.y));
        }
        self.center = back.unwrap_or(self.center);
        if back.is_none() || self.small {
            let body = self.resting_phone().screen;
            self.place(crate::place::resized(old, body.w, body.h, &self.monitor));
        }
        self.settle(now, self.feel(motion::RESIZE));
        self.step_aside_again(now);
    }

    pub(super) fn film_large(&mut self, large: bool, now: Time) {
        if large == self.film.large.is_some() || !self.film.runs {
            return;
        }
        if large {
            let (before, size) = (self.stepped_aside().unwrap_or(self.center), self.settings.size);
            self.film.large = Some(Large { before, at: before, size });
            self.reform(None, now);
            self.film.large = Some(Large { before, at: self.center, size });
        } else {
            let back = self.film_ends(now);
            self.film.runs = true;
            self.reform(back, now);
        }
        self.film_hint(now);
    }

    /// The phone has moved for the chat: the video still knows that nobody else has touched it.
    pub(super) fn film_moved(&mut self, from: Point, to: Point) {
        if let Some(large) = self.film.large.as_mut().filter(|l| l.at == from) {
            large.at = to;
        }
    }

    /// Says again what this is, because a hand has come or has tried something that does not work now.
    pub(super) fn film_hint(&mut self, now: Time) {
        if self.film.runs {
            self.film.hint_until = self.film.hint_until.max(now + HINT_AGAIN);
        }
    }

    pub(super) fn film_notice(&self, now: Time) -> Option<Notice> {
        let large = if self.film.large.is_some() { Press::Small } else { Press::Large };
        // An iPhone that lies on its side already shows the video as large as it gets.
        let button = (self.shape.0 < self.shape.1).then_some(large);
        (self.film.runs && now < self.film.hint_until).then_some(Notice::Film(button))
    }

    pub(super) fn film_next(&self) -> Time {
        self.film.hint_until
    }

    /// Whether a place lies in the middle of the video. On the glass of the iPhone everything may lie elsewhere, but in
    /// the middle there is the video here and there: a tap shows its buttons, or stops it.
    pub(super) fn film_middle(&self, at: Point, now: Time) -> bool {
        let area = contained(self.film.last, self.phone_now(now).screen);
        Rect::around(area.center(), area.w / 3.0, area.h / 2.0).contains(at)
    }

    pub(super) fn film_tap(&mut self, now: Time) {
        if self.operable(now) {
            self.hand.press(Spot { x: 0.5, y: 0.5 }, false, now);
            self.hand.release(now);
        }
    }
}
