// SPDX-License-Identifier: FSL-1.1-MIT
//! What the windows show, as plain values, and how they are drawn. A window is drawn again only when its look differs
//! from the one before, so a picture that stands still costs nothing.

use windows::core::Result;

use super::exchange::Flying;
use super::{App, Choice, Env};
use crate::anim::{Fade, Time};
use crate::arrival;
use crate::bar::{self, BUTTONS, Bar, Button};
use crate::canvas::{Canvas, Group};
use crate::card;
use crate::chat;
use crate::drawer;
use crate::geometry::{Path, Point, Rect, corners, point, rect, rounded};
use crate::menu::{self, Menu};
use crate::phone::{self, Phone, Picture};
use crate::theme::{self, BLACK, Surface, WORKING, files, motion};
use crate::touch::Spot;
use crate::waiting;
use crate::words::Language;

/// The windows, from back to front.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Kind {
    Shadow,
    /// All of the phone while it changes its size, on one surface that does not move.
    Stage,
    /// These two come out from behind the phone.
    Drawer,
    Bar,
    Phone,
    /// The conversation beside the phone. In front of it, for a monitor that has no room for both.
    Chat,
    Menu,
    /// Shadows of the cards above the clock.
    Floor,
    /// What has come from the iPhone.
    Arrival,
    Card,
    /// The menu of the symbol next to the clock.
    Popup,
}

impl Kind {
    /// The blurred desktop shines through this one.
    pub fn is_glass(self) -> bool {
        matches!(self, Kind::Drawer | Kind::Bar | Kind::Chat | Kind::Menu | Kind::Arrival | Kind::Card | Kind::Popup)
    }
}

/// What one window shows.
#[derive(Clone, Debug, PartialEq)]
pub enum Look {
    Phone(Box<PhoneLook>),
    Shadow(ShadowLook),
    Drawer(Box<drawer::Look>),
    Bar(BarLook),
    Chat(Box<chat::Look>),
    Menu(MenuLook),
    Floor(FloorLook),
    Arrival(Box<arrival::Look>),
    Card(Box<card::Look>),
}

/// One window: where it is, how much of it is there (0 to 1), and what it shows.
#[derive(Clone, Debug, PartialEq)]
pub struct Sheet {
    pub kind: Kind,
    pub place: Rect,
    pub seen: f32,
    pub look: Look,
    /// The part that takes the mouse, if it is not all of the window. Clicks beside it reach what lies behind.
    pub area: Option<Rect>,
}

/// Something that can be pressed.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Control {
    Bar(Button),
    Drawer(drawer::Press),
    /// On the screen that says how to connect.
    Waiting(waiting::Press),
    Menu(Choice),
    Card(card::Press),
    Chat(chat::Press),
    Arrival(arrival::Press),
}

/// The dot under a touch: there at once, before the iPhone has answered, and it fades when the finger leaves.
#[derive(Clone, Copy, Debug)]
pub struct Dot {
    at: Spot,
    there: Fade,
}

impl Default for Dot {
    fn default() -> Dot {
        Dot { at: Spot::default(), there: Fade::at(0.0) }
    }
}

impl Dot {
    pub fn follow(&mut self, finger: Option<Spot>, now: Time, moves: bool) {
        if let Some(at) = finger {
            self.at = at;
            self.there.aim(1.0, now, if moves { motion::DOT_IN } else { 0.0 });
        } else {
            self.there.aim(0.0, now, if moves { motion::DOT_OUT } else { 0.0 });
        }
    }

