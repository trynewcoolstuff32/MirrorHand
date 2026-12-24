// SPDX-License-Identifier: FSL-1.1-MIT
//! The drawer beside the phone: how it comes out and goes in, what its buttons do, and that it never takes anything
//! away from the iPhone.

use crate::desk::{CTRL, Desk, IPHONE, finger, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{Choice, Contact, Control, Effect, Wheel};
use mirrorhand::bar::Button as B;
use mirrorhand::control::{Ask, Button, Command, Mode, News, Phase, Refusal, State};
use mirrorhand::drawer::{Press, TOOLS, Width};
use mirrorhand::frames::Status;
use mirrorhand::geometry::{Point, Rect, point};
use mirrorhand::home::Page;
use mirrorhand::keys::Shortcut;
use mirrorhand::settings::Settings;
use serde_json::{Value, json};

const HANDS: [Contact; 3] = [Contact::Left, Contact::Pen, Contact::Touch(7)];
const F9: (u16, u16) = (0x43, 0x78);
const ESC: (u16, u16) = (0x01, 0x1B);
const ENTER: (u16, u16) = (0x1C, 0x0D);
const SPACE: (u16, u16) = (0x39, 0x20);
const TAB: (u16, u16) = (0x0F, 0x09);
const DOWN: (u16, u16) = (0x150, 0x28);
const UP: (u16, u16) = (0x148, 0x26);

impl Desk {
    fn grip(&self) -> Point {
        self.button(Control::Drawer(Press::Grip))
    }

    fn area(&self, press: Press) -> Rect {
        let all = self.app.buttons(self.now);
        all.into_iter().find(|b| b.0 == Control::Drawer(press)).unwrap_or_else(|| panic!("no {press:?}")).2
    }

    fn press_tool(&mut self, press: Press) {
        let at = self.button(Control::Drawer(press));
        self.click(Contact::Left, at);
        self.wait(0.6);
    }

    fn strike(&mut self, (scan, code): (u16, u16)) {
        self.key(scan, code, true);
        self.key(scan, code, false);
        self.wait(0.4);
    }

    /// The width that the next start begins with.
    fn saved(&self) -> Option<Width> {
        self.effects.iter().rev().find_map(|e| if let Effect::Save(s) = e { Some(s.drawer) } else { None })
    }

    fn event(&mut self, name: &str, value: Value) {
        self.app.word(Word::Event(name.into(), value), 0, self.now);
        self.wait(0.5);
    }

    /// What was asked of the service last, with an answer to it.
    fn answers(&mut self, answer: Result<Value, Refusal>) -> Errand {
        self.collect();
        let effects = std::mem::take(&mut self.effects);
        let (ticket, errand) = effects.into_iter().rev().find_map(|e| if let Effect::Ask(t, e) = e { Some((t, e)) } else { None }).expect("an errand");
        self.app.word(Word::Done(ticket, errand.clone(), answer), 0, self.now);
        self.wait(0.5);
        errand
    }

    fn asks(&mut self, text: &str) {
        let ask = Ask { id: json!(7), text: text.into(), yes: "Senden".into(), no: "Abbrechen".into(), area: None, ..Default::default() };
        self.state(State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) });
        self.wait(1.0);
    }

    fn main(&mut self) -> Option<Page> {
        std::mem::take(&mut self.effects).into_iter().find_map(|e| if let Effect::Main(page) = e { Some(page) } else { None })
    }
}

fn call(errand: &Errand) -> (&str, &str, &Value) {
    let Errand::Call { method, path, body, .. } = errand else { panic!("{errand:?}") };
    (method, path, body)
}

