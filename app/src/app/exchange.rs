// SPDX-License-Identifier: FSL-1.1-MIT
//! Files, text and pictures between this PC and the iPhone. What is dropped or pasted goes there one after the other,
//! and the drawer says how far it is. What was copied on the iPhone comes here if the person wants it.

use std::collections::VecDeque;
use std::path::PathBuf;

use serde_json::Value;

use super::{App, Effect};
use crate::anim::{Fade, Time};
use crate::api::Errand;
use crate::content::Content;
use crate::control::{Answer, Command, Refusal};
use crate::drawer::Notice;
use crate::frames::Status;
use crate::geometry::Point;
use crate::keys::{CMD, COPY, LEFT_CMD, PASTE};
use crate::theme::motion;
use crate::touch::Spot;

/// The iPhone needs a moment to copy before anybody asks what it has copied.
const COPIES_FOR: f64 = 0.4;
/// How long a result stands in the drawer: a good one, one that asks for something, a bad one.
const GOOD_FOR: f64 = 2.4;
const TELLS_FOR: f64 = 5.0;
const WRONG_FOR: f64 = 6.0;
const OFFERS_FOR: f64 = 6.0;
/// A page on the iPhone closes itself after ten minutes. Then nobody waits for it any more.
const PAGE_FOR: f64 = 630.0;
/// For so long keys wait behind something that is being pasted, as they do in the service. Later nobody expects them any more.
const KEEPS: f64 = 10.0;
/// What has reached the app in front. After anything else, an Enter would land in the wrong place.
const THERE: [&str; 2] = ["typed", "pasted"];
/// The answer and the news that all is over come on two ways, so either may be first. Nobody saves a file so quickly.
const AT_ONCE: f64 = 1.0;

/// Files on their way from the hand into the drawer.
#[derive(Clone, Debug, PartialEq)]
pub struct Flying {
    pub from: Spot,
    /// What the kind of the first file is called, such as «PDF», and how many there are.
    pub kind: String,
    pub count: usize,
    since: Time,
}

/// A page is open on the iPhone, and the person has something to do there.
#[derive(Debug)]
struct Page {
    /// What the drawer says until then.
    says: String,
    since: Time,
    /// They choose files for this PC. Otherwise they save some that come from here.
    receives: bool,
}

#[derive(Debug)]
struct Job {
    errand: Errand,
    /// What the drawer says meanwhile.
    says: String,
    /// The clipboard of this PC that goes over with it, by its number.
    clipboard: Option<u32>,
}

impl Job {
    /// Ctrl+V, and nothing that was dropped or fetched.
    fn pastes(&self) -> bool {
        self.clipboard.is_some()
    }
}

/// What comes next, in the order in which the person wanted it.
#[derive(Debug)]
enum Waits {
    Job(Job),
    /// Keys that were pressed after a Ctrl+V.
    Keys(Command),
}

fn lets_go(keys: &Command) -> bool {
    matches!(keys, Command::Keys { mods: 0, down } if down.is_empty())
}

pub(super) struct Exchange {
    /// How much of the blue edge is there.
    over: Fade,
    running: Option<(u64, Job)>,
    /// Since when.
    began: Time,
    /// Keys were forgotten, and the person has not heard of it yet.
    left_out: bool,
    /// The service has said already that this one is over there.
    over_there: bool,
    page: Option<Page>,
    waiting: VecDeque<Waits>,
    said: Option<(Notice, Time)>,
    flying: Option<Flying>,
    /// The clipboard that both have, by its number on this PC. Then Ctrl+V needs nothing more than the keys.
    shared: Option<u32>,
    /// When to fetch what is being copied on the iPhone.
    fetch_at: Option<Time>,
    /// The name of what the iPhone is sending.
    comes: Option<String>,
    /// How much of what is on its way has arrived, if the service has said so.
    part: Option<Fade>,
}

impl Default for Exchange {
    fn default() -> Exchange {
        Exchange {
            over: Fade::at(0.0),
            running: None,
            began: 0.0,
            left_out: false,
            over_there: false,
            page: None,
            waiting: VecDeque::new(),
            said: None,
            flying: None,
            shared: None,
            fetch_at: None,
            comes: None,
            part: None,
        }
    }
}

