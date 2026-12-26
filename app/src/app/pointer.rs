// SPDX-License-Identifier: FSL-1.1-MIT
//! Mouse, pen, touch and keyboard: who gets what. Every contact belongs to one thing from the moment it comes down
//! until it leaves: to the iPhone, to the window, or to a button.

use super::view::Control;
use super::{App, BAR_STAYS, BAR_STAYS_TOUCH, Choice, Effect};
use crate::anim::{Spring, Time};
use crate::bar;
use crate::control::{Button, Command, Phase};
use crate::drawer::Press;
use crate::geometry::{Point, Rect, point, rect};
use crate::home::Page;
use crate::keys::{Act, Key, Layout};
use crate::phone::Zone;
use crate::place;
use crate::theme::motion;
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
    /// Where a frame can be drawn.
    Cross,
}

/// Keys by their number in Windows.
pub(super) const ESCAPE: u16 = 0x01;
pub(super) const TAB: u16 = 0x0F;
pub(super) const ENTER: u16 = 0x1C;
pub(super) const SPACE: u16 = 0x39;
pub(super) const UP: u16 = 0x148;
pub(super) const LEFT: u16 = 0x14B;
pub(super) const RIGHT: u16 = 0x14D;
pub(super) const DOWN: u16 = 0x150;

/// How far a contact moves before it is no click any more, for a mouse and for a finger.
const SLACK: f32 = 5.0;
const SLACK_TOUCH: f32 = 9.0;
/// Two clicks within this time and this far apart are a double click.
const TWICE: f64 = 0.5;
/// So long the mouse rests on a button before its name appears.
const TIP_AFTER: f64 = 0.6;
/// So far down from the upper edge of the phone the mouse brings the bar.
const BRINGS_BAR: f32 = 44.0;
/// One notch of the wheel moves a long text in the drawer by so many units.
const SCROLLS: f32 = 48.0;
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
    /// On the drawer. If the hand is at its outer edge and moves, the drawer goes with it.
    Drawer {
        press: Option<Press>,
        from: Point,
        /// How far beside the edge the hand took hold of it.
        beyond: f32,
        pulls: bool,
    },
    /// Draws a frame around a text.
    Pick,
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
    /// What the mouse is on: a button of the bar or of the drawer.
    hover: Option<Control>,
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
    /// The middle of the phone, and where it belongs if it stands aside for the chat.
    center: Point,
    belongs: Option<Point>,
}

impl Pointer {
    pub fn resizes(&self) -> bool {
        self.resize.is_some()
    }

    pub fn holds_window(&self) -> bool {
        self.drag.is_some()
    }

    /// Contacts that were for the iPhone do nothing more, even if they stay down.
    pub fn let_go(&mut self) {
        for (_, grab) in &mut self.grabs {
            if matches!(grab, Grab::Finger | Grab::Edge { .. } | Grab::HomeLine { .. } | Grab::Film { .. } | Grab::Pick) {
                *grab = Grab::Nothing;
            }
        }
    }

    /// When the name of the button under the mouse shall appear.
    pub fn tip_at(&self) -> Option<Time> {
        self.hover.and(self.rests).map(|since| since + TIP_AFTER)
    }

    /// What the mouse is on.
    pub(super) fn hover(&self) -> Option<Control> {
        self.hover
    }