/// A monitor on which the phone has no room to its right.
fn narrow() -> Desk {
    let settings = Settings { place: Some((3600.0, 1000.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    desk
}

/// A picture for the first time, and no way yet to touch it.
fn first_time() -> Desk {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.app.show(desk.now);
    desk.app.focus(true, desk.now);
    desk.header(Status::Running);
    desk.app.picture(IPHONE, desk.now);
    desk.app.news(News::State(State { bluetooth: false, ..state(Mode::Offline) }), desk.now);
    desk.wait(8.0);
    desk
}

// ---- Out and in

#[test]
fn one_click_brings_the_tools_and_one_more_sends_them_away() {
    for hand in HANDS {
        let mut desk = Desk::ready(1.0);
        let (phone, grip) = (desk.picture(), desk.area(Press::Grip));
        assert!(grip.x >= phone.right() - 1.0 && grip.x < phone.right() + 30.0, "at the edge without a gap: {grip:?}");
        assert!(!desk.has(Control::Drawer(Press::Photo)), "only the handle at first");
        let at = desk.grip();
        desk.click(hand, at);
        desk.wait(1.0);
        assert_eq!(desk.saved(), Some(Width::Wide));
        for press in TOOLS.into_iter().chain([Press::More, Press::Settings]) {
            assert!(desk.area(press).x >= phone.right(), "{press:?} beside the picture");
        }
        assert_eq!(desk.picture(), phone, "the phone never moves for it");
        let at = desk.grip();
        assert!(at.x > phone.right() + 150.0, "the handle is at the outer edge");
        desk.click(hand, at);
        desk.wait(1.0);
        assert!(!desk.has(Control::Drawer(Press::Photo)));
        assert_eq!(desk.saved(), Some(Width::Closed));
        assert_eq!(desk.sent(), [], "{hand:?}: nothing of it is for the iPhone");
    }
}

#[test]
fn a_hand_pulls_out_symbols_first_and_then_their_names() {
    for hand in HANDS {
        let mut desk = Desk::ready(1.0);
        let (from, right) = (desk.grip(), desk.picture().right());
        desk.contact(hand, Phase::Down, from);
        let mut seen = Vec::new();
        for by in [8.0, 45.0, 90.0, 130.0, 220.0, 400.0] {
            desk.contact(hand, Phase::Move, from + point(by, 0.0));
            desk.wait(0.4);
            let width = if !desk.has(Control::Drawer(Press::Photo)) {
                Width::Closed
            } else if desk.area(Press::Photo).w < 60.0 {
                Width::Narrow
            } else {
                Width::Wide
            };
            seen.push(width);
        }
        assert_eq!(seen, [Width::Closed, Width::Narrow, Width::Narrow, Width::Wide, Width::Wide, Width::Wide], "{hand:?}");
        assert!(desk.grip().x < right + 320.0, "it does not follow the hand for ever");
        desk.contact(hand, Phase::Move, from + point(45.0, 0.0));
        desk.contact(hand, Phase::Up, from + point(45.0, 0.0));
        desk.wait(1.0);
        assert_eq!(desk.saved(), Some(Width::Narrow));
        // The next click closes it, and one more brings the same width again.
        for wanted in [Width::Closed, Width::Narrow] {
            let at = desk.grip();
            desk.click(hand, at);
            desk.wait(1.0);
            assert_eq!(desk.saved(), Some(wanted));
        }
        assert_eq!(desk.sent(), []);
    }
}

#[test]
fn the_next_start_begins_with_the_same_width() {
    let settings = Settings { drawer: Width::Narrow, drawer_opens: Width::Narrow, ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    assert!(desk.has(Control::Drawer(Press::Photo)) && desk.area(Press::Photo).w < 60.0);
}

#[test]
fn it_hangs_on_the_left_where_the_right_has_no_room() {
    let mut desk = narrow();
    let phone = desk.picture();
    assert!(desk.area(Press::Grip).right() <= phone.x + 1.0);
    desk.open_drawer();
    for press in TOOLS {
        assert!(desk.area(press).right() <= phone.x + 1.0 && desk.area(press).x >= 0.0, "{press:?}");
    }
    // Pulled to the left it gets wider.
    let from = desk.grip();
    desk.swipe(Contact::Left, from, from + point(150.0, 0.0));
    desk.wait(1.0);
    assert_ne!(desk.saved(), Some(Width::Wide));
    // Back in the middle of the monitor it changes the side.
    let bar = desk.point_at_bar();
    desk.swipe(Contact::Left, bar, bar - point(1500.0, 0.0));
    desk.wait(1.0);
    assert!(desk.area(Press::Grip).x >= desk.picture().right() - 1.0);
}

#[test]
fn the_first_time_there_is_room_for_it_on_the_right() {
    for (w, h, scale) in [(1920.0, 1080.0, 1.0), (2880.0, 1800.0, 2.0), (3840.0, 2160.0, 1.5), (1366.0, 768.0, 1.0)] {
        let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, w, h, scale)]);
        desk.connect(IPHONE);
        desk.asks("Darf ich?");
        let (yes, phone) = (desk.area(Press::Yes), desk.picture());
        assert!(yes.x > phone.right() && yes.right() <= w && phone.x > 0.0, "{w} x {h}: {yes:?} beside {phone:?}");
    }
}

/// A video on its side leaves the least room. Its drawer has the only button that makes it small again.
#[test]
fn also_beside_a_phone_on_its_side_nothing_of_it_is_cut_off() {
    let work = monitor(0.0, 2880.0, 1800.0, 2.0).work;
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 2880.0, 1800.0, 2.0)]);
    desk.connect((2778, 1284));
    let asks = |desk: &mut Desk| {
        desk.asks("Darf ich?");
        let (yes, no, phone) = (desk.area(Press::Yes), desk.area(Press::No), desk.picture());
        assert!(no.x >= work.x && yes.right() <= work.right(), "{no:?} {yes:?} beside {phone:?}");
        assert!(no.x >= phone.right() - 1.0 || yes.right() <= phone.x + 1.0, "it never covers the picture");
        desk.state(state(Mode::Ready));
        desk.wait(1.0);
    };
    asks(&mut desk);
    desk.app.choose(Choice::Do(Shortcut::Largest), desk.now);
    desk.wait(1.0);
    asks(&mut desk);
    for by in [-300.0, 200.0, 700.0] {
        let bar = desk.point_at_bar();
        desk.swipe(Contact::Left, bar, bar + point(by, 0.0));
        desk.wait(1.0);
        asks(&mut desk);
    }
}

