// SPDX-License-Identifier: FSL-1.1-MIT
//! Larger drawings of the main window: a mouse, a PC with a phone, sheets for files, and tiles for skills.

use windows::core::Result;

use super::sign::Sign;
use crate::arrival::Image;
use crate::canvas::{Canvas, Color, Group, rgb};
use crate::geometry::{Path, Point, Rect, point, rect, rounded};
use crate::text::{Font, Weight};
use crate::theme::home as t;
use crate::theme::home::Colors;
use crate::theme::{BLACK, WHITE};

/// The mouse was drawn in these units.
const MOUSE: (f32, f32) = (274.0, 134.0);

/// A plain mouse with two buttons and a wheel, seen from its side. `at` is as wide as it.
pub fn mouse(c: &Canvas, at: Rect, colors: &Colors) -> Result<()> {
    let s = at.w / MOUSE.0;
    let origin = point(at.x, at.y);
    let placed = |path: Path| path.placed(origin, s);
    let oval = |x: f32, y: f32, w: f32, h: f32| placed(rounded(rect(x, y, w, h), h / 2.0));
    c.blurred(9.0 * s, |c| c.fill(&oval(22.0, 104.0, 210.0, 34.0), BLACK.alpha(0.34 * colors.shadow.max(0.4))))?;
    c.blurred(3.0 * s, |c| c.fill(&oval(20.0, 116.0, 120.0, 16.0), BLACK.alpha(0.30)))?;
    let side = Path::from(271.0, 40.0)
        .curve(point(277.0, 56.0), point(262.0, 70.0), point(240.0, 77.0))
        .curve(point(192.0, 93.0), point(152.0, 126.0), point(102.0, 130.0))
        .curve(point(60.0, 133.0), point(28.0, 128.0), point(12.0, 114.0))
        .to(140.0, 60.0)
        .close();
    c.gradient(&placed(side), (origin + point(60.0, 130.0) * s, rgb(0x8E8F98)), (origin + point(262.0, 50.0) * s, rgb(0xC9CAD2)))?;
    let edge =
        |path: Path| path.curve(point(205.0, 52.0), point(178.0, 86.0), point(138.0, 109.0)).curve(point(104.0, 127.0), point(52.0, 131.0), point(20.0, 118.0));
    let shell = edge(
        Path::from(1.0, 92.0)
            .curve(point(6.0, 50.0), point(82.0, 1.0), point(158.0, 0.0))
            .curve(point(222.0, -1.0), point(262.0, 12.0), point(271.0, 36.0))
            .curve(point(274.0, 44.0), point(270.0, 47.0), point(262.0, 48.0)),
    )
    .curve(point(4.0, 111.0), point(0.0, 102.0), point(1.0, 92.0))
    .close();
    let shell = placed(shell);
    c.gradient(&shell, (origin + point(110.0, 0.0) * s, rgb(0xF6F6FA)), (origin + point(150.0, 112.0) * s, rgb(0xD3D4DE)))?;
    c.group(Group { clip: Some(&shell), ..Default::default() }, |c| {
        c.blurred(9.0 * s, |c| {
            c.fill(
                &placed(
                    Path::from(28.0, 74.0)
                        .curve(point(70.0, 24.0), point(150.0, 10.0), point(214.0, 18.0))
                        .curve(point(150.0, 26.0), point(84.0, 50.0), point(28.0, 74.0))
                        .close(),
                ),
                WHITE.alpha(0.95),
            )
        })?;
        // The gap between its two buttons, and the wheel in it.
        let gap = Path::from(4.0, 88.0).curve(point(40.0, 66.0), point(74.0, 48.0), point(122.0, 36.0));
        c.stroke(&placed(gap), 1.3 * s, rgb(0xA9AAB6).alpha(0.9))?;
        let across = Path::from(92.0, 5.0).curve(point(124.0, 28.0), point(150.0, 66.0), point(160.0, 104.0));
        c.stroke(&placed(across), 1.1 * s, rgb(0xB4B5C0).alpha(0.55))
    })?;
    let wheel = Path::from(46.0, 62.0)
        .curve(point(52.0, 55.0), point(68.0, 46.0), point(78.0, 46.0))
        .curve(point(84.0, 48.0), point(80.0, 54.0), point(74.0, 57.0))
        .curve(point(64.0, 63.0), point(54.0, 69.0), point(47.0, 69.0));
    c.gradient(&placed(wheel.close()), (origin + point(60.0, 46.0) * s, rgb(0x5B5D69)), (origin + point(64.0, 70.0) * s, rgb(0x2C2D35)))?;
    c.stroke(&placed(edge(Path::from(262.0, 48.0))), 1.6 * s, rgb(0x24252B))
}

