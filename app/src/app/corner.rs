// SPDX-License-Identifier: FSL-1.1-MIT
//! The card above the clock: when it is there, what it says, what happens when somebody presses something on it, and
//! the conversation with the AI in its text field.

use serde::Deserialize;
use serde_json::Value;

use super::view::{FloorLook, Kind, Look, Sheet};
use super::{App, Choice, Contact, Effect, View};
use crate::anim::{Fade, Feel, Spring, Time, step};
use crate::api::{Chat, Errand, Stage};
use crate::canvas::Color;
use crate::card::{self, Content, Field, Layout, Press, Sign, Talk};
use crate::control::{Answer, Command, Mode, Phase, Refusal};
use crate::devices;
use crate::drawer;
use crate::frames::Status;
use crate::geometry::{Point, Rect, point, rect};
use crate::home::Page;
use crate::menu::{Entry, Menu};
use crate::place::{self, Monitor};
use crate::theme::card::{FOOT_OUT, HIGHEST, SHADOW_REACH, SIDE_OUT, WIDTH};
use crate::theme::motion::{self, CARD_RISES};
use crate::theme::{self, ASKING, LOST, READY};
use crate::words::doing;

/// Whoever clicks on the symbol takes the keyboard away from the card before. This click shall not open it again.
const SAME_CLICK: f64 = 0.5;
/// How long a refusal stands where the state of the connection is said.
const REFUSAL_FOR: f64 = 4.0;
const SLACK: f32 = 6.0;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Grab {
    Button(Press),
    /// What was said, pulled by a hand: from where, and how far it had scrolled.
    Talk(Point, f32),
    Menu,
    Nothing,
}

/// Why the card comes without being called: nobody would see it anywhere else.
#[derive(Clone, Debug, PartialEq)]
pub enum Cause {
    Question(Value),
    /// The person has taken over, and an AI waits until it may go on.
    Waits,
}

/// What was said between the person and the AI. The card and the column beside the phone show the same.
#[derive(Debug, Default)]
pub(super) struct Conversation {
    /// What stands in the fields. It stays there until it is sent.
    pub(super) draft: String,
    /// How many lines it takes in the field of the card.
    lines: u32,
    /// What was said before the last prompt, oldest first: whether the person said it, and the words.
    pub(super) past: Vec<(bool, String)>,
    pub(super) prompt: String,
    pub(super) answer: String,
    /// What the AI does, as the program tells it.
    step: String,
    what: String,
    pub(super) code: String,
    pub(super) wrong: bool,
    pub(super) busy: bool,
    /// The programs on this PC that can answer. `None` until the service has said it.
    pub(super) ais: Option<Vec<String>>,
    pub(super) chosen: String,
}

/// As many messages as the service keeps.
const KEPT: usize = 20;

pub(super) struct Corner {
    pub(super) open: bool,
    /// Nobody has asked for it. It comes only once for each cause, unless the phone was there in between.
    uncalled: bool,
    announced: Option<Cause>,
    seen: Fade,
    closed_at: Time,
    monitor: Monitor,
    content: Option<Content>,
    layout: Option<Layout>,
    /// What the card said before, while the new words appear.
    before: Option<Layout>,
    fresh: Fade,
    height: Spring,
    /// The highest the card has been since it began to move. So much of its window takes the mouse until it rests.
    reach: f32,
    /// The text field is wanted, and how much of it has come in.
    pub(super) talks: bool,
    lower: Spring,
    said: Fade,
    scroll: Spring,
    hover: Option<Press>,
    /// The button that Enter would press. Only for people who use the keyboard.
    ring: Option<Press>,
    grab: Option<(Contact, Grab)>,
    pub focused: bool,
    refusal: String,
    refused_at: Time,
    pub(super) chat: Conversation,
    /// The menu of the symbol next to the clock.
    popup: Option<Menu<Choice>>,
    popup_seen: Fade,
}

/// The text field of Windows that takes the place of the drawn one.
#[derive(Clone, Debug, PartialEq)]
pub struct Writing {
    pub place: Rect,
    /// False while the card moves. Only the drawn field moves with it as smoothly as the rest.
    pub rests: bool,
    pub scale: f32,
    pub ink: Color,
    pub ground: Color,
    /// How large the letters are, in units.
    pub letters: f32,
    /// What the field says while it is empty.
    pub hint: String,
}

/// The symbol next to the clock.
#[derive(Clone, Debug, PartialEq)]
pub struct Badge {
    /// Something needs attention.
    pub dot: Option<Color>,
    pub text: String,
    /// Scaling of the monitor with the clock.
    pub scale: f32,
}

impl Corner {
    pub fn new(monitor: Monitor) -> Corner {
        Corner {
            open: false,
            uncalled: false,
            announced: None,
            seen: Fade::at(0.0),
            closed_at: f64::MIN,
            monitor,
            content: None,
            layout: None,
            before: None,
            fresh: Fade::at(1.0),
            height: Spring::at(0.0),
            reach: 0.0,
            talks: false,
            lower: Spring::at(0.0),
            said: Fade::at(1.0),
            scroll: Spring::at(0.0),
            hover: None,
            ring: None,
            grab: None,
            focused: false,
            refusal: String::new(),
            refused_at: f64::MIN,
            chat: Conversation::default(),
            popup: None,
            popup_seen: Fade::at(0.0),
        }
    }

