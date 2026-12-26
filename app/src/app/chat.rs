// SPDX-License-Identifier: FSL-1.1-MIT
//! The column beside the phone with the conversation with the AI: where it stands, how the phone makes room for it, and
//! what happens when somebody presses something on it. The conversation itself is that of the card above the clock.

use super::view::{Kind, Look, Sheet, Tab};
use super::{App, Contact, Effect};
use crate::anim::{Fade, Spring, Time, step};
use crate::api::Errand;
use crate::card::Field;
use crate::chat::{self, Content, Layout, Press, Said};
use crate::control::Phase;
use crate::geometry::{Point, Rect, rect};
use crate::home::Page;
use crate::phone::Phone;
use crate::theme::card::{LINE, TEXT};
use crate::theme::chat as t;
use crate::theme::motion;
use crate::theme::place::REST;

/// So long it waits before it asks the service once more which programs there are.
const ASKS_AGAIN: f64 = 3.0;
const SLACK: f32 = 6.0;
/// Keys of Windows.
const ESCAPE: u16 = 0x1B;
const K: u16 = 0x4B;

/// On which side of the phone the column stands. `Over`: neither has room, so it lies on the phone.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Side {
    Right,
    Left,
    Over,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Grab {
    Button(Press),
    /// What was said, pulled by a hand: from where, and how far back it was.
    Talk(Point, f32),
    Nothing,
}

pub(super) struct Beside {
    pub focused: bool,
    /// The column went away under somebody who was writing: the keys are for nobody until the person says otherwise.
    pub withheld: bool,
    seen: Fade,
    content: Option<Content>,
    layout: Option<Layout>,
    /// How far what was said is scrolled back from the newest words.
    back: Spring,
    hover: Option<Press>,
    grab: Option<(Contact, Grab)>,
    /// How many lines the draft takes in its field.
    lines: u32,
    /// Where the phone was and where it went to make room.
    slid: Option<(Point, Point)>,
    asked_at: Time,
    /// How high the column was laid out, and the time of the last tick.
    high: f32,
    now: Time,
}

impl Default for Beside {
    fn default() -> Beside {
        Beside {
            focused: false,
            withheld: false,
            seen: Fade::at(0.0),
            content: None,
            layout: None,
            back: Spring::at(0.0),
            hover: None,
            grab: None,
            lines: 1,
            slid: None,
            asked_at: f64::MIN,
            high: 0.0,
            now: 0.0,
        }
    }
}

impl App {
    fn chat_width(&self) -> f32 {
        (t::WIDTH * self.monitor.scale).round()
    }

    fn chat_gap(&self, phone: &Phone) -> f32 {
        (t::GAP * phone.unit).max(t::GAP / 2.0 * self.monitor.scale).round()
    }

    /// `None` if the person has not opened it.
    pub(super) fn chat_side(&self, phone: &Phone) -> Option<Side> {
        if !self.settings.chat || self.small {
            return None;
        }
        let (screen, work) = (phone.screen, self.monitor.work);
        let need = self.chat_gap(phone) + self.chat_width();
        Some(if screen.right() + need <= work.right() {
            Side::Right
        } else if screen.x - need >= work.x {
            Side::Left
        } else {
            Side::Over
        })
    }

    /// Where the column is beside this phone. Beyond the drawer if that hangs on the same side.
    fn chat_place(&self, phone: &Phone, now: Time) -> Rect {
        let (screen, work, wide) = (phone.screen, self.monitor.work, self.chat_width());
        let high = screen.h.max(t::LEAST_HIGH * self.monitor.scale).min(work.h).round();
        let y = screen.y.min(work.bottom() - high).max(work.y).round();
        let drawer = |left: bool| if self.drawer.is_there(now) && self.tools.left == left { self.drawer.size(now).x } else { 0.0 };
        let gap = self.chat_gap(phone);
        let x = match self.chat_side(phone) {
            Some(Side::Left) => (screen.x - gap.max(drawer(true)) - wide).max(work.x),
            // With nowhere else to go it lies on the phone, at the right edge of the monitor.
            _ => (screen.right() + gap.max(drawer(false))).min(work.right() - wide).max(work.x),
        };
        rect(x.round(), y, wide, high)
    }

