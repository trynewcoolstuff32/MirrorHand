// SPDX-License-Identifier: FSL-1.1-MIT
//! Movement as a function of time. Nothing here counts frames, so it looks the same at 60 and at 240 Hz.

use crate::theme::motion::MARKS_PER_SECOND;

/// Seconds on the clock that Windows also uses for pictures (QueryPerformanceCounter).
pub type Time = f64;

/// Marks that move all the time do so in steps that nobody can tell from a smooth movement.
pub fn step(time: Time) -> Time {
    (time * MARKS_PER_SECOND).floor() / MARKS_PER_SECOND
}

/// A value on a spring. A new target keeps the speed it has, so an interrupted movement never jerks.
#[derive(Clone, Copy, Debug)]
pub struct Spring {
    target: f32,
    offset: f32,
    speed: f32,
    since: Time,
    response: f32,
    damping: f32,
}

/// Roughly the duration in seconds and how much it swings past the target (1: not at all).
#[derive(Clone, Copy, Debug)]
pub struct Feel {
    pub response: f32,
    pub damping: f32,
}

impl Spring {
    pub const fn at(value: f32) -> Spring {
        Spring { target: value, offset: 0.0, speed: 0.0, since: 0.0, response: 1.0, damping: 1.0 }
    }

    /// On its way from `value` with a speed (per second), like something that was pushed.
    pub fn thrown(value: f32, speed: f32, target: f32, now: Time, feel: Option<Feel>) -> Spring {
        let Some(Feel { response, damping }) = feel else { return Spring::at(target) };
        Spring { target, offset: value - target, speed, since: now, response, damping }
    }

    pub fn target(&self) -> f32 {
        self.target
    }

    /// `None` jumps, for people who switched animations off.
    pub fn aim(&mut self, target: f32, now: Time, feel: Option<Feel>) {
        let Some(feel) = feel else {
            *self = Spring::at(target);
            return;
        };
        if target == self.target {
            return;
        }
        let (value, speed) = self.state(now);
        *self = Spring { target, offset: value - target, speed, since: now, response: feel.response, damping: feel.damping };
    }

    pub fn value(&self, now: Time) -> f32 {
        self.state(now).0
    }

    /// True once nobody can see a difference to the target any more.
    pub fn rests(&self, now: Time) -> bool {
        let t = (now - self.since).max(0.0) as f32;
        let swing = self.offset.abs() + self.speed.abs() * self.response;
        swing * (-self.damping * std::f32::consts::TAU / self.response * t * 0.9).exp() < 0.002 * self.offset.abs().max(1.0)
    }

    fn state(&self, now: Time) -> (f32, f32) {
        if self.rests(now) {
            return (self.target, 0.0);
        }
        let t = (now - self.since).max(0.0) as f32;
        let omega = std::f32::consts::TAU / self.response;
        let decay = self.damping * omega;
        let fall = (-decay * t).exp();
        let (a, v) = (self.offset, self.speed);
        if self.damping >= 1.0 {
            let b = v + omega * a;
            let value = (a + b * t) * fall;
            return (self.target + value, b * fall - omega * value);
        }
        let swing = omega * (1.0 - self.damping * self.damping).sqrt();
        let b = (v + decay * a) / swing;
        let (sin, cos) = (swing * t).sin_cos();
        let value = (a * cos + b * sin) * fall;
        (self.target + value, (b * cos - a * sin) * swing * fall - decay * value)
    }
}

/// A value that moves evenly from one number to another, with its own duration for each direction.
#[derive(Clone, Copy, Debug)]
pub struct Fade {
    from: f32,
    to: f32,
    start: Time,
    length: f32,
}

impl Fade {
    pub const fn at(value: f32) -> Fade {
        Fade { from: value, to: value, start: 0.0, length: 0.0 }
    }

    pub fn target(&self) -> f32 {
        self.to
    }

    /// Turning back halfway takes only half the time.
    pub fn aim(&mut self, to: f32, now: Time, seconds: f32) {
        if to != self.to {
            let from = self.value(now);
            *self = Fade { from, to, start: now, length: seconds * (to - from).abs().min(1.0) };
        }
    }

    /// Fast at the start and gentle at the end.
    pub fn value(&self, now: Time) -> f32 {
        let t = if self.length > 0.0 { ((now - self.start) as f32 / self.length).clamp(0.0, 1.0) } else { 1.0 };
        self.from + (self.to - self.from) * (1.0 - (1.0 - t).powi(3))
    }

    pub fn rests(&self, now: Time) -> bool {
        now - self.start >= f64::from(self.length)
    }
}
