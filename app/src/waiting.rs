// SPDX-License-Identifier: FSL-1.1-MIT
//! What stands in place of the iPhone while there is no picture: one page that says the one thing to do now, with a
//! drawing of it, or with the code if the iPhone asks for one. And the notice that the iPhone is locked.

use windows::core::Result;

use crate::bar::{self, Button};
use crate::canvas::{Canvas, Group};
use crate::geometry::{Rect, corners, point, rect, rounded};
use crate::icons;
use crate::phone::{Phone, Picture};
use crate::text::{Font, Lettering};
use crate::theme::waiting::{self as t, corner as d};
use crate::theme::{BLACK, Surface, WHITE, phone as body, ui as blocks};
use crate::ui::{Rank, State, Ui};
use crate::words::Words;

/// The buttons that every window has. Here they can always be seen: a page without them would not look like a window.
pub const WINDOW: [Button; 3] = [Button::Minimize, Button::Large, Button::Close];

/// What can be pressed here.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Press {
    /// Starts the mirroring from the PC.
    Connect,
    Help,
    Window(Button),
}

/// What is above the words.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sign {
    /// Where to tap on the iPhone.
    Corner,
    /// The code that the iPhone asks for.
    Code,
    Locked,
    /// MirrorHand itself does not run.
    Broken,
}

/// What the page says.
#[derive(Clone, Debug, PartialEq)]
pub struct Page {
    pub sign: Sign,
    pub title: &'static str,
    pub text: &'static str,
    /// Smaller, below the text: why something did not work, or what else to look at.
    pub hint: String,
    /// The code stands below the text: the iPhone may ask for it.
    pub code: bool,
    /// The one main thing to press, if the person does not have to do it on the iPhone.
    pub button: Option<&'static str>,
    /// What is going on meanwhile, with a wheel that turns.
    pub state: Option<&'static str>,
    pub help: bool,
}

/// Two equal looks give the same pixels.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub surface: Surface,
    pub page: Page,
    pub code: String,
    /// Text does not get smaller than this, however small the phone is.
    pub least: f32,
    /// The mini window has only room for a sign. A window as large as it can be has another button.
    pub small: bool,
    pub large: bool,
    /// How much of the hint and of a page that has just changed is there, and how far the wheel has turned, if there still is one.
    pub hint: f32,
    pub there: f32,
    pub turn: Option<f32>,
    pub hover: Option<Press>,
    pub pressed: Option<Press>,
    pub focus: Option<Press>,
}

/// Where everything lies.
#[derive(Clone, Copy, Debug)]
pub struct Places {
    /// How large one unit of the words is, in pixels.
    k: f32,
    pub art: Rect,
    /// Room for the title, the text and the hint.
    pub words: Rect,
    /// The line that says what is going on. A button takes its place.
    pub state: Rect,
    pub button: Rect,
    pub help: Rect,
    pub window: [Rect; 3],
}

impl Places {
    /// `code`: it stands below the text.
    pub fn new(phone: &Phone, least: f32, code: bool) -> Places {
        let (screen, u) = (phone.screen, phone.unit);
        let k = u.max(least).min(u * t::MOST_TEXT);
        let middle = screen.center().x;
        let row = |up: f32, wide: f32, high: f32| Rect::around(point(middle, screen.bottom() - up * u), wide * k, high * k);
        let state = rect(screen.x, 0.0, screen.w, t::STATE_HIGH * k).moved(point(0.0, screen.bottom() - t::STATE_UP * u - t::STATE_HIGH * k / 2.0));
        let button = row(t::STATE_UP, t::BUTTON[0], t::BUTTON[1]);
        // The words have their room on every screen. What is left is for the drawing.
        let words = (t::WORDS + if code { t::CODE } else { 0.0 }) * k;
        let (top, after) = (screen.y + t::TOP * u, t::ART_AFTER * k);
        let room = button.y - top - words - after;
        let high = room.clamp(0.0, t::ART[1] * u);
        let wide = high * t::ART[0] / t::ART[1];
        let art = rect(middle - wide / 2.0, top + (room - high).max(0.0) * t::HIGHER, wide, high).rounded();
        let window = [2.0, 1.0, 0.0].map(|i| {
            let at = point(screen.right() - (t::WINDOW_RIGHT + t::WINDOW_NEXT * i) * k, screen.y + t::WINDOW_DOWN * k);
            Rect::around(at, t::WINDOW_NEXT * k, t::WINDOW_NEXT * k)
        });
        let words = rect(screen.x + t::SIDE * u, art.bottom() + after, screen.w - 2.0 * t::SIDE * u, words);
        Places { k, art, words, state, button, help: row(t::LINK_UP, t::LINK[0], t::LINK[1]), window }
    }
}

