// SPDX-License-Identifier: FSL-1.1-MIT
//! The bar above the phone, exactly as wide as the phone: on the left what belongs to the iPhone, on the right the three
//! buttons that every window of Windows has, in their usual order. It comes out from behind the phone when it is needed.

use windows::core::Result;

use crate::canvas::{Canvas, Color};
use crate::geometry::{Point, Rect, corners, point, rect, rounded};
use crate::icons;
use crate::phone::Phone;
use crate::theme::bar as t;
use crate::theme::{Surface, WORKING};
use crate::ui::Ui;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Button {
    /// The logo opens the main window.
    Main,
    Home,
    Apps,
    /// The conversation with the AI beside the phone.
    Chat,
    Minimize,
    /// As large as the monitor allows, and back.
    Large,
    Close,
}

pub const BUTTONS: [Button; COUNT] = [Button::Main, Button::Home, Button::Apps, Button::Chat, Button::Minimize, Button::Large, Button::Close];
pub const COUNT: usize = 7;

/// Where everything in the bar lies.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Bar {
    /// The part above the phone.
    pub body: Rect,
    /// How large one unit is, in pixels: the scaling of the monitor, or less next to a small phone.
    pub k: f32,
    corner: f32,
    behind: f32,
}

impl Bar {
    /// `scale`: that of the monitor. `out`: how much of it has come out from behind the phone, from 0 to 1.
    pub fn new(phone: &Phone, scale: f32, out: f32) -> Bar {
        let (b, k) = (phone.screen, scale.min(phone.screen.w / t::FITS));
        let high = (t::HEIGHT * k).round();
        let down = (high * (1.0 - out)).round();
        Bar { body: rect(b.x, b.y - high + down, b.w, high), k, corner: (t::CORNER * phone.unit).min(high), behind: phone.corner().ceil() }
    }

    /// All of it, with the part behind the phone.
    pub fn whole(&self) -> Rect {
        Rect { h: self.body.h + self.behind, ..self.body }
    }

    pub fn moved(self, by: Point) -> Bar {
        Bar { body: self.body.moved(by), ..self }
    }

    pub fn corners(&self) -> [f32; 4] {
        [self.corner, self.corner, 0.0, 0.0]
    }

    /// The area that reacts, larger than what is highlighted.
    pub fn area(&self, button: Button) -> Rect {
        let i = button as usize as f32;
        let x = if button as usize <= Button::Chat as usize {
            self.body.x + (t::LEFT + t::NEXT * i) * self.k
        } else {
            self.body.right() - (t::RIGHT + t::NEXT * (Button::Close as usize as f32 - i)) * self.k
        };
        Rect::around(point(x, self.body.center().y), t::NEXT * self.k, self.body.h)
    }

    pub fn hit(&self, at: Point) -> Option<Button> {
        BUTTONS.into_iter().find(|b| self.area(*b).contains(at))
    }
}

/// How strongly each button is highlighted (0 to 1), which one is pressed, whether the phone is as large as it can be,
/// and whether the chat is open.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Lit {
    pub glow: [f32; COUNT],
    pub pressed: Option<Button>,
    pub large: bool,
    pub chat: bool,
}

pub fn draw(canvas: &Canvas, bar: &Bar, surface: &Surface, glass: bool, lit: Lit) -> Result<()> {
    let k = bar.k;
    Ui { canvas, colors: surface, k }.pane(bar.whole(), bar.corners(), glass)?;
    BUTTONS.into_iter().try_for_each(|b| {
        button(canvas, b, if b == Button::Chat { lit.chat } else { lit.large }, bar.area(b), k, surface, lit.glow[b as usize], lit.pressed == Some(b))
    })
}

/// One of them, wherever it is. `large`: for the chat button, whether the chat is open. `glow`: how strongly it is highlighted, from 0 to 1.
#[allow(clippy::too_many_arguments)]
pub fn button(canvas: &Canvas, button: Button, large: bool, area: Rect, k: f32, surface: &Surface, glow: f32, held: bool) -> Result<()> {
    let [hover, pressed] = if button == Button::Close { surface.close } else { [surface.hover, surface.pressed] };
    let color = if held { pressed } else { hover.alpha(glow) };
    if color.a > 0.0 {
        canvas.fill(&rounded(Rect::around(area.center(), t::LIGHT * k, t::LIGHT * k), t::LIGHT_CORNER * k), color)?;
    }
    let on_red = if held { 1.0 } else { glow };
    let ink = if button == Button::Close { surface.ink.mix(surface.on_close, on_red) } else { surface.ink };
    icon(canvas, button, large, area.center(), k, ink, surface)
}

fn icon(canvas: &Canvas, button: Button, large: bool, at: Point, k: f32, ink: Color, surface: &Surface) -> Result<()> {
    match button {
        Button::Main => icons::mark(canvas, at, t::MARK * k, surface.mark),
        Button::Home => icons::grid(canvas, at, t::HOME * k, ink),
        Button::Apps => icons::sheets(canvas, at, t::APPS * k, ink),
        Button::Chat => icons::bubble(canvas, at, t::CHAT * k, if large { WORKING } else { ink }),
        Button::Minimize => icons::minimize(canvas, at, t::TITLE * k, ink),
        Button::Large if large => icons::restore(canvas, at, t::TITLE * k, ink),
        Button::Large => icons::maximize(canvas, at, t::TITLE * k, ink),
        Button::Close => icons::close(canvas, at, t::TITLE * k, ink),
    }
}

/// The shadow that something beside the phone throws; it lies in the shadow window, below the glass.
pub fn shadow(canvas: &Canvas, at: Rect, round: [f32; 4], k: f32, surface: &Surface, dark: crate::theme::Shadow) -> Result<()> {
    let shape = corners(at.moved(point(0.0, dark.down * k)), round);
    canvas.blurred(dark.blur * k, |c| c.fill(&shape, surface.shadow.alpha(dark.dark)))
}
