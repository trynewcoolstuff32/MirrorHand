// SPDX-License-Identifier: FSL-1.1-MIT
//! The card above the clock, the menu of its symbol and the line to the AI, without any window.

use crate::desk::{Desk, env, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{Cause, Choice, Contact, Control, Effect, Env, Kind, Look, Sheet};
use mirrorhand::card::Press;
use mirrorhand::control::{Answer, Ask, Command, Mode, News, Phase, Refusal, State};
use mirrorhand::frames::Status;
use mirrorhand::geometry::{Point, Rect, point};
use mirrorhand::home::Page;
use mirrorhand::island::Press as Pressed;
use mirrorhand::settings::Settings;
use mirrorhand::theme::{ASKING, LOST, READY};
use serde_json::{Value, json};

const CLOCK: Point = Point { x: 3700.0, y: 2140.0 };
const ESCAPE: u16 = 0x1B;
const ENTER: u16 = 0x0D;
const TAB: u16 = 0x09;

fn sheet(desk: &Desk, kind: Kind) -> Option<Sheet> {
    desk.app.sheets(desk.now).into_iter().find(|s| s.kind == kind)
}

/// The card on the desktop.
fn body(desk: &Desk) -> Rect {
    let sheet = sheet(desk, Kind::Card).expect("the card is there");
    let Look::Card(look) = sheet.look else { panic!() };
    look.body.moved(point(sheet.place.x, sheet.place.y))
}

fn says(desk: &Desk) -> Vec<String> {
    desk.app.corner_texts(desk.now).into_iter().map(|t| t.0).collect()
}

fn presses(desk: &Desk) -> Vec<(Press, String)> {
    desk.app.corner_buttons(desk.now).into_iter().map(|b| (b.0, b.1)).collect()
}

fn click(desk: &mut Desk, contact: Contact, at: Point) {
    desk.app.corner_contact(contact, Phase::Down, at, desk.now);
    desk.wait(0.05);
    desk.app.corner_contact(contact, Phase::Up, at, desk.now);
    desk.collect();
}

fn press(desk: &mut Desk, button: Press) {
    let at = desk.button(Control::Card(button));
    click(desk, Contact::Left, at);
}

/// The card without the phone, opened by a click on the symbol.
fn open() -> Desk {
    let mut desk = Desk::ready(2.0);
    desk.app.hide(desk.now);
    desk.wait(0.5);
    desk.app.symbol(CLOCK, desk.now);
    desk.app.corner_focus(true, desk.now);
    desk.wait(0.5);
    desk.effects.clear();
    desk
}

/// The service answers.
fn done(desk: &mut Desk, errand: Errand, answer: Answer) {
    desk.app.word(Word::Done(1, errand, answer), 0, desk.now);
}

fn programs(desk: &mut Desk, ais: &[&str]) {
    let answer = json!({"ok": true, "ai": ais, "chosen": "", "messages": [], "now": null});
    done(desk, Errand::ChatState, Ok(answer));
}

/// The card with its text field.
fn chat(ais: &[&str]) -> Desk {
    let mut desk = open();
    press(&mut desk, Press::Talk);
    programs(&mut desk, ais);
    desk.wait(1.0);
    desk.effects.clear();
    desk
}

fn news(desk: &mut Desk, stage: &str, text: &str, step: &str) {
    let chat = json!({"state": stage, "ai": "Claude", "text": text, "step": step});
    desk.app.word(Word::Event("chat".into(), chat), 0, desk.now);
    desk.wait(0.4);
}

fn works() -> State {
    State { who: "Codex".into(), ..state(Mode::Ai) }
}

fn question(id: u32) -> State {
    let ask = Ask { id: json!(id), text: "Nachricht an Mia senden?".into(), yes: "Senden".into(), no: "No".into(), area: None };
    State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) }
}

// ---- When it is there

#[test]
fn a_click_on_the_symbol_opens_it_above_the_clock_and_the_next_one_closes_it() {
    for scale in [1.0, 1.5, 2.0] {
        let mut desk = Desk::ready(scale);
        assert!(sheet(&desk, Kind::Card).is_none() && sheet(&desk, Kind::Floor).is_none());
        desk.app.symbol(CLOCK, desk.now);
        desk.collect();
        assert!(desk.effects.contains(&Effect::ActivateCard));
        desk.wait(0.5);
        let body = body(&desk);
        assert_eq!((body.w, body.h), ((387.0 * scale).round(), (266.0 * scale).round()));
        let work = 2160.0 - 48.0 * scale;
        assert!((3840.0 - 21.0 * scale - body.right()).abs() <= 1.0 && (work - 31.0 * scale - body.bottom()).abs() <= 1.0);
        desk.app.symbol(CLOCK, desk.now);
        assert!(sheet(&desk, Kind::Card).is_some(), "it fades");
        desk.wait(0.3);
        assert!(sheet(&desk, Kind::Card).is_none() && sheet(&desk, Kind::Floor).is_none());
    }
}