    pub fn moves(&self, now: Time) -> bool {
        !self.there.rests(now)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct PhoneLook {
    phone: Phone,
    /// The number of the picture, how much of it has taken over from the waiting screen, and how dark it is.
    picture: u64,
    live: f32,
    /// It is a video in another shape than the screen, and all of it shall be seen.
    film: bool,
    dim: f32,
    /// How much of the notice that the iPhone is locked is there, and the scaling of its letters.
    asleep: f32,
    letters: f32,
    /// What an open question is about, on the picture from 0 to 1, and how much of its frame is there.
    frame: Option<([f32; 4], f32)>,
    /// How much of the blue edge is there while files are held over the phone, and files on their way into the drawer.
    rim: f32,
    flying: Option<(Flying, f32)>,
    mouth: Point,
    /// What the person has drawn around a text.
    picked: Option<[Spot; 2]>,
    flash: f32,
    waiting: Option<waiting::Look>,
    language: Language,
    /// Place, how much of it is there, and whether it leaves.
    dots: [Option<(Spot, f32, bool)>; 2],
    /// Only on the stage: how much of the phone is there at all. The windows at rest leave the shadow to its own.
    stage: Option<f32>,
    /// How much of the orange frame is there. At rest it is in the window of the shadow, so only the stage has it.
    working: f32,
    breath: f32,
}

#[derive(Clone, Debug, PartialEq)]
pub struct ShadowLook {
    phone: Phone,
    surface: Surface,
    /// What has come out from behind the phone.
    beside: Vec<Tab>,
    /// How much of the orange frame is there. This window lies behind all others and takes no click.
    working: f32,
    breath: f32,
}

/// The bar or the drawer: where it is with its corners, how large one unit is, and what shadow it throws.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) struct Tab {
    pub(super) at: Rect,
    pub(super) round: [f32; 4],
    pub(super) k: f32,
    pub(super) shadow: theme::Shadow,
}

#[derive(Clone, Debug, PartialEq)]
pub struct BarLook {
    bar: Bar,
    surface: Surface,
    glass: bool,
    lit: bar::Lit,
}

#[derive(Clone, Debug, PartialEq)]
pub struct MenuLook {
    menu: Menu<Choice>,
    origin: Point,
    surface: Surface,
    glass: bool,
}

impl MenuLook {
    pub fn new(menu: Menu<Choice>, origin: Point, env: &Env) -> MenuLook {
        MenuLook { menu, origin, surface: env.surface, glass: env.glass }
    }
}

/// The shadows of all cards in the corner, with how much of each there is.
#[derive(Clone, Debug, PartialEq)]
pub struct FloorLook {
    pub cards: Vec<(Rect, f32)>,
    pub scale: f32,
    pub surface: Surface,
}

impl App {
    /// Everything there is to see, from back to front.
    pub fn sheets(&self, now: Time) -> Vec<Sheet> {
        let mut all = self.phone_sheets(now);
        all.extend(self.corner_sheets(now));
        all
    }

    fn phone_sheets(&self, now: Time) -> Vec<Sheet> {
        let scene = self.scene(now);
        if !scene.visible {
            return Vec::new();
        }
        let at = |r: Rect| point(r.x, r.y);
        let still = if scene.stage.is_none() { 1.0 } else { 0.0 };
        let sheet = |kind, place, seen, look| Sheet { kind, place, seen, look, area: None };
        let mut all = vec![sheet(Kind::Shadow, scene.shadow, still, Look::Shadow(self.shadow_look(at(scene.shadow), now)))];
        all.extend(scene.stage.map(|place| sheet(Kind::Stage, place, 1.0, Look::Phone(self.phone_look(at(place), true, now).into()))));
        let drawer = scene.drawer.zip(scene.drawer.and_then(|place| self.drawer_look(at(place), now)));
        all.extend(drawer.map(|(place, look)| sheet(Kind::Drawer, place, 1.0, Look::Drawer(look.into()))));
        // It moves with its window. Its corners are not quite those of the phone, so it does not stay there unseen.
        let bar = self.bar_now(now).whole();
        let seen = (scene.bar_seen / theme::bar::THERE).min(1.0);
        all.push(sheet(Kind::Bar, bar, seen, Look::Bar(self.bar_look(at(bar), now))));
        all.push(sheet(Kind::Phone, scene.phone, still, Look::Phone(self.phone_look(at(scene.phone), false, now).into())));
        all.extend(self.chat_sheet(now));
        let menu = scene
            .menu
            .zip(self.menu.clone())
            .map(|(place, menu)| sheet(Kind::Menu, place, scene.menu_seen, Look::Menu(MenuLook::new(menu, at(place), &self.env))));
        all.extend(menu);
        all
    }

