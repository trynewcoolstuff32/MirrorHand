// SPDX-License-Identifier: FSL-1.1-MIT
//! Two connections: Bluetooth carries the touches, the Wi-Fi carries the picture. The person sees which one is missing.

use crate::desk::{A, Desk, env, monitor, state};
use mirrorhand::api::{Errand, Word};
use mirrorhand::app::{App, Contact, Control, Effect, Env, Message, Wheel};
use mirrorhand::control::{Command, Mode, News, Phase, Refusal, State};
use mirrorhand::frames::{Header, Status};
use mirrorhand::geometry::{Rect, point};
use mirrorhand::settings::Settings;
use mirrorhand::text::Lettering;
use mirrorhand::waiting::Press;
use mirrorhand::words::Language;
use serde_json::json;

const PAIR: &str = "koppeln: Tippe am iPhone in Einstellungen > Bluetooth auf «Kitchen PC»";
const COME_NEAR: &str = "Schalte am iPhone Bluetooth ein";
const SAME_WIFI: &str = "ins gleiche WLAN";
const NO_TOUCH: &str = "Steuerung fehlt: Bluetooth am iPhone einschalten";

/// Shown, waiting for an iPhone, and the receiver has written the code as it always does.
fn waiting(settings: Settings) -> Desk {
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.app.named("Kitchen PC".into());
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
        self.app.header(&Header { status: Status::Waiting, count: 1, pin: "4812".into(), ..Default::default() }, self.now);
    }

    fn bluetooth(&mut self, there: bool) {
        self.state(State { bluetooth: there, ..state(if there { Mode::Ready } else { Mode::Offline }) });
    }

    /// How far touches and picture are.
    fn steps(&self) -> Vec<String> {
        let look = self.look();
        look.split("step: ").skip(1).map(|part| part.split(',').next().unwrap().to_owned()).filter(|s| !s.starts_with('"')).collect()
    }

    fn press(&mut self, press: Press) {
        let at = self.button(Control::Waiting(press));
        self.click(Contact::Left, at);
        self.wait(0.4);
    }

    /// How far the lines of touches and picture are open.
    fn open(&self) -> Vec<f32> {
        self.look().split("open: ").skip(1).filter_map(|part| part.split(',').next().unwrap().parse().ok()).collect()
    }
}

// ---- The two lines

#[test]
fn each_line_says_how_far_its_connection_is() {
    let mut desk = waiting(known());
    assert_eq!(desk.steps(), ["Starts", "Waits"], "nobody has said anything about Bluetooth yet");
    desk.bluetooth(false);
    assert_eq!(desk.steps(), ["Waits", "Waits"]);
    desk.bluetooth(true);
    assert_eq!(desk.steps(), ["Done", "Waits"]);
    for (status, step) in [(Status::Connecting, "Connects"), (Status::Asleep, "Locked"), (Status::Missing, "Starts")] {
        desk.header(status);
        desk.collect();
        assert_eq!(desk.steps(), ["Done", step]);
        assert!(!desk.has(Control::Waiting(Press::Picture)), "there is nothing to do for the person");
    }
    desk.app.news(News::Lost, desk.now);
    desk.collect();
    assert_eq!(desk.steps()[0], "Starts");
}

#[test]
fn a_line_that_waits_says_what_to_do_and_a_second_click_closes_it() {
    let mut desk = waiting(known());
    desk.bluetooth(false);
    assert_eq!(desk.open(), [0.0, 0.0]);
    desk.press(Press::Control);
    assert_eq!(desk.open(), [1.0, 0.0]);
    assert!(desk.look().contains(COME_NEAR));
    desk.press(Press::Picture);
    assert_eq!(desk.open(), [0.0, 1.0], "one at a time");
    assert!(desk.look().contains(SAME_WIFI));
    desk.press(Press::Picture);
    assert_eq!(desk.open(), [0.0, 0.0]);
    let at = desk.button(Control::Waiting(Press::Control));
    desk.click(Contact::Touch(1), at);
    desk.wait(0.4);
    assert_eq!(desk.open(), [1.0, 0.0], "a finger can do it as well");
    desk.click(Contact::Right, at);
    desk.wait(0.4);
    assert_eq!(desk.open(), [1.0, 0.0]);
    desk.bluetooth(true);
    assert_eq!(desk.open(), [0.0, 0.0], "it has helped");
    assert!(!desk.has(Control::Waiting(Press::Control)) && desk.has(Control::Waiting(Press::Picture)));
    assert!(desk.sent().is_empty());
}

