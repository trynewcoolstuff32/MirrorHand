// SPDX-License-Identifier: FSL-1.1-MIT
//! The page that stands in place of the iPhone while there is no picture: what it says, what can be pressed, and that a
//! picture without Bluetooth is no riddle either.

use crate::desk::{A, Desk, env, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{App, Contact, Control, Effect, Env, Message, Wheel};
use mirrorhand::bar::Button;
use mirrorhand::control::{Command, Mode, News, Phase, Refusal, State};
use mirrorhand::frames::{Header, Status, Wanted};
use mirrorhand::geometry::{Rect, point};
use mirrorhand::settings::Settings;
use mirrorhand::text::Lettering;
use mirrorhand::waiting::Press;
use mirrorhand::words::Language;
use serde_json::json;

const BY_HAND: &str = "Öffne das Kontrollzentrum auf deinem iPhone";
const SAME_WIFI: &str = "im selben WLAN";
const NO_TOUCH: &str = "Steuerung fehlt: Bluetooth am iPhone einschalten";
const TAB: (u16, u16) = (0x0F, 0x09);
const ENTER: (u16, u16) = (0x1C, 0x0D);
const ESCAPE: (u16, u16) = (0x01, 0x1B);
const UP: (u16, u16) = (0x148, 0x26);

/// Shown, waiting for an iPhone that was let in before. The receiver has written the code as it always does.
fn waiting(settings: Settings) -> Desk {
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.app.show(desk.now);
    desk.waits();
    desk.wait(1.0);
    desk.effects.clear();
    desk
}

fn known() -> Settings {
    Settings { paired: true, ..Default::default() }
}

impl Desk {
    fn waits(&mut self) {
        self.wants(Wanted::No);
    }

    fn wants(&mut self, wants_pin: Wanted) {
        self.app.header(&Header { status: Status::Waiting, count: 1, pin: "4812".into(), wants_pin, ..Default::default() }, self.now);
        self.wait(1.0);
    }

    fn bluetooth(&mut self, there: bool) {
        self.state(State { bluetooth: there, ..state(if there { Mode::Ready } else { Mode::Offline }) });
    }

    fn press(&mut self, press: Press) {
        let at = self.button(Control::Waiting(press));
        self.click(Contact::Left, at);
        self.wait(0.4);
    }

    /// What the page has of these, in their order: the code instead of the drawing, the code below the text, and how much
    /// of the hint can be seen.
    fn page(&self) -> (bool, bool, f32) {
        let look = self.look();
        let page = &look[look.find("waiting: Some").expect("no page")..];
        let hint = page.split("hint: ").filter_map(|part| part.split(',').next().unwrap().parse().ok()).next().unwrap();
        (page.contains("sign: Code"), page.contains("code: true"), hint)
    }

    fn hits(&mut self, (scan, code): (u16, u16)) {
        self.key(scan, code, true);
        self.key(scan, code, false);
        self.wait(0.1);
    }
}

// ---- What it says

#[test]
fn it_says_one_thing_at_a_time_whatever_bluetooth_does() {
    let mut desk = waiting(known());
    for there in [false, true, false] {
        desk.bluetooth(there);
        assert!(desk.says(BY_HAND) && desk.says("Warte auf iPhone") && !desk.says("Bluetooth"));
    }
    for (status, words) in
        [(Status::Connecting, "Dein iPhone erscheint gleich hier"), (Status::Asleep, "Entsperre es"), (Status::Missing, "MirrorHand startet …")]
    {
        desk.header(status);
        desk.wait(0.5);
        assert!(desk.says(words), "{status:?}");
        assert_eq!(desk.has(Control::Waiting(Press::Help)), status != Status::Missing, "without the service nobody could answer");
        assert!(!desk.has(Control::Waiting(Press::Connect)));
    }
}

#[test]
fn the_code_is_there_before_the_first_iphone_asks_for_it() {
    let mut desk = waiting(Settings::default());
    assert_eq!(desk.page(), (false, false, 0.0), "this iPhone does not ask again, so there is no code to wonder about");
    desk.wants(Wanted::Soon);
    assert_eq!(desk.page(), (false, true, 0.0));
    assert!(desk.says("4812") && desk.says(BY_HAND));
    desk.wants(Wanted::Now);
    assert!(desk.page().0 && desk.says("Tippe diesen Code auf deinem iPhone ein"));
    // The receiver of an old service writes no code.
    desk.app.header(&Header { status: Status::Waiting, wants_pin: Wanted::Now, ..Default::default() }, desk.now);
    desk.wait(1.0);
    assert_eq!(desk.page(), (false, false, 0.0));
}

#[test]
fn after_a_while_it_says_what_else_may_be_the_matter() {
    let mut desk = waiting(known());
    desk.wait(12.0);
    assert_eq!(desk.page(), (false, false, 0.0));
    desk.wait(5.0);
    assert_eq!(desk.page(), (false, true, 1.0), "another iPhone may ask for the code, or this one has forgotten it");
    assert!(desk.says(SAME_WIFI));
    // Whoever comes back later begins to look for it only then.
    desk.app.hide(desk.now);
    desk.wait(100.0);
    desk.app.show(desk.now);
    desk.wait(5.0);
    assert_eq!(desk.page(), (false, false, 0.0));
    desk.wait(12.0);
    assert_eq!(desk.page(), (false, true, 1.0));
}

#[test]
fn help_opens_the_page_that_looks_for_the_reason() {
    let mut desk = waiting(known());
    desk.press(Press::Help);
    assert_eq!(desk.errands(), [Errand::Studio("doctor")]);
    let refused = Err(Refusal::new("NO_ANSWER", ""));
    desk.app.word(Word::Done(1, Errand::Studio("doctor"), refused), 0, desk.now);
    desk.wait(0.5);
    assert!(desk.says("Es kam keine Antwort"), "a click that does nothing would be one more riddle");
}

#[test]
fn without_the_service_there_is_only_its_error() {
    let mut desk = waiting(known());
    desk.header(Status::Missing);
    desk.app.service(mirrorhand::service::News::Ended(3, "No module named 'winrt'".into()));
    desk.wait(40.0);
    assert!(desk.says("winrt") && desk.says("MirrorHand startet nicht"));
    assert!(!desk.has(Control::Waiting(Press::Help)) && !desk.has(Control::Waiting(Press::Connect)));
}

#[test]
fn the_wheel_turns_for_a_minute_and_then_costs_nothing() {
    let mut desk = waiting(known());
    let turned = |desk: &mut Desk| {
        let before = desk.look();
        desk.wait(0.12);
        before != desk.look()
    };
    desk.wait(50.0);
    assert!(turned(&mut desk) && desk.app.next(desk.now).is_some_and(|t| t - desk.now < 0.2));
    desk.wait(30.0); // the code came after 15 s, which is another page
    assert!(!turned(&mut desk) && desk.says("Warte auf iPhone"), "the words stay");
    assert!(desk.app.next(desk.now).is_none_or(|t| t - desk.now > 1.0), "a laptop may wait like this all day");
    desk.header(Status::Connecting);
    desk.wait(1.0);
    assert!(turned(&mut desk), "something goes on");
    desk.header(Status::Waiting);
    desk.wait(1.0);
    desk.app.hide(desk.now);
    desk.wait(2.0);
    assert!(desk.app.next(desk.now).is_none_or(|t| t - desk.now > 1.0), "nobody sees it");
    // Whoever does not want things to move has a wheel that stands still.
    let mut desk = waiting(known());
    desk.app.environment(Env { motion: false, ..env() }, vec![monitor(0.0, 3840.0, 2160.0, 1.0)], desk.now);
    desk.wait(1.0);
    assert!(!turned(&mut desk));
}

// ---- What can be pressed

#[test]
fn it_is_a_window_with_the_three_buttons_of_every_window() {
    let mut desk = waiting(known());
    let bar = desk.scene().bar;
    desk.app.hover(Some(bar.center()), desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().bar_seen, 0.0, "the bar would have the same buttons once more");
    assert!(!desk.has(Control::Bar(Button::Close)));
    let large = Control::Waiting(Press::Window(Button::Large));
    let (at, size) = (desk.button(large), desk.picture().h);
    desk.app.hover(Some(at), desk.now);
    desk.wait(1.0);
    assert_eq!(desk.app.tip(desk.now).map(|t| t.0), Some("Maximieren"));
    desk.press(Press::Window(Button::Large));
    desk.wait(1.0);
    assert!(desk.picture().h > size && desk.app.buttons(desk.now).iter().any(|b| b.0 == large && b.1 == "Wiederherstellen"));
    desk.press(Press::Window(Button::Large));
    desk.wait(1.0);
    assert_eq!(desk.picture().h, size);
    desk.press(Press::Window(Button::Minimize));
    assert!(desk.app.hidden());
    desk.app.show(desk.now);
    desk.wait(1.0);
    desk.press(Press::Window(Button::Close));
    desk.wait(1.0);
    assert!(desk.effects.contains(&Effect::Quit));
}

#[test]
fn a_button_that_is_dragged_takes_the_window_along() {
    for contact in [Contact::Left, Contact::Touch(1)] {
        let mut desk = waiting(known());
        let (at, before) = (desk.button(Control::Waiting(Press::Help)), desk.scene().phone);
        desk.swipe(contact, at, at + point(-160.0, 40.0));
        desk.wait(1.0);
        let after = desk.scene().phone;
        assert!((after.x - before.x + 160.0).abs() < 2.0 && (after.y - before.y - 40.0).abs() < 2.0, "{before:?} {after:?}");
        assert_eq!(desk.errands(), []);
    }
}

#[test]
fn a_right_click_opens_the_menu_as_everywhere_in_windows() {
    let mut desk = waiting(known());
    let at = desk.on(0.5, 0.4);
    desk.click(Contact::Right, at);
    desk.wait(0.3);
    let menu = desk.scene().menu.expect("no menu");
    assert!(menu.contains(at + point(20.0, 20.0)), "{menu:?} {at:?}");
}

#[test]
fn the_keyboard_reaches_everything() {
    let mut desk = waiting(known());
    let focus = |desk: &Desk| desk.look().split("focus: ").nth(1).unwrap().split([',', '}']).next().unwrap().trim().to_owned();
    desk.hits(ENTER);
    assert_eq!((focus(&desk).as_str(), desk.errands()), ("None", vec![]), "there is no main thing yet");
    desk.hits(TAB);
    assert_eq!(focus(&desk), "Some(Help)");
    desk.hits(UP);
    assert_eq!(focus(&desk), "Some(Window(Close))");
    desk.hits(TAB);
    desk.hits(ENTER);
    assert_eq!(desk.errands(), [Errand::Studio("doctor")]);
    desk.hits(ESCAPE);
    assert_eq!(focus(&desk), "None");
    desk.offers(true);
    desk.hits(UP);
    assert_eq!(focus(&desk), "Some(Window(Close))");
    desk.hits(ESCAPE);
    desk.hits(ENTER);
    assert_eq!(desk.errands(), [Errand::Connect], "the blue button is the one for Enter");
    desk.sent();
    desk.key(A.0, A.1, true);
    assert_eq!(desk.sent(), [], "nothing goes to an iPhone that nobody sees");
}

// ---- The button that connects

const UNLOCK: &str = "Entsperre dein iPhone";
const STAYS: &str = "Lass dein iPhone entsperrt";
const IN_VAIN: &str = "Das iPhone ist gesperrt oder nicht in der Nähe.";
const LOCKED: &str = "the way is not known yet, or the iPhone is locked or not near";

impl Desk {
    fn offers(&mut self, way: bool) {
        let state = json!({"state": "ready", "phone": {"name": "iPhone", "picture": false, "connect": way}});
        self.app.word(Word::Event("state".into(), state), 0, self.now);
        self.wait(0.5);
    }

    fn name_of(&self, press: Press) -> String {
        self.app.buttons(self.now).into_iter().find(|b| b.0 == Control::Waiting(press)).unwrap().1
    }
}

#[test]
fn a_button_starts_the_mirroring_only_while_the_service_knows_how() {
    let connect = Control::Waiting(Press::Connect);
    let mut desk = waiting(known());
    desk.bluetooth(true);
    desk.offers(false);
    desk.errands();
    assert!(!desk.has(connect) && desk.says(BY_HAND));
    desk.offers(true);
    assert!(desk.says(UNLOCK) && !desk.says(BY_HAND), "that has to be read before the button is pressed");
    assert_eq!(desk.name_of(Press::Connect), "Verbinden");
    desk.press(Press::Connect);
    assert_eq!(desk.errands(), [Errand::Connect]);
    assert!(desk.says(STAYS) && !desk.has(connect), "once is enough");
    desk.wait(38.0);
    assert_eq!(desk.page().2, 0.0, "it is on its way");
    desk.header(Status::Running);
    desk.app.picture((1284, 2778), desk.now);
    desk.app.word(Word::Done(1, Errand::Connect, Ok(json!({}))), 0, desk.now);
    desk.wait(1.0);
    assert!(desk.says("waiting: None"));
    desk.waits();
    desk.offers(false);
    assert!(desk.says(BY_HAND) && !desk.has(connect), "nothing of it is left");
}

#[test]
fn a_mirroring_that_did_not_start_is_said_and_the_person_does_it_on_the_iphone() {
    let mut desk = waiting(known());
    desk.bluetooth(true);
    let fails = |desk: &mut Desk| {
        desk.press(Press::Connect);
        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", LOCKED))), 0, desk.now);
        desk.wait(1.0);
        assert!(desk.says(IN_VAIN) && desk.says(BY_HAND) && !desk.says(LOCKED) && desk.page().2 == 1.0);
    };
    desk.offers(true);
    fails(&mut desk);
    assert_eq!(desk.name_of(Press::Connect), "Nochmals versuchen");
    fails(&mut desk);
    desk.offers(false);
    assert!(desk.says(IN_VAIN), "the service has forgotten the way, but the person still needs to know");
    // The person was quicker.
    desk.offers(true);
    fails(&mut desk);
    desk.header(Status::Connecting);
    desk.wait(0.5);
    desk.waits();
    desk.offers(false);
    assert!(!desk.says(IN_VAIN));
    // A service that is gone offers nothing.
    desk.offers(true);
    desk.app.news(News::Lost, desk.now);
    desk.wait(0.5);
    assert!(!desk.has(Control::Waiting(Press::Connect)));
}

#[test]
fn a_reason_nobody_has_translated_is_said_as_it_came() {
    let mut desk = waiting(known());
    let mut fails = |code, detail| {
        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new(code, detail))), 0, desk.now);
        desk.wait(0.5);
        desk.look()
    };
    assert!(fails("CONNECT_FAILED", "the moon is in the way.").contains("\"The moon is in the way.\""));
    assert!(fails("CONNECT_FAILED", "").contains("\"Das hat nicht geklappt.\""));
    assert!(fails("BUSY", "Claude is at work").contains("\"Claude is at work.\""));
}

