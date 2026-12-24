// SPDX-License-Identifier: FSL-1.1-MIT
//! What the main window shows, as a plain value, and how it is drawn. It is drawn again only when that value differs.

use windows::core::Result;

use super::Does;
use super::art;
use super::item::{Form, Item, Side};
use super::sign::Sign;
use crate::canvas::{Canvas, Color, Group};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::icons;
use crate::menu::{self, Menu};
use crate::phone::Picture;
use crate::text::{Font, Style};
use crate::theme::home as t;
use crate::theme::home::Colors;
use crate::theme::{BLACK, Surface, WHITE};

#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    /// In pixels.
    pub size: (u32, u32),
    pub scale: f32,
    /// How wide the part at the left is, in units.
    pub side: f32,
    pub colors: Colors,
    pub surface: Surface,
    /// The blurred desktop shines through the part at the left.
    pub glass: bool,
    /// What is always there, and what belongs to the page.
    pub frame: Vec<Item>,
    pub page: Vec<Item>,
    /// How much of the page is there, from 0 to 1.
    pub turned: f32,
    /// The thing with the keyboard, if that is to be seen.
    pub focus: Option<Rect>,
    pub menu: Option<Menu<Does>>,
    /// The number of the live picture on this page.
    pub picture: Option<u64>,
}

impl Look {
    /// The part at the left, in pixels.
    pub fn glass(&self) -> Option<Rect> {
        self.glass.then(|| rect(0.0, 0.0, (self.side * self.scale).round(), self.size.1 as f32))
    }

    pub fn draw(&self, c: &Canvas, picture: &Picture) -> Result<()> {
        let (s, colors) = (self.scale, &self.colors);
        let (w, h) = (self.size.0 as f32, self.size.1 as f32);
        let side = (self.side * s).round();
        let left = rounded(rect(0.0, 0.0, side, h), 0.0);
        if self.glass {
            c.gradient(&left, (point(0.0, 0.0), colors.side[0]), (point(side, h), colors.side[1]))?;
        } else {
            c.fill(&left, colors.side_solid)?;
        }
        c.fill(&rounded(rect(side, 0.0, w - side, h), 0.0), colors.ground)?;
        let pen = Pen { c, s, colors, surface: &self.surface, picture };
        pen.all(&self.frame)?;
        let rises = point(0.0, (1.0 - self.turned) * t::TURNS_RISES * s);
        let beside = rounded(rect(side, 0.0, w - side, h), 0.0);
        let page = |c: &Canvas| {
            let pen = Pen { c, s, colors, surface: &self.surface, picture };
            if self.turned < 1.0 { c.moved(rises, |_| pen.all(&self.page)) } else { pen.all(&self.page) }
        };
        if self.turned < 1.0 {
            c.group(Group { opacity: self.turned, clip: Some(&beside), ..Default::default() }, page)?
        } else {
            page(c)?
        };
        if let Some(focus) = self.focus {
            let around = focus.times(s).inset(-t::FOCUS_GAP * s);
            c.stroke(&rounded(around, t::MAIN_CORNER * s), t::FOCUS_LINE * s, colors.ink)?;
        }
        match &self.menu {
            Some(menu) => menu::draw(c, menu, Point::default(), &self.surface, false),
            None => Ok(()),
        }
    }
}

struct Pen<'a> {
    c: &'a Canvas,
    s: f32,
    colors: &'a Colors,
    surface: &'a Surface,
    picture: &'a Picture,
}

