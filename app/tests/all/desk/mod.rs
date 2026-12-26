// SPDX-License-Identifier: FSL-1.1-MIT
//! A desktop with monitors and a hand, but without windows. Time passes only when a test says so.

use std::collections::BTreeMap;

use mirrorhand::anim::Time;
use mirrorhand::api::Errand;
use mirrorhand::app::{App, Contact, Control, Effect, Env, Kind, Scene};
use mirrorhand::control::{Command, Mode, News, Phase, State};
use mirrorhand::drawer::Press;
use mirrorhand::frames::{Header, Status};
use mirrorhand::geometry::{Point, Rect, point, rect};
use mirrorhand::keys::Key;
use mirrorhand::place::Monitor;
use mirrorhand::settings::Settings;
use mirrorhand::text::Lettering;
use mirrorhand::theme::LIGHT;
use mirrorhand::words::Language;

pub const IPHONE: (u32, u32) = (1284, 2778);

/// Scan code and virtual key code.
pub const A: (u16, u16) = (0x1E, 0x41);
pub const CTRL: (u16, u16) = (0x1D, 0x11);

pub struct Desk {
    pub app: App,
    pub now: Time,
    pub effects: Vec<Effect>,
    /// What the other side believes: fingers on the glass and keys that are down.
    pub fingers: BTreeMap<u8, (u16, u16)>,
    pub keys: (u8, Vec<u8>),
}

pub fn env() -> Env {
    Env { surface: LIGHT, dark: false, motion: true, calm: false, glass: true, language: Language::German }
}

pub fn monitor(x: f32, w: f32, h: f32, scale: f32) -> Monitor {
    Monitor { bounds: rect(x, 0.0, w, h), work: rect(x, 0.0, w, h - 48.0 * scale), scale }
}

pub fn state(mode: Mode) -> State {
    let nothing = String::new;
    State {
        mode,
        who: nothing(),
        text: nothing(),
        step: nothing(),
        what: nothing(),
        ask: None,
        bluetooth: true,
        paused: false,
        battery: None,
        turned: nothing(),
    }
}

pub fn finger(command: &Command) -> Option<(u8, Phase, u16, u16)> {
    if let Command::Finger { id, phase, x, y } = command { Some((*id, *phase, *x, *y)) } else { None }
}

impl Desk {
    pub fn with(settings: Settings, monitors: Vec<Monitor>) -> Desk {
        let app = App::new(settings, env(), monitors, Lettering::new().unwrap(), 100.0);
        Desk { app, now: 100.0, effects: Vec::new(), fingers: BTreeMap::new(), keys: (0, Vec::new()) }
    }

