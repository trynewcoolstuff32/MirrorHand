// SPDX-License-Identifier: FSL-1.1-MIT
//! Turns mouse, wheel, touchpad and touch screen into one or two fingers on the glass.
//!
//! The iPhone sees a real touch screen, so everything here has to look like a hand. The times were measured on the
//! device by IceScreen Touch (see `THIRD_PARTY.md`): shorter taps get lost, and a finger that leaves without having
//! rested throws the page an unforeseeable distance.

use std::collections::VecDeque;

use crate::anim::Time;
use crate::control::Phase;

/// A tap shorter than this is not always seen.
const TAP: f64 = 0.070;
/// Between lifting a finger and the next touch.
const BETWEEN: f64 = 0.025;
/// The right button is a long press; iOS opens its menus after 500 ms.
const LONG_PRESS: f64 = 0.600;
/// After a movement a real finger trembles. Without that the iPhone does not notice that it rests.
const TREMBLE: f64 = 0.150;
const TREMBLE_STEP: f64 = 0.016;
const TREMBLE_BY: f32 = 0.0004;
/// The other side lifts a finger it has not heard of for a second.
const REPEAT: f64 = 0.250;
/// Movements closer together than this are one: only the newest place counts. Bluetooth takes no more of them.
const STEP: f64 = 0.012;

/// Part of the picture's height that one notch of a wheel scrolls.
const NOTCH: f32 = 0.10;
/// iOS ignores the first 10 points of a movement; they are added at the start. In parts of the picture's height.
const SLOP: f32 = 0.012;
/// Scrolling begins and ends away from the edges, where iOS waits for its own gestures.
const SAFE: [f32; 2] = [0.10, 0.90];
const LIMIT: [f32; 2] = [0.08, 0.92];
/// When the way is longer than the glass, the other finger is set down first and takes over, as with two thumbs. The
/// page never comes loose, so it neither stops nor slides on by itself. Both lie on the glass for this long.
const HAND_OVER: f64 = 0.032;
/// The wheel has stopped if nothing came for this long.
const WHEEL_END: f64 = 0.120;
/// How far the finger lags behind a notched wheel, and behind a touchpad or parts of a step, which are smooth by themselves.
const GLIDE: f64 = 0.045;
const GLIDE_FINE: f64 = 0.014;
/// So much of the first notch goes out with the first movement. A page that follows late feels heavy.
const JOLT: f32 = 0.4;

/// A swipe that nobody makes by hand takes this long. It slows down and rests, so that nothing is thrown.
const SWIPE: f64 = 0.300;

/// A place in the picture as a person sees it, from 0 to 1.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Spot {
    pub x: f32,
    pub y: f32,
}

pub const fn spot(x: f32, y: f32) -> Spot {
    Spot { x, y }
}

impl Spot {
    fn clamped(self) -> Spot {
        spot(self.x.clamp(0.0, 1.0), self.y.clamp(0.0, 1.0))
    }

    fn safe(self) -> Spot {
        spot(self.x.clamp(SAFE[0], SAFE[1]), self.y.clamp(SAFE[0], SAFE[1]))
    }
}

/// What a finger does next: id 1 or 2, phase, place.
pub type Step = (u8, Phase, Spot);

/// One finger with its own timetable.
#[derive(Clone, Debug, Default)]
struct Finger {
    planned: VecDeque<(Time, Phase, Spot)>,
    /// What the iPhone knows: where the finger lies, if it does.
    lies: Option<Spot>,
    down_at: Time,
    up_at: Time,
    moved: Time,
    sent: Time,
    /// The last report was a little beside the place where the finger lies.
    trembled: bool,
}

impl Finger {
    fn plan(&mut self, at: Time, phase: Phase, spot: Spot) {
        let after = self.planned.back().map_or(at, |p| p.0.max(at));
        if phase == Phase::Move
            && let Some(last) = self.planned.back_mut()
            && last.1 == Phase::Move
        {
            last.2 = spot;
            return;
        }
        self.planned.push_back((after, phase, spot));
    }

