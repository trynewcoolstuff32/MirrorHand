// SPDX-License-Identifier: FSL-1.1-MIT
//! Icons drawn from lines. Each one fits a square of side 1 around its centre; the caller gives centre, size and
//! colour. The line width is a part of the size, so that they stay equally heavy at every scale.

use windows::core::Result;

use crate::canvas::{Canvas, Color};
use crate::geometry::{Path, Point, point, rect, rounded};

const LINE: f32 = 0.084;

/// What all icons of one colour look like as a function.
pub type Icon = fn(&Canvas, Point, f32, Color) -> Result<()>;

struct Place {
    corner: Point,
    size: f32,
}

impl Place {
    fn new(center: Point, size: f32) -> Place {
        Place { corner: center - point(size, size) * 0.5, size }
    }

    fn path(&self, path: Path) -> Path {
        path.placed(self.corner, self.size)
    }
}

/// Two screens, one in front of the other: the logo of MirrorHand, with the measures from `brand/README.md`. The line
/// of the back one shines faintly through the pane of the front one.
pub fn mark(canvas: &Canvas, center: Point, size: f32, [front, back, pane]: [Color; 3]) -> Result<()> {
    let at = Place::new(center, size);
    for (corner, line, covers) in [(0.05, back, 0.30), (0.35, front, 0.72)] {
        let screen = at.path(rounded(rect(corner, corner, 0.6, 0.6), 0.15));
        canvas.fill(&screen, pane.alpha(covers))?;
        canvas.stroke(&screen, size * 0.10, line)?;
    }
    Ok(())
}

pub fn home(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let roof = Path::from(0.072, 0.465).to(0.5, 0.088).to(0.928, 0.465);
    let walls = Path::from(0.139, 0.41).arc(point(0.24, 0.81), 0.101, 180.0, 90.0).arc(point(0.76, 0.81), 0.101, 90.0, 0.0).to(0.861, 0.41);
    let door = Path::from(0.39, 0.90).arc(point(0.46, 0.66), 0.07, 180.0, 270.0).arc(point(0.54, 0.66), 0.07, 270.0, 360.0).to(0.61, 0.90);
    for path in [roof, walls, door] {
        canvas.stroke(&at.path(path), size * LINE, color)?;
    }
    Ok(())
}

pub fn lock(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let bow = Path::from(0.31, 0.46).arc(point(0.5, 0.29), 0.19, 180.0, 360.0).to(0.69, 0.46);
    canvas.stroke(&at.path(bow), size * 0.10, color)?;
    canvas.fill(&at.path(rounded(rect(0.17, 0.43, 0.66, 0.50), 0.13)), color)
}

/// The app switcher: one card in front of another whose hidden part is left out.
pub fn cards(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let front = rounded(rect(0.062, 0.302, 0.671, 0.614), 0.12);
    let back =
        Path::from(0.31, 0.225).arc(point(0.43, 0.203), 0.12, 180.0, 270.0).arc(point(0.82, 0.203), 0.12, 270.0, 360.0).arc(point(0.82, 0.55), 0.12, 0.0, 90.0);
    canvas.stroke(&at.path(front), size * LINE, color)?;
    canvas.stroke(&at.path(back), size * LINE, color)
}

/// The line of the three buttons in the title bars of Windows.
const TITLE_LINE: f32 = 0.115;

pub fn minimize(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    canvas.stroke(&Place::new(center, size).path(Path::from(0.0, 0.5).to(1.0, 0.5)), size * TITLE_LINE, color)
}

pub fn maximize(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    canvas.stroke(&Place::new(center, size).path(rounded(rect(0.0, 0.0, 1.0, 1.0), 0.16)), size * TITLE_LINE, color)
}

pub fn restore(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let back = Path::from(0.26, 0.0).to(0.80, 0.0).arc(point(0.80, 0.20), 0.20, 270.0, 360.0).to(1.0, 0.74);
    canvas.stroke(&at.path(rounded(rect(0.0, 0.24, 0.76, 0.76), 0.16)), size * TITLE_LINE, color)?;
    canvas.stroke(&at.path(back), size * TITLE_LINE, color)
}

pub fn close(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let path = Path::from(0.0, 0.0).to(1.0, 1.0).to(0.5, 0.5).to(1.0, 0.0).to(0.0, 1.0);
    canvas.stroke(&Place::new(center, size).path(path), size * TITLE_LINE, color)
}

pub fn dots(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    for i in [-1.0, 0.0, 1.0] {
        canvas.dot(center + point(i * size * 0.345, 0.0), size * 0.107, color)?;
    }
    Ok(())
}