    /// Everything that can be pressed now, with its name and its place on the desktop.
    pub fn buttons(&self, now: Time) -> Vec<(Control, String, Rect)> {
        let mut all = Vec::new();
        if self.menu_is_open() {
            all.extend(self.menu.iter().flat_map(Menu::choices).map(|(choice, name, place)| (Control::Menu(choice), name.to_owned(), place)));
        }
        if self.is_live() && !self.small && !self.hidden {
            let bar = self.bar_out(now);
            all.extend(BUTTONS.into_iter().map(|b| (Control::Bar(b), self.name(b).to_owned(), bar.area(b))));
        }
        let body = self.drawer_body(now);
        all.extend(self.drawer.buttons().into_iter().map(|(press, name, place)| (Control::Drawer(press), name, place.moved(point(body.x, body.y)))));
        all.extend(self.waiting_buttons(now).into_iter().map(|(press, name, place)| (Control::Waiting(press), name, place)));
        all.extend(self.chat_buttons(now).into_iter().map(|(press, name, place)| (Control::Chat(press), name, place)));
        all.extend(self.corner_buttons(now).into_iter().map(|(press, name, place)| (Control::Card(press), name, place)));
        all.extend(self.arrival_buttons(now).into_iter().map(|(press, name, place)| (Control::Arrival(press), name.to_owned(), place)));
        all
    }

    pub(super) fn name(&self, button: Button) -> &'static str {
        let words = self.words();
        match button {
            Button::Main => words.open_main,
            Button::Home => words.home,
            Button::Apps => words.apps,
            Button::Chat => words.chat,
            Button::Minimize => words.minimize,
            Button::Large if self.is_large() => words.restore,
            Button::Large => words.maximize,
            Button::Close => words.close,
        }
    }

    /// The phone in a window whose top left corner lies at `origin`. `stage`: with everything around it.
    fn phone_look(&self, origin: Point, stage: bool, now: Time) -> PhoneLook {
        let back = point(-origin.x, -origin.y);
        let live = self.live.value(now);
        let waiting = (live < 1.0).then(|| self.waiting_look(now));
        let phone = self.phone_now(now);
        let (rim, flying) = self.exchange_look(now);
        let dot = |d: &Dot| Some((d.at, d.there.value(now), d.there.target() == 0.0)).filter(|d| d.1 > 0.0);
        PhoneLook {
            phone: phone.moved(back),
            picture: if live > 0.0 { self.pictures } else { 0 },
            live,
            film: self.film_runs(),
            dim: self.dim.value(now),
            asleep: self.asleep.value(now),
            letters: if self.small { 0.0 } else { phone.unit.max(theme::phone::LEAST_TEXT * self.monitor.scale) },
            frame: Some((self.frame, self.framed.value(now))).filter(|f| f.1 > 0.0),
            rim,
            flying,
            mouth: self.drawer_mouth(&phone) + back,
            picked: self.picked(),
            flash: self.flash.value(now),
            waiting,
            language: self.env.language,
            dots: [dot(&self.dots[0]), dot(&self.dots[1])],
            stage: stage.then(|| self.seen.value(now)),
            working: if stage { self.working.value(now) } else { 0.0 },
            breath: if stage { self.breath(now) } else { 0.0 },
        }
    }

    fn shadow_look(&self, origin: Point, now: Time) -> ShadowLook {
        let back = point(-origin.x, -origin.y);
        let bar = self.bar_now(now).moved(back);
        let bar = (self.bar.value(now) > 0.0).then(|| Tab { at: bar.whole(), round: bar.corners(), k: bar.k, shadow: theme::bar::SHADOW });
        let body = self.drawer_body(now);
        let drawer = self.drawer_window(now).and_then(|_| self.drawer.look(point(body.x, body.y) + back, self.env.surface, false, now, false));
        let drawer = drawer.map(|look| {
            let (at, round) = look.shape();
            Tab { at, round, k: self.drawer_fit().k, shadow: theme::drawer::SHADOW }
        });
        ShadowLook {
            phone: self.phone_now(now).moved(back),
            surface: self.env.surface,
            beside: bar.into_iter().chain(drawer).chain(self.chat_tab(back, now)).collect(),
            working: self.working.value(now),
            breath: self.breath(now),
        }
    }

