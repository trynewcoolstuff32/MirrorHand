// SPDX-License-Identifier: FSL-1.1-MIT
//! The page with files: a list for now, that nothing leaves by itself. Only two buttons send something, and Windows
//! asks once more behind one of them.

use std::path::{Path, PathBuf};

use serde_json::Value;

use super::art::Paper;
use super::data;
use super::item::{Form, Item, Sheet, Side, Tone};
use super::sign::Sign;
use super::{Asked, Does, Effect, Held, Home};
use crate::anim::Time;
use crate::api::Errand;
use crate::arrival::Image;
use crate::control::Answer;
use crate::geometry::{Rect, point, rect};
use crate::theme::home as t;

/// One file of the list.
#[derive(Clone, Debug, PartialEq)]
pub struct File {
    pub path: PathBuf,
    pub name: String,
    pub size: u64,
    pub folder: bool,
    pub paper: Paper,
    pub image: Option<Image>,
    asked: bool,
}

impl File {
    /// None if there is no such file.
    fn at(path: PathBuf) -> Option<File> {
        let about = std::fs::metadata(&path).ok()?;
        let name = path.file_name().map_or_else(|| path.to_string_lossy().into_owned(), |n| n.to_string_lossy().into_owned());
        let extension = path.extension().map(|e| e.to_string_lossy().into_owned()).unwrap_or_default();
        Some(File { name, size: about.len(), folder: about.is_dir(), paper: Paper::of(&extension, about.is_dir()), path, image: None, asked: false })
    }
}

impl File {
    /// A file that is on no disk, for pictures of the window.
    pub(super) fn made_up(name: &str, size: u64, image: Option<Image>) -> File {
        let extension = name.rsplit('.').next().unwrap_or_default();
        File { path: name.into(), name: name.into(), size, folder: false, paper: Paper::of(extension, false), image, asked: true }
    }
}

/// What became of the share choice of Windows. It never tells whether a file has arrived, so the window does not either.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Shared {
    /// The choice is open.
    Open,
    /// The person has chosen an app. That is all it says.
    Chosen,
    /// The app has taken the files.
    Done,
    Cancelled,
    /// It is gone without a word.
    Unclear,
    /// Windows did not open it.
    Failed,
}

#[derive(Default)]
pub struct Files {
    list: Vec<File>,
    chosen: Vec<bool>,
    /// The one that was pressed last. Shift goes from here.
    anchor: Option<usize>,
    from: usize,
    /// Files hang over the window just now.
    pub held: bool,
    /// Files go to the iPhone, and how far that is.
    going: Option<f32>,
}

impl Files {
    pub fn is_empty(&self) -> bool {
        self.list.is_empty()
    }

    pub fn len(&self) -> usize {
        self.list.len()
    }

    pub fn at(&self, index: usize) -> Option<&File> {
        self.list.get(index)
    }

    pub fn anchor(&self) -> Option<usize> {
        self.anchor.filter(|a| *a < self.list.len())
    }

    /// As in Explorer: one alone, one more with Ctrl, all up to it with Shift.
    pub fn pick(&mut self, index: usize, held: Held) {
        if index >= self.list.len() {
            return;
        }
        self.anchor = Some(index);
        if held.shift {
            let (a, b) = (self.from.min(index), self.from.max(index));
            self.chosen.iter_mut().enumerate().for_each(|(i, c)| *c = (a..=b).contains(&i) || held.ctrl && *c);
            return;
        }
        self.from = index;
        if held.ctrl {
            self.chosen[index] ^= true;
        } else {
            self.chosen.iter_mut().enumerate().for_each(|(i, c)| *c = i == index);
        }
    }

    pub fn pick_all(&mut self) {
        self.chosen.fill(true);
    }

    fn picked(&self) -> impl Iterator<Item = &File> {
        self.list.iter().zip(&self.chosen).filter(|(_, c)| **c).map(|(f, _)| f)
    }

    /// The files that are chosen, as paths. None if there are none.
    pub fn folder(&self) -> Option<Vec<PathBuf>> {
        let paths: Vec<PathBuf> = self.picked().map(|f| f.path.clone()).collect();
        (!paths.is_empty()).then_some(paths)
    }

    /// Out of the list. The files stay where they are.
    pub fn remove(&mut self) {
        let mut keep = self.chosen.iter().map(|c| !c);
        self.list.retain(|_| keep.next().unwrap_or(true));
        self.chosen = vec![false; self.list.len()];
        let next = self.anchor.map(|a| a.min(self.list.len().saturating_sub(1))).filter(|_| !self.list.is_empty());
        self.anchor = next;
        if let Some(next) = next {
            self.pick(next, Held::default());
        }
    }

    /// New ones come to the top and are chosen. One that is there already moves up.
    fn add(&mut self, paths: Vec<PathBuf>) -> usize {
        let new: Vec<File> = paths.into_iter().filter_map(File::at).collect();
        if new.is_empty() {
            return 0;
        }
        let count = new.len();
        self.list.retain(|f| !new.iter().any(|n| n.path == f.path));
        self.list.splice(0..0, new);
        self.chosen = (0..self.list.len()).map(|i| i < count).collect();
        (self.anchor, self.from) = (Some(0), 0);
        count
    }