#[test]
fn it_leaves_with_the_keyboard_and_the_click_that_took_it_does_not_bring_it_back() {
    let mut desk = open();
    // Somebody clicks on the symbol to close it: first the taskbar gets the keyboard, then the click arrives.
    desk.app.corner_focus(false, desk.now);
    desk.wait(0.08);
    desk.app.symbol(CLOCK, desk.now);
    desk.wait(0.5);
    assert!(!desk.app.card_is_open());
    desk.wait(0.5);
    desk.app.symbol(CLOCK, desk.now);
    assert!(desk.app.card_is_open(), "a new click does");
}

#[test]
fn clicks_beside_the_card_reach_what_lies_behind() {
    let mut desk = open();
    let covers = |desk: &Desk| {
        let sheet = sheet(desk, Kind::Card).unwrap();
        (sheet.place, sheet.area.unwrap().moved(point(sheet.place.x, sheet.place.y)))
    };
    let (window, area) = covers(&desk);
    assert_eq!(area, body(&desk));
    assert!(window.h > area.h * 2.0, "the window has room to grow");
    press(&mut desk, Press::Talk);
    for _ in 0..40 {
        desk.wait(0.01);
        let (place, area) = covers(&desk);
        let card = body(&desk);
        assert_eq!(place, window, "only what is drawn on it moves");
        assert!(area.y <= card.y && area.bottom() >= card.bottom() && place.contains(point(card.x, card.y)));
    }
    desk.wait(1.0);
    assert_eq!(covers(&desk).1, body(&desk));
    press(&mut desk, Press::Talk);
    desk.wait(0.1);
    assert!(covers(&desk).1.y <= body(&desk).y);
    desk.wait(1.0);
    assert_eq!(covers(&desk).1, area, "as small as before");
}

#[test]
fn a_question_that_nobody_would_see_brings_it_and_the_answer_sends_it_away() {
    let mut desk = Desk::ready(1.0);
    desk.app.hide(desk.now);
    desk.wait(0.5);
    desk.effects.clear();
    desk.state(question(1));
    assert!(desk.app.card_is_open());
    assert!(!desk.effects.contains(&Effect::ActivateCard), "whoever types goes on typing");
    assert_eq!(says(&desk)[1..], ["Test iPhone", "Verbunden", "Claude fragt", "Nachricht an Mia senden?"]);
    desk.app.corner_focus(false, desk.now);
    assert!(desk.app.card_is_open(), "it never had the keyboard");
    assert_eq!(presses(&desk)[2..], [(Press::Yes, "Senden".into()), (Press::No, "Ablehnen".into())]);
    press(&mut desk, Press::Yes);
    assert_eq!(desk.sent(), [Command::Answer { id: json!(1), yes: true }]);
    desk.wait(0.5);
    assert!(!desk.app.card_is_open());
    // Whoever closes it does not want to see the same question again, but the next one.
    desk.state(state(Mode::Ready));
    desk.state(question(2));
    desk.app.corner_key(ESCAPE, false, desk.now);
    desk.wait(3.0);
    assert!(!desk.app.card_is_open());
    desk.state(question(3));
    assert!(desk.app.card_is_open());
    press(&mut desk, Press::No);
    assert_eq!(desk.sent(), [Command::Answer { id: json!(3), yes: false }]);
}

#[test]
fn a_question_on_a_visible_phone_does_not_bring_it() {
    let mut desk = Desk::ready(1.0);
    desk.state(question(1));
    assert!(!desk.app.card_is_open());
}

/// The person has taken over and an AI waits.
fn waits() -> State {
    State { paused: true, who: "Claude".into(), ..state(Mode::Human) }
}

#[test]
fn whoever_has_taken_over_can_let_the_ai_go_on_although_the_phone_is_hidden() {
    // Hidden by the person, minimized by Windows, or so small that nothing can be read in it.
    let ways: [fn(&mut Desk); 3] = [|d| d.app.hide(d.now), |d| d.app.vanish(d.now), |d| d.app.set_small(true, d.now)];
    for (i, hide) in ways.into_iter().enumerate() {
        // Before or after the AI was stopped.
        for early in [true, false] {
            let mut desk = Desk::ready(1.0);
            if early {
                hide(&mut desk);
                desk.wait(0.5);
            }
            desk.effects.clear();
            desk.state(waits());
            if !early {
                assert!(!desk.app.card_is_open(), "the island says it");
                assert!(desk.has(Control::Island(Pressed::Resume)));
                hide(&mut desk);
                desk.wait(0.5);
            }
            assert!(desk.app.card_is_open() && desk.app.uncalled() == Some(&Cause::Waits), "way {i}, early {early}");
            assert!(!desk.effects.contains(&Effect::ActivateCard), "whoever types goes on typing");
            assert_eq!(says(&desk)[1..4], ["Test iPhone", "Verbunden", "Du steuerst"]);
            desk.app.corner_focus(false, desk.now);
            desk.wait(60.0);
            assert!(desk.app.card_is_open(), "it stays as long as somebody waits");
            press(&mut desk, Press::Resume);
            assert!(desk.sent().contains(&Command::Resume));
            desk.state(state(Mode::Ready));
            assert!(!desk.app.card_is_open());
        }
    }
}

