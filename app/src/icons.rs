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

/// Two switches one above the other: how the iPhone draws its Control Center.
pub fn switches(canvas: &Canvas, center: Point, size: f32, color: Color) -> Result<()> {
    let at = Place::new(center, size);
    for (y, knob) in [(0.06, 0.73), (0.55, 0.27)] {
        canvas.stroke(&at.path(rounded(rect(0.04, y, 0.92, 0.39), 0.195)), size * 0.09, color)?;
        canvas.dot(at.corner + point(knob, y + 0.195) * size, size * 0.115, color)?;
    }
    Ok(())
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
