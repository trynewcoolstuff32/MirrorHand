// SPDX-License-Identifier: FSL-1.1-MIT
//! The column beside the phone with the conversation with the AI, without any window: where it stands, that no key for
//! it reaches the iPhone, and that it says what the card above the clock says.

use crate::desk::{A, CTRL, Desk, IPHONE, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{Contact, Control, Effect, Kind, View};
use mirrorhand::bar::Button;
use mirrorhand::card::Press as OnCard;
use mirrorhand::chat::Press;
use mirrorhand::control::{Ask, Command, Mode, News, Phase, Refusal, State};
use mirrorhand::geometry::{Point, Rect, point};
use mirrorhand::png::Pixels;
use mirrorhand::render::{self, Options};
use mirrorhand::settings::Settings;
use mirrorhand::words::Language;
use serde_json::{Value, json};

const K: (u16, u16) = (0x25, 0x4B);
const ENTER: (u16, u16) = (0x1C, 0x0D);
const ESC: (u16, u16) = (0x01, 0x1B);
const V: (u16, u16) = (0x2F, 0x56);
const ESCAPE: u16 = 0x1B;

fn done(desk: &mut Desk, errand: Errand, answer: Result<Value, Refusal>) {
    desk.app.word(Word::Done(1, errand, answer), 0, desk.now);
    desk.wait(0.5);
}

fn programs(desk: &mut Desk, ais: &[&str], messages: Value) {
    done(desk, Errand::ChatState, Ok(json!({"ok": true, "ai": ais, "chosen": "", "messages": messages, "now": null})));
}

fn ctrl_k(desk: &mut Desk) {
    desk.key(CTRL.0, CTRL.1, true);
    desk.key(K.0, K.1, true);
    desk.key(K.0, K.1, false);
    desk.key(CTRL.0, CTRL.1, false);
}

/// The column is open and its field has the keyboard.
fn open_on(mut desk: Desk) -> Desk {
    ctrl_k(&mut desk);
    assert!(desk.effects.contains(&Effect::ActivateChat));
    desk.app.chat_focus(true, desk.now);
    programs(&mut desk, &["Claude", "Codex"], json!([]));
    desk.wait(1.0);
    desk.effects.clear();
    desk
}

fn open() -> Desk {
    open_on(Desk::ready(1.0))
}

fn column(desk: &Desk) -> Rect {
    desk.scene().chat.expect("the column is there")
}

fn says(desk: &Desk) -> Vec<String> {
    desk.app.chat_texts(desk.now).into_iter().map(|t| t.0).collect()
}

fn press(desk: &mut Desk, button: Press) {
    let at = desk.button(Control::Chat(button));
    desk.app.chat_contact(Contact::Left, Phase::Down, at, desk.now);
    desk.wait(0.05);
    desk.app.chat_contact(Contact::Left, Phase::Up, at, desk.now);
    desk.wait(0.6);
}

fn overlaps(a: Rect, b: Rect) -> bool {
    a.x < b.right() && b.x < a.right() && a.y < b.bottom() && b.y < a.bottom()
}

// ---- Keyboard

#[test]
fn no_key_reaches_the_iphone_while_the_field_has_the_keyboard() {
    let mut desk = open();
    for (scan, code) in [A, ENTER, ESC, CTRL, V, K] {
        desk.key(scan, code, true);
    }
    desk.app.character(u16::from(b'a'), false, desk.now);
    for (scan, code) in [A, ENTER, ESC, CTRL, V, K] {
        desk.key(scan, code, false);
    }
    assert_eq!(desk.sent(), []);
    assert!(!desk.effects.contains(&Effect::Paste));
    assert!(desk.app.chat_is_open(), "Ctrl+K in that window was not one for the phone");
}

#[test]
fn what_is_held_on_the_iphone_is_let_go_when_the_field_takes_the_keyboard() {
    let mut desk = open();
    desk.app.chat_key(ESCAPE, false, desk.now);
    desk.app.focus(true, desk.now);
    desk.key(A.0, A.1, true);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![4] }]);
    desk.app.chat_focus(true, desk.now);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![] }]);
}