#[test]
fn the_first_time_it_says_how_to_pair_and_under_which_name() {
    let mut desk = waiting(Settings::default());
    desk.bluetooth(false);
    desk.press(Press::Control);
    assert!(desk.look().contains(PAIR) && !desk.look().contains(COME_NEAR));
    desk.app.named(String::new());
    assert!(desk.look().contains("Bluetooth auf diesen PC"), "without a name there are no empty quotation marks");
    desk.effects.clear();
    desk.bluetooth(true);
    desk.bluetooth(false);
    assert!(desk.look().contains(COME_NEAR) && !desk.look().contains("koppeln"));
    let saved: Vec<_> = desk.effects.iter().filter_map(|e| if let Effect::Save(s) = e { Some(s.paired) } else { None }).collect();
    assert_eq!(saved, [true], "it still knows that tomorrow, and writes it once");
}

#[test]
fn a_line_that_is_dragged_takes_the_window_along() {
    for contact in [Contact::Left, Contact::Touch(1)] {
        let mut desk = waiting(known());
        let (at, before) = (desk.button(Control::Waiting(Press::Picture)), desk.scene().phone);
        desk.swipe(contact, at, at + point(-160.0, 40.0));
        desk.wait(1.0);
        let after = desk.scene().phone;
        assert!((after.x - before.x + 160.0).abs() < 2.0 && (after.y - before.y - 40.0).abs() < 2.0, "{before:?} {after:?}");
        assert_eq!(desk.open(), [0.0, 0.0]);
    }
}

#[test]
fn without_the_service_there_is_only_its_error() {
    let mut desk = waiting(known());
    desk.header(Status::Missing);
    desk.app.service(mirrorhand::service::News::Ended(3, "No module named 'winrt'".into()));
    desk.wait(40.0);
    assert!(desk.look().contains("winrt"));
    for press in [Press::Control, Press::Picture, Press::Help] {
        assert!(!desk.has(Control::Waiting(press)));
    }
}

// ---- The link

#[test]
fn who_does_not_find_mirrorhand_in_the_list_gets_help_after_a_while() {
    let help = Control::Waiting(Press::Help);
    let mut desk = waiting(known());
    desk.wait(28.0);
    assert!(!desk.has(help));
    desk.wait(2.0);
    assert!(desk.has(help));
    desk.press(Press::Help);
    assert_eq!(desk.errands(), [Errand::Studio("doctor")]);
    let refused = Err(Refusal::new("NO_ANSWER", ""));
    desk.app.word(Word::Done(1, Errand::Studio("doctor"), refused), 0, desk.now);
    desk.wait(0.5);
    assert!(desk.look().contains("Es kam keine Antwort"), "a click that does nothing would be one more riddle");
    // Whoever comes back later begins to look for it only then.
    desk.app.hide(desk.now);
    desk.wait(100.0);
    desk.app.show(desk.now);
    desk.wait(5.0);
    assert!(!desk.has(help));
    desk.wait(26.0);
    assert!(desk.has(help));
    desk.header(Status::Connecting);
    desk.wait(1.0);
    assert!(!desk.has(help));
}

// ---- The button