    /// It stands there now. A question that it would hide goes before it.
    pub(super) fn chat_shown(&self) -> bool {
        let asks = self.state.as_ref().and_then(|s| self.question(s)).is_some();
        let side = self.chat_side(&self.resting_phone());
        side.is_some_and(|side| !self.hidden && !(asks && side == Side::Over))
    }

    pub fn chat_has_keyboard(&self) -> bool {
        self.beside.focused
    }

    /// Keys are not for the iPhone now.
    pub(super) fn keys_are_elsewhere(&self) -> bool {
        self.beside.focused || self.beside.withheld
    }

    /// The person has turned to the iPhone.
    pub(super) fn keys_to_the_iphone(&mut self) {
        self.beside.withheld = false;
    }

    pub fn chat_is_open(&self) -> bool {
        self.settings.chat
    }

    /// The button in the bar, Ctrl+K and the cross on the column.
    pub fn toggle_chat(&mut self, now: Time) {
        if self.small {
            self.set_small(false, now);
            if self.settings.chat {
                return;
            }
        }
        if self.settings.chat {
            self.settings.chat = false;
            self.keys_to_the_iphone();
            if std::mem::take(&mut self.beside.focused) {
                self.out.push(Effect::Activate);
            }
            self.give_room_back(now);
        } else {
            self.settings.chat = true;
            let feel = self.feel(motion::RESIZE);
            self.room_for_chat(now, feel);
            self.beside.asked_at = now;
            self.ask(Errand::ChatState);
            self.out.push(Effect::ActivateChat);
        }
        self.remember();
    }

    /// The phone steps to the left, if the column has no room beside it and the monitor has room for both. It never gets
    /// smaller for it.
    pub(super) fn room_for_chat(&mut self, now: Time, feel: Option<crate::anim::Feel>) {
        let phone = self.resting_phone();
        let (screen, work, rest) = (phone.screen, self.monitor.work, REST * self.monitor.scale);
        let (wide, gap) = (self.chat_width(), self.chat_gap(&phone));
        if screen.right() + gap + wide <= work.right() {
            return;
        }
        let most = self.drawer_most().ceil();
        let mut x = work.right() - rest - wide - gap - screen.w;
        if x - work.x < most {
            // The drawer finds no room on the left, so it keeps its side and the column stands beyond it.
            x = (work.right() - rest - wide - most - screen.w).max(work.x);
        }
        if x < work.x || x + screen.w + gap + wide > work.right() {
            return; // too small for both: the column lies on the phone
        }
        let from = if self.small { return } else { self.center };
        self.center.x += (x - screen.x).round();
        self.film_moved(from, self.center);
        self.beside.slid = Some((from, self.center));
        self.settle(now, feel);
    }

    /// Back where it belongs before it gets another size. `room_for_chat` follows.
    pub(super) fn step_back(&mut self) {
        if let Some(from) = self.stepped_aside() {
            self.center = from;
        }
        self.beside.slid = None;
    }

    /// The phone has another size now: it makes room again, so that the column stays on its side.
    pub(super) fn step_aside_again(&mut self, now: Time) {
        if self.settings.chat {
            let feel = self.feel(motion::RESIZE);
            self.room_for_chat(now, feel);
        }
    }

    /// A corner has been pulled. `from`: where the phone belonged before, moved as much as its middle has moved.
    pub(super) fn step_aside_after_resize(&mut self, from: Option<Point>, now: Time) {
        self.beside.slid = None;
        self.step_aside_again(now);
        if let Some(from) = from.filter(|_| self.settings.chat) {
            self.beside.slid = Some((from, self.center));
        }
    }

    /// Back to where it was, unless somebody has moved it meanwhile.
    fn give_room_back(&mut self, now: Time) {
        if let Some(from) = self.stepped_aside() {
            self.film_moved(self.center, from);
            self.center = from;
            self.keep_inside();
            let feel = self.feel(motion::RESIZE);
            self.settle(now, feel);
        }
        self.beside.slid = None;
    }

