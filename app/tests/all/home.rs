// SPDX-License-Identifier: FSL-1.1-MIT
//! The main window without a window: what a press does, what it asks the service, and what it makes of the answers.

use std::path::PathBuf;

use mirrorhand::api::{Errand, Word};
use mirrorhand::app::Env;
use mirrorhand::control::{Answer, Refusal};
use mirrorhand::frames::{Header, Status};
use mirrorhand::geometry::{Point, Rect, point};
use mirrorhand::home::item::Item;
use mirrorhand::home::{Does, Effect, Held, Home, Key, Page, Setting, Shared};
use mirrorhand::text::Lettering;
use mirrorhand::theme::DARK;
use mirrorhand::words::Language;
use serde_json::{Value, json};

const SKILL: &str = "---\nname: write\n---\n\n## Inputs\n\n- `{who}`: Name\n- `{text}`: Text\n\n```act\nopen Messages\ntype \"{text}\"\n```\n";

/// The window with a person in front of it and a service behind it.
struct Desk {
    home: Home,
    now: f64,
    /// Questions without an answer.
    open: Vec<(u64, Errand)>,
    done: Vec<Effect>,
}

impl Desk {
    fn new() -> Desk {
        let env = Env { surface: DARK, dark: true, motion: true, calm: false, glass: true, language: Language::English };
        let mut home = Home::new(env, Lettering::new().unwrap(), "PC".into());
        home.resized((960, 600), 1.0, false);
        let mut desk = Desk { home, now: 10.0, open: Vec::new(), done: Vec::new() };
        desk.state(json!({"bluetooth": true, "touch": true, "phone": {"picture": true}}));
        desk.done.clear();
        desk.open.clear();
        desk
    }

    fn see(&mut self) {
        for effect in self.home.take() {
            match effect {
                Effect::Ask(ticket, errand) => self.open.push((ticket, errand)),
                other => self.done.push(other),
            }
        }
        self.home.look(self.now);
    }

    fn wait(&mut self, seconds: f64) {
        let end = self.now + seconds;
        while self.now < end {
            self.now += 0.05;
            self.home.tick(self.now);
            self.see();
        }
    }

    fn state(&mut self, value: Value) {
        self.home.word(Word::Event("state".into(), value), self.now);
        self.see();
    }

    fn item(&self, does: Does) -> Item {
        self.home.items().iter().find(|i| i.does == Some(does)).unwrap_or_else(|| panic!("{does:?} is not there")).clone()
    }

    fn press(&mut self, does: Does) {
        self.press_with(does, Held::default());
    }

    fn press_with(&mut self, does: Does, held: Held) {
        let at = self.item(does).place.center();
        self.home.hover(Some(at), self.now);
        self.home.press(at, held, self.now);
        self.home.release(at, self.now);
        self.see();
    }

    fn key(&mut self, key: Key) -> bool {
        let meant = self.home.key(key, Held::default(), self.now);
        self.see();
        meant
    }

    /// Method and path of what was asked last.
    fn asked(&self) -> String {
        match self.open.last() {
            Some((_, errand @ Errand::Call { method, .. })) => format!("{method} {}", errand.path()),
            other => format!("{other:?}"),
        }
    }

    fn body(&self) -> Value {
        let Some((_, Errand::Call { body, .. })) = self.open.last() else { panic!("nothing was asked") };
        body.clone()
    }

    #[track_caller]
    fn answer(&mut self, path: &str, answer: Answer) {
        let at = self.open.iter().rposition(|(_, e)| e.path() == path).unwrap_or_else(|| panic!("nobody has asked for {path}"));
        let (ticket, errand) = self.open.remove(at);
        self.home.word(Word::Done(ticket, errand, answer), self.now);
        self.see();
    }

    fn said(&mut self) -> Option<String> {
        self.done.iter().rev().find_map(|e| if let Effect::Say(text) = e { Some(text.clone()) } else { None })
    }

    fn texts(&self) -> Vec<String> {
        self.home.items().iter().map(|i| i.text.clone()).filter(|t| !t.is_empty()).collect()
    }

