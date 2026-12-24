// SPDX-License-Identifier: FSL-1.1-MIT
//! The card above the clock: which iPhone is connected, who works with it, and on request a line to write to the AI.
//!
//! The upper part hangs on the upper edge and the text field stands on the lower one, so a card that grows pulls both
//! apart. What was said lies between them and scrolls.

use windows::core::Result;

use crate::canvas::{Canvas, Color, Group};
use crate::geometry::{Path, Point, Rect, point, rect, rounded};
use crate::icons;
use crate::text::{Font, Lettering, Style, Weight};
use crate::theme::card as t;
use crate::theme::{ASKING, BLACK, HUMAN, LOST, Surface, WHITE, WORKING};
use crate::words::NAME;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    /// Brings the window with the iPhone.
    Open,
    /// Shows and hides the text field.
    Talk,
    Pause,
    Resume,
    Disconnect,
    /// Shows how to connect an iPhone.
    Connect,
    Yes,
    No,
    /// The iPhone is a screen of this PC and shall be an iPhone again.
    Back,
    /// Changes between the programs that can answer.
    Program,
    Send,
    Stop,
    Settings,
}

/// Who works with the iPhone.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sign {
    Nobody,
    Ai,
    Human,
    Asks,
}

/// What the card says, in words that are ready to be read.
#[derive(Clone, Debug, PartialEq)]
pub struct Content {
    pub device: String,
    pub state: String,
    pub dot: Color,
    pub sign: Sign,
    pub who: String,
    /// Empty if nothing is asked.
    pub question: String,
    /// One or two.
    pub buttons: Vec<(Press, String)>,
    /// The bubble that opens the text field.
    pub bubble: String,
    pub open: String,
    pub talk: Option<Talk>,
}

/// The open text field and what was said.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Talk {
    /// What the person has asked last.
    pub prompt: String,
    /// What the AI does just now.
    pub step: String,
    pub answer: String,
    /// The answer is a problem.
    pub wrong: bool,
    pub field: Option<Field>,
    /// Text of a button that opens the settings.
    pub settings: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Field {
    /// Name of the program that answers, if there is a choice.
    pub program: String,
    /// Text until the field of Windows takes over, which draws it itself.
    pub text: String,
    pub hint: String,
    pub lines: u32,
    /// The AI is at work: instead of sending, the round button stops it.
    pub busy: bool,
    pub button: String,
}

/// A text and its place, measured from the top left corner of the card or of what was said.
#[derive(Clone, Debug, PartialEq)]
struct Line {
    text: String,
    style: Style,
    at: Rect,
}