/// The dot that a mouse is on the iPhone.
pub fn pointer(c: &Canvas, center: Point, s: f32) -> Result<()> {
    c.blurred(2.0 * s, |c| c.dot(center + point(0.0, s), 13.5 * s, BLACK.alpha(0.22)))?;
    c.dot(center, 14.0 * s, rgb(0xB9B9BD))?;
    c.dot(center, 13.0 * s, rgb(0xE9E9EB))?;
    c.dot(center, 10.4 * s, rgb(0x59595C))
}

/// A PC and a phone that belong together. `size` is its width.
pub fn devices(c: &Canvas, center: Point, size: f32, colors: &Colors) -> Result<()> {
    let origin = center - point(0.5, 0.41) * size;
    let placed = |path: Path| path.placed(origin, size);
    let (top, low) = if colors.shadow > 0.0 { (rgb(0x2FC0FF), rgb(0x0A78F5)) } else { (colors.ink, colors.ink) };
    c.gradient(&placed(rounded(rect(0.0, 0.0, 0.78, 0.60), 0.08)), (origin, top), (origin + point(0.6, 0.62) * size, low))?;
    c.fill(&placed(rounded(rect(0.30, 0.58, 0.18, 0.13), 0.02)), low)?;
    c.fill(&placed(rounded(rect(0.13, 0.69, 0.48, 0.075), 0.037)), low)?;
    let phone = placed(rounded(rect(0.565, 0.235, 0.395, 0.555), 0.095));
    c.stroke(&phone, size * 0.10, colors.ground)?;
    c.fill(&phone, colors.ground)?;
    c.stroke(&placed(rounded(rect(0.595, 0.265, 0.335, 0.495), 0.075)), size * 0.052, low)?;
    c.fill(&placed(rounded(rect(0.715, 0.665, 0.10, 0.032), 0.016)), low)
}

/// What kind of file it is, as its sheet of paper says it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Paper {
    /// Lines of text.
    Text,
    Folder,
    /// Letters on a colour, for example `PDF`.
    Label([u8; 4], u32),
}

impl Paper {
    pub fn of(extension: &str, folder: bool) -> Paper {
        if folder {
            return Paper::Folder;
        }
        let extension = extension.to_ascii_lowercase();
        let color = match extension.as_str() {
            "" | "txt" | "md" | "rtf" | "log" => return Paper::Text,
            "pdf" => 0xD2202A,
            "doc" | "docx" | "odt" | "pages" => 0x2D6BD8,
            "xls" | "xlsx" | "csv" | "ods" | "numbers" => 0x1E8E4E,
            "ppt" | "pptx" | "odp" | "key" => 0xD9622B,
            "mp3" | "wav" | "m4a" | "flac" | "mov" | "mp4" | "mkv" | "avi" => 0x8A4BD0,
            _ => 0x6E7480,
        };
        let mut letters = [0; 4];
        for (to, from) in letters.iter_mut().zip(extension.to_ascii_uppercase().bytes().filter(u8::is_ascii_alphanumeric)) {
            *to = from;
        }
        Paper::Label(letters, color)
    }

