// SPDX-License-Identifier: FSL-1.1-MIT
//! The page with the skills, and the page of one of them: what it needs, what it does, and the button that starts it.

use serde_json::{Map, Value, json};

use super::data::Skill;
use super::flow;
use super::item::{Form, Item, Sheet, Side, Tone};
use super::sign::Sign;
use super::{Asked, Does, Effect, Home, Page, Writing};
use crate::anim::Time;
use crate::control::Answer;
use crate::geometry::{Rect, point, rect};
use crate::theme::home as t;

/// A skill may wait for the person at the iPhone.
const PATIENCE: u64 = 900;

#[derive(Default)]
pub struct Skills {
    /// None as long as nobody has told.
    list: Option<Vec<Skill>>,
    /// The name of the one that is open.
    pub open: Option<String>,
    /// What the person has entered for it.
    values: Vec<String>,
    writing: Option<usize>,
    /// The number of its run, and its name.
    running: Option<(u64, String)>,
}

impl Skills {
    fn here(&self) -> Option<&Skill> {
        let open = self.open.as_ref()?;
        self.list.as_ref()?.iter().find(|s| s.name == *open)
    }

    pub fn runs(&self) -> bool {
        self.running.is_some()
    }
}

impl Home {
    /// The list from the service. What was known about the open one stays, until its file comes again.
    pub(super) fn skills_are(&mut self, mut new: Vec<Skill>) {
        for skill in &mut new {
            if let Some(old) = self.skills.list.iter().flatten().find(|o| o.name == skill.name).filter(|o| o.text.is_some()) {
                (skill.text, skill.inputs) = (old.text.clone(), old.inputs.clone());
            }
        }
        self.skills.list = Some(new);
        if let Some(open) = self.skills.open.clone() {
            self.ask(Asked::Skill(open.clone()), "GET", format!("/v1/skills/{open}"), Value::Null);
        }
    }

    pub(super) fn skill_is(&mut self, name: &str, answer: &Value) {
        let Some(new) = Skill::of(if answer["skill"].is_object() { &answer["skill"] } else { answer }) else { return };
        let is_open = self.skills.open.as_deref() == Some(name);
        let Some(old) = self.skills.list.iter_mut().flatten().find(|s| s.name == name) else { return };
        // The inputs come in another order now. What was entered moves with its name.
        let before = old.inputs.clone();
        *old = new;
        if is_open {
            let of = |wanted: &str| before.iter().position(|b| b.0 == wanted).and_then(|at| self.skills.values.get(at).cloned()).unwrap_or_default();
            self.skills.values = old.inputs.iter().map(|i| of(&i.0)).collect();
        }
    }

    pub(super) fn open_skill(&mut self, index: usize, now: Time) {
        let Some(skill) = self.skills.list.as_ref().and_then(|l| l.get(index)) else { return };
        let (name, inputs) = (skill.name.clone(), skill.inputs.len());
        self.skills.values = vec![String::new(); inputs];
        self.skills.open = Some(name.clone());
        self.skills.writing = None;
        self.turn(now);
        self.ask(Asked::Skill(name.clone()), "GET", format!("/v1/skills/{name}"), Value::Null);
        self.ask(Asked::Values, "GET", "/v1/settings", Value::Null);
    }

    // ---- Its inputs

    /// The text field of Windows comes to this input.
    pub(super) fn enter_field(&mut self, index: usize, _now: Time) {
        if self.skills.writing != Some(index) && index < self.skills.values.len() {
            self.skills.writing = Some(index);
            self.focus = Some(Does::Input(index));
            self.out.push(Effect::Write(self.skills.values[index].clone()));
        }
    }

    pub(super) fn leave_field(&mut self, _now: Time) {
        self.skills.writing = None;
    }

    /// The text field has another text.
    pub fn typed(&mut self, text: &str) {
        if let Some(value) = self.skills.writing.and_then(|i| self.skills.values.get_mut(i)) {
            text.clone_into(value);
        }
    }

    /// Where the text field of Windows has to be now.
    pub fn writing(&self, now: Time) -> Option<Writing> {
        let index = self.skills.writing.filter(|_| self.page == Page::Skills && self.menu.is_none())?;
        let item = self.items.iter().find(|i| i.does == Some(Does::Input(index)))?;
        let seen = item.seen().filter(|s| s.h >= item.place.h - 1.0 && self.turned.rests(now))?;
        let Form::Field { hint, .. } = &item.form else { return None };
        let inside = rect(seen.x + t::INPUT_SIDE - 2.0, seen.y + 5.0, seen.w - 2.0 * (t::INPUT_SIDE - 2.0), seen.h - 10.0);
        Some(Writing { place: inside.times(self.scale).rounded(), hint: hint.clone(), name: item.name.clone() })
    }

    // ---- Its run