/// Something to press. `low`: measured from the lower edge instead of the upper one.
#[derive(Clone, Debug, PartialEq)]
struct Button {
    press: Press,
    text: String,
    at: Rect,
    low: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Layout {
    sign: Sign,
    dot: Color,
    scale: f32,
    /// When everything has its place, and without the text field and what was said.
    pub height: f32,
    pub short: f32,
    lines: Vec<Line>,
    buttons: Vec<Button>,
    /// Lower edge of the upper part.
    upper: f32,
    talk: Vec<Line>,
    /// The first line of what was said has a moving mark before it.
    step: Option<Rect>,
    /// How high what was said is, and how much of it there is room for.
    pub said: f32,
    pub room: f32,
    field: Option<(Field, Rect)>,
}

fn thin(ink: Color) -> Color {
    ink.alpha(t::THIN)
}

impl Layout {
    /// `most`: what the monitor has room for.
    pub fn new(content: &Content, ink: Color, s: f32, most: f32, letters: &Lettering) -> Result<Layout> {
        let line = |text: &str, font: Font, color, at: Rect| Line { text: text.into(), style: font.at(s, color), at: at.times(s) };
        let round = |press, text: &str, at| Button { press, text: text.into(), at: Rect::around(at, t::ROUND, t::ROUND).times(s), low: false };
        let mut lines = vec![
            line(NAME, t::NAME, ink, t::NAME_AT),
            line(&content.device, t::DEVICE, ink, t::DEVICE_AT),
            line(&content.state, t::STATE, thin(ink), t::STATE_AT),
        ];
        let mut buttons = vec![round(Press::Open, &content.open, t::OPEN_AT), round(Press::Talk, &content.bubble, t::TALK_AT)];
        let mut top = t::BUTTONS_TOP * s;
        if content.question.is_empty() {
            lines.push(line(&content.who, t::WHO, ink, t::WHO_AT));
        } else {
            lines.push(line(&content.who, t::ASKER, thin(ink), t::ASKER_AT));
            let style = t::QUESTION.at(s, ink).wrapped();
            let wide = t::QUESTION_WIDE * s;
            let most = letters.measure("X", &style, wide)?.y * t::QUESTION_LINES;
            let text = letters.shorten(&content.question, &style, wide, most)?;
            let high = letters.measure(&text, &style, wide)?.y;
            lines.push(Line { text, style, at: rect(t::QUESTION_AT.x * s, t::QUESTION_AT.y * s, wide, high) });
            top = top.max(t::QUESTION_AT.y * s + high + t::QUESTION_AFTER * s).round();
        }
        let count = content.buttons.len().max(1) as f32;
        let wide = (t::WIDTH - 2.0 * t::SIDE - t::BUTTON_GAP * (count - 1.0)) / count;
        buttons.extend(content.buttons.iter().enumerate().map(|(i, (press, text))| {
            let x = t::SIDE + i as f32 * (wide + t::BUTTON_GAP);
            Button { press: *press, text: text.clone(), at: rect(x * s, top, wide * s, t::BUTTON * s), low: false }
        }));
        let upper = top + t::BUTTON * s;
        let short = (upper + t::FOOT * s).round();
        let mut layout = Layout {
            sign: content.sign,
            dot: content.dot,
            scale: s,
            height: short,
            short,
            lines,
            buttons,
            upper,
            talk: Vec::new(),
            step: None,
            said: 0.0,
            room: 0.0,
            field: None,
        };
        if let Some(talk) = &content.talk {
            layout.add(talk, ink, most, letters)?;
        }
        Ok(layout)
    }

    /// Whether the part above the text field is the same.
    pub fn says_the_same(&self, other: &Layout) -> bool {
        let high = |l: &Layout| l.buttons.iter().filter(|b| !b.low).cloned().collect::<Vec<_>>();
        (self.sign, self.dot, &self.lines) == (other.sign, other.dot, &other.lines) && high(self) == high(other)
    }

