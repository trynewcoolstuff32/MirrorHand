// SPDX-License-Identifier: FSL-1.1-MIT
//! The main window: what is connected, files, skills, and what an AI may do. It stands beside the mirror and does not
//! need it.
//!
//! `Home` decides everything and knows no window: what happens and the time go in, looks and effects come out. The real
//! window around it is in `window.rs`, on a thread of its own, so that it can never hold up the picture of the iPhone.

pub mod art;
pub mod data;
mod files;
pub mod flow;
pub mod item;
pub mod look;
mod pages;
pub mod scenes;
mod setup;
pub mod sign;
mod skills;

use std::collections::HashMap;
use std::path::PathBuf;

use serde_json::{Value, json};
use windows::core::Result;

use files::Files;
pub use files::{File, Shared};
use item::{Form, Item, Sheet};
use look::Look;
use setup::Setup;
use sign::Sign;
use skills::Skills;

use crate::anim::{Fade, Time};
use crate::api::{Errand, Word};
use crate::app::Env;
use crate::arrival::Image;
use crate::control::{Answer, Refusal};
use crate::frames::{Header, Status};
use crate::geometry::{Point, Rect, point, rect};
use crate::menu::{Entry, Menu};
use crate::text::Lettering;
use crate::theme;
use crate::theme::home as t;
use crate::theme::home::Colors;
use crate::words;
use data::{Client, Connection, State, Trial};

/// A page of the window.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum Page {
    #[default]
    Phone,
    /// Mouse and keyboard, a page behind the first one.
    Input,
    Files,
    Skills,
    Access,
    History,
    Settings,
}

impl Page {
    pub const ALL: [Page; 7] = [Page::Phone, Page::Input, Page::Files, Page::Skills, Page::Access, Page::History, Page::Settings];
    /// By the name it has on the command line.
    pub fn named(name: &str) -> Option<Page> {
        let names = ["phone", "input", "files", "skills", "access", "history", "settings"];
        names.iter().position(|n| *n == name).map(|i| Page::ALL[i])
    }

    /// Those in the list at the left.
    const LISTED: [(Page, Sign); 6] = [
        (Page::Phone, Sign::Phone),
        (Page::Files, Sign::Folder),
        (Page::Skills, Sign::Bolt),
        (Page::Access, Sign::Prompt),
        (Page::History, Sign::Clock),
        (Page::Settings, Sign::Gear),
    ];
}

/// The switches on the page with the settings, and one on that with the AI.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Setting {
    Autostart,
    AutoConnect,
    Sound,
    AiFrame,
    Notify,
    Notices,
    Journal,
    AskToSend,
}

/// What a press does.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Does {
    Go(Page),
    Back,
    Mirror,
    More,
    Disconnect,
    Solve,
    PhoneLink,
    Try,
    Add,
    Pick(usize),
    Folder,
    Share,
    ToPhone,
    Skill(usize),
    Input(usize),
    Edit,
    Start,
    Stop,
    Manage,
    Access,
    Client(usize),
    Clear,
    Set(Setting),
    AllSettings,
    Minimize,
    Maximize,
    Close,
}

/// What shall happen outside.
#[derive(Clone, Debug, PartialEq)]
pub enum Effect {
    Ask(u64, Errand),
    Cancel(u64),
    /// The window with the iPhone to the front.
    Mirror,
    /// Ends the connection with the iPhone.
    Disconnect,
    /// A file, or an address of Windows.
    Open(PathBuf),
    Reveal(Vec<PathBuf>),
    /// The person chooses files, and `add` gets them.
    Choose,
    /// The share choice of Windows for these files. `shared` hears what becomes of it.
    Share(Vec<PathBuf>),
    /// Make a picture of this file, and call `pictured` with it.
    Picture(PathBuf),
    /// Into the text field, in place of what stands there.
    Write(String),
    /// Read aloud, for those who do not see it.
    Say(String),
    Minimize,
    Maximize,
    Close,
}

/// Keys that mean something here.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Key {
    Tab,
    BackTab,
    Enter,
    Escape,
    Up,
    Down,
    Left,
    Right,
    Home,
    End,
    PageUp,
    PageDown,
    Delete,
    All,
    /// Alt and the left arrow, or its own key.
    Back,
}

/// How a press chooses in a list.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Held {
    pub shift: bool,
    pub ctrl: bool,
}

/// Where the real text field lies, and how it looks.
#[derive(Clone, Debug, PartialEq)]
pub struct Writing {
    /// In pixels of the window.
    pub place: Rect,
    pub hint: String,
    pub name: String,
}

