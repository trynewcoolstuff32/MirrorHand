// SPDX-License-Identifier: FSL-1.1-MIT
//! Mouse and keyboard, step by step. The page goes on by itself: as soon as they are there it tries them, and then it
//! gives way to «My iPhone».

use serde_json::json;

use super::data::State;
use super::item::{Form, Item, Sheet, Side, Tone};
use super::{Asked, Does, Home, Page};
use crate::anim::Time;
use crate::control::Answer;
use crate::geometry::{Rect, point, rect};
use crate::theme::home as t;

/// Everything has to be there for so long before it is tried. The iPhone needs a moment for a new mouse.
const SETTLED: Time = 2.0;
/// Until it is tried once more, and until a short break counts as one.
const AGAIN: Time = 5.0;
const TRIES: u32 = 3;
/// So long the good news stay before the page gives way.
const ENJOY: Time = 1.6;
/// Seconds that the service may need for the trial.
const PATIENCE: u64 = 60;

#[derive(Clone, Debug, Default, PartialEq)]
enum Stage {
    /// For the person, on the iPhone.
    #[default]
    Waits,
    /// They are there.
    Here,
    Tries,
    Works(Time),
    Failed(String),
}

#[derive(Default)]
pub struct Setup {
    stage: Stage,
    /// The person has connected them here. Only then they are tried without being asked.
    waited: bool,
    /// Since when all is there, and since when it is not any more.
    since: Option<Time>,
    lost: Option<Time>,
    again: Option<Time>,
    tries: u32,
}

impl Setup {
    pub fn begin(&mut self, state: &State) {
        let here = state.input();
        *self = Setup { stage: if here { Stage::Here } else { Stage::Waits }, waited: !here, ..Default::default() };
    }

    pub fn told(&mut self, state: &State, now: Time) {
        let all = state.input() && state.picture;
        self.since = if all { self.since.or(Some(now)) } else { None };
        self.lost = if state.input() { None } else { self.lost.or(Some(now)) };
        if state.input() && self.stage == Stage::Waits {
            self.stage = Stage::Here;
        }
        // The person works on the iPhone just now. Wait until there is quiet.
        if state.human && self.again.is_some() {
            self.again = Some(now + AGAIN);
        }
    }

    pub fn waits(&self, _state: &State) -> bool {
        matches!(self.stage, Stage::Waits | Stage::Tries) || self.stage == Stage::Here && self.waited
    }

    /// When it goes on by itself.
    pub fn next(&self, _now: Time) -> Option<Time> {
        let lost = self.lost.filter(|_| self.stage != Stage::Waits).map(|l| l + AGAIN);
        let on = match &self.stage {
            Stage::Here if self.waited => self.since.map(|s| self.again.unwrap_or(s + SETTLED)),
            Stage::Works(at) => Some(at + ENJOY),
            _ => None,
        };
        [lost, on].into_iter().flatten().reduce(Time::min)
    }
}

impl Home {
    pub(super) fn go_on(&mut self, now: Time) {
        if self.page != Page::Input || self.setup.next(now).is_none_or(|at| now < at) {
            return;
        }
        if self.setup.lost.is_some_and(|l| now >= l + AGAIN) {
            self.setup.begin(&self.state);
            return;
        }
        match self.setup.stage {
            Stage::Here => self.start_try(now),
            Stage::Works(_) => self.go(Page::Phone, now),
            _ => {}
        }
    }

    /// The iPhone moves by itself for some seconds, to see whether all of it arrives.
    pub(super) fn start_try(&mut self, _now: Time) {
        if self.setup.stage == Stage::Tries {
            return;
        }
        if matches!(self.setup.stage, Stage::Failed(_)) {
            self.setup.tries = 0;
        }
        self.setup.stage = Stage::Tries;
        self.setup.again = None;
        self.setup.tries += 1;
        self.ask_long(Asked::Try, "POST", "/v1/doctor/try", json!({}), PATIENCE);
    }

    pub(super) fn tried(&mut self, answer: Answer, now: Time) {
        if self.setup.stage != Stage::Tries {
            return;
        }
        let trial = Home::trial(answer);
        let last = self.setup.tries >= TRIES;
        // An older service cannot try it, and a person who is at work on the iPhone has seen that it works.
        let over = trial.code == "BAD_REQUEST" || trial.code == "HUMAN_IN_CONTROL" && last;
        self.setup.stage = if trial.done || over {
            self.say(self.words().works, now);
            self.message = None;
            Stage::Works(now)
        } else if !trial.code.is_empty() && !last {
            (self.setup.waited, self.setup.again) = (true, Some(now + AGAIN));
            Stage::Here
        } else {
            Stage::Failed(trial.advice)
        };
    }