#[test]
fn without_a_picture_and_in_the_mini_window_it_is_not_there() {
    let mut desk = Desk::ready(1.0);
    assert!(desk.scene().drawer.is_some());
    desk.app.choose(Choice::Small, desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().drawer, None);
    desk.app.set_small(false, desk.now);
    desk.wait(1.0);
    assert!(desk.scene().drawer.is_some());
    desk.header(Status::Missing);
    desk.wait(1.0);
    assert_eq!(desk.scene().drawer, None, "the waiting screen says what is needed");
    let mut desk = Desk::ready(1.0);
    desk.app.hide(desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().drawer, None);
}

// ---- What the buttons do

#[test]
fn each_tool_does_what_it_says() {
    let mut desk = Desk::ready(1.0);
    desk.open_drawer();
    desk.effects.clear();
    desk.press_tool(Press::Photo);
    assert!(desk.effects.iter().any(|e| matches!(e, Effect::Shoot)), "{:?}", desk.effects);
    for (press, page) in [(Press::Files, Page::Files), (Press::Skills, Page::Skills), (Press::Settings, Page::Settings)] {
        desk.press_tool(press);
        assert_eq!(desk.main(), Some(page));
    }
    desk.press_tool(Press::More);
    assert!(desk.scene().menu.is_some(), "the title opens everything else");
    assert_eq!(desk.sent(), []);
}

#[test]
fn a_tool_that_the_hand_leaves_is_not_pressed_and_other_buttons_do_nothing() {
    let mut desk = Desk::ready(1.0);
    desk.open_drawer();
    desk.effects.clear();
    let at = desk.button(Control::Drawer(Press::Files));
    desk.swipe(Contact::Left, at, at + point(0.0, 400.0));
    desk.click(Contact::Right, at);
    desk.click(Contact::Middle, at);
    assert_eq!(desk.main(), None);
    for wheel in [Wheel::Upright, Wheel::Sideways, Wheel::Pinch] {
        desk.app.wheel(at, 1.0, wheel, false, desk.now);
        desk.wait(0.5);
    }
    assert_eq!(desk.sent(), []);
}