#[test]
fn the_way_back_for_the_ai_is_there_in_every_state_of_the_iphone() {
    for status in [Status::Waiting, Status::Connecting, Status::Interrupted, Status::Asleep, Status::Missing] {
        let mut desk = Desk::ready(1.0);
        desk.state(waits());
        desk.header(status);
        desk.wait(1.0);
        // The island tells people first that the picture stands still.
        assert_eq!(desk.has(Control::Island(Pressed::Resume)), status != Status::Interrupted, "{status:?}");
        desk.point_at_bar();
        let more = desk.button(Control::Bar(mirrorhand::bar::Button::More));
        desk.click(Contact::Left, more);
        desk.wait(0.3);
        assert!(desk.has(Control::Menu(Choice::Pause)), "{status:?}");
        desk.app.choose(Choice::Pause, desk.now);
        assert_eq!(desk.sent(), [Command::Resume]);
        desk.app.hide(desk.now);
        desk.wait(0.5);
        assert!(presses(&desk).contains(&(Press::Resume, "Fortsetzen".into())), "{status:?}");
        press(&mut desk, Press::Resume);
        assert!(desk.sent().contains(&Command::Resume), "{status:?}");
    }
}

#[test]
fn a_card_for_a_waiting_ai_goes_with_the_phone_there_and_whoever_closes_it_has_peace() {
    let mut desk = Desk::ready(1.0);
    desk.app.hide(desk.now);
    desk.state(waits());
    assert_eq!(desk.app.badge(desk.now).dot, Some(ASKING), "also the symbol says that somebody waits");
    desk.app.show(desk.now);
    desk.wait(0.5);
    assert!(!desk.app.card_is_open(), "the phone says it now");
    desk.app.hide(desk.now);
    desk.wait(0.5);
    assert!(desk.app.card_is_open(), "and now it does not any more");
    desk.app.corner_key(ESCAPE, false, desk.now);
    desk.wait(30.0);
    assert!(!desk.app.card_is_open());
    // The symbol brings it back.
    desk.app.symbol(CLOCK, desk.now);
    desk.wait(0.5);
    assert!(presses(&desk).contains(&(Press::Resume, "Fortsetzen".into())));
}

#[test]
fn a_pause_for_which_nobody_waits_brings_no_card() {
    let nobody = State { paused: true, ..state(Mode::Human) };
    // The Bluetooth part says so when the iPhone is away: that may last for the whole evening.
    let away = State { mode: Mode::Offline, bluetooth: false, ..waits() };
    for quiet in [nobody, away] {
        let mut desk = Desk::ready(1.0);
        desk.app.hide(desk.now);
        desk.state(quiet);
        desk.wait(5.0);
        assert!(!desk.app.card_is_open());
        desk.app.symbol(CLOCK, desk.now);
        desk.wait(0.5);
        press(&mut desk, Press::Resume);
        assert!(desk.sent().contains(&Command::Resume));
    }
}

#[test]
fn it_follows_when_its_monitor_goes_and_fits_on_a_small_one() {
    let mut desk = chat(&["Claude"]);
    desk.app.typed("eins\nzwei\ndrei\nvier\nfünf".into(), 5, desk.now);
    news(&mut desk, "done", &"Ein langer Satz, der viel Platz braucht. ".repeat(30), "");
    desk.app.environment(env(), vec![monitor(0.0, 1366.0, 768.0, 1.25)], desk.now);
    desk.wait(1.0);
    let body = body(&desk);
    assert!(body.y > 0.0 && body.x > 0.0 && body.right() < 1366.0 && body.bottom() < 768.0 - 60.0, "{body:?}");
    let window = sheet(&desk, Kind::Card).unwrap().place;
    assert!(window.y <= body.y);
}

// ---- What it says