/// Five bars like a voice being heard: somebody else is at work. `phase` counts in turns, one is a whole swing.
pub fn wave(canvas: &Canvas, center: Point, size: f32, phase: f32, color: Color) -> Result<()> {
    for (i, height) in [0.40, 0.72, 1.0, 0.72, 0.40].into_iter().enumerate() {
        let swing = ((phase - i as f32 * 0.17) * std::f32::consts::TAU).sin();
        let half = size * height * (0.68 + 0.32 * swing) / 2.0;
        let x = center.x + (i as f32 - 2.0) * size * 0.215;
        canvas.stroke(&Path::from(x, center.y - half).to(x, center.y + half), size * 0.115, color)?;
    }
    Ok(())
}

/// How much is done, from 0 to 1: a ring that closes.
pub fn ring(canvas: &Canvas, center: Point, size: f32, part: f32, color: Color) -> Result<()> {
    let (radius, line) = (size * 0.42, size * 0.13);
    let arc = |to: f32| {
        let from = Path::from(center.x, center.y - radius);
        from.arc(center, radius, -90.0, -90.0 + 360.0 * to)
    };
    canvas.stroke(&arc(1.0), line, color.alpha(0.28))?;
    canvas.stroke(&arc(part.max(0.01)), line, color)
}

pub fn cross(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    // In one go, or the middle would be darker in a colour that lets something shine through.
    let path = Path::from(0.0, 0.0).to(1.0, 1.0).to(0.5, 0.5).to(1.0, 0.0).to(0.0, 1.0);
    canvas.stroke(&at.path(path), size * 0.17, color)
}

pub fn pause(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    for side in [-1.0, 1.0] {
        let bar = rect(center.x + side * size * 0.24 - size * 0.12, center.y - size * 0.42, size * 0.24, size * 0.84);
        canvas.fill(&rounded(bar, size * 0.07), color)?;
    }
    Ok(())
}

pub fn play(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let path = at.path(Path::from(0.26, 0.16).to(0.88, 0.5).to(0.26, 0.84).close());
    canvas.fill(&path, color)?;
    canvas.stroke(&path, size * 0.12, color) // rounds the corners
}

/// To the title before.
pub fn previous(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    skip(canvas, center, size, -1.0, color)
}

pub fn next(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    skip(canvas, center, size, 1.0, color)
}

/// Two arrows that go to one side.
fn skip(canvas: &Canvas, center: Point, size: f32, side: f32, color: Color) -> Result<()> {
    for x in [-0.44, 0.02] {
        let at = |dx: f32, y: f32| point(center.x + side * (x + dx) * size, center.y + y * size);
        let [top, tip, foot] = [at(0.0, -0.27), at(0.42, 0.0), at(0.0, 0.27)];
        let path = Path::from(top.x, top.y).to(tip.x, tip.y).to(foot.x, foot.y).close();
        canvas.fill(&path, color)?;
        canvas.stroke(&path, size * 0.09, color)?; // rounds the corners
    }
    Ok(())
}

/// A screen that plays something.
pub fn film(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(rounded(rect(0.0, 0.14, 1.0, 0.72), 0.15)), size * LINE, color)?;
    play(canvas, center + point(size * 0.02, 0.0), size * 0.36, color)
}

pub fn person(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.dot(at.corner + point(0.5, 0.27) * size, size * 0.215, color)?;
    let shoulders = Path::from(0.09, 0.93).arc(point(0.5, 0.965), 0.41, 185.0, 355.0).close();
    canvas.fill(&at.path(shoulders), color)
}

/// Most of a circle, as a thing that is still looking for something.
pub fn search_ring(canvas: &Canvas, center: Point, size: f32, turn: f32, color: Color) -> Result<()> {
    let from = turn * 360.0 - 90.0;
    let radius = size * 0.4;
    let start = from.to_radians();
    let path = Path::from(center.x + radius * start.cos(), center.y + radius * start.sin()).arc(center, radius, from, from + 270.0);
    canvas.stroke(&path, size * 0.13, color)
}

pub fn check(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(Path::from(0.14, 0.54).to(0.39, 0.78).to(0.87, 0.24)), size * 0.14, color)
}

/// Up and to the right: opens the window.
pub fn arrow_out(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(Path::from(0.10, 0.90).to(0.88, 0.12)), size * 0.10, color)?;
    canvas.stroke(&at.path(Path::from(0.33, 0.11).to(0.89, 0.11).to(0.89, 0.67)), size * 0.10, color)
}