    /// Where the phone belongs, while it stands aside for the column.
    pub(super) fn stepped_aside(&self) -> Option<Point> {
        self.beside.slid.filter(|(_, to)| *to == self.center).map(|(from, _)| from)
    }

    // ---- What it says

    fn chat_content(&self) -> Content {
        let (words, chat) = (self.words(), &self.corner.chat);
        let none = chat.ais.as_ref().is_some_and(Vec::is_empty);
        let several = chat.ais.as_ref().is_some_and(|a| a.len() > 1);
        let settings = none || ["AI_NOT_INSTALLED", "AI_SIGNED_OUT"].contains(&chat.code.as_str());
        let past = chat.past.iter().map(|(mine, text)| Said { mine: *mine, text: text.clone(), wrong: false });
        let mut said: Vec<Said> = past.collect();
        if !chat.prompt.is_empty() {
            said.push(Said { mine: true, text: chat.prompt.clone(), wrong: false });
        }
        let answer = if none { words.no_program } else { chat.answer.trim() };
        if !answer.is_empty() {
            said.push(Said { mine: false, text: answer.to_owned(), wrong: chat.wrong && !none });
        }
        Content {
            title: if chat.chosen.is_empty() { words.chat.into() } else { chat.chosen.clone() },
            several,
            said,
            step: if chat.busy { self.current_step() } else { String::new() },
            empty: words.write.into(),
            settings: settings.then(|| words.settings.to_owned()),
            field: (!none).then(|| Field {
                program: String::new(),
                text: chat.draft.clone(),
                hint: words.hint.into(),
                lines: self.beside.lines.max(1),
                busy: chat.busy,
                button: if chat.busy { words.stop } else { words.send }.into(),
            }),
            new: words.new_chat.into(),
            close: words.close.into(),
        }
    }

    /// Where the column is now, on the desktop, while it is there.
    pub(super) fn chat_window(&self, now: Time) -> Option<Rect> {
        let there = self.beside.layout.is_some() && !self.small && self.beside.seen.value(now) > 0.0;
        there.then(|| self.chat_place(&self.phone_now(now), now))
    }

    pub(super) fn tick_chat(&mut self, now: Time) {
        self.beside.now = now;
        let shown = self.chat_shown();
        let seconds = self.seconds(if shown { motion::PHONE_IN } else { motion::PHONE_OUT });
        self.beside.seen.aim(if shown { 1.0 } else { 0.0 }, now, seconds);
        if !shown {
            // Somebody may be in the middle of a sentence: neither Enter nor Ctrl+V of it is for the iPhone. The keyboard
            // never goes there by itself.
            self.beside.withheld |= std::mem::take(&mut self.beside.focused);
            (self.beside.hover, self.beside.grab) = (None, None);
            if self.beside.seen.rests(now) {
                (self.beside.content, self.beside.layout) = (None, None);
            }
            return;
        }
        // The service may not have been there when it was asked, as at the start.
        if self.corner.chat.ais.is_none() && self.state.is_some() && now - self.beside.asked_at >= ASKS_AGAIN {
            self.beside.asked_at = now;
            self.ask(Errand::ChatState);
        }
        let content = self.chat_content();
        let place = self.chat_place(&self.resting_phone(), now);
        let same = self.beside.layout.as_ref().is_some_and(|l| l.scale == self.monitor.scale && self.beside.high == place.h);
        if same && self.beside.content.as_ref() == Some(&content) {
            return;
        }
        // Fails only without memory. The next event tries again.
        let Ok(layout) = Layout::new(&content, &self.env.surface, self.monitor.scale, (place.w, place.h), &self.letters) else { return };
        let most = layout.most_back();
        if self.beside.back.target() > most {
            self.beside.back = Spring::at(most);
        }
        (self.beside.content, self.beside.layout, self.beside.high) = (Some(content), Some(layout), place.h);
    }

    /// Colours or texts are others now.
    pub(super) fn chat_environment(&mut self) {
        self.beside.content = None;
    }