    fn shows(&self, text: &str) -> bool {
        self.texts().iter().any(|t| t.contains(text))
    }

    fn skill(&mut self) {
        self.press(Does::Go(Page::Skills));
        let one = json!({"name": "write", "title": "Write", "description": "Writes", "inputs": {"text": "Text", "who": "Name"}});
        self.answer("/v1/skills", Ok(json!({"skills": [one, {"name": "", "title": "nothing"}]})));
        self.wait(0.5);
        self.press(Does::Skill(0));
        let one = json!({"name": "write", "title": "Write", "inputs": {"text": "Text", "who": "Name"}, "text": SKILL});
        self.answer("/v1/skills/write", Ok(one));
        self.wait(0.5);
    }
}

fn refusal(code: &str, detail: &str) -> Answer {
    Err(Refusal::new(code, detail))
}

/// Real files in a folder of their own.
struct Folder(PathBuf);

impl Folder {
    fn new(name: &str) -> Folder {
        let folder = std::env::temp_dir().join(format!("mirrorhand-home-{name}-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        Folder(folder)
    }

    fn file(&self, name: &str) -> PathBuf {
        let path = self.0.join(name);
        std::fs::write(&path, name).unwrap();
        path
    }
}

impl Drop for Folder {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn every_page_has_a_name_and_opens_with_one_press() {
    for (name, page) in ["phone", "input", "files", "skills", "access", "history", "settings"].into_iter().zip(Page::ALL) {
        assert_eq!(Page::named(name), Some(page));
    }
    assert_eq!(Page::named("doctor"), None);
    let mut desk = Desk::new();
    let pages = [
        (Page::Files, None),
        (Page::Skills, Some("GET /v1/skills")),
        (Page::Access, Some("GET /v1/settings")),
        (Page::History, Some("GET /v1/connections")),
        (Page::Settings, Some("GET /v1/settings")),
        (Page::Phone, Some("GET /v1/clients")),
    ];
    for (page, asks) in pages {
        desk.open.clear();
        desk.press(Does::Go(page));
        assert_eq!(desk.home.page(), page);
        assert_eq!(asks.unwrap_or("None"), desk.asked(), "{page:?}");
        assert_eq!(desk.item(Does::Go(page)).on, Some(true), "{page:?} is marked in the list");
        assert_eq!(desk.home.wants_picture(), page == Page::Phone);
    }
}

#[test]
fn what_the_mouse_has_left_does_not_stay_lit() {
    let mut desk = Desk::new();
    for page in [Page::Files, Page::Skills, Page::Files] {
        desk.press(Does::Go(page));
    }
    desk.home.hover(None, desk.now);
    desk.wait(1.0);
    assert!(desk.home.items().iter().all(|i| i.light == 0.0), "{:?}", desk.home.items().iter().find(|i| i.light > 0.0));
    assert!(!desk.home.animates(desk.now));
}

#[test]
fn a_press_counts_only_where_it_began() {
    let mut desk = Desk::new();
    let (files, skills) = (desk.item(Does::Go(Page::Files)).place.center(), desk.item(Does::Go(Page::Skills)).place.center());
    desk.home.press(files, Held::default(), desk.now);
    desk.home.release(skills, desk.now);
    assert_eq!(desk.home.page(), Page::Phone);
    desk.home.press(files, Held::default(), desk.now);
    desk.home.cancel();
    desk.home.release(files, desk.now);
    assert_eq!(desk.home.page(), Page::Phone, "the finger has rolled");
}

#[test]
fn the_frame_moves_the_window_and_has_the_three_buttons() {
    for scale in [1.0, 1.5] {
        let mut desk = Desk::new();
        desk.home.resized(((960.0 * scale) as u32, (600.0 * scale) as u32), scale, false);
        desk.see();
        for (does, effect) in [(Does::Minimize, Effect::Minimize), (Does::Maximize, Effect::Maximize), (Does::Close, Effect::Close)] {
            let at = desk.home.place_of(does).unwrap().center();
            assert_eq!(desk.home.button(at), Some(does));
            assert!(!desk.home.moves_by(at));
            desk.home.press(at, Held::default(), desk.now);
            desk.home.release(at, desk.now);
            desk.see();
            assert_eq!(desk.done.pop(), Some(effect));
        }
        assert!(desk.home.moves_by(point(500.0, 8.0) * scale), "beside the title");
        assert!(!desk.home.moves_by(point(500.0, 300.0) * scale));
        assert_eq!(desk.home.button(point(500.0, 8.0) * scale), None);
    }
}

#[test]
fn on_a_large_monitor_the_content_keeps_to_the_middle() {
    let mut desk = Desk::new();
    desk.home.resized((2750, 1100), 1.0, true);
    desk.see();
    let inside: Vec<Rect> = desk.home.items().iter().filter(|i| i.does == Some(Does::PhoneLink) || i.does == Some(Does::Mirror)).map(|i| i.place).collect();
    assert!(inside.len() >= 2);
    assert!(inside.iter().all(|r| r.x > 500.0 && r.right() < 2250.0), "{inside:?}");
}

#[test]
fn everything_can_be_reached_with_the_keyboard() {
    let mut desk = Desk::new();
    desk.home.header(&Header { status: Status::Running, ..Default::default() });
    desk.see();
    let mut seen = Vec::new();
    for _ in 0..20 {
        assert!(desk.key(Key::Tab));
        seen.push(desk.home.focus().unwrap());
    }
    for does in [Does::Go(Page::Phone), Does::Mirror, Does::More, Does::PhoneLink] {
        assert!(seen.contains(&does), "{does:?} in {seen:?}");
    }
    assert!(!seen.contains(&Does::Close), "Windows has keys for that");
    let first = seen[0];
    desk.home.does(Does::Go(Page::Phone), desk.now);
    desk.see();
    desk.key(Key::Tab);
    assert_eq!(desk.home.focus(), Some(first));
    desk.key(Key::BackTab);
    assert_ne!(desk.home.focus(), Some(first), "and around the other way");
    desk.home.reach(Does::Go(Page::Phone), desk.now);
    desk.key(Key::Down);
    assert_eq!(desk.home.page(), Page::Files);
    desk.key(Key::End);
    assert_eq!(desk.home.page(), Page::Settings);
    desk.key(Key::Up);
    assert_eq!(desk.home.page(), Page::History);
    desk.key(Key::Home);
    assert_eq!(desk.home.page(), Page::Phone);
    assert!(desk.home.look(desk.now).focus.is_some(), "one sees where the keyboard is");
    desk.press(Does::Go(Page::Files));
    assert!(desk.home.look(desk.now).focus.is_none(), "but not after a click");
    assert!(!desk.key(Key::Enter) || desk.home.page() == Page::Files);
}

#[test]
fn the_menu_opens_under_the_dots_and_closes_again() {
    let mut desk = Desk::new();
    desk.home.header(&Header { status: Status::Running, ..Default::default() });
    desk.see();
    desk.press(Does::More);
    assert!(desk.home.look(desk.now).menu.is_some());
    desk.key(Key::Escape);
    assert!(desk.home.look(desk.now).menu.is_none());
    // With the keyboard to its last entry.
    desk.press(Does::More);
    desk.key(Key::Up);
    desk.key(Key::Enter);
    assert_eq!(desk.done.pop(), Some(Effect::Disconnect));
    // With the mouse to its first one.
    desk.press(Does::More);
    let menu = desk.home.look(desk.now).menu.unwrap();
    let under = desk.item(Does::More).place;
    let inside = (0..400).map(|i| under.center() + point(0.0, i as f32)).find(|p| menu.find(*p).is_some()).expect("it lies under the dots");
    desk.home.hover(Some(inside), desk.now);
    desk.home.press(inside, Held::default(), desk.now);
    desk.home.release(inside, desk.now);
    desk.see();
    assert_eq!(desk.home.page(), Page::Input);
    // Whoever goes to another program finds no open menu when coming back.
    desk.press(Does::Go(Page::Phone));
    desk.press(Does::More);
    desk.home.focused(false);
    assert!(desk.home.look(desk.now).menu.is_none());
}

#[test]
fn the_first_page_says_what_is_there() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Phone));
    let client = |connected: bool| Ok(json!({"clients": [{"id": "a", "name": "Claude Code", "installed": true, "connected": connected}]}));
    desk.answer("/v1/clients", client(false));
    assert!(!desk.shows("On") || desk.shows("Not connected"), "{:?}", desk.texts());
    desk.press(Does::Go(Page::Phone));
    desk.answer("/v1/clients", client(true));
    assert!(desk.texts().contains(&"On".to_owned()), "{:?}", desk.texts());
    desk.state(json!({"bluetooth": true, "paused": true, "phone": {"picture": true}}));
    assert!(desk.texts().contains(&"Off".to_owned()), "{:?}", desk.texts());
    desk.press(Does::Mirror);
    desk.press(Does::PhoneLink);
    let link = desk.done.pop();
    assert!(matches!(link, Some(Effect::Open(p)) if p.to_string_lossy().starts_with("ms-settings:")));
    assert_eq!(desk.done.pop(), Some(Effect::Mirror));
}