#[test]
fn why_bluetooth_is_of_no_use_is_said_once_the_picture_is_there() {
    const REASONS: [(&str, &str); 2] = [("another", "Verbunden ist ein anderes iPhone."), ("unclear", "Mehrere iPhones sind verbunden. Schalte Bluetooth")];
    for (code, words) in REASONS {
        let mut desk = Desk::ready(1.0);
        desk.bluetooth(false);
        for passing in ["", "unwanted", "something new"] {
            desk.app.news(News::WhyNot(passing.into()), desk.now);
            desk.wait(0.5);
            assert!(!desk.says(words), "{passing}");
        }
        desk.app.news(News::WhyNot(code.into()), desk.now);
        desk.wait(9.0);
        desk.app.news(News::Refused("NO_BLUETOOTH".into()), desk.now);
        desk.wait(0.5);
        assert!(desk.says(words));
    }
}

// ---- Messages of Windows

impl Desk {
    fn message(&mut self, value: serde_json::Value) -> Vec<Effect> {
        self.app.word(Word::Event("message".into(), value), 0, self.now);
        self.messages()
    }

    fn messages(&mut self) -> Vec<Effect> {
        self.collect();
        std::mem::take(&mut self.effects).into_iter().filter(|e| matches!(e, Effect::Tell(_) | Effect::Untell(_))).collect()
    }
}

