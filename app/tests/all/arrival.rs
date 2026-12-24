// SPDX-License-Identifier: FSL-1.1-MIT
//! The card for what has come from the iPhone, and pictures of the iPhone that are made here.

use std::path::{Path, PathBuf};

use crate::desk::{CTRL, Desk, env, monitor};
use mirrorhand::api::Word;
use mirrorhand::app::{Contact, Control, Effect, Env, Kind, Look, Sheet};
use mirrorhand::arrival::{Image, Press};
use mirrorhand::card;
use mirrorhand::control::{Command, Phase};
use mirrorhand::frames::Status;
use mirrorhand::geometry::{Point, Rect, point};
use mirrorhand::png::Pixels;
use mirrorhand::words::Language;
use serde_json::json;

const DOWNLOADS: &str = r"C:\Users\person\Downloads";
const SHIFT: (u16, u16) = (0x2A, 0x10);
const S: (u16, u16) = (0x1F, 0x53);

fn file(name: &str) -> PathBuf {
    Path::new(DOWNLOADS).join(name)
}

/// The iPhone has sent files, and the phone is hidden.
fn received(names: &[&str]) -> Desk {
    let mut desk = Desk::ready(2.0);
    desk.app.hide(desk.now);
    desk.wait(0.5);
    desk.effects.clear();
    more(&mut desk, names);
    desk
}

fn more(desk: &mut Desk, names: &[&str]) {
    let files: Vec<_> = names.iter().map(|n| json!({"path": file(n), "name": n, "size": 12})).collect();
    desk.app.word(Word::Event("received".into(), json!({"event": "received", "files": files, "text": false})), 0, desk.now);
    desk.wait(0.5);
}

fn sheet(desk: &Desk, kind: Kind) -> Option<Sheet> {
    desk.app.sheets(desk.now).into_iter().find(|s| s.kind == kind)
}

/// Where the card lies on the desktop.
fn body(desk: &Desk) -> Rect {
    let sheet = sheet(desk, Kind::Arrival).expect("the card is there");
    let Look::Arrival(look) = sheet.look else { panic!() };
    look.body.moved(point(sheet.place.x, sheet.place.y))
}

fn says(desk: &Desk) -> Vec<String> {
    desk.app.arrival_texts(desk.now).into_iter().map(|t| t.0).collect()
}

fn presses(desk: &Desk) -> Vec<Press> {
    desk.app.arrival_buttons(desk.now).into_iter().map(|b| b.0).collect()
}

fn hand(desk: &mut Desk, contact: Contact, phase: Phase, at: Point) {
    desk.app.arrival_contact(contact, phase, at, desk.now);
    desk.wait(0.03);
}

fn click(desk: &mut Desk, at: Point) {
    hand(desk, Contact::Left, Phase::Down, at);
    hand(desk, Contact::Left, Phase::Up, at);
}

/// On the name, where no button lies.
fn on_name(desk: &Desk) -> Point {
    let body = body(desk);
    point(body.x + body.w * 0.4, body.y + body.h * 0.2)
}

#[test]
fn it_comes_without_taking_the_keyboard_stays_a_while_and_goes() {
    let mut desk = received(&["Rechnung.pdf"]);
    assert_eq!(says(&desk), ["Rechnung.pdf", "In Downloads"]);
    assert_eq!(presses(&desk), [Press::Open, Press::Reveal, Press::Close]);
    assert_eq!(std::mem::take(&mut desk.effects), [Effect::Picture(file("Rechnung.pdf"))], "it wants a picture of the file and nothing else");
    let body = body(&desk);
    assert_eq!((3840.0 - body.right(), 2160.0 - 96.0 - body.bottom()), (42.0, 62.0), "in the corner, like the card of the symbol");
    assert!(sheet(&desk, Kind::Floor).is_some(), "with a shadow");
    desk.wait(7.0);
    assert!(desk.app.arrival_is_open());
    desk.wait(1.5);
    assert!(!desk.app.arrival_is_open() && sheet(&desk, Kind::Arrival).is_none() && sheet(&desk, Kind::Floor).is_none());
    assert_eq!(desk.app.next(desk.now), None, "nothing goes on in secret");
}

