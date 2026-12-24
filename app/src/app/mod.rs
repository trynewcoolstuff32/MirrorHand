// SPDX-License-Identifier: FSL-1.1-MIT
//! What the window does, without a window: events and the time go in, places, looks and commands come out.
//!
//! Everything visible is a function of the state and the time. The window layer asks for it as often as the monitor
//! shows a picture and draws only what differs from last time.

mod arrival;
mod connect;
mod corner;
mod exchange;
mod film;
mod messages;
mod pointer;
mod view;

use std::path::PathBuf;

use serde::Deserialize;
use serde_json::Value;

use crate::anim::{Fade, Feel, Spring, Time};
use crate::api::{Chat, Errand, Word};
use crate::bar::{self, Bar};
use crate::control::{Ask, Button, Command, Mode, News, State};
use crate::frames::{Header, Status};
use crate::geometry::{Point, Rect, point};
use crate::home::Page;
use crate::island::{Fit, Island, Notice, Press};
use crate::keys::{Combo, Keyboard, Shortcut};
use crate::menu::{Entry, Menu};
use crate::phone::{MARGIN, Phone};
use crate::place::{self, Monitor};
use crate::service;
use crate::settings::Settings;
use crate::shared::Shared;
use crate::text::Lettering;
use crate::theme::{self, Surface, motion};
use crate::touch::{Hand, Spot, spot};
use crate::words::{Language, Words, doing};

pub use corner::{Badge, Cause, Writing};
pub use messages::Message;
pub use pointer::{Contact, Cursor, Wheel};
pub use view::{Control, Kind, Look, Sheet};

/// So long the bar stays after the mouse has left.
const BAR_STAYS: f64 = 0.6;
/// Without a mouse nothing keeps the bar there, so it waits longer for a finger.
const BAR_STAYS_TOUCH: f64 = 4.0;

const READY_FOR: f64 = 2.5;
/// Short interruptions on the way to the iPhone are not worth a word.
const MISSING_AFTER: f64 = 4.0;
const HINT_FOR: f64 = 4.0;
const UNKNOWN_FOR: f64 = 3.0;
/// The picture ends a little after the lock button was pressed. What is typed until then would land on the lock screen.
const LOCKS_FOR: f64 = 2.5;
/// So long the dot on the waiting screen breathes. Somebody who comes back later finds it still, and it costs nothing.
const BREATHES_FOR: f64 = 60.0;
/// When a monitor goes, Windows minimizes what stood on it, a little before or after it says so.
const SWEPT_WITHIN: f64 = 5.0;

/// What an iPhone's picture looks like before the first one has arrived.
const USUAL: (u32, u32) = (1284, 2778);
/// The name in the state while the program itself carries something over for the person. That is no AI at work.
const OURSELVES: &str = "MirrorHand";