#[test]
fn it_says_which_iphone_is_connected_and_who_works_with_it() {
    let mut desk = open();
    let nobody = ["MirrorHand", "Test iPhone", "Verbunden", "Keine KI aktiv"];
    assert_eq!(says(&desk), nobody);
    let two = |first: Press, name: &str| [(first, name.to_owned()), (Press::Disconnect, "Trennen".to_owned())];
    assert_eq!(presses(&desk)[2..], two(Press::Pause, "Pause"));
    desk.state(works());
    assert_eq!(says(&desk)[3], "Codex aktiv");
    desk.state(State { paused: true, ..state(Mode::Human) });
    assert_eq!(says(&desk)[3], "Du steuerst");
    assert_eq!(presses(&desk)[2..], two(Press::Resume, "Fortsetzen"));
    desk.state(state(Mode::Ready));
    for (status, text) in [(Status::Interrupted, "Verbindung unterbrochen"), (Status::Asleep, "iPhone ist gesperrt")] {
        desk.header(status);
        desk.wait(0.4);
        assert_eq!(says(&desk)[2], text);
        assert_eq!(presses(&desk).len(), 4);
    }
    for (status, text) in [(Status::Waiting, "Nicht verbunden"), (Status::Connecting, "Verbindet …"), (Status::Missing, "Empfänger startet")] {
        desk.header(status);
        desk.wait(0.4);
        assert_eq!(says(&desk)[2..], [text, "Keine KI aktiv"]);
        assert_eq!(presses(&desk)[2..], [(Press::Connect, "iPhone verbinden".to_owned())]);
    }
}

#[test]
fn what_mirrorhand_does_itself_is_no_ai_at_work() {
    let carries = || State { who: "MirrorHand".into(), step: "open".into(), what: "Safari".into(), ..state(Mode::Ai) };
    let mut phone = Desk::ready(1.0);
    phone.state(carries());
    assert!(!phone.look().contains("Works"), "{}", phone.look());
    let mut desk = open();
    desk.state(carries());
    assert_eq!(says(&desk)[3], "Keine KI aktiv");
    desk.state(State { who: "MirrorHand".into(), paused: true, ..state(Mode::Human) });
    assert_eq!(says(&desk)[3], "Du steuerst", "an AI that had to make way waits for the person");
}

#[test]
fn a_short_break_on_the_way_to_the_iphone_is_not_worth_a_word() {
    let mut desk = open();
    desk.app.news(News::State(State { bluetooth: false, ..state(Mode::Ready) }), desk.now);
    desk.wait(3.0);
    assert_eq!(says(&desk)[2], "Verbunden");
    desk.wait(1.5);
    assert_eq!(says(&desk)[2], "Bluetooth getrennt");
    desk.app.news(News::Lost, desk.now);
    desk.wait(5.0);
    assert_eq!(says(&desk)[2], "Bedienung nicht bereit");
    desk.state(state(Mode::Ready));
    assert_eq!(says(&desk)[2], "Verbunden");
}

#[test]
fn a_long_question_is_readable_and_pushes_the_buttons_down() {
    let mut desk = open();
    let before = body(&desk);
    let mut asks = question(1);
    asks.ask.as_mut().unwrap().text =
        "Soll ich die Nachricht mit dem Vorschlag für das Treffen am Freitag um 14 Uhr an alle zwölf Personen in der Gruppe senden, oder nur an Mia? "
            .repeat(3);
    desk.state(asks);
    let text = says(&desk)[4].clone();
    assert!(text.ends_with('…') && text.len() > 60, "{text}");
    assert!(body(&desk).h > before.h + 60.0 && body(&desk).bottom() == before.bottom(), "it grows upwards");
}

#[test]
fn a_card_that_stands_still_needs_no_work() {
    let mut desk = open();
    desk.wait(3.0);
    assert_eq!(desk.app.next(desk.now), None);
    let look = |desk: &Desk| desk.app.sheets(desk.now);
    let before = look(&desk);
    desk.wait(60.0);
    assert_eq!(look(&desk), before);
    // The wave moves while an AI works, and only then.
    desk.state(works());
    let before = look(&desk);
    desk.wait(0.1);
    assert_ne!(look(&desk), before);
}

#[test]
fn the_symbol_says_the_most_important_thing() {
    let mut desk = Desk::ready(2.0);
    let badge = |desk: &Desk| desk.app.badge(desk.now);
    assert_eq!((badge(&desk).dot, badge(&desk).text.as_str(), badge(&desk).scale), (None, "Test iPhone: Verbunden", 2.0));
    desk.state(works());
    assert_eq!(badge(&desk).text, "Test iPhone: Verbunden\nCodex aktiv");
    desk.state(question(1));
    assert_eq!((badge(&desk).dot, badge(&desk).text.as_str()), (Some(ASKING), "Test iPhone: Verbunden\nClaude fragt"));
    desk.header(Status::Interrupted);
    desk.state(state(Mode::Ready));
    assert_eq!(badge(&desk).dot, Some(LOST));
    assert_ne!(READY, LOST);
}

// ---- Buttons