    fn down(&mut self, spot: Spot, now: Time) {
        let free = self.planned.iter().rfind(|p| p.1 == Phase::Up).map_or(self.up_at, |p| p.0) + BETWEEN;
        self.plan(now.max(free), Phase::Down, spot);
    }

    fn up(&mut self, spot: Spot, now: Time, at_least: f64) {
        let down = self.planned.iter().rfind(|p| p.1 == Phase::Down).map_or(self.down_at, |p| p.0);
        self.plan(now.max(down + at_least), Phase::Up, spot);
    }

    /// Off the glass at once, whatever was planned.
    fn lift(&mut self, now: Time) {
        self.planned.clear();
        if let Some(spot) = self.lies {
            self.planned.push_back((now, Phase::Up, spot));
        }
    }

    /// True if a finger lies there or is about to.
    fn busy(&self) -> bool {
        self.planned.back().map_or(self.lies.is_some(), |p| p.1 != Phase::Up)
    }

    fn rested(&self, now: Time) -> bool {
        self.planned.is_empty() && now - self.moved >= TREMBLE && !self.trembled
    }

    /// When the next planned step may happen. Lifting does not wait for the movement before it.
    fn due(&self) -> Option<Time> {
        let (at, phase, _) = *self.planned.front()?;
        Some(if phase == Phase::Move && self.planned.len() == 1 { at.max(self.sent + STEP) } else { at })
    }

    fn tick(&mut self, id: u8, now: Time, steps: &mut Vec<Step>) {
        while self.due().is_some_and(|at| at <= now) {
            let (_, phase, spot) = self.planned.pop_front().unwrap();
            match phase {
                Phase::Down => (self.down_at, self.moved) = (now, now - TREMBLE),
                Phase::Move if self.lies == Some(spot) => continue,
                Phase::Move => self.moved = now,
                Phase::Up => self.up_at = now,
            }
            self.lies = (phase != Phase::Up).then_some(spot);
            (self.sent, self.trembled) = (now, false);
            steps.push((id, phase, spot));
        }
        let Some(spot) = self.lies else { return };
        if now - self.sent >= self.pause(now) {
            self.sent = now;
            // It ends exactly where it lies: a page that is moved many times by a little would not come along otherwise.
            self.trembled = !self.trembled && now - self.moved < TREMBLE;
            let by = if self.trembled { TREMBLE_BY } else { 0.0 };
            // Towards the middle, so that it never leaves the glass.
            steps.push((id, Phase::Move, Spot { y: if spot.y < 0.5 { spot.y + by } else { spot.y - by }, ..spot }));
        }
    }

    /// Between two reports of a finger that lies still.
    fn pause(&self, now: Time) -> f64 {
        if self.trembled || now - self.moved < TREMBLE { TREMBLE_STEP } else { REPEAT }
    }

    fn next(&self, now: Time) -> Option<Time> {
        let alive = self.lies.map(|_| self.sent + self.pause(now));
        [self.due(), alive].into_iter().flatten().reduce(Time::min)
    }
}

#[derive(Clone, Debug, Default)]
enum Doing {
    #[default]
    Nothing,
    /// A mouse button is held. With the right one the finger does not move before the long press has counted.
    Press {
        long: bool,
        since: Time,
    },
    Scroll(Scroll),
    Pinch(Pinch),
    Swipe(Swipe),
    /// Fingers on a Windows touch screen: which pointer moves which finger.
    Touch([Option<u32>; 2]),
}

#[derive(Clone, Debug)]
struct Scroll {
    /// Which finger scrolls. The other one takes over at the edge.
    finger: usize,
    sideways: bool,
    at: Spot,
    /// Where the finger still has to go; may lie outside of the glass.
    goal: f32,
    glide: f64,
    heard: Time,
    stepped: Time,
    /// Until then both fingers lie on the glass and neither moves.
    waits: Time,
}

#[derive(Clone, Debug)]
struct Pinch {
    around: Spot,
    /// Half the distance of the fingers in parts of the picture's height, now and wanted.
    reach: f32,
    goal: f32,
    heard: Time,
    stepped: Time,
}