/// What Windows says about colours, language and movement.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Env {
    pub surface: Surface,
    pub dark: bool,
    /// False if the person has switched animations off.
    pub motion: bool,
    /// The blurred desktop shines through the bar.
    pub glass: bool,
    pub language: Language,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Effect {
    Send(Command),
    /// Something for the service that is no matter of a moment, with a number for its answer.
    Ask(u64, Errand),
    /// The answer to this one is not wanted any more.
    Cancel(u64),
    /// Read the clipboard of this PC and call `paste` with it.
    Paste,
    /// The window with the iPhone to the front, and the keyboard there. Then the same for the card, and for the menu of
    /// the symbol.
    Activate,
    ActivateCard,
    ActivatePopup,
    /// Make a small picture of this file and call `pictured` with it.
    Picture(PathBuf),
    /// With the program that belongs to it.
    Open(PathBuf),
    /// In the folder where they lie.
    Reveal(Vec<PathBuf>),
    /// The mouse takes these files along, into any program. Afterwards `pulled` says what became of them.
    Pull(Vec<PathBuf>),
    /// Keep what the iPhone shows now as a picture, and call `arrived` with it.
    Shoot,
    /// Into the text field, in place of what stands there.
    Write(String),
    /// A message of Windows, and the end of one, by its tag.
    Tell(Message),
    Untell(String),
    Save(Settings),
    /// The main window to the front, with this page.
    Main(Page),
    Quit,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Choice {
    Do(Shortcut),
    Small,
    OnTop,
    Show,
    Hide,
    /// The AI may not work until it is allowed again.
    Pause,
    /// Files from the iPhone, which the person chooses there.
    Receive,
    /// The main window.
    Main(Page),
    /// A page of the browser window, for what the main window does not have.
    Page(&'static str),
    Quit,
}

/// Where the windows are.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Scene {
    pub visible: bool,
    /// The phone with the margin around it that also takes touches.
    pub phone: Rect,
    pub shadow: Rect,
    pub bar: Rect,
    /// How much of the bar and of the menu is there, from 0 to 1.
    pub bar_seen: f32,
    pub menu: Option<Rect>,
    pub menu_seen: f32,
    /// While the phone changes its size, all of it is drawn here, on one surface that does not move.
    pub stage: Option<Rect>,
    pub on_top: bool,
    /// The place moves by itself.
    pub glides: bool,
}

pub struct App {
    pub settings: Settings,
    /// What all parts of MirrorHand share.
    shared: Shared,
    env: Env,
    /// The language of Windows. The person may want another one.
    usual: Language,
    monitors: Vec<Monitor>,
    monitor: Monitor,
    /// When the monitors were last different from before, and when somebody else than the person hid the window.
    monitors_at: Time,
    swept_at: Time,
    letters: Lettering,

    header: Header,
    /// `None`: the control part does not answer.
    state: Option<State>,
    /// When the iPhone has left. `None` until there was one.
    gone_at: Option<Time>,
    /// Why the service does not run. Empty while there is hope.
    trouble: String,
    /// Since when touches cannot arrive.
    cut_off: Option<Time>,
    /// Why, as in `News::WhyNot`.
    why_not: String,
    locked_until: Time,
    hint_until: Time,
    unknown_until: Time,
    answered: Option<Value>,
    /// How much of the frame around what the open question is about is there, and where it is or was.
    framed: Fade,
    frame: [f32; 4],
    /// How far below its usual place the island hangs, so that a question does not cover what it is about.
    drop: Spring,
    /// Size of the screen of the iPhone in the last picture that showed it.
    shape: (u32, u32),
    /// Whether its picture is turned to the left in landscape, as the service says it, until the person knows better.
    turned_left: Option<bool>,
    pictures: u64,
    live: Fade,
    dim: Fade,
    asleep: Fade,
    turned_at: Time,

    /// Middle of the phone and of the mini window at rest.
    center: Point,
    small_center: Point,
    small: bool,
    hidden: bool,
    closing: bool,
    /// The size before the phone was made as large as it can be, and its middle unless it was moved since.
    before: Option<(f32, Option<Point>)>,
    /// The numbers of the phone as it is drawn now.
    now: [Spring; 6],
    seen: Fade,
    /// Empty while nothing changes its size.
    stage: Rect,

    island: Island,
    bar: Fade,
    bar_until: Time,
    /// The mouse is on the phone or its bar, and so far up that the bar shall be there.
    near: bool,
    at_top: bool,
    glow: [Fade; bar::COUNT],
    menu: Option<Menu<Choice>>,
    menu_seen: Fade,

    hand: Hand,
    keyboard: Keyboard,
    pointer: pointer::Pointer,
    dots: [view::Dot; 2],
    corner: corner::Corner,
    exchange: exchange::Exchange,
    film: film::Film,
    connect: connect::Connect,
    /// The name of this PC.
    pc: String,
    arrival: arrival::Arrival,
    /// Bright for a moment, as when a photo is taken.
    flash: Fade,
    /// The number of the last errand.
    ticket: u64,
    out: Vec<Effect>,
}

impl App {
    pub fn new(settings: Settings, env: Env, monitors: Vec<Monitor>, letters: Lettering, now: Time) -> App {
        let first = place::monitor(&monitors, point(0.0, 0.0));
        let wanted = settings.place.map(|p| point(p.0, p.1));
        let monitor = wanted.map_or(first, |p| place::monitor(&monitors, p));
        let work = monitor.work;
        // The first time to the right, where it covers little of what people read.
        let center = wanted.unwrap_or(point(work.right() - work.w * theme::place::FROM_RIGHT, work.center().y));
        let corner = point(work.right(), work.bottom());
        let small_center = settings.small_place.map_or(corner, |p| point(p.0, p.1));
        let mut app = App {
            settings,
            shared: Shared::default(),
            usual: env.language,
            env,
            monitors,
            monitor,
            monitors_at: f64::MIN,
            swept_at: f64::MIN,
            letters: letters.clone(),
            header: Header::default(),
            state: None,
            gone_at: None,
            trouble: String::new(),
            cut_off: Some(now),
            why_not: String::new(),
            locked_until: 0.0,
            hint_until: 0.0,
            unknown_until: 0.0,
            answered: None,
            framed: Fade::at(0.0),
            frame: [0.0; 4],
            drop: Spring::at(0.0),
            shape: USUAL,
            turned_left: None,
            pictures: 0,
            live: Fade::at(0.0),
            dim: Fade::at(0.0),
            asleep: Fade::at(0.0),
            turned_at: now,
            center,
            small_center,
            small: false,
            hidden: true,
            closing: false,
            before: None,
            now: [Spring::at(0.0); 6],
            seen: Fade::at(0.0),
            stage: Rect::default(),
            island: Island::new(letters),
            bar: Fade::at(0.0),
            bar_until: 0.0,
            near: false,
            at_top: false,
            glow: [Fade::at(0.0); bar::COUNT],
            menu: None,
            menu_seen: Fade::at(0.0),
            hand: Hand::default(),
            keyboard: Keyboard::default(),
            pointer: pointer::Pointer::default(),
            dots: [view::Dot::default(); 2],
            corner: corner::Corner::new(first),
            exchange: exchange::Exchange::default(),
            film: film::Film::default(),
            connect: connect::Connect::default(),
            pc: String::new(),
            arrival: arrival::Arrival::new(first),
            flash: Fade::at(0.0),
            ticket: 0,
            out: Vec::new(),
        };
        app.keep_inside();
        app.settle(now, None);
        app.tick(now);
        app
    }

    fn words(&self) -> &'static Words {
        self.env.language.words()
    }

    fn feel(&self, feel: Feel) -> Option<Feel> {
        self.env.motion.then_some(feel)
    }

    fn seconds(&self, seconds: f32) -> f32 {
        if self.env.motion { seconds } else { 0.0 }
    }

    // ---- What other parts say

    /// The state of the shared memory.
    pub fn header(&mut self, header: &Header, now: Time) {
        let was = std::mem::replace(&mut self.header, header.clone());
        let on = |status| if header.status == status { 1.0 } else { 0.0 };
        self.dim.aim(on(Status::Interrupted), now, self.seconds(motion::DIM));
        self.asleep.aim(on(Status::Asleep), now, self.seconds(motion::DIM));
        if header.status != was.status && header.status != Status::Running {
            self.hand.lift(now);
            self.release_keys();
        }
        let gone = matches!(header.status, Status::Missing | Status::Waiting | Status::Connecting);
        if gone && self.is_live() {
            self.live.aim(0.0, now, self.seconds(motion::TAKE_OVER));
            self.turned_at = now;
            self.film_leaves(now);
        }
        self.comes_and_goes(was.status, now);
    }

    /// A new picture is on the graphics card.
    pub fn picture(&mut self, size: (u32, u32), now: Time) {
        self.pictures += 1;
        if !self.is_live() {
            self.live.aim(1.0, now, self.seconds(motion::TAKE_OVER));
            self.turned_at = now;
        }
        if self.is_screen(size, now) {
            let was = self.form();
            let back = self.film_ends(now);
            self.shape = size;
            if ratio(size) != ratio(was) {
                self.reform(back, now);
            }
        }
    }

    pub fn news(&mut self, news: News, now: Time) {
        match news {
            News::State(mut state) => {
                if state.who == OURSELVES {
                    state.who.clear();
                    state.mode = if state.mode == Mode::Ai { Mode::Ready } else { state.mode };
                }
                let connected = state.bluetooth && state.mode != Mode::Offline;
                self.cut_off = if connected { None } else { self.cut_off.or(Some(now)) };
                if state.bluetooth {
                    self.why_not.clear();
                }
                if connected && !self.settings.paired {
                    self.settings.paired = true;
                    self.out.push(Effect::Save(self.saved()));
                }
                if state.ask.is_none() {
                    self.answered = None;
                }
                if self.state.as_ref().is_none_or(|old| old.turned != state.turned) {
                    self.turned(&state.turned, now);
                }
                self.state = Some(state);
                self.trouble.clear();
            }
            News::Answer(command, answer) => self.answered(&command, &answer, now),
            News::WhyNot(why) => self.why_not = why,
            News::Lost => {
                self.state = None;
                self.why_not.clear();
                self.offers(None);
                self.cut_off = Some(now);
                self.nobody_waits();
                self.hand.forget();
                self.keyboard.forget();
            }
            News::Refused(code) => match code.as_str() {
                "NO_BLUETOOTH" => self.hint_until = now + HINT_FOR,
                "UNKNOWN_RESULT" => self.unknown_until = now + UNKNOWN_FOR,
                _ => {}
            },
        }
    }

    /// What became of the service that this window looks after.
    pub fn service(&mut self, news: service::News) {
        // It may fail once or twice for a good reason, as when another one is just about to end.
        const HOPE: usize = 2;
        if let service::News::Ended(times, words) = news
            && times > HOPE
        {
            self.trouble = words;
        }
    }

    /// The settings that all parts share, at the start and whenever somebody has changed them.
    pub fn share(&mut self, shared: Shared, now: Time) {
        self.shared = shared;
        let env = Env { language: self.usual, ..self.env };
        self.environment(env, self.monitors.clone(), now);
    }

    pub fn language(&self) -> Language {
        self.env.language
    }

    /// The key that shows and hides the window in every program.
    pub fn everywhere(&self) -> Option<Combo> {
        self.shared.shortcuts.window
    }

    pub fn environment(&mut self, env: Env, monitors: Vec<Monitor>, now: Time) {
        self.usual = env.language;
        self.env = Env { language: self.shared.language.unwrap_or(env.language), ..env };
        // Without any monitor, as with a closed lid, the window waits where it is.
        if monitors != self.monitors && !monitors.is_empty() {
            self.monitors = monitors;
            self.monitor = place::monitor(&self.monitors, if self.small { self.small_center } else { self.center });
            if let Some((_, center)) = &mut self.before {
                // Still as large as it can be, but where it was is on another monitor.
                *center = None;
                self.settings.size = place::largest(self.form(), &self.monitor);
            }
            self.keep_inside();
            self.settle(now, None);
            self.monitors_at = now;
        }
        self.corner_environment(now);
        self.arrival_environment();
        self.close_menu(now);
        self.unsweep(now);
    }

    /// The computer was asleep.
    pub fn woke(&mut self, now: Time) {
        self.hand.lift(now);
        self.release_keys();
    }

    pub fn focus(&mut self, focused: bool, now: Time) {
        if !focused {
            self.hand.lift(now);
            self.pointer.let_go();
            self.release_keys();
            self.close_menu(now);
        }
        self.pointer.focused = focused;
    }

    fn release_keys(&mut self) {
        let acts = self.keyboard.release();
        self.act(acts, 0.0);
        self.keyboard.forget();
    }

    fn is_live(&self) -> bool {
        self.live.target() > 0.0
    }

    /// Whether a touch would arrive and somebody can see what it does.
    ///
    /// All touches, keys and buttons pass through here. On the lock screen of the iPhone every digit counts as an attempt
    /// at the passcode, so nothing goes out without a live picture.
    fn operable(&mut self, now: Time) -> bool {
        if self.cut_off.is_some() {
            self.hint_until = now + HINT_FOR;
            return false;
        }
        self.is_live() && !self.hidden && self.header.status == Status::Running && now >= self.locked_until
    }

    fn send(&mut self, command: Command) {
        self.out.push(Effect::Send(command));
    }

    /// The number under which the answer comes.
    fn ask(&mut self, errand: Errand) -> u64 {
        self.ticket += 1;
        self.out.push(Effect::Ask(self.ticket, errand));
        self.ticket
    }

    /// Something the service has done, refused or told. `clipboard`: the number of the clipboard of this PC now.
    pub fn word(&mut self, word: Word, clipboard: u32, now: Time) {
        match word {
            Word::Done(ticket, errand, answer) => {
                if !self.exchanged(ticket, &errand, &answer, clipboard, now) {
                    self.done(errand, answer, now);
                }
            }
            Word::Event(name, value) => match name.as_str() {
                "chat" => _ = Chat::deserialize(&value).map(|chat| self.chat_news(chat)),
                "share" => self.on_the_way(&value, now),
                "received" => self.received(&value, now),
                "notice" => self.noticed(&value),
                "message" => self.message(&value),
                "state" => self.offers(Some(&value)),
                _ => {}
            },
        }
    }

    /// Everything that has to be done outside, in order.
    pub fn take(&mut self) -> Vec<Effect> {
        std::mem::take(&mut self.out)
    }

    // ---- What the island says

    fn notice(&self, now: Time) -> Option<Notice> {
        let waits = || self.ai_waits().then_some(Notice::Human);
        if !self.is_live() {
            return self.just_said(now).or_else(waits); // the waiting screen says what is needed
        }
        match self.header.status {
            Status::Interrupted => return Some(Notice::Interrupted),
            Status::Asleep => return waits(), // the phone says the rest itself
            _ => {}
        }
        // A question cannot wait, and what the person does goes before what an AI does.
        let ai = self.state.as_ref().and_then(|s| self.about_ai(s));
        if let Some(notice) = ai.clone().filter(|n| matches!(n, Notice::Asks { .. })).or_else(|| self.exchange_notice(now)).or(ai) {
            return Some(notice);
        }
        if now < self.unknown_until {
            return Some(Notice::Missing(self.words().unknown.into()));
        }
        let missing = self.cut_off.is_some_and(|since| (MISSING_AFTER..MISSING_AFTER + HINT_FOR).contains(&(now - since)));
        if missing || now < self.hint_until {
            let words = self.words();
            let why = if self.state.is_some() { self.why_apart().unwrap_or(words.no_touch) } else { words.no_control };
            return Some(Notice::Missing(why.into()));
        }
        self.film_notice(now).or_else(|| (now - self.turned_at < READY_FOR).then(|| Notice::Ready(self.device_name())))
    }

    /// What the AI asks, as long as nobody has answered.
    fn question<'a>(&self, state: &'a State) -> Option<&'a Ask> {
        state.ask.as_ref().filter(|a| self.answered.as_ref() != Some(&a.id))
    }

    /// The person has taken over, and an AI does nothing until they let it go on.
    fn ai_waits(&self) -> bool {
        self.state.as_ref().is_some_and(|s| s.paused && !s.who.is_empty() && self.question(s).is_none())
    }

    fn about_ai(&self, state: &State) -> Option<Notice> {
        let words = self.words();
        let who = if state.who.is_empty() { words.an_ai.to_owned() } else { state.who.clone() };
        if let Some(ask) = self.question(state) {
            let (yes, no) = self.answers(ask);
            return Some(Notice::Asks { who, question: ask.text.clone(), yes, no });
        }
        match state.mode {
            Mode::Ai | Mode::Approval => {
                let doing = doing(&state.step, &state.what, &state.text, self.env.language);
                Some(Notice::Works { who, doing: if doing.is_empty() { words.thinks.into() } else { doing } })
            }
            Mode::Human if state.paused || !state.who.is_empty() => Some(Notice::Human),
            _ => None,
        }
    }

    /// What stands on the buttons for yes and no.
    fn answers(&self, ask: &Ask) -> (String, String) {
        // The control part writes «Yes» and «No» if the AI gave no words of its own.
        let or = |text: &String, usual: &str, ours: &str| if ["", usual].contains(&text.trim()) { ours.to_owned() } else { text.clone() };
        (or(&ask.yes, "Yes", self.words().yes), or(&ask.no, "No", self.words().no))
    }

    fn device_name(&self) -> String {
        let name = self.header.name.trim();
        if name.is_empty() { "iPhone".into() } else { name.into() }
    }

    fn fit(&self) -> Fit {
        let phone = self.resting_phone();
        let (u, s) = (phone.unit, self.monitor.scale);
        let pill = phone.tall && phone.portrait();
        Fit {
            unit: u,
            text: u.max(theme::island::LEAST_TEXT * s),
            room: phone.screen.w.min(theme::phone::SCREEN * u) - theme::island::BESIDE * u,
            pill,
            tiny: self.small,
        }
    }

    fn pressed(&mut self, press: Press, now: Time) {
        let command = match press {
            Press::Stop => return self.cancel_exchange(now),
            Press::Fetch => return self.fetch(),
            Press::Large | Press::Small => return self.film_large(press == Press::Large, now),
            Press::Pause => Command::Pause,
            Press::Resume => Command::Resume,
            Press::Yes | Press::No => {
                let Some(ask) = self.state.as_ref().and_then(|s| s.ask.as_ref()) else { return };
                // The question goes at once, not only when the other side has confirmed the answer.
                self.answered = Some(ask.id.clone());
                Command::Answer { id: ask.id.clone(), yes: press == Press::Yes }
            }
        };
        self.send(command);
    }

    // ---- Place and size

    /// The phone where and as large as it is going to be, in whole pixels.
    fn resting_phone(&self) -> Phone {
        let (center, unit) = if self.small {
            (self.small_center, theme::place::SMALL * self.monitor.scale)
        } else {
            (self.center, place::unit(self.form(), self.settings.size, &self.monitor))
        };
        let phone = Phone::new(self.form(), unit);
        phone.moved(point((center.x - phone.body.w / 2.0).round(), (center.y - phone.body.h / 2.0).round()))
    }

    fn place(&mut self, body: Rect) {
        if self.small { self.small_center = body.center() } else { self.center = body.center() }
    }

    fn keep_inside(&mut self) {
        let body = self.resting_phone().body;
        self.place(if self.small { place::corner(body, Point::default(), &self.monitor) } else { place::inside(body, &self.monitor) });
    }

    /// Lets the phone go to where it belongs.
    fn settle(&mut self, now: Time, feel: Option<Feel>) {
        let mut goal = self.resting_phone();
        if self.hidden {
            goal = goal.scaled(motion::APPEARS_FROM);
        }
        if feel.is_some() {
            let monitor = |body: Rect| place::monitor(&self.monitors, body.center()).bounds;
            let stage = monitor(goal.body).with(monitor(self.now_body(now)));
            self.stage = if self.stage == Rect::default() { stage } else { self.stage.with(stage) };
        }
        for (spring, goal) in self.now.iter_mut().zip(goal.numbers()) {
            spring.aim(goal, now, feel);
        }
    }

    /// The phone as it is drawn now.
    fn phone_now(&self, now: Time) -> Phone {
        let numbers = self.now.map(|s| s.value(now));
        let tall = Phone::new(self.shape, 1.0).tall;
        if self.staged(now) {
            return Phone::mixed(numbers, tall);
        }
        // Sharp while it only moves.
        Phone::mixed([numbers[0].round(), numbers[1].round(), numbers[2], numbers[3], numbers[4], numbers[5]], tall)
    }

    fn now_body(&self, now: Time) -> Rect {
        self.phone_now(now).body
    }

    /// Whether the phone changes its size or appears, which happens on the stage.
    fn staged(&self, now: Time) -> bool {
        self.pointer.resizes() || !self.seen.rests(now) || self.now[2..].iter().any(|s| !s.rests(now))
    }

    fn set_size(&mut self, size: f32, now: Time) {
        let old = self.resting_phone().body;
        self.before = None;
        self.settings.size = size;
        let new = self.resting_phone().body;
        self.place(place::resized(old, new.w, new.h, &self.monitor));
        self.settle(now, self.feel(motion::RESIZE));
        self.remember();
    }

    /// The size that is visible, which may be less than the wanted one on a small monitor.
    fn size(&self) -> f32 {
        place::unit(self.form(), self.settings.size, &self.monitor) / self.monitor.scale
    }

    fn remember(&mut self) {
        self.settings.place = Some((self.center.x, self.center.y));
        self.settings.small_place = Some((self.small_center.x, self.small_center.y));
        self.out.push(Effect::Save(self.saved()));
    }

    /// What the next start begins with: not with a phone that was only large for a while.
    fn saved(&self) -> Settings {
        let mut settings = self.settings.clone();
        if let Some((size, center)) = self.before {
            settings.size = size;
            settings.place = center.map(|c| (c.x, c.y)).or(settings.place);
        }
        settings
    }

    /// As large as the monitor allows.
    fn is_large(&self) -> bool {
        self.size() >= place::largest(self.form(), &self.monitor) * 0.99
    }

    /// The middle button of the window: as large as the monitor allows, and back to the size and place of before.
    fn toggle_large(&mut self, now: Time) {
        let largest = place::largest(self.form(), &self.monitor);
        self.hand.lift(now);
        if !self.is_large() {
            let before = (self.settings.size, Some(self.center));
            self.set_size(largest, now);
            self.before = Some(before);
        } else {
            let (size, center) = self.before.take().unwrap_or((largest * theme::place::SMALLER, None));
            self.set_size(size, now);
            if let Some(center) = center {
                self.center = center;
                self.keep_inside();
                self.settle(now, self.feel(motion::RESIZE));
            }
        }
        self.remember();
    }

    // ---- Show, hide, small

    pub fn show(&mut self, now: Time) {
        self.appear(now);
        self.out.push(Effect::Activate);
    }

    fn appear(&mut self, now: Time) {
        if self.hidden {
            self.waits_anew();
        }
        self.hidden = false;
        self.swept_at = f64::MIN;
        self.seen.aim(1.0, now, self.seconds(motion::PHONE_IN));
        self.settle(now, self.feel(motion::APPEAR));
        self.hello(now);
    }

    /// The bar shows itself for a moment, so that people find it.
    fn hello(&mut self, now: Time) {
        self.bar_until = self.bar_until.max(now + BAR_STAYS_TOUCH);
    }

    pub fn hide(&mut self, now: Time) {
        self.hidden = true;
        self.swept_at = f64::MIN;
        self.hand.lift(now);
        self.pointer.let_go();
        self.release_keys();
        self.close_menu(now);
        self.seen.aim(0.0, now, self.seconds(motion::PHONE_OUT));
        self.settle(now, self.feel(motion::APPEAR));
    }

    /// Windows has hidden the phone already, for example to show the desktop. There is nothing left to fade.
    pub fn vanish(&mut self, now: Time) {
        self.hide(now);
        self.seen = Fade::at(0.0);
        self.settle(now, None);
        self.swept_at = now;
        self.unsweep(now);
    }

    /// Windows has minimized the phone together with its monitor. Nobody wanted that, so it stands on another one again,
    /// without taking the keyboard from anybody. Once only: whoever minimizes it then means it.
    fn unsweep(&mut self, now: Time) {
        if self.hidden && !self.closing && (now - self.swept_at).max(now - self.monitors_at) < SWEPT_WITHIN {
            self.monitors_at = f64::MIN;
            self.appear(now);
        }
    }

    /// The key that works everywhere: brings the phone, and sends it away if it is there.
    pub fn toggle(&mut self, now: Time) {
        if self.hidden {
            self.show(now);
        } else if self.small {
            self.set_small(false, now);
        } else if self.pointer.focused || self.settings.on_top {
            self.hide(now);
        } else {
            self.out.push(Effect::Activate);
        }
    }

    pub fn close(&mut self, now: Time) {
        self.remember();
        self.closing = true;
        self.close_card(now);
        self.dismiss(now);
        self.hide(now);
    }

    pub fn set_small(&mut self, small: bool, now: Time) {
        self.hand.lift(now);
        self.close_menu(now);
        self.small = small;
        self.monitor = place::monitor(&self.monitors, if small { self.small_center } else { self.center });
        self.keep_inside();
        self.settle(now, self.feel(motion::RESIZE));
        if !small {
            self.hello(now);
            self.out.push(Effect::Activate);
        }
    }

    // ---- Landscape

    /// What the service says about the side, in its words.
    fn turned(&mut self, side: &str, now: Time) {
        let was = self.is_turned_left();
        self.turned_left = match side {
            "left" => Some(true),
            "right" => Some(false),
            _ => None,
        };
        if self.is_turned_left() != was && self.shape.0 > self.shape.1 {
            self.hand.lift(now); // or the finger would jump to the other side
        }
    }

    /// While nobody knows, it is as the person left it the last time.
    fn is_turned_left(&self) -> bool {
        self.turned_left.unwrap_or(self.settings.other_side_up)
    }

    // ---- Shortcuts and the menu

    pub fn shortcut(&mut self, shortcut: Shortcut, now: Time) {
        let button = match shortcut {
            Shortcut::Home => Button::Home,
            Shortcut::Apps => Button::Apps,
            Shortcut::Search => Button::Search,
            Shortcut::Lock => Button::Lock,
            Shortcut::VolumeUp => Button::VolumeUp,
            Shortcut::VolumeDown => Button::VolumeDown,
            Shortcut::Larger => return self.set_size(place::step(self.size(), true), now),
            Shortcut::Smaller => return self.set_size(place::step(self.size(), false), now),
            Shortcut::Original => return self.set_size(1.0, now),
            Shortcut::Largest if self.is_large() => return,
            Shortcut::Largest => return self.toggle_large(now),
            // The iPhone reads what is there now: the keys are up before Windows is asked for the clipboard.
            Shortcut::Paste => return self.out.push(Effect::Paste),
            Shortcut::Photo => return self.take_photo(now),
            Shortcut::Fetch => return self.copy_and_fetch(now),
            Shortcut::Turn => {
                self.hand.lift(now);
                self.settings.other_side_up = !self.is_turned_left();
                self.turned_left = None;
                return self.remember();
            }
            Shortcut::ControlCenter => return self.control_center(now),
        };
        self.press(button, now);
    }

    /// iOS has no key for it, only the swipe: from the upper right corner down, or up from the lower edge if there is a home
    /// button. The first way is the one that the service goes (`connect.py`).
    fn control_center(&mut self, now: Time) {
        const PULL: [Spot; 2] = [spot(0.9, 0.0037), spot(0.9, 0.39)];
        const PUSH: [Spot; 2] = [spot(0.5, 1.0), spot(0.5, 0.55)];
        if self.operable(now) {
            let [from, to] = if self.resting_phone().tall { PULL } else { PUSH };
            self.hand.swipe(from, to, now);
        }
    }

    /// Keeps what the iPhone shows. An iPhone that is locked or gone shows nothing worth keeping.
    fn take_photo(&mut self, now: Time) {
        if !self.is_live() || self.hidden || self.header.status != Status::Running {
            return;
        }
        if self.env.motion {
            self.flash = Fade::at(1.0);
            self.flash.aim(0.0, now, motion::FLASH);
        }
        self.out.push(Effect::Shoot);
    }

    /// A button of the iPhone.
    fn press(&mut self, button: Button, now: Time) {
        if !self.operable(now) {
            return;
        }
        if button == Button::Lock {
            self.hand.lift(now);
            self.release_keys();
            self.locked_until = now + LOCKS_FOR;
        }
        self.send(Command::Press(button));
    }

    fn open_menu(&mut self, touch: bool, now: Time) {
        let words = self.words();
        let ctrl = |key: &str| format!("{} {key}", words.ctrl);
        let shortcut = |s, text, keys: &str| Entry::new(Choice::Do(s), text, keys);
        let keys = |combo: Option<Combo>| combo.map(|c| c.text(words)).unwrap_or_default();
        let chosen = |s, text| shortcut(s, text, &keys(self.shared.shortcuts.keys(s)));
        let mut entries = vec![
            chosen(Shortcut::Search, words.search),
            chosen(Shortcut::ControlCenter, words.control_center),
            chosen(Shortcut::Lock, words.lock),
            chosen(Shortcut::VolumeUp, words.louder),
            chosen(Shortcut::VolumeDown, words.quieter),
            Entry::Line,
            shortcut(Shortcut::Photo, words.photo, &format!("{} {} S", words.ctrl, words.shift)),
            shortcut(Shortcut::Fetch, words.fetch, &format!("{} {} C", words.ctrl, words.shift)),
            Entry::new(Choice::Receive, words.receive, ""),
            Entry::Line,
            shortcut(Shortcut::Larger, words.larger, &ctrl("+")),
            shortcut(Shortcut::Smaller, words.smaller, &ctrl("−")),
            shortcut(Shortcut::Original, words.original, &ctrl("0")),
            Entry::new(Choice::Small, words.small_window, ""),
            Entry::Choice { does: Choice::OnTop, text: words.on_top.into(), keys: String::new(), checked: self.settings.on_top },
            Entry::Line,
            Entry::new(Choice::Main(Page::Phone), words.open_main, ""),
            Entry::new(Choice::Main(Page::Settings), words.settings, ""),
            Entry::new(Choice::Page("doctor"), words.doctor, ""),
            Entry::Line,
            Entry::new(Choice::Hide, words.hide, &keys(self.shared.shortcuts.window)),
            Entry::new(Choice::Quit, words.quit, ""),
        ];
        if self.state.as_ref().is_some_and(|s| s.paused) {
            // Also while the island has something else to say.
            entries.splice(0..0, [Entry::new(Choice::Pause, words.resume, ""), Entry::Line]);
        }
        let under = self.bar_now(now).area(bar::Button::More);
        self.menu = Menu::new(entries, under, self.monitor.work, self.monitor.scale, touch, &self.letters).ok();
        self.menu_seen = Fade::at(if self.env.motion { 0.0 } else { 1.0 });
        self.menu_seen.aim(1.0, now, motion::MENU);
    }

    fn close_menu(&mut self, now: Time) {
        self.menu_seen.aim(0.0, now, self.seconds(motion::MENU));
    }

    fn menu_is_open(&self) -> bool {
        self.menu.is_some() && self.menu_seen.target() > 0.0
    }

    pub fn choose(&mut self, choice: Choice, now: Time) {
        self.close_menu(now);
        match choice {
            Choice::Do(shortcut) => self.shortcut(shortcut, now),
            Choice::Small => self.set_small(true, now),
            Choice::OnTop => {
                self.settings.on_top = !self.settings.on_top;
                self.remember();
            }
            Choice::Show => self.show(now),
            Choice::Hide => self.hide(now),
            Choice::Pause => self.pressed(if self.state.as_ref().is_some_and(|s| s.paused) { Press::Resume } else { Press::Pause }, now),
            Choice::Receive => self.receive(now),
            Choice::Main(page) => self.out.push(Effect::Main(page)),
            Choice::Page(page) => _ = self.ask(Errand::Studio(page)),
            Choice::Quit => self.close(now),
        }
    }

    // ---- Time

    fn bar_now(&self, now: Time) -> Bar {
        let (body, s) = (self.now_body(now), self.monitor.scale);
        let width = Bar::width(body.w, s);
        let top = body.y - ((theme::bar::GAP + theme::bar::HEIGHT) * s).round();
        let mut left = (body.center().x - width / 2.0).round();
        if width > body.w {
            // Next to a small phone it stands out on both sides, but never beyond the monitor.
            left = left.min(self.monitor.work.right() - width).max(self.monitor.work.x);
        }
        Bar::new(point(left, top), width, s)
    }

    /// Does what is due. Call it after every event and whenever `next` says so.
    pub fn tick(&mut self, now: Time) {
        for (id, phase, spot) in self.hand.tick(now) {
            let (x, y) = self.upright(spot);
            self.send(Command::Finger { id, phase, x, y });
        }
        for (dot, at) in self.dots.iter_mut().zip(self.hand.shown()) {
            dot.follow(at, now, self.env.motion);
        }
        let staged = self.staged(now);
        if !staged {
            self.stage = Rect::default();
        }
        let used = self.at_top || self.pointer.touches() || self.menu_is_open() || self.pointer.holds_window();
        let wanted = !self.hidden && !self.small && !staged && (used || now < self.bar_until);
        let seconds = self.seconds(if wanted { motion::BAR_IN } else { motion::BAR_OUT });
        self.bar.aim(if wanted { 1.0 } else { 0.0 }, now, seconds);
        if self.menu.is_some() && self.menu_seen.target() == 0.0 && self.menu_seen.rests(now) {
            self.menu = None;
        }
        let running = self.header.status == Status::Running;
        let missing = self.is_live() && running && self.cut_off.is_some_and(|since| now - since >= MISSING_AFTER);
        self.island.alert = missing.then_some(self.words().only_picture);
        let frame = self.state.as_ref().filter(|_| running && !self.film_runs()).and_then(|s| self.question(s)).and_then(|a| a.area);
        self.frame = frame.unwrap_or(self.frame);
        self.framed.aim(if frame.is_some() { 1.0 } else { 0.0 }, now, self.seconds(motion::FRAME));
        let (notice, fit, words) = (self.notice(now), self.fit(), self.words());
        let motion = self.env.motion && !staged;
        if self.island.show(notice, fit, words, now, motion).is_err() {
            self.island = Island::new(self.letters.clone()); // out of memory; the next round tries again
        }
        let drop = frame.map_or(0.0, |area| self.way_down(area));
        self.drop.aim(drop, now, self.feel(motion::RESIZE));
        self.tick_connect(now);
        self.tick_exchange(now);
        self.tick_corner(now);
        self.tick_arrival(now);
        if self.closing && self.hidden && !staged {
            self.closing = false;
            self.out.push(Effect::Quit);
        }
    }

    /// Below what a question is about, if the question would cover it and there is room.
    fn way_down(&self, [_, top, _, bottom]: [f32; 4]) -> f32 {
        let phone = self.resting_phone();
        let (screen, gap) = (phone.screen.h, theme::island::BELOW * phone.unit);
        let high = theme::island::TOP * phone.unit + self.island.height() + gap;
        if self.small || top * screen > high || bottom * screen + high > screen { 0.0 } else { bottom * screen + gap - theme::island::TOP * phone.unit }
    }

    /// True while something moves by itself.
    pub fn animates(&self, now: Time) -> bool {
        let fades = [&self.live, &self.dim, &self.asleep, &self.seen, &self.bar, &self.menu_seen, &self.framed, &self.flash];
        let phone = fades.iter().any(|f| !f.rests(now))
            || self.glow.iter().any(|f| !f.rests(now))
            || self.now.iter().any(|s| !s.rests(now))
            || !self.drop.rests(now)
            || self.dots.iter().any(|d| d.moves(now))
            || self.exchange_animates(now)
            || self.connect_animates(now)
            || !self.island.rests(now);
        phone && !self.hidden_for_good(now) || self.corner_animates(now) || self.arrival_animates(now)
    }

    pub fn hidden(&self) -> bool {
        self.hidden
    }

    /// The scaling of the monitor on which the phone is.
    pub fn scale(&self) -> f32 {
        self.monitor.scale
    }

    /// It is on its way out.
    pub fn closing(&self) -> bool {
        self.closing
    }

    fn hidden_for_good(&self, now: Time) -> bool {
        self.hidden && self.seen.rests(now)
    }

    /// When `tick` has something to do again, if no event comes before. While something `animates`, that is also the
    /// case with every picture the monitor shows.
    pub fn next(&self, now: Time) -> Option<Time> {
        let mut times = vec![self.hand.next(now), self.corner_next(now), self.arrival_next(now)];
        if !self.hidden_for_good(now) {
            let later = |t: Time| (t > now).then_some(t);
            let missing = self.cut_off.map(|since| since + MISSING_AFTER);
            times.extend([self.bar_until, self.hint_until, self.unknown_until, self.turned_at + READY_FOR, self.film_next()].map(later));
            times.extend([missing.and_then(later), missing.map(|t| t + HINT_FOR).and_then(later)]);
            times.push(self.pointer.tip_at().and_then(later));
            times.extend(self.exchange_next().map(later));
            times.extend(self.connect_next().map(later));
            if self.env.motion && (self.island.moves() || self.breathes(now)) {
                times.push(Some(now + 1.0 / motion::MARKS_PER_SECOND));
            }
        }
        times.into_iter().flatten().reduce(Time::min)
    }

    fn breathes(&self, now: Time) -> bool {
        self.live.value(now) < 1.0 && now - self.turned_at < BREATHES_FOR
    }

    /// Where the picture of the iPhone lies on the desktop.
    pub fn picture_place(&self, now: Time) -> Rect {
        self.phone_now(now).screen
    }

    pub fn scene(&self, now: Time) -> Scene {
        let phone = self.phone_now(now);
        let s = self.monitor.scale;
        let staged = self.staged(now);
        // The phone's own window waits where it will be needed next.
        let rests = if staged { self.resting_phone() } else { phone };
        let margin = if self.small { 0.0 } else { ((MARGIN * s).round() - (rests.screen.x - rests.body.x)).max(0.0) };
        let bar = self.bar_now(now).body;
        let shadow = rests.body.with(bar).inset(-(theme::phone::SHADOW_REACH * rests.unit).ceil()).rounded();
        Scene {
            visible: !self.hidden_for_good(now),
            phone: rests.body.inset(-margin),
            shadow,
            bar,
            bar_seen: self.bar.value(now),
            menu: self.menu.as_ref().map(Menu::window),
            menu_seen: self.menu_seen.value(now),
            stage: staged.then_some(self.stage),
            on_top: self.settings.on_top || self.small,
            glides: !staged && self.now[..2].iter().any(|s| !s.rests(now)),
        }
    }
}

fn ratio((w, h): (u32, u32)) -> u32 {
    (w as f32 / h.max(1) as f32 * 50.0).round() as u32
}