    fn shown(&self, now: Time) -> bool {
        self.open || !self.seen.rests(now)
    }

    /// The monitor with the card, while it is open.
    pub fn stands_on(&self) -> Option<Monitor> {
        self.open.then_some(self.monitor)
    }

    fn popup_is_open(&self) -> bool {
        self.popup.is_some() && self.popup_seen.target() > 0.0
    }

    fn pressed(&self) -> Option<Press> {
        match self.grab {
            Some((_, Grab::Button(press))) if self.hover == Some(press) => Some(press),
            _ => None,
        }
    }

    /// The card at rest, on the desktop.
    fn home(&self, height: f32) -> Rect {
        let (work, s) = (self.monitor.work, self.monitor.scale);
        let width = WIDTH * s;
        rect((work.right() - SIDE_OUT * s - width).round(), (work.bottom() - FOOT_OUT * s - height).round(), width.round(), height)
    }

    /// The card as it is drawn now.
    fn body(&self, now: Time) -> Rect {
        let rises = (1.0 - self.seen.value(now)) * CARD_RISES * self.monitor.scale;
        self.home(self.height.value(now).round()).moved(point(0.0, rises))
    }

    /// How high the card is once it has stopped growing.
    pub fn goal(&self) -> f32 {
        self.layout.as_ref().map_or(0.0, |l| if self.talks { l.height } else { l.short })
    }

    /// The room there is on the monitor.
    fn most(&self) -> f32 {
        self.monitor.work.h - (FOOT_OUT + SIDE_OUT) * self.monitor.scale
    }

    /// Something on it moves as long as an AI works.
    fn works(&self) -> bool {
        self.chat.busy && self.talks || self.content.as_ref().is_some_and(|c| c.sign == Sign::Ai)
    }

    /// Everything stands still, so that a field of Windows can take the place of the drawn one.
    fn rests(&self, now: Time) -> bool {
        self.seen.rests(now) && self.height.rests(now) && self.lower.rests(now)
    }
}

/// The same, but reaching further down.
fn below(r: Rect, more: f32) -> Rect {
    rect(r.x, r.y, r.w, r.h + more)
}

impl App {
    pub fn card_is_open(&self) -> bool {
        self.corner.open
    }

    /// `near`: the symbol that was clicked, to find the right monitor.
    pub fn open_card(&mut self, near: Option<Point>, now: Time) {
        self.uncover_card(near, now);
        self.corner.uncalled = false;
        self.out.push(Effect::ActivateCard);
    }

    fn uncover_card(&mut self, near: Option<Point>, now: Time) {
        let motion = self.seconds(motion::CARD_IN);
        let at = near.unwrap_or_default();
        let corner = &mut self.corner;
        if !corner.shown(now) {
            corner.monitor = place::monitor(&self.monitors, at);
            // An answer that is still coming is shown, everything else begins with the card as it is in the design.
            corner.talks = corner.chat.busy;
            corner.lower = Spring::at(if corner.talks { 1.0 } else { 0.0 });
            (corner.content, corner.layout, corner.before) = (None, None, None);
        }
        corner.open = true;
        corner.ring = None;
        corner.seen.aim(1.0, now, motion);
        self.refresh_card(now);
    }

    pub fn close_card(&mut self, now: Time) {
        if self.corner.open {
            self.corner.open = false;
            self.corner.closed_at = now;
            self.corner.grab = None;
            self.corner.hover = None;
            self.corner.seen.aim(0.0, now, self.seconds(motion::CARD_OUT));
        }
    }

    /// A click on the symbol next to the clock.
    pub fn symbol(&mut self, at: Point, now: Time) {
        if self.corner.open && !self.corner.uncalled {
            self.close_card(now);
        } else if now - self.corner.closed_at > SAME_CLICK {
            self.open_card(Some(at), now);
        }
    }

    /// One of the windows in the corner has got the keyboard, or lost it to another program.
    pub fn corner_focus(&mut self, focused: bool, now: Time) {
        self.corner.focused = focused;
        if focused {
            return;
        }
        self.close_popup(now);
        self.corner.ring = None;
        // Whoever has written to the AI wants to see the answer while they do something else.
        if !self.corner.talks && !self.corner.uncalled {
            self.close_card(now);
        }
    }

    // ---- What it says