#[test]
fn it_waits_for_the_mouse() {
    let mut desk = received(&["Rechnung.pdf"]);
    let at = on_name(&desk);
    desk.app.arrival_hover(Some(at), desk.now);
    desk.wait(30.0);
    assert!(desk.app.arrival_is_open());
    desk.app.arrival_hover(None, desk.now);
    desk.wait(1.5);
    assert!(desk.app.arrival_is_open());
    desk.wait(1.5);
    assert!(!desk.app.arrival_is_open());
    // The mouse that was there before says nothing about the next card.
    desk.app.arrival_hover(Some(at), desk.now);
    more(&mut desk, &["Rechnung 2.pdf"]);
    desk.wait(9.0);
    assert!(!desk.app.arrival_is_open());
}

#[test]
fn its_buttons_open_show_and_close() {
    for (button, wanted) in
        [(Press::Open, vec![Effect::Open(file("a.png"))]), (Press::Reveal, vec![Effect::Reveal(vec![file("a.png")])]), (Press::Close, vec![])]
    {
        let mut desk = received(&["a.png"]);
        desk.effects.clear();
        let at = desk.button(Control::Arrival(button));
        click(&mut desk, at);
        assert_eq!(desk.effects, wanted);
        assert!(!desk.app.arrival_is_open());
    }
    let mut desk = received(&["a.png"]);
    let at = desk.button(Control::Arrival(Press::Open));
    desk.effects.clear();
    hand(&mut desk, Contact::Left, Phase::Down, at);
    let beside = on_name(&desk);
    hand(&mut desk, Contact::Left, Phase::Move, beside);
    hand(&mut desk, Contact::Left, Phase::Up, beside);
    assert!(desk.effects.is_empty() && desk.app.arrival_is_open(), "whoever slides off a button has changed their mind");
}

#[test]
fn a_click_on_the_card_opens_the_file_and_a_pull_takes_it_along() {
    let mut desk = received(&["a.png"]);
    let at = on_name(&desk);
    desk.effects.clear();
    hand(&mut desk, Contact::Left, Phase::Down, at);
    hand(&mut desk, Contact::Left, Phase::Move, at + point(5.0, 3.0));
    hand(&mut desk, Contact::Left, Phase::Up, at + point(5.0, 3.0));
    assert_eq!(desk.effects, [Effect::Open(file("a.png"))]);

    for (taken, open) in [(true, false), (false, true)] {
        let mut desk = received(&["a.png"]);
        desk.effects.clear();
        hand(&mut desk, Contact::Left, Phase::Down, at);
        hand(&mut desk, Contact::Left, Phase::Move, at - point(40.0, 0.0));
        hand(&mut desk, Contact::Left, Phase::Move, at - point(80.0, 0.0));
        assert_eq!(desk.effects, [Effect::Pull(vec![file("a.png")])], "once");
        // From now on the mouse belongs to Windows.
        desk.app.arrival_cancel(Contact::Left);
        desk.app.arrival_hover(None, desk.now);
        desk.wait(20.0);
        assert!(desk.app.arrival_is_open(), "as long as the button is held");
        desk.app.pulled(taken, desk.now);
        desk.wait(0.5);
        assert_eq!(desk.app.arrival_is_open(), open);
        desk.wait(3.0);
        assert!(!desk.app.arrival_is_open());
    }
}

#[test]
fn a_finger_pushes_it_away_to_the_right() {
    let mut desk = received(&["a.png"]);
    let at = on_name(&desk);
    desk.effects.clear();
    let finger = Contact::Touch(4);
    hand(&mut desk, finger, Phase::Down, at);
    for i in 1..8 {
        hand(&mut desk, finger, Phase::Move, at + point(20.0 * i as f32, 0.0));
    }
    assert!(!desk.app.arrival_is_open());
    hand(&mut desk, finger, Phase::Up, at + point(140.0, 0.0));
    assert!(desk.effects.is_empty(), "and nothing is opened");
}

#[test]
fn several_files_are_one_card() {
    let mut desk = received(&["a.png", "b.png"]);
    assert_eq!(says(&desk), ["2 Dateien", "In Downloads"]);
    assert_eq!(presses(&desk), [Press::Reveal, Press::Close], "nobody wants to open all of them at once");
    more(&mut desk, &["c.png", "a.png"]);
    assert_eq!(says(&desk)[0], "3 Dateien", "what comes while it is there is added");
    desk.effects.clear();
    let at = on_name(&desk);
    click(&mut desk, at);
    let Effect::Reveal(files) = &desk.effects[0] else { panic!("{:?}", desk.effects) };
    assert_eq!(files.len(), 3);
}