#[test]
fn esc_in_the_field_and_a_click_on_the_picture_give_the_keyboard_back_to_the_iphone() {
    let mut desk = open();
    desk.app.chat_key(ESCAPE, false, desk.now);
    desk.collect();
    assert_eq!(std::mem::take(&mut desk.effects), [Effect::Activate]);
    assert!(desk.app.chat_is_open());
    desk.app.focus(true, desk.now);
    desk.key(A.0, A.1, true);
    desk.key(A.0, A.1, false);
    assert_eq!(desk.sent().len(), 2);

    desk.app.chat_focus(true, desk.now);
    desk.effects.clear();
    let at = desk.on(0.5, 0.5);
    desk.click(Contact::Left, at);
    assert!(desk.effects.contains(&Effect::Activate), "{:?}", desk.effects);
    desk.app.focus(true, desk.now);
    desk.effects.clear();
    desk.key(A.0, A.1, true);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![4] }]);
}

#[test]
fn ctrl_k_and_the_bubble_in_the_bar_open_and_close_it_and_never_reach_the_iphone() {
    let mut desk = open();
    desk.app.chat_key(ESCAPE, false, desk.now);
    desk.app.focus(true, desk.now);
    desk.effects.clear();
    ctrl_k(&mut desk);
    desk.wait(0.5);
    assert!(!desk.app.chat_is_open() && desk.scene().chat.is_none());
    let sent = desk.sent();
    assert!(sent.iter().all(|c| !matches!(c, Command::Keys { down, .. } if !down.is_empty())), "{sent:?}");

    desk.point_at_bar();
    let at = desk.button(Control::Bar(Button::Chat));
    desk.click(Contact::Left, at);
    desk.wait(0.5);
    assert!(desk.app.chat_is_open() && desk.scene().chat.is_some());
    press(&mut desk, Press::Close);
    assert!(!desk.app.chat_is_open() && desk.scene().chat.is_none());
}

// ---- Where it stands

#[test]
fn it_stands_beside_the_phone_which_keeps_its_size_and_steps_back_afterwards() {
    for scale in [1.0, 1.5, 2.0] {
        let mut desk = Desk::ready(scale);
        let before = desk.picture();
        desk = open_on(desk);
        let (phone, column) = (desk.picture(), column(&desk));
        assert_eq!((phone.w, phone.h, phone.y), (before.w, before.h, before.y));
        assert!(column.x >= phone.right() + 30.0 * scale, "the orange frame stays free: {column:?} {phone:?}");
        assert!(column.right() <= 3840.0);
        desk.app.toggle_chat(desk.now);
        desk.wait(1.0);
        assert_eq!(desk.picture(), before);
    }
}

#[test]
fn a_phone_at_the_right_edge_steps_to_the_left_and_the_next_start_begins_where_it_was() {
    let settings = Settings { place: Some((3600.0, 1000.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    let before = desk.picture();
    let mut desk = open_on(desk);
    let (phone, side) = (desk.picture(), column(&desk));
    assert!(phone.x < before.x && side.x > phone.right() && side.right() <= 3840.0, "{phone:?} {side:?}");
    desk.app.toggle_chat(desk.now);
    desk.collect();
    let saved = desk.effects.iter().rev().find_map(|e| if let Effect::Save(s) = e { Some(s.clone()) } else { None }).unwrap();
    assert!(!saved.chat);
    assert!((saved.place.unwrap().0 - before.center().x).abs() <= 1.0);
    desk.wait(1.0);
    assert_eq!(desk.picture(), before);
}

#[test]
fn beside_a_large_phone_on_a_narrow_monitor_it_lies_over_it_and_steps_aside_for_a_question() {
    let mut desk = Desk::with(Settings { size: 4.0, place: Some((700.0, 1300.0)), ..Default::default() }, vec![monitor(0.0, 1200.0, 2600.0, 1.0)]);
    desk.connect(IPHONE);
    let before = desk.picture();
    let mut desk = open_on(desk);
    let side = column(&desk);
    assert_eq!(desk.picture(), before);
    assert!(overlaps(side, before) && side.right() <= 1200.0, "{side:?} {before:?}");
    let ask = Ask { id: json!(1), text: "Senden?".into(), ..Default::default() };
    desk.effects.clear();
    desk.state(State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) });
    desk.wait(0.5);
    assert!(desk.scene().chat.is_none(), "the question in the drawer is not hidden");
    assert!(!desk.effects.contains(&Effect::Activate), "the keyboard does not go to the iPhone by itself");
    // Windows hands the keyboard on when the field goes, and the person types on.
    desk.app.chat_focus(false, desk.now);
    desk.app.focus(true, desk.now);
    desk.sent();
    desk.effects.clear();
    let types = |desk: &mut Desk| {
        for (scan, code) in [ENTER, ESC, CTRL, V, A] {
            desk.key(scan, code, true);
        }
        desk.app.character(u16::from(b'a'), false, desk.now);
        for (scan, code) in [ENTER, ESC, CTRL, V, A] {
            desk.key(scan, code, false);
        }
    };
    types(&mut desk);
    desk.app.chat_key(ESCAPE, false, desk.now);
    desk.collect();
    assert_eq!(desk.sent(), []);
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Paste | Effect::Activate | Effect::Ask(..))), "{:?}", desk.effects);
    desk.state(state(Mode::Ready));
    desk.wait(0.5);
    assert!(desk.scene().chat.is_some());
    types(&mut desk);
    assert_eq!(desk.sent(), [], "also when the column is back");
    let at = desk.on(0.1, 0.5);
    desk.click(Contact::Left, at);
    desk.sent();
    desk.key(A.0, A.1, true);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![4] }]);
}

