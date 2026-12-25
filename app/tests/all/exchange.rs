// SPDX-License-Identifier: FSL-1.1-MIT
//! Files, text and pictures that go to the iPhone and come from there, without any window and without an iPhone.

use std::path::PathBuf;

use crate::desk::{CTRL, Desk, IPHONE, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{Choice, Control, Effect};
use mirrorhand::content::Content;
use mirrorhand::control::{Answer, Ask, Command, Mode, News, Phase, Refusal, State};
use mirrorhand::drawer::Press;
use mirrorhand::frames::Status;
use mirrorhand::settings::Settings;
use serde_json::{Value, json};

const C: (u16, u16) = (0x2E, 0x43);
const V: (u16, u16) = (0x2F, 0x56);
const LEFT_CMD: u8 = 0x08;

fn files(names: &[&str]) -> Vec<PathBuf> {
    names.iter().map(|n| PathBuf::from(r"C:\Files").join(n)).collect()
}

/// Lets files go in the middle of the picture.
fn drop(desk: &mut Desk, names: &[&str]) {
    let at = desk.on(0.5, 0.5);
    desk.app.dropped(Content::Files(files(names)), at, desk.now);
    desk.collect();
}

/// The number of the last errand, and what it is.
fn asked(desk: &mut Desk) -> Option<(u64, Errand)> {
    desk.collect();
    let effects = std::mem::take(&mut desk.effects);
    effects.into_iter().rev().find_map(|e| if let Effect::Ask(ticket, errand) = e { Some((ticket, errand)) } else { None })
}

/// The service answers. `number`: of the clipboard of this PC at that moment.
fn answer(desk: &mut Desk, (ticket, errand): (u64, Errand), answer: Answer, number: u32) {
    desk.app.word(Word::Done(ticket, errand, answer), number, desk.now);
    desk.wait(0.3);
}

fn event(desk: &mut Desk, name: &str, value: Value) {
    desk.app.word(Word::Event(name.into(), value), 0, desk.now);
    desk.wait(0.3);
}

#[track_caller]
fn drawer_says(desk: &Desk, text: &str) {
    let look = desk.look();
    assert!(look.contains(&format!("\"{text}\"")), "not «{text}»: {look}");
}

fn drawer_is_silent(desk: &Desk) -> bool {
    !desk.look().contains("notice: Some")
}

/// Ctrl and a letter, down and up again.
fn with_ctrl(desk: &mut Desk, key: (u16, u16)) {
    for ((scan, code), down) in [(CTRL, true), (key, true), (key, false), (CTRL, false)] {
        desk.key(scan, code, down);
    }
}

fn paste(desk: &mut Desk, number: u32, content: Content) {
    desk.app.paste(number, || content, desk.now);
    desk.collect();
}

const PASTED: [Command; 2] = [Command::Keys { mods: LEFT_CMD, down: Vec::new() }, Command::Keys { mods: 0, down: Vec::new() }];

/// Cmd+V as real keys.
fn is_cmd_v(sent: &[Command]) -> bool {
    matches!(sent, [Command::Keys { mods: LEFT_CMD, down }, last] if *down == [0x19] && *last == PASTED[1])
}

// ---- Dropped

#[test]
fn files_that_are_dropped_go_to_the_iphone_and_to_this_place() {
    let mut desk = Desk::ready(2.0);
    assert!(desk.app.takes_files());
    let before = desk.look();
    desk.app.held_over(Some(desk.on(0.3, 0.6)), desk.now);
    desk.wait(0.3);
    assert_ne!(desk.look(), before, "the iPhone shows that it takes them");
    desk.app.held_over(None, desk.now);
    desk.wait(0.4);
    assert_eq!(desk.look(), before);
    let at = desk.on(0.25, 0.5);
    desk.app.dropped(Content::Files(files(&["Bericht.docx"])), at, desk.now);
    let job = asked(&mut desk).unwrap();
    let Errand::Share { files: sent, at: Some((x, y)) } = &job.1 else { panic!("{job:?}") };
    assert_eq!(*sent, files(&["Bericht.docx"]));
    assert!(x.abs_diff(125) <= 1 && y.abs_diff(541) <= 1, "in units of a picture 500 wide: {x}, {y}");
    desk.wait(1.0);
    drawer_says(&desk, "Sendet Bericht.docx");
    let end = |state: &str| json!({"state": state, "way": "to_phone", "done": 1, "name": "Bericht.docx"});
    event(&mut desk, "share", end("done"));
    answer(&mut desk, job, Ok(json!({"text": "In Dateien gesichert"})), 0);
    drawer_says(&desk, "In Dateien gesichert");
    desk.wait(3.0);
    assert!(drawer_is_silent(&desk), "{}", desk.look());
}

#[test]
fn what_the_person_has_to_do_there_stays_until_it_is_done() {
    let state = |state: &str| json!({"state": state, "way": "to_phone", "done": 0.3, "name": "a.txt"});
    for (end, says) in [("done", "Auf dem iPhone gesichert"), ("failed", "Das hat nicht geklappt.")] {
        let mut desk = Desk::ready(1.0);
        drop(&mut desk, &["a.txt"]);
        let first = asked(&mut desk).unwrap();
        answer(&mut desk, first, Ok(json!({"text": "Jetzt auf dem iPhone sichern"})), 0);
        drop(&mut desk, &["b.txt"]);
        event(&mut desk, "share", state("running"));
        desk.wait(90.0);
        drawer_says(&desk, "Jetzt auf dem iPhone sichern");
        assert_eq!(asked(&mut desk), None, "a second page would cover the first one");
        event(&mut desk, "share", state(end));
        let second = asked(&mut desk).expect("now it is the turn of the next one");
        answer(&mut desk, second, Ok(json!({"text": "Jetzt auf dem iPhone sichern"})), 0);
        desk.wait(20.0);
        event(&mut desk, "share", state(end));
        drawer_says(&desk, says);
    }
}

#[test]
fn nobody_has_to_wait_for_a_page_that_is_never_closed() {
    let page = || {
        let mut desk = Desk::ready(1.0);
        paste(&mut desk, 5, Content::Files(files(&["a.txt"])));
        let job = asked(&mut desk).unwrap();
        answer(&mut desk, job, Ok(json!({"how": "page"})), 5);
        drawer_says(&desk, "Jetzt auf dem iPhone sichern");
        desk
    };
    let mut desk = page();
    drop(&mut desk, &["b.txt"]);
    let stop = desk.button(Control::Drawer(Press::Stop));
    desk.click(mirrorhand::app::Contact::Left, stop);
    assert!(asked(&mut desk).is_some_and(|a| matches!(a.1, Errand::Share { .. })), "the person does not want to read about it any more");
    let mut desk = page();
    desk.wait(700.0);
    assert!(drawer_is_silent(&desk));
    let mut desk = page();
    desk.app.news(News::Lost, desk.now);
    desk.wait(0.5);
    assert!(drawer_is_silent(&desk), "the page has gone with the service");
    desk.state(state(Mode::Ready));
    paste(&mut desk, 5, Content::Files(files(&["a.txt"])));
    assert!(asked(&mut desk).is_some(), "the iPhone has never had it in its clipboard");
}

#[test]
fn it_takes_nothing_if_nothing_would_arrive() {
    let desk = || Desk::ready(1.0);
    let mut lost = desk();
    lost.header(Status::Interrupted);
    let mut locked = desk();
    locked.header(Status::Asleep);
    let mut hidden = desk();
    hidden.app.hide(hidden.now);
    let mut alone = desk();
    alone.app.news(News::Lost, alone.now);
    for desk in [lost, locked, hidden, alone] {
        assert!(!desk.app.takes_files());
    }
}

#[test]
fn one_goes_after_the_other() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["a.txt", "b.txt", "c.txt"]);
    let first = asked(&mut desk).unwrap();
    drop(&mut desk, &["d.txt"]);
    assert_eq!(asked(&mut desk), None);
    desk.wait(0.6);
    drawer_says(&desk, "Sendet 3 Dateien");
    answer(&mut desk, first, Ok(json!({})), 0);
    desk.wait(0.6);
    drawer_says(&desk, "Sendet d.txt");
    let second = asked(&mut desk).unwrap();
    drop(&mut desk, &["e.txt"]);
    answer(&mut desk, second, Err(Refusal::new("NO_NETWORK", "wlan0")), 0);
    drawer_says(&desk, "Nicht im selben WLAN");
    assert_eq!(asked(&mut desk), None, "the next ones would fail as well");
}