    fn card_content(&self, now: Time) -> Content {
        let words = self.words();
        let grey = self.env.surface.ink.alpha(theme::card::DOT_OFF);
        let control = if self.state.is_some() { words.no_bluetooth } else { words.no_control };
        let (state, dot) = match self.header.status {
            _ if now - self.corner.refused_at < REFUSAL_FOR => (self.corner.refusal.as_str(), LOST),
            Status::Running if self.cut_off.is_some_and(|since| now - since >= super::MISSING_AFTER) => (control, LOST),
            Status::Running => (words.on, READY),
            Status::Interrupted => (words.interrupted, LOST),
            Status::Asleep => (words.locked.0, grey),
            Status::Connecting => (words.connecting, grey),
            Status::Waiting => (words.off, grey),
            Status::Missing if !self.trouble.is_empty() => (words.no_service, LOST),
            Status::Missing => (words.starting, grey),
        };
        let has_phone = matches!(self.header.status, Status::Running | Status::Interrupted | Status::Asleep);
        let state_of = self.state.as_ref().filter(|_| has_phone);
        // A message goes out without a picture, so its question comes without one too.
        let ask = self.state.as_ref().and_then(|s| self.question(s));
        let waits = self.ai_waits();
        let ai = self.state.as_ref().map(|s| if s.who.is_empty() { words.an_ai } else { &s.who }).unwrap_or_default();
        let (sign, who) = match state_of {
            _ if ask.is_some() => (Sign::Asks, words.asks.replace("{}", ai)),
            _ if waits => (Sign::Human, words.in_control.into()),
            Some(s) if matches!(s.mode, Mode::Ai | Mode::Approval) => (Sign::Ai, words.active.replace("{}", ai)),
            Some(s) if s.mode == Mode::Human && s.paused => (Sign::Human, words.in_control.into()),
            // It thinks before it touches the iPhone for the first time.
            _ if self.corner.chat.busy => (Sign::Ai, words.active.replace("{}", &self.corner.chat.chosen)),
            _ => (Sign::Nobody, words.nobody.into()),
        };
        let paused = state_of.is_some_and(|s| s.paused);
        let buttons = match ask {
            Some(ask) => {
                let (yes, no) = self.answers(ask);
                // The card has no room for all that has to be read first. The drawer has.
                let first = if ask.whole { (Press::Open, words.view.to_owned()) } else { (Press::Yes, yes) };
                vec![first, (Press::No, no)]
            }
            None if !has_phone => {
                let resume = waits.then(|| (Press::Resume, words.resume.to_owned()));
                resume.into_iter().chain([(Press::Connect, words.title.to_owned())]).collect()
            }
            None => {
                let first = if paused { (Press::Resume, words.resume) } else { (Press::Pause, words.pause) };
                vec![(first.0, first.1.to_owned()), (Press::Disconnect, words.disconnect.to_owned())]
            }
        };
        Content {
            device: devices::name(&self.header.model, &self.header.name).to_owned(),
            state: state.to_owned(),
            dot,
            sign,
            who,
            question: ask.map(|a| if a.whole { a.text.lines().next().unwrap_or_default().to_owned() } else { a.text.clone() }).unwrap_or_default(),
            buttons,
            bubble: words.write.into(),
            open: words.open_window.into(),
            talk: (self.corner.talks || self.corner.lower.value(now) > 0.0).then(|| self.talk()),
        }
    }

    fn talk(&self) -> Talk {
        let (words, chat) = (self.words(), &self.corner.chat);
        let none = chat.ais.as_ref().is_some_and(Vec::is_empty);
        let several = chat.ais.as_ref().is_some_and(|a| a.len() > 1);
        let settings = none || ["AI_NOT_INSTALLED", "AI_SIGNED_OUT"].contains(&chat.code.as_str());
        Talk {
            prompt: chat.prompt.clone(),
            step: if chat.busy { self.current_step() } else { String::new() },
            answer: if none { words.no_program.into() } else { chat.answer.clone() },
            wrong: chat.wrong && !none,
            settings: settings.then(|| words.settings.to_owned()),
            field: (!none).then(|| Field {
                program: if several { chat.chosen.clone() } else { String::new() },
                text: chat.draft.clone(),
                hint: words.hint.into(),
                lines: chat.lines.max(1),
                busy: chat.busy,
                button: if chat.busy { words.stop } else { words.send }.into(),
            }),
        }
    }

    /// What the AI does just now: as the iPhone sees it if possible, else as the program has announced it.
    pub(super) fn current_step(&self) -> String {
        let (chat, language) = (&self.corner.chat, self.env.language);
        let state = self.state.as_ref().filter(|s| s.mode == Mode::Ai && !s.step.is_empty());
        let does = match state {
            Some(s) => doing(&s.step, &s.what, &s.text, language),
            None if !chat.what.is_empty() => doing(&chat.step, &chat.what, &chat.step, language),
            None => {
                // «open Settings; tap Display»
                let steps = chat.step.split(';').map(|s| s.trim().split_once(' ').unwrap_or((s.trim(), "")));
                let steps: Vec<_> = steps.filter(|s| !s.0.is_empty()).map(|(step, what)| doing(step, what, step, language)).collect();
                steps.join(", ")
            }
        };
        format!("{} {}", chat.chosen, if does.is_empty() { self.words().thinks } else { &does }).trim().to_owned()
    }

