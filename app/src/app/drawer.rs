// SPDX-License-Identifier: FSL-1.1-MIT
//! The drawer beside the phone: on which side it hangs and how far it is out, what it has to say, what its buttons do,
//! and the frame that a person draws around a text.

use serde_json::{Value, json};

use super::{App, Effect, READY_FOR};
use crate::anim::Time;
use crate::api::Errand;
use crate::control::{Answer, Command};
use crate::drawer::{Content, Drawer, Fit, Notice, Press, Question, Song, Width};
use crate::frames::Status;
use crate::geometry::{Point, Rect, point, rect};
use crate::home::Page;
use crate::keys::Shortcut;
use crate::phone::Phone;
use crate::theme::{self, drawer as t, motion};
use crate::touch::Spot;

/// How long the result of reading a text stands there, and how long nobody believes in an answer any more.
const SAYS_FOR: f64 = 2.4;
const PATIENCE: u64 = 20;
/// The screen in the numbers of the service is so wide. A smaller frame than that was a click.
const WIDE: f32 = 500.0;
const SMALLEST: f32 = 12.0;

/// What the app knows about its drawer, beside what it draws.
#[derive(Debug, Default)]
pub(super) struct Tools {
    /// It hangs on the left side, because there is no room on the right.
    pub(super) left: bool,
    song: Option<Song>,
    /// The offer to use the mouse has had its answer.
    later: bool,
    /// The person draws a frame around a text: from where to where, as soon as they have begun.
    pick: Option<Option<[Spot; 2]>>,
    /// The keyboard shall begin with the first button as soon as the drawer is out.
    begins: bool,
}

impl App {
    /// As large as the phone allows, and never too small to read.
    pub(super) fn drawer_fit(&self) -> Fit {
        let (phone, s) = (self.resting_phone(), self.monitor.scale);
        Fit { k: (phone.unit * t::UNIT).clamp(t::LEAST * s, t::MOST * s), most: self.monitor.work.h.min(phone.screen.h.max(theme::phone::SCREEN * phone.unit)) }
    }

    /// Where something of this size is that hangs at the phone.
    fn beside(&self, phone: &Phone, size: Point) -> Rect {
        let (s, work) = (phone.screen, self.monitor.work);
        let y = (s.y + s.h * t::MIDDLE - size.y / 2.0).min(work.bottom() - size.y).max(work.y).round();
        rect(if self.tools.left { s.x - size.x } else { s.right() }, y, size.x, size.y)
    }

    /// The part of the drawer that can be seen, on the desktop.
    pub(super) fn drawer_body(&self, now: Time) -> Rect {
        self.beside(&self.phone_now(now), self.drawer.size(now))
    }

    /// The window with the drawer: with the part behind the phone, and large enough for all of a movement.
    pub(super) fn drawer_window(&self, now: Time) -> Option<Rect> {
        if !self.drawer.is_there(now) {
            return None;
        }
        let phone = self.phone_now(now);
        let all = self.beside(&phone, self.drawer.size(now)).with(self.beside(&phone, self.drawer.room(now)));
        let behind = t::BEHIND * self.drawer_fit().k;
        let x = if self.tools.left { all.x } else { all.x - behind };
        Some(rect(x, all.y, all.w + behind, all.h).inset(-2.0).rounded())
    }

    /// Its handle or anything on it. `Some(None)`: the drawer, but nothing that can be pressed.
    pub(super) fn drawer_under(&self, at: Point, now: Time) -> Option<Option<Press>> {
        let body = self.drawer_body(now);
        self.drawer.hit(at - point(body.x, body.y), now)
    }

    /// Whether the drawer takes a click at this place for itself.
    pub fn drawer_covers(&self, at: Point, now: Time) -> bool {
        self.drawer_under(at, now).is_some()
    }

    /// Where files fly to: it takes them on from there.
    pub(super) fn drawer_mouth(&self, phone: &Phone) -> Point {
        let s = phone.screen;
        point(if self.tools.left { s.x } else { s.right() }, s.y + s.h * t::MIDDLE)
    }

    /// How wide it is when it has most to say.
    pub(super) fn drawer_most(&self) -> f32 {
        t::ASKS * self.drawer_fit().k
    }

    /// The first time the phone stands so that all of that has room on the right.
    pub(super) fn leave_room_for_drawer(&mut self) {
        let (body, work) = (self.resting_phone().screen, self.monitor.work);
        let right = work.right() - self.drawer_most().ceil() - theme::place::REST * self.monitor.scale;
        self.place(body.moved(point((right - body.right()).min(0.0), 0.0)));
    }

