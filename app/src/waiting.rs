// SPDX-License-Identifier: FSL-1.1-MIT
//! What the phone says when it has nothing live to show: how to connect in three steps, with the PIN if one is needed,
//! how far the two connections are, or that the iPhone is locked.

use windows::core::Result;

use crate::canvas::{Canvas, Color, Group};
use crate::frames::Status;
use crate::geometry::{Path, Rect, point, rect, rounded};
use crate::icons;
use crate::phone::{Phone, Picture};
use crate::text::{Lettering, Style};
use crate::theme::card::BLUE;
use crate::theme::waiting::{self as t, Colors, HIGH, LEFT, RIGHT};
use crate::theme::{BLACK, LOST, READY, WHITE, WORKING, motion};
use crate::words::Words;

/// What can be pressed here.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    /// The line of Bluetooth and that of the picture: what to do on the iPhone.
    Control,
    Picture,
    /// MirrorHand is not in the list there.
    Help,
}

/// How far one connection is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    /// The part of MirrorHand that does it is not there yet.
    Starts,
    /// It is the iPhone's turn.
    Waits,
    /// It can be started from here.
    Offers,
    Connects,
    Locked,
    Done,
}

/// One of the two connections.
#[derive(Clone, Debug, PartialEq)]
pub struct Row {
    step: Step,
    /// What the person can do, how much of that is open, and how much higher it makes the line then.
    advice: String,
    open: f32,
    high: f32,
}

fn scale(phone: &Phone, least: f32) -> f32 {
    phone.unit.max(least).min(phone.unit * t::MOST_TEXT)
}

fn width(phone: &Phone, k: f32) -> f32 {
    (t::WIDE * k).min(phone.screen.w - t::BESIDE * phone.unit)
}

fn small(k: f32, color: Color) -> Style {
    t::ADVICE.at(k, color).wrapped()
}

impl Row {
    pub fn new(step: Step, advice: String, open: f32, phone: &Phone, least: f32, letters: &Lettering) -> Row {
        let k = scale(phone, least);
        let room = width(phone, k) - (LEFT + RIGHT) * k;
        let text = if open > 0.0 { letters.measure(&advice, &small(k, BLACK), room).map_or(0.0, |size| size.y) } else { 0.0 };
        Row { step, advice, open, high: text + t::ADVICE_BELOW * k }
    }
}

/// Where the things lie that can be pressed.
#[derive(Clone, Copy, Debug)]
pub struct Places {
    /// The upper edge of the symbol.
    top: f32,
    pub steps: Rect,
    /// The code, and how much of it can be seen: on a small screen it makes room for an open line.
    pub pin: Rect,
    pub pin_seen: f32,
    panel: Rect,
    pub rows: [Rect; 2],
    pub help: Rect,
}

/// Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub dark: bool,
    pub pin: String,
    pub status: Status,
    /// Why the other half of MirrorHand does not run, if it has tried and failed.
    pub trouble: String,
    /// Text does not get smaller than this, however small the phone is.
    pub least: f32,
    /// How bright the dots at the bottom are just now.
    pub pulse: f32,
    /// Touches and picture.
    pub rows: [Row; 2],
    /// How much of the link for whom the list on the iPhone does not show MirrorHand is there.
    pub help: f32,
    pub hover: Option<Press>,
}

impl Look {
    /// The other half does not run. Then neither connection can come, and only that is worth saying.
    pub fn fails(&self) -> bool {
        self.status == Status::Missing && !self.trouble.is_empty()
    }

    pub fn places(&self, phone: &Phone) -> Places {
        let (screen, u, k) = (phone.screen, phone.unit, scale(phone, self.least));
        let bottom = screen.bottom() - t::BELOW * u; // room for the link
        let wide = width(phone, k);
        let [first, second] = [0, 1].map(|i| HIGH * k + self.rows[i].high * self.rows[i].open);
        let x = screen.center().x - wide / 2.0;
        let rows = [rect(x, bottom - second - first, wide, first), rect(x, bottom - second, wide, second)];
        // The screens with a home button are shorter.
        let [top, first_step] = if phone.tall { t::TOPS } else { t::TOPS_SHORT }.map(|part| screen.y + part * screen.h);
        let steps = rect(screen.x, first_step, screen.w, t::STEPS * k);
        let (end, closed) = (steps.bottom(), bottom - 2.0 * HIGH * k);
        let pin = rect(screen.x, end + t::PIN_PART * (closed - end - t::PIN * k).max(0.0), screen.w, t::PIN * k);
        let covered = closed - self.rows[0].high.max(self.rows[1].high) < pin.bottom() + t::PIN_FREE * k;
        let pin_seen = if covered { 1.0 - self.rows[0].open.max(self.rows[1].open) } else { 1.0 };
        Places { top, steps, pin, pin_seen, panel: rows[0].with(rows[1]), rows, help: rect(x, bottom + t::LINK_DOWN * u, wide, t::LINK_HIGH * k) }
    }
}