    /// The lower part: what was said, and the field.
    fn add(&mut self, talk: &Talk, ink: Color, most: f32, letters: &Lettering) -> Result<()> {
        let s = self.scale;
        let wide = (t::WIDTH - 2.0 * t::TALK_SIDE) * s;
        let mut y = 0.0;
        let mut put = |text: &str, style: Style, before: f32, most: f32, from: f32| -> Result<Rect> {
            let text =
                if most > 0.0 { letters.shorten(text, &style, wide - from, letters.measure("X", &style, wide)?.y * most)? } else { text.trim().to_owned() };
            let high = letters.measure(&text, &style, wide - from)?.y;
            y += if y > 0.0 { before * s } else { 0.0 };
            let at = rect(from, y, wide - from, high);
            self.talk.push(Line { text, style, at });
            y += high;
            Ok(at)
        };
        if !talk.prompt.is_empty() {
            put(&talk.prompt, t::PROMPT.at(s, thin(ink)).wrapped(), 0.0, t::PROMPT_LINES, 0.0)?;
        }
        if !talk.step.is_empty() {
            let at = put(&talk.step, t::STEP.at(s, ink).wrapped(), t::BETWEEN, 1.0, t::STEP_LEFT * s)?;
            self.step = Some(rect(0.0, at.y, t::STEP_WAVE_ROOM * s, at.h));
        }
        if !talk.answer.is_empty() {
            let color = if talk.wrong { ink.mix(LOST, t::WRONG) } else { ink };
            put(&talk.answer, t::TEXT.at(s, color).wrapped(), t::BETWEEN, 0.0, 0.0)?;
        }
        self.said = y;
        self.height = self.upper + if y > 0.0 { t::TALK_ROOM } else { t::TALK_ROOM_EMPTY } * s;
        if let Some(text) = &talk.settings {
            let at = rect(t::SIDE * s, -(t::BUTTON + t::SETTINGS_ROOM) * s, (t::WIDTH - 2.0 * t::SIDE) * s, t::BUTTON * s);
            self.buttons.push(Button { press: Press::Settings, text: text.clone(), at, low: true });
            self.height += (t::BUTTON + t::SETTINGS_ROOM) * s;
        }
        if let Some(field) = &talk.field {
            let high = t::FIELD + t::LINE * field.lines.clamp(1, t::MOST_LINES).saturating_sub(1) as f32;
            let all = rect(t::FIELD_SIDE * s, -(t::FIELD_BELOW + high) * s, (t::WIDTH - 2.0 * t::FIELD_SIDE) * s, high * s);
            let last = all.bottom() - t::FIELD * s;
            let mut left = all.x + t::TEXT_LEFT * s;
            if !field.program.is_empty() {
                let style = t::PROGRAM.at(s, ink);
                let wide = letters.measure(&field.program, &style, f32::MAX)?.x + t::PROGRAM_AROUND * s;
                self.buttons.push(Button {
                    press: Press::Program,
                    text: field.program.clone(),
                    at: rect(all.x + t::PROGRAM_AT * s, last, wide, t::FIELD * s),
                    low: true,
                });
                left = all.x + wide + t::PROGRAM_AFTER * s;
            }
            let press = if field.busy { Press::Stop } else { Press::Send };
            let at = rect(all.right() - t::FIELD * s, last, t::FIELD * s, t::FIELD * s);
            self.buttons.push(Button { press, text: field.button.clone(), at, low: true });
            let text = rect(left, all.y + t::TEXT_ABOVE * s, at.x - left - t::TEXT_RIGHT * s, (high - 2.0 * t::TEXT_ABOVE) * s);
            self.field = Some((field.clone(), text));
            self.height += (high + t::FIELD_BELOW) * s;
        }
        // On a small monitor what was said gives way.
        self.room = y.min(t::TALK_HIGH * s).min((most - self.height).max(t::TALK_LEAST * t::LINE * s));
        self.height = (self.height + self.room).round();
        Ok(())
    }

    pub fn scale(&self) -> f32 {
        self.scale
    }

    /// Where the text of the field goes, on a card that lies at `body`.
    pub fn text_place(&self, body: Rect) -> Option<Rect> {
        self.field.as_ref().map(|(_, at)| at.moved(point(body.x, body.bottom())).rounded())
    }

    /// Where what was said is to be seen. While the card grows, the field below takes some of it.
    pub fn talk_place(&self, body: Rect) -> Rect {
        let s = self.scale;
        let top = body.y + self.upper + t::TALK_TOP * s;
        let below = self.height - (self.upper + t::TALK_TOP * s + self.room);
        rect(body.x + t::TALK_SIDE * s, top, (t::WIDTH - 2.0 * t::TALK_SIDE) * s, self.room.min(body.bottom() - below - top).max(0.0))
    }

    /// Everything that is to be read on a card that lies at `body`, for screen readers.
    pub fn texts(&self, body: Rect) -> impl Iterator<Item = (&str, Rect)> {
        let talk = self.talk_place(body);
        let lines = self.lines.iter().map(move |l| (l.text.as_str(), l.at.moved(point(body.x, body.y))));
        lines.chain(self.talk.iter().map(move |l| (l.text.as_str(), l.at.moved(point(talk.x, talk.y)))))
    }

    /// Everything that can be pressed on a card that lies at `body`, with its name. `all`: also around the text field.
    pub fn controls(&self, body: Rect, all: bool) -> impl Iterator<Item = (Press, &str, Rect)> {
        self.buttons.iter().filter(move |b| all || !b.low).map(move |b| (b.press, b.text.as_str(), place(b, body)))
    }
}

/// Where a button is on a card at rest.
fn place(button: &Button, body: Rect) -> Rect {
    button.at.moved(point(body.x, if button.low { body.bottom() } else { body.y }))
}

/// Everything that is needed to draw the card. Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub layout: Layout,
    /// What the card said before, and how much of the new has appeared.
    pub before: Option<Layout>,
    pub fresh: f32,
    /// In the window.
    pub body: Rect,
    /// How much of the text field has come in from below, and how much of what was said is there.
    pub lower: f32,
    pub said: f32,
    /// How far what was said has scrolled up.
    pub scroll: f32,
    pub phase: f32,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    /// The button that the keyboard would press.
    pub ring: Option<Press>,
    pub surface: Surface,
    pub glass: bool,
}