impl Look {
    fn state(&self, press: Press) -> State {
        let on = |what: Option<Press>| what == Some(press);
        State { focus: on(self.focus), ..State::new(on(self.hover), on(self.pressed)) }
    }

    /// Where the text is, and below it the code and the hint.
    pub fn lines(&self, letters: &Lettering, places: &Places) -> Result<[Rect; 3]> {
        let (room, k) = (places.words, places.k);
        let high = |text: &str, font: Font| letters.measure(text, &font.at(k, BLACK).centered().wrapped(), room.w).map(|size| size.y.ceil());
        let text = rect(room.x, room.y + (t::TITLE_HIGH + t::TEXT_DOWN) * k, room.w, high(self.page.text, t::TEXT)?);
        let code = rect(room.x, text.bottom(), room.w, if self.page.code { t::CODE * k } else { 0.0 });
        Ok([text, code, rect(room.x, code.bottom() + t::HINT_DOWN * k, room.w, high(&self.page.hint, t::HINT)?)])
    }
}

pub fn draw(canvas: &Canvas, phone: &Phone, look: &Look, words: &Words) -> Result<()> {
    let cut = rounded(phone.screen, phone.corner());
    canvas.group(Group { clip: Some(&cut), ..Default::default() }, |c| {
        c.fill(&cut, look.surface.page[0])?;
        if look.small { alone(c, phone, look) } else { page(c, phone, look, words) }
    })
}

/// In the mini window: the code if there is one, or the logo.
fn alone(c: &Canvas, phone: &Phone, look: &Look) -> Result<()> {
    let screen = phone.screen;
    if look.page.code || look.page.sign == Sign::Code {
        return code(c, screen, screen.w / body::SCREEN, look);
    }
    icons::mark(c, screen.center(), screen.w * t::SIGN_SMALL, look.surface.mark)
}

fn page(c: &Canvas, phone: &Phone, look: &Look, words: &Words) -> Result<()> {
    let (page, places) = (&look.page, Places::new(phone, look.least, look.page.code));
    let k = places.k;
    let ui = Ui { canvas: c, colors: &look.surface, k };
    for (button, at) in WINDOW.into_iter().zip(places.window) {
        let state = look.state(Press::Window(button));
        bar::button(c, button, look.large, at, k, &look.surface, state.hover, state.pressed)?;
        ui.focus(at, blocks::LIT_CORNER * k, state)?;
    }
    c.group(Group { opacity: look.there, ..Default::default() }, |c| {
        match page.sign {
            Sign::Corner => corner(c, places.art, &look.surface)?,
            Sign::Code => code(c, places.art, k, look)?,
            Sign::Locked => icons::lock(c, places.art.center(), t::SIGN * k, look.surface.faint)?,
            Sign::Broken => icons::mark(c, places.art.center(), t::SIGN * k, look.surface.mark)?,
        }
        let title = rect(phone.screen.x, places.words.y, phone.screen.w, t::TITLE_HIGH * k);
        let wide = c.letters.measure(page.title, &ui.style(t::TITLE), f32::MAX)?.x;
        let fits = ((title.w - 2.0 * t::TITLE_SIDE * phone.unit) / wide.max(1.0)).min(1.0);
        c.text(page.title, &t::TITLE.at(k * fits, look.surface.ink).centered(), title)?;
        let [text, digits, hint] = look.lines(&c.letters, &places)?;
        c.text(page.text, &ui.style(t::TEXT).centered().wrapped(), text)?;
        if page.code {
            let line = rect(digits.x, digits.y + t::CODE_DOWN * k, digits.w, t::CODE_LINE * k);
            c.text(words.asks_code, &ui.faint(t::HINT).centered(), Rect { h: line.h - 4.0 * k, ..line })?;
            code(c, rect(digits.x, line.bottom(), digits.w, t::CODE_HIGH * k), k, look)?;
        }
        c.text(&page.hint, &t::HINT.at(k, look.surface.faint.alpha(look.hint)).centered().wrapped(), hint)
    })?;
    if let Some(text) = page.button {
        ui.button(places.button, Rank::Main, text, None, look.state(Press::Connect))?;
    } else if let Some(text) = page.state {
        let style = ui.faint(t::STATE);
        let wheel = if look.turn.is_some() { (t::WHEEL + t::WHEEL_AFTER) * k } else { 0.0 };
        let wide = c.letters.measure(text, &style, f32::MAX)?.x.ceil();
        let left = places.state.center().x - (wheel + wide) / 2.0;
        if let Some(turn) = look.turn {
            ui.wheel(point(left + t::WHEEL / 2.0 * k, places.state.center().y), t::WHEEL * k, turn)?;
        }
        c.text(text, &style, rect(left + wheel, places.state.y, wide + 1.0, places.state.h))?;
    }
    if page.help { ui.button(places.help, Rank::Link, words.help, None, look.state(Press::Help)) } else { Ok(()) }
}