#[test]
fn a_question_of_the_ai_comes_first() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["a.txt"]);
    let ask = Ask { id: json!(1), text: "Senden?".into(), yes: "Ja".into(), no: "Nein".into(), area: None, ..Default::default() };
    desk.state(State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) });
    assert!(desk.has(Control::Drawer(Press::Yes)) && !desk.has(Control::Drawer(Press::Stop)));
    desk.state(State { who: "Claude".into(), ..state(Mode::Ai) });
    drawer_says(&desk, "Sendet a.txt");
}

#[test]
fn whoever_cancels_hears_nothing_more_of_it() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["film.mov"]);
    let job = asked(&mut desk).unwrap();
    drop(&mut desk, &["next.txt"]);
    desk.wait(0.6);
    let stop = desk.button(Control::Drawer(Press::Stop));
    desk.click(mirrorhand::app::Contact::Left, stop);
    assert!(desk.effects.contains(&Effect::Cancel(job.0)));
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Ask(..) | Effect::Send(_))), "neither the next one goes nor a touch to the iPhone");
    desk.wait(0.3);
    drawer_says(&desk, "Angehalten.");
    answer(&mut desk, job, Ok(json!({"text": "Zu spät"})), 0);
    drawer_says(&desk, "Angehalten.");
}

#[test]
fn a_problem_is_said_in_words() {
    for (code, detail, said) in [
        ("TOO_LARGE", "", "Zu gross für das iPhone"),
        ("FILE_NOT_READABLE", "", "Das lässt sich nicht lesen"),
        ("NOT_AVAILABLE", "", "Diese Version kann das noch nicht"),
        ("NOT_RUNNING", "", "Bedienung nicht bereit"),
        ("UNKNOWN_RESULT", "", "Unklar, ob das ankam"),
        ("HUMAN_IN_CONTROL", "a finger", "Abgebrochen, weil du steuerst"),
        ("NOT_TYPED", "no field", "Tippe zuerst in ein Textfeld"),
        ("CLIPBOARD_BUSY", "code 5", "Die Zwischenablage ist besetzt"),
        ("NO_PICTURE", "nothing yet", "Das iPhone zeigt gerade kein Bild"),
        ("SOMETHING_NEW", "The iPhone is full.", "The iPhone is full."),
        ("SOMETHING_NEW", "", "Das hat nicht geklappt."),
    ] {
        let mut desk = Desk::ready(1.0);
        drop(&mut desk, &["a.txt"]);
        let job = asked(&mut desk).unwrap();
        answer(&mut desk, job, Err(Refusal::new(code, detail)), 0);
        drawer_says(&desk, said);
    }
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.app.dropped(Content::Nothing, at, desk.now);
    desk.wait(0.3);
    drawer_says(&desk, "Das lässt sich nicht lesen");
}