fn here() -> serde_json::Value {
    json!({"tag": "connected", "title": "Dein iPhone ist da", "text": "Entsperre es", "button": "Verbinden", "does": "connect"})
}

fn tell(tag: &str, title: &str, text: &str, button: &str) -> Effect {
    Effect::Tell(Message { tag: tag.into(), title: title.into(), text: text.into(), from: String::new(), button: button.into() })
}

#[test]
fn the_service_speaks_through_windows_and_only_a_button_that_is_known_appears() {
    let mut desk = waiting(known());
    desk.messages();
    let public = json!({"tag": "public", "title": "A & <B>", "text": "\"x\"", "button": "", "does": ""});
    assert_eq!(desk.message(public), [tell("public", "A & <B>", "\"x\"", "")]);
    assert_eq!(desk.message(here()), [tell("connected", "Dein iPhone ist da", "Entsperre es", "Verbinden")]);
    let unknown = json!({"tag": "x", "title": "T", "text": "", "button": "Pay", "does": "pay"});
    assert_eq!(desk.message(unknown), [tell("x", "T", "", "")]);
}

#[test]
fn the_button_of_a_message_opens_the_window_and_starts_the_mirroring_once() {
    let mut desk = waiting(known());
    desk.bluetooth(true);
    desk.app.hide(desk.now);
    desk.wait(1.0);
    desk.message(here());
    desk.app.message_pressed(desk.now);
    desk.app.message_pressed(desk.now);
    desk.wait(0.5);
    assert_eq!(desk.errands(), [Errand::Connect]);
    assert!(!desk.app.hidden() && desk.look().contains(STAYS), "{}", desk.look());
    // In vain, and the person has put the window away meanwhile.
    desk.app.hide(desk.now);
    desk.wait(1.0);
    desk.messages();
    desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", LOCKED))), 0, desk.now);
    assert_eq!(desk.messages(), [tell("connected", "Das hat nicht geklappt", "Das iPhone ist gesperrt oder nicht in der Nähe", "")]);
}