#[test]
fn its_buttons_do_what_they_say() {
    let mut desk = open();
    press(&mut desk, Press::Pause);
    assert_eq!(desk.sent(), [Command::Pause]);
    desk.state(State { paused: true, ..state(Mode::Human) });
    press(&mut desk, Press::Resume);
    assert_eq!(desk.sent(), [Command::Resume]);
    press(&mut desk, Press::Disconnect);
    assert_eq!(desk.sent(), [Command::Disconnect]);
    let refusal = Refusal::new("BUSY", "Das geht gerade nicht.");
    desk.app.news(News::Answer(Command::Disconnect, Err(refusal)), desk.now);
    desk.wait(0.4);
    assert_eq!(says(&desk)[2], "Das geht gerade nicht.");
    desk.wait(4.0);
    assert_eq!(says(&desk)[2], "Verbunden");
    press(&mut desk, Press::Open);
    assert!(desk.effects.contains(&Effect::Activate) && !desk.app.card_is_open() && !desk.app.hidden());
}

#[test]
fn a_button_that_the_hand_leaves_is_not_pressed() {
    let mut desk = open();
    let at = desk.button(Control::Card(Press::Disconnect));
    desk.app.corner_contact(Contact::Left, Phase::Down, at, desk.now);
    desk.app.corner_contact(Contact::Left, Phase::Up, at - point(0.0, 90.0), desk.now);
    desk.app.corner_contact(Contact::Left, Phase::Down, at, desk.now);
    desk.app.corner_cancel(Contact::Left);
    desk.app.corner_contact(Contact::Left, Phase::Up, at, desk.now);
    click(&mut desk, Contact::Right, at);
    assert!(desk.sent().is_empty());
}

#[test]
fn everything_on_it_can_be_reached_with_the_keyboard() {
    let mut desk = open();
    let ring = |desk: &Desk| {
        let Look::Card(look) = sheet(desk, Kind::Card).unwrap().look else { panic!() };
        look.ring
    };
    assert_eq!(ring(&desk), None);
    let mut seen = Vec::new();
    for _ in 0..4 {
        desk.app.corner_key(TAB, false, desk.now);
        seen.extend(ring(&desk));
    }
    assert_eq!(seen, [Press::Open, Press::Talk, Press::Pause, Press::Disconnect]);
    desk.app.corner_key(TAB, true, desk.now);
    desk.app.corner_key(ENTER, false, desk.now);
    assert_eq!(desk.sent(), [Command::Pause]);
    desk.app.corner_key(ESCAPE, false, desk.now);
    assert!(!desk.app.card_is_open());
}

// ---- Writing to the AI

#[test]
fn the_bubble_opens_the_field_and_the_card_grows_upwards() {
    let mut desk = open();
    let before = body(&desk);
    assert!(desk.app.writing(desk.now).is_none());
    press(&mut desk, Press::Talk);
    assert_eq!(desk.errands(), [Errand::ChatState]);
    programs(&mut desk, &["Codex"]);
    assert_eq!(desk.errands(), [Errand::ChatPrepare("Codex".into())], "it may start while the person still thinks");
    assert!(desk.app.writing(desk.now).is_some_and(|w| !w.rests), "nothing that is typed now gets lost");
    desk.wait(0.12);
    let between = body(&desk);
    desk.wait(0.6);
    let after = body(&desk);
    assert!(before.h < between.h && between.h < after.h && after.bottom() == before.bottom(), "{before:?} {between:?} {after:?}");
    let field = desk.app.writing(desk.now).unwrap();
    assert!(field.rests && after.contains(point(field.place.x, field.place.y)) && field.place.bottom() < after.bottom());
    assert_eq!((field.place.w.fract(), field.place.h.fract()), (0.0, 0.0));
    assert!(presses(&desk).contains(&(Press::Send, "Senden".into())));
    // It stays while the person works somewhere else.
    desk.app.corner_focus(false, desk.now);
    desk.wait(5.0);
    assert!(desk.app.card_is_open());
    press(&mut desk, Press::Talk);
    desk.wait(1.0);
    assert_eq!(body(&desk), before);
    assert!(desk.app.writing(desk.now).is_none() && presses(&desk).len() == 4);
}