#[test]
fn the_ring_closes_as_the_file_arrives() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["a.txt"]);
    let part = |state: &str, done: f32| json!({"state": state, "way": "to_phone", "done": done, "name": "a.txt"});
    desk.wait(0.6);
    assert!(desk.look().contains("part: None"));
    event(&mut desk, "share", part("running", 0.5));
    assert!(desk.look().contains("part: Some(0.5)"), "{}", desk.look());
    event(&mut desk, "share", part("running", 7.0));
    assert!(desk.look().contains("part: Some(1.0)"));
    event(&mut desk, "share", part("done", 1.0));
    assert!(desk.look().contains("part: None"));
}

// ---- Ctrl+V

#[test]
fn ctrl_v_pastes_what_this_pc_has() {
    let mut desk = Desk::ready(1.0);
    with_ctrl(&mut desk, V);
    assert!(desk.effects.contains(&Effect::Paste));
    assert!(!desk.sent().iter().any(|c| matches!(c, Command::Keys { down, .. } if down.contains(&0x19))), "the V itself stays here");
    paste(&mut desk, 7, Content::Text("Grüsse".into()));
    let job = asked(&mut desk).unwrap();
    assert_eq!(job.1, Errand::TextToPhone("Grüsse".into()));
    desk.wait(0.6);
    drawer_says(&desk, "Setzt den Text ein");
    answer(&mut desk, job, Ok(json!({"how": "pasted"})), 7);
    assert!(drawer_is_silent(&desk), "everybody sees that it stands there");
    // The iPhone has it now, so its own way is the fastest.
    paste(&mut desk, 7, Content::Text("not read again".into()));
    assert!(is_cmd_v(&desk.sent()));
    paste(&mut desk, 8, Content::Files(files(&["Bild.png"])));
    let job = asked(&mut desk).unwrap();
    assert_eq!(job.1, Errand::FilesToPhone(files(&["Bild.png"])));
    answer(&mut desk, job, Ok(json!({"how": "copied"})), 8);
    drawer_says(&desk, "Kopiert. Setz es auf dem iPhone ein.");
    paste(&mut desk, 9, Content::Files(files(&["Bild.png"])));
    let job = asked(&mut desk).unwrap();
    answer(&mut desk, job, Ok(json!({"how": "saved"})), 9);
    drawer_says(&desk, "Auf dem iPhone gesichert");
    paste(&mut desk, 10, Content::Text("abc".into()));
    let job = asked(&mut desk).unwrap();
    answer(&mut desk, job, Ok(json!({"how": "typed"})), 10);
    paste(&mut desk, 10, Content::Text("abc".into()));
    assert!(asked(&mut desk).is_some(), "what was typed is not in the clipboard there");
}