/// What an answer is for.
#[derive(Clone, Debug, PartialEq)]
enum Asked {
    Skills,
    Skill(String),
    Run,
    Clients,
    Client,
    Connections,
    Values,
    /// A setting was changed.
    Changed,
    Try,
    ToPhone,
    Access,
    Nothing,
}

/// A list that rolls.
#[derive(Clone, Copy, Debug)]
struct Roll {
    at: Fade,
    /// How far it can go, as the last look has found out.
    most: f32,
}

impl Default for Roll {
    fn default() -> Roll {
        Roll { at: Fade::at(0.0), most: 0.0 }
    }
}

pub struct Home {
    letters: Lettering,
    env: Env,
    size: (u32, u32),
    scale: f32,
    filled: bool,
    page: Page,
    turned: Fade,
    hover: Option<Does>,
    pressed: Option<Does>,
    /// A finger has pressed it, which may still turn out to roll the page.
    touched: bool,
    held: Held,
    lights: HashMap<Does, Fade>,
    focus: Option<Does>,
    /// The keyboard is in use, so its place is to be seen.
    focus_seen: bool,
    menu: Option<Menu<Does>>,
    rolls: HashMap<Page, Roll>,
    /// What the page looks like now, for the mouse and the keyboard.
    items: Vec<Item>,
    header: Header,
    /// The number of the picture that was drawn last.
    picture: u64,
    ratio: f32,
    state: State,
    /// The service has said something at all.
    heard: bool,
    /// The name of this PC, as the iPhone lists it.
    pc: String,
    /// The clock on the wall, in seconds since 1970, when the other clock stood at zero.
    wall: i64,
    setup: Setup,
    files: Files,
    skills: Skills,
    clients: Option<Vec<Client>>,
    /// The program that is just being connected or not any more.
    changing: Option<usize>,
    connections: Option<Vec<Connection>>,
    values: Value,
    message: Option<(String, Time)>,
    tickets: u64,
    asked: HashMap<u64, Asked>,
    out: Vec<Effect>,
}

impl Home {
    pub fn new(env: Env, letters: Lettering, pc: String) -> Home {
        Home {
            letters,
            env,
            size: (t::SIZE.0 as u32, t::SIZE.1 as u32),
            scale: 1.0,
            filled: false,
            page: Page::Phone,
            turned: Fade::at(1.0),
            hover: None,
            pressed: None,
            touched: false,
            held: Held::default(),
            lights: HashMap::new(),
            focus: None,
            focus_seen: false,
            menu: None,
            rolls: HashMap::new(),
            items: Vec::new(),
            header: Header::default(),
            picture: 0,
            ratio: 1284.0 / 2778.0,
            state: State::default(),
            heard: false,
            pc,
            wall: std::time::SystemTime::UNIX_EPOCH.elapsed().map_or(0, |e| e.as_secs() as i64) - crate::clock::now() as i64,
            setup: Setup::default(),
            files: Files::default(),
            skills: Skills::default(),
            clients: None,
            changing: None,
            connections: None,
            values: Value::Null,
            message: None,
            tickets: 0,
            asked: HashMap::new(),
            out: Vec::new(),
        }
    }

    pub fn take(&mut self) -> Vec<Effect> {
        std::mem::take(&mut self.out)
    }