#[test]
fn files_are_chosen_as_in_explorer() {
    let folder = Folder::new("choose");
    let files = ["a.txt", "b.txt", "c.txt", "d.txt"].map(|n| folder.file(n));
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Files));
    desk.press(Does::Add);
    assert_eq!(desk.done.pop(), Some(Effect::Choose));
    desk.home.add(files.to_vec(), desk.now);
    desk.wait(0.3);
    let pictures = desk.done.iter().filter(|e| matches!(e, Effect::Picture(_))).count();
    assert_eq!(pictures, 4, "each one is asked for once");
    let chosen = |desk: &mut Desk| {
        desk.press(Does::Folder);
        let Some(Effect::Reveal(files)) = desk.done.pop() else { return String::new() };
        files.iter().map(|f| f.file_stem().unwrap().to_string_lossy().into_owned()).collect()
    };
    assert_eq!(chosen(&mut desk), "abcd", "new ones are chosen");
    desk.press(Does::Pick(1));
    assert_eq!(chosen(&mut desk), "b");
    desk.press_with(Does::Pick(3), Held { shift: true, ctrl: false });
    assert_eq!(chosen(&mut desk), "bcd");
    desk.press_with(Does::Pick(2), Held { shift: false, ctrl: true });
    assert_eq!(chosen(&mut desk), "bd");
    desk.key(Key::All);
    assert_eq!(chosen(&mut desk), "abcd");
    desk.press(Does::Pick(0));
    desk.home.reach(Does::Pick(0), desk.now);
    desk.key(Key::Down);
    assert_eq!(chosen(&mut desk), "b");
    desk.key(Key::Delete);
    assert_eq!(chosen(&mut desk), "c", "the next one is chosen, and the file itself stays");
    assert!(files[1].exists());
    desk.home.double(desk.item(Does::Pick(0)).place.center());
    desk.see();
    assert_eq!(desk.done.pop(), Some(Effect::Open(files[0].clone())));
    desk.key(Key::All);
    desk.key(Key::Delete);
    assert!(desk.item(Does::Share).dead && desk.item(Does::ToPhone).dead, "without a file there is nothing to do");
}