    /// A sheet with a folded corner, as high as `at`.
    pub fn draw(self, c: &Canvas, at: Rect, colors: &Colors, line: f32) -> Result<()> {
        if self == Paper::Folder {
            return Sign::Folder.draw(c, at.center(), at.h, line, colors.soft);
        }
        let h = at.h;
        let origin = at.center() - point(0.40, 0.5) * h;
        let placed = |path: Path| path.placed(origin, h);
        let sheet = Path::from(0.08, 0.02).to(0.53, 0.02).to(0.78, 0.27).to(0.78, 0.91).arc(point(0.71, 0.91), 0.07, 0.0, 90.0).to(0.09, 0.98);
        let sheet = placed(sheet.arc(point(0.09, 0.91), 0.07, 90.0, 180.0).arc(point(0.09, 0.09), 0.07, 180.0, 270.0).close());
        c.fill(&sheet, colors.paper)?;
        c.stroke(&sheet, line, colors.soft.alpha(0.9))?;
        c.stroke(&placed(Path::from(0.53, 0.02).to(0.53, 0.20).arc(point(0.60, 0.20), 0.07, 180.0, 90.0).to(0.78, 0.27)), line, colors.soft.alpha(0.9))?;
        match self {
            Paper::Label(letters, color) => {
                let band = rect(origin.x - 0.04 * h, origin.y + 0.47 * h, 0.90 * h, 0.38 * h);
                c.fill(&rounded(band, 0.05 * h), rgb(color))?;
                let text: String = letters.iter().take_while(|b| **b != 0).map(|b| char::from(*b)).collect();
                let size = h * if text.len() > 3 { 0.27 } else { 0.33 };
                c.text(&text, &Font(size, Weight::Semibold).at(1.0, WHITE).centered(), band)
            }
            _ => [0.42, 0.56, 0.70].into_iter().enumerate().try_for_each(|(i, y)| {
                let to = if i == 2 { 0.44 } else { 0.62 };
                c.stroke(&placed(Path::from(0.18, y).to(to, y)), line * 0.9, colors.soft.alpha(0.8))
            }),
        }
    }
}

/// A coloured tile with the sign of what a skill does.
pub fn tile(c: &Canvas, at: Rect, sign: Sign, color: usize, line: f32) -> Result<()> {
    let [top, low] = t::TILES[color % t::TILES.len()];
    let shape = rounded(at, at.w * t::TILE_CORNER);
    c.blurred(at.w * 0.02, |c| c.fill(&rounded(at.moved(point(0.0, at.w * 0.012)), at.w * t::TILE_CORNER), BLACK.alpha(0.20)))?;
    c.gradient(&shape, (point(0.0, at.y), top), (point(0.0, at.bottom()), low))?;
    sign.draw(c, at.center(), at.w * 0.54, (at.w * 0.045).max(line), WHITE)
}

/// A picture in a frame with round corners. All of it is seen, in the middle.
pub fn framed(c: &Canvas, image: &Image, at: Rect, radius: f32) -> Result<Rect> {
    let (w, h) = image.size();
    let scale = (at.w / w).min(at.h / h);
    let place = Rect::around(at.center(), w * scale, h * scale).rounded();
    c.group(Group { clip: Some(&rounded(place, radius)), ..Default::default() }, |c| c.picture(image.pixels(), place))?;
    Ok(place)
}

/// The same so that it fills all of `at`.
pub fn filled(c: &Canvas, image: &Image, at: Rect, radius: f32) -> Result<()> {
    let (w, h) = image.size();
    let scale = (at.w / w).max(at.h / h);
    c.group(Group { clip: Some(&rounded(at, radius)), ..Default::default() }, |c| c.picture(image.pixels(), Rect::around(at.center(), w * scale, h * scale)))
}

/// Nothing of the iPhone is to be seen: its screen, dark, with a sign.
pub fn asleep(c: &Canvas, at: Rect, radius: f32, sign: Sign, line: f32) -> Result<()> {
    let top: Color = rgb(0x3A3D47);
    c.gradient(&rounded(at, radius), (point(0.0, at.y), top), (point(0.0, at.bottom()), rgb(0x15161B)))?;
    sign.draw(c, at.center(), at.w * 0.26, line * 1.2, WHITE.alpha(0.72))
}
