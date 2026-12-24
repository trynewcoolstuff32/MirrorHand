// SPDX-License-Identifier: FSL-1.1-MIT
//! The small card for what has come from the iPhone, like that of AirDrop: a little picture, the name, where it lies
//! and what to do with it.

use std::fmt;
use std::sync::Arc;

use windows::core::Result;

use crate::canvas::{Canvas, Group};
use crate::card::{self, Pill, Rank, light};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::icons;
use crate::png::Pixels;
use crate::text::{Lettering, Style};
use crate::theme::{self, BLACK, Surface, arrival as t};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    Open,
    /// Shows it in its folder.
    Reveal,
    Close,
}

/// A small picture of a file. Two are equal if they are the same one: nobody compares their pixels.
#[derive(Clone)]
pub struct Image {
    pixels: Arc<Pixels>,
    /// A photo and not a symbol with empty corners.
    whole: bool,
}

impl Image {
    pub fn new(pixels: Pixels) -> Image {
        let whole = pixels.data.as_chunks::<4>().0.iter().all(|p| p[3] == 255);
        Image { pixels: Arc::new(pixels), whole }
    }

    pub fn pixels(&self) -> &Pixels {
        &self.pixels
    }

    /// Width and height.
    pub fn size(&self) -> (f32, f32) {
        (self.pixels.width.max(1) as f32, self.pixels.height.max(1) as f32)
    }

    /// A photo, and no symbol with empty corners.
    pub fn is_whole(&self) -> bool {
        self.whole
    }
}

impl PartialEq for Image {
    fn eq(&self, other: &Image) -> bool {
        Arc::ptr_eq(&self.pixels, &other.pixels)
    }
}

impl fmt::Debug for Image {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{} x {}", self.pixels.width, self.pixels.height)
    }
}

