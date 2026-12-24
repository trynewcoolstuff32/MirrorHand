// SPDX-License-Identifier: FSL-1.1-MIT
//! What the window says while there is no picture, and what can be pressed there. Only the picture matters on this page:
//! whether the mouse works too is asked once it is there, beside the phone.

use serde_json::Value;

use super::App;
use crate::anim::{Fade, Time};
use crate::api::Errand;
use crate::control::Answer;
use crate::frames::{Status, Wanted};
use crate::geometry::{Point, Rect};
use crate::theme::{self, motion};
use crate::ui;
use crate::waiting::{Look, Page, Places, Press, Sign, WINDOW};

/// Whoever has found MirrorHand in the list has tapped it by then.
const HINTS_AFTER: Time = 15.0;
/// So long the wheel turns on the same page. After that it goes, or it would cost a laptop 8 % of a core all day.
const TURNS: Time = 60.0;

pub(super) struct Connect {
    /// What the keyboard would press.
    focus: Option<Press>,
    /// Which page is there, and how much of it.
    page: (Sign, &'static str, bool),
    there: Fade,
    hint: Fade,
    /// Until when the wheel turns, from the moment somebody can see this page.
    turns: Option<Time>,
    /// Since when somebody could see that the picture does not come.
    waits: Option<Time>,
    /// They have waited for long.
    waited: bool,
    /// The service knows how to start the mirroring from here.
    offered: bool,
    /// It is doing that, or has tried in vain.
    begun: bool,
    /// Why, in a sentence without its full stop.
    failed: Option<String>,
    /// A message of Windows about it is on the screen or in the list.
    pub told: bool,
}

impl Default for Connect {
    fn default() -> Connect {
        let (page, there, hint) = ((Sign::Corner, "", false), Fade::at(1.0), Fade::at(0.0));
        Connect { focus: None, page, there, hint, turns: None, waits: None, waited: false, offered: false, begun: false, failed: None, told: false }
    }
}

impl App {
    fn page(&self) -> Page {
        let (words, connect) = (self.words(), &self.connect);
        let page =
            |text, state| Page { sign: Sign::Corner, title: words.title, text, hint: String::new(), code: false, button: None, state: Some(state), help: true };
        // An iPhone asks before it connects, and by then it is too late to look for the code.
        let code = !self.header.pin.is_empty() && (self.header.wants_pin == Wanted::Soon || connect.waited);
        let by_hand = Page { code, ..page(words.by_hand, words.waits) };
        match self.header.status {
            Status::Missing if !self.trouble.is_empty() => {
                Page { sign: Sign::Broken, title: words.no_service, hint: self.trouble.clone(), state: None, help: false, ..page(words.start_anew, "") }
            }
            Status::Missing => Page { help: false, ..page(words.by_hand, words.starting) },
            Status::Asleep => Page { sign: Sign::Locked, title: words.locked.0, ..page(words.locked.1, words.waits) },
            Status::Waiting | Status::Connecting if self.header.wants_pin == Wanted::Now && !self.header.pin.is_empty() => {
                Page { sign: Sign::Code, title: words.code.0, ..page(words.code.1, words.waits) }
            }
            Status::Waiting if connect.begun => page(words.stay_unlocked, words.connecting),
            Status::Waiting => match &connect.failed {
                Some(reason) => Page { hint: format!("{reason}."), button: connect.offered.then_some(words.again), ..by_hand },
                None if connect.offered => Page { button: Some(words.connect), ..page(words.unlock_first, words.waits) },
                None => Page { hint: words.same_wifi.into(), ..by_hand },
            },
            Status::Connecting | Status::Running | Status::Interrupted => page(words.appears, words.connecting),
        }
    }

    pub(super) fn waiting_look(&self, now: Time) -> Look {
        Look {
            surface: self.env.surface,
            page: self.page(),
            code: self.header.pin.clone(),
            least: self.least_text(),
            small: self.small,
            large: self.is_large(),
            hint: self.connect.hint.value(now),
            there: self.connect.there.value(now),
            turn: self.wheel_turns(now).then(|| if self.env.motion { ui::turn(now) } else { 0.0 }),
            hover: self.pointer.hover().and_then(|c| if let super::Control::Waiting(press) = c { Some(press) } else { None }),
            pressed: self.pointer.waiting_pressed(),
            focus: self.connect.focus,
        }
    }

    fn wheel_turns(&self, now: Time) -> bool {
        self.connect.turns.is_none_or(|until| now < until)
    }

    fn least_text(&self) -> f32 {
        theme::waiting::LEAST_TEXT * self.monitor.scale
    }

    /// What can be pressed on the waiting screen now, and where it is. The keyboard goes through it in this order.
    pub(super) fn waiting_buttons(&self, now: Time) -> Vec<(Press, String, Rect)> {
        if self.is_live() || self.small || self.hidden {
            return Vec::new();
        }
        let page = self.page();
        let places = Places::new(&self.phone_now(now), self.least_text(), page.code);
        let connect = page.button.map(|text| (Press::Connect, text.to_owned(), places.button));
        let help = page.help.then(|| (Press::Help, self.words().help.to_owned(), places.help));
        let window = WINDOW.into_iter().zip(places.window).map(|(button, at)| (Press::Window(button), self.name(button).to_owned(), at));
        connect.into_iter().chain(help).chain(window).collect()
    }

    /// For tests, from above to below: the drawing, the text, the code, the hint, and the line that says what is going on.
    pub fn waiting_rest(&self, now: Time) -> [Rect; 5] {
        let look = self.waiting_look(now);
        let places = Places::new(&self.phone_now(now), look.least, look.page.code);
        let [text, code, hint] = look.lines(&self.letters, &places).unwrap_or_default();
        [places.art, text, code, hint, places.state]
    }

