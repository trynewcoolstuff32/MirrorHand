// SPDX-License-Identifier: FSL-1.1-MIT
//! Where the phone may be on the desktop, and how large.

use crate::geometry::{Point, Rect, point, rect};
use crate::phone::Phone;
use crate::theme::place::{REST, STEPS};
use crate::theme::{bar, drawer};

/// From how far an edge of the monitor draws the phone to itself.
const PULL: f32 = 20.0;
/// Once held, the hand has to go further to get it loose; otherwise it would jump back and forth in between.
const HOLD: f32 = 32.0;
/// This much of the phone always stays in reach.
const IN_REACH: f32 = 90.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Monitor {
    pub bounds: Rect,
    /// Without the taskbar.
    pub work: Rect,
    /// 1.5 for 150 %.
    pub scale: f32,
}

/// The monitor at a point, or the nearest one.
pub fn monitor(monitors: &[Monitor], at: Point) -> Monitor {
    let away = |m: &Monitor| {
        let dx = (m.work.x - at.x).max(at.x - m.work.right()).max(0.0);
        let dy = (m.work.y - at.y).max(at.y - m.work.bottom()).max(0.0);
        dx * dx + dy * dy
    };
    let nearest = monitors.iter().min_by(|a, b| away(a).total_cmp(&away(b)));
    nearest.copied().unwrap_or(Monitor { bounds: rect(0.0, 0.0, 1920.0, 1080.0), work: rect(0.0, 0.0, 1920.0, 1040.0), scale: 1.0 })
}

/// Pixels per unit of the phone: the wanted size, or the largest that fits with the bar above and the drawer beside it.
pub fn unit(picture: (u32, u32), size: f32, monitor: &Monitor) -> f32 {
    let one = Phone::new(picture, 1.0).screen;
    let high = monitor.work.h - (bar::HEIGHT + 2.0 * REST) * monitor.scale;
    let wide = monitor.work.w - (drawer::ROOM + 2.0 * REST) * monitor.scale;
    (size * monitor.scale).min(high / one.h).min(wide / one.w).max(0.1)
}

/// The largest size that fits there.
pub fn largest(picture: (u32, u32), monitor: &Monitor) -> f32 {
    unit(picture, f32::MAX, monitor) / monitor.scale
}

/// Room above the phone for the bar.
fn above(monitor: &Monitor) -> f32 {
    (bar::HEIGHT * monitor.scale).ceil()
}

/// Moves the phone so far that its drawer has room on one side. It has already nearly everywhere: only a phone on its
/// side, or a narrow monitor, leaves too little on both.
pub fn with_room(body: Rect, monitor: &Monitor) -> Rect {
    let (work, room) = (monitor.work, drawer::ROOM * monitor.scale);
    let (left, right) = (body.x - work.x, work.right() - body.right());
    let x = match () {
        () if left.max(right) >= room => body.x,
        () if right >= left => (work.right() - room - body.w).max(work.x),
        () => (work.x + room).min(work.right() - body.w),
    };
    rect(x.round(), body.y, body.w, body.h)
}

/// Moves the phone so far that all of it is on the monitor, and its drawer too.
pub fn inside(body: Rect, monitor: &Monitor) -> Rect {
    let (work, top) = (monitor.work, above(monitor));
    let x = body.x.min(work.right() - body.w).max(work.x);
    let y = body.y.min(work.bottom() - body.h).max(work.y + top);
    with_room(rect(x, y, body.w, body.h), monitor)
}

/// While a hand moves it, the phone may hang out, but never so far that nobody could get it back.
pub fn reachable(body: Rect, monitor: &Monitor) -> Rect {
    let (work, keep) = (monitor.work, IN_REACH * monitor.scale);
    let x = body.x.clamp(work.x - body.w + keep, work.right() - keep);
    let y = body.y.clamp(work.y + above(monitor), (work.bottom() - keep).max(work.y + above(monitor)));
    rect(x, y, body.w, body.h)
}

/// The left side the phone gets when an edge of the monitor draws it to itself. `held`: it does already.
pub fn pulled(body: Rect, monitor: &Monitor, held: bool) -> Option<f32> {
    let (work, s) = (monitor.work, monitor.scale);
    let sides = [work.x + REST * s, work.right() - REST * s - body.w];
    sides.into_iter().find(|x| (body.x - x).abs() <= if held { HOLD } else { PULL } * s)
}

/// The corner in which the mini window comes to rest when it is let go at `body` with this speed (pixels per second).
pub fn corner(body: Rect, speed: Point, monitor: &Monitor) -> Rect {
    // As far as a thing slides that somebody pushes, not only where the hand let go.
    let end = body.center() + speed * 0.18;
    let (work, gap) = (monitor.work, REST * monitor.scale);
    let x = if end.x < work.center().x { work.x + gap } else { work.right() - gap - body.w };
    let y = if end.y < work.center().y { work.y + gap } else { work.bottom() - gap - body.h };
    rect(x, y, body.w, body.h)
}

/// The same for a new size: the middle stays where it is, but a phone that rests at an edge stays there.
pub fn resized(old: Rect, w: f32, h: f32, monitor: &Monitor) -> Rect {
    let mut new = Rect::around(old.center(), w, h);
    let left = monitor.work.x + REST * monitor.scale;
    let right = monitor.work.right() - REST * monitor.scale;
    if (old.x - left).abs() < 1.0 {
        new.x = left;
    } else if (old.right() - right).abs() < 1.0 {
        new.x = right - w;
    }
    inside(new, monitor)
}

/// The next size up or down.
pub fn step(size: f32, up: bool) -> f32 {
    let mut steps = STEPS.into_iter();
    let next = if up { steps.find(|s| *s > size * 1.02) } else { steps.rev().find(|s| *s < size * 0.98) };
    next.unwrap_or(size)
}

/// The size after a corner has been dragged from `from` to `to`, with the opposite corner at `fixed`.
pub fn dragged(size: f32, fixed: Point, from: Point, to: Point) -> f32 {
    // Along the diagonal; sideways movements of the hand do not count.
    let diagonal = from - fixed;
    let length = diagonal.x * diagonal.x + diagonal.y * diagonal.y;
    let along = ((to.x - fixed.x) * diagonal.x + (to.y - fixed.y) * diagonal.y) / length.max(1.0);
    (size * along).clamp(STEPS[0], STEPS[STEPS.len() - 1])
}

/// The rectangle of size `w` by `h` whose corner opposite to (`right`, `down`) lies at `fixed`.
pub fn from_corner(fixed: Point, w: f32, h: f32, right: bool, down: bool) -> Rect {
    let corner = point(if right { fixed.x } else { fixed.x - w }, if down { fixed.y } else { fixed.y - h });
    rect(corner.x, corner.y, w, h)
}