    /// Exactly these, the first one chosen.
    pub(super) fn show(&mut self, list: Vec<File>) {
        self.chosen = (0..list.len()).map(|i| i == 0).collect();
        self.list = list;
        (self.anchor, self.from) = (Some(0), 0);
    }

    pub fn pictured(&mut self, file: &Path, image: Image) {
        if let Some(file) = self.list.iter_mut().find(|f| f.path == file) {
            file.image = Some(image);
        }
    }

    /// The event `share` about files that are on their way.
    pub fn moves(&mut self, event: &Value) {
        if self.going.is_some() && event["state"] == "running" {
            self.going = Some(event["done"].as_f64().unwrap_or(0.0) as f32);
        }
    }

    pub fn goes(&self) -> bool {
        self.going.is_some()
    }
}

impl Home {
    /// Files for the list, from the dialog, dropped, or from the iPhone. Nothing is sent by this.
    pub fn add(&mut self, paths: Vec<PathBuf>, now: Time) {
        let gone = paths.iter().find(|p| !p.exists()).and_then(|p| p.file_name()).map(|n| n.to_string_lossy().into_owned());
        if self.files.add(paths) > 0 {
            self.rolls.remove(&super::Page::Files);
        }
        if let Some(name) = gone {
            self.say(self.words().is_gone.replace("{}", &name), now);
        }
    }

    pub(super) fn files_pictured(&mut self) {
        for file in self.files.list.iter_mut().filter(|f| !f.asked && !f.folder) {
            file.asked = true;
            self.out.push(Effect::Picture(file.path.clone()));
        }
    }

    /// The chosen files, if all of them are still there.
    fn ready(&mut self, now: Time) -> Option<Vec<PathBuf>> {
        let paths = self.files.folder()?;
        if let Some(gone) = paths.iter().find(|p| !p.exists()) {
            let name = gone.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            self.say(self.words().is_gone.replace("{}", &name), now);
            return None;
        }
        Some(paths)
    }

    pub(super) fn share(&mut self, now: Time) {
        if let Some(paths) = self.ready(now) {
            self.out.push(Effect::Share(paths));
        }
    }

    /// What Windows has told about the choice. The selection stays as it is, and nothing is sent once more.
    pub fn shared(&mut self, shared: Shared, now: Time) {
        let words = self.words();
        let text = match shared {
            Shared::Open => words.share_open,
            Shared::Chosen => return,
            Shared::Done => words.share_done,
            Shared::Cancelled => words.share_cancelled,
            Shared::Unclear => words.share_unclear,
            Shared::Failed => words.share_failed,
        };
        self.say(text, now);
    }

    pub(super) fn send_to_phone(&mut self, now: Time) {
        if self.files.goes() {
            return;
        }
        if let Some(files) = self.ready(now) {
            self.files.going = Some(0.0);
            self.tickets += 1;
            self.asked.insert(self.tickets, Asked::ToPhone);
            self.out.push(Effect::Ask(self.tickets, Errand::Share { files, at: None }));
            self.say(self.words().goes_to_phone, now);
        }
    }

    pub(super) fn is_there(&mut self, answer: Answer, now: Time) {
        self.files.going = None;
        match answer {
            Ok(value) => {
                let text = value["text"].as_str().filter(|t| !t.is_empty()).unwrap_or(self.words().finished).to_owned();
                self.say(text, now);
            }
            Err(refusal) => self.refuse(&refusal, now),
        }
    }