    /// Whether everything it ever says has room on the right. If it has none there, it hangs on the left.
    fn hangs_left(&self) -> bool {
        let (s, work, most) = (self.resting_phone().screen, self.monitor.work, self.drawer_most());
        let (right, left) = (work.right() - s.right(), s.x - work.x);
        // The chat takes one side, the drawer the other one if that has room for all of it.
        match self.chat_side(&self.resting_phone()) {
            Some(super::chat::Side::Right) if left >= most => true,
            Some(super::chat::Side::Left) if right >= most => false,
            _ => right < most && left > right,
        }
    }

    pub(super) fn tick_drawer(&mut self, staged: bool, now: Time) {
        let notice = self.notice(now);
        if self.hidden || self.small || staged {
            self.drawer.vanish();
            self.tools.pick = None;
            return;
        }
        if !self.is_live() && notice.is_none() {
            self.tools.pick = None;
            return self.drawer.leave(now, self.env.motion);
        }
        let left = self.hangs_left();
        if left != self.tools.left && !self.pointer.holds_window() {
            // It goes in on one side and comes out on the other.
            self.tools.left = left;
            self.drawer.vanish();
        }
        let missing = self.is_live() && self.header.status == Status::Running && self.cut_off.is_some_and(|since| now - since >= super::MISSING_AFTER);
        let battery = self.state.as_ref().and_then(|s| s.battery).map(|b| format!("{b} %"));
        let content = Content {
            width: self.settings.drawer,
            left: self.tools.left,
            notice,
            song: self.tools.song.clone(),
            state: if missing { self.words().only_picture.into() } else { battery.unwrap_or_default() },
            alert: missing,
        };
        let (fit, words, motion) = (self.drawer_fit(), self.words(), self.env.motion);
        if self.drawer.show(content, fit, words, now, motion).is_err() {
            self.drawer = Drawer::new(self.letters.clone()); // out of memory; the next round tries again
            return;
        }
        self.drawer.picks = self.tools.pick.is_some();
        self.drawer.come(now, motion);
        if std::mem::take(&mut self.tools.begins) {
            self.drawer.next(false);
        }
    }

    /// What it says about the picture, the person and the AI, if there is anything to say.
    fn notice(&self, now: Time) -> Option<Notice> {
        // A question cannot wait, not even for a picture: a message goes out without one.
        let ai = self.state.as_ref().and_then(|s| self.about_ai(s));
        if let Some(notice) = ai.clone().filter(|n| matches!(n, Notice::Asks(_))) {
            return Some(notice);
        }
        let waits = || self.ai_waits().then_some(Notice::Human);
        if !self.is_live() {
            return self.just_said(now).or_else(waits); // the waiting screen says what is needed
        }
        match self.header.status {
            Status::Interrupted => return Some(Notice::Interrupted),
            Status::Asleep => return waits(), // the phone says the rest itself
            _ => {}
        }
        // What the person does goes before what an AI does.
        if self.tools.pick.is_some() {
            return Some(Notice::Picks);
        }
        if let Some(notice) = self.exchange_notice(now).or(ai) {
            return Some(notice);
        }
        let words = self.words();
        if now < self.unknown_until {
            return Some(Notice::Missing(words.unknown.into()));
        }
        // Whoever has never used the mouse is asked once. Everybody else hears what has got lost.
        let offers = !self.settings.paired && !self.tools.later && self.why_apart().is_none();
        if self.cut_off.is_some_and(|since| offers && now - since >= super::MISSING_AFTER) && now - self.turned_at >= READY_FOR {
            return Some(Notice::SetUp);
        }
        let missing = self.cut_off.is_some_and(|since| (super::MISSING_AFTER..super::MISSING_AFTER + super::HINT_FOR).contains(&(now - since)));
        if missing && !offers || now < self.hint_until {
            let why = if self.state.is_some() { self.why_apart().unwrap_or(words.no_touch) } else { words.no_control };
            return Some(Notice::Missing(why.into()));
        }
        self.film_notice(now)
    }

    fn about_ai(&self, state: &crate::control::State) -> Option<Notice> {
        use crate::control::Mode;
        let words = self.words();
        let who = if state.who.is_empty() { words.an_ai.to_owned() } else { state.who.clone() };
        if let Some(ask) = self.question(state) {
            let (yes, no) = self.answers(ask);
            let whole = Question { who, text: ask.text.clone(), yes, no, ..Default::default() };
            let message = !ask.to.is_empty() && !ask.body.is_empty();
            return Some(Notice::Asks(if message {
                Question { title: words.send_message.into(), to: ask.to.clone(), text: ask.body.clone(), ..whole }
            } else {
                whole
            }));
        }
        match state.mode {
            Mode::Ai | Mode::Approval => {
                let doing = crate::words::doing(&state.step, &state.what, &state.text, self.env.language);
                Some(Notice::Works { who, doing: if doing.is_empty() { words.thinks.into() } else { doing } })
            }
            Mode::Human if state.paused || !state.who.is_empty() => Some(Notice::Human),
            _ => None,
        }
    }