#[test]
fn a_finger_that_rolls_the_list_chooses_nothing() {
    let folder = Folder::new("roll");
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Files));
    desk.home.add(["a.txt", "b.txt", "c.txt"].map(|n| folder.file(n)).to_vec(), desk.now);
    desk.wait(0.3);
    let at = desk.item(Does::Pick(1)).place.center();
    let chosen = |desk: &mut Desk| {
        desk.press(Does::Folder);
        let Some(Effect::Reveal(files)) = desk.done.pop() else { return 0 };
        files.len()
    };
    desk.home.touch(at, desk.now);
    desk.home.cancel();
    assert_eq!(chosen(&mut desk), 3, "all three are still chosen");
    desk.home.touch(at, desk.now);
    desk.home.release(at, desk.now);
    assert_eq!(chosen(&mut desk), 1);
}

#[test]
fn a_service_that_comes_back_is_asked_again() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Settings));
    let state = || Word::Event("state".into(), json!({"state": "ready"}));
    let asked = |desk: &mut Desk| {
        desk.see();
        desk.open.drain(..).filter(|(_, errand)| errand.path() == "/v1/settings").count()
    };
    desk.home.word(state(), desk.now);
    asked(&mut desk);
    desk.home.word(state(), desk.now);
    assert_eq!(asked(&mut desk), 0, "once is enough");
    desk.home.word(Word::Gone, desk.now);
    desk.home.word(state(), desk.now);
    assert_eq!(asked(&mut desk), 1);
}

