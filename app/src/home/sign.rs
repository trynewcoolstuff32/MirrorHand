// SPDX-License-Identifier: FSL-1.1-MIT
//! The small signs of the main window, all drawn for it from lines of one width. Each fits a square of side 1.

use windows::core::Result;

use crate::canvas::{Canvas, Color};
use crate::geometry::{Path, Point, point, rect, rounded};
use crate::icons;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sign {
    Phone,
    Folder,
    Bolt,
    Prompt,
    Clock,
    Gear,
    Screens,
    Mouse,
    Terminal,
    Share,
    Play,
    Stop,
    Bubble,
    Pencil,
    Scan,
    Hand,
    Lock,
    Tap,
    Key,
    App,
    Scroll,
    Switch,
    Search,
    Waves,
    Bell,
    Sound,
    Power,
    Link,
    Out,
    Up,
}

/// Lines in a square of side 1 around a centre.
struct Pen<'a> {
    canvas: &'a Canvas,
    corner: Point,
    size: f32,
    line: f32,
    color: Color,
}

impl Pen<'_> {
    fn line(&self, path: Path) -> Result<()> {
        self.canvas.stroke(&path.placed(self.corner, self.size), self.line, self.color)
    }

    /// Through all of these points.
    fn through(&self, points: &[(f32, f32)]) -> Result<()> {
        let from = Path::from(points[0].0, points[0].1);
        self.line(points[1..].iter().fold(from, |path, p| path.to(p.0, p.1)))
    }

    fn circle(&self, x: f32, y: f32, radius: f32) -> Result<()> {
        self.line(Path::from(x + radius, y).arc(point(x, y), radius, 0.0, 360.0).close())
    }

    fn frame(&self, x: f32, y: f32, w: f32, h: f32, corner: f32) -> Result<()> {
        self.line(rounded(rect(x, y, w, h), corner))
    }

    fn dot(&self, x: f32, y: f32, radius: f32) -> Result<()> {
        self.canvas.dot(self.corner + point(x, y) * self.size, radius * self.size, self.color)
    }
}