#[test]
fn nothing_offers_a_picture_that_is_there_already() {
    let mut desk = Desk::ready(1.0);
    desk.waits();
    desk.wait(20.0);
    desk.messages();
    desk.message(here());
    // It was away only for a moment, so nobody is welcomed, and the button would stay in the list of Windows.
    desk.header(Status::Running);
    desk.app.picture((1284, 2778), desk.now);
    desk.wait(0.5);
    assert_eq!(desk.messages(), [Effect::Untell("connected".into())]);
    assert_eq!(desk.message(here()), [], "it came too late");
    desk.app.message_pressed(desk.now);
    assert_eq!(desk.errands(), []);
    // After a longer time the welcome takes its place.
    desk.waits();
    desk.wait(700.0);
    desk.message(here());
    desk.header(Status::Running);
    desk.app.picture((1284, 2778), desk.now);
    desk.wait(0.5);
    let said = desk.messages();
    assert!(matches!(&said[..], [Effect::Tell(m)] if m.tag == "connected" && m.button.is_empty()), "{said:?}");
}

// ---- Everything has its place

/// Each iPhone at each size, on each monitor and in both languages.
#[test]
fn nothing_covers_anything_else_on_the_waiting_screen() {
    let letters = Lettering::new().unwrap();
    for language in [Language::German, Language::English] {
        for (scale, size) in [(1.0, 0.4), (1.0, 1.0), (1.5, 0.6), (1.5, 1.3), (2.0, 0.8), (3.0, 1.0)] {
            for picture in [(1284, 2778), (1206, 2622), (750, 1334), (2778, 1284)] {
                let (settings, monitors) = (Settings { size, ..Default::default() }, vec![monitor(0.0, 7680.0, 4320.0, scale)]);
                let mut desk = Desk::with(settings.clone(), monitors.clone());
                desk.app = App::new(settings, Env { language, ..env() }, monitors, letters.clone(), desk.now);
                desk.connect(picture);
                desk.wants(Wanted::Soon);
                desk.wait(16.0);
                let mut hints: Vec<_> = language.words().reasons.iter().map(|r| Some(r.0)).collect();
                hints.push(None);
                for hint in hints {
                    if let Some(why) = hint {
                        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", why))), 0, desk.now);
                        desk.offers(true);
                    } else {
                        desk.waits();
                    }
                    let all = desk.app.buttons(desk.now);
                    let of = |p| all.iter().find(|b| b.0 == Control::Waiting(p)).map(|b| b.2);
                    let [mut art, text, code, said, state] = desk.app.waiting_rest(desk.now);
                    let (help, close) = (of(Press::Help).unwrap(), of(Press::Window(Button::Close)).unwrap());
                    let screen = desk.picture().inset(-1.0);
                    let case = format!("{language:?} {scale} {size} {picture:?} {hint:?} {art:?} {text:?} {code:?} {said:?} {state:?} {help:?} {screen:?}");
                    assert!(art.h > 0.25 * art.w, "the drawing can be recognised: {case}");
                    assert!(close.bottom() <= art.y + 0.15 * art.h && inside(screen, close), "{case}");
                    for next in [text, code, said, of(Press::Connect).unwrap_or(state), help] {
                        assert!(art.bottom() <= next.y + 0.5 && inside(screen, next), "{case}");
                        art = next;
                    }
                }
            }
        }
    }
}

