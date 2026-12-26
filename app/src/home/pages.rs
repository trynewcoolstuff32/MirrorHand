// SPDX-License-Identifier: FSL-1.1-MIT
//! «My iPhone», what an AI may do, the history, and the settings that are changed most often.

use serde_json::{Value, json};
use windows::Win32::Foundation::{FILETIME, SYSTEMTIME};
use windows::Win32::System::Time::{FileTimeToSystemTime, SystemTimeToTzSpecificLocalTime};

use super::item::{Form, Item, Sheet, Side, Tone};
use super::sign::Sign;
use super::{Asked, Does, Home, Page, Setting};
use crate::anim::Time;
use crate::devices;
use crate::frames::Status;
use crate::geometry::{Rect, point, rect};
use crate::theme::home as t;
use crate::words::Language;

/// What stands at the right end of a row.
enum End<'a> {
    State(&'a str, Option<Tone>),
    Switch(bool),
}

impl Home {
    // ---- Parts that several pages have

    /// The name of a page, and perhaps a button at its right.
    pub(super) fn title(&self, sheet: &mut Sheet, area: Rect, text: &str, button: Option<(&str, Does)>) {
        sheet.words(text, t::TITLE, Tone::Ink, rect(area.x, t::TITLE_DOWN - 20.0, area.w * 0.5, 40.0));
        if let Some((text, does)) = button {
            // Left of the buttons of the window.
            let right = area.x + sheet.wide(&sheet.items[sheet.items.len() - 1].text.clone(), t::TITLE) + 24.0;
            let right = right + sheet.pill_wide(text, false);
            sheet.pill(Form::Pill(None), text, does, right, t::TITLE_DOWN + 1.8);
        }
    }

    /// The way back to the page before. Returns where the name of this one begins.
    pub(super) fn crumb(&self, sheet: &mut Sheet, area: Rect, text: &str) -> f32 {
        let wide = sheet.wide(text, t::CRUMB);
        let place = rect(area.x - 8.0, t::TITLE_DOWN + 1.5 - 16.0, wide + 31.0 + 9.0, 32.0);
        sheet.put(Item::new(Form::Back, place).said(text).named(format!("{}: {text}", self.words().back)).does(Does::Back));
        let chevron = point(place.x + 31.0 + wide + 19.0, t::TITLE_DOWN + 1.5);
        sheet.put(Item { mute: true, ..Item::new(Form::Chevron, Rect::around(chevron, 14.0, 14.0)) });
        chevron.x + 21.0
    }

    /// There is nothing on this page yet.
    pub(super) fn nothing(&self, sheet: &mut Sheet, area: Rect, sign: Sign, text: &str, about: &str) {
        let middle = area.h * 0.45;
        sheet.sign(sign, 46.0, Tone::Soft, point(area.center().x, middle - 56.0));
        sheet.words_at(text, t::NAME_SMALLER, Tone::Ink, Side::Middle, rect(area.x, middle - 16.0, area.w, 32.0));
        if !about.is_empty() {
            sheet.words_at(about, t::ROW_STATE, Tone::Soft, Side::Middle, rect(area.x, middle + 19.0, area.w, 26.0));
        }
    }