/// Enter, down and up again.
fn enter(desk: &mut Desk) {
    desk.key(0x1C, 0x0D, true);
    desk.key(0x1C, 0x0D, false);
}

fn enters(sent: &[Command]) -> usize {
    sent.iter().filter(|c| matches!(c, Command::Keys { down, .. } if down.contains(&0x28))).count()
}

/// Whether nothing stays down on the iPhone.
fn lets_go(sent: &[Command]) -> bool {
    sent.last() == Some(&PASTED[1])
}

#[test]
fn enter_waits_for_everything_that_was_pasted_before() {
    let mut desk = Desk::ready(1.0);
    paste(&mut desk, 7, Content::Text("One".into()));
    let first = asked(&mut desk).unwrap();
    desk.sent();
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1, "the service keeps it behind the paste that runs");
    paste(&mut desk, 8, Content::Text("Two".into()));
    enter(&mut desk);
    let sent = desk.sent();
    assert!(enters(&sent) == 0 && lets_go(&sent), "{sent:?}");
    answer(&mut desk, first, Ok(json!({"how": "typed"})), 8);
    let second = asked(&mut desk).unwrap();
    assert_eq!(second.1, Errand::TextToPhone("Two".into()));
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 0, "the second Enter does not overtake the first one");
    answer(&mut desk, second, Ok(json!({"how": "typed"})), 8);
    let sent = desk.sent();
    assert!(enters(&sent) == 2 && lets_go(&sent), "{sent:?}");
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1);
}

#[test]
fn keys_behind_two_pastes_wait_for_both_however_long_they_take_together() {
    let mut desk = Desk::ready(1.0);
    paste(&mut desk, 7, Content::Text("One".into()));
    let first = asked(&mut desk).unwrap();
    paste(&mut desk, 8, Content::Text("Two".into()));
    enter(&mut desk);
    desk.wait(7.0);
    answer(&mut desk, first, Ok(json!({"how": "typed"})), 8);
    let second = asked(&mut desk).unwrap();
    desk.wait(7.0);
    enter(&mut desk);
    desk.sent();
    answer(&mut desk, second, Ok(json!({"how": "pasted"})), 8);
    assert_eq!(enters(&desk.sent()), 2, "all of them or none");
}