    fn words(&self) -> &'static words::Home {
        self.env.language.words().main_window
    }

    /// Sets the clock on the wall, for pictures that shall always look the same.
    pub fn wall(&mut self, seconds: i64) {
        self.wall = seconds;
    }

    pub fn page(&self) -> Page {
        self.page
    }

    /// The window has another size, or stands on another monitor.
    pub fn resized(&mut self, size: (u32, u32), scale: f32, filled: bool) {
        (self.size, self.scale, self.filled) = (size, scale, filled);
        self.menu = None;
    }

    pub fn environment(&mut self, env: Env) {
        self.env = env;
        self.menu = None;
    }

    fn units(&self) -> (f32, f32) {
        (self.size.0 as f32 / self.scale, self.size.1 as f32 / self.scale)
    }

    fn side(&self) -> f32 {
        let [least, most] = t::SIDE_LIMITS;
        (self.units().0 * t::SIDE).clamp(least, most)
    }

    /// Where a page has its content, from its first line to the lower edge.
    fn area(&self) -> Rect {
        let (w, h) = self.units();
        let x = self.side() + t::LEFT;
        let room = w - t::RIGHT - x;
        // Across a whole large monitor nobody would find the end of a line that belongs to its beginning.
        let wide = room.min(t::WIDEST);
        rect(x + ((room - wide) / 2.0).floor(), 0.0, wide, h)
    }

    // ---- Pages

    /// Shows a page, and asks for what stands on it. `skill` counts for the page of the skills only.
    pub fn go(&mut self, page: Page, now: Time) {
        let leaves = self.page != page || self.skills.open.is_some();
        self.menu = None;
        self.skills.open = None;
        self.page = page;
        if leaves {
            self.turn(now);
        }
        match page {
            Page::Phone => self.ask(Asked::Clients, "GET", "/v1/clients", Value::Null),
            Page::Input => self.setup.begin(&self.state),
            Page::Files => {}
            Page::Skills => self.ask(Asked::Skills, "GET", "/v1/skills", Value::Null),
            Page::Access => {
                self.ask(Asked::Clients, "GET", "/v1/clients", Value::Null);
                self.ask(Asked::Values, "GET", "/v1/settings", Value::Null);
            }
            Page::History => self.ask(Asked::Connections, "GET", "/v1/connections", Value::Null),
            Page::Settings => self.ask(Asked::Values, "GET", "/v1/settings", Value::Null),
        }
    }

    /// The new page comes in softly, unless the person does not want movement.
    fn turn(&mut self, now: Time) {
        self.turned = Fade::at(if self.env.motion { 0.0 } else { 1.0 });
        self.turned.aim(1.0, now, t::TURNS);
        self.pressed = None;
        self.light(None, now);
        self.focus = None;
        self.rolls.remove(&self.page);
    }

    // ---- What other parts say

    /// The state of the shared memory with the pictures.
    pub fn header(&mut self, header: &Header) {
        self.header = header.clone();
        if header.size.1 > 0 {
            self.ratio = header.size.0 as f32 / header.size.1 as f32;
        }
    }

    /// A new picture of the iPhone is there to be drawn.
    pub fn pictured_live(&mut self, count: u64) {
        self.picture = count;
    }

    /// Whether anybody would see the picture.
    pub fn wants_picture(&self) -> bool {
        self.page == Page::Phone
    }

    /// The picture is live just now.
    fn mirrored(&self) -> bool {
        self.header.status == Status::Running
    }

    pub fn word(&mut self, word: Word, now: Time) {
        match word {
            Word::Event(name, value) => match name.as_str() {
                "state" => self.told(State::of(&value), now),
                "share" => self.files.moves(&value),
                "received" => {
                    let files = value["files"].as_array().into_iter().flatten().filter_map(|f| Some(PathBuf::from(f["path"].as_str()?)));
                    self.add(files.collect(), now);
                }
                _ => {}
            },
            Word::Gone => self.heard = false,
            Word::Done(ticket, _, answer) => {
                if let Some(asked) = self.asked.remove(&ticket) {
                    self.answered(asked, answer, now);
                }
            }
        }
    }

    fn told(&mut self, state: State, now: Time) {
        // What was asked before the service was there has got no answer.
        if !std::mem::replace(&mut self.heard, true) {
            self.go_again(now);
        }
        self.state = state;
        self.setup.told(&self.state, now);
    }

    /// Asks once more for what the page shows.
    fn go_again(&mut self, _now: Time) {
        let open = self.skills.open.clone();
        self.ask(Asked::Clients, "GET", "/v1/clients", Value::Null);
        match self.page {
            Page::Skills => self.ask(Asked::Skills, "GET", "/v1/skills", Value::Null),
            Page::History => self.ask(Asked::Connections, "GET", "/v1/connections", Value::Null),
            Page::Settings | Page::Access => self.ask(Asked::Values, "GET", "/v1/settings", Value::Null),
            _ => {}
        }
        self.skills.open = open;
    }

    fn ask(&mut self, asked: Asked, method: &'static str, path: impl Into<String>, body: Value) {
        self.ask_long(asked, method, path, body, 30);
    }

    /// `patience`: seconds until nobody believes in an answer any more.
    fn ask_long(&mut self, asked: Asked, method: &'static str, path: impl Into<String>, body: Value, patience: u64) -> u64 {
        self.tickets += 1;
        self.asked.insert(self.tickets, asked);
        self.out.push(Effect::Ask(self.tickets, Errand::Call { method, path: path.into(), body, patience }));
        self.tickets
    }

    fn answered(&mut self, asked: Asked, answer: Answer, now: Time) {
        let good = match (asked, answer) {
            (Asked::Try, answer) => return self.tried(answer, now),
            (Asked::Run, answer) => return self.ran(answer, now),
            (Asked::ToPhone, answer) => return self.is_there(answer, now),
            // Only asked to fill a page. What is missing there is seen, and says enough.
            (Asked::Skills | Asked::Skill(_) | Asked::Clients | Asked::Connections | Asked::Values, Err(_)) => return,
            (asked, Err(refusal)) => {
                match asked {
                    Asked::Access => self.state.paused = !self.state.paused,
                    Asked::Client => self.changing = None,
                    _ => {}
                }
                self.ask(Asked::Values, "GET", "/v1/settings", Value::Null);
                return self.refuse(&refusal, now);
            }
            (asked, Ok(good)) => (asked, good),
        };
        match good {
            (Asked::Skills, value) => self.skills_are(data::Skill::all(&value)),
            (Asked::Skill(name), value) => self.skill_is(&name, &value),
            (Asked::Clients, value) => self.clients = Some(Client::all(&value)),
            (Asked::Client, value) => {
                let before = self.clients.replace(Client::all(&value));
                self.changed_client(before.unwrap_or_default(), now);
            }
            (Asked::Connections, value) => self.connections = Some(Connection::all(&value)),
            (Asked::Values | Asked::Changed, value) => self.values = value,
            _ => {}
        }
    }

    /// A program that has just been connected notices it only after a restart. That has to be said once.
    fn changed_client(&mut self, before: Vec<Client>, now: Time) {
        let Some(index) = self.changing.take() else { return };
        let Some(client) = self.clients.as_ref().and_then(|c| c.get(index)) else { return };
        let was = before.get(index).is_some_and(|c| c.connected && !c.outdated);
        let german = self.env.language == words::Language::German;
        let restart = client.restart[usize::from(!german)].clone();
        if client.connected && !was && !restart.is_empty() {
            self.say(restart, now);
        }
    }

    // ---- What is said

    fn say(&mut self, text: impl Into<String>, now: Time) {
        let text = text.into();
        if !text.is_empty() {
            self.out.push(Effect::Say(text.clone()));
            self.message = Some((text, now));
        }
    }

    /// Why something did not work, in the words of the service, or in ours where it says none.
    fn refuse(&mut self, refusal: &Refusal, now: Time) {
        let words = self.env.language.words();
        let text = match refusal.code.as_str() {
            "NOT_RUNNING" => self.words().not_there,
            "NO_BLUETOOTH" => words.no_bluetooth,
            "NO_PICTURE" => words.no_picture,
            "HUMAN_IN_CONTROL" => words.took_over,
            "UNKNOWN_RESULT" => words.unknown,
            _ if refusal.detail.is_empty() => words.failed,
            _ => &refusal.detail,
        };
        self.say(text, now);
    }

    // ---- The mouse, a finger, the keyboard. Places are pixels of the window.

    fn unit(&self, at: Point) -> Point {
        at * (1.0 / self.scale)
    }

    fn found(&self, at: Point) -> Option<Does> {
        let at = self.unit(at);
        self.items.iter().rev().find(|i| i.takes(at)).filter(|i| !i.dead).and_then(|i| i.does)
    }

    pub fn hover(&mut self, at: Option<Point>, now: Time) {
        if let Some(menu) = &mut self.menu {
            menu.at = at.and_then(|at| menu.find(at));
            self.light(None, now);
            return;
        }
        let found = at.and_then(|at| self.found(at));
        self.light(found, now);
    }

    fn light(&mut self, found: Option<Does>, now: Time) {
        if self.hover == found {
            return;
        }
        let seconds = |on: bool| if self.env.motion { if on { t::LIGHT_UP } else { t::LIGHT_UP * 1.8 } } else { 0.0 };
        let (up, down) = (seconds(true), seconds(false));
        if let Some(old) = std::mem::replace(&mut self.hover, found) {
            self.lights.entry(old).or_insert(Fade::at(1.0)).aim(0.0, now, down);
        }
        if let Some(new) = found {
            self.lights.entry(new).or_insert(Fade::at(0.0)).aim(1.0, now, up);
        }
    }

    /// A finger comes down, or the left button.
    pub fn press(&mut self, at: Point, held: Held, now: Time) {
        self.begin(at, held, now);
        // In a list the choice is there at once, as in Explorer.
        if let Some(Does::Pick(index)) = self.pressed {
            self.files.pick(index, held);
        }
    }

    /// A finger goes down. What it chooses in a list waits until it lifts: it may only want to roll the list.
    pub fn touch(&mut self, at: Point, now: Time) {
        self.begin(at, Held::default(), now);
        self.touched = true;
    }

    fn begin(&mut self, at: Point, held: Held, now: Time) {
        self.touched = false;
        self.focus_seen = false;
        self.held = held;
        if self.menu.is_some() {
            return;
        }
        self.pressed = self.found(at);
        if self.pressed.is_some() {
            self.focus = self.pressed;
        }
        if !matches!(self.pressed, Some(Does::Input(_))) {
            self.leave_field(now);
        }
    }

    pub fn release(&mut self, at: Point, now: Time) {
        if let Some(mut menu) = self.menu.take() {
            if let Some(index) = menu.find(at) {
                menu.at = Some(index);
                menu.chosen().into_iter().for_each(|does| self.does(does, now));
            }
            return;
        }
        let pressed = self.pressed.take();
        if let Some(does) = pressed.filter(|p| self.found(at) == Some(*p) && (self.touched || !matches!(p, Does::Pick(_)))) {
            self.does(does, now);
        }
    }

    /// The finger rolls the page, or the button was let go elsewhere.
    pub fn cancel(&mut self) {
        self.pressed = None;
    }

    pub fn double(&mut self, at: Point) {
        if let Some(Does::Pick(index)) = self.found(at) {
            self.out.extend(self.files.at(index).map(|f| Effect::Open(f.path.clone())));
        }
    }

    /// Whether the window can be moved by this place, like by a title bar.
    pub fn moves_by(&self, at: Point) -> bool {
        let unit = self.unit(at);
        self.menu.is_none() && unit.y < t::HEAD && self.found(at).is_none()
    }

    /// The button of the window at this place.
    pub fn button(&self, at: Point) -> Option<Does> {
        self.found(at).filter(|d| matches!(d, Does::Minimize | Does::Maximize | Does::Close))
    }

    /// Where the button lies that shows the layouts of Windows 11 above it.
    pub fn place_of(&self, does: Does) -> Option<Rect> {
        self.items.iter().find(|i| i.does == Some(does)).map(|i| i.place.times(self.scale))
    }

    /// Up is positive, in units.
    pub fn wheel(&mut self, units: f32, smooth: bool, now: Time) {
        let motion = self.env.motion && smooth;
        let roll = self.rolls.entry(self.page).or_default();
        let to = (roll.at.target() - units).clamp(0.0, roll.most);
        if motion {
            roll.at.aim(to, now, t::ROLLS);
        } else {
            roll.at = Fade::at(to);
        }
        self.menu = None;
    }

    fn rolled(&self, now: Time) -> f32 {
        self.rolls.get(&self.page).map_or(0.0, |r| r.at.value(now).min(r.most).round())
    }

    /// Everything the keyboard can reach, in its order.
    fn reachable(&self) -> Vec<Does> {
        let mut all: Vec<Does> = Vec::new();
        let buttons = |d: &Does| matches!(d, Does::Minimize | Does::Maximize | Does::Close);
        for does in self.items.iter().filter(|i| !i.dead).filter_map(|i| i.does).filter(|d| !buttons(d)) {
            // Of a list only one is on the way; the arrows go on from there.
            let same = all.iter().any(|a| matches!((a, does), (Does::Pick(_), Does::Pick(_)) | (Does::Go(_), Does::Go(_))) || *a == does);
            if !same {
                all.push(does);
            }
        }
        let place = |all: &mut Vec<Does>, of: fn(&Does) -> bool, wanted: Option<Does>| {
            if let (Some(at), Some(wanted)) = (all.iter().position(of), wanted) {
                all[at] = wanted;
            }
        };
        let focused = self.focus;
        let page = if self.page == Page::Input { Page::Phone } else { self.page };
        place(&mut all, |d| matches!(d, Does::Go(_)), focused.filter(|d| matches!(d, Does::Go(_))).or(Some(Does::Go(page))));
        place(&mut all, |d| matches!(d, Does::Pick(_)), self.files.anchor().map(Does::Pick));
        all
    }

    /// True if it meant something here.
    pub fn key(&mut self, key: Key, held: Held, now: Time) -> bool {
        self.held = held;
        if let Some(menu) = &mut self.menu {
            match key {
                Key::Up | Key::BackTab => menu.step(false),
                Key::Down | Key::Tab => menu.step(true),
                Key::Enter => {
                    let chosen = menu.chosen();
                    self.menu = None;
                    chosen.into_iter().for_each(|does| self.does(does, now));
                }
                Key::Escape | Key::Left => self.menu = None,
                _ => {}
            }
            return true;
        }
        self.focus_seen = true;
        match key {
            Key::Tab | Key::BackTab => {
                let all = self.reachable();
                if all.is_empty() {
                    return true;
                }
                let at = self.focus.and_then(|f| all.iter().position(|d| *d == f));
                let next = match (at, key == Key::Tab) {
                    (None, true) => 0,
                    (None, false) => all.len() - 1,
                    (Some(at), true) => (at + 1) % all.len(),
                    (Some(at), false) => (at + all.len() - 1) % all.len(),
                };
                self.reach(all[next], now);
            }
            Key::Enter => match self.focus {
                Some(Does::Input(_)) | None => return false,
                Some(does) => self.does(does, now),
            },
            Key::Escape | Key::Back => {
                if self.page == Page::Input || self.skills.open.is_some() {
                    self.does(Does::Back, now);
                } else {
                    self.focus = None;
                }
            }
            Key::Up | Key::Down | Key::Home | Key::End => return self.along(key, held, now),
            Key::Left | Key::Right => {}
            Key::PageUp => self.wheel(self.area().h * 0.7, true, now),
            Key::PageDown => self.wheel(-self.area().h * 0.7, true, now),
            Key::Delete if self.page == Page::Files => self.files.remove(),
            Key::All if self.page == Page::Files => self.files.pick_all(),
            Key::Delete | Key::All => return false,
        }
        true
    }

    /// The arrows, inside of a list.
    fn along(&mut self, key: Key, held: Held, now: Time) -> bool {
        match self.focus {
            Some(Does::Go(here)) => {
                let all = Page::LISTED.map(|l| l.0);
                let at = all.iter().position(|p| *p == here).unwrap_or(0);
                let to = match key {
                    Key::Up => at.saturating_sub(1),
                    Key::Down => (at + 1).min(all.len() - 1),
                    Key::Home => 0,
                    _ => all.len() - 1,
                };
                self.go(all[to], now);
                self.focus = Some(Does::Go(all[to]));
                true
            }
            Some(Does::Pick(_)) if !self.files.is_empty() => {
                let at = self.files.anchor().unwrap_or(0);
                let to = match key {
                    Key::Up => at.saturating_sub(1),
                    Key::Down => (at + 1).min(self.files.len() - 1),
                    Key::Home => 0,
                    _ => self.files.len() - 1,
                };
                self.files.pick(to, held);
                self.reach(Does::Pick(to), now);
                true
            }
            _ => {
                match key {
                    Key::Up => self.wheel(40.0, true, now),
                    Key::Down => self.wheel(-40.0, true, now),
                    Key::Home => self.wheel(1e6, true, now),
                    _ => self.wheel(-1e6, true, now),
                }
                true
            }
        }
    }

    /// The keyboard goes there, and the list rolls so far that it is seen.
    pub fn reach(&mut self, does: Does, now: Time) {
        self.focus = Some(does);
        if let Does::Input(index) = does {
            self.enter_field(index, now);
        } else {
            self.leave_field(now);
        }
        let Some(item) = self.items.iter().find(|i| i.does == Some(does)) else { return };
        if let Some(within) = item.within {
            let (above, below) = (within.y - item.place.y, item.place.bottom() - within.bottom());
            if above > 0.0 {
                self.wheel(above + 6.0, true, now);
            } else if below > 0.0 {
                self.wheel(-below - 6.0, true, now);
            }
        }
    }

    /// The window got or lost the keyboard.
    pub fn focused(&mut self, here: bool) {
        if !here {
            (self.menu, self.pressed) = (None, None);
        }
    }

    // ---- What a press does

    pub fn does(&mut self, does: Does, now: Time) {
        match does {
            Does::Go(page) => self.go(page, now),
            Does::Back => {
                let to = if self.page == Page::Input { Page::Phone } else { self.page };
                self.go(to, now);
            }
            Does::Mirror => self.out.push(Effect::Mirror),
            Does::More => self.open_menu(),
            Does::Disconnect => self.out.push(Effect::Disconnect),
            Does::Solve => self.studio("doctor"),
            Does::PhoneLink => self.out.push(Effect::Open("ms-settings:mobile-devices-addphone-direct".into())),
            Does::Try => self.start_try(now),
            Does::Add => self.out.push(Effect::Choose),
            Does::Pick(index) => self.files.pick(index, self.held),
            Does::Folder => self.out.extend(self.files.folder().map(Effect::Reveal)),
            Does::Share => self.share(now),
            Does::ToPhone => self.send_to_phone(now),
            Does::Skill(index) => self.open_skill(index, now),
            Does::Input(index) => self.enter_field(index, now),
            Does::Edit | Does::Manage => self.studio("skills"),
            Does::Start => self.run_skill(now),
            Does::Stop => self.stop_skill(now),
            Does::Access => {
                let path = if self.state.paused { "/v1/resume" } else { "/v1/pause" };
                self.state.paused = !self.state.paused;
                self.ask(Asked::Access, "POST", path, json!({}));
            }
            Does::Client(index) => {
                let Some(client) = self.clients.as_ref().and_then(|c| c.get(index)).filter(|_| self.changing.is_none()) else { return };
                let what = if client.connected && !client.outdated { "disconnect" } else { "connect" };
                let path = format!("/v1/clients/{}/{what}", client.id);
                self.changing = Some(index);
                self.ask(Asked::Client, "POST", path, json!({}));
            }
            Does::Clear => self.ask(Asked::Connections, "DELETE", "/v1/connections", Value::Null),
            Does::Set(setting) => self.set(setting),
            Does::AllSettings => self.studio("settings"),
            Does::Minimize => self.out.push(Effect::Minimize),
            Does::Maximize => self.out.push(Effect::Maximize),
            Does::Close => self.out.push(Effect::Close),
        }
    }

    fn studio(&mut self, page: &'static str) {
        self.ask(Asked::Nothing, "POST", "/v1/studio", json!({"page": page, "show": true}));
    }

    /// The menu under the three dots.
    fn open_menu(&mut self) {
        let words = self.words();
        let Some(under) = self.place_of(Does::More) else { return };
        let mut entries = vec![Entry::new(Does::Go(Page::Input), words.set_up_input, ""), Entry::new(Does::Solve, words.solve, "")];
        if self.mirrored() || self.state.bluetooth {
            entries.push(Entry::Line);
            entries.push(Entry::new(Does::Disconnect, words.disconnect, ""));
        }
        let area = rect(0.0, 0.0, self.size.0 as f32, self.size.1 as f32).inset(8.0 * self.scale);
        self.menu = Menu::new(entries, under, area, self.scale, false, &self.letters).ok();
        if let Some(menu) = self.menu.as_mut().filter(|_| self.focus_seen) {
            menu.step(true);
        }
    }

    // ---- Time

    pub fn tick(&mut self, now: Time) {
        if self.message.as_ref().is_some_and(|m| now >= m.1 + t::MESSAGE_FOR) {
            self.message = None;
        }
        self.lights.retain(|_, light| light.target() > 0.0 || !light.rests(now));
        self.go_on(now);
        self.files_pictured();
    }

    /// Something moves, so the next picture is wanted as soon as the monitor takes one.
    pub fn animates(&self, now: Time) -> bool {
        !self.turned.rests(now) || self.lights.values().any(|l| !l.rests(now)) || self.rolls.values().any(|r| !r.at.rests(now))
    }

    /// When something changes by itself, if nothing happens before.
    pub fn next(&self, now: Time) -> Option<Time> {
        let message = self.message.as_ref().map(|m| m.1 + t::MESSAGE_FOR);
        // The marks go around in eight steps, and nobody sees more.
        let wheel = self.waits().then(|| now + f64::from(1.0 / (8.0 * t::WAITING)));
        [message, wheel, self.setup.next(now)].into_iter().flatten().reduce(Time::min)
    }

    /// The marks turn somewhere on this page.
    fn waits(&self) -> bool {
        self.page == Page::Input && self.setup.waits(&self.state)
            || self.skills.runs() && self.page == Page::Skills
            || self.files.goes() && self.page == Page::Files
    }

    fn turning(&self, now: Time) -> f32 {
        if self.env.motion { ((now * f64::from(t::WAITING) * 8.0).floor() / 8.0).rem_euclid(1.0) as f32 } else { 0.0 }
    }

    // ---- What there is to see

    /// The colours of the window.
    pub fn colors(&self) -> Colors {
        match self.env.surface {
            theme::LIGHT => t::LIGHT,
            theme::DARK => t::DARK,
            other => t::contrast(&other),
        }
    }

    pub fn look(&mut self, now: Time) -> Look {
        let letters = self.letters.clone();
        let (frame, page) = (self.frame(&letters), self.content(&letters, now));
        let lit = |items: Vec<Item>| -> Vec<Item> {
            let light = |i: &Item| match i.does.filter(|_| !i.dead) {
                Some(does) if self.pressed == Some(does) && self.hover == Some(does) => 2.0,
                Some(does) => self.lights.get(&does).map_or(0.0, |l| l.value(now)),
                None => 0.0,
            };
            items.into_iter().map(|i| Item { light: light(&i), ..i }).collect()
        };
        let (frame, page) = (lit(frame), lit(page));
        let focus = self.focus.filter(|f| self.focus_seen && !matches!(f, Does::Input(_)));
        let focus = focus.and_then(|f| frame.iter().chain(&page).find(|i| i.does == Some(f))).and_then(Item::seen);
        self.items = frame.iter().chain(&page).cloned().collect();
        Look {
            size: self.size,
            scale: self.scale,
            side: self.side(),
            colors: self.colors(),
            surface: self.env.surface,
            glass: self.env.glass,
            picture: page.iter().any(|i| i.form == Form::Live(None)).then_some(self.picture),
            frame,
            page,
            turned: self.turned.value(now),
            focus,
            menu: self.menu.clone(),
        }
    }

    /// What was drawn last, for programs that read the screen aloud.
    pub fn items(&self) -> &[Item] {
        &self.items
    }

    /// What has the keyboard.
    pub fn focus(&self) -> Option<Does> {
        self.focus
    }

    pub fn scale(&self) -> f32 {
        self.scale
    }

    pub fn menu(&self) -> Option<&Menu<Does>> {
        self.menu.as_ref()
    }

    /// The logo, the list of pages, and the buttons of the window.
    fn frame(&self, letters: &Lettering) -> Vec<Item> {
        let words = self.words();
        let (w, h) = self.units();
        let mut sheet = Sheet::new(letters);
        let (x, y) = t::LOGO_AT;
        sheet.put(Item { mute: true, ..Item::new(Form::Logo, Rect::around(point(x, y), t::LOGO, t::LOGO)) });
        sheet.put(Item {
            mute: true,
            ..Item::new(
                Form::Words { font: t::BRAND, tone: item::Tone::Ink, side: item::Side::Left, lines: false },
                rect(t::BRAND_LEFT, y - 16.0, self.side() - t::BRAND_LEFT, 30.0),
            )
            .said(words::NAME)
        });
        let names = [words.my_iphone, words.files, words.skills, words.access, words.history, words.settings];
        let here = if self.page == Page::Input { Page::Phone } else { self.page };
        for (i, ((page, sign), name)) in Page::LISTED.into_iter().zip(names).enumerate() {
            let middle = if page == Page::Settings { h - t::LAST_UP } else { t::PAGES_DOWN + t::PAGES_APART * i as f32 };
            let place = rect(t::PAGE_SIDE, middle - t::PAGE_HIGH / 2.0, self.side() - 2.0 * t::PAGE_SIDE + 0.8, t::PAGE_HIGH);
            sheet.put(Item::new(Form::Page(sign, here == page), place).said(name).does(Does::Go(page)).is(here == page));
        }
        let all = self.env.language.words();
        let (wide, high) = t::BUTTON;
        let buttons = [
            (Form::Minimize, all.minimize, Does::Minimize),
            (Form::Maximize(self.filled), if self.filled { all.restore } else { all.maximize }, Does::Maximize),
            (Form::Close, all.close, Does::Close),
        ];
        for (i, (form, name, does)) in buttons.into_iter().enumerate() {
            let place = rect(w - wide * (3 - i) as f32, 0.0, wide, high);
            sheet.put(Item::new(form, place).named(name).does(does));
        }
        sheet.items
    }

    fn content(&mut self, letters: &Lettering, now: Time) -> Vec<Item> {
        let mut sheet = Sheet::new(letters);
        let area = self.area();
        match self.page {
            Page::Phone => self.phone_page(&mut sheet, area),
            Page::Input => self.input_page(&mut sheet, area, now),
            Page::Files => self.files_page(&mut sheet, area, now),
            Page::Skills if self.skills.open.is_some() => self.skill_page(&mut sheet, area, now),
            Page::Skills => self.skills_page(&mut sheet, area, now),
            Page::Access => self.access_page(&mut sheet, area, now),
            Page::History => self.history_page(&mut sheet, area, now),
            Page::Settings => self.settings_page(&mut sheet, area, now),
        }
        if let Some((text, _)) = &self.message {
            let wide = (sheet.wide(text, t::MESSAGE) + 36.0).min(area.w);
            let place = Rect::around(point(area.center().x, area.bottom() - 74.0), wide, t::MESSAGE_HIGH);
            sheet.put(Item::new(Form::Message, place).said(text.clone()));
        }
        sheet.items
    }

    /// Everything that stands in `within` and is `high` as a whole can roll. Returns how far it has.
    fn rolls(&mut self, within: Rect, high: f32, now: Time) -> f32 {
        let roll = self.rolls.entry(self.page).or_default();
        roll.most = (high - within.h).max(0.0);
        if roll.at.target() > roll.most {
            roll.at = Fade::at(roll.most);
        }
        self.rolled(now)
    }

    /// Files are held over the window, or no longer.
    pub fn held_over(&mut self, over: bool, now: Time) {
        if over && self.page != Page::Files {
            self.go(Page::Files, now);
        }
        self.files.held = over;
    }

    /// The small or the large picture of a file is there.
    pub fn pictured(&mut self, file: &std::path::Path, image: Image) {
        self.files.pictured(file, image);
    }
}

/// Draws the look once, into any target. For scenes and tests.
pub fn draw(look: &Look, canvas: &crate::canvas::Canvas, picture: &crate::phone::Picture) -> Result<()> {
    look.draw(canvas, picture)
}

impl Home {
    fn trial(answer: Answer) -> Trial {
        match answer {
            Ok(value) => Trial::of(&value),
            Err(refusal) => Trial { done: false, code: refusal.code, advice: refusal.detail },
        }
    }
}