    pub(super) fn input_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        let trail = self.crumb(sheet, area, words.my_iphone);
        sheet.words(words.input, t::CRUMB_HERE, Tone::Ink, rect(trail, t::TITLE_DOWN + 1.5 - 18.0, area.right() - 130.0 - trail, 36.0));
        // In a higher window everything keeps to the middle.
        let down = ((area.h - t::SIZE.1) * 0.42).max(-34.0);
        let middle = area.center().x - t::SETUP_MIDDLE;
        let art = |form, x: f32, y: f32, w: f32, h: f32| Item { mute: true, ..Item::new(form, rect(middle + x, y + down, w, h)) };
        sheet.put(art(Form::Mouse, -122.5, 124.0, 190.5, 93.2));
        let radio = t::ROUND + 3.2;
        sheet.put(art(Form::Radio, 62.4 - radio, 114.4 - radio, radio * 2.0, radio * 2.0));
        sheet.put(art(Form::Pointer, 103.5 - 14.0, 184.2 - 14.0, 28.0, 28.0));
        let (head, said) = match &self.setup.stage {
            Stage::Waits if self.mirrored() || self.state.picture => (words.picture_is_here, words.connect_mouse.to_owned()),
            Stage::Waits => (words.input_first, words.input_first_does.to_owned()),
            Stage::Here if self.setup.waited => (words.input_is_here, words.tries.to_owned()),
            Stage::Here => (words.input_is_here, words.input_first_does.to_owned()),
            Stage::Tries => (words.input_is_here, words.tries.to_owned()),
            Stage::Works(_) => (words.works, words.works_does.to_owned()),
            Stage::Failed(advice) => (words.does_not_work, advice.clone()),
        };
        let wide = rect(area.x, 0.0, area.w - 2.0 * t::SETUP_MIDDLE, 0.0);
        sheet.words_at(head, t::NAME, Tone::Ink, Side::Middle, rect(wide.x, 250.0 + down, wide.w, 46.0));
        let end = sheet.lines(&said, t::SAID, Tone::Soft, Side::Middle, rect(wide.x + 20.0, 297.0 + down, wide.w - 40.0, 90.0));
        let steps = matches!(self.setup.stage, Stage::Waits);
        if steps {
            let choose = words.step_choose.replace("{}", &self.pc);
            for (i, text) in [words.step_settings.to_owned(), words.step_assistive.to_owned(), choose].into_iter().enumerate() {
                let top = t::ROWS_TOP + down + t::ROW_HIGH * i as f32;
                sheet.line(area.x, area.right(), top);
                let place = rect(area.x + 9.0, top + 24.0 - t::NUMBER.1 / 2.0, t::NUMBER.0, t::NUMBER.1);
                sheet.put(Item { mute: true, ..Item::new(Form::Number(i as u32 + 1), place) });
                sheet.words(text, t::STEP, Tone::Ink, rect(area.x + t::STEP_TEXT, top, area.w - t::STEP_TEXT, t::ROW_HIGH));
            }
            sheet.line(area.x, area.right(), t::ROWS_TOP + down + t::ROW_HIGH * 3.0);
        } else {
            let again = match &self.setup.stage {
                Stage::Failed(_) => Some(words.again),
                Stage::Here if !self.setup.waited => Some(words.try_it),
                _ => None,
            };
            if let Some(text) = again {
                let wide = sheet.wide(text, t::MAIN) + 52.0;
                let place = rect(middle - wide / 2.0, end + 26.0, wide, t::MAIN_HIGH);
                sheet.put(Item::new(Form::Main(None), place).said(text).does(Does::Try));
            }
        }
        let foot = area.bottom() - 49.0 + if area.h > t::SIZE.1 { 6.0 } else { 0.0 };
        if self.setup.waits(&self.state) {
            let text = if steps { words.waits_for_input } else { words.trying };
            sheet.put(Item { mute: true, ..Item::new(Form::Waits(self.turning(now)), Rect::around(point(area.x + 12.5, foot), 22.0, 22.0)) });
            sheet.words(text, t::WAITS, Tone::Soft, rect(area.x + 39.8, foot - 14.0, area.w - 190.0, 28.0));
        }
        let leave = if steps { words.only_mirror } else { words.done };
        sheet.pill(Form::Pill(None), leave, Does::Go(Page::Phone), area.right(), foot + 0.5);
    }
}