#[test]
fn a_symbol_without_a_name_tells_it_after_a_while() {
    let settings = Settings { drawer: Width::Narrow, ..Default::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect(IPHONE);
    let at = desk.button(Control::Drawer(Press::Text));
    desk.app.hover(Some(at), desk.now);
    assert_eq!(desk.app.tip(desk.now), None);
    desk.wait(1.5);
    let (name, place) = desk.app.tip(desk.now).expect("a name");
    assert_eq!(name, "Text kopieren");
    assert!(place.contains(at));
    desk.app.hover(None, desk.now);
    assert_eq!(desk.app.tip(desk.now), None);
}

#[test]
fn the_sign_of_the_bar_opens_the_main_window() {
    let mut desk = Desk::ready(1.0);
    desk.point_at_bar();
    let at = desk.button(Control::Bar(B::Main));
    desk.click(Contact::Left, at);
    assert_eq!(desk.main(), Some(Page::Phone));
}

// ---- The keyboard

#[test]
fn everything_on_it_can_be_reached_without_a_mouse() {
    let mut desk = Desk::ready(1.0);
    desk.strike(F9);
    desk.wait(1.0);
    assert!(desk.has(Control::Drawer(Press::Photo)));
    // More, the four tools, the settings, and around to the first one.
    for _ in 0..2 {
        desk.strike(DOWN);
    }
    desk.strike(TAB);
    desk.effects.clear();
    desk.strike(ENTER);
    assert_eq!(desk.main(), Some(Page::Files));
    desk.strike(UP);
    desk.strike(DOWN);
    desk.strike(DOWN);
    desk.effects.clear();
    desk.strike(SPACE);
    assert_eq!(desk.main(), Some(Page::Skills));
    assert_eq!(desk.sent(), [], "none of these keys was for the iPhone");
    desk.strike(ESC);
    desk.wait(1.0);
    assert!(!desk.has(Control::Drawer(Press::Photo)));
    desk.effects.clear();
    desk.strike(ENTER);
    assert!(matches!(desk.sent()[..], [Command::Keys { .. }, ..]), "now they are again");
}

#[test]
fn f9_closes_what_it_has_opened() {
    let mut desk = Desk::ready(1.0);
    desk.strike(F9);
    desk.wait(1.0);
    desk.strike(F9);
    desk.wait(1.0);
    assert!(!desk.has(Control::Drawer(Press::Photo)));
    desk.effects.clear();
    desk.key(CTRL.0, CTRL.1, true);
    assert!(!desk.sent().is_empty());
}

// ---- Questions

#[test]
fn the_keyboard_begins_with_no_and_never_says_yes_by_itself() {
    let mut desk = Desk::ready(1.0);
    desk.asks("Nachricht senden?");
    desk.effects.clear();
    desk.strike(F9);
    desk.strike(ENTER);
    let said: Vec<_> = desk.sent().into_iter().filter(|c| matches!(c, Command::Answer { .. })).collect();
    assert_eq!(said, [Command::Answer { id: json!(7), yes: false, whole: false }]);
}

#[test]
fn nobody_says_yes_to_a_text_that_they_have_not_seen_to_its_end() {
    let mut desk = Desk::ready(1.0);
    let long = "Das ist ein Satz, der zu einer sehr langen Nachricht gehört. ".repeat(60);
    desk.asks(&long);
    assert!(desk.has(Control::Drawer(Press::No)));
    assert!(!desk.has(Control::Drawer(Press::Yes)), "there is more below");
    let over = desk.button(Control::Drawer(Press::No)) - point(0.0, 120.0);
    let place = desk.scene().drawer.unwrap();
    let phone = desk.picture();
    assert!(place.y >= 0.0 && place.bottom() <= phone.bottom().max(2112.0), "it stays on the monitor");
    for _ in 0..200 {
        desk.app.wheel(over, -1.0, Wheel::Upright, false, desk.now);
        desk.wait(0.02);
    }
    desk.effects.clear();
    let yes = desk.button(Control::Drawer(Press::Yes));
    desk.click(Contact::Left, yes);
    let said: Vec<_> = desk.sent().into_iter().filter(|c| matches!(c, Command::Answer { .. })).collect();
    assert_eq!(said, [Command::Answer { id: json!(7), yes: true, whole: false }], "and the wheel moved nothing on the iPhone");
}

/// As the control part sends it for a message to one person.
fn message(body: &str) -> Ask {
    let text = format!("Claude möchte diese Nachricht senden, an Mia:\n\n{body}");
    let (yes, no) = ("Senden".into(), "Abbrechen".into());
    Ask { id: json!(9), text, yes, no, whole: true, to: "Mia (079 000 00 00)".into(), body: body.into(), ..Default::default() }
}

fn wants(ask: Ask) -> State {
    State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) }
}

const SAID: Command = Command::Answer { id: Value::Null, yes: true, whole: true };

fn answer(desk: &mut Desk) -> Option<Command> {
    let said = desk.sent().into_iter().find(|c| matches!(c, Command::Answer { .. }))?;
    let Command::Answer { id, yes, whole } = said else { unreachable!() };
    assert_eq!(id, json!(9));
    Some(Command::Answer { id: Value::Null, yes, whole })
}