    /// Lays the card out anew if it has something else to say.
    fn refresh_card(&mut self, now: Time) {
        let content = self.card_content(now);
        if self.corner.content.as_ref() == Some(&content) {
            return;
        }
        let (s, most) = (self.corner.monitor.scale, self.corner.most());
        // Fails only without memory. The next event tries again.
        let Ok(layout) = Layout::new(&content, self.env.surface.ink, s, most, &self.letters) else { return };
        let (grow, change) = (self.feel(motion::CARD_GROWS), self.seconds(motion::CARD_TEXT));
        let corner = &mut self.corner;
        let was = corner.content.replace(content);
        let old = corner.layout.replace(layout);
        let goal = corner.goal();
        let layout = corner.layout.as_ref().expect("just set");
        let Some((was, old)) = was.zip(old) else {
            corner.height = Spring::at(goal);
            return;
        };
        if !old.says_the_same(layout) {
            (corner.before, corner.fresh) = (Some(old), Fade::at(0.0));
            corner.fresh.aim(1.0, now, change);
        }
        let new = corner.content.as_ref().and_then(|c| c.talk.as_ref());
        let was = was.talk.as_ref();
        if was.map(|t| &t.prompt) != new.map(|t| &t.prompt) {
            (corner.said, corner.scroll) = (Fade::at(0.0), Spring::at(0.0));
            corner.said.aim(1.0, now, change);
        }
        // One more line while somebody types is there at once, or the letters would run ahead of the field.
        let lines = |t: Option<&Talk>| t.and_then(|t| t.field.as_ref()).map(|f| f.lines);
        let types = lines(was) != lines(new) && lines(was).is_some() && corner.height.rests(now);
        corner.height.aim(goal, now, if types { None } else { grow });
        let most = (layout.said - layout.room).max(0.0);
        if corner.scroll.target() > most {
            corner.scroll.aim(most, now, grow);
        }
    }

    // ---- What people do with it

    /// A mouse button, a pen or a finger on one of the windows in the corner. `at` in pixels of the desktop.
    pub fn corner_contact(&mut self, contact: Contact, phase: Phase, at: Point, now: Time) {
        if phase == Phase::Down {
            self.corner.ring = None;
            let grab = self.corner_grab(contact, at, now);
            self.corner.grab = Some((contact, grab));
            return;
        }
        let Some((_, grab)) = self.corner.grab.filter(|g| g.0 == contact) else { return };
        match grab {
            Grab::Menu => self.highlight_popup(at),
            Grab::Talk(from, scrolled) if (at.y - from.y).abs() > SLACK * self.corner.monitor.scale => self.scroll_to(scrolled + from.y - at.y, None, now),
            _ => self.corner.hover = self.card_under(at, now),
        }
        if phase == Phase::Up {
            let pressed = self.corner.pressed();
            self.corner.grab = None;
            if contact != Contact::Left {
                self.corner.hover = None;
            }
            if let Some(press) = pressed {
                self.press_card(press, now);
            } else if grab == Grab::Menu {
                self.choose_from_popup(now);
            }
        }
    }

    pub fn corner_cancel(&mut self, contact: Contact) {
        self.corner.grab.take_if(|g| g.0 == contact);
    }

    fn corner_grab(&mut self, contact: Contact, at: Point, now: Time) -> Grab {
        if self.corner.popup_is_open() {
            if self.corner.popup.as_ref().is_some_and(|m| m.sheet.contains(at)) {
                self.highlight_popup(at);
                return Grab::Menu;
            }
            self.close_popup(now);
            return Grab::Nothing;
        }
        self.corner.hover = self.card_under(at, now);
        if matches!(contact, Contact::Right | Contact::Middle) {
            return Grab::Nothing;
        }
        if let Some(press) = self.corner.hover {
            return Grab::Button(press);
        }
        let scrolled = self.corner.scroll.value(now);
        let body = self.corner.body(now);
        let talk = self.corner.layout.as_ref().is_some_and(|l| l.talk_place(body).contains(at));
        if talk && contact != Contact::Left { Grab::Talk(at, scrolled) } else { Grab::Nothing }
    }

    fn card_under(&self, at: Point, now: Time) -> Option<Press> {
        if !self.corner.open || self.corner.popup_is_open() {
            return None;
        }
        let mut controls = self.corner.layout.as_ref()?.controls(self.corner.body(now), self.corner.talks);
        controls.find(|(_, _, place)| place.contains(at)).map(|c| c.0)
    }

    pub fn corner_hover(&mut self, at: Option<Point>, now: Time) {
        if self.corner.popup_is_open() {
            if let Some(at) = at {
                self.highlight_popup(at);
            }
            return;
        }
        self.corner.hover = at.and_then(|at| self.card_under(at, now));
    }

    /// `notches`: 1 for one click of the wheel upwards.
    pub fn corner_wheel(&mut self, notches: f32, now: Time) {
        const NOTCH: f32 = 3.0 * theme::card::LINE;
        let feel = self.feel(motion::CARD_GROWS);
        self.scroll_to(self.corner.scroll.target() - notches * NOTCH * self.corner.monitor.scale, feel, now);
    }

    fn scroll_to(&mut self, to: f32, feel: Option<Feel>, now: Time) {
        let Some(layout) = &self.corner.layout else { return };
        self.corner.scroll.aim(to.clamp(0.0, (layout.said - layout.room).max(0.0)), now, feel);
    }