impl App {
    /// Whether the phone takes files at this moment.
    pub fn takes_files(&self) -> bool {
        self.cut_off.is_none() && self.is_live() && !self.hidden && self.header.status == Status::Running
    }

    /// Files are held over the window at this place, or no longer.
    pub fn held_over(&mut self, at: Option<Point>, now: Time) {
        let wanted = at.is_some_and(|p| self.scene(now).phone.contains(p));
        let seconds = self.seconds(if wanted { motion::HELD_IN } else { motion::HELD_OUT });
        self.exchange.over.aim(if wanted { 1.0 } else { 0.0 }, now, seconds);
    }

    /// Something was let go over the phone.
    pub fn dropped(&mut self, content: Content, at: Point, now: Time) {
        let spot = self.phone_now(now).nearest(at);
        let high = self.shape.1 as f32 / self.shape.0.max(1) as f32;
        match content {
            Content::Files(files) => {
                let kind = files.first().and_then(|f| f.extension()).map(|e| e.to_string_lossy().to_uppercase()).unwrap_or_default();
                if self.env.motion {
                    self.exchange.flying = Some(Flying { from: spot, kind, count: files.len(), since: now });
                }
                let at = (!self.film_runs()).then_some(((spot.x * 500.0).round() as u32, (spot.y * 500.0 * high).round() as u32));
                let says = self.sends(&files);
                self.queue(Job { errand: Errand::Share { files, at }, says, clipboard: None }, now);
            }
            Content::Text(text) => self.sends_text(text, None, now),
            Content::Nothing => self.tells(Notice::Missing(self.words().unreadable.into()), WRONG_FOR, now),
        }
    }

    /// «Sending report.docx», or how many there are.
    fn sends(&self, files: &[PathBuf]) -> String {
        let words = self.words();
        let what = match files {
            [one] => one.file_name().unwrap_or_default().to_string_lossy().into_owned(),
            more => words.files.replace("{}", &more.len().to_string()),
        };
        words.sends.replace("{}", &what)
    }

    fn sends_text(&mut self, text: String, clipboard: Option<u32>, now: Time) {
        let says = self.words().pastes.to_owned();
        self.queue(Job { errand: Errand::TextToPhone(text), says, clipboard }, now);
    }

    fn queue(&mut self, job: Job, now: Time) {
        self.exchange.waiting.push_back(Waits::Job(job));
        self.next_job(now);
    }

    fn next_job(&mut self, now: Time) {
        // A second page would open on top of the first one, and nobody would find that one again.
        while self.exchange.running.is_none() && self.exchange.page.is_none() && self.exchange.comes.is_none() {
            match self.exchange.waiting.pop_front() {
                Some(Waits::Job(job)) => {
                    (self.exchange.said, self.exchange.over_there) = (None, false);
                    self.exchange.began = now;
                    self.exchange.left_out &= job.pastes(); // nobody goes on with the same word after something else
                    self.exchange.running = Some((self.ask(job.errand.clone()), job));
                }
                Some(Waits::Keys(keys)) if lets_go(&keys) || self.operable(now) => self.send(keys),
                Some(Waits::Keys(_)) => {}
                None => return,
            }
        }
    }

    /// Keys go to the iPhone. The service keeps them behind the paste that runs, but it does not know of the next one yet.
    /// So they wait here for that one: an Enter in between would send half a message. If the one that runs takes too long,
    /// a key ends it, as in the service, and with it all that waits.
    pub(super) fn types(&mut self, keys: Command, now: Time) {
        let pastes = self.exchange.running.as_ref().is_some_and(|(_, job)| job.pastes()) && now - self.exchange.began < KEEPS;
        // Files that were dropped afterwards may take minutes.
        let place = self.exchange.waiting.iter().take_while(|w| !matches!(w, Waits::Job(job) if !job.pastes())).count();
        let waits = pastes && place > 0;
        // The beginning of what is being typed is gone already, so the rest must not arrive without it.
        let left_out = pastes && self.exchange.left_out;
        // Letting go counts at once as well. Otherwise a Cmd that is down would turn what is typed into shortcuts.
        if !waits && !left_out || lets_go(&keys) {
            self.send(keys.clone());
        }
        if waits && !left_out {
            self.exchange.waiting.insert(place, Waits::Keys(keys));
        }
    }