#[test]
fn a_message_shows_who_gets_it_and_all_of_it() {
    let mut desk = Desk::ready(1.0);
    desk.state(wants(message("Bin in 10 Minuten da.")));
    desk.wait(1.0);
    let look = desk.look();
    for part in ["Nachricht senden?", "Claude", "Mia (079 000 00 00)", "Bin in 10 Minuten da."] {
        assert!(look.contains(part), "{part}: {look}");
    }
    desk.effects.clear();
    desk.press_tool(Press::Yes);
    assert_eq!(answer(&mut desk), Some(SAID));
}

#[test]
fn a_message_is_asked_about_without_a_picture_too() {
    let mut desk = Desk::ready(1.0);
    desk.header(Status::Waiting);
    desk.wait(1.0);
    desk.state(wants(message("Bin gleich da.")));
    desk.wait(1.0);
    desk.effects.clear();
    desk.press_tool(Press::Yes);
    assert_eq!(answer(&mut desk), Some(SAID));
}

#[test]
fn the_card_leads_to_a_message_and_never_says_yes_to_it() {
    use mirrorhand::card::Press as Card;
    let mut desk = Desk::ready(1.0);
    desk.app.hide(desk.now);
    desk.wait(1.0);
    desk.state(wants(message("Bin gleich da.")));
    desk.wait(1.0);
    assert!(desk.has(Control::Card(Card::Open)) && desk.has(Control::Card(Card::No)) && !desk.has(Control::Card(Card::Yes)));
    desk.effects.clear();
    desk.app.press_card(Card::Yes, desk.now);
    assert_eq!(answer(&mut desk), None, "a hand that meant the question before");
    desk.app.press_card(Card::Open, desk.now);
    desk.wait(1.0);
    assert!(!desk.app.hidden() && desk.has(Control::Drawer(Press::Yes)));
}

// ---- Music and the battery

#[test]
fn what_plays_stands_there_with_its_buttons() {
    let mut desk = Desk::ready(1.0);
    desk.event("media", json!({"title": "Good Morning", "artist": "The Neighbors", "playing": true}));
    desk.open_drawer();
    assert!(desk.look().contains("Good Morning") && desk.look().contains("The Neighbors"));
    desk.effects.clear();
    for (press, button) in [(Press::Previous, "previous"), (Press::Play, "toggle"), (Press::Next, "next")] {
        desk.press_tool(press);
        let errands = desk.errands();
        assert_eq!(errands.iter().map(call).collect::<Vec<_>>(), [("POST", "/v1/media", &json!({ "button": button }))]);
    }
    desk.event("media", json!({"title": "", "artist": "", "playing": false}));
    assert!(!desk.has(Control::Drawer(Press::Play)), "without music there is no line for it");
    desk.event("media", json!({"title": "Good Morning", "artist": "", "playing": false}));
    assert!(desk.has(Control::Drawer(Press::Play)));
    desk.state(State { bluetooth: false, ..state(Mode::Offline) });
    desk.wait(0.5);
    assert!(!desk.has(Control::Drawer(Press::Play)), "nobody knows any more what plays");
}

#[test]
fn it_asks_once_what_plays_when_the_iphone_connects() {
    let mut desk = first_time();
    desk.errands();
    desk.state(state(Mode::Ready));
    desk.state(state(Mode::Ready));
    let errand = desk.answers(Ok(json!({"title": "Good Morning", "artist": "", "playing": true})));
    assert_eq!(call(&errand), ("GET", "/v1/media", &Value::Null));
    desk.open_drawer();
    assert!(desk.look().contains("Good Morning"));
    assert_eq!(desk.errands().len(), 0);
}

#[test]
fn a_battery_that_nobody_knows_has_no_place() {
    let mut desk = Desk::ready(1.0);
    desk.open_drawer();
    assert!(!desk.look().contains(" %"));
    desk.state(State { battery: Some(82), ..state(Mode::Ready) });
    desk.wait(0.3);
    assert!(desk.look().contains("82 %"));
}

// ---- The text on the picture

/// Draws a frame after the tool was chosen, and says what was asked for.
fn frame(desk: &mut Desk, hand: Contact, from: (f32, f32), to: (f32, f32)) -> Vec<Errand> {
    let (from, to) = (desk.on(from.0, from.1), desk.on(to.0, to.1));
    desk.effects.clear();
    desk.swipe(hand, from, to);
    assert!(!desk.effects.iter().any(|e| matches!(e, Effect::Send(c) if finger(c).is_some())), "nothing of it goes to the iPhone");
    desk.errands()
}