    pub(super) fn files_page(&mut self, sheet: &mut Sheet, area: Rect, now: Time) {
        let words = self.words();
        let (right, bottom) = (area.right(), area.bottom());
        let title = sheet.wide(words.files, t::TITLE);
        sheet.words(words.files, t::TITLE, Tone::Ink, rect(area.x, t::TITLE_DOWN - 20.0, title + 4.0, 40.0));
        let add = sheet.pill_wide(words.add, false);
        sheet.pill(Form::Pill(None), words.add, Does::Add, area.x + title + 24.0 + add, t::TITLE_DOWN + 1.8);
        let foot = bottom - t::FILES_FOOT;
        if self.files.is_empty() {
            let middle = area.h * 0.47;
            sheet.sign(Sign::Folder, 46.0, Tone::Soft, point(area.center().x, middle - 56.0));
            sheet.words_at(words.no_files, t::NAME_SMALLER, Tone::Ink, Side::Middle, rect(area.x, middle - 16.0, area.w, 32.0));
            sheet.words_at(words.no_files_does, t::ROW_STATE, Tone::Soft, Side::Middle, rect(area.x, middle + 19.0, area.w, 26.0));
        } else {
            sheet.words(words.name, t::FILES_HEAD, Tone::Soft, rect(area.x + 13.3, t::FILES_TOP - 27.4, 200.0, 24.0));
            sheet.words_at(words.size, t::FILES_HEAD, Tone::Soft, Side::Right, rect(right - 160.0, t::FILES_TOP - 27.4, 142.4, 24.0));
            sheet.line(area.x, right, t::FILES_TOP);
            self.files_list(sheet, area, foot, now);
        }
        sheet.line(area.x, right, foot);
        let middle = foot + 24.4;
        let count = self.files.picked().count();
        let some = count > 0;
        let said = match count {
            0 => words.none_chosen.to_owned(),
            1 => words.one_chosen.to_owned(),
            n => words.some_chosen.replace("{}", &n.to_string()),
        };
        let from = |sheet: &mut Sheet, form: Form, text: &str, does: Does, right: f32, can: bool| {
            let left = sheet.pill(form, text, does, right, middle);
            if let Some(last) = sheet.items.last_mut() {
                last.dead = !can;
            }
            left
        };
        let left = from(sheet, Form::Main(Some(Sign::Share)), words.share, Does::Share, right + 3.0, some);
        let left = from(sheet, Form::Bare(Some(Sign::Folder)), words.open_folder, Does::Folder, left - 6.0, some);
        let goes = self.files.goes();
        let left = from(sheet, Form::Bare(Some(Sign::Phone)), words.to_phone, Does::ToPhone, left - 2.0, some && !goes);
        if goes {
            sheet.put(Item::new(Form::Waits(self.turning(now)), Rect::around(point(left - 10.0, middle), 17.0, 17.0)));
        }
        sheet.words(said, t::ROW_STATE, Tone::Ink, rect(area.x + 0.7, middle - 13.0, left - area.x - 24.0, 26.0));
        if self.files.held {
            sheet.put(Item { mute: true, ..Item::new(Form::Held, rect(area.x - 14.0, t::HEAD + 4.0, area.w + 26.0, foot - t::HEAD - 10.0)) });
        }
    }

    fn files_list(&mut self, sheet: &mut Sheet, area: Rect, foot: f32, now: Time) {
        let comma = if self.env.language == crate::words::Language::German { ',' } else { '.' };
        let folder = self.words().folder;
        let shown = self.files.picked().next().cloned();
        let (count, top) = (self.files.len(), t::FILES_TOP + 1.0);
        // The list takes what it needs, but always leaves some room for the preview of what is chosen.
        let room = foot - top - if shown.is_some() { t::PREVIEW_LEAST + 64.0 } else { 6.0 };
        let whole = 8.7 + t::FILE_HIGH * count as f32;
        let high = whole.min(room.max(t::FILE_HIGH * 2.5));
        let within = rect(area.x - 9.0, top, area.w + 16.0, high + 1.0);
        let rolled = self.rolls(within, whole, now);
        sheet.within = Some(within);
        for (i, file) in self.files.list.iter().enumerate() {
            let y = top + 8.7 + t::FILE_HIGH * i as f32 - rolled;
            if y > within.bottom() || y + t::FILE_HIGH < within.y {
                // Far away. It is only needed to be found by the keyboard.
                let place = rect(area.x - 7.7, y, area.w + 11.9, t::FILE_LIT);
                sheet.put(Item::new(Form::Row, place).named(file.name.clone()).does(Does::Pick(i)).is(self.files.chosen[i]));
                continue;
            }
            let chosen = self.files.chosen[i];
            let tone = if chosen { Tone::OnMain } else { Tone::Ink };
            let place = rect(area.x - 7.7, y, area.w + 11.9, t::FILE_LIT);
            let said = if file.folder { folder.to_owned() } else { data::size(file.size, comma) };
            let form = Form::File { paper: file.paper, image: file.image.clone(), chosen };
            sheet.put(Item::new(form, place).named(format!("{}, {said}", file.name)).does(Does::Pick(i)).is(chosen));
            sheet.mute = true;
            let wide = sheet.wide(&said, t::ROW_STATE);
            let end = area.right() - 17.6;
            sheet.words(file.name.clone(), t::FILE, tone, rect(area.x + 67.0, y, end - wide - 24.0 - area.x - 67.0, t::FILE_LIT));
            sheet.words_at(said, t::ROW_STATE, tone, Side::Right, rect(end - wide - 2.0, y, wide + 2.0, t::FILE_LIT));
            let below = self.files.chosen.get(i + 1).copied();
            if !chosen && below != Some(true) {
                sheet.line(area.x, area.right(), y + t::FILE_HIGH - 1.0);
            } else if below == Some(false) && !chosen || chosen && below.is_none() && count > 1 {
                sheet.line(area.x, area.right(), y + t::FILE_HIGH);
            }
            sheet.mute = false;
        }
        sheet.within = None;
        if let Some(file) = shown {
            let top = within.bottom() + 19.0;
            let place = rect(area.x + 24.0, top, area.w - 48.0, foot - 36.0 - top);
            let name = file.name.clone();
            sheet.put(Item::new(Form::Preview { paper: file.paper, image: file.image }, place).named(name.clone()));
            sheet.words_at(name, t::SMALL_TEXT, Tone::Soft, Side::Middle, rect(area.x, foot - 31.0, area.w, 24.0));
        }
    }
}