pub fn arrow_up(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(Path::from(0.5, 0.90).to(0.5, 0.12)), size * 0.14, color)?;
    canvas.stroke(&at.path(Path::from(0.17, 0.45).to(0.5, 0.12).to(0.83, 0.45)), size * 0.14, color)
}

/// What a person says.
pub fn bubble(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let r = 0.23;
    let path = Path::from(0.05 + r, 0.10)
        .arc(point(0.95 - r, 0.10 + r), r, 270.0, 360.0)
        .arc(point(0.95 - r, 0.76 - r), r, 0.0, 90.0)
        .to(0.47, 0.76)
        .to(0.27, 0.93)
        .to(0.27, 0.76)
        .arc(point(0.05 + r, 0.76 - r), r, 90.0, 180.0)
        .arc(point(0.05 + r, 0.10 + r), r, 180.0, 270.0)
        .close();
    canvas.stroke(&Place::new(center, size).path(path), size * LINE, color)
}

/// A finger on the glass, as MirrorHand shows it.
pub fn touch(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    canvas.dot(center, size * 0.20, color)?;
    canvas.stroke(&Path::from(center.x, center.y - size * 0.41).arc(center, size * 0.41, -90.0, 270.0).close(), size * LINE, color)
}

/// There is more behind it. `open`: from 0, to the right, to 1, down.
pub fn chevron(canvas: &Canvas, center: Point, size: f32, open: f32, color: Color) -> Result<()> {
    let (sin, cos) = (open * std::f32::consts::FRAC_PI_2).sin_cos();
    let turned = |x: f32, y: f32| center + point(x * cos - y * sin, x * sin + y * cos) * size;
    let [a, b, c] = [turned(-0.2, -0.4), turned(0.2, 0.0), turned(-0.2, 0.4)];
    canvas.stroke(&Path::from(a.x, a.y).to(b.x, b.y).to(c.x, c.y), size * 0.16, color)
}

/// Something else can be chosen here.
pub fn chevrons(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    for (tip, foot) in [(0.06, 0.36), (0.94, 0.64)] {
        canvas.stroke(&at.path(Path::from(0.2, foot).to(0.5, tip).to(0.8, foot)), size * 0.13, color)?;
    }
    Ok(())
}

/// The iPhone's own keyboard: a frame, two rows of keys and the space bar.
pub fn keyboard(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(rounded(rect(0.0, 0.17, 1.0, 0.66), 0.13)), size * LINE, color)?;
    for (y, shift) in [(0.355, 0.0), (0.51, 0.0)] {
        for i in 0..5 {
            canvas.dot(at.corner + point(0.19 + 0.155 * i as f32 + shift, y) * size, size * 0.047, color)?;
        }
    }
    canvas.stroke(&at.path(Path::from(0.31, 0.665).to(0.69, 0.665)), size * LINE, color)
}

/// Two screens, as on the button for screen mirroring in the Control Center.
pub fn mirroring(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let front = rounded(rect(0.30, 0.37, 0.66, 0.47), 0.10);
    let back =
        Path::from(0.20, 0.63).arc(point(0.14, 0.53), 0.10, 90.0, 180.0).arc(point(0.14, 0.26), 0.10, 180.0, 270.0).arc(point(0.60, 0.26), 0.10, 270.0, 360.0);
    canvas.stroke(&at.path(back), size * 0.09, color)?;
    canvas.fill(&at.path(front), color)
}

/// Brightness.
pub fn sun(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    canvas.dot(center, size * 0.21, color)?;
    for i in 0..8 {
        let (sin, cos) = (i as f32 * std::f32::consts::FRAC_PI_4).sin_cos();
        let [from, to] = [0.34, 0.44].map(|r| center + point(cos, sin) * (r * size));
        canvas.stroke(&Path::from(from.x, from.y).to(to.x, to.y), size * LINE, color)?;
    }
    Ok(())
}

/// Volume.
pub fn speaker(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let body = Path::from(0.06, 0.38).to(0.20, 0.38).to(0.42, 0.20).to(0.42, 0.80).to(0.20, 0.62).to(0.06, 0.62).close();
    canvas.fill(&at.path(body.clone()), color)?;
    canvas.stroke(&at.path(body), size * 0.05, color)?;
    for radius in [0.13, 0.27, 0.41] {
        let from = point(0.50, 0.5) + point(45f32.to_radians().cos(), -45f32.to_radians().sin()) * radius;
        canvas.stroke(&at.path(Path::from(from.x, from.y).arc(point(0.50, 0.5), radius, -45.0, 45.0)), size * LINE, color)?;
    }
    Ok(())
}