    /// One row between two lines. With a second text below the first one it is higher.
    fn row(&self, sheet: &mut Sheet, at: Rect, sign: Sign, [text, about]: [&str; 2], does: Option<Does>, end: End) {
        let said = match &end {
            End::State(state, _) if !state.is_empty() => format!("{text}, {state}"),
            _ => text.to_owned(),
        };
        let chevron = matches!((&end, does), (End::State(..), Some(Does::Go(_) | Does::Mirror | Does::Skill(_))));
        let place = rect(at.x - 7.7, at.y, at.w + 15.4, at.h);
        match (&end, does) {
            // Of a row with a switch all of it can be pressed, and it is one thing for the keyboard.
            (End::Switch(on), Some(does)) => sheet.put(Item::new(Form::Row, place).named(said).does(does).is(*on)),
            (_, Some(does)) => sheet.put(Item::new(Form::Row, place).named(said).does(does)),
            _ => {}
        }
        let muted = std::mem::replace(&mut sheet.mute, does.is_some());
        sheet.sign(sign, t::ROW_SIGN, Tone::Ink, point(at.x + t::ROW_SIGN_AT, at.center().y));
        let left = at.x + t::ROW_TEXT;
        let mut right = at.right() - t::ROW_STATE_RIGHT;
        match end {
            End::State(state, tone) => {
                if chevron {
                    sheet.put(Item::new(Form::Chevron, Rect::around(point(at.right() - 12.6, at.center().y), 14.0, 14.0)));
                    right = at.right() - 36.6;
                }
                let wide = sheet.wide(state, t::ROW_STATE);
                sheet.words_at(state, t::ROW_STATE, Tone::Ink, Side::Right, rect(right - wide - 2.0, at.y, wide + 2.0, at.h));
                right -= wide;
                if let Some(tone) = tone {
                    let dot = point(right - t::DOT_BEFORE, at.center().y);
                    sheet.put(Item::new(Form::Dot(tone), Rect::around(dot, t::DOT * 2.0, t::DOT * 2.0)));
                    right = dot.x;
                }
            }
            End::Switch(on) => {
                let (w, h) = t::SWITCH;
                let place = rect(at.right() - 10.0 - w, at.center().y - h / 2.0, w, h);
                sheet.put(Item::new(Form::Switch { large: false }, place).is(on));
                right = place.x;
            }
        }
        let wide = right - left - 20.0;
        if about.is_empty() {
            sheet.words(text, t::ROW, Tone::Ink, rect(left, at.y, wide, at.h));
        } else {
            sheet.words(text, t::ROW_NAME, Tone::Ink, rect(left, at.center().y - 23.0, wide, 25.0));
            sheet.words(about, t::ROW_HINT, Tone::Soft, rect(left, at.center().y - 2.0, wide, 24.0));
        }
        sheet.mute = muted;
    }

    // ---- «My iPhone»

    /// The name of the iPhone, and what kind it is.
    fn phone(&self) -> (String, String) {
        let first = |a: &str, b: &str| if a.is_empty() { b.to_owned() } else { a.to_owned() };
        let name = first(&self.header.name, &self.state.name);
        let model = first(&self.header.model, &self.state.model);
        let model = devices::name(&model, "").to_owned();
        if name.is_empty() { (self.words().my_iphone.to_owned(), model) } else { (name, model) }
    }