pub fn draw(c: &Canvas, look: &Look) -> Result<()> {
    let (s, body, surface) = (look.layout.scale, look.body, &look.surface);
    let shape = rounded(body, t::CORNER * s);
    ground(c, body, s, surface, look.glass)?;
    c.group(Group { clip: Some(&shape), ..Default::default() }, |c| {
        icons::mark(c, point(body.x + t::MARK_AT.x * s, body.y + t::MARK_AT.y * s), t::MARK * s, surface.mark)?;
        let rule = |y: f32| c.fill(&bar(rect(body.x + t::RULE_LEFT * s, y.round(), t::RULE_WIDE * s, s.max(1.0).round())), surface.ink.alpha(t::RULE_INK));
        rule(body.y + t::RULE_AT * s)?;
        upper(c, look)?;
        let layout = &look.layout;
        if layout.said > 0.0 {
            rule(body.y + layout.upper + t::TALK_RULE * s)?;
            c.group(Group { opacity: look.said, ..Default::default() }, |c| said(c, look))?;
        }
        lower(c, look)
    })
}

fn bar(at: Rect) -> Path {
    rounded(at, 0.0)
}

/// The glass of a card and its bright edge.
pub fn ground(c: &Canvas, body: Rect, s: f32, surface: &Surface, glass: bool) -> Result<()> {
    c.fill(&rounded(body, t::CORNER * s), if glass { surface.sheet } else { surface.solid })?;
    let line = s.max(1.0);
    let rim = rounded(body.inset(line / 2.0), t::CORNER * s - line / 2.0);
    c.stroke_gradient(&rim, line, (point(0.0, body.y), surface.rim[0]), (point(0.0, body.bottom()), surface.rim[1]))
}

/// The shadow lies in another window, which lets every click through. It must not shine through the glass.
pub fn shadow(c: &Canvas, body: Rect, s: f32, surface: &Surface, strength: f32) -> Result<()> {
    c.group(Group { clip: Some(&rounded(body, t::CORNER * s)), outside: true, opacity: strength, ..Default::default() }, |c| {
        c.blurred(t::SHADOW.blur * s, |c| c.fill(&rounded(body.moved(point(0.0, t::SHADOW.down * s)), t::CORNER * s), surface.shadow.alpha(t::SHADOW.dark)))
    })
}

/// Draws what is on both cards as it is, and lets the rest take turns.
fn changing<T: PartialEq>(c: &Canvas, look: &Look, of: impl Fn(&Layout) -> &[T], draw: impl Fn(&Canvas, &T) -> Result<()>) -> Result<()> {
    let old = look.before.as_ref().map_or(&[][..], &of);
    let new = of(&look.layout);
    let seen = |opacity| Group { opacity, ..Default::default() };
    for thing in old.iter().filter(|t| !new.contains(t)) {
        c.group(seen((1.0 - look.fresh * 2.0).max(0.0)), |c| draw(c, thing))?;
    }
    for thing in new {
        let there = if look.before.is_none() || old.contains(thing) { 1.0 } else { (look.fresh * 2.0 - 1.0).max(0.0) };
        c.group(seen(there), |c| draw(c, thing))?;
    }
    Ok(())
}

fn upper(c: &Canvas, look: &Look) -> Result<()> {
    let (s, body) = (look.layout.scale, look.body);
    let corner = point(body.x, body.y);
    let old = look.before.as_ref().unwrap_or(&look.layout);
    c.dot(corner + t::DOT_AT * s, t::DOT * s, old.dot.mix(look.layout.dot, look.fresh))?;
    changing(c, look, |l| &l.lines, |c, l| c.text(&l.text, &l.style, l.at.moved(corner)))?;
    let at = corner + t::SIGN_AT * s;
    changing(c, look, |l| std::slice::from_ref(&l.sign), |c, sign| mark(c, *sign, at, s, look))?;
    changing(c, look, |l| &l.buttons, |c, b| if b.low { Ok(()) } else { button(c, look, b) })
}

