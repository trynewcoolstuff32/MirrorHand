// SPDX-License-Identifier: FSL-1.1-MIT
//! The column beside the phone: what was said between the person and the AI, and below it a line to write to it.
//!
//! The newest words stand at the lower end. What was said before is above and comes down with the wheel or a hand.

use windows::core::Result;

use crate::canvas::{Canvas, Group};
use crate::card::{self, Field, Pill, Rank};
use crate::geometry::{Rect, point, rect, rounded};
use crate::icons;
use crate::text::{Lettering, Style};
use crate::theme::card as c;
use crate::theme::chat as t;
use crate::theme::{BLACK, LOST, Surface, WHITE, WORKING};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    /// Changes between the programs that can answer.
    Program,
    /// Forgets the conversation.
    New,
    Close,
    Send,
    Stop,
    Settings,
}

/// One message.
#[derive(Clone, Debug, PartialEq)]
pub struct Said {
    /// The person has written it, not the AI.
    pub mine: bool,
    pub text: String,
    /// It is a problem.
    pub wrong: bool,
}

/// What the column says, in words that are ready to be read.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Content {
    pub title: String,
    /// There is another program to change to.
    pub several: bool,
    pub said: Vec<Said>,
    /// What the AI does just now.
    pub step: String,
    /// Stands in the middle while nothing was said.
    pub empty: String,
    /// Text of a button that opens the settings.
    pub settings: Option<String>,
    pub field: Option<Field>,
    pub new: String,
    pub close: String,
}

/// A text, its place, and the bubble behind it.
#[derive(Clone, Debug, PartialEq)]
struct Line {
    text: String,
    style: Style,
    at: Rect,
    bubble: Option<Rect>,
}

/// Everything with its place, measured from the top left corner of the column; what was said, from that of its room.
#[derive(Clone, Debug, PartialEq)]
pub struct Layout {
    pub scale: f32,
    title: Line,
    empty: Option<Line>,
    lines: Vec<Line>,
    /// The line with what the AI does has a moving mark before it.
    step: Option<Rect>,
    /// Where what was said is to be seen, and how high all of it is.
    pub room: Rect,
    pub said: f32,
    buttons: Vec<(Press, String, Rect)>,
    /// The field, the place of its text and the whole of it.
    field: Option<(Field, Rect, Rect)>,
}

