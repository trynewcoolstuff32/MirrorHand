// SPDX-License-Identifier: FSL-1.1-MIT
//! What stands on the window, as one list of plain values. Drawing, the mouse, the keyboard and programs that read the
//! screen aloud all go by this list, so none of them can know something that the others do not.
//!
//! Places are in units: pixels at a scaling of 100 %, from the top left corner of the window.

use super::Does;
use super::art::Paper;
use super::sign::Sign;
use crate::arrival::Image;
use crate::canvas::Color;
use crate::geometry::{Point, Rect, rect};
use crate::text::{Font, Lettering};
use crate::theme::home as t;
use crate::theme::home::Colors;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Tone {
    #[default]
    Ink,
    Soft,
    Main,
    OnMain,
    Link,
    There,
    Missing,
}

impl Tone {
    pub fn of(self, colors: &Colors) -> Color {
        match self {
            Tone::Ink => colors.ink,
            Tone::Soft => colors.soft,
            Tone::Main => colors.main,
            Tone::OnMain => colors.on_main,
            Tone::Link => colors.link,
            Tone::There => colors.there,
            Tone::Missing => colors.missing,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Left,
    Middle,
    Right,
}

/// How a thing looks.
#[derive(Clone, Debug, PartialEq)]
pub enum Form {
    /// Nothing but a place that can be pressed. It lights up.
    Row,
    /// Text. `lines`: it may take several of them.
    Words {
        font: Font,
        tone: Tone,
        side: Side,
        lines: bool,
    },
    Sign {
        sign: Sign,
        size: f32,
        tone: Tone,
    },
    Line,
    Dot(Tone),
    Chevron,
    /// A page in the list at the left, and whether it is this one.
    Page(Sign, bool),
    /// The way back, with its chevron.
    Back,
    /// The one main button of a page.
    Main(Option<Sign>),
    /// Any other button, grey or without a ground.
    Pill(Option<Sign>),
    Bare(Option<Sign>),
    Link,
    /// Three dots in a circle.
    More,
    Switch {
        large: bool,
    },
    Number(u32),
    /// Something is not there yet. From 0 to 1, how far the marks have turned.
    Waits(f32),
    /// The picture of the iPhone, or a dark screen with a sign.
    Live(Option<Sign>),
    /// The handle at its side.
    Handle,
    File {
        paper: Paper,
        image: Option<Image>,
        chosen: bool,
    },
    Preview {
        paper: Paper,
        image: Option<Image>,
    },
    Tile(Sign, usize),
    /// Where the person writes. `calm`: it looks like a mere text.
    Field {
        hint: String,
        calm: bool,
    },
    Mouse,
    Pointer,
    Radio,
    Devices,
    Logo,
    /// Something was said, at the lower edge.
    Message,
    /// Files are held over this place.
    Held,
    Minimize,
    /// `true`: the window fills the monitor already.
    Maximize(bool),
    Close,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Item {
    pub place: Rect,
    pub form: Form,
    pub text: String,
    /// What it is called, where that is more than its text.
    pub name: String,
    pub does: Option<Does>,
    /// A switch, or whether it is chosen.
    pub on: Option<bool>,
    /// It is there but cannot be pressed now.
    pub dead: bool,
    /// Part of another item that says the same, so nobody has to hear it twice.
    pub mute: bool,
    /// Only what lies in here is to be seen, because the rest has rolled away.
    pub within: Option<Rect>,
    /// How much it is lit: 0 to 1 under the mouse, 2 while it is pressed.
    pub light: f32,
}

impl Item {
    pub fn new(form: Form, place: Rect) -> Item {
        Item { place, form, text: String::new(), name: String::new(), does: None, on: None, dead: false, mute: false, within: None, light: 0.0 }
    }

    pub fn said(self, text: impl Into<String>) -> Item {
        Item { text: text.into(), ..self }
    }

    pub fn named(self, name: impl Into<String>) -> Item {
        Item { name: name.into(), ..self }
    }

    pub fn does(self, does: Does) -> Item {
        Item { does: Some(does), ..self }
    }

    pub fn is(self, on: bool) -> Item {
        Item { on: Some(on), ..self }
    }

    /// Cannot be pressed unless `can`.
    pub fn if_can(self, can: bool) -> Item {
        Item { dead: !can, ..self }
    }

    /// What a program that reads aloud calls it.
    pub fn called(&self) -> &str {
        if self.name.is_empty() { &self.text } else { &self.name }
    }

    /// The part of it that is to be seen, if there is any.
    pub fn seen(&self) -> Option<Rect> {
        let Some(within) = self.within else { return Some(self.place) };
        let (x, y) = (self.place.x.max(within.x), self.place.y.max(within.y));
        let seen = rect(x, y, self.place.right().min(within.right()) - x, self.place.bottom().min(within.bottom()) - y);
        (seen.w > 0.0 && seen.h > 0.0).then_some(seen)
    }

    /// Whether a press at `at` is one on this.
    pub fn takes(&self, at: Point) -> bool {
        self.does.is_some() && self.seen().is_some_and(|r| r.contains(at))
    }
}

/// Puts items on a page, one after the other.
pub struct Sheet<'a> {
    pub items: Vec<Item>,
    letters: &'a Lettering,
    /// Applies to everything that is put on it from now on.
    pub within: Option<Rect>,
    pub mute: bool,
}

impl<'a> Sheet<'a> {
    pub fn new(letters: &'a Lettering) -> Sheet<'a> {
        Sheet { items: Vec::new(), letters, within: None, mute: false }
    }

    pub fn put(&mut self, item: Item) {
        self.items.push(Item { within: item.within.or(self.within), mute: item.mute || self.mute, ..item });
    }

    /// How wide a text is.
    pub fn wide(&self, text: &str, font: Font) -> f32 {
        self.letters.measure(text, &font.at(1.0, Color::default()), f32::MAX).map_or(0.0, |p| p.x.ceil())
    }

    /// How high it is in lines of this width.
    pub fn high(&self, text: &str, font: Font, width: f32) -> f32 {
        self.letters.measure(text, &font.at(1.0, Color::default()).wrapped(), width).map_or(0.0, |p| p.y.ceil())
    }

    /// One line whose capitals stand in the middle of `place`.
    pub fn words(&mut self, text: impl Into<String>, font: Font, tone: Tone, place: Rect) {
        self.put(Item::new(Form::Words { font, tone, side: Side::Left, lines: false }, place).said(text));
    }

    pub fn words_at(&mut self, text: impl Into<String>, font: Font, tone: Tone, side: Side, place: Rect) {
        self.put(Item::new(Form::Words { font, tone, side, lines: false }, place).said(text));
    }

    /// Several lines from the top of `place`. Returns where they end.
    pub fn lines(&mut self, text: &str, font: Font, tone: Tone, side: Side, place: Rect) -> f32 {
        let high = self.high(text, font, place.w).min(place.h);
        self.put(Item::new(Form::Words { font, tone, side, lines: true }, rect(place.x, place.y, place.w, high)).said(text));
        place.y + high
    }

    pub fn line(&mut self, x: f32, right: f32, y: f32) {
        self.put(Item::new(Form::Line, rect(x, y, right - x, 1.0)));
    }

    pub fn sign(&mut self, sign: Sign, size: f32, tone: Tone, middle: Point) {
        self.put(Item::new(Form::Sign { sign, size, tone }, Rect::around(middle, size, size)));
    }

    /// How wide a button with this text gets.
    pub fn pill_wide(&self, text: &str, sign: bool) -> f32 {
        self.wide(text, t::PILL) + 2.0 * t::PILL_SIDE + if sign { t::PILL_SIGN + t::PILL_SIGN_GAP } else { 0.0 }
    }

    /// A lower button that ends at `right`, by its middle. Returns where it begins.
    pub fn pill(&mut self, form: Form, text: &str, does: Does, right: f32, middle: f32) -> f32 {
        let sign = matches!(form, Form::Main(Some(_)) | Form::Pill(Some(_)) | Form::Bare(Some(_)));
        let wide = self.pill_wide(text, sign);
        self.put(Item::new(form, rect(right - wide, middle - t::PILL_HIGH / 2.0, wide, t::PILL_HIGH)).said(text).does(does));
        right - wide
    }
}