    fn drawer_look(&self, origin: Point, now: Time) -> Option<drawer::Look> {
        let body = self.drawer_body(now);
        self.drawer.look(point(body.x - origin.x, body.y - origin.y), self.env.surface, self.env.glass, now, self.env.motion)
    }

    fn bar_look(&self, origin: Point, now: Time) -> BarLook {
        let bar = self.bar_now(now);
        BarLook {
            bar: bar.moved(point(-origin.x, -origin.y)),
            surface: self.env.surface,
            glass: self.env.glass,
            lit: bar::Lit { glow: self.glow.map(|g| g.value(now)), pressed: self.pressed_button(), large: self.is_large(), chat: self.settings.chat },
        }
    }
}

impl Look {
    pub fn draw(&self, canvas: &Canvas, picture: &Picture) -> Result<()> {
        match self {
            Look::Phone(look) => draw_phone(canvas, look, picture),
            Look::Shadow(look) => look.draw(canvas, &look.beside),
            Look::Drawer(look) => drawer::draw(canvas, look),
            Look::Chat(look) => chat::draw(canvas, look),
            Look::Bar(look) => bar::draw(canvas, &look.bar, &look.surface, look.glass, look.lit),
            Look::Menu(look) => menu::draw(canvas, &look.menu, look.origin, &look.surface, look.glass),
            Look::Floor(look) => look.cards.iter().try_for_each(|(body, seen)| card::shadow(canvas, *body, look.scale, &look.surface, *seen)),
            Look::Arrival(look) => arrival::draw(canvas, look),
            Look::Card(look) => card::draw(canvas, look),
        }
    }

    /// The number of the iPhone's picture in it.
    pub fn picture(&self) -> Option<u64> {
        if let Look::Phone(look) = self { Some(look.picture) } else { None }
    }

    /// Where the blurred desktop shines through: a rectangle in the window and the radius of its corners. Those behind the
    /// phone are round as well, which nobody sees.
    pub fn glass(&self) -> Option<(Rect, f32)> {
        match self {
            Look::Drawer(look) if look.glass => Some((look.shape().0, look.corner)),
            Look::Bar(look) if look.glass => Some((look.bar.whole(), look.bar.corners()[0])),
            Look::Menu(look) if look.glass => {
                let back = point(-look.origin.x, -look.origin.y);
                Some((look.menu.sheet.moved(back), theme::menu::CORNER * look.menu.scale))
            }
            Look::Arrival(look) if look.glass => Some((look.body, theme::card::CORNER * look.scale())),
            Look::Chat(look) if look.glass => Some((look.body, theme::card::CORNER * look.layout.scale)),
            Look::Card(look) if look.glass => Some((look.body, theme::card::CORNER * look.layout.scale())),
            _ => None,
        }
    }
}

impl ShadowLook {
    /// Glass in the sun is brighter than the shadow around it, so below it there is none.
    fn draw(&self, canvas: &Canvas, beside: &[Tab]) -> Result<()> {
        if let [first, rest @ ..] = beside {
            let under = corners(first.at, first.round);
            return canvas.group(Group { clip: Some(&under), outside: true, ..Default::default() }, |c| self.draw(c, rest));
        }
        phone::shadow(canvas, &self.phone, 1.0)?;
        self.beside.iter().try_for_each(|tab| bar::shadow(canvas, tab.at, tab.round, tab.k, &self.surface, tab.shadow))?;
        phone::working(canvas, &self.phone, self.working, self.breath) // last, so that no shadow dims it
    }
}