    /// Whether an AI may do anything just now, and if it may, whether there is one.
    fn access(&self) -> &'static str {
        let words = self.words();
        match self.clients.as_ref().is_some_and(|c| c.iter().any(|c| c.connected)) {
            _ if self.state.paused => words.off,
            true => words.on,
            false => words.not_connected,
        }
    }

    pub(super) fn phone_page(&mut self, sheet: &mut Sheet, area: Rect) {
        let words = self.words();
        self.title(sheet, area, words.my_iphone, None);
        let more = area.h - t::SIZE.1;
        // In a higher window the picture grows first, and what is left over stays free at the bottom.
        let high = (t::LIVE_HIGH + more * 0.8).clamp(t::LIVE_HIGH - 90.0, 460.0);
        let wide = (high * self.ratio).min(area.w * 0.5);
        let high = wide / self.ratio;
        let middle = t::LIVE_TOP + high / 2.0;
        // The picture has a room of its own, so the texts do not move with its width.
        let room = (t::LIVE_AT * 2.0).max(wide + 60.0);
        let live = Rect::around(point(area.x + t::LIVE_AT.max(wide / 2.0 + 18.0), middle), wide, high);
        let mirrored = self.mirrored();
        let sign = match self.header.status {
            Status::Running => None,
            Status::Asleep => Some(Sign::Lock),
            _ => Some(Sign::Screens),
        };
        let (tab, tall) = t::LIVE_TAB;
        sheet.put(Item { mute: true, ..Item::new(Form::Handle, rect(live.right() - 0.6, middle - tall / 2.0 - 3.7, tab, tall)).does(Does::Mirror) });
        sheet.put(Item::new(Form::Live(sign), live).named(format!("{}: {}", words.live, words.open_mirror)).does(Does::Mirror));

        let x = area.x + room;
        let (name, model) = self.phone();
        // A long name gets smaller letters before it is cut.
        let font = if sheet.wide(&name, t::NAME) <= area.right() - x { t::NAME } else { t::NAME_SMALLER };
        sheet.words(name, font, Tone::Ink, rect(x, middle - 75.0, area.right() - x, 46.0));
        sheet.words(model, t::KIND, Tone::Soft, rect(x + 0.5, middle - 28.0, area.right() - x, 26.0));
        let main = sheet.wide(words.open_mirror, t::MAIN) + 50.0;
        let button = rect(x + 0.6, middle + 21.7, main, t::MAIN_HIGH);
        sheet.put(Item::new(Form::Main(None), button).said(words.open_mirror).does(Does::Mirror));
        let dots = point(button.right() + 13.9 + t::ROUND, button.center().y);
        sheet.put(Item::new(Form::More, Rect::around(dots, t::ROUND * 2.0, t::ROUND * 2.0)).named(words.more).does(Does::More));

        let top = live.bottom() + t::ROWS_TOP - t::LIVE_TOP - t::LIVE_HIGH;
        let (screen, tone) = match self.header.status {
            Status::Running => (words.mirrored, Some(Tone::There)),
            Status::Asleep => (words.locked, Some(Tone::There)),
            Status::Connecting => (words.connecting, Some(Tone::Missing)),
            Status::Interrupted => (words.broken, Some(Tone::Missing)),
            Status::Waiting | Status::Missing => (words.not_connected, Some(Tone::Missing)),
        };
        let input = self.state.input();
        let there = |yes: bool| if yes { (words.connected, Some(Tone::There)) } else { (words.not_connected, Some(Tone::Missing)) };
        let (mouse, dot) = there(input);
        let rows = [
            (Sign::Screens, words.screen, (!mirrored).then_some(Does::Mirror), End::State(screen, tone)),
            (Sign::Mouse, words.input, (!input).then_some(Does::Go(Page::Input)), End::State(mouse, dot)),
            (Sign::Prompt, words.access, Some(Does::Go(Page::Access)), End::State(self.access(), None)),
        ];
        for (i, (sign, text, does, end)) in rows.into_iter().enumerate() {
            let y = top + t::ROW_HIGH * i as f32;
            sheet.line(area.x, area.right(), y);
            self.row(sheet, rect(area.x, y, area.w, t::ROW_HIGH), sign, [text, ""], does, end);
        }
        let y = top + t::ROW_HIGH * 3.0;
        sheet.line(area.x, area.right(), y);
        let link = y + t::LINK_DOWN;
        sheet.put(Item { mute: true, ..Item::new(Form::Devices, Rect::around(point(area.x + 26.3, link + 0.5), 41.0, 34.0)) });
        sheet.words(words.phone_link, t::ROW_NAME, Tone::Ink, rect(area.x + 62.8, link - 22.6, area.w - 190.0, 24.0));
        sheet.words(words.phone_link_does, t::ROW_HINT, Tone::Soft, rect(area.x + 62.8, link - 2.8, area.w - 190.0, 24.0));
        sheet.pill(Form::Pill(Some(Sign::Out)), words.open, Does::PhoneLink, area.right(), link + 1.0);
        if let Some(last) = sheet.items.last_mut() {
            last.name = format!("{}: {}", words.phone_link, words.open);
        }
    }

    // ---- What an AI may do

    pub(super) fn access_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        self.title(sheet, area, words.access, None);
        let (w, h) = t::SWITCH_LARGE;
        let top = 78.0;
        let on = !self.state.paused;
        let switch = rect(area.right() - 10.0 - w, top + 30.0 - h / 2.0, w, h);
        let row = rect(area.x - 7.7, top - 4.0, area.w + 15.4, 68.0);
        sheet.put(Item::new(Form::Row, row).named(words.allow).does(Does::Access).is(on).if_can(self.heard));
        sheet.mute = true;
        sheet.put(Item::new(Form::Switch { large: true }, switch).is(on).if_can(self.heard));
        sheet.words(words.allow, t::NAME_SMALLER, Tone::Ink, rect(area.x + 6.0, top, switch.x - area.x - 20.0, 32.0));
        sheet.words(words.allow_does, t::ROW_HINT, Tone::Soft, rect(area.x + 6.5, top + 32.0, switch.x - area.x - 20.0, 24.0));
        sheet.mute = false;
        let head = top + 100.0;
        let clients = self.clients.clone().unwrap_or_default();
        sheet.words(words.programs, t::HEADING, Tone::Ink, rect(area.x + 6.0, head - 14.0, area.w * 0.5, 28.0));
        let within = rect(area.x - 9.0, head + 22.0, area.w + 18.0, area.h - head - 22.0);
        sheet.line(area.x, area.right(), within.y - 1.0);
        if clients.is_empty() {
            let text = if self.clients.is_some() { words.no_programs } else { words.not_there };
            sheet.words(text, t::ROW_STATE, Tone::Soft, rect(area.x + 6.0, within.y + 10.0, area.w, 28.0));
            return;
        }
        let rolled = self.rolls(within, t::ROW_HIGHER * clients.len() as f32 + 12.0, now);
        sheet.within = Some(within);
        for (i, client) in clients.iter().enumerate() {
            let y = within.y + t::ROW_HIGHER * i as f32 - rolled;
            let middle = y + t::ROW_HIGHER / 2.0;
            let (state, tone) = match client {
                c if !c.problem.is_empty() => (c.problem.as_str(), Tone::Missing),
                c if c.outdated => (words.outdated, Tone::Missing),
                c if c.connected => (words.connected, Tone::There),
                c if !c.installed => (words.not_installed, Tone::Missing),
                _ => (words.not_connected, Tone::Missing),
            };
            sheet.words(client.name.clone(), t::ROW_NAME, Tone::Ink, rect(area.x + 6.0, middle - 23.0, area.w - 190.0, 25.0));
            sheet.put(Item::new(Form::Dot(tone), Rect::around(point(area.x + 11.5, middle + 10.6), 8.0, 8.0)));
            sheet.words(state, t::ROW_HINT, Tone::Soft, rect(area.x + 23.0, middle - 2.0, area.w - 200.0, 24.0));
            let text = if client.outdated {
                words.renew
            } else if client.connected {
                words.cut
            } else {
                words.connect
            };
            if self.changing == Some(i) {
                sheet.put(Item::new(Form::Waits(self.turning(now)), Rect::around(point(area.right() - 24.0, middle), 20.0, 20.0)));
            } else if client.installed || client.connected {
                // Blue only where something is still to be done.
                let form = if client.connected && !client.outdated { Form::Bare(None) } else { Form::Pill(None) };
                sheet.pill(form, text, Does::Client(i), area.right() - 6.0, middle);
                if let Some(last) = sheet.items.last_mut() {
                    (last.name, last.dead) = (format!("{}: {text}", client.name), self.changing.is_some());
                }
            }
            sheet.line(area.x, area.right(), y + t::ROW_HIGHER);
        }
        sheet.within = None;
    }

    // ---- When which iPhone was here

    pub(super) fn history_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        let list = self.connections.clone().unwrap_or_default();
        self.title(sheet, area, words.history, (!list.is_empty()).then_some((words.clear, Does::Clear)));
        if list.is_empty() {
            let (text, about) = if self.heard { (words.no_history, words.no_history_does) } else { (words.not_there, "") };
            return self.nothing(sheet, area, Sign::Clock, text, about);
        }
        let within = rect(area.x - 9.0, t::HEAD + 8.0, area.w + 18.0, area.h - t::HEAD - 8.0);
        let german = self.env.language == Language::German;
        let wall = self.wall + now as i64;
        let day = |seconds: i64| Moment::of(seconds).day();
        let mut whole = 16.0;
        let mut rows = Vec::new();
        let mut last = None;
        for one in &list {
            let moment = Moment::of(one.began);
            if last != Some(moment.day()) {
                last = Some(moment.day());
                let title = if moment.day() == day(wall) {
                    words.today.to_owned()
                } else if moment.day() == day(wall - 86_400) {
                    words.yesterday.to_owned()
                } else {
                    moment.date(german)
                };
                rows.push((whole, Err(title)));
                whole += 42.0;
            }
            rows.push((whole, Ok((one, moment))));
            whole += t::ROW_HIGHER;
        }
        let rolled = self.rolls(within, whole, now);
        sheet.within = Some(within);
        for (down, row) in rows {
            let y = within.y - 16.0 + down - rolled;
            match row {
                Err(title) => {
                    sheet.words(title, t::HEADING, Tone::Ink, rect(area.x + 6.0, y + 12.0, area.w, 26.0));
                    sheet.line(area.x, area.right(), y + 41.0);
                }
                Ok((one, moment)) => {
                    let name = if one.name.is_empty() { words.my_iphone } else { &one.name };
                    let time = format!("{:02}:{:02}", moment.hour, moment.minute);
                    let long = if one.running { words.running.to_owned() } else { self.long(one.seconds) };
                    let tone = one.running.then_some(Tone::There);
                    self.row(sheet, rect(area.x, y, area.w, t::ROW_HIGHER), Sign::Phone, [name, &format!("{time} · {long}")], None, End::State("", None));
                    if let Some(tone) = tone {
                        let dot = point(area.right() - 20.0, y + t::ROW_HIGHER / 2.0);
                        sheet.put(Item { mute: true, ..Item::new(Form::Dot(tone), Rect::around(dot, t::DOT * 2.0, t::DOT * 2.0)) });
                    }
                    sheet.line(area.x, area.right(), y + t::ROW_HIGHER);
                }
            }
        }
        sheet.within = None;
    }

    /// How long something took.
    fn long(&self, seconds: u64) -> String {
        let words = self.words();
        let minutes = (seconds + 30) / 60;
        match (seconds, minutes) {
            (..60, _) => words.seconds.replace("{}", &seconds.to_string()),
            (_, ..60) => words.minutes.replace("{}", &minutes.to_string()),
            _ => words.hours.replacen("{}", &(minutes / 60).to_string(), 1).replacen("{}", &(minutes % 60).to_string(), 1),
        }
    }

    // ---- The settings

    /// How a setting stands, or None if this service does not have it.
    fn value(&self, setting: Setting) -> Option<bool> {
        let values = &self.values;
        match setting {
            Setting::Autostart => values["autostart"].as_bool(),
            Setting::AutoConnect => values["auto_connect"].as_bool(),
            Setting::Sound => values["sound"].as_bool(),
            Setting::AiFrame => values["ai_frame"].as_bool(),
            Setting::Notify => values["notify"]["pc"].as_bool(),
            Setting::Notices => values["notices"].as_bool(),
            Setting::Journal => values["journal"]["on"].as_bool(),
            Setting::AskToSend => values["approvals"]["send"].as_str().map(|v| v != "allow"),
        }
    }

    pub(super) fn set(&mut self, setting: Setting) {
        let Some(on) = self.value(setting).map(|on| !on) else { return };
        let change = match setting {
            Setting::Autostart => json!({ "autostart": on }),
            Setting::AutoConnect => json!({ "auto_connect": on }),
            Setting::Sound => json!({ "sound": on }),
            Setting::AiFrame => json!({ "ai_frame": on }),
            Setting::Notify => json!({"notify": {"pc": on}}),
            Setting::Notices => json!({ "notices": on }),
            Setting::Journal => json!({"journal": {"on": on}}),
            Setting::AskToSend => json!({"approvals": {"send": if on { "ask" } else { "allow" }}}),
        };
        // The switch turns at once. If the service refuses, its answer turns it back.
        merge(&mut self.values, &change);
        self.ask(Asked::Values, "PUT", "/v1/settings", change);
        if let Some(asked) = self.asked.get_mut(&self.tickets) {
            *asked = Asked::Changed;
        }
    }

    pub(super) fn settings_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        self.title(sheet, area, words.settings, None);
        if self.values.is_null() {
            return self.nothing(sheet, area, Sign::Gear, words.not_there, "");
        }
        let rows = [
            (Setting::Autostart, Sign::Power, words.autostart),
            (Setting::AutoConnect, Sign::Link, words.auto_connect),
            (Setting::Sound, Sign::Sound, words.sound),
            (Setting::AiFrame, Sign::Tap, words.ai_frame),
            (Setting::Notify, Sign::Phone, words.notify),
            (Setting::Notices, Sign::Bell, words.notices),
            (Setting::Journal, Sign::Clock, words.journal),
            (Setting::AskToSend, Sign::Hand, words.ask_to_send),
        ];
        let rows: Vec<_> = rows.into_iter().filter_map(|(setting, sign, text)| Some((setting, sign, text, self.value(setting)?))).collect();
        let within = rect(area.x - 9.0, t::HEAD + 12.0, area.w + 18.0, area.h - t::HEAD - 12.0);
        let high = 52.0;
        let whole = high * rows.len() as f32 + 64.0;
        let rolled = self.rolls(within, whole, now);
        sheet.within = Some(within);
        let mut y = within.y + 4.0 - rolled;
        for (i, (setting, sign, text, on)) in rows.into_iter().enumerate() {
            if i > 0 {
                sheet.line(area.x, area.right(), y);
            }
            self.row(sheet, rect(area.x, y, area.w, high), sign, [text, ""], Some(Does::Set(setting)), End::Switch(on));
            y += high;
        }
        sheet.line(area.x, area.right(), y);
        let wide = sheet.wide(words.all_settings, t::PILL) + 12.0;
        sheet.put(Item::new(Form::Link, rect(area.x, y + 16.0, wide, 28.0)).said(words.all_settings).does(Does::AllSettings));
        sheet.within = None;
    }
}