    /// Back to the newest words.
    pub(super) fn chat_to_end(&mut self) {
        self.beside.back = Spring::at(0.0);
    }

    // ---- What people do with it

    /// A mouse button, a pen or a finger on the column. `at` in pixels of the desktop.
    pub fn chat_contact(&mut self, contact: Contact, phase: Phase, at: Point, now: Time) {
        if phase == Phase::Down {
            self.beside.hover = self.chat_under(at, now);
            let grab = match self.beside.hover {
                Some(press) if !matches!(contact, Contact::Right | Contact::Middle) => Grab::Button(press),
                _ if !matches!(contact, Contact::Left | Contact::Right | Contact::Middle) => Grab::Talk(at, self.beside.back.value(now)),
                _ => Grab::Nothing,
            };
            self.beside.grab = Some((contact, grab));
            // Whoever touches the column means to write there.
            if self.beside.hover != Some(Press::Close) {
                self.out.push(Effect::ActivateChat);
            }
            return;
        }
        let Some((_, grab)) = self.beside.grab.filter(|g| g.0 == contact) else { return };
        match grab {
            Grab::Talk(from, back) if (at.y - from.y).abs() > SLACK * self.monitor.scale => self.chat_scroll(back + at.y - from.y, now, false),
            _ => self.beside.hover = self.chat_under(at, now),
        }
        if phase == Phase::Up {
            self.beside.grab = None;
            if let Grab::Button(press) = grab
                && self.beside.hover == Some(press)
            {
                if contact != Contact::Left {
                    self.beside.hover = None;
                }
                self.press_chat(press, now);
            }
        }
    }

    pub fn chat_cancel(&mut self, contact: Contact) {
        self.beside.grab.take_if(|g| g.0 == contact);
    }

    pub fn chat_hover(&mut self, at: Option<Point>) {
        let now = self.beside.now;
        self.beside.hover = at.and_then(|at| self.chat_under(at, now));
    }

    /// `notches`: 1 for one click of the wheel upwards, towards what was said before.
    pub fn chat_wheel(&mut self, notches: f32, now: Time) {
        let by = notches * 3.0 * LINE * self.monitor.scale;
        self.chat_scroll(self.beside.back.target() + by, now, true);
    }

    fn chat_scroll(&mut self, to: f32, now: Time, moves: bool) {
        let Some(layout) = &self.beside.layout else { return };
        let feel = self.feel(motion::CARD_GROWS).filter(|_| moves);
        self.beside.back.aim(to.clamp(0.0, layout.most_back()), now, feel);
    }

    pub fn press_chat(&mut self, press: Press, now: Time) {
        match press {
            Press::Program => self.next_program(),
            Press::New => {
                self.chat_to_end();
                self.new_conversation();
            }
            Press::Close => self.toggle_chat(now),
            Press::Send => self.submit(now),
            Press::Stop => _ = self.ask(Errand::ChatStop),
            Press::Settings => self.out.push(Effect::Main(Page::Settings)),
        }
    }

    fn chat_under(&self, at: Point, now: Time) -> Option<Press> {
        let body = self.chat_window(now).filter(|_| self.chat_shown())?;
        self.beside.layout.as_ref()?.controls(body).find(|(_, _, place)| place.contains(at)).map(|c| c.0)
    }

    // ---- Keyboard

    /// The column or its text field has got the keyboard, or lost it.
    pub fn chat_focus(&mut self, focused: bool, now: Time) {
        if focused && self.chat_shown() {
            // Whatever is held on the iPhone is let go before the first letter is written here.
            self.focus(false, now);
            self.beside.focused = true;
        } else {
            self.beside.focused = false;
        }
    }

    /// A key that the text field does not keep, by its number in Windows. None of them is for the iPhone.
    pub fn chat_key(&mut self, key: u16, ctrl: bool, now: Time) {
        // Its window may still hear the keyboard when it has gone, and then nothing there is meant.
        if !self.chat_shown() {
            return;
        }
        match key {
            ESCAPE => {
                self.beside.focused = false;
                self.keys_to_the_iphone();
                self.out.push(Effect::Activate);
            }
            K if ctrl => self.toggle_chat(now),
            _ => {}
        }
    }