#[test]
fn it_stays_open_at_the_next_start_and_asks_what_was_said() {
    let settings = Settings { chat: true, ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.app.show(desk.now);
    desk.app.focus(true, desk.now);
    desk.header(mirrorhand::frames::Status::Running);
    desk.app.picture(IPHONE, desk.now);
    desk.app.news(News::State(state(Mode::Ready)), desk.now);
    desk.wait(1.0);
    assert!(desk.scene().chat.is_some());
    assert!(!desk.effects.contains(&Effect::ActivateChat), "the keys are for the iPhone at the start");
    assert!(desk.errands().contains(&Errand::ChatState));
    // The service was not there yet.
    done(&mut desk, Errand::ChatState, Err(Refusal::new("NO_ANSWER", "")));
    desk.wait(5.0);
    assert!(desk.errands().contains(&Errand::ChatState));
}

// ---- One conversation

#[test]
fn what_is_written_in_one_place_stands_in_the_other() {
    let mut desk = open();
    desk.app.typed_beside("Stell den Wecker".into(), 1, desk.now);
    desk.collect();
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Copy(..))), "there is no other field yet");
    desk.app.symbol(Point { x: 3700.0, y: 2140.0 }, desk.now);
    desk.app.corner_focus(true, desk.now);
    desk.wait(0.5);
    desk.app.press_card(OnCard::Talk, desk.now);
    programs(&mut desk, &["Claude", "Codex"], json!([]));
    desk.wait(0.5);
    assert_eq!(desk.app.draft(), "Stell den Wecker");
    desk.effects.clear();
    desk.app.typed("Stell den Wecker auf 7".into(), 1, desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::Copy(View::Chat, "Stell den Wecker auf 7".into())));
    desk.app.typed_beside("Stell den Wecker auf 8".into(), 1, desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::Copy(View::Card, "Stell den Wecker auf 8".into())));
    desk.effects.clear();
    // The field that was written into tells what it has now.
    desk.app.typed("Stell den Wecker auf 8".into(), 1, desk.now);
    desk.collect();
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Copy(..))));

    desk.app.submit(desk.now);
    desk.wait(0.5);
    let card: Vec<String> = desk.app.corner_texts(desk.now).into_iter().map(|t| t.0).collect();
    assert!(card.iter().any(|t| t == "Stell den Wecker auf 8"), "{card:?}");
    assert!(says(&desk).iter().any(|t| t == "Stell den Wecker auf 8"), "{:?}", says(&desk));
    desk.app.word(Word::Event("chat".into(), json!({"state": "done", "ai": "Claude", "text": "Er klingelt um 8."})), 0, desk.now);
    desk.wait(0.5);
    let card: Vec<String> = desk.app.corner_texts(desk.now).into_iter().map(|t| t.0).collect();
    assert!(card.iter().any(|t| t == "Er klingelt um 8.") && says(&desk).iter().any(|t| t == "Er klingelt um 8."));
}