    pub fn press_card(&mut self, press: Press, now: Time) {
        match press {
            Press::Open | Press::Connect => {
                self.close_card(now);
                self.bring(now);
            }
            Press::Talk => {
                self.corner.uncalled = false;
                self.talk_to_ai(!self.corner.talks, now);
            }
            Press::Pause => self.pressed(drawer::Press::Pause, now),
            Press::Resume => self.pressed(drawer::Press::Resume, now),
            // This one came while the hand was on its way. It has to be read first.
            Press::Yes if self.state.as_ref().and_then(|s| self.question(s)).is_some_and(|a| a.whole) => {}
            Press::Yes => self.pressed(drawer::Press::Yes, now),
            Press::No => self.pressed(drawer::Press::No, now),
            Press::Disconnect => self.send(Command::Disconnect),
            Press::Program => self.next_program(),
            Press::Send => self.submit(now),
            Press::Stop => _ = self.ask(Errand::ChatStop),
            Press::Settings => self.out.push(Effect::Main(Page::Settings)),
            Press::Back => _ = self.ask(Errand::ExtendStop),
        }
        if self.corner.open && self.corner.talks {
            // Whoever has pressed something goes on writing.
            self.out.push(Effect::ActivateCard);
        }
        self.refresh_card(now);
    }

    /// The next of the programs on this PC. While one is at work, its name stands for it.
    pub(super) fn next_program(&mut self) {
        let chat = &mut self.corner.chat;
        if chat.busy {
            return;
        }
        let ais = chat.ais.iter().flatten();
        let next = ais.clone().skip_while(|ai| **ai != chat.chosen).nth(1).or(ais.clone().next());
        chat.chosen = next.cloned().unwrap_or_default();
        self.ask(Errand::ChatPrepare(self.corner.chat.chosen.clone()));
    }

    /// Forgets the conversation. What stands in the field stays.
    pub(super) fn new_conversation(&mut self) {
        let old = std::mem::take(&mut self.corner.chat);
        self.corner.chat = Conversation { draft: old.draft, lines: old.lines, ais: old.ais, chosen: old.chosen, ..Default::default() };
        self.ask(Errand::ChatNew);
    }

    /// Brings the window with the iPhone, however it is hidden.
    fn bring(&mut self, now: Time) {
        if self.hidden {
            self.show(now);
        } else if self.small {
            self.set_small(false, now);
        } else {
            self.out.push(Effect::Activate);
        }
    }

    // ---- Writing to the AI

    fn talk_to_ai(&mut self, talks: bool, now: Time) {
        let grow = self.feel(motion::CARD_GROWS);
        self.corner.talks = talks;
        self.corner.lower.aim(if talks { 1.0 } else { 0.0 }, now, grow);
        self.refresh_card(now);
        // What it says may be the same as before, and still it needs another height.
        self.corner.height.aim(self.corner.goal(), now, grow);
        if talks {
            self.ask(Errand::ChatState);
        }
    }

    /// Where the text field of Windows belongs, if somebody can write now.
    pub fn writing(&self, now: Time) -> Option<Writing> {
        let corner = &self.corner;
        let layout = corner.layout.as_ref().filter(|_| corner.open && corner.talks)?;
        let (surface, scale) = (&self.env.surface, corner.monitor.scale);
        let place = layout.text_place(corner.body(now))?;
        Some(Writing {
            place,
            rests: corner.rests(now),
            scale,
            ink: surface.ink,
            ground: surface.field,
            letters: theme::card::TEXT.0,
            hint: self.words().hint.into(),
        })
    }

    /// What the symbol next to the clock shows and says.
    pub fn badge(&self, now: Time) -> Badge {
        let content = self.card_content(now);
        let asks = content.sign == Sign::Asks || self.ai_waits();
        let lost = self.header.status == Status::Interrupted;
        let more = if content.sign == Sign::Nobody { String::new() } else { format!("\n{}", content.who) };
        Badge {
            dot: if asks { Some(ASKING) } else { lost.then_some(LOST) },
            text: format!("{}: {}{more}", content.device, content.state),
            scale: place::monitor(&self.monitors, point(0.0, 0.0)).scale,
        }
    }

    /// The person has typed in the text field. What stands there never goes to the iPhone.
    pub fn typed(&mut self, text: String, lines: u32, now: Time) {
        self.corner.chat.lines = lines;
        self.drafted(text, View::Chat);
        self.refresh_card(now);
    }

    /// What the person has written in one field is in the `other` one as well.
    pub(super) fn drafted(&mut self, text: String, other: View) {
        if self.corner.chat.draft == text {
            return;
        }
        self.corner.chat.draft.clone_from(&text);
        let there = match other {
            View::Card => self.corner.open && self.corner.talks,
            View::Chat => self.chat_shown(),
        };
        if there {
            self.out.push(Effect::Copy(other, text));
        }
    }