const PINCH: [f32; 2] = [0.045, 0.34];

#[derive(Clone, Debug)]
struct Swipe {
    from: Spot,
    to: Spot,
    since: Time,
    stepped: Time,
}

#[derive(Clone, Debug, Default)]
pub struct Hand {
    fingers: [Finger; 2],
    doing: Doing,
    pointer: Spot,
    /// Height of the picture divided by its width.
    ratio: f32,
}

impl Hand {
    pub fn shape(&mut self, ratio: f32) {
        self.ratio = ratio;
    }

    /// A mouse button goes down. `long` for the right one.
    pub fn press(&mut self, at: Spot, long: bool, now: Time) {
        self.stop(now);
        self.pointer = at.clamped();
        self.fingers[0].down(self.pointer, now);
        self.doing = Doing::Press { long, since: now };
    }

    /// The pointer moves, also beyond the picture; the finger then slides along its edge.
    pub fn drag(&mut self, at: Spot, now: Time) {
        self.pointer = at.clamped();
        if let Doing::Press { long, since } = self.doing
            && (!long || now - since >= LONG_PRESS)
        {
            self.fingers[0].plan(now, Phase::Move, self.pointer);
        }
    }

    pub fn release(&mut self, now: Time) {
        if let Doing::Press { long, since } = self.doing {
            let moves = !long || now - since >= LONG_PRESS;
            let at = if moves { self.pointer } else { self.fingers[0].lies.unwrap_or(self.pointer) };
            self.fingers[0].up(at, now, if long { LONG_PRESS } else { TAP });
            self.doing = Doing::Nothing;
        }
    }

    /// `notches` of a wheel, positive for up or right, also parts of one. `fine` for touchpads.
    pub fn wheel(&mut self, at: Spot, notches: f32, sideways: bool, fine: bool, now: Time) {
        if self.taken() || notches == 0.0 {
            return;
        }
        // Content follows the finger: a wheel turned up moves the finger down, one tilted right moves it left.
        let by = notches * NOTCH * if sideways { -self.ratio.max(0.1) } else { 1.0 };
        let smooth = fine || notches.fract() != 0.0;
        let glide = if smooth { GLIDE_FINE } else { GLIDE };
        match &mut self.doing {
            Doing::Scroll(s) if s.sideways == sideways => {
                let left = s.goal - s.along();
                // Turning back takes effect at once instead of working off what was left. Parts of a step always add up: a
                // wheel springs back a little when it falls into its step.
                s.goal = if left * by < 0.0 && !smooth { s.along() + by } else { s.goal + by };
                (s.heard, s.glide) = (now, glide);
            }
            // The other direction, of a touchpad: fingers never move quite straight. The first one counts.
            Doing::Scroll(s) if fine && now - s.heard < WHEEL_END => {}
            _ => {
                self.stop(now);
                let at = at.safe();
                self.fingers[0].down(at, now);
                let mut s = Scroll { finger: 0, sideways, at, goal: 0.0, glide, heard: now, stepped: now, waits: now };
                let slop = SLOP.copysign(by) * if sideways { self.ratio.max(0.1) } else { 1.0 };
                s.goal = s.along() + by + slop;
                s.go((s.along() + slop + by * if smooth { 1.0 } else { JOLT }).clamp(LIMIT[0], LIMIT[1]));
                self.fingers[0].plan(now, Phase::Move, s.at);
                self.doing = Doing::Scroll(s);
            }
        }
    }

    /// Two fingers around the pointer, apart for a positive number.
    pub fn pinch(&mut self, at: Spot, notches: f32, now: Time) {
        if self.taken() || notches == 0.0 {
            return;
        }
        let factor = notches.exp().clamp(0.2, 5.0);
        if let Doing::Pinch(p) = &mut self.doing {
            p.goal = (p.goal * factor).clamp(PINCH[0], PINCH[1]);
            p.heard = now;
            return;
        }
        self.stop(now);
        // Close together to move apart, and the other way round.
        let reach = if notches > 0.0 { 0.08 } else { 0.24 };
        let around = spot(at.x.clamp(0.3, 0.7), at.y.clamp(0.38, 0.62));
        let p = Pinch { around, reach, goal: (reach * factor).clamp(PINCH[0], PINCH[1]), heard: now, stepped: now };
        for (finger, at) in self.fingers.iter_mut().zip(p.places(self.ratio)) {
            finger.down(at, now);
        }
        self.doing = Doing::Pinch(p);
    }