/// Four bars, each higher than the one before.
pub fn signal(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    (0..4).try_for_each(|i| {
        let high = 0.20 + 0.135 * i as f32;
        canvas.fill(&at.path(rounded(rect(0.06 + 0.235 * i as f32, 0.80 - high, 0.17, high), 0.05)), color)
    })
}

/// A full battery.
pub fn battery(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    canvas.stroke(&at.path(rounded(rect(-0.08, 0.24, 1.04, 0.52), 0.17)), size * 0.05, color.alpha(0.6))?;
    canvas.fill(&at.path(rounded(rect(-0.01, 0.31, 0.90, 0.38), 0.11)), color)?;
    canvas.fill(&at.path(rounded(rect(1.01, 0.41, 0.06, 0.18), 0.03)), color.alpha(0.6))
}

/// Keeps what the phone shows.
pub fn camera(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let r = 0.11;
    let body = Path::from(0.04 + r, 0.255)
        .to(0.275, 0.255)
        .to(0.355, 0.13)
        .to(0.645, 0.13)
        .to(0.725, 0.255)
        .arc(point(0.96 - r, 0.255 + r), r, 270.0, 360.0)
        .arc(point(0.96 - r, 0.86 - r), r, 0.0, 90.0)
        .arc(point(0.04 + r, 0.86 - r), r, 90.0, 180.0)
        .arc(point(0.04 + r, 0.255 + r), r, 180.0, 270.0)
        .close();
    canvas.stroke(&at.path(body), size * LINE, color)?;
    canvas.stroke(&at.path(circle(point(0.5, 0.555), 0.165)), size * LINE, color)?;
    canvas.dot(at.corner + point(0.80, 0.40) * size, size * 0.042, color)
}

fn circle(center: Point, radius: f32) -> Path {
    Path::from(center.x, center.y - radius).arc(center, radius, -90.0, 270.0).close()
}

/// The four corners of a frame that finds something.
fn finder(canvas: &Canvas, at: &Place, color: Color) -> Result<()> {
    let (edge, r, long) = (0.07, 0.15, 0.27);
    for [x, y] in [[false, false], [true, false], [true, true], [false, true]] {
        let turn = |p: Point| point(if x { 1.0 - p.x } else { p.x }, if y { 1.0 - p.y } else { p.y });
        let mut path = Path::from(edge, edge + long).arc(point(edge + r, edge + r), r, 180.0, 270.0).to(edge + long, edge);
        path.start = turn(path.start);
        path.curves.iter_mut().for_each(|c| *c = c.map(turn));
        canvas.stroke(&at.path(path), at.size * LINE, color)?;
    }
    Ok(())
}

/// Takes text out of the picture.
pub fn text_frame(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    finder(canvas, &at, color)?;
    for (y, from, to) in [(0.36, 0.25, 0.75), (0.5, 0.25, 0.75), (0.64, 0.25, 0.56)] {
        canvas.stroke(&at.path(Path::from(from, y).to(to, y)), size * 0.066, color)?;
    }
    Ok(())
}

/// Reads and compares a text.
pub fn letter_frame(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    finder(canvas, &at, color)?;
    canvas.stroke(&at.path(Path::from(0.31, 0.39).to(0.31, 0.315).to(0.69, 0.315).to(0.69, 0.39)), size * 0.075, color)?;
    canvas.stroke(&at.path(Path::from(0.5, 0.315).to(0.5, 0.70)), size * 0.075, color)
}

pub fn folder(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let r = 0.10;
    let body = Path::from(0.04, 0.42)
        .arc(point(0.04 + r, 0.15 + r), r, 180.0, 270.0)
        .to(0.33, 0.15)
        .curve(point(0.40, 0.15), point(0.42, 0.26), point(0.50, 0.26))
        .arc(point(0.96 - r, 0.26 + r), r, 270.0, 360.0)
        .arc(point(0.96 - r, 0.86 - r), r, 0.0, 90.0)
        .arc(point(0.04 + r, 0.86 - r), r, 90.0, 180.0)
        .close();
    canvas.stroke(&at.path(body), size * LINE, color)?;
    canvas.stroke(&at.path(Path::from(0.04, 0.42).to(0.96, 0.42)), size * LINE, color)
}