/// Puts new values over old ones, also inside of groups.
fn merge(old: &mut Value, new: &Value) {
    match (old, new) {
        (Value::Object(old), Value::Object(new)) => {
            for (name, value) in new {
                merge(old.entry(name.clone()).or_insert(Value::Null), value);
            }
        }
        (old, new) => *old = new.clone(),
    }
}

/// A moment as the clock on the wall shows it.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Moment {
    year: u16,
    month: u16,
    day: u16,
    hour: u16,
    minute: u16,
}

impl Moment {
    /// `seconds` since 1970.
    fn of(seconds: i64) -> Moment {
        // Windows counts in steps of 100 ns since 1601.
        let ticks = ((seconds + 11_644_473_600).max(0) as u64) * 10_000_000;
        let file = FILETIME { dwLowDateTime: ticks as u32, dwHighDateTime: (ticks >> 32) as u32 };
        let (mut world, mut here) = (SYSTEMTIME::default(), SYSTEMTIME::default());
        unsafe {
            // Only a year behind 30000 could be refused.
            let _ = FileTimeToSystemTime(&file, &mut world);
            if SystemTimeToTzSpecificLocalTime(None, &world, &mut here).is_err() {
                here = world;
            }
        }
        Moment { year: here.wYear, month: here.wMonth, day: here.wDay, hour: here.wHour, minute: here.wMinute }
    }

    fn day(self) -> (u16, u16, u16) {
        (self.year, self.month, self.day)
    }

    fn date(self, german: bool) -> String {
        const GERMAN: [&str; 12] = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
        const ENGLISH: [&str; 12] = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
        let month = usize::from(self.month.clamp(1, 12) - 1);
        if german { format!("{}. {} {}", self.day, GERMAN[month], self.year) } else { format!("{} {} {}", self.day, ENGLISH[month], self.year) }
    }
}