    /// One finger from here to there, by itself.
    pub fn swipe(&mut self, from: Spot, to: Spot, now: Time) {
        if !self.taken() {
            self.stop(now);
            self.fingers[0].down(from, now);
            self.doing = Doing::Swipe(Swipe { from, to, since: now, stepped: now });
        }
    }

    /// Something is going on that the wheel does not interrupt.
    fn taken(&self) -> bool {
        matches!(self.doing, Doing::Press { .. } | Doing::Touch(_) | Doing::Swipe(_))
    }

    /// A finger on a Windows touch screen. The third and all others are ignored.
    pub fn touch(&mut self, pointer: u32, phase: Phase, at: Spot, now: Time) {
        if phase == Phase::Down && !matches!(self.doing, Doing::Touch(_)) {
            self.stop(now);
            self.doing = Doing::Touch([None; 2]);
        }
        let Doing::Touch(pointers) = &mut self.doing else { return };
        let wanted = if phase == Phase::Down { None } else { Some(pointer) };
        let Some(i) = pointers.iter().position(|p| *p == wanted) else { return };
        let at = at.clamped();
        match phase {
            Phase::Down => {
                pointers[i] = Some(pointer);
                self.fingers[i].down(at, now);
            }
            Phase::Move => self.fingers[i].plan(now, Phase::Move, at),
            Phase::Up => {
                pointers[i] = None;
                self.fingers[i].up(at, now, TAP);
                if *pointers == [None; 2] {
                    self.doing = Doing::Nothing;
                }
            }
        }
    }

    /// Ends what is going on, before something else begins. A tap that is still being held for its minimum stays.
    fn stop(&mut self, now: Time) {
        self.doing = Doing::Nothing;
        for finger in &mut self.fingers {
            if finger.busy() {
                finger.lift(now);
            }
        }
    }

    /// Everything off the glass: the window lost the focus, the picture turned or stopped.
    pub fn lift(&mut self, now: Time) {
        self.doing = Doing::Nothing;
        self.fingers.iter_mut().for_each(|f| f.lift(now));
    }

    /// The connection broke. The other side has lifted everything by itself.
    pub fn forget(&mut self) {
        *self = Hand { ratio: self.ratio, ..Default::default() };
    }

    /// True while a finger lies on the glass or will do so in a moment.
    pub fn busy(&self) -> bool {
        self.fingers.iter().any(Finger::busy)
    }

    /// Where fingers lie that the person steers directly. Those of the wheel and of a planned swipe are not shown.
    pub fn shown(&self) -> [Option<Spot>; 2] {
        if matches!(self.doing, Doing::Scroll(_) | Doing::Swipe(_)) { [None; 2] } else { [self.fingers[0].lies, self.fingers[1].lies] }
    }

    /// Everything that is due by now, in order.
    pub fn tick(&mut self, now: Time) -> Vec<Step> {
        self.advance(now);
        let mut steps = Vec::new();
        for (finger, id) in self.fingers.iter_mut().zip(1..) {
            finger.tick(id, now, &mut steps);
        }
        steps
    }

    /// When `tick` has something to do again. `None`: not before the next input.
    pub fn next(&self, now: Time) -> Option<Time> {
        let moving = match &self.doing {
            Doing::Scroll(s) => Some(s.stepped + STEP),
            Doing::Pinch(p) => Some(p.stepped + STEP),
            Doing::Swipe(s) => Some(s.stepped + STEP),
            Doing::Press { long: true, since } if now - since < LONG_PRESS => Some(since + LONG_PRESS),
            _ => None,
        };
        self.fingers.iter().filter_map(|f| f.next(now)).chain(moving).reduce(Time::min)
    }