fn with_frame() -> Desk {
    let mut desk = Desk::ready(1.0);
    desk.open_drawer();
    desk.press_tool(Press::Text);
    assert!(desk.look().contains("Zieh einen Rahmen um den Text."));
    desk
}

#[test]
fn the_text_in_a_frame_goes_to_this_pc() {
    for hand in HANDS {
        for (answer, says) in [(json!({"text": "Gleis 7"}), "Text kopiert"), (json!({"text": ""}), "Hier ist kein Text")] {
            let mut desk = with_frame();
            // From below to above and out of the picture.
            let from = (desk.on(0.8, 0.5), desk.on(-0.04, 0.25));
            desk.effects.clear();
            desk.swipe(hand, from.0, from.1);
            let errand = desk.answers(Ok(answer));
            let (method, path, body) = call(&errand);
            assert_eq!((method, path, &body["text"]), ("POST", "/v1/clipboard/from-screen", &json!(true)));
            let region: Vec<f64> = body["region"].as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
            for (is, wanted) in region.iter().zip([0.0, 270.4, 400.0, 540.9]) {
                assert!((is - wanted).abs() <= 1.5, "{region:?}");
            }
            assert!(desk.look().contains(says), "{}", desk.look());
            desk.wait(4.0);
            assert!(desk.look().contains("notice: None"));
            let at = desk.on(0.5, 0.5);
            desk.click(Contact::Left, at);
            assert_eq!(desk.sent().iter().filter_map(finger).count(), 2, "the next click is for the iPhone again");
        }
    }
}

#[test]
fn a_service_that_cannot_read_says_so() {
    let mut desk = with_frame();
    frame(&mut desk, Contact::Left, (0.2, 0.2), (0.8, 0.4));
    let mut desk = with_frame();
    let (from, to) = (desk.on(0.2, 0.2), desk.on(0.8, 0.4));
    desk.swipe(Contact::Left, from, to);
    desk.answers(Err(Refusal::new("NO_PICTURE", "there is no picture")));
    assert!(desk.look().contains("notice: Some(Missing("), "{}", desk.look());
}

#[test]
fn a_click_is_no_frame_and_there_are_three_ways_out() {
    let mut desk = with_frame();
    assert_eq!(frame(&mut desk, Contact::Left, (0.5, 0.5), (0.505, 0.502)), []);
    assert!(desk.look().contains("Zieh einen Rahmen"), "the person may still draw one");
    let still = |desk: &Desk| desk.look().contains("Zieh einen Rahmen");
    desk.strike(ESC);
    assert!(!still(&desk));
    let mut desk = with_frame();
    let at = desk.on(0.5, 0.5);
    desk.click(Contact::Right, at);
    desk.wait(0.5);
    assert!(!still(&desk));
    let mut desk = with_frame();
    desk.press_tool(Press::Stop);
    assert!(!still(&desk));
    let mut desk = with_frame();
    desk.press_tool(Press::Text);
    assert!(!still(&desk), "the same button ends it too");
    assert_eq!(desk.sent(), []);
}

// ---- The first picture

#[test]
fn whoever_never_used_the_mouse_is_asked_once() {
    let mut desk = first_time();
    assert!(desk.look().contains("SetUp"));
    assert!(!desk.has(Control::Drawer(Press::Grip)), "nothing else beside it");
    desk.effects.clear();
    desk.press_tool(Press::SetUp);
    assert_eq!(desk.main(), Some(Page::Input));
    assert!(!desk.look().contains("SetUp"));
    let mut desk = first_time();
    desk.press_tool(Press::Later);
    desk.wait(60.0);
    assert!(!desk.look().contains("SetUp") && desk.main().is_none());
    // Somebody who has used it hears what has got lost.
    let mut desk = Desk::ready(1.0);
    desk.state(State { bluetooth: false, ..state(Mode::Offline) });
    desk.wait(5.0);
    assert!(!desk.look().contains("SetUp") && desk.look().contains("notice: Some(Missing("));
}

#[test]
fn home_still_works_beside_an_open_drawer() {
    let mut desk = Desk::ready(1.0);
    desk.open_drawer();
    desk.effects.clear();
    let at = desk.on(0.5, 0.5);
    desk.click(Contact::Middle, at);
    assert_eq!(desk.sent(), [Command::Press(Button::Home)]);
}