    pub(super) fn waiting_pressed(&self) -> Option<waiting::Press> {
        self.grabs.iter().find_map(|(_, g)| if let Grab::Waiting { press, .. } = g { Some(*press) } else { None })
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
                if matches!(grab, Grab::Finger | Grab::Edge { .. } | Grab::HomeLine { .. } | Grab::Film { .. }) {
                    self.keys_to_the_iphone();
                }
                self.pointer.grabs.push((contact, grab));
            }
            (Phase::Move, Some(i)) => self.pointer.grabs[i].1 = self.pull(contact, self.pointer.grabs[i].1, at, now),
            (Phase::Up, Some(i)) => {
                // Windows does not always report the last piece of the way before.
                let grab = self.pull(contact, self.pointer.grabs[i].1, at, now);
                self.pointer.grabs.remove(i);
                self.release(contact, grab, at, now);
                if !contact.is_mouse() && self.bar_under(at, now).is_some() {
                    self.bar_until = now + BAR_STAYS_TOUCH; // a finger that uses it does not rest on it like a mouse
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
            Grab::Drawer { pulls: true, .. } => self.release_drawer(now),
            Grab::Pick => self.cancel_pick(),
            _ => self.drawer.pressed = None,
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
                let under = self.bar_out(now).area(bar::Button::Main);
                self.open_menu(under, false, now);
                return Grab::Nothing;
            }
            return if contact == Contact::Middle { Grab::Nothing } else { Grab::Window { from: at, button } };
        }
        if let Some(press) = self.drawer_under(at, now) {
            if [Contact::Middle, Contact::Right].contains(&contact) {
                return Grab::Nothing;
            }
            self.drawer.pressed = press;
            return Grab::Drawer { press, from: at, beyond: self.beyond_drawer(at, now), pulls: false };
        }
        if self.picks() {
            return self.grab_text(contact, at, now);
        }
        if let Some(press) = self.waiting_under(at, now).filter(|_| ![Contact::Middle, Contact::Right].contains(&contact)) {
            return Grab::Waiting { press, from: at };
        }
        let phone = self.phone_now(now);
        match phone.zone(at, self.monitor.scale) {
            Zone::Picture(_) if !self.is_live() && contact == Contact::Right => {
                self.open_menu(Rect { x: at.x, y: at.y, ..Rect::default() }, false, now);
                Grab::Nothing
            }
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
            Zone::Outside if !contact.is_mouse() && self.bar_out(now).body.contains(at) => Grab::Window { from: at, button: None },
            _ => Grab::Nothing,
        }
    }

    /// The person draws a frame around a text: nothing of it goes to the iPhone.
    fn grab_text(&mut self, contact: Contact, at: Point, now: Time) -> Grab {
        if [Contact::Middle, Contact::Right].contains(&contact) {
            self.cancel_pick();
            return Grab::Nothing;
        }
        match self.phone_now(now).zone(at, self.monitor.scale) {
            Zone::Picture(spot) | Zone::Edge(spot) => {
                self.pick(spot, true);
                Grab::Pick
            }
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
            Grab::Drawer { press: Some(Press::Grip), from, beyond, pulls } if pulls || moved(from, slack) => {
                self.pull_drawer(at, beyond, now);
                return Grab::Drawer { press: Some(Press::Grip), from, beyond, pulls: true };
            }
            Grab::Drawer { press: Some(press), .. } => self.drawer.pressed = Some(press).filter(|p| self.drawer_under(at, now) == Some(Some(*p))),
            Grab::Pick if self.picks() => {
                let spot = self.phone_now(now).nearest(at);
                self.pick(spot, false);
            }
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
            // Above the picture a finger brings the bar.
            Grab::Edge { .. } if touch && at.y < self.phone_now(now).screen.y => self.hello(now),
            // A finger that came down a little beside a button meant the button. A mouse that clicks beside the phone
            // meant what lies behind it.
            Grab::Edge { spot, .. } if touch && !self.film_runs() => {
                if self.phone_now(now).home_line(spot) {
                    self.press(Button::Home, now);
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
                    self.click(button, now);
                } else if button.is_none() && self.bar_under(at, now) == Some(None) {
                    let near = |p: Point| (at.x - p.x).hypot(at.y - p.y) < 2.0 * SLACK_TOUCH * self.monitor.scale;
                    if before.is_some_and(|(then, there)| now - then < TWICE && near(there)) {
                        self.toggle_large(now);
                    } else {
                        self.pointer.clicked = Some((now, at));
                    }
                } else if touch {
                    self.hello(now); // where the bar comes
                }
            }
            Grab::Film { .. } if self.film_middle(at, now) => self.film_tap(now),
            Grab::Waiting { press, .. } if self.waiting_under(at, now) == Some(press) => self.press_waiting(press, now),
            Grab::Corner => self.end_resize(now),
            Grab::Drawer { pulls: true, .. } => self.release_drawer(now),
            Grab::Drawer { press, .. } => {
                self.drawer.pressed = None;
                match press.filter(|p| self.drawer_under(at, now) == Some(Some(*p))) {
                    Some(Press::More) => self.open_tools_menu(touch, now),
                    Some(press) => self.pressed(press, now),
                    None => {}
                }
            }
            Grab::Pick => self.end_pick(),
            Grab::Menu => {
                self.highlight(at);
                self.choose_highlighted(now);
            }
            _ => {}
        }
    }

    pub(super) fn click(&mut self, button: bar::Button, now: Time) {
        match button {
            bar::Button::Main => self.choose(Choice::Main(Page::Phone), now),
            bar::Button::Home => self.press(Button::Home, now),
            bar::Button::Apps => self.press(Button::Apps, now),
            bar::Button::Chat => self.toggle_chat(now),
            bar::Button::Minimize => self.hide(now),
            bar::Button::Large => self.toggle_large(now),
            bar::Button::Close => self.choose(Choice::Quit, now),
        }
    }

    /// The name of the button on which the mouse has rested for a while, and where the button is.
    pub fn tip(&self, now: Time) -> Option<(&'static str, Rect)> {
        let there = !self.menu_is_open() && self.pointer.tip_at().is_some_and(|at| now >= at);
        match self.pointer.hover.filter(|_| there)? {
            Control::Bar(button) if self.bar.target() > 0.0 => Some((self.name(button), self.bar_now(now).area(button))),
            // The other buttons there say what they do.
            Control::Waiting(press @ waiting::Press::Window(button)) => {
                let place = self.waiting_buttons(now).into_iter().find(|b| b.0 == press)?.2;
                Some((self.name(button), place))
            }
            Control::Drawer(_) => {
                let body = self.drawer_body(now);
                self.drawer.tip().map(|(name, at)| (name, at.moved(point(body.x, body.y))))
            }
            _ => None,
        }
    }

    /// `Some(None)`: the bar, but none of its buttons. A bar that nobody sees is not there.
    fn bar_under(&self, at: Point, now: Time) -> Option<Option<bar::Button>> {
        let bar = self.bar_now(now);
        let there = self.bar.target() > 0.0 && bar.body.contains(at) && at.y < self.phone_now(now).screen.y;
        there.then(|| bar.hit(at))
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
        let at_top = near && at.is_some_and(|p| p.y < self.now_screen(now).y + BRINGS_BAR * self.monitor.scale);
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
        let on_drawer = at.and_then(|p| self.drawer_under(p, now));
        let body = self.drawer_body(now);
        self.drawer.point_at(at.filter(|_| on_drawer.is_some()).map(|p| p - point(body.x, body.y)), now);
        let on_bar = at.and_then(|p| self.bar_under(p, now)).flatten().map(Control::Bar);
        let on_page = at.filter(|_| on_drawer.is_none()).and_then(|p| self.waiting_under(p, now)).map(Control::Waiting);
        let hover = on_bar.or(on_drawer.flatten().map(Control::Drawer)).or(on_page);
        if std::mem::replace(&mut self.pointer.hover, hover) != hover {
            self.pointer.rests = Some(now);
        }
        self.glow(now);
    }

    fn glow(&mut self, now: Time) {
        for button in bar::BUTTONS {
            let lit = self.pointer.hover == Some(Control::Bar(button));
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
        if self.drawer_under(at, now).is_some() {
            return Cursor::Arrow;
        }
        if self.picks() {
            return Cursor::Cross;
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
        if self.small || self.menu_is_open() || self.picks() {
            return;
        }
        if self.drawer_under(at, now).is_some() {
            if wheel == Wheel::Upright {
                self.drawer.scroll(-notches * SCROLLS);
            }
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
        let body = self.resting_phone().screen;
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
        let size = self.resting_phone().screen;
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
        let goal = self.resting_phone().screen.x;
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
            let from = self.resting_phone().screen;
            self.place(place::corner(from, speed, &self.monitor));
            let goal = self.resting_phone().screen;
            self.now[0] = Spring::thrown(from.x, speed.x, goal.x, now, self.feel(motion::THROW));
            self.now[1] = Spring::thrown(from.y, speed.y, goal.y, now, self.feel(motion::THROW));
        } else {
            let body = self.resting_phone().screen;
            self.place(place::with_room(body, &self.monitor));
            self.now[0].aim(self.resting_phone().screen.x, now, self.feel(motion::PULL));
        }
        self.remember();
    }

    // ---- Dragging a corner

    fn start_resize(&mut self, from: Point, right: bool, down: bool) {
        let body = self.resting_phone().screen;
        let fixed = point(if right { body.x } else { body.right() }, if down { body.y } else { body.bottom() });
        self.stage = self.monitor.bounds;
        self.before = None;
        let (center, belongs) = (self.center, self.stepped_aside());
        self.pointer.resize = Some(Resize { fixed, from, size: self.size(), right, down, center, belongs });
    }

    fn resize(&mut self, at: Point, now: Time) {
        let Some(Resize { fixed, from, size, right, down, .. }) = self.pointer.resize else { return };
        self.settings.size = place::dragged(size, fixed, from, at);
        let body = self.resting_phone().screen;
        self.place(place::from_corner(fixed, body.w, body.h, right, down));
        self.settle(now, None);
    }

    fn end_resize(&mut self, now: Time) {
        let resized = self.pointer.resize.take();
        self.settings.size = self.size();
        self.keep_inside();
        self.settle(now, self.feel(motion::RESIZE));
        if let Some(Resize { center, belongs, .. }) = resized {
            let now_belongs = belongs.map(|b| point(b.x + self.center.x - center.x, b.y + self.center.y - center.y));
            self.step_aside_after_resize(now_belongs, now);
        }
        self.remember();
    }

    // ---- Keyboard

    /// True if Windows shall say which character the key types.
    pub fn key(&mut self, key: Key, accent_left_of_one: bool, now: Time) -> bool {
        // While somebody writes to the AI, nothing is for the iPhone.
        if self.keys_are_elsewhere() {
            return false;
        }
        if self.menu_is_open() {
            if key.down {
                self.menu_key(key.scan, now);
            }
            return false;
        }
        if key.down && (self.drawer_key(key.scan, now) || self.waiting_key(key.scan, now)) {
            return false;
        }
        let layout = Layout { ctrl_is_cmd: self.settings.ctrl_is_cmd, accent_left_of_one, shortcuts: self.shared.shortcuts };
        let acts = self.keyboard.key(key, layout);
        self.act(acts, now)
    }

    pub fn character(&mut self, unit: u16, accent: bool, now: Time) {
        if self.keys_are_elsewhere() {
            return;
        }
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
                        self.types(Command::Keys { mods, down }, now);
                    }
                }
                Act::Text(text) => {
                    if self.operable(now) {
                        self.types(Command::Type(text), now);
                    }
                }
                Act::Shortcut(shortcut) => self.shortcut(shortcut, now),
                Act::Translate => translate = true,
            }
        }
        translate
    }

    fn menu_key(&mut self, scan: u16, now: Time) {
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