#[test]
fn a_prompt_goes_to_the_ai_and_never_to_the_iphone() {
    let mut desk = chat(&["Claude", "Codex"]);
    assert_eq!(presses(&desk).iter().find(|p| p.0 == Press::Program).unwrap().1, "Claude");
    press(&mut desk, Press::Program);
    assert_eq!(presses(&desk).iter().find(|p| p.0 == Press::Program).unwrap().1, "Codex");
    assert_eq!(desk.errands(), [Errand::ChatPrepare("Codex".into())]);
    desk.app.submit(desk.now);
    press(&mut desk, Press::Send);
    assert!(desk.errands().is_empty(), "there is nothing to send yet");
    desk.app.typed("  Schreib Mia, dass ich komme\n".into(), 2, desk.now);
    desk.app.submit(desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::Write(String::new())), "the field is empty for the next one");
    let text = "Schreib Mia, dass ich komme".to_owned();
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Send(_))));
    assert_eq!(desk.errands(), [Errand::Chat { text: text.clone(), ai: "Codex".into() }]);
    desk.app.typed(String::new(), 1, desk.now);
    desk.wait(0.5);
    assert_eq!(says(&desk)[4..], [text.clone(), "Codex überlegt".into()]);
    assert_eq!(says(&desk)[3], "Codex aktiv", "although it has not touched the iPhone yet");
    press(&mut desk, Press::Program);
    assert_eq!(says(&desk)[5], "Codex überlegt", "the name stays that of the one at work");
    news(&mut desk, "working", "", "open Settings; tap Display");
    assert_eq!(says(&desk)[5], "Claude öffnet Settings, tippt auf «Display»");
    let event = json!({"state": "working", "ai": "Claude", "text": "", "step": "open", "what": "Dark Mode"});
    desk.app.word(Word::Event("chat".into(), event), 0, desk.now);
    desk.wait(0.4);
    assert_eq!(says(&desk)[5], "Claude öffnet Dark Mode", "a target may have several words");
    // As long as it works, the round button stops it, and Enter does nothing.
    desk.app.typed("und noch etwas".into(), 1, desk.now);
    desk.app.submit(desk.now);
    press(&mut desk, Press::Stop);
    assert_eq!(desk.errands(), [Errand::ChatStop]);
    news(&mut desk, "done", "Mia weiss Bescheid.", "");
    assert_eq!(says(&desk)[4..], [text, "Mia weiss Bescheid.".into()]);
    assert!(presses(&desk).iter().any(|p| p.0 == Press::Send));
}

#[test]
fn what_the_iphone_shows_is_said_instead_of_what_was_announced() {
    let mut desk = chat(&["Claude"]);
    desk.app.typed("Hallo".into(), 1, desk.now);
    desk.app.submit(desk.now);
    news(&mut desk, "working", "", "tap 240 400");
    desk.state(State { who: "Claude".into(), step: "type".into(), what: "12".into(), ..state(Mode::Ai) });
    assert_eq!(says(&desk).last().unwrap(), "Claude schreibt 12 Zeichen");
    assert!(!presses(&desk).iter().any(|p| p.0 == Press::Program), "with one program there is nothing to choose");
}

#[test]
fn a_prompt_that_was_refused_can_be_sent_again() {
    let mut desk = chat(&["Claude"]);
    desk.app.typed("Such ein Rezept".into(), 1, desk.now);
    desk.app.submit(desk.now);
    desk.app.typed(String::new(), 1, desk.now);
    desk.collect();
    desk.effects.clear();
    let refuse = |desk: &mut Desk, code: &str, detail: &str| {
        let errand = Errand::Chat { text: "Such ein Rezept".into(), ai: "Claude".into() };
        done(desk, errand, Err(Refusal::new(code, detail)));
        desk.wait(0.4);
    };
    refuse(&mut desk, "BUSY", "Claude hat noch zu tun.");
    assert!(desk.effects.contains(&Effect::Write("Such ein Rezept".into())));
    assert_eq!(says(&desk)[4..], ["Claude hat noch zu tun."]);
    refuse(&mut desk, "AI_SIGNED_OUT", "claude: not logged in");
    assert_eq!(says(&desk)[4..], ["Claude ist nicht angemeldet."]);
    press(&mut desk, Press::Settings);
    assert!(desk.effects.contains(&Effect::Main(Page::Settings)));
    for (code, text) in [("NO_ANSWER", "Es kam keine Antwort"), ("NOT_RUNNING", "Bedienung nicht bereit"), ("SOMETHING", "Das hat nicht geklappt.")] {
        refuse(&mut desk, code, "");
        assert!(says(&desk)[4].starts_with(text), "{:?}", says(&desk));
    }
}

#[test]
fn an_ai_that_fails_or_is_stopped_says_so() {
    let mut desk = chat(&["Claude"]);
    desk.app.typed("Hallo".into(), 1, desk.now);
    desk.app.submit(desk.now);
    news(&mut desk, "stopped", "", "");
    assert_eq!(says(&desk).last().unwrap(), "Angehalten.");
    news(&mut desk, "stopped", "Ich war fast fertig.", "");
    assert_eq!(says(&desk).last().unwrap(), "Ich war fast fertig.");
    news(&mut desk, "failed", "", "");
    assert_eq!(says(&desk).last().unwrap(), "Das hat nicht geklappt.");
    news(&mut desk, "new", "", "");
    assert_eq!(says(&desk).len(), 4, "a new conversation is empty: {:?}", says(&desk));
}