/// `there` goes from 1 to 0 while the live picture takes over.
pub fn draw(canvas: &Canvas, phone: &Phone, look: &Look, words: &Words, there: f32) -> Result<()> {
    let screen = phone.screen;
    let cut = rounded(screen, phone.corner());
    let colors = if look.dark { &t::DARK } else { &t::LIGHT };
    canvas.group(Group { opacity: there, clip: Some(&cut), ..Default::default() }, |c| {
        c.gradient(&cut, (point(screen.x, screen.y), colors.ground[0]), (point(screen.x, screen.bottom()), colors.ground[1]))?;
        let away = Group { scale: 1.0 + (1.0 - there) * motion::WAITING_GROWS, around: screen.center(), ..Default::default() };
        c.group(away, |c| contents(c, phone, look, words, colors))
    })
}

fn contents(c: &Canvas, phone: &Phone, look: &Look, words: &Words, colors: &Colors) -> Result<()> {
    let (screen, unit, k) = (phone.screen, phone.unit, scale(phone, look.least));
    let middle = screen.center().x;
    let wide = |y: f32, h: f32| rect(screen.x + t::TITLE_SIDE * unit, y, screen.w - 2.0 * t::TITLE_SIDE * unit, h);
    let places = look.places(phone);
    let mut y = places.top;
    icons::mark(c, point(middle, y + t::MARK_DOWN * k), t::MARK * k, colors.mark)?;
    y += t::TITLE_DOWN * k;
    c.text(words.title, &t::TITLE.at(k, colors.ink).centered(), wide(y, t::TITLE_HIGH * k))?;

    y = places.steps.y;
    let left = middle - t::STEP_LEFT * k;
    for (i, (title, hint)) in words.steps.iter().enumerate() {
        let tile = rect(left, y, t::TILE * k, t::TILE * k);
        step(c, i, tile, k, colors)?;
        let text = rect(tile.right() + t::TILE_AFTER * k, y, screen.right() - tile.right() - (t::TILE_AFTER + t::TILE_END) * k, t::TILE * k);
        let upper = rect(text.x, text.y + t::STEP_DOWN * k, text.w, t::STEP_LINE * k);
        c.text(title, &t::STEP_TITLE.at(k, colors.ink), upper)?;
        c.text(hint, &t::STEP_HINT.at(k, colors.faint), upper.moved(point(0.0, t::STEP_LINE * k)))?;
        y += t::STEP * k;
    }
    if !look.pin.is_empty() {
        c.group(Group { opacity: places.pin_seen, ..Default::default() }, |c| pin(c, screen, places.pin.y, k, &look.pin, words, colors))?;
    }

    if look.fails() { trouble(c, phone, k, &look.trouble, words, colors) } else { connections(c, &places, k, look, words, colors) }
}

/// Why nothing can be connected at all.
fn trouble(c: &Canvas, phone: &Phone, k: f32, why: &str, words: &Words, colors: &Colors) -> Result<()> {
    let (screen, unit) = (phone.screen, phone.unit);
    let style = t::TROUBLE.at(k, colors.faint);
    let width = c.letters.measure(words.no_service, &style, f32::MAX)?.x;
    let line = rect(screen.center().x - width / 2.0 + t::TROUBLE_LEFT * k, screen.bottom() - t::TROUBLE_UP * unit, width + 1.0, t::TROUBLE_HIGH * k);
    c.text(words.no_service, &style, line)?;
    c.dot(point(line.x - t::TROUBLE_DOT_BEFORE * k, line.center().y), t::TROUBLE_DOT * k, LOST)?;
    let reason = rect(screen.x + t::REASON_SIDE * unit, line.bottom() + t::REASON_DOWN * k, screen.w - 2.0 * t::REASON_SIDE * unit, t::REASON_HIGH * k);
    c.text(why, &t::REASON.at(k, colors.faint).centered().wrapped(), reason)
}