fn mark(c: &Canvas, sign: Sign, at: Point, s: f32, look: &Look) -> Result<()> {
    match sign {
        Sign::Nobody => icons::wave(c, at, t::WAVE * s, 0.0, look.surface.ink.alpha(t::WAVE_OFF)),
        Sign::Ai => icons::wave(c, at, t::WAVE * s, look.phase, WORKING),
        Sign::Human => icons::person(c, at, t::PERSON * s, HUMAN),
        Sign::Asks => {
            c.dot(at, t::ASKS * s, ASKING)?;
            c.text("?", &t::ASKS_TEXT.at(s, BLACK).centered(), Rect::around(at, 2.0 * t::ASKS * s, 2.0 * t::ASKS * s))
        }
    }
}

fn said(c: &Canvas, look: &Look) -> Result<()> {
    let (layout, s) = (&look.layout, look.layout.scale);
    let view = layout.talk_place(look.body);
    let start = point(view.x, view.y - look.scroll);
    // A little more than the texts, whose letters may reach out of their lines.
    c.group(Group { clip: Some(&bar(view.inset(-t::TALK_BEYOND * s))), ..Default::default() }, |c| {
        if let Some(at) = layout.step {
            icons::wave(c, at.moved(start).center(), t::STEP_WAVE * s, look.phase, WORKING)?;
        }
        layout.talk.iter().try_for_each(|l| c.text(&l.text, &l.style, l.at.moved(start)))
    })?;
    if layout.said <= layout.room + 1.0 {
        return Ok(());
    }
    let part = layout.room / layout.said;
    let bar = rect(view.right() + t::SCROLL_AT * s, view.y + look.scroll * part, t::SCROLL * s, layout.room * part);
    c.fill(&rounded(bar, t::SCROLL / 2.0 * s), look.surface.ink.alpha(t::SCROLL_INK))
}

fn lower(c: &Canvas, look: &Look) -> Result<()> {
    let (s, ink) = (look.layout.scale, look.surface.ink);
    let hidden = look.layout.height - look.layout.upper - look.layout.room;
    let look = &Look { body: look.body.moved(point(0.0, (1.0 - look.lower) * hidden)), ..look.clone() };
    let body = look.body;
    if let Some((field, at)) = &look.layout.field {
        let text = at.moved(point(body.x, body.bottom()));
        let whole = rect(body.x + t::FIELD_SIDE * s, text.y - t::TEXT_ABOVE * s, (t::WIDTH - 2.0 * t::FIELD_SIDE) * s, text.h + 2.0 * t::TEXT_ABOVE * s);
        let shape = rounded(whole, t::FIELD / 2.0 * s);
        c.fill(&shape, look.surface.field)?;
        c.stroke(&rounded(whole.inset(s / 2.0), (t::FIELD / 2.0 - 0.5) * s), s, ink.alpha(t::FIELD_LINE))?;
        let style = t::TEXT.at(s, if field.text.is_empty() { ink.alpha(t::HINT) } else { ink });
        if field.text.is_empty() {
            c.text(&field.hint, &style, rect(text.x, text.y, text.w, t::LINE * s))?;
        } else {
            c.group(Group { clip: Some(&bar(text)), ..Default::default() }, |c| c.text(&field.text, &style.wrapped(), text))?;
        }
    }
    look.layout.buttons.iter().filter(|b| b.low).try_for_each(|b| button(c, look, b))
}

