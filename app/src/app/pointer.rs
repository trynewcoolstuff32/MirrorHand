// SPDX-License-Identifier: FSL-1.1-MIT
//! Mouse, pen, touch and keyboard: who gets what. Every contact belongs to one thing from the moment it comes down
//! until it leaves: to the iPhone, to the window, or to a button.

use super::{App, BAR_STAYS, BAR_STAYS_TOUCH, Choice, Effect};
use crate::anim::{Spring, Time};
use crate::bar;
use crate::control::{Button, Command, Phase};
use crate::geometry::{Point, Rect, point, rect};
use crate::island::Press;
use crate::keys::{Act, Key, Layout};
use crate::phone::Zone;
use crate::place;
use crate::theme::{self, motion};
use crate::touch::Spot;
use crate::waiting;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Contact {
    Left,
    Right,
    Middle,
    Pen,
    /// A finger on the screen of the PC, with the number that Windows gave it.
    Touch(u32),
}

impl Contact {
    fn is_mouse(self) -> bool {
        matches!(self, Contact::Left | Contact::Right | Contact::Middle)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Wheel {
    Upright,
    Sideways,
    Pinch,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Cursor {
    Arrow,
    /// Along the diagonal from top left to bottom right, and the other one.
    Falling,
    Rising,
}

/// How far a contact moves before it is no click any more, for a mouse and for a finger.
const SLACK: f32 = 5.0;
const SLACK_TOUCH: f32 = 9.0;
/// Two clicks within this time and this far apart are a double click.
const TWICE: f64 = 0.5;
/// So long the mouse rests on a button before its name appears.
const TIP_AFTER: f64 = 0.6;
/// So far down from the upper edge of the phone the mouse brings the bar.
const BRINGS_BAR: f32 = 44.0;
/// How far from the edge of the picture a movement has to go before it is a swipe.
const LEAVES_EDGE: f32 = 3.0;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Grab {
    /// On the glass of the iPhone.
    Finger,
    /// Beside the picture. If it moves, it is a swipe that begins at the edge.
    Edge {
        spot: Spot,
        from: Point,
    },
    /// On the line at the lower edge. A click means Home, and what moves is a swipe that begins there.
    HomeLine {
        spot: Spot,
        from: Point,
    },
    /// The window by its bar, or the mini window. If it does not move, it is a click.
    Window {
        from: Point,
        button: Option<bar::Button>,
    },
    Corner,
    Island(Option<Press>),
    /// On something that can be pressed while there is no picture. If it moves, it takes the window along.
    Waiting {
        press: waiting::Press,
        from: Point,
    },
    /// On a video that is not where it lies on the glass.
    Film {
        from: Point,
    },
    Menu,
    Nothing,
}

#[derive(Debug, Default)]
pub struct Pointer {
    pub focused: bool,
    grabs: Vec<(Contact, Grab)>,
    drag: Option<Drag>,
    resize: Option<Resize>,
    hover: Option<bar::Button>,
    /// Since when, until something is pressed.
    rests: Option<Time>,
    /// The last click on the bar beside its buttons.
    clicked: Option<(Time, Point)>,
}

/// The window follows a hand.
#[derive(Debug)]
struct Drag {
    /// From the top left corner of the phone to the hand.
    offset: Point,
    /// An edge of the monitor holds the phone although the hand goes on.
    held: bool,
    /// The phone is still on its way between the edge and the hand.
    between: bool,
    /// Where the hand was in the last moments, for its speed.
    trail: Vec<(Time, Point)>,
}

#[derive(Debug)]
struct Resize {
    fixed: Point,
    from: Point,
    size: f32,
    right: bool,
    down: bool,
}

impl Pointer {
    pub fn resizes(&self) -> bool {
        self.resize.is_some()
    }

    pub fn holds_window(&self) -> bool {
        self.drag.is_some()
    }

    pub fn touches(&self) -> bool {
        self.grabs.iter().any(|g| !g.0.is_mouse())
    }

    /// Contacts that were for the iPhone do nothing more, even if they stay down.
    pub fn let_go(&mut self) {
        for (_, grab) in &mut self.grabs {
            if matches!(grab, Grab::Finger | Grab::Edge { .. } | Grab::HomeLine { .. } | Grab::Film { .. }) {
                *grab = Grab::Nothing;
            }
        }
    }

    /// When the name of the button under the mouse shall appear.
    pub fn tip_at(&self) -> Option<Time> {
        self.hover.and(self.rests).map(|since| since + TIP_AFTER)
    }

    fn pressed(&self) -> Option<bar::Button> {
        self.grabs.iter().find_map(|(_, g)| if let Grab::Window { button, .. } = g { *button } else { None })
    }
}

impl App {
    /// A mouse button, a pen or a finger. `at` in pixels of the desktop.
    pub fn contact(&mut self, contact: Contact, phase: Phase, at: Point, now: Time) {
        let index = self.pointer.grabs.iter().position(|g| g.0 == contact);
        match (phase, index) {
            (Phase::Down, _) => {
                self.cancel(contact, now); // its end may have been lost
                self.pointer.rests = None;
                if !self.pointer.focused && !self.small {
                    self.out.push(Effect::Activate);
                }
                let grab = self.grab(contact, at, now);
                self.pointer.grabs.push((contact, grab));
            }
            (Phase::Move, Some(i)) => self.pointer.grabs[i].1 = self.pull(contact, self.pointer.grabs[i].1, at, now),
            (Phase::Up, Some(i)) => {
                // Windows does not always report the last piece of the way before.
                let grab = self.pull(contact, self.pointer.grabs[i].1, at, now);
                self.pointer.grabs.remove(i);
                self.release(contact, grab, at, now);
                if !contact.is_mouse() {
                    self.bar_until = now + BAR_STAYS_TOUCH;
                }
            }
            _ => {}
        }
    }

    /// Windows took a contact away: another window, a system gesture, a lost connection.
    pub fn cancel(&mut self, contact: Contact, now: Time) {
        let Some(i) = self.pointer.grabs.iter().position(|g| g.0 == contact) else { return };
        match self.pointer.grabs.remove(i).1 {
            Grab::Finger => self.hand.lift(now),
            Grab::Window { .. } => self.drop_window(now),
            Grab::Corner => self.end_resize(now),
            _ => self.island.pressed = None,
        }
    }

    /// Decides what a contact is for.
    fn grab(&mut self, contact: Contact, at: Point, now: Time) -> Grab {
        if self.menu_is_open() {
            let inside = self.menu.as_ref().is_some_and(|m| m.sheet.contains(at));
            if inside {
                self.highlight(at);
                return Grab::Menu;
            }
            self.close_menu(now);
            return Grab::Nothing;
        }
        if self.small {
            return if contact == Contact::Middle { Grab::Nothing } else { Grab::Window { from: at, button: None } };
        }
        if let Some(button) = self.bar_under(at, now) {
            if contact == Contact::Right {
                self.open_menu(false, now);
                return Grab::Nothing;
            }
            return if contact == Contact::Middle { Grab::Nothing } else { Grab::Window { from: at, button } };
        }
        if let Some(press) = self.island_under(at, now) {
            self.island.pressed = press;
            return Grab::Island(press);
        }
        if let Some(press) = self.waiting_under(at, now).filter(|_| ![Contact::Middle, Contact::Right].contains(&contact)) {
            return Grab::Waiting { press, from: at };
        }
        let phone = self.phone_now(now);
        match phone.zone(at, self.monitor.scale) {
            // Nothing to operate yet: the whole phone is a handle.
            Zone::Picture(_) | Zone::Edge(_) if !self.is_live() => Grab::Window { from: at, button: None },
            Zone::Picture(_) if contact == Contact::Middle => {
                self.press(Button::Home, now);
                Grab::Nothing
            }
            Zone::Picture(_) if self.film_runs() => {
                self.film_hint(now);
                if contact == Contact::Right { Grab::Nothing } else { Grab::Film { from: at } }
            }
            // Back, Home and the Control Center begin at these edges in every app. What comes from the right depends on it.
            Zone::Edge(Spot { x: 1.0, .. }) if self.film_runs() => Grab::Nothing,
            Zone::Picture(spot) if contact != Contact::Right && phone.home_line(spot) && !self.writes(contact) => Grab::HomeLine { spot, from: at },
            Zone::Picture(spot) => self.begin(contact, spot, now),
            Zone::Edge(spot) if contact != Contact::Middle => Grab::Edge { spot, from: at },
            // A finger that starts at an upper corner pulls down the messages or the Control Center.
            Zone::Corner { down: false, .. } if matches!(contact, Contact::Touch(_)) => Grab::Edge { spot: phone.nearest(at), from: at },
            Zone::Corner { right, down } if contact != Contact::Middle && !self.pointer.resizes() => {
                self.start_resize(at, right, down);
                Grab::Corner
            }
            Zone::Outside if !contact.is_mouse() && self.bar_now(now).body.contains(at) => Grab::Window { from: at, button: None },
            _ => Grab::Nothing,
        }
    }

    /// This is the ball of the hand that holds a pen.
    fn writes(&self, contact: Contact) -> bool {
        contact != Contact::Pen && self.pointer.grabs.contains(&(Contact::Pen, Grab::Finger))
    }

    /// A finger comes down on the iPhone.
    fn begin(&mut self, contact: Contact, spot: Spot, now: Time) -> Grab {
        if self.writes(contact) || !self.operable(now) {
            return Grab::Nothing;
        }
        match contact {
            Contact::Touch(id) => self.hand.touch(id, Phase::Down, spot, now),
            _ => self.hand.press(spot, contact == Contact::Right, now),
        }
        Grab::Finger
    }

    fn pull(&mut self, contact: Contact, grab: Grab, at: Point, now: Time) -> Grab {
        let s = self.monitor.scale;
        let moved = |from: Point, by: f32| (at.x - from.x).hypot(at.y - from.y) >= by * s;
        let slack = if contact.is_mouse() { SLACK } else { SLACK_TOUCH };
        match grab {
            Grab::Finger => self.slide(contact, at, now),
            Grab::Edge { spot, from } | Grab::HomeLine { spot, from } if moved(from, LEAVES_EDGE) => {
                let grab = self.begin(contact, spot, now);
                if grab == Grab::Finger {
                    self.slide(contact, at, now);
                }
                return grab;
            }
            Grab::Film { from } if moved(from, slack) => return Grab::Nothing,
            Grab::Window { from, .. } | Grab::Waiting { from, .. } if self.pointer.drag.is_none() => {
                if moved(from, slack) {
                    self.start_drag(from);
                    self.drag(at, now);
                    return Grab::Window { from, button: None };
                }
            }
            Grab::Window { .. } => self.drag(at, now),
            Grab::Corner => self.resize(at, now),
            Grab::Island(Some(press)) => self.island.pressed = Some(press).filter(|p| self.island_under(at, now) == Some(Some(*p))),
            Grab::Menu => self.highlight(at),
            _ => {}
        }
        grab
    }

    fn slide(&mut self, contact: Contact, at: Point, now: Time) {
        let spot = self.phone_now(now).spot(at);
        match contact {
            Contact::Touch(id) => self.hand.touch(id, Phase::Move, spot, now),
            _ => self.hand.drag(spot, now),
        }
    }

    fn release(&mut self, contact: Contact, grab: Grab, at: Point, now: Time) {
        let touch = !contact.is_mouse();
        match grab {
            Grab::Finger => match contact {
                Contact::Touch(id) => {
                    let spot = self.phone_now(now).spot(at);
                    self.hand.touch(id, Phase::Up, spot, now);
                }
                _ => self.hand.release(now),
            },
            // A finger that came down a little beside a button meant the button, except where the bar comes. A mouse
            // that clicks beside the phone meant what lies behind it.
            Grab::Edge { spot, .. } if touch && !self.film_runs() && !self.bar_now(now).body.contains(at) => {
                let phone = self.phone_now(now);
                if phone.home_line(spot) {
                    self.press(Button::Home, now);
                } else if at.y < phone.screen.y {
                    self.hello(now); // the frame above the picture brings the bar
                } else if self.begin(contact, spot, now) == Grab::Finger {
                    self.release(contact, Grab::Finger, at, now);
                }
            }
            Grab::HomeLine { .. } => self.press(Button::Home, now),
            Grab::Window { button, .. } => {
                let before = self.pointer.clicked.take();
                if self.pointer.drag.is_some() {
                    self.drop_window(now);
                } else if self.small {
                    self.set_small(false, now);
                } else if let Some(button) = button.filter(|b| self.bar_under(at, now) == Some(Some(*b))) {
                    self.click(button, touch, now);
                } else if button.is_none() && self.bar_under(at, now) == Some(None) {
                    let near = |p: Point| (at.x - p.x).hypot(at.y - p.y) < 2.0 * SLACK_TOUCH * self.monitor.scale;
                    if before.is_some_and(|(then, there)| now - then < TWICE && near(there)) {
                        self.toggle_large(now);
                    } else {
                        self.pointer.clicked = Some((now, at));
                    }
                }
            }
            Grab::Film { .. } if self.film_middle(at, now) => self.film_tap(now),
            Grab::Waiting { press, .. } if self.waiting_under(at, now) == Some(press) => self.press_waiting(press),
            Grab::Corner => self.end_resize(now),
            Grab::Island(press) => {
                self.island.pressed = None;
                if let Some(press) = press.filter(|p| self.island_under(at, now) == Some(Some(*p))) {
                    self.pressed(press, now);
                }
            }
            Grab::Menu => {
                self.highlight(at);
                self.choose_highlighted(now);
            }
            _ => {}
        }
    }

    pub(super) fn click(&mut self, button: bar::Button, touch: bool, now: Time) {
        match button {
            bar::Button::Keyboard => self.press(Button::Keyboard, now),
            bar::Button::Home => self.press(Button::Home, now),
            bar::Button::Apps => self.press(Button::Apps, now),
            bar::Button::More => self.open_menu(touch, now),
            bar::Button::Minimize => self.hide(now),
            bar::Button::Large => self.toggle_large(now),
            bar::Button::Close => self.choose(Choice::Quit, now),
        }
    }

    /// The name of the button on which the mouse has rested for a while, and where the button is.
    pub fn tip(&self, now: Time) -> Option<(&'static str, Rect)> {
        let there = self.bar.target() > 0.0 && !self.menu_is_open() && self.pointer.tip_at().is_some_and(|at| now >= at);
        self.pointer.hover.filter(|_| there).map(|button| (self.name(button), self.bar_now(now).area(button)))
    }

    /// `Some(None)`: the bar, but none of its buttons. A bar that nobody sees is not there.
    fn bar_under(&self, at: Point, now: Time) -> Option<Option<bar::Button>> {
        let bar = self.bar_now(now);
        (self.bar.target() > 0.0 && bar.body.contains(at)).then(|| bar.hit(at))
    }

    fn island_under(&self, at: Point, now: Time) -> Option<Option<Press>> {
        self.island.hit(at - self.island_place(now), now)
    }

    /// The top centre of the island on the desktop.
    pub(super) fn island_place(&self, now: Time) -> Point {
        let phone = self.phone_now(now);
        point(phone.screen.center().x, phone.screen.y + theme::island::TOP * phone.unit + self.drop.value(now))
    }

    fn highlight(&mut self, at: Point) {
        if let Some(menu) = &mut self.menu {
            menu.at = menu.find(at);
        }
    }

    fn choose_highlighted(&mut self, now: Time) {
        let choice: Option<Choice> = self.menu.as_ref().and_then(|m| m.chosen());
        if let Some(choice) = choice {
            self.choose(choice, now);
        }
    }

    /// The mouse (or a pen above the glass) moves without pressing anything, or has left all windows.
    pub fn hover(&mut self, at: Option<Point>, now: Time) {
        let scene = self.scene(now);
        let near = !self.hidden && at.is_some_and(|p| scene.phone.contains(p) || (!self.small && scene.bar.contains(p)));
        // Only the upper edge brings the bar. Everywhere else the phone is alone on the desktop.
        let at_top = near && at.is_some_and(|p| p.y < self.now_body(now).y + BRINGS_BAR * self.monitor.scale);
        if self.at_top && !at_top {
            self.bar_until = self.bar_until.max(now + BAR_STAYS);
        }
        self.at_top = at_top;
        if near && !self.near {
            self.film_hint(now);
        }
        self.near = near;
        if self.menu_is_open() {
            if let Some(at) = at {
                self.highlight(at);
            }
            return;
        }
        self.waiting_hover(at, now);
        let hover = at.and_then(|p| self.bar_under(p, now)).flatten();
        if std::mem::replace(&mut self.pointer.hover, hover) != hover {
            self.pointer.rests = Some(now);
        }
        self.island.hover = at.and_then(|p| self.island_under(p, now)).flatten();
        self.glow(now);
    }

    fn glow(&mut self, now: Time) {
        for &button in bar::BUTTONS {
            let lit = self.pointer.hover == Some(button);
            self.glow[button as usize].aim(if lit { 1.0 } else { 0.0 }, now, if lit { motion::LIGHT_IN } else { motion::LIGHT_OUT });
        }
    }

    pub(super) fn pressed_button(&self) -> Option<bar::Button> {
        self.pointer.pressed()
    }

    pub fn cursor(&self, at: Point, now: Time) -> Cursor {
        if self.small || !self.pointer.grabs.is_empty() && !self.pointer.resizes() || self.bar_under(at, now).is_some() {
            return Cursor::Arrow;
        }
        let corner = match (&self.pointer.resize, self.phone_now(now).zone(at, self.monitor.scale)) {
            (Some(r), _) => Some(r.right == r.down),
            (None, Zone::Corner { right, down }) => Some(right == down),
            _ => None,
        };
        corner.map_or(Cursor::Arrow, |falling| if falling { Cursor::Falling } else { Cursor::Rising })
    }

    /// `notches`: 1 for one click of the wheel, up or to the right. `fine`: from a touchpad.
    pub fn wheel(&mut self, at: Point, notches: f32, wheel: Wheel, fine: bool, now: Time) {
        if self.small || self.menu_is_open() || self.island_under(at, now).is_some() {
            return;
        }
        let (Zone::Picture(spot) | Zone::Edge(spot)) = self.phone_now(now).zone(at, self.monitor.scale) else { return };
        if self.film_runs() {
            return self.film_hint(now);
        }
        if !self.operable(now) {
            return;
        }
        self.hand.shape(self.shape.1 as f32 / self.shape.0.max(1) as f32);
        match wheel {
            Wheel::Upright => self.hand.wheel(spot, notches, false, fine, now),
            Wheel::Sideways => self.hand.wheel(spot, notches, true, fine, now),
            Wheel::Pinch => self.hand.pinch(spot, notches * 0.25, now),
        }
    }

    /// From the picture as people see it to the iPhone held upright, in the numbers of the control port. While a video is
    /// large, only edges get here, and those are the edges of the iPhone, which has not turned. The way for the left was
    /// measured on an iPhone, the one for the right is its mirror image.
    pub(super) fn upright(&self, Spot { x, y }: Spot) -> (u16, u16) {
        let (x, y) = match (self.shape.0 > self.shape.1, self.is_turned_left()) {
            (false, _) => (x, y),
            (true, false) => (1.0 - y, x),
            (true, true) => (y, 1.0 - x),
        };
        let number = |v: f32| (v * 10000.0).round().clamp(0.0, 10000.0) as u16;
        (number(x), number(y))
    }

    // ---- Moving the window

    fn start_drag(&mut self, from: Point) {
        let body = self.resting_phone().body;
        if let Some((_, center)) = &mut self.before {
            *center = None; // it stays where the person takes it now, also when it gets smaller again
        }
        self.pointer.drag = Some(Drag { offset: from - point(body.x, body.y), held: false, between: false, trail: Vec::new() });
    }

    fn drag(&mut self, at: Point, now: Time) {
        let Some(mut drag) = self.pointer.drag.take() else { return };
        let monitor = place::monitor(&self.monitors, at);
        if monitor != self.monitor {
            // Another scaling makes the phone larger or smaller; the hand keeps its place on the bar.
            let before = self.resting_phone().unit;
            self.monitor = monitor;
            if self.before.is_some() {
                self.settings.size = place::largest(self.form(), &monitor);
            }
            drag.offset = drag.offset * (self.resting_phone().unit / before);
        }
        drag.trail.retain(|t| now - t.0 < 0.08);
        drag.trail.push((now, at));
        let size = self.resting_phone().body;
        let mut body = rect(at.x - drag.offset.x, at.y - drag.offset.y, size.w, size.h);
        if !self.small {
            body = place::reachable(body, &monitor);
            let pulled = place::pulled(body, &monitor, drag.held);
            if pulled.is_some() != drag.held {
                (drag.held, drag.between) = (pulled.is_some(), true);
            }
            body.x = pulled.unwrap_or(body.x);
        }
        self.place(body);
        let x = self.now[0];
        self.settle(now, None);
        let goal = self.resting_phone().body.x;
        if drag.between {
            self.now[0] = x;
            self.now[0].aim(goal, now, self.feel(motion::PULL));
            drag.between = drag.held || (self.now[0].value(now) - goal).abs() >= 1.0;
        }
        self.pointer.drag = Some(drag);
    }

    fn drop_window(&mut self, now: Time) {
        let Some(drag) = self.pointer.drag.take() else { return };
        if self.small {
            let speed = match drag.trail.as_slice() {
                [first, .., last] if last.0 - first.0 > 0.005 && now - last.0 < 0.05 => (last.1 - first.1) * (1.0 / (last.0 - first.0) as f32),
                _ => Point::default(),
            };
            let from = self.resting_phone().body;
            self.place(place::corner(from, speed, &self.monitor));
            let goal = self.resting_phone().body;
            self.now[0] = Spring::thrown(from.x, speed.x, goal.x, now, self.feel(motion::THROW));
            self.now[1] = Spring::thrown(from.y, speed.y, goal.y, now, self.feel(motion::THROW));
        }
        self.remember();
    }

    // ---- Dragging a corner

    fn start_resize(&mut self, from: Point, right: bool, down: bool) {
        let body = self.resting_phone().body;
        let fixed = point(if right { body.x } else { body.right() }, if down { body.y } else { body.bottom() });
        self.stage = self.monitor.bounds;
        self.before = None;
        self.pointer.resize = Some(Resize { fixed, from, size: self.size(), right, down });
    }

    fn resize(&mut self, at: Point, now: Time) {
        let Some(Resize { fixed, from, size, right, down }) = self.pointer.resize else { return };
        self.settings.size = place::dragged(size, fixed, from, at);
        let body = self.resting_phone().body;
        self.place(place::from_corner(fixed, body.w, body.h, right, down));
        self.settle(now, None);
    }

    fn end_resize(&mut self, now: Time) {
        self.pointer.resize = None;
        self.settings.size = self.size();
        self.keep_inside();
        self.settle(now, self.feel(motion::RESIZE));
        self.remember();
    }

    // ---- Keyboard

    /// True if Windows shall say which character the key types.
    pub fn key(&mut self, key: Key, accent_left_of_one: bool, now: Time) -> bool {
        if self.menu_is_open() {
            if key.down {
                self.menu_key(key.scan, now);
            }
            return false;
        }
        let layout = Layout { ctrl_is_cmd: self.settings.ctrl_is_cmd, accent_left_of_one, shortcuts: self.shared.shortcuts };
        let acts = self.keyboard.key(key, layout);
        self.act(acts, now)
    }

    pub fn character(&mut self, unit: u16, accent: bool, now: Time) {
        let acts = self.keyboard.character(unit, accent);
        self.act(acts, now);
    }

    pub(super) fn act(&mut self, acts: Vec<Act>, now: Time) -> bool {
        let mut translate = false;
        for act in acts {
            match act {
                Act::Keys(mods, down) => {
                    // Letting go always gets through.
                    if (mods == 0 && down.is_empty()) || self.operable(now) {
                        self.copies(mods, &down, now);
                        self.send(Command::Keys { mods, down });
                    }
                }
                Act::Text(text) => {
                    if self.operable(now) {
                        self.send(Command::Type(text));
                    }
                }
                Act::Shortcut(shortcut) => self.shortcut(shortcut, now),
                Act::Translate => translate = true,
            }
        }
        translate
    }

    fn menu_key(&mut self, scan: u16, now: Time) {
        const ESCAPE: u16 = 0x01;
        const ENTER: u16 = 0x1C;
        const SPACE: u16 = 0x39;
        const UP: u16 = 0x148;
        const DOWN: u16 = 0x150;
        let Some(menu) = &mut self.menu else { return };
        match scan {
            UP => menu.step(false),
            DOWN => menu.step(true),
            ENTER | SPACE => self.choose_highlighted(now),
            ESCAPE => self.close_menu(now),
            _ => {}
        }
    }
}