    pub(super) fn waiting_under(&self, at: Point, now: Time) -> Option<Press> {
        self.waiting_buttons(now).into_iter().find(|b| b.2.contains(at)).map(|b| b.0)
    }

    pub(super) fn press_waiting(&mut self, press: Press, now: Time) {
        self.connect.focus.take_if(|focus| *focus != press);
        match press {
            Press::Connect => self.start_mirroring(),
            Press::Help => _ = self.ask(Errand::Studio("doctor")),
            Press::Window(button) => self.click(button, now),
        }
    }

    /// A key while there is no picture, by its number in Windows. False if the page has no use for it.
    pub(super) fn waiting_key(&mut self, scan: u16, now: Time) -> bool {
        use super::pointer::{DOWN, ENTER, ESCAPE, LEFT, RIGHT, SPACE, TAB, UP};
        let all: Vec<_> = self.waiting_buttons(now).into_iter().map(|b| b.0).collect();
        if all.is_empty() {
            return false;
        }
        let focus = self.connect.focus.filter(|press| all.contains(press));
        let at = focus.and_then(|press| all.iter().position(|p| *p == press));
        match scan {
            TAB | DOWN | RIGHT => self.connect.focus = Some(all[at.map_or(0, |i| (i + 1) % all.len())]),
            UP | LEFT => self.connect.focus = Some(all[at.map_or(all.len(), |i| i + all.len()).wrapping_sub(1) % all.len()]),
            ESCAPE => self.connect.focus = None,
            // Without a choice it is the main thing, if there is one.
            ENTER | SPACE => {
                if let Some(press) = focus.or(all.contains(&Press::Connect).then_some(Press::Connect)) {
                    self.press_waiting(press, now);
                }
            }
            _ => return false,
        }
        true
    }

    pub(super) fn start_mirroring(&mut self) {
        self.connect.failed = None;
        if !std::mem::replace(&mut self.connect.begun, true) {
            self.ask(Errand::Connect);
        }
    }

    /// The service has started the mirroring, or it could not.
    pub(super) fn connect_answered(&mut self, answer: &Answer) {
        self.connect.begun = false;
        let Err(refusal) = answer else { return };
        let said = if refusal.code == "CONNECT_FAILED" { self.own_words(&refusal.detail) } else { self.reason(refusal) };
        let reason = said.trim_end_matches('.').to_owned();
        if self.hidden {
            self.in_vain(reason.clone());
        }
        self.connect.failed = Some(reason);
    }

    /// The service gives its reasons in English. One that is not known here is better than none.
    fn own_words(&self, detail: &str) -> String {
        let words = self.words();
        let known = words.reasons.iter().find(|(english, _)| *english == detail).map(|(_, own)| (*own).to_owned());
        known.unwrap_or_else(|| {
            let mut letters = detail.trim().chars();
            letters.next().map_or_else(|| words.not_started.into(), |first| first.to_uppercase().chain(letters).collect())
        })
    }

    /// Bluetooth is there, but not to the iPhone in use, and the person can do something about it.
    pub(super) fn why_apart(&self) -> Option<&'static str> {
        let apart = self.cut_off.is_some() && self.state.is_some();
        match self.why_not.as_str() {
            "another" if apart => Some(self.words().another),
            "unclear" if apart => Some(self.words().several),
            _ => None, // anything else passes by itself
        }
    }

    /// Something has changed at the service. A service that is gone offers nothing.
    pub(super) fn offers(&mut self, state: Option<&Value>) {
        self.connect.offered = state.is_some_and(|s| s["phone"]["connect"] == true);
    }

    /// Somebody looks again: the time until the hint begins anew.
    pub(super) fn waits_anew(&mut self) {
        self.connect.turns = None;
        self.connect.waits = None;
        self.connect.failed = None;
        self.connect.focus = None;
    }

    pub(super) fn tick_connect(&mut self, now: Time) {
        self.connect.failed.take_if(|_| self.header.status != Status::Waiting);
        let waits = self.header.status == Status::Waiting && !self.hidden && !self.connect.begun;
        self.connect.waits = if waits { self.connect.waits.or(Some(now)) } else { None };
        if self.is_live() {
            self.connect.focus = None;
            return;
        }
        self.connect.waited = self.connect.waits.is_some_and(|since| now - since >= HINTS_AFTER);
        let page = self.page();
        // A reason is said at once.
        let hints = !page.hint.is_empty() && (self.connect.waited || page.hint != self.words().same_wifi);
        let (turns, fades) = (self.seconds(motion::PAGE), self.seconds(motion::HINT));
        self.connect.hint.aim(if hints { 1.0 } else { 0.0 }, now, if hints { fades } else { 0.0 });
        let shows = (page.sign, page.text, page.code);
        if self.connect.page != shows {
            if !self.connect.page.1.is_empty() {
                self.connect.there = Fade::at(0.0);
            }
            self.connect.page = shows;
            self.connect.turns = None;
        }
        self.connect.turns = if self.hidden { None } else { self.connect.turns.or(Some(now + TURNS)) };
        self.connect.there.aim(1.0, now, turns);
    }

    pub(super) fn connect_animates(&self, now: Time) -> bool {
        !self.connect.hint.rests(now) || !self.connect.there.rests(now)
    }

    /// When the hint comes, and when the wheel goes on.
    pub(super) fn connect_next(&self, now: Time) -> [Option<Time>; 2] {
        let turns = self.env.motion && !self.small && self.live.value(now) < 1.0 && self.page().state.is_some() && self.wheel_turns(now);
        [self.connect.waits.map(|since| since + HINTS_AFTER).filter(|t| *t > now), turns.then(|| ui::next_turn(now))]
    }
}