fn inside(outer: Rect, r: Rect) -> bool {
    r.x >= outer.x && r.y >= outer.y && r.right() <= outer.right() && r.bottom() <= outer.bottom()
}

#[test]
fn an_iphone_that_leaves_while_it_lies_on_its_side_leaves_an_upright_screen() {
    let mut desk = Desk::ready(1.0);
    let upright = desk.picture();
    desk.app.picture((2778, 1284), desk.now);
    desk.wait(2.0);
    assert!(desk.picture().w > desk.picture().h);
    for status in [Status::Interrupted, Status::Asleep] {
        desk.header(status);
        desk.wait(2.0);
        assert!(desk.picture().w > desk.picture().h, "its last picture still lies there: {status:?}");
    }
    desk.waits();
    desk.wait(2.0);
    let after = desk.picture();
    assert!((after.w - upright.w).abs() <= 1.0 && (after.h - upright.h).abs() <= 1.0, "{after:?}");
    desk.header(Status::Running);
    desk.app.picture((2778, 1284), desk.now);
    desk.wait(2.0);
    assert!(desk.picture().w > desk.picture().h, "and comes back as it lies");
}

// ---- A picture without Bluetooth

#[test]
fn whatever_a_person_tries_first_without_bluetooth_the_drawer_says_what_is_missing() {
    let tries: [fn(&mut Desk); 5] = [
        |d| d.click(Contact::Left, d.on(0.5, 0.5)),
        |d| d.click(Contact::Touch(1), d.on(0.5, 0.5)),
        |d| d.app.wheel(d.on(0.5, 0.5), -1.0, Wheel::Upright, false, d.now),
        |d| _ = d.key(A.0, A.1, true),
        |d| d.click(Contact::Left, d.button(Control::Bar(mirrorhand::bar::Button::Home))),
    ];
    for (i, attempt) in tries.into_iter().enumerate() {
        let mut desk = Desk::ready(1.0);
        desk.point_at_bar();
        desk.bluetooth(false);
        assert!(!desk.look().contains(NO_TOUCH));
        attempt(&mut desk);
        desk.wait(0.3);
        assert!(desk.look().contains(NO_TOUCH), "try {i}");
        assert_eq!(desk.sent(), Vec::<Command>::new(), "try {i}");
        desk.key(A.0, A.1, false);
    }
}

#[test]
fn the_drawer_at_rest_says_that_there_is_only_a_picture() {
    let mut desk = Desk::ready(1.0);
    let says = |d: &Desk| d.look().contains("notice: None, song: None, state: \"Nur Bild\", alert: true");
    assert!(!says(&desk));
    desk.bluetooth(false);
    assert!(!says(&desk), "a short interruption is not worth a word");
    desk.wait(12.0);
    assert!(says(&desk) && !desk.look().contains(NO_TOUCH));
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.contact(Contact::Left, Phase::Up, at);
    desk.wait(0.5);
    assert!(!says(&desk) && desk.look().contains(NO_TOUCH));
    desk.wait(6.0);
    assert!(says(&desk));
    desk.bluetooth(true);
    assert!(!says(&desk));
}