impl Pen<'_> {
    /// What has rolled partly away is cut off, all of the same list at once.
    fn all(&self, items: &[Item]) -> Result<()> {
        for part in items.chunk_by(|a, b| a.within == b.within) {
            let draw = |_: &Canvas| part.iter().filter(|i| i.seen().is_some()).try_for_each(|i| self.item(i));
            match part[0].within {
                Some(within) => {
                    let cut = rounded(within.times(self.s).rounded(), 0.0);
                    self.c.group(Group { clip: Some(&cut), ..Default::default() }, draw)?;
                }
                None => draw(self.c)?,
            }
        }
        Ok(())
    }

    fn line(&self) -> f32 {
        t::SIGN_LINE * self.s
    }

    fn text(&self, text: &str, font: Font, color: Color, at: Rect) -> Result<()> {
        self.c.text(text, &font.at(self.s, color), at)
    }

    /// Light over a button: a little under the mouse, more while it is pressed.
    fn light(&self, at: Rect, radius: f32, light: f32) -> Result<()> {
        if light <= 0.0 {
            return Ok(());
        }
        let color = if light > 1.0 { self.colors.hover.mix(self.colors.pressed, light - 1.0) } else { self.colors.hover.alpha(light) };
        self.c.fill(&rounded(at, radius), color)
    }

    fn sign(&self, sign: Sign, center: Point, size: f32, color: Color) -> Result<()> {
        sign.draw(self.c, center, size * self.s, self.line(), color)
    }

    /// The text of a button in its middle, with a sign before it.
    fn label(&self, text: &str, sign: Option<Sign>, font: Font, color: Color, at: Rect) -> Result<()> {
        let s = self.s;
        // An arrow that leads outside stands behind the text, everything else before it.
        let behind = sign == Some(Sign::Out);
        let (size, gap) = match sign {
            None => (0.0, 0.0),
            Some(Sign::Out) => (10.5 * s, 6.0 * s),
            Some(_) => (t::PILL_SIGN * s, t::PILL_SIGN_GAP * s),
        };
        let style = font.at(s, color);
        let wide = self.c.letters.measure(text, &style, at.w)?.x.min(at.w - size - gap);
        let from = at.center().x - (wide + size + gap) / 2.0;
        let (text_at, sign_at) = if behind { (from, from + wide + gap) } else { (from + size + gap, from) };
        self.c.text(text, &style, rect(text_at, at.y, wide + s, at.h))?;
        let middle = point(sign_at + size / 2.0, at.center().y);
        match sign {
            Some(sign) => sign.draw(self.c, middle, size, self.line(), color),
            None => Ok(()),
        }
    }

    fn item(&self, item: &Item) -> Result<()> {
        let (c, s, colors) = (self.c, self.s, self.colors);
        let at = item.place.times(s);
        let faded = |color: Color| if item.dead { color.alpha(0.42) } else { color };
        match &item.form {
            Form::Row => self.light(at.inset(s), t::ROW_CORNER * s, item.light),
            Form::Words { font, tone, side, lines } => {
                let color = faded(tone.of(colors));
                let style: Style = font.at(s, color);
                let style = if *lines { style.wrapped() } else { style };
                let place = match side {
                    // Measured without the space that would centre it wrongly.
                    Side::Right => {
                        let wide = c.letters.measure(&item.text, &style, at.w)?.x + s;
                        rect(at.right() - wide, at.y, wide, at.h)
                    }
                    _ => at,
                };
                c.text(&item.text, &if *side == Side::Middle { style.centered() } else { style }, place)
            }
            Form::Sign { sign, size, tone } => self.sign(*sign, at.center(), *size, faded(tone.of(colors))),
            Form::Line => c.fill(&rounded(rect(at.x, at.y.round(), at.w, s.round().max(1.0)), 0.0), colors.line),
            Form::Dot(tone) => c.dot(at.center(), at.w / 2.0, tone.of(colors)),
            Form::Chevron => icons::chevron(c, at.center(), t::CHEVRON * s, 0.0, colors.ink),
            Form::Page(sign, here) => {
                let ink = if *here { colors.on_main } else { colors.ink };
                if *here {
                    c.fill(&rounded(at, t::PAGE_CORNER * s), colors.main)?;
                }
                self.light(at, t::PAGE_CORNER * s, item.light)?;
                self.sign(*sign, point((t::PAGE_SIGN_AT) * s, at.center().y), t::PAGE_SIGN, ink)?;
                let x = t::PAGE_TEXT * s;
                self.text(&item.text, t::PAGE, ink, rect(x, at.y, at.right() - x, at.h))
            }
            Form::Back => {
                self.light(at, t::ROW_CORNER * s, item.light)?;
                let half = t::CRUMB_CHEVRON * s * 0.5;
                let x = at.x + 11.0 * s;
                let chevron = crate::geometry::Path::from(x + half * 0.45, at.center().y - half * 0.85).to(x - half * 0.45, at.center().y);
                c.stroke(&chevron.to(x + half * 0.45, at.center().y + half * 0.85), self.line() * 1.2, colors.ink)?;
                let text = rect(at.x + 31.0 * s, at.y, at.w - 31.0 * s, at.h);
                self.text(&item.text, t::CRUMB, colors.soft, text)
            }
            Form::Main(sign) => {
                let high = at.h > t::PILL_HIGH * s * 1.05;
                let (font, corner) = if high { (t::MAIN, t::MAIN_CORNER) } else { (t::PILL, t::PILL_CORNER) };
                c.fill(&rounded(at, corner * s), faded(colors.main))?;
                self.light(at, corner * s, item.light * 1.4)?;
                self.label(&item.text, *sign, font, faded(colors.on_main), at)
            }
            Form::Pill(sign) => {
                c.fill(&rounded(at, t::PILL_CORNER * s), faded(colors.quiet))?;
                self.outline(at, t::PILL_CORNER * s)?;
                self.light(at, t::PILL_CORNER * s, item.light)?;
                self.label(&item.text, *sign, t::PILL, faded(colors.ink), at)
            }
            Form::Bare(sign) => {
                self.light(at, t::PILL_CORNER * s, item.light)?;
                self.label(&item.text, *sign, t::PILL, faded(colors.ink), at)
            }
            Form::Link => {
                self.light(at, t::ROW_CORNER * s, item.light)?;
                self.text(&item.text, t::PILL, faded(colors.link), rect(at.x + 6.0 * s, at.y, at.w, at.h))
            }
            Form::More => {
                c.dot(at.center(), at.w / 2.0, colors.quiet)?;
                self.outline(at, at.w / 2.0)?;
                self.light(at, at.w / 2.0, item.light)?;
                icons::dots(c, at.center(), 16.5 * s, colors.ink)
            }
            Form::Switch { .. } => self.switch(item, at),
            Form::Number(n) => {
                c.fill(&rounded(at, t::NUMBER_CORNER * s), colors.main)?;
                c.text(&n.to_string(), &t::NUMBER_FONT.at(s, colors.on_main).centered(), at)
            }
            Form::Waits(turned) => self.waits(at, *turned),
            Form::Live(sign) => self.live(at, *sign),
            Form::Handle => {
                let radius = 6.0 * s;
                let shape = rounded(rect(at.x - radius * 2.0, at.y, at.w + radius * 2.0, at.h), radius);
                let right = rounded(rect(at.x, at.y - 12.0 * s, at.w + 12.0 * s, at.h + 24.0 * s), 0.0);
                c.group(Group { clip: Some(&right), ..Default::default() }, |c| {
                    c.blurred(3.0 * s, |c| c.fill(&shape, BLACK.alpha(0.22 * colors.shadow)))?;
                    c.fill(&shape, colors.quiet.mix(WHITE, if colors.shadow > 1.0 { 0.0 } else { 0.5 }))?;
                    c.stroke(&shape, s.max(1.0), colors.ink.alpha(0.12))
                })?;
                icons::chevron(c, at.center() - point(0.5 * s, 0.0), 10.0 * s, 0.0, colors.ink)
            }
            Form::File { paper, image, chosen } => {
                if *chosen {
                    c.fill(&rounded(at, t::ROW_CORNER * s), colors.main)?;
                }
                self.light(at, t::ROW_CORNER * s, item.light)?;
                let (w, h) = t::FILE_PICTURE;
                let small = Rect::around(point(at.x + 36.8 * s, at.center().y), w * s, h * s);
                match image.as_ref().filter(|i| i.is_whole()) {
                    Some(image) => {
                        art::filled(c, image, small, 2.0 * s)?;
                        c.stroke(&rounded(small, 2.0 * s), s.max(1.0), WHITE.alpha(0.75))
                    }
                    None => paper.draw(c, small, colors, self.line() * 0.8),
                }
            }
            Form::Preview { paper, image } => match image {
                Some(image) => art::framed(c, image, at, if image.is_whole() { t::PREVIEW_CORNER * s } else { 0.0 }).map(|_| ()),
                None => paper.draw(c, Rect::around(at.center(), at.w, at.h.min(128.0 * s)), colors, self.line()),
            },
            Form::Tile(sign, color) => art::tile(c, at, *sign, *color, self.line()),
            Form::Field { hint, calm } => {
                if !calm {
                    c.fill(&rounded(at, t::ROW_CORNER * s), colors.field)?;
                    self.outline(at, t::ROW_CORNER * s)?;
                }
                self.light(at, t::ROW_CORNER * s, item.light)?;
                let (text, color) = if item.text.is_empty() { (hint, colors.soft) } else { (&item.text, colors.ink) };
                self.text(text, t::ROW, color, rect(at.x + t::INPUT_SIDE * s, at.y, at.w - 2.0 * t::INPUT_SIDE * s, at.h))
            }
            Form::Mouse => art::mouse(c, at, colors),
            Form::Pointer => art::pointer(c, at.center(), s),
            Form::Radio => {
                c.dot(at.center(), at.w / 2.0, colors.main)?;
                Sign::Waves.draw(c, at.center() - point(0.0, 0.8 * s), 21.0 * s, 2.0 * s, colors.on_main)
            }
            Form::Devices => art::devices(c, at.center(), at.w, colors),
            Form::Logo => icons::mark(c, at.center(), at.w, self.surface.mark),
            Form::Message => {
                let shape = rounded(at, at.h / 2.0);
                c.blurred(8.0 * s, |c| c.fill(&shape, BLACK.alpha(0.22 * colors.shadow)))?;
                c.fill(&shape, colors.ink.mix(colors.ground, if colors.shadow > 1.0 { 0.12 } else { 0.18 }))?;
                c.text(&item.text, &t::MESSAGE.at(s, colors.ground).centered(), at.inset(4.0 * s))
            }
            Form::Held => {
                c.fill(&rounded(at, t::MAIN_CORNER * s), colors.main.alpha(0.10))?;
                c.stroke(&rounded(at, t::MAIN_CORNER * s), 2.0 * s, colors.main)
            }
            Form::Minimize => self.button(at, item.light, |at, ink| icons::minimize(c, at, t::BUTTON_SIGN * s, ink)),
            Form::Maximize(filled) => {
                let sign = if *filled { icons::restore } else { icons::maximize };
                self.button(at, item.light, |at, ink| sign(c, at, t::BUTTON_SIGN * s, ink))
            }
            Form::Close => {
                let [hover, pressed] = self.surface.close;
                let ground = if item.light > 1.0 { hover.mix(pressed, item.light - 1.0) } else { hover.alpha(item.light) };
                c.fill(&rounded(at, 0.0), ground)?;
                icons::close(c, at.center(), t::BUTTON_SIGN * s, colors.ink.mix(self.surface.on_close, item.light.min(1.0)))
            }
        }
    }

    /// Without colours to tell them apart, buttons need an edge.
    fn outline(&self, at: Rect, radius: f32) -> Result<()> {
        if self.colors.shadow > 0.0 {
            return Ok(());
        }
        self.c.stroke(&rounded(at.inset(self.s / 2.0), radius), self.s, self.colors.ink)
    }

    fn button(&self, at: Rect, light: f32, sign: impl FnOnce(Point, Color) -> Result<()>) -> Result<()> {
        self.light(at, 0.0, light)?;
        sign(at.center(), self.colors.ink)
    }

    fn switch(&self, item: &Item, at: Rect) -> Result<()> {
        let (c, s, colors) = (self.c, self.s, self.colors);
        let on = item.on == Some(true);
        let fade = if item.dead { 0.42 } else { 1.0 };
        let ground = if on { colors.main } else { colors.quiet.mix(colors.ink, 0.10) };
        c.fill(&rounded(at, at.h / 2.0), ground.alpha(fade))?;
        self.outline(at, at.h / 2.0)?;
        self.light(at, at.h / 2.0, item.light)?;
        let radius = at.h / 2.0 - t::SWITCH_KNOB * s;
        let x = if on { at.right() - at.h / 2.0 } else { at.x + at.h / 2.0 };
        let middle = point(x, at.center().y);
        let shadow = t::SWITCH_SHADOW;
        c.blurred(shadow.blur * s, |c| c.dot(middle + point(0.0, shadow.down * s), radius, BLACK.alpha(shadow.dark * colors.shadow.min(1.0))))?;
        c.dot(middle, radius, if colors.shadow > 0.0 { WHITE } else { colors.ink })
    }

    /// Eight marks in a circle; the brightest one goes around.
    fn waits(&self, at: Rect, turned: f32) -> Result<()> {
        const MARKS: usize = 8;
        let radius = at.w / 2.0;
        (0..MARKS).try_for_each(|i| {
            let angle = (i as f32 / MARKS as f32) * std::f32::consts::TAU - std::f32::consts::FRAC_PI_2;
            let way = point(angle.cos(), angle.sin());
            let behind = (turned * MARKS as f32 - i as f32).rem_euclid(MARKS as f32) / MARKS as f32;
            let (a, b) = (at.center() + way * (radius * 0.52), at.center() + way * (radius * 0.95));
            let color = self.colors.soft.alpha(0.18 + 0.72 * (1.0 - behind).powi(2));
            self.c.stroke(&crate::geometry::Path::from(a.x, a.y).to(b.x, b.y), radius * 0.19, color)
        })
    }

    fn live(&self, at: Rect, sign: Option<Sign>) -> Result<()> {
        let (c, s, colors) = (self.c, self.s, self.colors);
        let radius = at.w.min(at.h) * t::LIVE_CORNER;
        let shape = rounded(at, radius);
        for shadow in t::LIVE_SHADOWS {
            c.blurred(shadow.blur * s, |c| c.fill(&rounded(at.moved(point(0.0, shadow.down * s)), radius), BLACK.alpha(shadow.dark * colors.shadow.max(0.3))))?;
        }
        match sign {
            Some(sign) => art::asleep(c, at, radius, sign, self.line())?,
            None => c.group(Group { clip: Some(&shape), ..Default::default() }, |c| {
                self.picture.stretch(c, at);
                Ok(())
            })?,
        }
        // A fine bright edge, and a dark one that keeps it apart from a bright ground.
        c.stroke(&rounded(at.inset(-0.4 * s), radius + 0.4 * s), 0.8 * s, BLACK.alpha(0.35))?;
        c.stroke(&rounded(at.inset(0.7 * s), radius - 0.7 * s), 1.1 * s, WHITE.alpha(0.55))
    }
}
