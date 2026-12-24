// SPDX-License-Identifier: FSL-1.1-MIT
//! The blocks that the drawer beside the phone, the pages and the cards are made of: buttons, rows with lines between
//! them, symbols that can be pressed, the wheel that turns while something is waited for, and what is selected.
//!
//! They only draw. Where they are, what is under the mouse and what a click does is known by whoever uses them.

use windows::core::Result;

use crate::anim::Time;
use crate::canvas::{Canvas, Color};
use crate::geometry::{Path, Point, Rect, corners, point, rect, rounded};
use crate::icons::Icon;
use crate::text::{Font, Lettering, Style};
use crate::theme::{BLACK, Surface, WHITE, ui as t};

/// What the person does with a thing just now.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct State {
    /// The mouse is over it. From 0 to 1, so that the light can fade.
    pub hover: f32,
    pub pressed: bool,
    /// The keyboard would press it.
    pub focus: bool,
    /// Cannot be used now.
    pub off: bool,
}

impl State {
    pub fn new(hover: bool, pressed: bool) -> State {
        State { hover: f32::from(u8::from(hover)), pressed, ..Default::default() }
    }
}

/// How much a button matters. A page has one that is `Main`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rank {
    Main,
    Quiet,
    /// Only its text.
    Plain,
    /// Only its text, in blue: leads somewhere else.
    Link,
}

/// One entry of a list: a symbol and a text. What stands at its end is drawn by whoever has the list.
#[derive(Clone, Copy)]
pub struct Row<'a> {
    pub icon: Option<Icon>,
    pub text: &'a str,
    pub selected: bool,
}

/// What everything on one surface has in common. `k`: how large one unit is, in pixels.
#[derive(Clone, Copy)]
pub struct Ui<'a> {
    pub canvas: &'a Canvas,
    pub colors: &'a Surface,
    pub k: f32,
}

/// How wide a button is with this text.
pub fn button_wide(letters: &Lettering, text: &str, icon: bool, k: f32) -> Result<f32> {
    let wide = letters.measure(text, &t::BUTTON_TEXT.at(k, BLACK), f32::MAX)?.x;
    let icon = if icon { t::BUTTON_ICON + t::BUTTON_ICON_AFTER } else { 0.0 };
    Ok((wide + (icon + 2.0 * t::BUTTON_AROUND) * k).ceil())
}

/// How far the wheel has turned, from 0 to 1. It goes from spoke to spoke: nothing has to be drawn in between.
pub fn turn(now: Time) -> f32 {
    let spokes = t::SPOKES as f64;
    ((now / t::TURN * spokes).floor().rem_euclid(spokes) / spokes) as f32
}

/// When it goes on.
pub fn next_turn(now: Time) -> Time {
    let step = t::TURN / t::SPOKES as f64;
    ((now / step).floor() + 1.0) * step
}