    /// Something was not pasted, or so late that the service has forgotten its keys. Then those that wait here go too, all of
    /// them: the rest of a word, or an Enter alone, would be worse than nothing.
    fn forget_keys(&mut self) -> bool {
        let before = self.exchange.waiting.len();
        self.exchange.waiting.retain(|w| matches!(w, Waits::Job(_)));
        self.exchange.waiting.len() < before
    }

    /// Ctrl+V. `number` changes with every change of the clipboard; `content` reads it, which may take a moment.
    pub fn paste(&mut self, number: u32, content: impl FnOnce() -> Content, now: Time) {
        if !self.operable(now) {
            return;
        }
        let content = if self.exchange.shared == Some(number) { Content::Nothing } else { content() };
        match content {
            Content::Files(files) => {
                let says = self.sends(&files);
                self.queue(Job { errand: Errand::FilesToPhone(files), says, clipboard: Some(number) }, now);
            }
            Content::Text(text) => self.sends_text(text, Some(number), now),
            // The iPhone pastes what it has itself.
            Content::Nothing => {
                self.types(Command::Keys { mods: LEFT_CMD, down: vec![PASTE] }, now);
                self.types(Command::Keys { mods: 0, down: Vec::new() }, now);
            }
        }
    }

    /// Keys go to the iPhone. If they copy something there, this PC can have it too. It does not come by itself, because
    /// the iPhone shows for some seconds how it is fetched.
    pub(super) fn copies(&mut self, mods: u8, down: &[u8], now: Time) {
        let only_cmd = mods & CMD != 0 && mods & !CMD == 0;
        if only_cmd && down.last().is_some_and(|key| COPY.contains(key)) {
            self.tells(Notice::Offers, OFFERS_FOR, now);
        }
    }

    /// Ctrl+Shift+C: both at once.
    pub(super) fn copy_and_fetch(&mut self, now: Time) {
        if self.operable(now) {
            self.send(Command::Keys { mods: LEFT_CMD, down: vec![COPY[0]] });
            self.send(Command::Keys { mods: 0, down: Vec::new() });
            self.exchange.fetch_at = Some(now + COPIES_FOR);
        }
    }

    /// What was copied on the iPhone last.
    pub(super) fn fetch(&mut self, now: Time) {
        self.queue(Job { errand: Errand::FromPhone, says: self.words().fetches.into(), clipboard: None }, now);
    }

    /// Lets the person choose files on the iPhone.
    pub(super) fn receive(&mut self, now: Time) {
        if self.operable(now) {
            self.queue(Job { errand: Errand::Receive, says: self.words().opens_page.into(), clipboard: None }, now);
        }
    }

    /// The service has gone, and with it whatever was on its way.
    pub(super) fn nobody_waits(&mut self) {
        (self.exchange.page, self.exchange.comes, self.exchange.part) = (None, None, None);
    }

    pub(super) fn cancel_exchange(&mut self, now: Time) {
        if self.exchange.page.take().is_some() {
            return self.next_job(now); // the page stays there, but the person has read enough about it
        }
        self.exchange.waiting.clear();
        self.exchange.left_out = false;
        if let Some((ticket, _)) = self.exchange.running.take() {
            self.out.push(Effect::Cancel(ticket));
            self.tells(Notice::Missing(self.words().stopped.into()), GOOD_FOR, now);
        }
    }

    /// An answer from the service. False if it is none of these matters. `number`: of the clipboard of this PC now.
    pub(super) fn exchanged(&mut self, ticket: u64, errand: &Errand, answer: &Answer, number: u32, now: Time) -> bool {
        match errand {
            Errand::FromPhone | Errand::Receive | Errand::Share { .. } | Errand::FilesToPhone(_) | Errand::TextToPhone(_) => {
                // Otherwise it was cancelled a moment ago.
                if let Some((_, job)) = self.exchange.running.take_if(|(mine, _)| *mine == ticket) {
                    self.finish(&job, answer, number, now);
                    self.next_job(now);
                }
            }
            _ => return false,
        }
        true
    }