    /// Sends what stands in the text field.
    pub fn submit(&mut self, now: Time) {
        let chat = &mut self.corner.chat;
        let text = chat.draft.trim().to_owned();
        if text.is_empty() || chat.busy {
            return;
        }
        let ai = chat.chosen.clone();
        let mut old = std::mem::take(chat);
        if !old.prompt.is_empty() {
            old.past.push((true, old.prompt));
        }
        if !old.answer.is_empty() && !old.wrong {
            old.past.push((false, old.answer));
        }
        old.past.drain(..old.past.len().saturating_sub(KEPT - 1));
        *chat = Conversation { past: old.past, prompt: text.clone(), busy: true, ais: old.ais, chosen: old.chosen, ..Default::default() };
        self.chat_to_end();
        self.out.push(Effect::Write(String::new()));
        self.ask(Errand::Chat { text, ai });
        self.refresh_card(now);
    }

    pub(super) fn chat_news(&mut self, news: Chat) {
        if !news.ai.is_empty() {
            self.corner.chat.chosen = news.ai;
        }
        if news.stage == Stage::New {
            self.corner.chat.prompt.clear();
            self.corner.chat.past.clear();
        }
        let answer = match news.stage {
            Stage::Failed => self.reason(&Refusal::new(&news.code, news.detail)),
            Stage::Stopped if news.text.is_empty() => self.words().stopped.into(),
            _ => news.text,
        };
        let chat = &mut self.corner.chat;
        chat.busy = matches!(news.stage, Stage::Thinking | Stage::Working);
        chat.wrong = news.stage == Stage::Failed;
        (chat.answer, chat.step, chat.what, chat.code) = (answer, news.step, news.what, news.code);
    }

    /// A sentence for people. The codes of the AI programs are known; anything else is said as it came.
    pub(super) fn reason(&self, refusal: &Refusal) -> String {
        let words = self.words();
        match refusal.code.as_str() {
            "AI_NOT_INSTALLED" => words.no_program.into(),
            "AI_SIGNED_OUT" => words.signed_out.replace("{}", &self.corner.chat.chosen),
            "AI_TIMEOUT" | "NO_ANSWER" => words.no_answer.into(),
            "NOT_RUNNING" => words.no_control.into(),
            _ if refusal.detail.is_empty() => words.failed.into(),
            _ => refusal.detail.clone(),
        }
    }

    /// An errand of the card or of a menu has an answer.
    pub(super) fn done(&mut self, errand: Errand, answer: Answer, now: Time) {
        match (errand, answer) {
            (Errand::ChatState, Ok(value)) => self.chat_state(&value),
            (Errand::Chat { text, .. }, Err(refusal)) => {
                let answer = self.reason(&refusal);
                let chat = &mut self.corner.chat;
                (chat.busy, chat.wrong, chat.answer, chat.code) = (false, true, answer, refusal.code);
                if chat.draft.is_empty() {
                    // Nobody shall have to type it again.
                    chat.draft.clone_from(&text);
                    chat.prompt.clear();
                    self.out.push(Effect::Write(text));
                }
            }
            // Without the card nobody has asked for it just now, and the column asks again.
            (Errand::ChatState, Err(_)) if !(self.corner.open && self.corner.talks) => {}
            (Errand::ChatState | Errand::Studio(_), Err(refusal)) => self.refused(&refusal, now),
            (Errand::Connect, answer) => self.connect_answered(&answer),
            _ => {}
        }
    }

    pub(super) fn answered(&mut self, command: &Command, answer: &Answer, now: Time) {
        if let (Command::Disconnect, Err(refusal)) = (command, answer) {
            self.refused(refusal, now);
        }
    }

    fn refused(&mut self, refusal: &Refusal, now: Time) {
        self.corner.refusal = self.reason(refusal);
        self.corner.refused_at = now;
        if !self.corner.open {
            self.tells(drawer::Notice::Missing(self.corner.refusal.clone()), REFUSAL_FOR, now);
        }
    }

    fn chat_state(&mut self, value: &Value) {
        let text = |v: &Value| v.as_str().unwrap_or_default().to_owned();
        let chat = &mut self.corner.chat;
        let ais: Vec<String> = value["ai"].as_array().into_iter().flatten().map(text).collect();
        if !ais.contains(&chat.chosen) {
            chat.chosen = text(&value["chosen"]);
        }
        if chat.chosen.is_empty() {
            chat.chosen = ais.first().cloned().unwrap_or_default();
        }
        chat.ais = Some(ais);
        // What the service has is the whole conversation, with what other programs have said in it. An empty list, as
        // after a new start of the service, takes nothing away.
        let all = value["messages"].as_array().map_or(&[][..], Vec::as_slice);
        if !chat.busy && !chat.wrong && !all.is_empty() {
            let said: Vec<(bool, String)> = all.iter().map(|m| (m["who"] == "you", text(&m["text"]))).collect();
            let last = said.iter().rposition(|m| m.0);
            let prompt = last.map_or_else(String::new, |i| said[i].1.clone());
            let answer = said[last.map_or(0, |i| i + 1)..].iter().rev().find(|m| !m.0).map(|m| m.1.clone());
            // Without an answer there, a word such as "stopped" stays.
            if answer.is_some() || prompt != chat.prompt {
                chat.answer = answer.unwrap_or_default();
            }
            chat.prompt = prompt;
            chat.past = said[..last.unwrap_or(0)].to_vec();
        }
        if let Ok(now) = Chat::deserialize(&value["now"]) {
            self.chat_news(now);
        }
        let chat = &self.corner.chat;
        if !chat.busy && !chat.chosen.is_empty() {
            self.ask(Errand::ChatPrepare(chat.chosen.clone()));
        }
    }