#[test]
fn all_of_the_conversation_is_there_and_a_new_one_forgets_it() {
    let mut desk = open();
    let messages = json!([{"who": "you", "text": "erste Frage"}, {"who": "ai", "text": "erste Antwort"}, {"who": "you", "text": "zweite Frage"}]);
    programs(&mut desk, &["Claude"], messages);
    assert_eq!(says(&desk)[1..], ["erste Frage", "erste Antwort", "zweite Frage"]);
    desk.app.typed_beside("dritte".into(), 1, desk.now);
    press(&mut desk, Press::Send);
    desk.app.word(Word::Event("chat".into(), json!({"state": "done", "ai": "Claude", "text": "dritte Antwort"})), 0, desk.now);
    desk.wait(0.5);
    assert_eq!(says(&desk)[1..], ["erste Frage", "erste Antwort", "zweite Frage", "dritte", "dritte Antwort"]);
    desk.effects.clear();
    press(&mut desk, Press::New);
    assert!(desk.effects.iter().any(|e| matches!(e, Effect::Ask(_, Errand::ChatNew))));
    assert_eq!(says(&desk)[1..], ["Der KI schreiben"]);
}

#[test]
fn it_shows_the_step_stops_it_and_leads_to_the_settings_after_a_problem() {
    let mut desk = open();
    press(&mut desk, Press::Program);
    assert!(says(&desk).contains(&"Codex".to_owned()));
    desk.app.typed_beside("Mach es dunkel".into(), 1, desk.now);
    desk.app.submit(desk.now);
    desk.wait(0.2);
    let chat = json!({"state": "working", "ai": "Codex", "text": "", "step": "tap", "what": "Display"});
    desk.app.word(Word::Event("chat".into(), chat), 0, desk.now);
    desk.wait(0.5);
    assert!(says(&desk).iter().any(|t| t.starts_with("Codex tippt auf")), "{:?}", says(&desk));
    assert!(!desk.has(Control::Chat(Press::Send)));
    press(&mut desk, Press::Stop);
    assert!(desk.effects.iter().any(|e| matches!(e, Effect::Ask(_, Errand::ChatStop))));
    let chat = json!({"state": "failed", "ai": "Codex", "text": "", "code": "AI_SIGNED_OUT"});
    desk.app.word(Word::Event("chat".into(), chat), 0, desk.now);
    desk.wait(0.5);
    assert!(says(&desk).contains(&"Codex ist nicht angemeldet.".to_owned()), "{:?}", says(&desk));
    press(&mut desk, Press::Settings);
    assert!(desk.effects.contains(&Effect::Main(mirrorhand::home::Page::Settings)));
}

#[test]
fn without_a_program_there_is_no_field() {
    let mut desk = open();
    programs(&mut desk, &[], json!([]));
    assert!(desk.has(Control::Chat(Press::Settings)) && !desk.has(Control::Chat(Press::Send)));
    assert!(desk.app.writing_beside(desk.now).is_none());
}

#[test]
fn a_long_answer_shows_its_end_and_scrolls_back() {
    let mut desk = open();
    desk.app.typed_beside("Erzähl".into(), 1, desk.now);
    desk.app.submit(desk.now);
    let long = "Das habe ich gefunden. ".repeat(200);
    desk.app.word(Word::Event("chat".into(), json!({"state": "done", "ai": "Claude", "text": long})), 0, desk.now);
    desk.wait(1.0);
    let answer = |desk: &Desk| desk.app.chat_texts(desk.now).into_iter().find(|t| t.0.starts_with("Das habe")).unwrap().1;
    let side = column(&desk);
    let at_end = answer(&desk);
    assert!(at_end.y < side.y && at_end.bottom() <= side.bottom(), "{at_end:?} {side:?}");
    desk.app.chat_wheel(2.0, desk.now);
    desk.wait(1.0);
    assert!(answer(&desk).y > at_end.y + 100.0);
    desk.app.chat_wheel(-100.0, desk.now);
    desk.wait(1.0);
    assert_eq!(answer(&desk), at_end);
}

#[test]
fn it_goes_with_the_phone_and_its_shadow_with_it() {
    let mut desk = open();
    let there = |desk: &Desk| desk.app.sheets(desk.now).iter().any(|s| s.kind == Kind::Chat);
    let shadow_covers = |desk: &Desk, at: Rect| {
        let all = desk.scene().shadow;
        all.x < at.x && all.y < at.y && all.right() > at.right() && all.bottom() > at.bottom()
    };
    let side = column(&desk);
    assert!(there(&desk) && shadow_covers(&desk, side), "{:?} {side:?}", desk.scene().shadow);
    desk.app.hide(desk.now);
    desk.wait(1.0);
    assert!(!there(&desk) && desk.scene().chat.is_none());
    assert!(desk.app.writing_beside(desk.now).is_none() && desk.app.chat_buttons(desk.now).is_empty());
    desk.app.show(desk.now);
    desk.wait(1.0);
    assert!(there(&desk), "it is still open");
    assert_eq!(column(&desk), side);
}