impl Layout {
    /// `size`: of the column, in pixels.
    pub fn new(content: &Content, surface: &Surface, s: f32, (w, h): (f32, f32), letters: &Lettering) -> Result<Layout> {
        let ink = surface.ink;
        let mut buttons = Vec::new();
        let tool = |from_right: f32| rect(w - (from_right + 1.0) * t::TOOL * s - 8.0 * s, (t::HEAD - t::TOOL) / 2.0 * s, t::TOOL * s, t::TOOL * s);
        buttons.push((Press::Close, content.close.clone(), tool(0.0)));
        buttons.push((Press::New, content.new.clone(), tool(1.0)));
        let style = t::TITLE.at(s, ink);
        let high = letters.measure("X", &style, w)?.y;
        let wide = letters.measure(&content.title, &style, w)?.x + 1.0;
        let at = rect(t::SIDE * s, (t::HEAD * s - high) / 2.0, wide, high);
        if content.several {
            buttons.push((Press::Program, content.title.clone(), rect(8.0 * s, at.y - 6.0 * s, at.right() + 18.0 * s, high + 12.0 * s)));
        }
        let title = Line { text: content.title.clone(), style, at, bubble: None };

        // From the lower edge up: the field, the button for the settings, and the rest is for what was said.
        let mut below = h - c::FIELD_BELOW / 2.0 * s;
        let field = content.field.as_ref().map(|field| {
            let high = c::FIELD + c::LINE * field.lines.clamp(1, c::MOST_LINES).saturating_sub(1) as f32;
            let all = rect(c::FIELD_SIDE / 2.0 * s, below - high * s, w - c::FIELD_SIDE * s, high * s);
            let send = rect(all.right() - c::FIELD * s, all.bottom() - c::FIELD * s, c::FIELD * s, c::FIELD * s);
            let press = if field.busy { Press::Stop } else { Press::Send };
            buttons.push((press, field.button.clone(), send));
            let left = all.x + c::TEXT_LEFT * s;
            let text = rect(left, all.y + c::TEXT_ABOVE * s, send.x - left - c::TEXT_RIGHT * s, (high - 2.0 * c::TEXT_ABOVE) * s);
            below = all.y - 8.0 * s;
            (field.clone(), text, all)
        });
        if let Some(text) = &content.settings {
            let at = rect(t::SIDE * s, below - c::BUTTON * s, w - 2.0 * t::SIDE * s, c::BUTTON * s);
            buttons.push((Press::Settings, text.clone(), at));
            below = at.y - 8.0 * s;
        }
        let room = rect(t::SIDE * s, t::HEAD * s + 1.0, w - 2.0 * t::SIDE * s, (below - t::HEAD * s - 1.0).max(0.0));

        let mut lines: Vec<Line> = Vec::new();
        let mut y = t::BETWEEN * s;
        let (side, above) = (t::BUBBLE_SIDE * s, t::BUBBLE_ABOVE * s);
        for said in &content.said {
            if said.mine {
                let style = t::TEXT.at(s, surface.on_blue).wrapped();
                let most = (room.w * t::BUBBLE_WIDE - 2.0 * side).max(1.0);
                let size = letters.measure(&said.text, &style, most)?;
                let wide = (size.x + 1.0).min(most);
                let bubble = rect(room.w - wide - 2.0 * side, y, wide + 2.0 * side, size.y + 2.0 * above);
                lines.push(Line { text: said.text.clone(), style, at: rect(bubble.x + side, y + above, wide, size.y), bubble: Some(bubble) });
                y = bubble.bottom();
            } else {
                let color = if said.wrong { ink.mix(LOST, c::WRONG) } else { ink };
                let style = t::TEXT.at(s, color).wrapped();
                let high = letters.measure(&said.text, &style, room.w)?.y;
                lines.push(Line { text: said.text.clone(), style, at: rect(0.0, y, room.w, high), bubble: None });
                y += high;
            }
            y += t::BETWEEN * s;
        }
        let mut step = None;
        if !content.step.is_empty() {
            let style = c::STEP.at(s, ink).wrapped();
            let left = c::STEP_LEFT * s;
            let text = letters.shorten(&content.step, &style, room.w - left, 2.0 * letters.measure("X", &style, room.w)?.y)?;
            let high = letters.measure(&text, &style, room.w - left)?.y;
            step = Some(rect(0.0, y, c::STEP_WAVE_ROOM * s, letters.measure("X", &style, room.w)?.y));
            lines.push(Line { text, style, at: rect(left, y, room.w - left, high), bubble: None });
            y += high + t::BETWEEN * s;
        }
        let empty = if lines.is_empty() && content.settings.is_none() {
            let style = t::EMPTY.at(s, surface.faint).wrapped().centered();
            let high = letters.measure(&content.empty, &style, room.w)?.y;
            Some(Line { text: content.empty.clone(), style, at: rect(room.x, room.y + (room.h - high) / 2.0, room.w, high), bubble: None })
        } else {
            None
        };
        let said = if lines.is_empty() { 0.0 } else { y };
        Ok(Layout { scale: s, title, empty, lines, step, room, said, buttons, field })
    }

    /// How far back somebody can scroll from the newest words.
    pub fn most_back(&self) -> f32 {
        (self.said - self.room.h).max(0.0)
    }

    /// Where the words begin, in the column, if somebody has scrolled `back` from the newest.
    fn start(&self, back: f32) -> f32 {
        self.room.y - (self.most_back() - back.clamp(0.0, self.most_back()))
    }

    /// Where the text of the field goes, in a column that lies at `body`.
    pub fn text_place(&self, body: Rect) -> Option<Rect> {
        self.field.as_ref().map(|f| f.1.moved(point(body.x, body.y)).rounded())
    }

    /// Everything that is to be read, for screen readers and tests.
    pub fn texts(&self, body: Rect, back: f32) -> impl Iterator<Item = (&str, Rect)> {
        let head = std::iter::once(&self.title).chain(&self.empty).map(move |l| (l.text.as_str(), l.at.moved(point(body.x, body.y))));
        let start = point(body.x + self.room.x, body.y + self.start(back));
        head.chain(self.lines.iter().map(move |l| (l.text.as_str(), l.at.moved(start))))
    }

    /// Everything that can be pressed, with its name and its place.
    pub fn controls(&self, body: Rect) -> impl Iterator<Item = (Press, &str, Rect)> {
        self.buttons.iter().map(move |b| (b.0, b.1.as_str(), b.2.moved(point(body.x, body.y))))
    }
}

/// Everything that is needed to draw the column. Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub layout: Layout,
    /// In the window.
    pub body: Rect,
    /// How far what was said is scrolled back from the newest words.
    pub back: f32,
    pub phase: f32,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    pub surface: Surface,
    pub glass: bool,
}