#[test]
fn files_are_shared_or_go_to_the_iphone() {
    let folder = Folder::new("share");
    let file = folder.file("plan.pdf");
    let mut desk = Desk::new();
    desk.home.held_over(true, desk.now);
    assert_eq!(desk.home.page(), Page::Files, "files over the window bring the page for them");
    desk.home.held_over(false, desk.now);
    desk.home.add(vec![file.clone()], desk.now);
    desk.wait(0.3);
    desk.press(Does::Share);
    assert_eq!(desk.done.pop(), Some(Effect::Share(vec![file.clone()])));
    let words =
        [(Shared::Open, true), (Shared::Chosen, false), (Shared::Done, true), (Shared::Cancelled, true), (Shared::Unclear, true), (Shared::Failed, true)];
    for (shared, says) in words {
        desk.done.clear();
        desk.home.shared(shared, desk.now);
        desk.see();
        assert_eq!(desk.said().is_some(), says, "{shared:?}");
    }
    desk.press(Does::ToPhone);
    assert_eq!(desk.open.pop().map(|o| o.1), Some(Errand::Share { files: vec![file.clone()], at: None }));
    desk.home.word(Word::Event("share".into(), json!({"state": "running", "done": 0.4})), desk.now);
    desk.see();
    assert!(desk.item(Does::ToPhone).dead, "not twice at the same time");
    assert!(desk.home.next(desk.now).is_some(), "the marks turn");
    std::fs::remove_file(&file).unwrap();
    desk.done.clear();
    desk.press(Does::Share);
    assert!(desk.said().unwrap().contains("plan.pdf"), "a file that is gone is not shared");
    assert!(!desk.done.iter().any(|e| matches!(e, Effect::Share(_))));
}

#[test]
fn what_comes_from_the_iphone_is_in_the_list() {
    let folder = Folder::new("received");
    let file = folder.file("photo.jpg");
    let mut desk = Desk::new();
    desk.home.word(Word::Event("received".into(), json!({"files": [{"path": file}, {"name": "without a path"}]})), desk.now);
    desk.press(Does::Go(Page::Files));
    desk.press(Does::Folder);
    assert_eq!(desk.done.pop(), Some(Effect::Reveal(vec![file])));
}