/// The upper right corner of an iPhone with its Control Center open: the round button there is the one to tap.
fn corner(c: &Canvas, at: Rect, surface: &Surface) -> Result<()> {
    let s = at.w / t::ART[0];
    let spot = |[x, y]: [f32; 2]| point(at.x + x * s, at.y + y * s);
    let place = |[x, y, w, h]: [f32; 4]| rect(at.x + x * s, at.y + y * s, w * s, h * s);
    let (wide, high) = (t::ART[0], t::ART[1]);
    c.group(Group { clip: Some(&rounded(at, 0.0)), ..Default::default() }, |c| {
        // It goes on beyond the drawing on the left and at the bottom.
        let case = place([-wide, 0.0, 2.0 * wide, 2.0 * high]);
        let round = |inner: f32| [0.0, (d::CASE_ROUND - inner) * s, 0.0, 0.0];
        c.fill(&corners(case, round(0.0)), d::CASE)?;
        let line = s.max(1.0);
        let (top, end) = (point(0.0, at.y), point(0.0, at.bottom()));
        c.stroke_gradient(&corners(case.inset(line / 2.0), round(0.5)), line, (top, d::CASE_EDGE[0]), (end, d::CASE_EDGE[1]))?;
        c.gradient(&corners(case.inset(d::FRAME * s), round(d::FRAME)), (top, d::SCREEN[0]), (end, d::SCREEN[1]))?;
        icons::signal(c, spot(d::SIGNAL), d::SIGNS * s, WHITE)?;
        icons::battery(c, spot(d::BATTERY), d::SIGNS * s, WHITE)?;
        c.fill(&rounded(place(d::REST), d::SLIDER_ROUND * s), d::REST_COLOR)?;

        // What fades on the left lies behind the button: that one is what the person looks for.
        let ground = surface.page[0];
        let clear = ground.alpha(0.0);
        c.gradient(&rounded(at, 0.0), (point(at.x, 0.0), ground), (point(at.x + d::FADES_LEFT * s, 0.0), clear))?;
        let (button, shadow) = (spot(d::BUTTON), d::BUTTON_SHADOW);
        let radius = d::BUTTON_SIZE / 2.0 * s;
        c.blurred(shadow.blur * s, |c| c.dot(button + point(0.0, shadow.down * s), radius, BLACK.alpha(shadow.dark)))?;
        c.dot(button, radius, d::BUTTON_COLOR)?;
        icons::mirroring(c, button, d::BUTTON_SIGN * s, d::BUTTON_INK)?;

        let [w, y, h] = d::SLIDER;
        for ((x, filled), sign) in d::SLIDERS.into_iter().zip([icons::sun as icons::Icon, icons::speaker]) {
            let slider = place([x, y, w, h]);
            let shape = rounded(slider, d::SLIDER_ROUND * s);
            c.fill(&shape, d::SLIDER_GROUND)?;
            let below = slider.moved(point(0.0, slider.h * (1.0 - filled)));
            c.group(Group { clip: Some(&shape), ..Default::default() }, |c| c.fill(&rounded(below, 0.0), d::SLIDER_FILL))?;
            sign(c, point(slider.center().x, slider.bottom() - d::SLIDER_SIGN_UP * s), d::SLIDER_SIGN * s, d::SLIDER_INK)?;
        }
        c.gradient(&rounded(at, 0.0), (point(0.0, at.bottom() - 2.0), ground), (point(0.0, at.bottom() - d::FADES_DOWN * s), clear))
    })
}

/// Large enough to be read from the iPhone in the hand.
fn code(c: &Canvas, at: Rect, k: f32, look: &Look) -> Result<()> {
    let count = look.code.len() as f32;
    let [wide, high] = t::DIGIT_SIZE;
    let all = count * (wide + t::DIGIT_GAP) - t::DIGIT_GAP;
    let k = k.min(at.w.max(1.0) / all).min(at.h.max(1.0) / high);
    let mut field = rect(at.center().x - all / 2.0 * k, at.center().y - high / 2.0 * k, wide * k, high * k);
    for digit in look.code.split_inclusive(|_| true) {
        let shape = rounded(field, t::DIGIT_CORNER * k);
        c.fill(&shape, look.surface.grey)?;
        c.text(digit, &t::DIGIT.at(k, look.surface.ink).centered(), field)?;
        field = field.moved(point((wide + t::DIGIT_GAP) * k, 0.0));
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