#[test]
fn keys_behind_something_that_did_not_arrive_are_forgotten() {
    let typed = || Ok(json!({"how": "typed"}));
    let how = |how: &str| Ok(json!({"how": how}));
    let failed = || Err(Refusal::new("NOT_TYPED", ""));
    for (first, second, seconds, says) in [
        (failed(), None, 0.5, false),
        (how("copied"), Some(typed()), 0.5, true),
        (typed(), Some(how("copied")), 0.5, false), // it says already that the person has to paste it there
        (typed(), Some(how("saved")), 0.5, false),
        (typed(), Some(how("page")), 0.5, false),
        (typed(), Some(failed()), 0.5, false),
        (typed(), Some(typed()), 11.0, true),
    ] {
        let mut desk = Desk::ready(1.0);
        paste(&mut desk, 7, Content::Text("One".into()));
        let job = asked(&mut desk).unwrap();
        paste(&mut desk, 8, Content::Text("Two".into()));
        enter(&mut desk);
        desk.wait(seconds);
        answer(&mut desk, job, first, 8);
        let job = asked(&mut desk);
        assert_eq!(job.is_some(), second.is_some());
        if let Some((job, how)) = job.zip(second) {
            answer(&mut desk, job, how, 8);
        }
        assert_eq!(desk.look().contains("Was du inzwischen getippt hast, fehlt"), says, "{}", desk.look());
        event(&mut desk, "share", json!({"state": "done", "way": "to_phone", "done": 1, "name": "a"}));
        assert_eq!(enters(&desk.sent()), 0, "alone it would send half a message");
    }
}

/// «ha» was typed between the two and is gone. Then «llo» and Enter must not go out alone.
#[test]
fn the_rest_of_a_word_does_not_arrive_without_its_beginning() {
    let mut desk = Desk::ready(1.0);
    for stopped in [false, true] {
        paste(&mut desk, 7, Content::Text("One".into()));
        let first = asked(&mut desk).unwrap();
        paste(&mut desk, 8, Content::Text("Two".into()));
        enter(&mut desk);
        answer(&mut desk, first, Ok(json!({"how": "copied"})), 9);
        let second = asked(&mut desk).unwrap();
        desk.sent();
        enter(&mut desk);
        let sent = desk.sent();
        assert!(enters(&sent) == 0 && lets_go(&sent), "{sent:?}");
        if stopped {
            desk.wait(0.6);
            let stop = desk.button(Control::Drawer(Press::Stop));
            desk.click(mirrorhand::app::Contact::Left, stop);
        } else {
            answer(&mut desk, second, Ok(json!({"how": "typed"})), 9);
            drawer_says(&desk, "Eingefügt. Was du inzwischen getippt hast, fehlt.");
        }
        desk.sent();
        enter(&mut desk);
        assert_eq!(enters(&desk.sent()), 1);
    }
    desk.wait(7.0);
    paste(&mut desk, 10, Content::Text("Three".into()));
    let job = asked(&mut desk).unwrap();
    answer(&mut desk, job, Ok(json!({"how": "typed"})), 10);
    assert!(drawer_is_silent(&desk), "{}", desk.look());
}

#[test]
fn keys_are_left_out_only_until_something_else_begins() {
    let mut desk = Desk::ready(1.0);
    paste(&mut desk, 7, Content::Text("One".into()));
    let first = asked(&mut desk).unwrap();
    paste(&mut desk, 8, Content::Text("Two".into()));
    enter(&mut desk);
    drop(&mut desk, &["film.mov"]);
    answer(&mut desk, first, Ok(json!({"how": "copied"})), 9);
    let second = asked(&mut desk).unwrap();
    answer(&mut desk, second, Ok(json!({"how": "typed"})), 9);
    let film = asked(&mut desk).unwrap();
    paste(&mut desk, 10, Content::Text("Three".into()));
    answer(&mut desk, film, Ok(json!({"text": "In Fotos gesichert"})), 10);
    event(&mut desk, "share", json!({"state": "done", "way": "to_phone", "done": 1, "name": "film.mov"}));
    let third = asked(&mut desk).unwrap();
    desk.sent();
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1, "it goes behind the third one");
    answer(&mut desk, third, Ok(json!({"how": "typed"})), 10);
    assert!(!desk.look().contains("fehlt"), "{}", desk.look());
}

#[test]
fn a_key_ends_a_paste_that_takes_too_long() {
    let mut desk = Desk::ready(1.0);
    paste(&mut desk, 7, Content::Text("One".into()));
    let first = asked(&mut desk).unwrap();
    paste(&mut desk, 8, Content::Text("Two".into()));
    desk.wait(11.0);
    desk.sent();
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1, "the service takes it for a hand that wants to go on");
    answer(&mut desk, first, Err(Refusal::new("HUMAN_IN_CONTROL", "")), 8);
    assert_eq!(asked(&mut desk), None);
}

