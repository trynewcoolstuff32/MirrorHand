// SPDX-License-Identifier: FSL-1.1-MIT
//! Points, rectangles and the corner shape of Apple's devices. Physical pixels throughout.

pub use windows_numerics::Vector2 as Point;

pub const fn point(x: f32, y: f32) -> Point {
    Point { x, y }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Rect {
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

pub const fn rect(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect { x, y, w, h }
}

impl Rect {
    pub fn right(self) -> f32 {
        self.x + self.w
    }

    pub fn bottom(self) -> f32 {
        self.y + self.h
    }

    pub fn center(self) -> Point {
        point(self.x + self.w / 2.0, self.y + self.h / 2.0)
    }

    pub fn around(center: Point, w: f32, h: f32) -> Rect {
        rect(center.x - w / 2.0, center.y - h / 2.0, w, h)
    }

    pub fn contains(self, p: Point) -> bool {
        p.x >= self.x && p.x < self.right() && p.y >= self.y && p.y < self.bottom()
    }

    /// Smaller by `by` on every side; larger if `by` is negative.
    pub fn inset(self, by: f32) -> Rect {
        rect(self.x + by, self.y + by, (self.w - 2.0 * by).max(0.0), (self.h - 2.0 * by).max(0.0))
    }

    pub fn moved(self, by: Point) -> Rect {
        rect(self.x + by.x, self.y + by.y, self.w, self.h)
    }

    /// Place and size in pixels, from units of `scale` pixels.
    pub fn times(self, scale: f32) -> Rect {
        rect(self.x * scale, self.y * scale, self.w * scale, self.h * scale)
    }

    /// The smallest rectangle around both.
    pub fn with(self, other: Rect) -> Rect {
        let (x, y) = (self.x.min(other.x), self.y.min(other.y));
        rect(x, y, self.right().max(other.right()) - x, self.bottom().max(other.bottom()) - y)
    }

    /// Sides on whole pixels, so that straight edges stay sharp.
    pub fn rounded(self) -> Rect {
        let (x, y) = (self.x.round(), self.y.round());
        rect(x, y, self.right().round() - x, self.bottom().round() - y)
    }
}

/// How far a corner blends into its sides: 0 is a quarter circle, 0.6 is what Apple's hardware and icons show.
const SMOOTH: f32 = 0.6;

/// A start point and cubic curves (two control points and the end). Straight lines are curves too, so that everything
/// that draws or measures a path handles one kind of segment.
#[derive(Clone, Debug, PartialEq)]
pub struct Path {
    pub start: Point,
    pub curves: Vec<[Point; 3]>,
    pub closed: bool,
}

impl Path {
    pub fn from(x: f32, y: f32) -> Path {
        Path { start: point(x, y), curves: Vec::new(), closed: false }
    }

    fn end(&self) -> Point {
        self.curves.last().map_or(self.start, |c| c[2])
    }

    pub fn to(mut self, x: f32, y: f32) -> Path {
        self.curves.push(line(self.end(), point(x, y)));
        self
    }

    pub fn curve(mut self, a: Point, b: Point, end: Point) -> Path {
        self.curves.push([a, b, end]);
        self
    }

    /// Part of a circle, angles in degrees clockwise from the right. Continues the path with a line to its beginning.
    pub fn arc(mut self, center: Point, radius: f32, from: f32, to: f32) -> Path {
        let on = |deg: f32| center + point(deg.to_radians().cos(), deg.to_radians().sin()) * radius;
        let steps = ((to - from).abs() / 45.0).ceil().max(1.0);
        let step = (to - from) / steps;
        let handle = 4.0 / 3.0 * (step.to_radians() / 4.0).tan() * radius;
        let ahead = |deg: f32| point(-deg.to_radians().sin(), deg.to_radians().cos()) * handle;
        self = self.to(on(from).x, on(from).y);
        for i in 0..steps as u32 {
            let (a, b) = (from + step * i as f32, from + step * (i + 1) as f32);
            self.curves.push([on(a) + ahead(a), on(b) - ahead(b), on(b)]);
        }
        self
    }

    pub fn close(mut self) -> Path {
        self.closed = true;
        self
    }

    /// The same path in another place and size, for icons drawn in their own small coordinates.
    pub fn placed(mut self, origin: Point, scale: f32) -> Path {
        self.start = origin + self.start * scale;
        self.curves.iter_mut().for_each(|c| *c = c.map(|p| origin + p * scale));
        self
    }
}

/// A rectangle with continuous corners. The curvature grows from zero along the side instead of jumping to 1/r where
/// a circle would begin. If a side is too short for that (a pill), the blend shrinks until the ends are half circles.
pub fn rounded(r: Rect, radius: f32) -> Path {
    corners(r, [radius; 4])
}

/// The same with a radius for each corner: top left, top right, bottom right and bottom left. What leans on something
/// is square on that side.
pub fn corners(r: Rect, [top_left, top_right, bottom_right, bottom_left]: [f32; 4]) -> Path {
    // Each corner is described once, for the top right one, and turned by 90 degrees for the others. With it come the
    // corners at the other ends of its two sides, which want their part of them.
    let turns: [(Point, Point, Point, f32, [f32; 2]); 4] = [
        (point(r.right(), r.y), point(-1.0, 0.0), point(0.0, 1.0), top_right, [top_left, bottom_right]),
        (point(r.right(), r.bottom()), point(0.0, -1.0), point(-1.0, 0.0), bottom_right, [bottom_left, top_right]),
        (point(r.x, r.bottom()), point(1.0, 0.0), point(0.0, -1.0), bottom_left, [bottom_right, top_left]),
        (point(r.x, r.y), point(0.0, 1.0), point(1.0, 0.0), top_left, [top_right, bottom_left]),
    ];
    let corner = |radius: f32, [wide, high]: [f32; 2]| {
        let part = |other: f32| if other > 0.0 { 0.5 } else { 1.0 };
        let room = (r.w * part(wide)).min(r.h * part(high));
        let radius = radius.clamp(0.0, room.max(0.0));
        if radius <= 0.0 { Corner::new(0.0, 0.0) } else { Corner::new(radius, SMOOTH.min(room / radius - 1.0).max(0.0)) }
    };
    let start = point(r.x + corner(top_left, [top_right, bottom_left]).reach, r.y);
    let mut curves = Vec::with_capacity(16);
    let mut last = start;
    for (tip, back, on, radius, others) in turns {
        // `back` points from the corner along the side we arrive on, `on` along the side we leave on.
        let place = |p: Point| tip + back * p.x + on * p.y;
        let corner = corner(radius, others);
        curves.push(line(last, place(point(corner.reach, 0.0))));
        if corner.reach > 0.0 {
            curves.extend(corner.curves.iter().map(|c| c.map(place)));
        }
        last = place(point(0.0, corner.reach));
    }
    Path { start, curves, closed: true }
}

struct Corner {
    reach: f32,
    curves: [[Point; 3]; 3],
}

impl Corner {
    /// Distances from the corner point along both sides: `x` along the arriving side, `y` along the leaving one.
    fn new(radius: f32, smooth: f32) -> Corner {
        let quarter = std::f32::consts::FRAC_PI_2;
        let reach = (1.0 + smooth) * radius;
        // The circle keeps the middle part of the quarter; on both sides a curve leads over to the straight line.
        let lead = quarter * smooth / 2.0;
        let arc = quarter * (1.0 - smooth);
        // Where the circle begins, seen from the corner point, and the direction it has there.
        let on_circle = |angle: f32| point(radius - radius * angle.sin(), radius - radius * angle.cos());
        let from = on_circle(lead);
        let along = point(-lead.cos(), lead.sin());
        // The tangent in that point meets the side here; the first control point keeps the curvature continuous.
        let meet = point(from.x + from.y / lead.tan().max(1e-6), 0.0);
        let meet = if smooth > 0.0 { meet } else { from };
        let first = point(meet.x + (reach - meet.x) / 3.0, 0.0);
        let handle = along * (4.0 / 3.0 * (arc / 4.0).tan() * radius);
        let to = point(from.y, from.x);
        let mirror = |p: Point| point(p.y, p.x);
        Corner { reach, curves: [[first, meet, from], [from + handle, mirror(from + handle), to], [mirror(meet), mirror(first), point(0.0, reach)]] }
    }
}

fn line(from: Point, to: Point) -> [Point; 3] {
    [from + (to - from) * (1.0 / 3.0), from + (to - from) * (2.0 / 3.0), to]
}