#[test]
fn a_skill_runs_with_what_was_entered() {
    let mut desk = Desk::new();
    desk.skill();
    desk.press(Does::Start);
    assert!(desk.said().unwrap().contains("missing"), "nothing starts without its inputs");
    assert!(desk.open.iter().all(|(_, e)| !e.path().ends_with("/run")));
    let field = desk.home.writing(desk.now).expect("the first empty input has the keyboard");
    assert!(desk.item(Does::Input(0)).place.contains(field.place.center()));
    desk.home.typed("Max");
    desk.key(Key::Tab);
    assert_eq!(desk.home.focus(), Some(Does::Input(1)));
    assert_eq!(desk.done.iter().rev().find(|e| matches!(e, Effect::Write(_))), Some(&Effect::Write(String::new())));
    desk.home.typed(" Hello ");
    desk.see();
    desk.press(Does::Start);
    assert_eq!(desk.asked(), "POST /v1/skills/write/run");
    assert_eq!(desk.body(), json!({"inputs": {"who": "Max", "text": "Hello"}}));
    assert!(desk.home.writing(desk.now).is_none());
    assert!(desk.home.next(desk.now).is_some_and(|t| t < desk.now + 1.0), "the marks turn");
    desk.answer("/v1/skills/write/run", Ok(json!({"text": "Sent."})));
    assert_eq!(desk.said().as_deref(), Some("Sent."));
    // Once more, but the person stops it.
    desk.press(Does::Start);
    let ticket = desk.open.last().unwrap().0;
    desk.press(Does::Stop);
    assert_eq!(desk.done.pop(), Some(Effect::Cancel(ticket)));
    desk.press(Does::Start);
    desk.answer("/v1/skills/write/run", refusal("HUMAN_IN_CONTROL", ""));
    assert_ne!(desk.said().as_deref(), Some("Sent."), "why it did not work is said");
    desk.key(Key::Escape);
    assert!(desk.home.items().iter().any(|i| i.does == Some(Does::Skill(0))), "back in the list");
}

#[test]
fn a_program_is_connected_with_one_press() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Access));
    let list = |connected: bool| {
        let restart = json!({"de": "Neu starten.", "en": "Start it again."});
        Ok(json!({"clients": [{"id": "claude", "name": "Claude Code", "installed": true, "connected": connected, "restart": restart}]}))
    };
    desk.answer("/v1/clients", list(false));
    desk.wait(0.5);
    desk.press(Does::Client(0));
    assert_eq!(desk.asked(), "POST /v1/clients/claude/connect");
    let asked = desk.open.len();
    desk.home.does(Does::Client(0), desk.now);
    desk.see();
    assert_eq!(desk.open.len(), asked, "a second press changes nothing");
    desk.answer("/v1/clients/claude/connect", list(true));
    assert_eq!(desk.said().as_deref(), Some("Start it again."));
    desk.press(Does::Client(0));
    assert_eq!(desk.asked(), "POST /v1/clients/claude/disconnect");
    desk.answer("/v1/clients/claude/disconnect", refusal("FAILED", "The file is locked."));
    assert_eq!(desk.said().as_deref(), Some("The file is locked."));

    desk.press(Does::Access);
    assert_eq!(desk.asked(), "POST /v1/pause");
    assert_eq!(desk.item(Does::Access).on, Some(false), "it turns at once");
    desk.answer("/v1/pause", refusal("NOT_RUNNING", ""));
    assert_eq!(desk.item(Does::Access).on, Some(true), "and back if it did not work");
}

#[test]
fn settings_change_with_one_press() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Settings));
    assert!(!desk.home.items().iter().any(|i| matches!(i.does, Some(Does::Set(_)))), "nothing to change before they are known");
    let values = json!({
        "autostart": true, "auto_connect": true, "sound": false, "notify": {"pc": true}, "notices": true, "journal": {"on": true}, "approvals": {"send": "ask"},
    });
    desk.answer("/v1/settings", Ok(values.clone()));
    desk.wait(0.5);
    let all = [
        (Setting::Autostart, json!({"autostart": false})),
        (Setting::AutoConnect, json!({"auto_connect": false})),
        (Setting::Sound, json!({"sound": true})),
        (Setting::Notify, json!({"notify": {"pc": false}})),
        (Setting::Notices, json!({"notices": false})),
        (Setting::Journal, json!({"journal": {"on": false}})),
        (Setting::AskToSend, json!({"approvals": {"send": "allow"}})),
    ];
    for (setting, change) in all {
        // Some lie on another page. What they do is the same.
        desk.home.does(Does::Set(setting), desk.now);
        desk.see();
        assert_eq!((desk.asked(), desk.body()), ("PUT /v1/settings".into(), change), "{setting:?}");
    }
    assert_eq!(desk.item(Does::Set(Setting::Sound)).on, Some(true));
    desk.answer("/v1/settings", Ok(values));
    assert_eq!(desk.item(Does::Set(Setting::Sound)).on, Some(false), "the service has the last word");
}