/// Two lines that say how far each connection is, as in a list of iOS.
fn connections(c: &Canvas, places: &Places, k: f32, look: &Look, words: &Words, colors: &Colors) -> Result<()> {
    let shape = rounded(places.panel, t::PANEL_CORNER * k);
    let shadow = t::PANEL_SHADOW;
    c.blurred(shadow.blur * k, |c| c.fill(&rounded(places.panel.moved(point(0.0, shadow.down * k)), t::PANEL_CORNER * k), BLACK.alpha(shadow.dark)))?;
    c.group(Group { clip: Some(&shape), ..Default::default() }, |c| {
        c.fill(&shape, colors.tile.alpha(t::PANEL))?;
        for ((i, press), at) in [Press::Control, Press::Picture].into_iter().enumerate().zip(places.rows) {
            if look.hover == Some(press) {
                c.fill(&rounded(at, 0.0), colors.ink.alpha(t::HOVER))?;
            }
            let icon: icons::Icon = if i == 0 { icons::touch } else { icons::mirroring };
            icon(c, point(at.x + t::ICON_AT * k, at.y + HIGH / 2.0 * k), t::ICON * k, colors.ink.alpha(t::ICON_INK))?;
            connection(c, &look.rows[i], words.connections[i], at, k, look, words, colors)?;
        }
        let between = places.rows[1];
        let line = Path::from(between.x + LEFT * k, between.y).to(between.right(), between.y);
        c.stroke(&line, k.max(1.0), colors.ink.alpha(t::PANEL_LINE))
    })?;
    if look.help > 0.0 {
        let color = if look.hover == Some(Press::Help) { colors.ink } else { colors.faint };
        let style = t::LINK.at(k, color.alpha(look.help)).centered();
        let wide = c.letters.measure(words.not_listed, &style, f32::MAX)?.x;
        c.text(words.not_listed, &style, places.help)?;
        let end = point(places.help.center().x + wide / 2.0 + t::LINK_CHEVRON_AFTER * k, places.help.center().y + t::LINK_CHEVRON_DOWN * k);
        icons::chevron(c, end, t::LINK_CHEVRON * k, 0.0, color.alpha(look.help))?;
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn connection(c: &Canvas, row: &Row, (what, through): (&str, &str), at: Rect, k: f32, look: &Look, words: &Words, colors: &Colors) -> Result<()> {
    let (left, high) = (at.x + LEFT * k, HIGH * k);
    let bold = t::WHAT.at(k, colors.ink);
    let plain = t::THROUGH.at(k, colors.faint);
    let wide = c.letters.measure(what, &bold, f32::MAX)?.x + 1.0;
    c.text(what, &bold, rect(left, at.y, wide, high))?;
    c.text(&format!("· {through}"), &plain, rect(left + wide + t::THROUGH_AFTER * k, at.y, t::THROUGH_WIDE * k, high))?;
    if row.step == Step::Offers {
        let style = t::CONNECT.at(k, WHITE).centered();
        let wide = c.letters.measure(words.connect, &style, f32::MAX)?.x + t::CONNECT_AROUND * k;
        let button = rect(at.right() - t::CONNECT_RIGHT * k - wide, at.y + t::CONNECT_TOP * k, wide, t::CONNECT_HIGH * k);
        let light = if look.hover == Some(Press::Picture) { t::CONNECT_LIGHT } else { 0.0 };
        let [top, bottom] = BLUE.map(|color| color.mix(WHITE, light));
        c.gradient(&rounded(button, button.h / 2.0), (point(at.x, button.y), top), (point(at.x, button.bottom()), bottom))?;
        c.text(words.connect, &style, button)?;
    } else {
        state(c, row, at, k, look.pulse, words, colors)?;
    }
    if row.open > 0.0 {
        let color = colors.ink.alpha(t::ADVICE_INK * row.open);
        c.text(&row.advice, &small(k, color), rect(left, at.y + high - t::ADVICE_UP * k, at.w - (LEFT + RIGHT) * k, row.high))?;
    }
    Ok(())
}

/// At the end of a line the state in words, with a sign on each side of them at most.
fn state(c: &Canvas, row: &Row, at: Rect, k: f32, pulse: f32, words: &Words, colors: &Colors) -> Result<()> {
    let high = HIGH * k;
    let style = t::STATE.at(k, colors.faint);
    let text = match row.step {
        Step::Starts => words.starts,
        Step::Waits | Step::Offers => words.waits,
        Step::Connects => words.connects,
        Step::Locked => words.is_locked,
        Step::Done => words.is_connected,
    };
    let wide = c.letters.measure(text, &style, f32::MAX)?.x + 1.0;
    let sign = point(at.right() - t::SIGN_AT * k, at.y + high / 2.0);
    let signed = matches!(row.step, Step::Waits | Step::Locked | Step::Done);
    let end = if signed { sign.x - t::SIGN_BEFORE * k } else { at.right() - RIGHT * k };
    let place = rect(end - wide, at.y, wide, high);
    c.text(text, &style, place)?;
    match row.step {
        Step::Done => icons::check(c, sign, t::CHECK * k, READY.mix(colors.ink, t::CHECK_INK))?,
        Step::Locked => icons::lock(c, sign, t::LOCK * k, colors.faint)?,
        _ => c.dot(point(place.x - t::DOT_BEFORE * k, sign.y), t::DOT * k, WORKING.alpha(pulse))?,
    }
    if row.step == Step::Waits {
        icons::chevron(c, sign, t::CHEVRON * k, row.open, colors.faint)?;
    }
    Ok(())
}

/// The same symbols that the person will look for on the iPhone.
fn step(c: &Canvas, i: usize, tile: Rect, k: f32, colors: &Colors) -> Result<()> {
    let (shape, shadow) = (rounded(tile, t::TILE_CORNER * k), t::TILE_SHADOW);
    c.blurred(shadow.blur * k, |c| c.fill(&rounded(tile.moved(point(0.0, shadow.down * k)), t::TILE_CORNER * k), BLACK.alpha(shadow.dark)))?;
    let at = tile.center();
    match i {
        0 => {
            c.fill(&shape, t::SWITCHES)?;
            icons::switches(c, at, t::SWITCHES_SIZE * k, WHITE)
        }
        1 => {
            c.fill(&shape, t::MIRRORING)?;
            icons::mirroring(c, at, t::MIRRORING_SIZE * k, WHITE)
        }
        _ => {
            c.fill(&shape, colors.tile)?;
            icons::mark(c, at, t::TILE_MARK * k, colors.mark)
        }
    }
}

fn pin(c: &Canvas, screen: Rect, y: f32, k: f32, digits: &str, words: &Words, colors: &Colors) -> Result<()> {
    let middle = screen.center().x;
    let label = rect(screen.x, y, screen.w, t::PIN_TEXT_HIGH * k);
    c.text(words.pin, &t::PIN_TEXT.at(k, colors.faint).centered(), label)?;
    let count = digits.len() as f32;
    let (wide, gap) = (t::DIGIT_WIDE * k, t::DIGIT_GAP * k);
    let fits = ((screen.w * t::PIN_MOST) / (count * (wide + gap))).min(1.0);
    let (wide, gap, high) = (wide * fits, gap * fits, t::DIGIT_HIGH * k * fits);
    let (mut x, shadow) = (middle - (count * (wide + gap) - gap) / 2.0, t::DIGIT_SHADOW);
    for digit in digits.split_inclusive(|_| true) {
        let field = rect(x, label.bottom() + t::PIN_AFTER * k, wide, high);
        c.blurred(shadow.blur * k, |c| c.fill(&rounded(field.moved(point(0.0, shadow.down * k)), t::DIGIT_CORNER * k), BLACK.alpha(shadow.dark)))?;
        c.fill(&rounded(field, t::DIGIT_CORNER * k), colors.tile)?;
        c.text(digit, &t::DIGIT.at(k * fits, colors.ink).centered(), field)?;
        x += wide + gap;
    }
    Ok(())
}

/// The iPhone is locked: its last picture out of focus, and what to do. `text` is the scaling of the letters, 0 where
/// there is no room for them.
pub fn locked(canvas: &Canvas, phone: &Phone, picture: &Picture, words: &Words, text: f32, there: f32) -> Result<()> {
    let screen = phone.screen;
    let cut = rounded(screen, phone.corner());
    canvas.group(Group { opacity: there, clip: Some(&cut), ..Default::default() }, |c| {
        let beyond = Rect::around(screen.center(), screen.w * t::LOCKED_BEYOND, screen.h * t::LOCKED_BEYOND);
        c.blurred(t::LOCKED_BLUR * phone.unit, |c| {
            picture.stretch(c, beyond);
            Ok(())
        })?;
        c.fill(&cut, t::LOCKED_DIM)?;
        let middle = screen.center();
        if text <= 0.0 {
            return icons::lock(c, middle, screen.w * t::LOCKED_ICON_SMALL, t::LOCKED_INK);
        }
        icons::lock(c, point(middle.x, middle.y - t::LOCKED_ICON_UP * text), t::LOCKED_ICON * text, t::LOCKED_INK)?;
        let line = |[y, h]: [f32; 2]| rect(screen.x + t::LOCKED_SIDE * text, middle.y + y * text, screen.w - 2.0 * t::LOCKED_SIDE * text, h * text);
        c.text(words.locked.0, &t::LOCKED_TITLE.at(text, t::LOCKED_INK).centered(), line(t::LOCKED_TITLE_AT))?;
        c.text(words.locked.1, &t::LOCKED_TEXT.at(text, t::LOCKED_INK.alpha(t::LOCKED_TEXT_INK)).centered().wrapped(), line(t::LOCKED_TEXT_AT))
    })
}