fn draw_phone(canvas: &Canvas, look: &PhoneLook, picture: &Picture) -> Result<()> {
    let opacity = look.stage.unwrap_or(1.0);
    canvas.group(Group { opacity, ..Default::default() }, |c| {
        if look.stage.is_some() {
            phone::shadow(c, &look.phone, 1.0)?;
            phone::working(c, &look.phone, look.working, look.breath)?;
        }
        phone::ground(c, &look.phone)?;
        if let Some(waiting) = &look.waiting {
            waiting::draw(c, &look.phone, waiting, look.language.words())?;
        }
        picture.draw(c, &look.phone, look.live, look.film)?;
        if look.dim > 0.0 {
            c.fill(&rounded(look.phone.screen, look.phone.corner()), theme::phone::DIM.alpha(look.dim))?;
        }
        if look.asleep > 0.0 && look.live > 0.0 {
            waiting::locked(c, &look.phone, picture, look.language.words(), look.letters, look.asleep)?;
        }
        if let Some((area, there)) = look.frame {
            frame(c, &look.phone, area, there)?;
        }
        for (at, there, leaves) in look.dots.iter().flatten() {
            dot(c, &look.phone, *at, *there, *leaves)?;
        }
        if look.rim > 0.0 {
            rim(c, &look.phone, look.rim)?;
        }
        if let Some((flying, way)) = &look.flying {
            fly(c, &look.phone, flying, *way, look.mouth)?;
        }
        if let Some(picked) = look.picked {
            pick(c, &look.phone, picked)?;
        }
        if look.flash > 0.0 {
            c.fill(&rounded(look.phone.screen, look.phone.corner()), theme::phone::FLASH.alpha(look.flash))?;
        }
        phone::edge(c, &look.phone)
    })
}

/// The phone takes what is held over it.
fn rim(c: &Canvas, phone: &Phone, there: f32) -> Result<()> {
    let (u, shape) = (phone.unit, rounded(phone.screen, phone.corner()));
    c.group(Group { opacity: there, clip: Some(&shape), ..Default::default() }, |c| {
        c.fill(&shape, files::TINT)?;
        c.blurred(files::GLOW_BLUR * u, |c| c.stroke(&shape, files::GLOW * u, files::GLOW_COLOR))?;
        c.stroke(&shape, files::LINE * u, files::LINE_COLOR) // the outer half of it is cut off
    })
}

/// Files leave the hand and vanish in a bow behind the edge where the drawer is, which goes on from there. `way`: from 0 to 1.
fn fly(c: &Canvas, phone: &Phone, flying: &Flying, way: f32, to: Point) -> Result<()> {
    let (s, u) = (phone.screen, phone.unit);
    let from = point(s.x + flying.from.x * s.w, s.y + flying.from.y * s.h);
    let way = way * way * (3.0 - 2.0 * way);
    let at = point(from.x + (to.x - from.x) * way * way, from.y + (to.y - from.y) * way);
    let size = u * (1.0 - motion::FLIES_SMALLER * way);
    let seen = 1.0 - ((way - motion::FLIES_VANISHES) / (1.0 - motion::FLIES_VANISHES)).max(0.0);
    c.group(Group { opacity: seen, clip: Some(&rounded(s, phone.corner())), ..Default::default() }, |c| {
        for i in (0..flying.count.clamp(1, files::MOST)).rev() {
            let place = Rect::around(at + files::NEXT * (i as f32 * size), files::PAPER.x * size, files::PAPER.y * size);
            paper(c, place, size, if i == 0 { &flying.kind } else { "" })?;
        }
        Ok(())
    })
}