#[test]
fn without_a_program_it_says_what_is_missing() {
    let mut desk = chat(&[]);
    assert!(says(&desk).last().unwrap().starts_with("Weder Claude Code noch Codex"));
    assert!(desk.app.writing(desk.now).is_none(), "nobody would read it");
    press(&mut desk, Press::Settings);
    assert!(desk.effects.contains(&Effect::Main(Page::Settings)));
    done(&mut desk, Errand::Studio("doctor"), Err(Refusal::new("NOT_RUNNING", "")));
    desk.wait(0.4);
    assert_eq!(says(&desk)[2], "Bedienung nicht bereit");
}

#[test]
fn esc_closes_the_field_first_and_the_draft_stays() {
    let mut desk = chat(&["Claude"]);
    desk.app.typed("Ein Entwurf".into(), 1, desk.now);
    desk.app.corner_key(ESCAPE, false, desk.now);
    desk.wait(1.0);
    assert!(desk.app.card_is_open() && desk.app.writing(desk.now).is_none());
    desk.app.corner_key(ESCAPE, false, desk.now);
    desk.wait(1.0);
    assert!(!desk.app.card_is_open());
    desk.app.symbol(CLOCK, desk.now);
    desk.wait(0.5);
    assert!(desk.app.writing(desk.now).is_none(), "first it looks as always");
    press(&mut desk, Press::Talk);
    desk.wait(0.6);
    desk.effects.clear();
    desk.app.submit(desk.now);
    assert_eq!(desk.errands(), [Errand::Chat { text: "Ein Entwurf".into(), ai: "Claude".into() }]);
    // An answer that is still coming is shown when the card opens again.
    desk.app.close_card(desk.now);
    desk.wait(1.0);
    desk.app.symbol(CLOCK, desk.now);
    desk.wait(0.5);
    assert!(desk.app.writing(desk.now).is_some());
}

#[test]
fn the_field_grows_with_its_text_up_to_four_lines() {
    let mut desk = chat(&["Claude"]);
    let mut last = body(&desk).h;
    for lines in 2..=4 {
        desk.app.typed("Zeile\n".repeat(lines - 1) + "Zeile", lines as u32, desk.now);
        assert_eq!(body(&desk).h - last, 44.0, "at once, or the letters would run ahead");
        assert!(desk.app.writing(desk.now).unwrap().rests);
        last = body(&desk).h;
    }
    desk.app.typed("Zeile\n".repeat(9), 10, desk.now);
    assert_eq!(body(&desk).h, last);
}

#[test]
fn a_long_answer_scrolls_and_stops_at_its_ends() {
    let mut desk = chat(&["Claude"]);
    let scroll = |desk: &Desk| {
        let Look::Card(look) = sheet(desk, Kind::Card).unwrap().look else { panic!() };
        (look.scroll, look.layout.said - look.layout.room)
    };
    news(&mut desk, "done", &"Ein Satz nach dem anderen. ".repeat(40), "");
    let (start, most) = scroll(&desk);
    assert!(start == 0.0 && most > 200.0, "it is read from the start");
    desk.app.corner_wheel(-1.0, desk.now);
    desk.wait(1.0);
    assert_eq!(scroll(&desk).0, 132.0, "three lines");
    desk.app.corner_wheel(-100.0, desk.now);
    desk.wait(1.0);
    assert_eq!(scroll(&desk).0, most);
    // With a finger, which holds what it touches.
    let text = desk.app.corner_texts(desk.now).last().unwrap().1;
    let at = point(text.center().x, body(&desk).y + 560.0);
    desk.app.corner_contact(Contact::Touch(1), Phase::Down, at, desk.now);
    desk.app.corner_contact(Contact::Touch(1), Phase::Move, at + point(0.0, 60.0), desk.now);
    assert_eq!(scroll(&desk).0, most - 60.0);
    desk.app.corner_contact(Contact::Touch(1), Phase::Move, at + point(0.0, 9000.0), desk.now);
    desk.app.corner_contact(Contact::Touch(1), Phase::Up, at + point(0.0, 9000.0), desk.now);
    assert_eq!(scroll(&desk).0, 0.0);
    // A shorter answer cannot stay scrolled.
    desk.app.corner_wheel(-100.0, desk.now);
    news(&mut desk, "done", "Kurz.", "");
    desk.wait(1.0);
    assert_eq!(scroll(&desk).0, 0.0);
}