    // ---- What its buttons do

    pub(super) fn pressed(&mut self, press: Press, now: Time) {
        let command = match press {
            Press::Grip => return self.toggle_drawer(),
            Press::More => return self.open_tools_menu(false, now),
            Press::Photo => return self.shortcut(Shortcut::Photo, now),
            Press::Text => return self.pick_text(now),
            Press::Files => return self.out.push(Effect::Main(Page::Files)),
            Press::Skills => return self.out.push(Effect::Main(Page::Skills)),
            Press::Settings => return self.out.push(Effect::Main(Page::Settings)),
            Press::Previous => return self.play("previous"),
            Press::Play => return self.play("toggle"),
            Press::Next => return self.play("next"),
            Press::SetUp | Press::Later => {
                self.tools.later = true;
                if press == Press::SetUp {
                    self.out.push(Effect::Main(Page::Input));
                }
                return;
            }
            Press::Stop if self.tools.pick.is_some() => return self.tools.pick = None,
            Press::Stop => return self.cancel_exchange(now),
            Press::Fetch => return self.fetch(now),
            Press::Large | Press::Small => return self.film_large(press == Press::Large, now),
            Press::Pause => Command::Pause,
            Press::Resume => Command::Resume,
            Press::Yes | Press::No => {
                let Some(ask) = self.state.as_ref().and_then(|s| s.ask.as_ref()) else { return };
                // The question goes at once, not only when the other side has confirmed the answer.
                self.answered = Some(ask.id.clone());
                Command::Answer { id: ask.id.clone(), yes: press == Press::Yes, whole: ask.whole }
            }
        };
        self.send(command);
    }

    /// Below the title of the tools.
    pub(super) fn open_tools_menu(&mut self, touch: bool, now: Time) {
        let body = self.drawer_body(now);
        let head = self.drawer.buttons().into_iter().find(|b| b.0 == Press::More).map_or(Rect::default(), |b| b.2);
        self.open_menu(head.moved(point(body.x, body.y)), touch, now);
    }

    /// One click brings what was there the last time, one more sends it away.
    fn toggle_drawer(&mut self) {
        let settings = &mut self.settings;
        settings.drawer = if settings.drawer == Width::Closed { settings.drawer_opens } else { Width::Closed };
        self.remember();
    }

    /// A hand holds the outer edge at `at`. `beyond`: how far beside the edge it took hold of it.
    pub(super) fn pull_drawer(&mut self, at: Point, beyond: f32, now: Time) {
        let screen = self.phone_now(now).screen;
        let wide = if self.tools.left { screen.x - at.x } else { at.x - screen.right() };
        let wide = self.drawer.pull(wide - beyond, now);
        self.settings.drawer = Width::at(wide, self.drawer_fit().k);
    }

    /// How far beside the outer edge a hand is.
    pub(super) fn beyond_drawer(&self, at: Point, now: Time) -> f32 {
        let body = self.drawer_body(now);
        if self.tools.left { body.x - at.x } else { at.x - body.right() }
    }

    pub(super) fn release_drawer(&mut self, now: Time) {
        self.drawer.let_go(now, self.env.motion);
        if self.settings.drawer != Width::Closed {
            self.settings.drawer_opens = self.settings.drawer;
        }
        self.remember();
    }

    // ---- The keyboard

    /// Opens it for somebody without a mouse, and closes it.
    pub(super) fn toggle_tools(&mut self, now: Time) {
        if !self.drawer.is_there(now) {
            return;
        }
        if self.drawer.focus.take().is_some() {
            if self.settings.drawer != Width::Closed {
                self.toggle_drawer();
            }
            return;
        }
        if self.settings.drawer == Width::Closed && self.drawer.notice().is_none() {
            self.toggle_drawer();
        }
        self.tools.begins = true;
    }