    // ---- Keyboard

    /// A key while the card or the menu of the symbol has the keyboard, by its number in Windows.
    pub fn corner_key(&mut self, key: u16, shift: bool, now: Time) {
        const TAB: u16 = 0x09;
        const ENTER: u16 = 0x0D;
        const ESCAPE: u16 = 0x1B;
        const SPACE: u16 = 0x20;
        const UP: u16 = 0x26;
        const DOWN: u16 = 0x28;
        if let Some(menu) = self.corner.popup.as_mut().filter(|_| self.corner.popup_seen.target() > 0.0) {
            match key {
                UP | DOWN => menu.step(key == DOWN),
                ENTER | SPACE => self.choose_from_popup(now),
                ESCAPE => self.close_popup(now),
                _ => {}
            }
            return;
        }
        match key {
            ESCAPE if self.corner.talks => {
                self.talk_to_ai(false, now);
                self.out.push(Effect::ActivateCard);
            }
            ESCAPE => self.close_card(now),
            TAB | UP | DOWN => self.next_ring(shift || key == UP),
            ENTER | SPACE => {
                if let Some(press) = self.corner.ring {
                    self.press_card(press, now);
                }
            }
            _ => {}
        }
    }

    fn next_ring(&mut self, back: bool) {
        let corner = &mut self.corner;
        let Some(layout) = &corner.layout else { return };
        let all: Vec<Press> = layout.controls(Rect::default(), corner.talks).map(|c| c.0).collect();
        let at = corner.ring.and_then(|ring| all.iter().position(|p| *p == ring));
        let next = match at {
            None if back => all.len().saturating_sub(1),
            None => 0,
            Some(i) if back => (i + all.len() - 1) % all.len(),
            Some(i) => (i + 1) % all.len(),
        };
        corner.ring = all.get(next).copied();
    }

    // ---- The menu of the symbol

    pub fn open_popup(&mut self, at: Point, now: Time) {
        let words = self.words();
        let paused = self.state.as_ref().is_some_and(|s| s.paused);
        let entries = vec![
            Entry::new(Choice::Main(Page::Phone), words.open_main, ""),
            Entry::new(if self.hidden { Choice::Show } else { Choice::Hide }, if self.hidden { words.show } else { words.hide }, ""),
            Entry::new(Choice::Pause, if paused { words.resume } else { words.pause_ai }, ""),
            Entry::Line,
            Entry::new(Choice::Main(Page::Settings), words.settings, ""),
            Entry::new(Choice::Page("doctor"), words.doctor, ""),
            Entry::Line,
            Entry::new(Choice::Quit, words.quit, ""),
        ];
        let monitor = place::monitor(&self.monitors, at);
        // Above the taskbar, not on it.
        let under = rect(at.x, at.y.min(monitor.work.bottom()), 1.0, 1.0);
        self.corner.popup = Menu::new(entries, under, monitor.work, monitor.scale, false, &self.letters).ok();
        self.corner.popup_seen = Fade::at(if self.env.motion { 0.0 } else { 1.0 });
        self.corner.popup_seen.aim(1.0, now, motion::MENU);
        self.out.push(Effect::ActivatePopup);
    }

    fn close_popup(&mut self, now: Time) {
        self.corner.popup_seen.aim(0.0, now, self.seconds(motion::MENU));
    }

    fn highlight_popup(&mut self, at: Point) {
        if let Some(menu) = &mut self.corner.popup {
            menu.at = menu.find(at);
        }
    }

    fn choose_from_popup(&mut self, now: Time) {
        if let Some(choice) = self.corner.popup.as_ref().and_then(|m| m.chosen()) {
            self.close_popup(now);
            self.choose(choice, now);
        }
    }

    /// Colours, texts or monitors are others now.
    pub(super) fn corner_environment(&mut self, now: Time) {
        let middle = self.corner.home(self.corner.goal()).center();
        self.corner.monitor = place::monitor(&self.monitors, middle);
        self.corner.content = None;
        self.close_popup(now);
    }

    /// What the person has to decide while the phone is not there to say it, or too small.
    fn cause(&self) -> Option<Cause> {
        let state = self.state.as_ref().filter(|_| (self.hidden || self.small) && !self.closing)?;
        let asks = self.question(state).map(|a| Cause::Question(a.id.clone()));
        asks.or_else(|| (state.mode == Mode::Human && self.ai_waits()).then_some(Cause::Waits))
    }

    /// Why the card is there, if nobody has called it.
    pub fn uncalled(&self) -> Option<&Cause> {
        self.corner.announced.as_ref().filter(|_| self.corner.open && self.corner.uncalled)
    }

    // ---- Time