fn button(c: &Canvas, look: &Look, button: &Button) -> Result<()> {
    let (s, ink) = (look.layout.scale, look.surface.ink);
    let at = place(button, look.body);
    let (pressed, hover) = (look.pressed == Some(button.press), look.hover == Some(button.press));
    let light = light(pressed, hover);
    let middle = at.center();
    let empty = matches!(button.press, Press::Send) && look.layout.field.as_ref().is_some_and(|f| f.0.text.trim().is_empty());
    match button.press {
        Press::Open => {
            c.fill(&rounded(at.inset(t::ROUND_LIGHT * s), t::ROUND_CORNER * s), ink.alpha(light))?;
            icons::arrow_out(c, middle, t::OPEN * s, ink)?;
        }
        Press::Talk => {
            let open = look.layout.field.is_some() || look.layout.said > 0.0;
            c.fill(&rounded(at.inset(t::ROUND_LIGHT * s), t::ROUND_CORNER * s), ink.alpha(light))?;
            icons::bubble(c, middle, t::BUBBLE * s, if hover || open { WORKING } else { ink.alpha(t::BUBBLE_OFF) })?;
        }
        Press::Program => {
            let ink = ink.alpha(if hover { t::PROGRAM_INK_LIT } else { t::PROGRAM_INK });
            c.text(&button.text, &t::PROGRAM.at(s, ink), rect(at.x + t::PROGRAM_TEXT * s, at.y, at.w, at.h))?;
            icons::chevrons(c, point(at.right() - t::CHEVRONS_AT * s, middle.y), t::CHEVRONS * s, ink)?;
        }
        Press::Send | Press::Stop => {
            let ground = if empty { ink.alpha(t::SEND_EMPTY) } else { WORKING.mix(if pressed { BLACK } else { WHITE }, light) };
            c.dot(middle, t::SEND * s, ground)?;
            if button.press == Press::Send {
                icons::arrow_up(c, middle, t::SEND_ARROW * s, WHITE)?;
            } else {
                c.fill(&rounded(Rect::around(middle, t::STOP * s, t::STOP * s), t::STOP_CORNER * s), WHITE)?;
            }
        }
        _ => Pill::of(button).draw(c, at, s, (pressed, hover), &look.surface)?,
    }
    if look.ring == Some(button.press) {
        let wide = at.w > t::RING_IS_WIDE * s;
        let around = at.inset(if wide { t::RING_WIDE } else { t::RING_ROUND } * s);
        let corner = if wide { (t::BUTTON_CORNER - t::RING_WIDE) * s } else { around.h / 2.0 };
        c.stroke(&rounded(around, corner), t::RING * s, look.surface.blue)?;
    }
    Ok(())
}

/// How much a button changes under the mouse, and while it is pressed.
pub fn light(pressed: bool, hover: bool) -> f32 {
    match (pressed, hover) {
        (true, _) => t::PRESSED,
        (_, true) => t::HOVER,
        _ => 0.0,
    }
}

/// How much a button stands out from the others.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rank {
    First,
    Second,
}

/// One of the large buttons. It looks like those of the drawer and of the main window.
pub struct Pill<'a> {
    pub text: &'a str,
    pub icon: Option<icons::Icon>,
    pub rank: Rank,
    pub size: f32,
}

impl Pill<'_> {
    fn of(button: &Button) -> Pill<'_> {
        let icon: Option<icons::Icon> = match button.press {
            Press::Pause => Some(icons::pause),
            Press::Resume => Some(icons::play),
            _ => None,
        };
        let rank = match button.press {
            Press::Pause | Press::Resume | Press::Connect | Press::Back | Press::Yes => Rank::First,
            _ => Rank::Second,
        };
        Pill { text: &button.text, icon, rank, size: t::BUTTON_TEXT }
    }

    pub fn draw(&self, c: &Canvas, at: Rect, s: f32, (pressed, hover): (bool, bool), surface: &Surface) -> Result<()> {
        let corner = t::BUTTON_CORNER * s;
        let (shape, light) = (rounded(at, corner), light(pressed, hover));
        let color = match self.rank {
            Rank::First => {
                c.fill(&shape, surface.blue.mix(if pressed { BLACK } else { WHITE }, light))?;
                surface.on_blue
            }
            Rank::Second => {
                c.fill(&shape, surface.grey)?;
                let line = s.max(1.0);
                c.stroke(&rounded(at.inset(line / 2.0), corner - line / 2.0), line, surface.grey_line)?;
                c.fill(&shape, surface.ink.alpha(light))?;
                surface.ink
            }
        };
        let style = Style::new(self.size, s, Weight::Regular, color);
        let room = at.w - t::BUTTON_AROUND * s;
        let lead = if self.icon.is_some() { t::ICON_ROOM * s } else { 0.0 };
        let wide = c.letters.measure(self.text, &style, room - lead)?.x + 1.0;
        let left = at.center().x - (wide + lead) / 2.0;
        if let Some(icon) = self.icon {
            icon(c, point(left + t::ICON_AT * s, at.center().y), t::ICON * s, color)?;
        }
        c.text(self.text, &style, rect(left + lead, at.y, wide, at.h))
    }
}