impl Sign {
    /// `line` is its width in pixels.
    pub fn draw(self, canvas: &Canvas, center: Point, size: f32, line: f32, color: Color) -> Result<()> {
        let pen = Pen { canvas, corner: center - point(size, size) * 0.5, size, line, color };
        match self {
            Sign::Phone => {
                pen.frame(0.20, 0.04, 0.60, 0.92, 0.14)?;
                pen.through(&[(0.42, 0.80), (0.58, 0.80)])
            }
            Sign::Folder => {
                let outline = Path::from(0.03, 0.40)
                    .arc(point(0.14, 0.23), 0.11, 180.0, 270.0)
                    .to(0.34, 0.12)
                    .curve(point(0.40, 0.12), point(0.42, 0.14), point(0.46, 0.19))
                    .to(0.49, 0.23)
                    .arc(point(0.86, 0.34), 0.11, 270.0, 360.0)
                    .arc(point(0.86, 0.77), 0.11, 0.0, 90.0)
                    .arc(point(0.14, 0.77), 0.11, 90.0, 180.0)
                    .close();
                pen.line(outline)?;
                pen.through(&[(0.03, 0.42), (0.97, 0.42)])
            }
            Sign::Bolt => pen.line(Path::from(0.60, 0.04).to(0.18, 0.57).to(0.46, 0.57).to(0.38, 0.96).to(0.82, 0.42).to(0.54, 0.42).close()),
            Sign::Prompt => {
                pen.through(&[(0.06, 0.24), (0.40, 0.50), (0.06, 0.76)])?;
                pen.through(&[(0.50, 0.78), (0.94, 0.78)])
            }
            Sign::Clock => {
                pen.circle(0.5, 0.5, 0.46)?;
                pen.through(&[(0.5, 0.22), (0.5, 0.5), (0.70, 0.5)])
            }
            Sign::Gear => {
                let on = |radius: f32, deg: f32| (0.5 + radius * deg.to_radians().cos(), 0.5 + radius * deg.to_radians().sin());
                let mut path = Path::from(on(0.35, -15.0).0, on(0.35, -15.0).1);
                for tooth in 0..8 {
                    let middle = tooth as f32 * 45.0;
                    for (radius, beside) in [(0.35, -13.5), (0.455, -9.0), (0.455, 9.0), (0.35, 13.5)] {
                        let (x, y) = on(radius, middle + beside);
                        path = path.to(x, y);
                    }
                }
                pen.line(path.close())?;
                pen.circle(0.5, 0.5, 0.155)
            }
            Sign::Screens => {
                let back = Path::from(0.24, 0.64)
                    .arc(point(0.13, 0.53), 0.11, 90.0, 180.0)
                    .arc(point(0.13, 0.22), 0.11, 180.0, 270.0)
                    .arc(point(0.55, 0.22), 0.11, 270.0, 360.0)
                    .to(0.66, 0.28);
                pen.line(back)?;
                pen.frame(0.34, 0.38, 0.64, 0.50, 0.11)
            }
            Sign::Mouse => {
                pen.frame(0.19, 0.03, 0.62, 0.94, 0.31)?;
                pen.through(&[(0.5, 0.20), (0.5, 0.34)])
            }
            Sign::Terminal => {
                pen.frame(-0.03, 0.09, 1.06, 0.82, 0.13)?;
                pen.through(&[(0.20, 0.34), (0.38, 0.50), (0.20, 0.66)])?;
                pen.through(&[(0.47, 0.67), (0.68, 0.67)])
            }
            Sign::Share => {
                let tray = Path::from(0.30, 0.36)
                    .arc(point(0.22, 0.44), 0.08, 270.0, 180.0)
                    .arc(point(0.22, 0.88), 0.08, 180.0, 90.0)
                    .arc(point(0.78, 0.88), 0.08, 90.0, 0.0)
                    .arc(point(0.78, 0.44), 0.08, 0.0, -90.0)
                    .to(0.70, 0.36);
                pen.line(tray)?;
                pen.through(&[(0.5, 0.64), (0.5, 0.04)])?;
                pen.through(&[(0.31, 0.22), (0.5, 0.03), (0.69, 0.22)])
            }
            Sign::Play => pen.line(Path::from(0.18, 0.08).to(0.90, 0.5).to(0.18, 0.92).close()),
            Sign::Stop => pen.frame(0.16, 0.16, 0.68, 0.68, 0.12),
            Sign::Bubble => {
                let bubble = Path::from(0.24, 0.93)
                    .curve(point(0.29, 0.86), point(0.30, 0.83), point(0.30, 0.78))
                    .curve(point(0.12, 0.72), point(0.03, 0.59), point(0.03, 0.45))
                    .curve(point(0.03, 0.22), point(0.24, 0.07), point(0.5, 0.07))
                    .curve(point(0.76, 0.07), point(0.97, 0.22), point(0.97, 0.45))
                    .curve(point(0.97, 0.68), point(0.76, 0.83), point(0.52, 0.83))
                    .curve(point(0.44, 0.89), point(0.35, 0.93), point(0.24, 0.93))
                    .close();
                pen.line(bubble)
            }
            Sign::Pencil => {
                let body = Path::from(0.09, 0.91).to(0.15, 0.68).to(0.70, 0.13).arc(point(0.785, 0.215), 0.12, -135.0, 45.0).to(0.32, 0.85).close();
                pen.line(body)?;
                pen.through(&[(0.60, 0.23), (0.77, 0.40)])
            }
            Sign::Scan => {
                for (x, y, from) in [(0.17, 0.17, 180.0), (0.83, 0.17, 270.0), (0.83, 0.83, 0.0), (0.17, 0.83, 90.0)] {
                    // Each corner once, turned around the middle.
                    let ends = |deg: f32| point(deg.to_radians().cos(), deg.to_radians().sin());
                    let (a, b) = (point(x, y) + ends(from) * 0.14 + ends(from - 90.0) * -0.13, point(x, y) + ends(from + 90.0) * 0.14 + ends(from) * -0.13);
                    pen.line(Path::from(a.x, a.y).arc(point(x, y), 0.14, from, from + 90.0).to(b.x, b.y))?;
                }
                pen.through(&[(0.34, 0.36), (0.34, 0.31), (0.66, 0.31), (0.66, 0.36)])?;
                pen.through(&[(0.5, 0.31), (0.5, 0.70)])?;
                pen.through(&[(0.43, 0.70), (0.57, 0.70)])
            }
            Sign::Hand => {
                // Four fingers, the lines between them shared, then the palm with the thumb.
                for (x, top, foot) in [(0.27, 0.22, 0.56), (0.41, 0.12, 0.47), (0.55, 0.13, 0.47), (0.69, 0.23, 0.48)] {
                    let tip = Path::from(x, foot).to(x, top).arc(point(x + 0.07, top), 0.07, 180.0, 360.0);
                    pen.line(tip.to(x + 0.14, if x > 0.6 { 0.62 } else { 0.47 }))?;
                }
                let palm = Path::from(0.27, 0.66)
                    .to(0.27, 0.56)
                    .to(0.19, 0.51)
                    .curve(point(0.13, 0.48), point(0.06, 0.54), point(0.10, 0.60))
                    .to(0.24, 0.84)
                    .curve(point(0.30, 0.94), point(0.40, 0.98), point(0.52, 0.98))
                    .curve(point(0.72, 0.98), point(0.83, 0.86), point(0.83, 0.62));
                pen.line(palm)
            }
            Sign::Lock => {
                pen.frame(0.17, 0.42, 0.66, 0.50, 0.10)?;
                pen.line(Path::from(0.31, 0.42).to(0.31, 0.27).arc(point(0.5, 0.27), 0.19, 180.0, 360.0).to(0.69, 0.42))
            }
            Sign::Tap => {
                pen.circle(0.5, 0.5, 0.40)?;
                pen.dot(0.5, 0.5, 0.17)
            }
            Sign::Key => {
                pen.frame(0.06, 0.10, 0.88, 0.80, 0.16)?;
                pen.through(&[(0.68, 0.36), (0.68, 0.58), (0.32, 0.58)])?;
                pen.through(&[(0.42, 0.47), (0.31, 0.58), (0.42, 0.69)])
            }
            Sign::App => {
                pen.frame(0.08, 0.08, 0.84, 0.84, 0.22)?;
                pen.through(&[(0.36, 0.64), (0.64, 0.36)])?;
                pen.through(&[(0.42, 0.36), (0.64, 0.36), (0.64, 0.58)])
            }
            Sign::Scroll => {
                pen.through(&[(0.5, 0.05), (0.5, 0.95)])?;
                pen.through(&[(0.31, 0.24), (0.5, 0.05), (0.69, 0.24)])?;
                pen.through(&[(0.31, 0.76), (0.5, 0.95), (0.69, 0.76)])
            }
            Sign::Switch => {
                pen.frame(0.0, 0.22, 1.0, 0.56, 0.28)?;
                pen.dot(0.72, 0.5, 0.15)
            }
            Sign::Search => {
                pen.circle(0.42, 0.42, 0.33)?;
                pen.through(&[(0.67, 0.67), (0.94, 0.94)])
            }
            Sign::Waves => {
                pen.dot(0.5, 0.80, 0.09)?;
                for radius in [0.30, 0.55] {
                    pen.line(arc(0.5, 0.80, radius, -135.0, -45.0))?;
                }
                Ok(())
            }
            Sign::Bell => {
                let bell = Path::from(0.10, 0.74)
                    .curve(point(0.22, 0.62), point(0.20, 0.52), point(0.21, 0.40))
                    .curve(point(0.23, 0.18), point(0.35, 0.07), point(0.5, 0.07))
                    .curve(point(0.65, 0.07), point(0.77, 0.18), point(0.79, 0.40))
                    .curve(point(0.80, 0.52), point(0.78, 0.62), point(0.90, 0.74))
                    .close();
                pen.line(bell)?;
                pen.line(arc(0.5, 0.78, 0.13, 20.0, 160.0))
            }
            Sign::Sound => {
                pen.line(Path::from(0.06, 0.36).to(0.24, 0.36).to(0.48, 0.14).to(0.48, 0.86).to(0.24, 0.64).to(0.06, 0.64).close())?;
                for radius in [0.18, 0.38] {
                    pen.line(arc(0.55, 0.5, radius, -42.0, 42.0))?;
                }
                Ok(())
            }
            Sign::Power => {
                pen.line(arc(0.5, 0.54, 0.40, -58.0, 238.0))?;
                pen.through(&[(0.5, 0.06), (0.5, 0.46)])
            }
            Sign::Link => {
                pen.line(arc(0.5, 0.5, 0.40, -150.0, -10.0))?;
                pen.line(arc(0.5, 0.5, 0.40, 30.0, 170.0))?;
                pen.through(&[(0.97, 0.22), (0.89, 0.44), (0.68, 0.36)])?;
                pen.through(&[(0.03, 0.78), (0.11, 0.56), (0.32, 0.64)])
            }
            Sign::Out => icons::arrow_out(canvas, center, size, color),
            Sign::Up => icons::arrow_up(canvas, center, size, color),
        }
    }
}

/// Part of a circle that begins where it begins, without a line to there.
fn arc(x: f32, y: f32, radius: f32, from: f32, to: f32) -> Path {
    let start = from.to_radians();
    Path::from(x + radius * start.cos(), y + radius * start.sin()).arc(point(x, y), radius, from, to)
}