const UNLOCK: &str = "Entsperre zuerst dein iPhone";
const STAYS: &str = "Lass das iPhone entsperrt";
const IN_VAIN: &str = "Das iPhone ist gesperrt oder nicht in der Nähe. Starte es am iPhone.";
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
    let mut desk = waiting(known());
    desk.bluetooth(true);
    desk.offers(false);
    desk.errands();
    assert_eq!(desk.steps(), ["Done", "Waits"]);
    desk.press(Press::Picture);
    desk.press(Press::Picture);
    assert_eq!(desk.errands(), [], "without a way it only says what to do");
    desk.offers(true);
    assert_eq!((desk.steps(), desk.open()), (vec!["Done".to_owned(), "Offers".to_owned()], vec![0.0, 1.0]));
    assert!(desk.look().contains(UNLOCK), "that has to be read before the button is pressed");
    assert_eq!(desk.name_of(Press::Picture), "Bild · WLAN: Verbinden");
    desk.press(Press::Picture);
    assert_eq!(desk.errands(), [Errand::Connect]);
    assert_eq!(desk.steps()[1], "Connects");
    assert!(desk.look().contains(STAYS) && !desk.has(Control::Waiting(Press::Picture)), "once is enough");
    desk.wait(38.0);
    assert!(!desk.has(Control::Waiting(Press::Help)), "it is on its way");
    desk.header(Status::Running);
    desk.app.picture((1284, 2778), desk.now);
    desk.app.word(Word::Done(1, Errand::Connect, Ok(json!({}))), 0, desk.now);
    desk.wait(1.0);
    assert!(desk.look().contains("waiting: None"));
    desk.waits();
    desk.offers(false);
    desk.wait(1.0);
    assert_eq!((desk.steps()[1].as_str(), desk.open()), ("Waits", vec![0.0, 0.0]), "nothing of it is left");
}

#[test]
fn a_mirroring_that_did_not_start_is_said_and_the_person_does_it_on_the_iphone() {
    let mut desk = waiting(known());
    desk.bluetooth(true);
    let fails = |desk: &mut Desk| {
        desk.press(Press::Picture);
        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", LOCKED))), 0, desk.now);
        desk.wait(0.5);
        assert!(desk.look().contains(IN_VAIN) && !desk.look().contains(LOCKED));
    };
    desk.offers(true);
    fails(&mut desk);
    assert_eq!(desk.steps()[1], "Offers", "it can be tried again");
    fails(&mut desk);
    desk.offers(false);
    assert!(desk.look().contains(IN_VAIN), "the service has forgotten the way, but the person still needs to know");
    desk.press(Press::Picture);
    assert!(!desk.look().contains(IN_VAIN) && desk.open() == [0.0, 0.0]);
    // The person was quicker.
    desk.offers(true);
    fails(&mut desk);
    desk.header(Status::Connecting);
    desk.wait(0.5);
    desk.waits();
    desk.offers(false);
    assert!(!desk.look().contains(IN_VAIN));
    // A service that is gone offers nothing.
    desk.offers(true);
    desk.app.news(News::Lost, desk.now);
    desk.wait(0.5);
    assert_eq!(desk.steps(), ["Starts", "Waits"]);
}

#[test]
fn a_reason_nobody_has_translated_is_said_as_it_came() {
    let mut desk = waiting(known());
    let mut fails = |code, detail| {
        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new(code, detail))), 0, desk.now);
        desk.wait(0.5);
        desk.look()
    };
    assert!(fails("CONNECT_FAILED", "the moon is in the way.").contains("The moon is in the way. Starte es am iPhone"));
    assert!(fails("CONNECT_FAILED", "").contains("Das hat nicht geklappt. Starte es am iPhone"));
    assert!(fails("BUSY", "Claude is at work").contains("Claude is at work. Starte es am iPhone"));
}

#[test]
fn the_code_stays_visible_when_the_person_has_to_do_it_by_hand() {
    for language in [Language::German, Language::English] {
        for (english, own) in language.words().reasons {
            let mut desk = waiting(known());
            desk.app.environment(Env { language, ..env() }, vec![monitor(0.0, 3840.0, 2160.0, 1.0)], desk.now);
            desk.bluetooth(true);
            desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", english))), 0, desk.now);
            desk.wait(1.0);
            assert!(desk.look().contains(own));
            assert!(desk.app.waiting_rest(desk.now).1.is_some(), "{own}");
        }
    }
}