#[test]
fn the_history_can_be_cleared() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::History));
    let one = json!({"name": "My iPhone", "model_name": "iPhone 14 Plus", "began": 1_766_570_400, "ended": 1_766_570_460, "seconds": 60});
    desk.answer("/v1/connections", Ok(json!({"connections": [one]})));
    desk.wait(0.5);
    assert!(desk.shows("My iPhone"), "{:?}", desk.texts());
    desk.press(Does::Clear);
    assert_eq!(desk.asked(), "DELETE /v1/connections");
    desk.answer("/v1/connections", Ok(json!({"connections": []})));
    assert!(!desk.shows("iPhone 14 Plus"), "{:?}", desk.texts());
}

#[test]
fn mouse_and_keyboard_are_tried_as_soon_as_they_are_there() {
    let gone = json!({"bluetooth": false, "touch": false, "phone": {"picture": true}});
    let here = json!({"bluetooth": true, "touch": true, "phone": {"picture": true}});
    let mut desk = Desk::new();
    desk.state(gone.clone());
    desk.home.go(Page::Input, desk.now);
    desk.wait(5.0);
    assert!(desk.open.iter().all(|o| o.1.path() != "/v1/doctor/try"), "there is nothing to try yet");
    desk.state(here.clone());
    desk.wait(1.0);
    assert!(desk.open.iter().all(|o| o.1.path() != "/v1/doctor/try"), "the iPhone needs a moment for a new mouse");
    desk.wait(2.0);
    desk.answer("/v1/doctor/try", Ok(json!({"done": true, "checks": []})));
    assert_eq!(desk.home.page(), Page::Input, "the good news stay for a moment");
    desk.wait(3.0);
    assert_eq!(desk.home.page(), Page::Phone);

    // It does not work, even not after some more tries.
    desk.state(gone);
    desk.home.go(Page::Input, desk.now);
    desk.state(here);
    for _ in 0..3 {
        desk.wait(8.0);
        desk.answer("/v1/doctor/try", refusal("NO_BLUETOOTH", "The iPhone does not answer."));
    }
    desk.wait(1.0);
    assert!(desk.shows("The iPhone does not answer."), "{:?}", desk.texts());
    desk.press(Does::Try);
    assert_eq!(desk.asked(), "POST /v1/doctor/try", "the person can try it again");
    desk.press(Does::Back);
    assert_eq!(desk.home.page(), Page::Phone);
}

#[test]
fn a_long_list_rolls_and_stops_at_its_ends() {
    let mut desk = Desk::new();
    desk.press(Does::Go(Page::Skills));
    let list: Vec<Value> = (0..40).map(|i| json!({"name": format!("skill-{i}"), "title": format!("Skill {i}")})).collect();
    desk.answer("/v1/skills", Ok(json!({ "skills": list })));
    desk.wait(0.5);
    let top = |desk: &Desk| desk.item(Does::Skill(0)).place.y;
    let first = top(&desk);
    desk.home.wheel(50.0, false, desk.now);
    desk.see();
    assert_eq!(top(&desk), first, "it is at its beginning already");
    desk.home.wheel(-100.0, true, desk.now);
    desk.wait(1.0);
    assert_eq!(top(&desk), first - 100.0);
    desk.home.reach(Does::Skill(39), desk.now);
    desk.wait(1.0);
    let last = desk.item(Does::Skill(39));
    assert!(last.within.unwrap().bottom() >= last.place.bottom(), "what has the keyboard is seen");
    desk.home.reach(Does::Go(Page::Skills), desk.now);
    desk.press(Does::Go(Page::Files));
    desk.press(Does::Go(Page::Skills));
    assert_eq!(top(&desk), first, "a page begins at its top");
    let at: Point = desk.item(Does::Skill(39)).place.center();
    desk.home.press(at, Held::default(), desk.now);
    desk.home.release(at, desk.now);
    assert!(desk.item(Does::Skill(39)).within.is_some(), "what has rolled away cannot be pressed");
}