#[test]
fn a_bare_k_on_the_column_does_not_close_it() {
    let mut desk = open();
    programs(&mut desk, &[], json!([]));
    desk.app.chat_key(u16::from(b'K'), false, desk.now);
    assert!(desk.app.chat_is_open());
    desk.app.chat_key(u16::from(b'K'), true, desk.now);
    assert!(!desk.app.chat_is_open());
}

#[test]
fn the_key_that_hides_the_window_does_so_also_from_the_field() {
    let mut desk = open();
    desk.app.focus(false, desk.now);
    desk.app.toggle(desk.now);
    desk.wait(1.0);
    assert!(desk.app.hidden() && !desk.effects.contains(&Effect::Activate), "{:?}", desk.effects);
    desk.app.toggle(desk.now);
    desk.wait(1.0);
    desk.app.focus(true, desk.now);
    desk.sent();
    desk.key(A.0, A.1, true);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![4] }]);
}

#[test]
fn what_another_program_has_said_meanwhile_is_there_when_it_asks_again() {
    let mut desk = open();
    let mine = json!([{"who": "you", "text": "erste"}, {"who": "ai", "text": "Antwort"}]);
    programs(&mut desk, &["Claude"], mine);
    let both = json!([{"who": "you", "text": "erste"}, {"who": "ai", "text": "Antwort"},
        {"who": "you", "text": "von anderswo"}, {"who": "ai", "text": "auch beantwortet"}]);
    programs(&mut desk, &["Claude"], both);
    assert_eq!(says(&desk)[1..], ["erste", "Antwort", "von anderswo", "auch beantwortet"]);
}

