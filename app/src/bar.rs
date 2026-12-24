// SPDX-License-Identifier: FSL-1.1-MIT
//! The bar above the phone: name on the left, then keyboard, home, app switcher and «…» for the iPhone, and at the right
//! end the three buttons that every window of Windows has, in their usual order.

use windows::core::Result;

use crate::canvas::{Canvas, Color};
use crate::geometry::{Point, Rect, point, rect, rounded};
use crate::icons;
use crate::theme::Surface;
use crate::theme::bar as t;
use crate::words::NAME;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Button {
    Keyboard,
    Home,
    Apps,
    More,
    Minimize,
    /// As large as the monitor allows, and back.
    Large,
    Close,
}

/// How many there are, with the hidden one.
pub const COUNT: usize = 7;

/// Which key opens the iPhone's own keyboard has not been measured yet. Until then its button stays away.
const KEYBOARD: bool = false;
pub const BUTTONS: &[Button] = {
    const ALL: &[Button] = &[Button::Keyboard, Button::Home, Button::Apps, Button::More, Button::Minimize, Button::Large, Button::Close];
    if KEYBOARD { ALL } else { ALL.split_at(1).1 }
};

/// The bar next to a small phone is wider than the phone: its buttons need this much.
const NARROWEST: f32 = 2.0 * t::END + 3.0 * t::WINDOW + t::GROUPS + 3.0 * t::REACH;

/// Where everything in the bar lies. `scale` is the monitor's scaling: the bar stays readable next to a small phone.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Bar {
    pub body: Rect,
    pub scale: f32,
}

impl Bar {
    pub fn width(phone: f32, scale: f32) -> f32 {
        (phone - 2.0 * t::NARROWER * scale).min(t::WIDEST * scale).max(NARROWEST * scale).round()
    }

    pub fn new(origin: Point, width: f32, scale: f32) -> Bar {
        Bar { body: rect(origin.x, origin.y, width, (t::HEIGHT * scale).round()), scale }
    }

    /// The area that reacts, larger than what is highlighted.
    pub fn area(&self, button: Button) -> Rect {
        let before = |last: Button| last as usize as f32 - button as usize as f32;
        let (after, wide) = if button as usize > Button::More as usize {
            (t::END + t::WINDOW * before(Button::Close), t::WINDOW)
        } else {
            (t::END + 3.0 * t::WINDOW + t::GROUPS + t::REACH * before(Button::More), t::REACH)
        };
        let center = point(self.body.right() - (after + wide / 2.0) * self.scale, self.body.center().y);
        Rect::around(center, wide * self.scale, t::REACH * self.scale)
    }

    pub fn hit(&self, at: Point) -> Option<Button> {
        BUTTONS.iter().copied().find(|b| self.area(*b).contains(at))
    }
}

/// How strongly each button is highlighted (0 to 1), which one is pressed, and whether the phone is as large as it can be.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Lit {
    pub glow: [f32; COUNT],
    pub pressed: Option<Button>,
    pub large: bool,
}

pub fn draw(canvas: &Canvas, bar: &Bar, surface: &Surface, glass: bool, lit: Lit) -> Result<()> {
    let Bar { body, scale: s } = *bar;
    let shape = rounded(body, t::CORNER * s);
    let (top, bottom) = (point(0.0, body.y), point(0.0, body.bottom()));
    if glass {
        canvas.gradient(&shape, (top, surface.glass[0]), (bottom, surface.glass[1]))?;
    } else {
        canvas.fill(&shape, surface.solid)?;
    }
    let line = s.max(1.0);
    let rim = rounded(body.inset(line / 2.0), t::CORNER * s - line / 2.0);
    canvas.stroke_gradient(&rim, line, (top, surface.rim[0]), (bottom, surface.rim[1]))?;

    let middle = body.center().y;
    let room = bar.area(BUTTONS[0]).x;
    if room >= body.x + t::MARK_ROOM * s {
        icons::mark(canvas, point(body.x + t::MARK_AT * s, middle), t::MARK * s, surface.mark)?;
    }
    let name = t::NAME.at(s, surface.ink);
    let left = body.x + t::NAME_AT * s;
    if canvas.letters.measure(NAME, &name, f32::MAX)?.x <= room - left {
        canvas.text(NAME, &name, rect(left, body.y, room - left, body.h))?;
    }
    for &button in BUTTONS {
        let (glow, area) = (lit.glow[button as usize], bar.area(button));
        let [hover, pressed] = if button == Button::Close { surface.close } else { [surface.hover, surface.pressed] };
        let color = if lit.pressed == Some(button) { pressed } else { hover.alpha(glow) };
        if color.a > 0.0 {
            let place = Rect::around(area.center(), area.w.min(area.h) - t::LIGHT_SMALLER * s, area.h - t::LIGHT_SMALLER * s);
            canvas.fill(&rounded(place, t::LIGHT_CORNER * s), color)?;
        }
        let on_red = if lit.pressed == Some(button) { 1.0 } else { glow };
        let ink = if button == Button::Close { surface.ink.mix(surface.on_close, on_red) } else { surface.ink };
        icon(canvas, button, lit.large, area.center(), s, ink)?;
    }
    Ok(())
}

fn icon(canvas: &Canvas, button: Button, large: bool, at: Point, s: f32, ink: Color) -> Result<()> {
    match button {
        Button::Keyboard => icons::keyboard(canvas, at, t::KEYBOARD * s, ink),
        Button::Home => icons::home(canvas, at, t::HOME * s, ink),
        Button::Apps => icons::cards(canvas, at, t::APPS * s, ink),
        Button::More => icons::dots(canvas, at, t::MORE * s, ink),
        Button::Minimize => icons::minimize(canvas, at, t::TITLE * s, ink),
        Button::Large if large => icons::restore(canvas, at, t::TITLE * s, ink),
        Button::Large => icons::maximize(canvas, at, t::TITLE * s, ink),
        Button::Close => icons::close(canvas, at, t::TITLE * s, ink),
    }
}

/// The shadow the bar throws; it lies in the shadow window, below the glass.
pub fn shadow(canvas: &Canvas, bar: &Bar, surface: &Surface, strength: f32) -> Result<()> {
    let s = bar.scale;
    let shape = rounded(bar.body.moved(point(0.0, t::SHADOW.down * s)), t::CORNER * s);
    canvas.blurred(t::SHADOW.blur * s, |c| c.fill(&shape, surface.shadow.alpha(t::SHADOW.dark * strength)))
}