/// Something that runs by itself.
pub fn bolt(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let path = Path::from(0.60, 0.05).to(0.17, 0.57).to(0.47, 0.57).to(0.39, 0.95).to(0.83, 0.41).to(0.53, 0.41).close();
    canvas.stroke(&Place::new(center, size).path(path), size * LINE, color)
}

pub fn gear(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    const TEETH: usize = 8;
    let on = |deg: f32, radius: f32| point(0.5 + radius * deg.to_radians().cos(), 0.5 + radius * deg.to_radians().sin());
    let (outer, inner) = (0.46, 0.355);
    let mut path: Option<Path> = None;
    for i in 0..TEETH {
        let middle = i as f32 * 360.0 / TEETH as f32 - 90.0;
        // Each tooth is narrower outside, and the valley to the next one follows the circle.
        for (deg, radius) in [(-13.5, inner), (-8.5, outer), (8.5, outer), (13.5, inner)] {
            let p = on(middle + deg, radius);
            path = Some(path.map_or_else(|| Path::from(p.x, p.y), |path| path.to(p.x, p.y)));
        }
        path = path.map(|p| p.arc(point(0.5, 0.5), inner, middle + 13.5, middle + 31.5));
    }
    let at = Place::new(center, size);
    canvas.stroke(&at.path(path.expect("it has teeth").close()), size * LINE, color)?;
    canvas.stroke(&at.path(circle(point(0.5, 0.5), 0.145)), size * LINE, color)
}

/// Stop, ask first: an open hand.
pub fn hand(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let r = 0.068;
    let (left, tops) = (0.285, [0.215, 0.125, 0.145, 0.235]);
    let mut path = Path::from(left, 0.63).to(left, tops[0]);
    for (i, top) in tops.into_iter().enumerate() {
        path = path.arc(point(left + r * (2 * i + 1) as f32, top), r, 180.0, 360.0);
    }
    let right = left + 8.0 * r;
    let path = path
        .to(right, 0.64)
        .curve(point(right, 0.83), point(0.72, 0.95), point(0.56, 0.95))
        .curve(point(0.42, 0.95), point(0.35, 0.89), point(0.28, 0.78))
        .to(0.155, 0.575)
        .curve(point(0.10, 0.48), point(0.215, 0.415), point(left, 0.51));
    canvas.stroke(&at.path(path), size * 0.076, color)?;
    for i in 1..4 {
        let x = left + 2.0 * r * i as f32;
        canvas.stroke(&at.path(Path::from(x, tops[i - 1].max(tops[i])).to(x, 0.49)), size * 0.076, color)?;
    }
    Ok(())
}

pub fn pen(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let body = Path::from(0.09, 0.91)
        .to(0.165, 0.655)
        .to(0.665, 0.155)
        .curve(point(0.73, 0.09), point(0.80, 0.09), point(0.855, 0.145))
        .curve(point(0.91, 0.20), point(0.91, 0.27), point(0.845, 0.335))
        .to(0.345, 0.835)
        .close();
    canvas.stroke(&at.path(body), size * LINE, color)?;
    canvas.stroke(&at.path(Path::from(0.575, 0.245).to(0.755, 0.425)), size * LINE, color)
}

/// All apps: nine dots.
pub fn grid(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    for i in 0..9 {
        canvas.dot(center + point((i % 3) as f32 - 1.0, (i / 3) as f32 - 1.0) * (size * 0.36), size * 0.095, color)?;
    }
    Ok(())
}

/// One sheet in front of another, for the app switcher.
pub fn sheets(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let back = Path::from(0.12, 0.215)
        .curve(point(0.07, 0.235), point(0.06, 0.28), point(0.06, 0.34))
        .arc(point(0.19, 0.81), 0.13, 180.0, 90.0)
        .to(0.63, 0.94)
        .curve(point(0.70, 0.94), point(0.745, 0.93), point(0.77, 0.88));
    canvas.stroke(&at.path(rounded(rect(0.25, 0.05, 0.69, 0.71), 0.13)), size * LINE, color)?;
    canvas.stroke(&at.path(back), size * LINE, color)
}

/// Something is about to leave.
pub fn plane(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    let (tip, fold) = (point(0.95, 0.06), point(0.415, 0.60));
    let body = Path::from(tip.x, tip.y).to(0.05, 0.385).to(fold.x, fold.y).to(0.61, 0.95).close();
    canvas.stroke(&at.path(body), size * 0.072, color)?;
    canvas.stroke(&at.path(Path::from(fold.x, fold.y).to(tip.x, tip.y)), size * 0.072, color)
}