    pub(super) fn tick_corner(&mut self, now: Time) {
        let cause = self.cause();
        if cause.is_none() && self.corner.uncalled {
            self.close_card(now);
        } else if cause.is_some() && !self.corner.open && self.corner.announced != cause {
            self.uncover_card(None, now);
            self.corner.uncalled = true;
        }
        // Whoever has it open and closes it knows what it says.
        self.corner.announced = cause;
        if self.corner.shown(now) {
            self.refresh_card(now);
        }
        let corner = &mut self.corner;
        let goal = corner.goal();
        corner.reach = if corner.height.rests(now) { goal } else { corner.reach.max(corner.height.value(now)).max(goal) };
        if corner.fresh.rests(now) {
            corner.before = None;
        }
        if corner.popup_seen.target() == 0.0 && corner.popup_seen.rests(now) {
            corner.popup = None;
        }
    }

    pub(super) fn corner_animates(&self, now: Time) -> bool {
        let c = &self.corner;
        let card = c.shown(now) && (!c.rests(now) || !c.fresh.rests(now) || !c.said.rests(now) || !c.scroll.rests(now));
        card || !c.popup_seen.rests(now)
    }

    /// When something on the card changes without an event.
    pub(super) fn corner_next(&self, now: Time) -> Option<Time> {
        let corner = &self.corner;
        if !corner.shown(now) {
            return None;
        }
        let refused = Some(corner.refused_at + REFUSAL_FOR).filter(|t| *t > now);
        let missing = self.cut_off.map(|since| since + super::MISSING_AFTER).filter(|t| *t > now);
        let moves = (corner.works() && self.env.motion).then_some(now + 1.0 / motion::MARKS_PER_SECOND);
        [refused, missing, moves].into_iter().flatten().reduce(Time::min)
    }

    // ---- What is to be seen

    /// The windows in the corner, from back to front.
    pub(super) fn corner_sheets(&self, now: Time) -> Vec<Sheet> {
        let (corner, env) = (&self.corner, &self.env);
        let mut all = Vec::new();
        let mut shadows = Vec::new();
        if let Some((sheet, body)) = self.arrival_sheet(now) {
            shadows.push((body, sheet.seen));
            all.push(sheet);
        }
        if let Some(layout) = corner.layout.as_ref().filter(|_| corner.shown(now)) {
            let (body, s, seen) = (corner.body(now), corner.monitor.scale, corner.seen.value(now));
            // The window keeps one size while the card in it grows. A window that grows with it would tremble, because
            // Windows moves it at another moment than the graphics card shows the picture.
            let place = below(corner.home(corner.most().min(HIGHEST * s).round()), (CARD_RISES * s).ceil());
            shadows.push((body, seen));
            let back = |r: Rect| point(-r.x, -r.y);
            let look = card::Look {
                layout: layout.clone(),
                before: corner.before.clone(),
                fresh: corner.fresh.value(now),
                body: body.moved(back(place)),
                lower: corner.lower.value(now),
                said: corner.said.value(now),
                scroll: corner.scroll.value(now),
                phase: self.card_phase(now),
                hover: corner.hover,
                pressed: corner.pressed(),
                ring: corner.ring.filter(|_| corner.focused),
                surface: env.surface,
                glass: env.glass,
            };
            let area = below(corner.home(corner.reach.max(1.0).round()), body.bottom() - corner.home(1.0).bottom()).moved(back(place));
            all.push(Sheet { kind: Kind::Card, place, seen, look: Look::Card(look.into()), area: Some(area) });
        }
        if !shadows.is_empty() {
            // Both cards are on the same monitor, and this window is always large enough for both.
            let (room, s) = self.arrival_room();
            let floor = below(room, CARD_RISES * s).inset(-(SHADOW_REACH * s).ceil()).rounded();
            let cards = shadows.into_iter().map(|(body, seen)| (body.moved(point(-floor.x, -floor.y)), seen)).collect();
            let look = Look::Floor(FloorLook { cards, scale: s, surface: env.surface });
            all.insert(0, Sheet { kind: Kind::Floor, place: floor, seen: 1.0, look, area: None });
        }
        if let Some(menu) = &corner.popup {
            let place = menu.window();
            let look = super::view::MenuLook::new(menu.clone(), point(place.x, place.y), env);
            all.push(Sheet { kind: Kind::Popup, place, seen: corner.popup_seen.value(now), look: Look::Menu(look), area: None });
        }
        all
    }

    fn card_phase(&self, now: Time) -> f32 {
        if self.env.motion && self.corner.works() { step(now % 3600.0) as f32 } else { 0.0 }
    }

    /// Everything the card says, with its place on the desktop.
    pub fn corner_texts(&self, now: Time) -> Vec<(String, Rect)> {
        let corner = &self.corner;
        let Some(layout) = corner.layout.as_ref().filter(|_| corner.open) else { return Vec::new() };
        layout.texts(corner.body(now)).map(|(text, place)| (text.to_owned(), place)).collect()
    }

    /// Everything that can be pressed in the corner, with its name and its place on the desktop.
    pub fn corner_buttons(&self, now: Time) -> Vec<(Press, String, Rect)> {
        let corner = &self.corner;
        let Some(layout) = corner.layout.as_ref().filter(|_| corner.open) else { return Vec::new() };
        layout.controls(corner.body(now), corner.talks).map(|(press, name, place)| (press, name.to_owned(), place)).collect()
    }
}