fn paper(c: &Canvas, at: Rect, size: f32, kind: &str) -> Result<()> {
    let (fold, shadow) = (files::FOLD * size, files::PAPER_SHADOW);
    let sheet = Path::from(at.x, at.y).to(at.right() - fold, at.y).to(at.right(), at.y + fold).to(at.right(), at.bottom()).to(at.x, at.bottom()).close();
    let ear = Path::from(at.right() - fold, at.y).to(at.right() - fold, at.y + fold).to(at.right(), at.y + fold).close();
    c.blurred(shadow.blur * size, |c| c.fill(&rounded(at.moved(point(0.0, shadow.down * size)), files::PAPER_CORNER * size), BLACK.alpha(shadow.dark)))?;
    c.stroke(&sheet, files::PAPER_ROUND * size, files::PAPER_COLOR)?;
    c.fill(&sheet, files::PAPER_COLOR)?;
    c.fill(&ear, files::FOLD_COLOR)?;
    let font = match kind.chars().count() {
        0 => return Ok(()),
        1..=4 => files::KIND,
        _ => files::KIND_LONG,
    };
    let line = rect(at.x - files::KIND_BEYOND * size, at.y + at.h * files::KIND_DOWN, at.w + 2.0 * files::KIND_BEYOND * size, files::KIND_HIGH * size);
    c.text(kind, &font.at(size, WORKING.mix(BLACK, files::KIND_DARKER)).centered(), line)
}

/// Around what the AI wants to press. Everything else steps back, so that nobody says yes to the wrong thing.
fn frame(c: &Canvas, phone: &Phone, [left, top, right, bottom]: [f32; 4], there: f32) -> Result<()> {
    use theme::frame as t;
    let (s, u) = (phone.screen, phone.unit);
    let area = rect(s.x + left * s.w, s.y + top * s.h, (right - left) * s.w, (bottom - top) * s.h);
    // Closes around it like a hand.
    let shape = rounded(area.inset(-(t::AROUND + motion::FRAME_FROM * (1.0 - there)) * u), t::CORNER * u);
    let screen = rounded(s, phone.corner());
    c.group(Group { opacity: there, clip: Some(&screen), ..Default::default() }, |c| {
        c.group(Group { clip: Some(&shape), outside: true, ..Default::default() }, |c| {
            c.fill(&screen, t::BESIDE)?;
            c.blurred(t::GLOW_BLUR * u, |c| c.stroke(&shape, t::GLOW * u, t::GLOW_COLOR))
        })?;
        c.stroke(&shape, t::LINE * u, t::LINE_COLOR)
    })
}

/// The frame that a person draws. What is beside it steps back.
fn pick(c: &Canvas, phone: &Phone, [a, b]: [Spot; 2]) -> Result<()> {
    use theme::pick as t;
    let (s, u) = (phone.screen, phone.unit);
    let (x, y) = (s.x + a.x.min(b.x) * s.w, s.y + a.y.min(b.y) * s.h);
    let shape = rounded(rect(x, y, (a.x - b.x).abs() * s.w, (a.y - b.y).abs() * s.h), t::CORNER * u);
    let screen = rounded(s, phone.corner());
    c.group(Group { clip: Some(&screen), ..Default::default() }, |c| {
        c.group(Group { clip: Some(&shape), outside: true, ..Default::default() }, |c| c.fill(&screen, t::BESIDE))?;
        c.stroke(&shape, t::LINE * u, t::LINE_COLOR)
    })
}

fn dot(c: &Canvas, phone: &Phone, at: Spot, there: f32, leaves: bool) -> Result<()> {
    use theme::touch as t;
    let center = point(phone.screen.x + at.x * phone.screen.w, phone.screen.y + at.y * phone.screen.h);
    // Comes growing, goes like a wave on water.
    let size = if leaves { 1.0 + motion::DOT_SPREADS * (1.0 - there) } else { motion::DOT_FROM + (1.0 - motion::DOT_FROM) * there };
    let radius = t::SIZE * phone.unit * size;
    let cut = rounded(phone.screen, phone.corner());
    c.group(Group { opacity: there, clip: Some(&cut), ..Default::default() }, |c| {
        c.dot(center, radius + t::EDGE * phone.unit, t::EDGE_COLOR)?;
        c.dot(center, radius, t::COLOR)?;
        c.dot(center, radius * t::MIDDLE, t::MIDDLE_COLOR)
    })
}
