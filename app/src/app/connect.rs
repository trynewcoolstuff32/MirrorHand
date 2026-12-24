// SPDX-License-Identifier: FSL-1.1-MIT
//! The waiting screen says how far each of the two connections is, because one without the other looks like a mistake:
//! Bluetooth carries the touches, the Wi-Fi carries the picture.

use serde_json::Value;

use super::App;
use crate::anim::{Fade, Time};
use crate::api::Errand;
use crate::control::Answer;
use crate::frames::Status;
use crate::geometry::{Point, Rect};
use crate::theme::{self, motion};
use crate::waiting::{Look, Press, Row, Step};

/// Whoever has found MirrorHand in the list has tapped it by then.
const HELPS_AFTER: Time = 30.0;

pub(super) struct Connect {
    /// The line whose advice can be read.
    open: Option<Press>,
    rows: [Fade; 2],
    hover: Option<Press>,
    /// Since when somebody could see that the picture does not come.
    waits: Option<Time>,
    help: Fade,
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
        Connect { open: None, rows: [Fade::at(0.0); 2], hover: None, waits: None, help: Fade::at(0.0), offered: false, begun: false, failed: None, told: false }
    }
}

impl App {
    /// Under this name the iPhone lists this PC.
    pub fn named(&mut self, pc: String) {
        self.pc = pc;
    }

    /// Touches and picture.
    fn steps(&self) -> [Step; 2] {
        let control = match &self.state {
            None => Step::Starts,
            Some(_) if self.cut_off.is_none() => Step::Done,
            Some(_) => Step::Waits,
        };
        let picture = match self.header.status {
            Status::Missing => Step::Starts,
            Status::Waiting if self.connect.begun => Step::Connects,
            Status::Waiting if self.connect.offered => Step::Offers,
            Status::Waiting => Step::Waits,
            Status::Asleep => Step::Locked,
            Status::Connecting | Status::Running | Status::Interrupted => Step::Connects,
        };
        [control, picture]
    }

    pub(super) fn waiting_look(&self, now: Time) -> Look {
        let words = self.words();
        let control = match (self.settings.paired, self.pc.as_str()) {
            (true, _) => words.come_near.to_owned(),
            (false, "") => words.pair.replace("«{}»", words.this_pc),
            (false, pc) => words.pair.replace("{}", pc),
        };
        let control = self.why_apart().map_or(control, str::to_owned);
        let picture = match &self.connect {
            Connect { begun: true, .. } => words.stay_unlocked.to_owned(),
            Connect { failed: Some(reason), .. } => format!("{reason}. {}", words.start_there),
            Connect { offered: true, .. } => words.unlock_first.to_owned(),
            _ => words.same_wifi.to_owned(),
        };
        let advice = [control, picture];
        let (phone, least) = (self.phone_now(now), theme::waiting::LEAST_TEXT * self.monitor.scale);
        let mut open = self.connect.rows.iter().map(|f| f.value(now));
        let mut advice = advice.into_iter();
        let rows = self.steps().map(|step| Row::new(step, advice.next().unwrap_or_default(), open.next().unwrap_or_default(), &phone, least, &self.letters));
        Look {
            dark: self.env.dark,
            pin: self.header.pin.clone(),
            status: self.header.status,
            trouble: self.trouble.clone(),
            least,
            pulse: self.pulse(now),
            rows,
            help: self.connect.help.value(now),
            hover: self.connect.hover,
        }
    }

    /// What can be pressed on the waiting screen now, and where it is.
    pub(super) fn waiting_buttons(&self, now: Time) -> Vec<(Press, Rect)> {
        if self.is_live() || self.small || self.hidden {
            return Vec::new();
        }
        let look = self.waiting_look(now);
        if look.fails() {
            return Vec::new();
        }
        let places = look.places(&self.phone_now(now));
        let rows = [Press::Control, Press::Picture].into_iter().zip(places.rows).zip(self.steps());
        let mut all: Vec<_> = rows.filter(|(_, step)| matches!(step, Step::Waits | Step::Offers)).map(|(row, _)| row).collect();
        all.extend((self.connect.help.target() > 0.0).then_some((Press::Help, places.help)));
        all
    }

    /// For tests: where the three steps are, and the code if it can be seen.
    pub fn waiting_rest(&self, now: Time) -> (Rect, Option<Rect>) {
        let places = self.waiting_look(now).places(&self.phone_now(now));
        (places.steps, (places.pin_seen > 0.0).then_some(places.pin))
    }

    pub(super) fn waiting_under(&self, at: Point, now: Time) -> Option<Press> {
        self.waiting_buttons(now).into_iter().find(|b| b.1.contains(at)).map(|b| b.0)
    }

    pub(super) fn waiting_hover(&mut self, at: Option<Point>, now: Time) {
        self.connect.hover = at.and_then(|p| self.waiting_under(p, now));
    }

    pub(super) fn press_waiting(&mut self, press: Press) {
        let connect = &mut self.connect;
        match press {
            Press::Help => _ = self.ask(Errand::Studio("doctor")),
            Press::Picture if connect.offered => self.start_mirroring(),
            Press::Picture if connect.failed.is_some() => connect.failed = None,
            _ => connect.open = if connect.open == Some(press) { None } else { Some(press) },
        }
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

    pub(super) fn offers_to_connect(&self) -> bool {
        self.connect.offered
    }

    /// Somebody looks again: the time until help is offered begins anew.
    pub(super) fn waits_anew(&mut self) {
        self.connect.waits = None;
        self.connect.failed = None;
    }

    pub(super) fn tick_connect(&mut self, now: Time) {
        let waits = self.header.status == Status::Waiting && !self.hidden && !self.connect.begun;
        self.connect.failed.take_if(|_| self.header.status != Status::Waiting);
        // Only one of them speaks without being asked.
        let picture = self.connect.begun || self.connect.failed.is_some() || self.connect.offered;
        let speaks = if self.header.status == Status::Waiting && picture {
            Some(Press::Picture)
        } else if self.why_apart().is_some() && self.connect.open.is_none() {
            Some(Press::Control)
        } else {
            None
        };
        self.connect.waits = if waits { self.connect.waits.or(Some(now)) } else { None };
        let helps = self.connect.waits.is_some_and(|since| now - since >= HELPS_AFTER);
        let (opens, fades) = (self.seconds(motion::ADVICE), self.seconds(motion::LINK));
        self.connect.help.aim(if helps { 1.0 } else { 0.0 }, now, fades);
        for ((row, step), fade) in [Press::Control, Press::Picture].into_iter().zip(self.steps()).zip(&mut self.connect.rows) {
            // The advice has helped.
            self.connect.open.take_if(|open| *open == row && step != Step::Waits);
            // What the button needs has to be read before it is pressed.
            let open = self.connect.open == Some(row) || speaks == Some(row);
            fade.aim(if open { 1.0 } else { 0.0 }, now, opens);
        }
    }

    pub(super) fn connect_animates(&self, now: Time) -> bool {
        !self.connect.help.rests(now) || self.connect.rows.iter().any(|f| !f.rests(now))
    }

    pub(super) fn connect_next(&self) -> Option<Time> {
        self.connect.waits.map(|since| since + HELPS_AFTER)
    }
}