#[test]
fn what_was_said_before_comes_back_with_the_service() {
    let mut desk = open();
    press(&mut desk, Press::Talk);
    let messages =
        json!([{"who": "you", "text": "Alt"}, {"who": "ai", "text": "Älter"}, {"who": "you", "text": "Wie spät ist es?"}, {"who": "ai", "text": "Zwölf."}]);
    let now: Value = json!({"event": "chat", "state": "working", "ai": "Claude", "text": "", "step": "", "code": "", "detail": ""});
    let answer = |now: &Value| json!({"ok": true, "ai": ["Claude"], "chosen": "Claude", "messages": messages, "now": now});
    done(&mut desk, Errand::ChatState, Ok(answer(&Value::Null)));
    desk.wait(1.0);
    assert_eq!(says(&desk)[4..], ["Wie spät ist es?", "Zwölf."]);
    done(&mut desk, Errand::ChatState, Ok(answer(&now)));
    desk.wait(1.0);
    assert_eq!(says(&desk)[4..], ["Wie spät ist es?", "Claude überlegt"], "one is still being worked on");
}

#[test]
fn without_animations_it_jumps() {
    let mut desk = Desk::ready(1.0);
    desk.app.environment(Env { motion: false, ..env() }, vec![monitor(0.0, 3840.0, 2160.0, 1.0)], desk.now);
    desk.wait(0.5);
    desk.app.symbol(CLOCK, desk.now);
    desk.collect();
    assert_eq!(sheet(&desk, Kind::Card).unwrap().seen, 1.0);
    let before = body(&desk);
    press(&mut desk, Press::Talk);
    assert!(body(&desk).h > before.h + 40.0 && desk.app.writing(desk.now).unwrap().rests);
    desk.app.close_card(desk.now);
    assert!(sheet(&desk, Kind::Card).is_none());
}

// ---- The menu of the symbol

#[test]
fn the_symbol_has_a_menu_above_the_taskbar() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 2.0)]);
    desk.app.open_popup(CLOCK, desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::ActivatePopup));
    desk.app.corner_focus(true, desk.now);
    desk.wait(0.3);
    let sheet_of = |desk: &Desk| sheet(desk, Kind::Popup);
    let window = sheet_of(&desk).unwrap().place;
    assert!(window.bottom() - 68.0 <= 2064.0, "{window:?}");
    let inside = point(window.center().x, window.y + 170.0);
    // Down and Enter: the first entry opens the main window, the second one shows the phone.
    desk.app.corner_key(0x28, false, desk.now);
    desk.app.corner_key(ENTER, false, desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::Main(Page::Phone)) && desk.app.hidden());
    desk.wait(0.5);
    desk.app.open_popup(CLOCK, desk.now);
    desk.wait(0.3);
    desk.app.corner_key(0x28, false, desk.now);
    desk.app.corner_key(0x28, false, desk.now);
    desk.app.corner_key(ENTER, false, desk.now);
    desk.wait(0.5);
    assert!(!desk.app.hidden() && sheet_of(&desk).is_none());
    // The mouse: the entry under it.
    desk.app.open_popup(CLOCK, desk.now);
    desk.wait(0.3);
    desk.app.corner_hover(Some(inside), desk.now);
    click(&mut desk, Contact::Left, inside);
    desk.wait(0.5);
    assert!(desk.app.hidden(), "the same entry hides it now");
    // Elsewhere, Esc, or another window: it goes and nothing happens.
    for goes in [0, 1, 2] {
        desk.effects.clear();
        desk.app.open_popup(CLOCK, desk.now);
        desk.wait(0.3);
        match goes {
            0 => click(&mut desk, Contact::Left, inside - point(2000.0, 0.0)),
            1 => desk.app.corner_key(ESCAPE, false, desk.now),
            _ => desk.app.corner_focus(false, desk.now),
        }
        desk.wait(0.3);
        assert!(sheet_of(&desk).is_none() && desk.sent().is_empty());
    }
}

#[test]
fn the_menu_opens_pages_of_the_large_window_and_ends_the_program() {
    let mut desk = Desk::ready(1.0);
    desk.app.choose(Choice::Page("doctor"), desk.now);
    assert_eq!(desk.errands(), [Errand::Studio("doctor")]);
    desk.app.choose(Choice::Main(Page::Settings), desk.now);
    desk.collect();
    assert!(desk.effects.contains(&Effect::Main(Page::Settings)));
    desk.app.choose(Choice::Pause, desk.now);
    assert_eq!(desk.sent(), [Command::Pause]);
    desk.state(State { paused: true, ..state(Mode::Human) });
    desk.app.choose(Choice::Pause, desk.now);
    assert_eq!(desk.sent(), [Command::Resume]);
    desk.app.symbol(CLOCK, desk.now);
    desk.app.choose(Choice::Quit, desk.now);
    desk.wait(1.0);
    assert!(desk.effects.contains(&Effect::Quit) && !desk.app.card_is_open());
}