/// What the card says, in words that are ready to be read.
#[derive(Clone, Debug, PartialEq)]
pub struct Content {
    pub name: String,
    pub place: String,
    /// For how many files it stands.
    pub count: usize,
    pub open: &'static str,
    pub reveal: &'static str,
    pub close: &'static str,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Layout {
    lines: [(String, Style, Rect); 2],
    buttons: Vec<(Press, &'static str, Rect)>,
    count: usize,
    scale: f32,
}

impl Layout {
    pub fn new(content: &Content, surface: &Surface, s: f32, letters: &Lettering) -> Result<Layout> {
        let left = t::SIDE + t::PICTURE + t::TEXT_AFTER;
        let line = |[y, h]: [f32; 2]| rect(left * s, y * s, (theme::card::WIDTH - left - t::TEXT_RIGHT) * s, h * s);
        let (first, second) = (line(t::NAME_AT), line(t::PLACE_AT));
        let name = t::NAME.at(s, surface.ink);
        let place = t::PLACE.at(s, surface.ink.alpha(t::PLACE_INK));
        // Several files are not opened all at once.
        let choices = [(Press::Open, content.open), (Press::Reveal, content.reveal)];
        let choices = &choices[usize::from(content.count > 1)..];
        let wide = (theme::card::WIDTH - 2.0 * t::SIDE - t::BUTTON_GAP * (choices.len() - 1) as f32) / choices.len() as f32;
        let button = |(i, (press, text)): (usize, &(Press, &'static str))| {
            (*press, *text, rect((t::SIDE + i as f32 * (wide + t::BUTTON_GAP)) * s, (t::HEIGHT - t::BUTTON_BELOW - t::BUTTON) * s, wide * s, t::BUTTON * s))
        };
        let cross = t::CLOSE_AT;
        let close = (Press::Close, content.close, rect(theme::card::WIDTH - cross.x, cross.y, cross.w, cross.h).times(s));
        Ok(Layout {
            lines: [(middle(&content.name, &name, first.w, letters)?, name, first), (content.place.clone(), place, second)],
            buttons: choices.iter().enumerate().map(button).chain([close]).collect(),
            count: content.count,
            scale: s,
        })
    }

    /// Everything that can be pressed on a card that lies at `body`, with its name.
    pub fn controls(&self, body: Rect) -> impl Iterator<Item = (Press, &'static str, Rect)> {
        self.buttons.iter().map(move |(press, name, at)| (*press, *name, at.moved(point(body.x, body.y))))
    }

    /// Everything that is to be read on it, for screen readers.
    pub fn texts(&self, body: Rect) -> impl Iterator<Item = (&str, Rect)> {
        self.lines.iter().map(move |(text, _, at)| (text.as_str(), at.moved(point(body.x, body.y))))
    }
}

/// Leaves out the middle of a name that is too long. Its end says what kind of file it is.
fn middle(name: &str, style: &Style, room: f32, letters: &Lettering) -> Result<String> {
    let fits = |text: &str| Ok::<_, windows::core::Error>(letters.measure(text, style, f32::MAX)?.x <= room);
    if fits(name)? {
        return Ok(name.to_owned());
    }
    let all: Vec<char> = name.chars().collect();
    let cut = |keep: usize| {
        let end = keep / 2;
        let (start, end): (String, String) = (all[..keep - end].iter().collect(), all[all.len() - end..].iter().collect());
        format!("{}…{}", start.trim_end(), end.trim_start())
    };
    let (mut least, mut most) = (0, all.len());
    while least < most {
        let half = (least + most).div_ceil(2);
        if fits(&cut(half))? { least = half } else { most = half - 1 }
    }
    Ok(cut(least))
}

/// Everything that is needed to draw it. Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub layout: Layout,
    /// Comes a moment later than the card.
    pub picture: Option<Image>,
    /// In the window.
    pub body: Rect,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    pub surface: Surface,
    pub glass: bool,
}

impl Look {
    pub fn scale(&self) -> f32 {
        self.layout.scale
    }
}

pub fn draw(c: &Canvas, look: &Look) -> Result<()> {
    let (s, body, ink) = (look.layout.scale, look.body, look.surface.ink);
    let corner = point(body.x, body.y);
    card::ground(c, body, s, &look.surface, look.glass)?;
    picture(c, look, corner + point(t::SIDE + t::PICTURE / 2.0, t::SIDE + t::PICTURE / 2.0) * s)?;
    for (text, style, at) in &look.layout.lines {
        c.text(text, style, at.moved(corner))?;
    }
    for (press, text, at) in look.layout.controls(body) {
        let (pressed, hover) = (look.pressed == Some(press), look.hover == Some(press));
        if press == Press::Close {
            c.dot(at.center(), t::CLOSE_LIGHT * s, ink.alpha(light(pressed, hover)))?;
            icons::cross(c, at.center(), t::CLOSE * s, ink.alpha(if hover { t::CLOSE_INK_LIT } else { t::CLOSE_INK }))?;
        } else {
            Pill { text, icon: None, rank: Rank::Second, size: t::BUTTON_TEXT }.draw(c, at, s, (pressed, hover), &look.surface)?;
        }
    }
    Ok(())
}

/// The file as Explorer shows it. More of them lie below, like prints on a table.
fn picture(c: &Canvas, look: &Look, center: Point) -> Result<()> {
    let s = look.layout.scale;
    let Some(image) = &look.picture else {
        let place = Rect::around(center, t::PICTURE * s * t::EMPTY_WIDE, t::PICTURE * s);
        return c.fill(&rounded(place, t::PICTURE_CORNER * s), look.surface.ink.alpha(t::EMPTY_INK));
    };
    let (w, h) = (image.pixels.width.max(1) as f32, image.pixels.height.max(1) as f32);
    let below = look.layout.count.clamp(1, t::MOST) - 1;
    let size = (t::PICTURE - t::BELOW_SMALLER * below as f32) * s / w.max(h);
    let place = Rect::around(center + t::BELOW_MIDDLE * (below as f32 * s), w * size, h * size);
    for i in (1..=below).rev() {
        let sheet = rounded(place.moved(t::BELOW * (i as f32 * s)), t::PICTURE_CORNER * s);
        c.fill(&sheet, look.surface.solid.mix(look.surface.ink, t::BELOW_INK + t::BELOW_INK_MORE * i as f32))?;
        c.stroke(&sheet, s.max(1.0), t::BELOW_LINE)?;
    }
    if !image.whole {
        return c.picture(&image.pixels, place);
    }
    let (shape, shadow) = (rounded(place, t::PICTURE_CORNER * s), t::PICTURE_SHADOW);
    c.blurred(shadow.blur * s, |c| c.fill(&rounded(place.moved(point(0.0, shadow.down * s)), t::PICTURE_CORNER * s), BLACK.alpha(shadow.dark)))?;
    c.group(Group { clip: Some(&shape), ..Default::default() }, |c| c.picture(&image.pixels, place))?;
    c.stroke(&rounded(place.inset(0.5), t::PICTURE_CORNER * s - 0.5), 1.0, t::PICTURE_LINE)
}