    fn finish(&mut self, job: &Job, answer: &Answer, number: u32, now: Time) {
        let words = self.words();
        let answer = match answer {
            Ok(answer) => answer,
            Err(refusal) => {
                self.exchange.waiting.clear();
                self.exchange.left_out = false;
                return self.tells(Notice::Missing(self.why_not(refusal)), WRONG_FOR, now);
            }
        };
        if job.errand == Errand::FromPhone {
            let came = answer["text"].as_str().is_some_and(|t| !t.is_empty()) || answer["files"].as_array().is_some_and(|f| !f.is_empty());
            let notice = if came { Notice::Done(words.copied_here.into()) } else { Notice::Missing(words.nothing_copied.into()) };
            self.exchange.shared = if came { Some(number) } else { self.exchange.shared };
            return self.tells(notice, GOOD_FOR, now);
        }
        // What was typed or saved is not in the clipboard there. Only after the other two both have the same.
        let how = answer["how"].as_str().unwrap_or_default();
        self.exchange.shared = job.clipboard.filter(|_| ["pasted", "copied"].contains(&how));
        let (there, late) = (THERE.contains(&how), now - self.exchange.began >= KEEPS);
        if job.pastes() && (!there || late) && self.forget_keys() {
            self.exchange.left_out = true;
        }
        // The next paste would cover what is said now.
        if self.exchange.waiting.is_empty() && std::mem::take(&mut self.exchange.left_out) && there {
            return self.tells(Notice::Missing(words.typed_too_early.into()), WRONG_FOR, now);
        }
        let text = answer["text"].as_str().filter(|t| !t.is_empty());
        match how {
            "copied" => self.tells(Notice::Done(words.paste_there.into()), TELLS_FOR, now),
            "saved" => self.tells(Notice::Done(words.saved_there.into()), GOOD_FOR, now),
            // The person has something to do there first. The service says when it is done.
            "page" => self.exchange.page = Some(Page { says: words.save_there.into(), since: now, receives: false }),
            _ if text.is_some() && !self.exchange.over_there => {
                let says = text.unwrap_or_default().into();
                self.exchange.page = Some(Page { says, since: now, receives: job.errand == Errand::Receive });
            }
            // What was pasted stands there already, for everybody to see.
            _ if matches!(job.errand, Errand::Share { .. }) => self.tells(Notice::Done(text.unwrap_or(words.sent).into()), GOOD_FOR, now),
            _ => {}
        }
    }

    /// The service says that something has arrived there, or never will.
    fn landed(&mut self, well: bool, now: Time) {
        let Some(page) = self.exchange.page.take_if(|p| !p.receives) else {
            self.exchange.over_there = true;
            return;
        };
        let words = self.words();
        let notice = match well {
            true if now - page.since < AT_ONCE => Notice::Done(page.says),
            true => Notice::Done(words.saved_there.into()),
            false => Notice::Missing(words.failed.into()),
        };
        self.tells(notice, GOOD_FOR, now);
        self.next_job(now);
    }

    /// The event `share`: how far something is, in one direction or the other.
    pub(super) fn on_the_way(&mut self, news: &Value, now: Time) {
        let runs = news["state"] == "running";
        match (news["way"] == "from_phone", runs) {
            (true, true) => self.exchange.comes = news["name"].as_str().map(str::to_owned),
            (true, false) => {
                self.exchange.page.take_if(|p| p.receives);
                // If nothing had come, the person has closed the page without choosing anything, and knows that.
                if self.exchange.comes.take().is_some() && news["state"] == "failed" {
                    self.tells(Notice::Missing(self.words().failed.into()), WRONG_FOR, now);
                }
                self.next_job(now);
            }
            (false, true) => {}
            (false, false) => self.landed(news["state"] == "done", now),
        }
        let part = news["done"].as_f64().unwrap_or_default().clamp(0.0, 1.0) as f32;
        let seconds = self.seconds(motion::PART);
        let known = self.exchange.part.take().filter(|_| runs);
        self.exchange.part = runs.then(|| {
            let mut fade = known.unwrap_or(Fade::at(part));
            fade.aim(part, now, seconds);
            fade
        });
    }