    /// Shown, with a picture, ready to be operated.
    pub fn ready(scale: f32) -> Desk {
        let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, scale)]);
        desk.connect(IPHONE);
        desk
    }

    pub fn connect(&mut self, picture: (u32, u32)) {
        self.app.show(self.now);
        self.app.focus(true, self.now);
        self.header(Status::Running);
        self.app.picture(picture, self.now);
        self.app.news(News::State(state(Mode::Ready)), self.now);
        self.wait(6.0);
        self.effects.clear();
    }

    pub fn header(&mut self, status: Status) {
        self.app.header(&Header { status, count: 1, name: "Test iPhone".into(), ..Default::default() }, self.now);
    }

    pub fn collect(&mut self) {
        self.app.tick(self.now);
        for effect in self.app.take() {
            match &effect {
                Effect::Send(Command::Finger { id, phase: Phase::Up, .. }) => {
                    self.fingers.remove(id).expect("lifted a finger that did not lie there");
                }
                Effect::Send(Command::Finger { id, phase, x, y }) => {
                    let known = self.fingers.insert(*id, (*x, *y)).is_some();
                    assert_eq!(known, *phase == Phase::Move, "{effect:?}");
                }
                Effect::Send(Command::Keys { mods, down }) => self.keys = (*mods, down.clone()),
                _ => {}
            }
            self.effects.push(effect);
        }
    }

    /// Lets time pass the way the window layer does it.
    pub fn wait(&mut self, seconds: f64) {
        let end = self.now + seconds;
        let mut rounds = 0;
        loop {
            self.collect();
            let next = if self.app.animates(self.now) { self.now } else { self.app.next(self.now).unwrap_or(f64::MAX) };
            let next = next.max(self.now + 0.004);
            if next > end {
                break;
            }
            self.now = next;
            rounds += 1;
            assert!(f64::from(rounds) < seconds * 260.0 + 50.0, "the logic never comes to rest");
        }
        self.now = end;
        self.collect();
    }

    pub fn sent(&mut self) -> Vec<Command> {
        self.collect();
        let effects = std::mem::take(&mut self.effects);
        effects.into_iter().filter_map(|e| if let Effect::Send(c) = e { Some(c) } else { None }).collect()
    }

    /// What the service was asked to do.
    pub fn errands(&mut self) -> Vec<Errand> {
        self.collect();
        let effects = std::mem::take(&mut self.effects);
        effects.into_iter().filter_map(|e| if let Effect::Ask(_, errand) = e { Some(errand) } else { None }).collect()
    }

    pub fn scene(&self) -> Scene {
        self.app.scene(self.now)
    }

    /// What the phone and its drawer show.
    pub fn look(&self) -> String {
        let sheets = self.app.sheets(self.now);
        let look = |kind| sheets.iter().find(|s| s.kind == kind).map(|s| &s.look);
        format!("{:?} {:?}", look(Kind::Phone).expect("the phone is visible"), look(Kind::Drawer))
    }

    pub fn picture(&self) -> Rect {
        self.app.picture_place(self.now)
    }

    /// A place on the desktop from a place on the picture (0 to 1).
    pub fn on(&self, x: f32, y: f32) -> Point {
        let p = self.picture();
        point(p.x + x * p.w, p.y + y * p.h)
    }

    pub fn contact(&mut self, contact: Contact, phase: Phase, at: Point) {
        self.app.contact(contact, phase, at, self.now);
        self.collect();
    }

    pub fn click(&mut self, contact: Contact, at: Point) {
        self.contact(contact, Phase::Down, at);
        self.wait(0.03);
        self.contact(contact, Phase::Up, at);
        self.wait(0.12);
    }

    pub fn swipe(&mut self, contact: Contact, from: Point, to: Point) {
        self.contact(contact, Phase::Down, from);
        for i in 1..=20 {
            self.wait(0.01);
            self.contact(contact, Phase::Move, from + (to - from) * (i as f32 / 20.0));
        }
        self.contact(contact, Phase::Up, to);
        self.wait(0.1);
    }

    pub fn key(&mut self, scan: u16, code: u16, down: bool) -> bool {
        let translate = self.app.key(Key { scan, code, down, altgr: false }, false, self.now);
        self.collect();
        translate
    }

    pub fn state(&mut self, state: State) {
        self.app.news(News::State(state), self.now);
        self.wait(0.8);
    }

    /// Whether anything that is there says this.
    pub fn says(&self, words: &str) -> bool {
        self.look().contains(words)
    }

    pub fn has(&self, control: Control) -> bool {
        self.app.buttons(self.now).iter().any(|b| b.0 == control)
    }

    /// The middle of a button.
    pub fn button(&self, control: Control) -> Point {
        let found = self.app.buttons(self.now).into_iter().find(|b| b.0 == control);
        found.unwrap_or_else(|| panic!("no button {control:?}")).2.center()
    }

    /// The drawer, all the way out.
    pub fn open_drawer(&mut self) {
        if !self.has(Control::Drawer(Press::More)) {
            let grip = self.button(Control::Drawer(Press::Grip));
            self.click(Contact::Left, grip);
            self.wait(1.0);
        }
    }

    /// The menu with everything that has no button of its own.
    pub fn open_menu(&mut self, contact: Contact) {
        self.open_drawer();
        let more = self.button(Control::Drawer(Press::More));
        self.click(contact, more);
        self.wait(0.2);
    }

    /// The mouse on a place of the bar without a button, with the bar fully there.
    pub fn point_at_bar(&mut self) -> Point {
        let bar = self.scene().bar;
        let at = bar.center();
        self.app.hover(Some(at), self.now);
        self.wait(0.6);
        at
    }
}