    pub(super) fn run_skill(&mut self, now: Time) {
        let Some(skill) = self.skills.here().cloned().filter(|_| !self.skills.runs()) else { return };
        if let Some(empty) = self.skills.values.iter().position(|v| v.trim().is_empty()) {
            let label = flow::label(&skill.inputs[empty].0);
            self.say(self.words().missing.replace("{}", &label), now);
            self.enter_field(empty, now);
            return;
        }
        self.leave_field(now);
        let inputs: Map<String, Value> = skill.inputs.iter().zip(&self.skills.values).map(|((name, _), v)| (name.clone(), json!(v.trim()))).collect();
        let ticket = self.ask_long(Asked::Run, "POST", format!("/v1/skills/{}/run", skill.name), json!({ "inputs": inputs }), PATIENCE);
        self.skills.running = Some((ticket, skill.name));
    }

    /// Hanging up stops it before its next step.
    pub(super) fn stop_skill(&mut self, _now: Time) {
        if let Some((ticket, _)) = self.skills.running.take() {
            self.asked.remove(&ticket);
            self.out.push(Effect::Cancel(ticket));
        }
    }

    pub(super) fn ran(&mut self, answer: Answer, now: Time) {
        self.skills.running = None;
        match answer {
            Ok(value) => {
                let text = value["text"].as_str().map(str::trim).filter(|t| !t.is_empty() && !t.contains('\n') && t.chars().count() < 90);
                self.say(text.unwrap_or(self.words().finished).to_owned(), now);
            }
            Err(refusal) => self.refuse(&refusal, now),
        }
    }

    // ---- To see