    /// The person has typed in the field of the column.
    pub fn typed_beside(&mut self, text: String, lines: u32, now: Time) {
        self.beside.lines = lines;
        self.drafted(text, super::View::Card);
        self.tick(now);
    }

    /// What stands in the fields.
    pub fn draft(&self) -> &str {
        &self.corner.chat.draft
    }

    /// Where the text field of Windows belongs, if somebody can write beside the phone.
    pub fn writing_beside(&self, now: Time) -> Option<super::Writing> {
        let layout = self.beside.layout.as_ref().filter(|_| self.chat_shown())?;
        let body = self.chat_window(now)?;
        let surface = &self.env.surface;
        let rests = self.beside.seen.rests(now) && self.now.iter().all(|s| s.rests(now)) && !self.pointer.holds_window() && self.drawer.rests(now);
        Some(super::Writing {
            place: layout.text_place(body)?,
            rests,
            scale: self.monitor.scale,
            ink: surface.ink,
            ground: surface.field,
            letters: TEXT.0,
            hint: self.words().hint.into(),
        })
    }

    // ---- Time and what is to be seen

    pub(super) fn chat_animates(&self, now: Time) -> bool {
        !self.beside.seen.rests(now) || self.beside.layout.is_some() && !self.beside.back.rests(now)
    }

    pub(super) fn chat_next(&self, now: Time) -> Option<Time> {
        if !self.chat_shown() {
            return None;
        }
        let asks = (self.corner.chat.ais.is_none() && self.state.is_some()).then_some(self.beside.asked_at + ASKS_AGAIN).filter(|t| *t > now);
        let moves = (self.corner.chat.busy && self.env.motion).then_some(now + 1.0 / motion::MARKS_PER_SECOND);
        [asks, moves].into_iter().flatten().reduce(Time::min)
    }

    pub(super) fn chat_sheet(&self, now: Time) -> Option<Sheet> {
        let (body, layout) = (self.chat_window(now)?, self.beside.layout.as_ref()?);
        let look = chat::Look {
            layout: layout.clone(),
            body: rect(0.0, 0.0, body.w, body.h),
            back: self.beside.back.value(now),
            phase: if self.env.motion && self.corner.chat.busy { step(now % 3600.0) as f32 } else { 0.0 },
            hover: self.beside.hover,
            pressed: match self.beside.grab {
                Some((_, Grab::Button(press))) if self.beside.hover == Some(press) => Some(press),
                _ => None,
            },
            surface: self.env.surface,
            glass: self.env.glass,
        };
        Some(Sheet { kind: Kind::Chat, place: body, seen: self.beside.seen.value(now), look: Look::Chat(look.into()), area: None })
    }

    /// Its shadow lies with that of the phone. `back`: from the desktop into that window.
    pub(super) fn chat_tab(&self, back: Point, now: Time) -> Option<Tab> {
        let at = self.chat_window(now).filter(|_| self.chat_shown())?.moved(back);
        let s = self.monitor.scale;
        Some(Tab { at, round: [crate::theme::card::CORNER * s; 4], k: s, shadow: t::SHADOW })
    }

    /// Everything that can be pressed on the column, with its name and its place on the desktop.
    pub fn chat_buttons(&self, now: Time) -> Vec<(Press, String, Rect)> {
        let Some((body, layout)) = self.chat_window(now).filter(|_| self.chat_shown()).zip(self.beside.layout.as_ref()) else { return Vec::new() };
        layout.controls(body).map(|(press, name, place)| (press, name.to_owned(), place)).collect()
    }

    /// Everything the column says, with its place on the desktop.
    pub fn chat_texts(&self, now: Time) -> Vec<(String, Rect)> {
        let Some((body, layout)) = self.chat_window(now).filter(|_| self.chat_shown()).zip(self.beside.layout.as_ref()) else { return Vec::new() };
        layout.texts(body, self.beside.back.value(now)).map(|(text, place)| (text.to_owned(), place)).collect()
    }
}