#[test]
fn what_lies_in_another_folder_gets_a_card_of_its_own() {
    let mut desk = received(&["a.png"]);
    let photo = PathBuf::from(r"C:\Users\person\Pictures\MirrorHand\iPhone 1.png");
    desk.app.arrived(vec![photo.clone()], desk.now);
    desk.wait(0.4);
    assert_eq!(says(&desk), ["iPhone 1.png", "In Bilder"], "the folder that everybody knows, in the person's language");
    let small = || Image::new(Pixels { width: 1, height: 1, data: vec![9; 4] });
    let look = |desk: &Desk| format!("{:?}", sheet(desk, Kind::Arrival).unwrap().look);
    desk.app.pictured(&file("a.png"), small());
    assert!(look(&desk).contains("picture: None"), "a picture that comes late belongs to nothing here");
    desk.app.pictured(&photo, small());
    assert!(look(&desk).contains("picture: Some(1 x 1)"));
}

#[test]
fn it_never_covers_the_card_of_the_symbol() {
    let mut desk = received(&["a.png"]);
    desk.app.symbol(point(3700.0, 2140.0), desk.now);
    desk.wait(0.6);
    let gap = |desk: &Desk| {
        let Some(sheet) = sheet(desk, Kind::Card) else { panic!() };
        let Look::Card(look) = sheet.look else { panic!() };
        look.body.y + sheet.place.y - body(desk).bottom()
    };
    assert_eq!(gap(&desk), 28.0);
    desk.app.press_card(card::Press::Talk, desk.now);
    desk.app.arrival_hover(Some(on_name(&desk)), desk.now);
    desk.wait(0.6);
    assert_eq!(gap(&desk), 28.0, "it goes up when the card grows");
    assert!(body(&desk).y >= 0.0);
    desk.app.close_card(desk.now);
    desk.wait(0.6);
    assert_eq!(2160.0 - 96.0 - body(&desk).bottom(), 62.0, "and down when it goes");
}

#[test]
fn a_name_that_is_too_long_loses_its_middle() {
    let name = format!("{}, zweite Fassung mit Anmerkungen.docx", "Protokoll der Sitzung vom Dezember".repeat(4));
    let desk = received(&[&name]);
    let said = &says(&desk)[0];
    assert!(said.contains('…') && said.starts_with("Protokoll der") && said.ends_with(".docx"), "{said}");
}

#[test]
fn it_speaks_the_language_of_the_person() {
    let mut desk = received(&["a.png"]);
    desk.app.environment(Env { language: Language::English, ..env() }, vec![monitor(0.0, 1920.0, 1080.0, 1.0)], desk.now);
    desk.wait(0.1);
    let names: Vec<_> = desk.app.arrival_buttons(desk.now).into_iter().map(|b| b.1).collect();
    assert_eq!(names, ["Open", "Show in Folder", "Close"]);
    assert_eq!(1920.0 - body(&desk).right(), 21.0, "on the monitor that is left");
}

// ---- Pictures of the iPhone

fn shoot(desk: &mut Desk) {
    for ((scan, code), down) in [(CTRL, true), (SHIFT, true), (S, true), (S, false), (SHIFT, false), (CTRL, false)] {
        desk.key(scan, code, down);
    }
}

#[test]
fn ctrl_shift_s_keeps_what_the_iphone_shows() {
    let mut desk = Desk::ready(1.0);
    let before = desk.look();
    shoot(&mut desk);
    assert!(desk.effects.contains(&Effect::Shoot));
    assert!(!desk.sent().iter().any(|c| matches!(c, Command::Keys { down, .. } if down.contains(&0x16))), "the S stays here");
    assert_ne!(desk.look(), before, "a flash");
    desk.wait(0.6);
    assert_eq!(desk.look(), before);
}

#[test]
fn without_a_picture_there_is_none_to_keep() {
    for status in [Status::Asleep, Status::Interrupted, Status::Waiting] {
        let mut desk = Desk::ready(1.0);
        desk.header(status);
        desk.wait(1.0);
        desk.effects.clear();
        shoot(&mut desk);
        assert!(!desk.effects.contains(&Effect::Shoot), "{status:?}");
    }
}