/// Alt+Tab: the window hears nothing of the end any more.
#[test]
fn nothing_stays_down_if_another_window_comes_to_the_front() {
    let mut desk = Desk::ready(1.0);
    desk.wait(60.0);
    paste(&mut desk, 7, Content::Text("One".into()));
    let first = asked(&mut desk).unwrap();
    paste(&mut desk, 8, Content::Text("Two".into()));
    desk.key(0x38, 0xA4, true);
    desk.app.focus(false, desk.now);
    assert!(lets_go(&desk.sent()));
    answer(&mut desk, first, Ok(json!({"how": "typed"})), 8);
    let second = asked(&mut desk).unwrap();
    answer(&mut desk, second, Ok(json!({"how": "typed"})), 8);
    let sent = desk.sent();
    assert!(sent.len() == 2 && lets_go(&sent), "{sent:?}");
}

#[test]
fn keys_do_not_wait_for_files_that_were_dropped() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["a.txt"]);
    let share = asked(&mut desk).unwrap();
    paste(&mut desk, 7, Content::Text("One".into()));
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1, "a film takes minutes");
    answer(&mut desk, share, Ok(json!({})), 7);
    asked(&mut desk).unwrap();
    drop(&mut desk, &["b.txt"]);
    enter(&mut desk);
    assert_eq!(enters(&desk.sent()), 1);
}

#[test]
fn with_an_empty_clipboard_the_iphone_pastes_its_own() {
    let mut desk = Desk::ready(1.0);
    paste(&mut desk, 3, Content::Nothing);
    assert!(is_cmd_v(&desk.sent()));
    desk.header(Status::Asleep);
    desk.sent();
    desk.app.paste(4, || panic!("the clipboard is nobody's business now"), desk.now);
    assert!(desk.sent().is_empty(), "on the lock screen every key may count as part of the passcode");
}

#[test]
fn whoever_does_not_want_cmd_keeps_ctrl_v_for_the_iphone() {
    let mut desk = Desk::with(Settings { ctrl_is_cmd: false, ..Default::default() }, vec![monitor(0.0, 1920.0, 1080.0, 1.0)]);
    desk.connect(IPHONE);
    with_ctrl(&mut desk, V);
    assert!(!desk.effects.contains(&Effect::Paste));
    assert!(desk.sent().iter().any(|c| matches!(c, Command::Keys { down, .. } if down.contains(&0x19))));
}

// ---- Ctrl+C

#[test]
fn what_is_copied_on_the_iphone_can_be_had_here_too() {
    let mut desk = Desk::ready(1.0);
    with_ctrl(&mut desk, C);
    desk.wait(1.0);
    assert_eq!(asked(&mut desk), None, "the iPhone shows how it is fetched, so it waits for the person");
    drawer_says(&desk, "Auch am PC?");
    let get = desk.button(Control::Drawer(Press::Fetch));
    desk.click(mirrorhand::app::Contact::Left, get);
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Send(_))), "no touch goes to the iPhone");
    let job = asked(&mut desk).unwrap();
    assert_eq!(job.1, Errand::FromPhone);
    answer(&mut desk, job, Ok(json!({"text": "Kopiertes", "files": []})), 21);
    drawer_says(&desk, "Am PC kopiert");
    paste(&mut desk, 21, Content::Text("not read".into()));
    assert!(is_cmd_v(&desk.sent()), "it is still in the clipboard of the iPhone as well");
    with_ctrl(&mut desk, (0x2D, 0x58));
    desk.wait(0.5);
    drawer_says(&desk, "Auch am PC?");
    desk.wait(6.0);
    assert!(drawer_is_silent(&desk), "whoever does not want it is not asked for long");
}