pub fn draw(canvas: &Canvas, look: &Look) -> Result<()> {
    let (layout, body, surface) = (&look.layout, look.body, &look.surface);
    let (s, ink) = (layout.scale, surface.ink);
    card::ground(canvas, body, s, surface, look.glass)?;
    let corner = point(body.x, body.y);
    canvas.group(Group { clip: Some(&rounded(body, c::CORNER * s)), ..Default::default() }, |canvas| {
        canvas.text(&layout.title.text, &layout.title.style, layout.title.at.moved(corner))?;
        canvas.fill(&rounded(rect(body.x, (body.y + t::HEAD * s).round(), body.w, s.max(1.0).round()), 0.0), ink.alpha(c::RULE_INK))?;
        said(canvas, look)?;
        if let Some(line) = &layout.empty {
            canvas.text(&line.text, &line.style, line.at.moved(corner))?;
        }
        if let Some((field, text, all)) = &layout.field {
            let (text, all) = (text.moved(corner), all.moved(corner));
            let round = c::FIELD / 2.0 * s;
            canvas.fill(&rounded(all, round), surface.field)?;
            canvas.stroke(&rounded(all.inset(s / 2.0), round - s / 2.0), s, ink.alpha(c::FIELD_LINE))?;
            // Until the field of Windows takes its place.
            let style = c::TEXT.at(s, if field.text.is_empty() { ink.alpha(c::HINT) } else { ink });
            if field.text.is_empty() {
                canvas.text(&field.hint, &style, rect(text.x, text.y, text.w, c::LINE * s))?;
            } else {
                canvas.group(Group { clip: Some(&rounded(text, 0.0)), ..Default::default() }, |canvas| canvas.text(&field.text, &style.wrapped(), text))?;
            }
        }
        layout.buttons.iter().try_for_each(|b| button(canvas, look, b.0, &b.1, b.2.moved(corner)))
    })
}

fn said(canvas: &Canvas, look: &Look) -> Result<()> {
    let (layout, s) = (&look.layout, look.layout.scale);
    let view = layout.room.moved(point(look.body.x, look.body.y));
    let start = point(view.x, look.body.y + layout.start(look.back));
    canvas.group(Group { clip: Some(&rounded(view.inset(-c::TALK_BEYOND * s), 0.0)), ..Default::default() }, |canvas| {
        if let Some(at) = layout.step {
            icons::wave(canvas, at.moved(start).center(), c::STEP_WAVE * s, look.phase, WORKING)?;
        }
        layout.lines.iter().try_for_each(|l| {
            if let Some(bubble) = l.bubble {
                canvas.fill(&rounded(bubble.moved(start), t::BUBBLE_CORNER * s), look.surface.blue)?;
            }
            canvas.text(&l.text, &l.style, l.at.moved(start))
        })
    })?;
    if layout.most_back() < 1.0 {
        return Ok(());
    }
    let part = view.h / layout.said;
    let down = (layout.most_back() - look.back.clamp(0.0, layout.most_back())) * part;
    let bar = rect(view.right() + c::SCROLL_AT * s, view.y + down, c::SCROLL * s, view.h * part);
    canvas.fill(&rounded(bar, c::SCROLL / 2.0 * s), look.surface.ink.alpha(c::SCROLL_INK))
}

fn button(canvas: &Canvas, look: &Look, press: Press, text: &str, at: Rect) -> Result<()> {
    let (s, ink) = (look.layout.scale, look.surface.ink);
    let (pressed, hover) = (look.pressed == Some(press), look.hover == Some(press));
    let light = card::light(pressed, hover);
    let middle = at.center();
    let round = rounded(at, c::ROUND_CORNER * s);
    match press {
        Press::Close => {
            canvas.fill(&round, ink.alpha(light))?;
            icons::close(canvas, middle, t::CLOSE_SIGN * s, ink)
        }
        Press::New => {
            canvas.fill(&round, ink.alpha(light))?;
            icons::pen(canvas, middle, t::TOOL_SIGN * s, ink)
        }
        Press::Program => {
            canvas.fill(&round, ink.alpha(light))?;
            icons::chevrons(canvas, point(at.right() - 10.0 * s, middle.y), c::CHEVRONS * s, ink.alpha(c::PROGRAM_INK))
        }
        Press::Send | Press::Stop => {
            let empty = press == Press::Send && look.layout.field.as_ref().is_some_and(|f| f.0.text.trim().is_empty());
            let ground = if empty { ink.alpha(c::SEND_EMPTY) } else { WORKING.mix(if pressed { BLACK } else { WHITE }, light) };
            canvas.dot(middle, c::SEND * s, ground)?;
            if press == Press::Send {
                icons::arrow_up(canvas, middle, c::SEND_ARROW * s, WHITE)
            } else {
                canvas.fill(&rounded(Rect::around(middle, c::STOP * s, c::STOP * s), c::STOP_CORNER * s), WHITE)
            }
        }
        Press::Settings => Pill { text, icon: None, rank: Rank::Second, size: c::BUTTON_TEXT }.draw(canvas, at, s, (pressed, hover), &look.surface),
    }
}