    /// The event `received`: files that the iPhone has sent lie here now, or a text is in the clipboard.
    pub(super) fn received(&mut self, news: &Value, now: Time) {
        let files = news["files"].as_array().into_iter().flatten().filter_map(|f| f["path"].as_str().map(PathBuf::from));
        self.arrived(files.collect(), now);
        if news["text"] == true {
            self.tells(Notice::Done(self.words().copied_here.into()), GOOD_FOR, now);
        }
    }

    pub(super) fn why_not(&self, refusal: &Refusal) -> String {
        let words = self.words();
        let known = match refusal.code.as_str() {
            "NO_NETWORK" | "PAGE_NOT_OPENED" => words.other_network,
            "CLIPBOARD_FAILED" => words.clipboard_failed,
            "FILE_NOT_READABLE" => words.unreadable,
            "TOO_LARGE" => words.too_large,
            "NOT_AVAILABLE" => words.not_yet,
            "NOT_RUNNING" => words.no_control,
            "HUMAN_IN_CONTROL" => words.took_over,
            "NOT_TYPED" => words.no_field,
            "CLIPBOARD_BUSY" => words.clipboard_busy,
            "NO_PICTURE" => words.no_picture,
            "STOPPED" => words.stopped,
            "UNKNOWN_RESULT" => words.unknown,
            "NO_ANSWER" => words.no_answer,
            _ if refusal.detail.is_empty() => words.failed,
            _ => &refusal.detail,
        };
        known.to_owned()
    }

    /// Says something in the drawer for a moment.
    pub(super) fn tells(&mut self, notice: Notice, seconds: f64, now: Time) {
        self.exchange.said = Some((notice, now + seconds));
    }

    pub(super) fn exchange_notice(&self, now: Time) -> Option<Notice> {
        let running = self.exchange.running.as_ref().map(|(_, job)| Notice::Sends(job.says.clone()));
        let comes = self.exchange.comes.as_ref().map(|name| Notice::Comes(self.words().receives.replace("{}", name)));
        let page = self.exchange.page.as_ref().map(|p| Notice::Sends(p.says.clone()));
        running.or(comes).or(page).or_else(|| self.just_said(now))
    }

    pub(super) fn just_said(&self, now: Time) -> Option<Notice> {
        self.exchange.said.as_ref().filter(|s| now < s.1).map(|s| s.0.clone())
    }

    pub(super) fn tick_exchange(&mut self, now: Time) {
        if self.exchange.fetch_at.take_if(|t| now >= *t).is_some() {
            self.fetch(now);
        }
        if self.exchange.page.take_if(|p| now - p.since >= PAGE_FOR).is_some() {
            self.next_job(now);
        }
        self.drawer.part = self.exchange.part.as_ref().map(|p| p.value(now));
        self.exchange.flying.take_if(|f| now - f.since >= motion::FLIES);
        self.exchange.said.take_if(|s| now >= s.1);
    }

    pub(super) fn exchange_animates(&self, now: Time) -> bool {
        !self.exchange.over.rests(now) || self.exchange.flying.is_some() || self.exchange.part.as_ref().is_some_and(|p| !p.rests(now))
    }

    /// When something is due here.
    pub(super) fn exchange_next(&self) -> impl Iterator<Item = Time> {
        let page = self.exchange.page.as_ref().map(|p| p.since + PAGE_FOR);
        self.exchange.fetch_at.into_iter().chain(self.exchange.said.as_ref().map(|s| s.1)).chain(page)
    }

    /// How much of the blue edge is there, and what is on its way into the drawer, from 0 to 1.
    pub(super) fn exchange_look(&self, now: Time) -> (f32, Option<(Flying, f32)>) {
        let flying = self.exchange.flying.as_ref().map(|f| (f.clone(), ((now - f.since) / motion::FLIES).clamp(0.0, 1.0) as f32));
        (self.exchange.over.value(now), flying)
    }
}