#[test]
fn why_bluetooth_is_of_no_use_is_said_wherever_it_is_missing() {
    const REASONS: [(&str, &str); 2] = [("another", "Verbunden ist ein anderes iPhone."), ("unclear", "Mehrere iPhones sind verbunden. Schalte Bluetooth")];
    for (code, words) in REASONS {
        let mut desk = waiting(known());
        let why = |desk: &mut Desk, code: &str| {
            desk.app.news(News::WhyNot(code.into()), desk.now);
            desk.wait(0.5);
        };
        why(&mut desk, code);
        assert!(!desk.look().contains(words), "without the other part nobody can know");
        desk.bluetooth(false);
        for passing in ["", "unwanted", "something new"] {
            why(&mut desk, passing);
            assert!(!desk.look().contains(words) && desk.open() == [0.0, 0.0], "{passing}");
        }
        why(&mut desk, code);
        assert!(desk.look().contains(words) && desk.open() == [1.0, 0.0], "nobody has to ask for it");
        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", LOCKED))), 0, desk.now);
        desk.wait(0.5);
        assert_eq!(desk.open(), [0.0, 1.0], "one at a time");
        desk.bluetooth(true);
        desk.bluetooth(false);
        desk.wait(0.5);
        assert!(!desk.look().contains(words), "next time the reason may be another one");
        // With the picture there, the drawer says it at the first touch.
        let mut desk = Desk::ready(1.0);
        desk.bluetooth(false);
        why(&mut desk, code);
        desk.wait(9.0);
        desk.app.news(News::Refused("NO_BLUETOOTH".into()), desk.now);
        desk.wait(0.5);
        assert!(desk.look().contains(words));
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
    for (language, name) in [(Language::German, "DESKTOP-ABCDEFG"), (Language::English, "Kitchen PC of a large family with a long name")] {
        for (scale, size) in [(1.0, 0.4), (1.0, 1.0), (1.5, 0.6), (1.5, 1.3), (2.0, 0.8), (3.0, 1.0)] {
            for picture in [(1284, 2778), (1206, 2622), (750, 1334), (2778, 1284)] {
                for (press, offers) in [(None, false), (Some(Press::Control), false), (Some(Press::Picture), false), (None, true)] {
                    let (settings, monitors) = (Settings { size, ..Default::default() }, vec![monitor(0.0, 7680.0, 4320.0, scale)]);
                    let mut desk = Desk::with(settings.clone(), monitors.clone());
                    desk.app = App::new(settings, Env { language, ..env() }, monitors, letters.clone(), desk.now);
                    desk.app.named(name.into());
                    desk.connect(picture);
                    desk.waits();
                    desk.bluetooth(false);
                    desk.now += 31.0;
                    desk.wait(1.0);
                    if let Some(press) = press {
                        desk.press(press);
                    }
                    if offers {
                        desk.offers(true);
                        // The longest of the sentences, with the button back again.
                        let why = "MirrorHand is not visible in the network, or there are other AirPlay receivers than before";
                        desk.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", why))), 0, desk.now);
                        desk.wait(0.5);
                    }
                    let of = |p| desk.app.buttons(desk.now).into_iter().find(|b| b.0 == Control::Waiting(p)).unwrap().2;
                    let [control, shown, help] = [Press::Control, Press::Picture, Press::Help].map(of);
                    let (steps, pin) = desk.app.waiting_rest(desk.now);
                    let case = format!("{language:?} {scale} {size} {picture:?} {press:?} {offers} {steps:?} {pin:?} {control:?} {shown:?} {help:?}");
                    let screen = desk.picture().inset(-1.0);
                    let mut above = steps;
                    for next in pin.into_iter().chain([control, shown, help]) {
                        assert!(above.bottom() <= next.y + 0.5, "{case}");
                        above = next;
                    }
                    assert!(inside(screen, steps) && inside(screen, control) && inside(screen, help), "{case}");
                    assert!(press.is_some() || offers || pin.is_some(), "the code can always be read until somebody wants to know more: {case}");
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