#[test]
fn files_are_chosen_on_the_iphone() {
    let page = || {
        let mut desk = Desk::ready(1.0);
        desk.app.choose(Choice::Receive, desk.now);
        let job = asked(&mut desk).unwrap();
        assert_eq!(job.1, Errand::Receive);
        answer(&mut desk, job, Ok(json!({"text": "Jetzt auf dem iPhone wählen"})), 0);
        desk.wait(40.0);
        drawer_says(&desk, "Jetzt auf dem iPhone wählen");
        desk
    };
    let news = |state: &str, name: &str| json!({"state": state, "way": "from_phone", "done": 0.5, "name": name});
    let mut desk = page();
    drop(&mut desk, &["a.txt"]);
    for name in ["IMG_0815.jpg", "IMG_0816.jpg"] {
        event(&mut desk, "share", news("running", name));
        desk.wait(0.4);
        drawer_says(&desk, &format!("Empfängt {name}"));
        assert!(asked(&mut desk).is_none(), "a page for this one would cover the other");
    }
    event(&mut desk, "share", news("done", "IMG_0816.jpg"));
    assert!(asked(&mut desk).is_some(), "now it is its turn");
    let mut desk = page();
    event(&mut desk, "share", news("running", "IMG_0815.jpg"));
    event(&mut desk, "share", news("done", "IMG_0815.jpg"));
    desk.wait(0.4);
    assert!(drawer_is_silent(&desk), "the card of the file says the rest: {}", desk.look());
    let mut desk = page();
    event(&mut desk, "share", json!({"state": "done", "way": "to_phone", "done": 1.0, "name": "old.txt"}));
    drawer_says(&desk, "Jetzt auf dem iPhone wählen");
    event(&mut desk, "share", news("running", "IMG_0815.jpg"));
    desk.app.news(News::Lost, desk.now);
    desk.wait(1.0);
    assert!(!desk.look().contains("IMG_0815"), "without the service nothing comes any more");
    let mut desk = page();
    drop(&mut desk, &["a.txt"]);
    event(&mut desk, "share", news("failed", ""));
    assert!(asked(&mut desk).is_some(), "nothing was chosen, which is no failure, and the next one goes on");
}

#[test]
fn ctrl_shift_c_copies_there_and_brings_it_here() {
    let cases = [
        (Ok(json!({"text": "Kopiertes", "files": []})), "Am PC kopiert"),
        (Ok(json!({"text": "", "files": []})), "Auf dem iPhone ist nichts kopiert"),
        (Err(Refusal::new("CLIPBOARD_FAILED", "nothing came")), "Die Zwischenablage antwortet nicht"),
    ];
    for (result, says) in cases {
        let mut desk = Desk::ready(1.0);
        desk.key(CTRL.0, CTRL.1, true);
        desk.key(0x2A, 0x10, true);
        desk.sent();
        desk.key(C.0, C.1, true);
        let sent = desk.sent();
        assert!(matches!(&sent[..], [.., Command::Keys { mods: LEFT_CMD, down }, last] if *down == [6] && *last == PASTED[1]), "{sent:?}");
        desk.wait(0.5);
        let job = asked(&mut desk).unwrap();
        assert_eq!(job.1, Errand::FromPhone);
        desk.wait(0.5);
        drawer_says(&desk, "Kopiert vom iPhone");
        answer(&mut desk, job, result, 30);
        drawer_says(&desk, says);
    }
}

#[test]
fn what_the_iphone_sends_is_announced() {
    let mut desk = Desk::ready(1.0);
    let part = |state: &str| json!({"state": state, "way": "from_phone", "done": 0.25, "name": "IMG_0815.jpg"});
    event(&mut desk, "share", part("running"));
    desk.wait(0.4);
    drawer_says(&desk, "Empfängt IMG_0815.jpg");
    event(&mut desk, "share", part("failed"));
    drawer_says(&desk, "Das hat nicht geklappt.");
    desk.wait(7.0);
    event(&mut desk, "received", json!({"files": [], "text": true}));
    drawer_says(&desk, "Am PC kopiert");
    assert!(!desk.app.arrival_is_open(), "a text needs no card");
    event(&mut desk, "something new", json!({"whatever": 1}));
}

#[test]
fn a_touch_on_the_iphone_goes_on_while_something_is_sent() {
    let mut desk = Desk::ready(1.0);
    drop(&mut desk, &["a.txt"]);
    desk.wait(0.6);
    let at = desk.on(0.5, 0.7);
    desk.contact(mirrorhand::app::Contact::Left, Phase::Down, at);
    assert_eq!(desk.fingers.len(), 1);
}