    pub(super) fn skills_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        self.title(sheet, area, words.skills, Some((words.manage, Does::Manage)));
        let list = self.skills.list.clone().unwrap_or_default();
        if list.is_empty() {
            if self.skills.list.is_some() || !self.heard {
                let text = if self.heard { words.no_skills } else { words.not_there };
                self.nothing(sheet, area, Sign::Bolt, text, "");
            }
            return;
        }
        let within = rect(area.x - 9.0, t::HEAD + 8.0, area.w + 18.0, area.h - t::HEAD - 8.0);
        let rolled = self.rolls(within, t::ROW_HIGHER * list.len() as f32 + 16.0, now);
        sheet.within = Some(within);
        for (i, skill) in list.iter().enumerate() {
            let top = within.y + 2.0 + t::ROW_HIGHER * i as f32 - rolled;
            let place = rect(area.x - 7.7, top, area.w + 15.4, t::ROW_HIGHER);
            let state = if !skill.problem.is_empty() {
                Some(words.broken_skill)
            } else if skill.draft {
                Some(words.draft)
            } else {
                None
            };
            let runs = self.skills.running.as_ref().is_some_and(|r| r.1 == skill.name);
            let about = state.unwrap_or(&skill.about);
            let name = if about.is_empty() { skill.title.clone() } else { format!("{}, {about}", skill.title) };
            sheet.put(Item::new(Form::Row, place).named(name).does(Does::Skill(i)));
            sheet.mute = true;
            let tile = Rect::around(point(area.x + 7.0 + t::TILE_SMALL / 2.0, top + t::ROW_HIGHER / 2.0), t::TILE_SMALL, t::TILE_SMALL);
            sheet.put(Item::new(Form::Tile(flow::sign(&skill.name, &skill.about), color(&skill.name)), tile));
            let text = rect(area.x + t::ROW_TEXT, top + 7.5, area.w - t::ROW_TEXT - 60.0, 24.0);
            sheet.words(skill.title.clone(), t::ROW_NAME, Tone::Ink, text);
            sheet.words(if runs { words.runs } else { about }, t::ROW_HINT, Tone::Soft, text.moved(point(0.0, 21.0)));
            sheet.put(Item::new(Form::Chevron, Rect::around(point(area.right() - 12.6, top + t::ROW_HIGHER / 2.0), 14.0, 14.0)));
            if i + 1 < list.len() {
                sheet.line(area.x, area.right(), top + t::ROW_HIGHER - 0.5);
            }
            sheet.mute = false;
        }
        sheet.within = None;
    }

    pub(super) fn skill_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        let trail = self.crumb(sheet, area, words.skills);
        let Some(skill) = self.skills.here().cloned() else { return };
        sheet.words(skill.title.clone(), t::CRUMB_HERE, Tone::Ink, rect(trail, t::TITLE_DOWN + 1.5 - 18.0, area.right() - 130.0 - trail, 36.0));
        let tile = rect(area.x + 7.7, 74.4, t::TILE, t::TILE);
        sheet.put(Item { mute: true, ..Item::new(Form::Tile(flow::sign(&skill.name, &skill.about), color(&skill.name)), tile) });
        let beside = rect(tile.right() + 29.0, 76.0, area.right() - tile.right() - 29.0, 46.0);
        sheet.words(skill.title.clone(), t::NAME, Tone::Ink, beside);
        let (about, tone) = if skill.problem.is_empty() { (words.local.to_owned(), Tone::Soft) } else { (skill.problem.clone(), Tone::Ink) };
        sheet.words(about, t::KIND, tone, rect(beside.x + 1.0, 121.0, beside.w, 26.0));
        let foot = area.bottom() - 60.7;
        let within = rect(area.x - 9.0, 182.0, area.w + 18.0, foot - 182.0);
        let asks = self.values["approvals"]["send"].as_str().is_none_or(|v| v == "ask");
        let steps = flow::steps(skill.text.as_deref().unwrap_or(""), asks.then_some(words.ask_before), self.env.language);
        let filled = self.skills.values.iter().enumerate().map(|(i, v)| self.skills.writing != Some(i) && !v.is_empty() && i + 1 < skill.inputs.len());
        let calm: Vec<bool> = filled.collect();
        let inputs: Vec<f32> = calm.iter().map(|calm| if *calm { 47.4 } else { 65.6 }).collect();
        let whole = inputs.iter().sum::<f32>() + 54.0 + t::FLOW_HIGH * steps.len() as f32;
        let rolled = self.rolls(within, whole, now);
        sheet.within = Some(within);
        let mut y = within.y + 0.8 - rolled;
        for (i, ((name, about), high)) in skill.inputs.iter().zip(&inputs).enumerate() {
            sheet.line(area.x + 4.0, area.right() - 5.0, y);
            let label = flow::label(name);
            let middle = y + high / 2.0;
            sheet.mute = true;
            sheet.words(label.clone(), t::ROW, Tone::Ink, rect(area.x + t::INPUT_LABEL, middle - 14.0, t::INPUT_AT - 20.0, 28.0));
            sheet.mute = false;
            let left = area.x + t::INPUT_AT - 7.0;
            let place = rect(left, middle - t::INPUT_HIGH / 2.0, area.right() - 5.6 - left, t::INPUT_HIGH);
            let field = Form::Field { hint: about.clone(), calm: calm[i] };
            sheet.put(Item::new(field, place).said(self.skills.values[i].clone()).named(label).does(Does::Input(i)));
            y += high;
        }
        sheet.line(area.x + 4.0, area.right() - 5.0, y);
        if !steps.is_empty() {
            sheet.words(words.flow, t::HEADING, Tone::Ink, rect(area.x + t::INPUT_LABEL, y + 21.0, 300.0, 28.0));
        }
        y += 54.0;
        for (i, step) in steps.iter().enumerate() {
            let middle = y + t::FLOW_HIGH * (i as f32 + 0.5);
            sheet.sign(step.sign, t::FLOW_SIGN, Tone::Ink, point(area.x + t::ROW_SIGN_AT, middle));
            sheet.words(step.text.clone(), t::ROW, Tone::Ink, rect(area.x + 60.0, middle - 14.0, area.w - 110.0, 28.0));
            if step.asks {
                sheet.sign(Sign::Lock, 19.0, Tone::Ink, point(area.right() - 24.6, middle));
            }
            if i + 1 < steps.len() {
                sheet.line(area.x + 4.0, area.right() - 5.0, middle + t::FLOW_HIGH / 2.0);
            }
        }
        sheet.within = None;
        sheet.line(area.x + 4.0, area.right() - 5.0, foot);
        let middle = foot + 28.0;
        let edit = sheet.wide(words.edit, t::PILL) + 12.0;
        sheet.put(Item::new(Form::Link, rect(area.x - 2.0, middle - 14.0, edit, 28.0)).said(words.edit).does(Does::Edit));
        let runs = self.skills.running.as_ref().is_some_and(|r| r.1 == skill.name);
        if runs {
            let left = sheet.pill(Form::Pill(Some(Sign::Stop)), words.stop, Does::Stop, area.right(), middle);
            sheet.put(Item { mute: true, ..Item::new(Form::Waits(self.turning(now)), Rect::around(point(left - 24.0, middle), 20.0, 20.0)) });
            let text = if self.state.what.is_empty() { words.runs.to_owned() } else { self.state.what.clone() };
            sheet.words_at(text, t::ROW_STATE, Tone::Soft, Side::Right, rect(area.x + edit + 12.0, middle - 13.0, left - 44.0 - area.x - edit - 12.0, 26.0));
        } else {
            sheet.pill(Form::Main(Some(Sign::Play)), words.start, Does::Start, area.right(), middle);
            if let Some(last) = sheet.items.last_mut() {
                last.dead = !skill.problem.is_empty() || self.skills.runs();
            }
        }
    }
}

/// Always the same colour for the same skill.
fn color(name: &str) -> usize {
    name.bytes().fold(0_usize, |sum, b| sum.wrapping_mul(31).wrapping_add(usize::from(b)))
}