impl Ui<'_> {
    /// The ground of a thing that lies beside the phone, with the bright line where light catches its edge. `round`: its
    /// corners, as `corners` takes them.
    pub fn pane(&self, at: Rect, round: [f32; 4], glass: bool) -> Result<()> {
        let (c, colors) = (self.canvas, self.colors);
        let shape = corners(at, round);
        let (top, bottom) = (point(0.0, at.y), point(0.0, at.bottom()));
        if glass {
            c.gradient(&shape, (top, colors.glass[0]), (bottom, colors.glass[1]))?;
        } else {
            c.fill(&shape, colors.solid)?;
        }
        let line = self.k.max(1.0);
        let rim = corners(at.inset(line / 2.0), round.map(|r| (r - line / 2.0).max(0.0)));
        c.stroke_gradient(&rim, line, (top, colors.rim[0]), (bottom, colors.rim[1]))
    }

    pub fn style(&self, font: Font) -> Style {
        font.at(self.k, self.colors.ink)
    }

    pub fn faint(&self, font: Font) -> Style {
        font.at(self.k, self.colors.faint)
    }

    /// The blue behind what is selected.
    pub fn selection(&self, at: Rect, state: State) -> Result<()> {
        self.canvas.fill(&rounded(at, t::LIT_CORNER * self.k), self.blue(state))
    }

    fn blue(&self, state: State) -> Color {
        let color = self.colors.blue;
        if state.pressed { color.mix(BLACK, t::LIT_PRESSED) } else { color.mix(WHITE, t::LIT_HOVER * state.hover) }
    }

    /// The light on something without a ground of its own.
    fn light(&self, at: Rect, corner: f32, state: State) -> Result<()> {
        let color = if state.pressed { self.colors.pressed } else { self.colors.hover.alpha(state.hover) };
        if color.a > 0.0 { self.canvas.fill(&rounded(at, corner), color) } else { Ok(()) }
    }

    /// A button with its text in the middle, and perhaps a symbol before it.
    pub fn button(&self, at: Rect, rank: Rank, text: &str, icon: Option<Icon>, state: State) -> Result<()> {
        let (c, k) = (self.canvas, self.k);
        let corner = t::BUTTON_CORNER * k;
        let shape = rounded(at, corner);
        let ink = match rank {
            Rank::Main => self.colors.on_blue,
            Rank::Link => self.colors.blue,
            Rank::Quiet | Rank::Plain => self.colors.ink,
        };
        match rank {
            Rank::Main => c.fill(&shape, self.blue(state).alpha(if state.off { t::OFF } else { 1.0 }))?,
            Rank::Quiet => {
                c.fill(&shape, self.colors.grey)?;
                let line = (t::LINE * k).max(1.0);
                c.stroke(&rounded(at.inset(line / 2.0), corner - line / 2.0), line, self.colors.grey_line)?;
                self.light(at, corner, state)?;
            }
            Rank::Plain | Rank::Link => self.light(at, corner, state)?,
        }
        let ink = if state.off { ink.alpha(if rank == Rank::Main { 0.8 } else { t::OFF }) } else { ink };
        let style = t::BUTTON_TEXT.at(k, ink);
        let Some(icon) = icon else {
            c.text(text, &style.centered(), at)?;
            return self.focus(at, corner, state);
        };
        let wide = c.letters.measure(text, &style, at.w)?.x + 1.0;
        let before = (t::BUTTON_ICON + t::BUTTON_ICON_AFTER) * k;
        let left = at.center().x - (before + wide) / 2.0;
        icon(c, point(left + t::BUTTON_ICON / 2.0 * k, at.center().y), t::BUTTON_ICON * k, ink)?;
        c.text(text, &style, rect(left + before, at.y, wide, at.h))?;
        self.focus(at, corner, state)
    }

    /// A symbol that can be pressed. `at` is all of its room, and what lights up. `size` is that of the symbol.
    pub fn tool(&self, at: Rect, icon: Icon, size: f32, selected: bool, state: State) -> Result<()> {
        let corner = t::LIT_CORNER * self.k;
        if selected {
            self.selection(at, state)?
        } else {
            self.light(at, corner, state)?
        }
        let ink = if selected { self.colors.on_blue } else { self.colors.ink };
        icon(self.canvas, at.center(), size, if state.off { ink.alpha(t::OFF) } else { ink })?;
        self.focus(at, corner, state)
    }

    pub fn row(&self, at: Rect, row: Row, state: State) -> Result<()> {
        let (c, k) = (self.canvas, self.k);
        let corner = t::LIT_CORNER * k;
        if row.selected {
            self.selection(at, state)?
        } else {
            self.light(at, corner, state)?
        }
        let ink = if row.selected { self.colors.on_blue } else { self.colors.ink };
        let ink = if state.off { ink.alpha(t::OFF) } else { ink };
        let left = if row.icon.is_some() { t::TEXT_AT } else { t::ICON_AT - t::ICON / 2.0 } * k;
        if let Some(icon) = row.icon {
            icon(c, point(at.x + t::ICON_AT * k, at.center().y), t::ICON * k, ink)?;
        }
        c.text(row.text, &t::TEXT.at(k, ink), rect(at.x + left, at.y, at.w - left - t::TEXT_END * k, at.h))?;
        self.focus(at, corner, state)
    }

    /// Between two rows, or below a head.
    pub fn line(&self, x: f32, y: f32, wide: f32) -> Result<()> {
        // On a whole pixel, or it would be twice as wide and half as strong.
        let line = (t::LINE * self.k).round().max(1.0);
        let y = y.round();
        self.canvas.fill(&Path::from(x, y).to(x + wide, y).to(x + wide, y + line).to(x, y + line).close(), self.colors.line)
    }

    /// Something is waited for. `turn` as `turn` says, or 0 if nothing shall move.
    pub fn wheel(&self, center: Point, size: f32, turn: f32) -> Result<()> {
        let [weak, strong] = t::SPOKE_INK;
        for i in 0..t::SPOKES {
            let part = i as f32 / t::SPOKES as f32;
            // The strongest spoke is the one it has reached, and behind it they get weaker.
            let age = (turn - part).rem_euclid(1.0);
            let ink = strong - (strong - weak) * (age * t::SPOKES as f32 / (t::SPOKES - 2) as f32).min(1.0);
            let (sin, cos) = (part * std::f32::consts::TAU).sin_cos();
            let [from, to] = t::SPOKE.map(|r| center + point(sin, -cos) * (r * size));
            self.canvas.stroke(&Path::from(from.x, from.y).to(to.x, to.y), t::SPOKE_WIDE * size, self.colors.ink.alpha(ink))?;
        }
        Ok(())
    }

    /// Around what the keyboard would press.
    pub fn focus(&self, at: Rect, corner: f32, state: State) -> Result<()> {
        if !state.focus {
            return Ok(());
        }
        let out = t::FOCUS * self.k;
        self.canvas.stroke(&rounded(at.inset(-out), corner + out), (t::FOCUS_LINE * self.k).max(2.0), self.colors.blue)
    }
}