    fn advance(&mut self, now: Time) {
        let ratio = self.ratio;
        match &mut self.doing {
            Doing::Press { long: true, since } if now - *since >= LONG_PRESS => {
                let at = self.pointer;
                self.fingers[0].plan(now, Phase::Move, at);
            }
            Doing::Scroll(s) => {
                if s.advance(&mut self.fingers, now) {
                    self.fingers[s.finger].up(s.at, now, 0.0);
                    self.doing = Doing::Nothing;
                }
            }
            Doing::Swipe(s) => {
                s.stepped = now;
                let at = s.place(now);
                if self.fingers[0].lies != Some(at) {
                    self.fingers[0].plan(now, Phase::Move, at);
                } else if at == s.to && self.fingers[0].rested(now) {
                    self.fingers[0].up(at, now, 0.0);
                    self.doing = Doing::Nothing;
                }
            }
            Doing::Pinch(p) => {
                let near = 1.0 - (-(now - p.stepped) / GLIDE_FINE).exp() as f32;
                p.stepped = now;
                p.reach += (p.goal - p.reach) * near;
                let places = p.places(ratio);
                let done = now - p.heard >= WHEEL_END && self.fingers.iter().all(|f| f.rested(now));
                let still = (p.goal - p.reach).abs() < 0.001;
                for (finger, at) in self.fingers.iter_mut().zip(places) {
                    if done {
                        finger.up(at, now, 0.0);
                    } else if !still {
                        finger.plan(now, Phase::Move, at);
                    }
                }
                if done {
                    self.doing = Doing::Nothing;
                }
            }
            _ => {}
        }
    }
}

impl Scroll {
    fn along(&self) -> f32 {
        if self.sideways { self.at.x } else { self.at.y }
    }

    fn go(&mut self, to: f32) {
        if self.sideways { self.at.x = to } else { self.at.y = to }
    }

    /// Moves the finger on. True when the wheel has stopped and the finger has rested.
    fn advance(&mut self, fingers: &mut [Finger; 2], now: Time) -> bool {
        let near = 1.0 - (-(now - self.stepped) / self.glide).exp() as f32;
        self.stepped = now;
        let from = self.along();
        let left = self.goal - from;
        if left.abs() < 0.0008 {
            if left != 0.0 {
                // The rest at once. Left out, it would add up for a wheel that turns slowly in small parts.
                self.go(self.goal);
                fingers[self.finger].plan(now, Phase::Move, self.at);
                return false;
            }
            return now - self.heard >= WHEEL_END && fingers[self.finger].rested(now);
        }
        if now < self.waits {
            return false;
        }
        let end = if left > 0.0 { LIMIT[1] } else { LIMIT[0] };
        if from != end {
            self.go((from + left * near).clamp(LIMIT[0], LIMIT[1]));
            fingers[self.finger].plan(now, Phase::Move, self.at);
            return false;
        }
        fingers[self.finger].up(self.at, now + HAND_OVER, 0.0);
        let start = if left > 0.0 { SAFE[0] } else { SAFE[1] };
        self.go(start);
        self.goal = start + left;
        self.finger = 1 - self.finger;
        fingers[self.finger].down(self.at, now);
        self.waits = now + HAND_OVER;
        false
    }
}

impl Swipe {
    fn place(&self, now: Time) -> Spot {
        let left = 1.0 - ((now - self.since) / SWIPE).min(1.0) as f32;
        let to_go = |from: f32, to: f32| to + (from - to) * left * left;
        spot(to_go(self.from.x, self.to.x), to_go(self.from.y, self.to.y))
    }
}

impl Pinch {
    /// Slightly tilted, as thumb and forefinger are.
    fn places(&self, ratio: f32) -> [Spot; 2] {
        let (dx, dy) = (self.reach * 0.45 * ratio.max(0.1), self.reach * 0.9);
        let Spot { x, y } = self.around;
        [spot(x - dx, y + dy).clamped(), spot(x + dx, y - dy).clamped()]
    }
}