    /// A key while the drawer has the keyboard, by its number in Windows. False if it is one for the iPhone.
    pub(super) fn drawer_key(&mut self, scan: u16, now: Time) -> bool {
        use super::pointer::{DOWN, ENTER, ESCAPE, LEFT, RIGHT, SPACE, TAB, UP};
        if scan == ESCAPE && self.tools.pick.is_some() {
            self.tools.pick = None;
            return true;
        }
        let Some(focus) = self.drawer.focus else { return false };
        match scan {
            UP | LEFT => self.drawer.next(true),
            DOWN | RIGHT | TAB => self.drawer.next(false),
            ENTER | SPACE => self.pressed(focus, now),
            ESCAPE => self.toggle_tools(now),
            _ => return false,
        }
        true
    }

    // ---- What the iPhone plays

    /// Asks for it once. From then on the service tells by itself.
    pub(super) fn asks_what_plays(&mut self) {
        self.ask(Errand::Call { method: "GET", path: MEDIA.into(), body: Value::Null, patience: PATIENCE });
    }

    pub(super) fn plays(&mut self, media: &Value) {
        let text = |name: &str| media[name].as_str().unwrap_or_default().trim().to_owned();
        let song = Song { title: text("title"), artist: text("artist"), plays: media["playing"] == true };
        self.tools.song = Some(song).filter(|s| !s.title.is_empty());
    }

    pub(super) fn nothing_plays(&mut self) {
        self.tools.song = None;
    }

    fn play(&mut self, button: &str) {
        if let Some(song) = &mut self.tools.song {
            song.plays ^= button == "toggle"; // at once, not only when the iPhone has said so
        }
        self.ask(Errand::Call { method: "POST", path: MEDIA.into(), body: json!({ "button": button }), patience: PATIENCE });
    }

    // ---- The text on the picture

    fn pick_text(&mut self, now: Time) {
        if self.tools.pick.take().is_some() || !self.is_live() || self.header.status != Status::Running {
            return;
        }
        if self.film_runs() {
            return self.film_hint(now);
        }
        self.hand.lift(now);
        self.tools.pick = Some(None);
    }

    pub(super) fn picks(&self) -> bool {
        self.tools.pick.is_some()
    }

    pub(super) fn picked(&self) -> Option<[Spot; 2]> {
        self.tools.pick.flatten()
    }

    /// The frame goes on to `to`. It begins there if there is none.
    pub(super) fn pick(&mut self, to: Spot, begins: bool) {
        let from = self.picked().filter(|_| !begins).map_or(to, |p| p[0]);
        self.tools.pick = Some(Some([from, to]));
    }

    pub(super) fn end_pick(&mut self) {
        let Some([a, b]) = self.picked() else { return };
        let high = WIDE * self.shape.1 as f32 / self.shape.0.max(1) as f32;
        let region = [a.x.min(b.x) * WIDE, a.y.min(b.y) * high, a.x.max(b.x) * WIDE, a.y.max(b.y) * high].map(f32::round);
        if region[2] - region[0] < SMALLEST || region[3] - region[1] < SMALLEST {
            self.tools.pick = Some(None); // a click; the person may still draw one
            return;
        }
        self.tools.pick = None;
        self.ask(Errand::Call { method: "POST", path: FROM_SCREEN.into(), body: json!({ "region": region, "text": true }), patience: PATIENCE });
    }

    pub(super) fn cancel_pick(&mut self) {
        self.tools.pick = None;
    }

    /// The answer to something that the drawer has asked for. False if it was somebody else.
    pub(super) fn tools_answered(&mut self, errand: &Errand, answer: &Answer, now: Time) -> bool {
        let Errand::Call { path, .. } = errand else { return false };
        match (path.as_str(), answer) {
            (MEDIA, Ok(media)) => self.plays(media),
            (MEDIA, Err(_)) => self.tools.song = None,
            (FROM_SCREEN, Ok(found)) => {
                let words = self.words();
                let some = found["text"].as_str().is_some_and(|t| !t.is_empty());
                self.tells(if some { Notice::Done(words.text_copied.into()) } else { Notice::Missing(words.no_text.into()) }, SAYS_FOR, now);
            }
            (FROM_SCREEN, Err(refusal)) => {
                let why = self.why_not(refusal);
                self.tells(Notice::Missing(why), SAYS_FOR * 2.0, now);
            }
            _ => return false,
        }
        true
    }

    pub(super) fn drawer_animates(&self, now: Time) -> bool {
        !self.drawer.rests(now)
    }

    /// How long nothing moves on it by itself.
    pub(super) fn drawer_next(&self, now: Time) -> Option<Time> {
        (self.env.motion && self.drawer.is_there(now) && self.drawer.moves()).then_some(now + 1.0 / motion::MARKS_PER_SECOND)
    }
}

const MEDIA: &str = "/v1/media";
const FROM_SCREEN: &str = "/v1/clipboard/from-screen";