#[test]
fn a_larger_phone_keeps_the_column_on_its_side() {
    let settings = Settings { place: Some((3600.0, 1000.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    let before = desk.picture();
    let mut desk = open_on(desk);
    desk.app.chat_key(ESCAPE, false, desk.now);
    let small = desk.picture();
    desk.point_at_bar();
    let at = desk.button(Control::Bar(Button::Large));
    desk.click(Contact::Left, at);
    desk.wait(1.0);
    let (phone, side) = (desk.picture(), column(&desk));
    assert!(phone.h > small.h && side.x >= phone.right() + 30.0, "{phone:?} {side:?}");
    desk.point_at_bar();
    let at = desk.button(Control::Bar(Button::Large));
    desk.click(Contact::Left, at);
    desk.wait(1.0);
    assert_eq!(desk.picture(), small);
    desk.app.toggle_chat(desk.now);
    desk.wait(1.0);
    assert_eq!(desk.picture(), before);
}

// ---- How it looks

/// Red, green and blue.
fn colour(pixels: &Pixels, x: u32, y: u32) -> [u8; 3] {
    let i = ((y * pixels.width + x) * 4) as usize;
    [pixels.data[i + 2], pixels.data[i + 1], pixels.data[i]]
}

fn count(pixels: &Pixels, fits: impl Fn([u8; 3]) -> bool) -> usize {
    (0..pixels.height).flat_map(|y| (0..pixels.width).map(move |x| (x, y))).filter(|(x, y)| fits(colour(pixels, *x, *y))).count()
}

fn picture(scene: &str, dark: bool) -> Pixels {
    let options = Options { scale: 1.0, size: 1.0, dark, language: Language::German, picture: None, desk: None };
    render::render(scene, &options).unwrap()
}

/// The blue of the person's words and of the send button, and the orange of the frame while an AI works.
fn blue(c: [u8; 3]) -> bool {
    c[2] > 200 && c[0] < 80 && c[2] - c[0] > 150
}

fn orange(c: [u8; 3]) -> bool {
    c[0] > 200 && (80..180).contains(&c[1]) && c[2] < 110
}

#[test]
fn the_column_is_drawn_in_light_and_dark_and_leaves_the_orange_frame_free() {
    for dark in [false, true] {
        let empty = picture("phone-chat", dark);
        let answer = picture("phone-chat-answer", dark);
        let none = picture("phone-chat-none", dark);
        assert_ne!(empty.data, answer.data);
        assert_ne!(empty.data, none.data);
        assert!(count(&answer, blue) > count(&empty, blue) + 2000, "the person's words stand in blue bubbles");
        let works = picture("phone-chat-works", dark);
        assert!(count(&works, orange) > 1000, "{}", count(&works, orange));
    }
    let light = picture("phone-chat", false);
    assert_ne!(light.data, picture("phone-chat", true).data);
}

// ---- The keys come back when the person says so

/// Somebody was writing when a question came over the column, and the question has gone again.
fn cut_off_by_a_question() -> Desk {
    let settings = Settings { size: 4.0, place: Some((700.0, 1300.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 1200.0, 2600.0, 1.0)]);
    desk.connect(IPHONE);
    let mut desk = open_on(desk);
    let ask = Ask { id: json!(1), text: "Senden?".into(), ..Default::default() };
    desk.state(State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) });
    desk.wait(0.5);
    desk.state(state(Mode::Ready));
    desk.wait(0.5);
    desk.app.focus(true, desk.now);
    desk.sent();
    desk
}

fn reaches_the_iphone(desk: &mut Desk) -> bool {
    desk.app.focus(true, desk.now);
    desk.sent();
    desk.key(A.0, A.1, true);
    let sent = desk.sent();
    desk.key(A.0, A.1, false);
    sent == [Command::Keys { mods: 0, down: vec![4] }]
}

#[test]
fn esc_in_the_field_ends_the_wait_after_a_question() {
    let mut desk = cut_off_by_a_question();
    assert!(!reaches_the_iphone(&mut desk));
    desk.app.chat_focus(true, desk.now);
    desk.app.chat_key(ESCAPE, false, desk.now);
    assert!(reaches_the_iphone(&mut desk));
}

#[test]
fn closing_the_column_ends_the_wait_after_a_question() {
    let mut desk = cut_off_by_a_question();
    press(&mut desk, Press::Close);
    assert!(reaches_the_iphone(&mut desk));
}

// ---- Other shapes of the phone

/// A phone at the right edge, which has stepped aside for the column. Also where it was before.
fn stepped() -> (Desk, Rect) {
    let settings = Settings { place: Some((3600.0, 1000.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    let before = desk.picture();
    let mut desk = open_on(desk);
    desk.app.chat_key(ESCAPE, false, desk.now);
    desk.app.focus(true, desk.now);
    (desk, before)
}

fn beside_it(desk: &Desk) -> bool {
    let (phone, side) = (desk.picture(), column(desk));
    side.x >= phone.right() + 30.0 && side.right() <= 3840.0
}

#[test]
fn a_phone_on_its_side_makes_room_again_and_goes_back_afterwards() {
    // Where the same turns leave a phone that has never had a chat beside it.
    let settings = Settings { place: Some((3600.0, 1000.0)), ..Default::default() };
    let mut alone = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    alone.connect(IPHONE);
    for size in [(IPHONE.1, IPHONE.0), IPHONE] {
        alone.app.picture(size, alone.now);
        alone.wait(1.5);
    }
    let (mut desk, _) = stepped();
    desk.app.picture((IPHONE.1, IPHONE.0), desk.now);
    desk.wait(1.5);
    assert!(beside_it(&desk), "{:?} {:?}", desk.picture(), column(&desk));
    desk.app.picture(IPHONE, desk.now);
    desk.wait(1.5);
    assert!(beside_it(&desk));
    desk.app.toggle_chat(desk.now);
    desk.wait(1.0);
    assert_eq!(desk.picture(), alone.picture());
}

#[test]
fn pulling_a_corner_keeps_the_column_beside_the_phone_and_closing_steps_back() {
    let (mut desk, _) = stepped();
    let phone = desk.picture();
    let corner = point(phone.right() + 8.0, phone.bottom() + 8.0);
    desk.swipe(Contact::Left, corner, corner + point(150.0, 320.0));
    desk.wait(1.0);
    let larger = desk.picture();
    assert!(larger.w > phone.w + 50.0 && beside_it(&desk), "{larger:?} {:?}", column(&desk));
    desk.app.toggle_chat(desk.now);
    desk.wait(1.0);
    assert!(desk.picture().x > larger.x + 50.0, "{:?} {larger:?}", desk.picture());
}

#[test]
fn a_phone_that_was_turned_while_it_was_small_makes_room_when_it_is_large_again() {
    let (mut desk, _) = stepped();
    desk.app.set_small(true, desk.now);
    desk.wait(1.0);
    desk.app.picture((IPHONE.1, IPHONE.0), desk.now);
    desk.wait(1.0);
    desk.app.set_small(false, desk.now);
    desk.wait(1.5);
    assert!(beside_it(&desk), "{:?} {:?}", desk.picture(), column(&desk));
}
