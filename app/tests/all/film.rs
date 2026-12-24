// SPDX-License-Identifier: FSL-1.1-MIT
//! The iPhone sends only a video, in the shape of a television. The window stays calm, and nothing wrong is touched.

use std::path::PathBuf;

use crate::desk::{A, Desk, finger, monitor, state};
use mirrorhand::api::Errand;
use mirrorhand::app::{Contact, Control, Wheel};
use mirrorhand::content::Content;
use mirrorhand::control::{Ask, Button, Command, Mode, Phase};
use mirrorhand::drawer::Press;
use mirrorhand::frames::{Header, Status};
use mirrorhand::geometry::{Rect, point};
use mirrorhand::settings::Settings;
use serde_json::json;

/// What a real iPhone sent, in this order.
const UPRIGHT: (u32, u32) = (666, 1440);
const VIDEO: (u32, u32) = (2560, 1440);
/// The same iPhone when somebody turns it.
const TURNED: (u32, u32) = (2560, 1184);

const HINT: &str = "Das iPhone zeigt gerade nur das Video.";

fn desk(first: (u32, u32)) -> Desk {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 1.5)]);
    desk.connect(first);
    desk
}

impl Desk {
    fn shows(&mut self, size: (u32, u32)) {
        self.app.picture(size, self.now);
        self.collect();
    }

    fn says(&self, text: &str) -> bool {
        self.look().contains(text)
    }

    fn name(&mut self, status: Status, name: &str) {
        self.app.header(&Header { status, count: 1, name: name.into(), ..Default::default() }, self.now);
    }

    /// Whether the window follows this picture, and shows all of it if it does not.
    fn follows(&mut self, size: (u32, u32)) -> bool {
        self.shows(size);
        self.wait(1.5);
        let p = self.picture();
        let follows = (p.w / p.h / (size.0 as f32 / size.1 as f32) - 1.0).abs() < 0.01;
        assert_eq!(self.look().contains("film: true"), !follows);
        follows
    }
}

// ---- The window stays calm

#[test]
fn nothing_moves_when_a_video_begins_and_when_it_ends() {
    let mut desk = desk(UPRIGHT);
    let (scene, place) = (desk.scene(), desk.picture());
    for size in [VIDEO, UPRIGHT, VIDEO, (1440, 1440), VIDEO, UPRIGHT] {
        desk.shows(size);
        for _ in 0..60 {
            assert_eq!((desk.picture(), desk.scene().phone, desk.scene().stage), (place, scene.phone, None), "{size:?}");
            desk.wait(0.02);
        }
        assert_eq!(desk.look().contains("film: true"), size != UPRIGHT);
    }
}

#[test]
fn an_iphone_that_is_really_turned_turns_the_window() {
    let mut desk = desk(UPRIGHT);
    let before = desk.picture();
    assert!(desk.follows(TURNED) && !desk.says(HINT));
    let at = desk.on(0.1, 0.2);
    desk.sent();
    desk.click(Contact::Left, at);
    assert_eq!(finger(&desk.sent()[0]).unwrap(), (1, Phase::Down, 8000, 1000), "its coordinates turn as well");
    let lying = desk.picture();
    assert!(!desk.follows(VIDEO));
    assert_eq!(desk.picture(), lying, "a video leaves it on its side");
    assert!(desk.says(HINT) && !desk.has(Control::Drawer(Press::Large)), "larger it does not get");
    assert!(desk.follows(TURNED) && desk.follows(UPRIGHT));
    let after = desk.picture();
    assert!((after.w - before.w).abs() <= 1.0 && (after.h - before.h).abs() <= 1.0);
}

#[test]
fn an_older_iphone_has_the_shape_of_a_television_itself() {
    let mut old = desk((750, 1334));
    assert!(old.follows((1334, 750)) && old.follows((750, 1334)));
    assert!(old.follows(VIDEO), "nobody can tell the two apart");
    assert!(!old.follows((1440, 1440)));
    let mut tablet = desk((1080, 1440));
    assert!(tablet.follows((1440, 1080)) && !tablet.follows(VIDEO));
}

#[test]
fn a_first_picture_that_was_a_video_is_forgotten_with_the_first_upright_one() {
    let mut desk = desk(VIDEO);
    assert!(desk.picture().w > desk.picture().h);
    assert!(desk.follows(UPRIGHT));
    assert!(!desk.follows(VIDEO));
    assert!(desk.follows(TURNED));
}

#[test]
fn the_shape_is_known_beyond_the_connection_but_not_for_another_iphone() {
    let mut desk = desk(UPRIGHT);
    let place = desk.picture();
    assert!(!desk.follows(VIDEO));
    desk.name(Status::Missing, "");
    desk.wait(2.0);
    assert_eq!(desk.picture(), place);
    desk.name(Status::Running, "Test iPhone");
    assert!(!desk.follows(VIDEO), "the same iPhone, still with its video");
    assert_eq!(desk.picture(), place);
    desk.name(Status::Missing, "");
    desk.wait(2.0);
    desk.name(Status::Running, "Old iPhone");
    assert!(desk.follows((750, 1334)) && desk.follows((1334, 750)));
    // A new iPhone often gets the name of the old one.
    desk.name(Status::Missing, "");
    desk.wait(2.0);
    desk.name(Status::Running, "Old iPhone");
    assert!(desk.follows(UPRIGHT) && !desk.follows(VIDEO));
}

// ---- The hint and the large video

#[test]
fn it_says_once_what_this_is_and_again_when_a_hand_comes() {
    let mut desk = desk(UPRIGHT);
    desk.shows(VIDEO);
    desk.wait(1.0);
    assert!(desk.says(HINT) && desk.has(Control::Drawer(Press::Large)));
    desk.wait(6.0);
    assert!(!desk.has(Control::Drawer(Press::Large)));
    desk.shows((1440, 1440));
    desk.wait(1.0);
    assert!(!desk.has(Control::Drawer(Press::Large)), "it is still the same time");
    let over = desk.on(0.5, 0.3);
    desk.app.hover(Some(over), desk.now);
    desk.wait(1.0);
    assert!(desk.has(Control::Drawer(Press::Large)));
    desk.wait(5.0);
    assert!(!desk.has(Control::Drawer(Press::Large)), "a mouse that lies there does not keep it");
    desk.shows(UPRIGHT);
    desk.wait(1.0);
    desk.shows(VIDEO);
    desk.wait(1.0);
    assert!(desk.has(Control::Drawer(Press::Large)), "a new video");
    desk.shows(UPRIGHT);
    desk.wait(1.0);
    assert!(!desk.has(Control::Drawer(Press::Large)));
}

/// The phone at the right edge of the monitor, where most people leave it, with a video.
fn at_the_edge() -> (Desk, Rect) {
    let mut desk = desk(UPRIGHT);
    let from = desk.point_at_bar();
    desk.swipe(Contact::Left, from, from + point(4000.0, -300.0));
    desk.wait(1.0);
    let place = desk.picture();
    desk.shows(VIDEO);
    desk.wait(1.0);
    (desk, place)
}

fn press(desk: &mut Desk, press: Press) {
    let at = desk.button(Control::Drawer(press));
    desk.click(Contact::Left, at);
    desk.wait(1.5);
}

#[test]
fn the_video_gets_large_and_the_phone_finds_back_to_its_place() {
    for by_button in [true, false] {
        let (mut desk, place) = at_the_edge();
        press(&mut desk, Press::Large);
        let large = desk.picture();
        assert!((large.w / large.h - 1440.0 / 666.0).abs() < 0.01, "as an iPhone on its side");
        assert!(large.right() <= 3840.0 && large.y >= 0.0);
        if by_button {
            press(&mut desk, Press::Small);
            assert!(!desk.has(Control::Drawer(Press::Small)) && desk.has(Control::Drawer(Press::Large)));
        } else {
            desk.shows(UPRIGHT);
            desk.wait(1.5);
        }
        assert_eq!(desk.picture(), place);
        assert!(desk.sent().iter().all(|c| finger(c).is_none()), "none of this touches the iPhone");
    }
}

#[test]
fn a_window_that_was_moved_meanwhile_is_not_pulled_back() {
    let (mut desk, place) = at_the_edge();
    press(&mut desk, Press::Large);
    let from = desk.point_at_bar();
    desk.swipe(Contact::Left, from, from + point(-1500.0, 200.0));
    desk.wait(1.0);
    let moved = desk.picture().center();
    desk.shows(UPRIGHT);
    desk.wait(1.5);
    let now = desk.picture();
    assert!((now.center().x - moved.x).abs() < 2.0 && now.x < place.x - 500.0);
    assert!((now.w - place.w).abs() < 1.0);
}

#[test]
fn a_connection_that_ends_leaves_no_large_window_behind() {
    let (mut desk, place) = at_the_edge();
    press(&mut desk, Press::Large);
    desk.header(Status::Missing);
    desk.wait(1.5);
    assert_eq!(desk.picture(), place);
}

// ---- Touches

#[test]
fn only_the_middle_of_the_video_can_be_tapped_and_it_is_the_middle_of_the_iphone() {
    for contact in [Contact::Left, Contact::Touch(3), Contact::Pen] {
        for large in [false, true] {
            let mut desk = desk(UPRIGHT);
            desk.shows(VIDEO);
            desk.wait(1.0);
            if large {
                press(&mut desk, Press::Large);
            }
            desk.sent();
            for (x, y) in [(0.1, 0.5), (0.9, 0.5), (0.5, 0.9), (0.2, 0.2)] {
                let at = desk.on(x, y);
                desk.click(contact, at);
                assert_eq!(desk.sent(), [], "{contact:?} at {x} {y}");
            }
            let at = desk.on(0.45, 0.52);
            desk.click(contact, at);
            let fingers: Vec<_> = desk.sent().iter().filter_map(finger).collect();
            assert_eq!(fingers, [(1, Phase::Down, 5000, 5000), (1, Phase::Up, 5000, 5000)], "{contact:?}, large: {large}");
        }
    }
}

#[test]
fn swipes_and_wheels_on_the_video_go_nowhere_but_say_why() {
    let mut desk = desk(UPRIGHT);
    desk.shows(VIDEO);
    desk.wait(8.0);
    desk.sent();
    let (from, to) = (desk.on(0.5, 0.52), desk.on(0.5, 0.30));
    for contact in [Contact::Left, Contact::Touch(1)] {
        desk.swipe(contact, from, to);
        desk.swipe(contact, from, from + point(30.0, 0.0));
    }
    desk.click(Contact::Right, from);
    assert_eq!(desk.sent(), []);
    assert!(desk.has(Control::Drawer(Press::Large)));
    desk.wait(6.0);
    for wheel in [Wheel::Upright, Wheel::Sideways, Wheel::Pinch] {
        desk.app.wheel(from, 1.0, wheel, false, desk.now);
        desk.wait(0.5);
    }
    assert_eq!(desk.sent(), []);
    assert!(desk.has(Control::Drawer(Press::Large)));
}

#[test]
fn back_and_home_work_from_the_edges_and_from_the_bar() {
    for large in [false, true] {
        let mut desk = desk(UPRIGHT);
        desk.shows(VIDEO);
        desk.wait(1.0);
        if large {
            press(&mut desk, Press::Large);
        }
        desk.sent();
        let (p, m) = (desk.picture(), 15.0);
        let first = |desk: &mut Desk| desk.sent().iter().find_map(finger);
        // Not where the drawer has its handle.
        let (high, below) = (p.y + 0.2 * p.h, point(p.center().x, p.bottom() + m));
        let (left, right) = (point(p.x - m, high), point(p.right() + m, high));
        desk.swipe(Contact::Left, left, p.center());
        assert_eq!(first(&mut desk), Some((1, Phase::Down, 0, 2000)));
        desk.swipe(Contact::Touch(1), below, p.center());
        assert_eq!(first(&mut desk), Some((1, Phase::Down, 5000, 10000)));
        desk.swipe(Contact::Left, right, p.center());
        desk.click(Contact::Touch(1), left);
        assert_eq!(desk.sent(), [], "in some apps the next thing comes from there, and a tap at an edge meant something visible");
        desk.click(Contact::Middle, p.center());
        assert_eq!(desk.sent(), [Command::Press(Button::Home)]);
        desk.key(A.0, A.1, true);
        assert!(matches!(desk.sent()[..], [Command::Keys { .. }]), "keys have no place");
    }
}

#[test]
fn what_lies_on_the_glass_is_lifted_when_the_video_begins_and_when_it_ends() {
    let mut desk = desk(UPRIGHT);
    for size in [VIDEO, UPRIGHT] {
        let start = if size == VIDEO { desk.on(0.4, 0.6) } else { point(desk.picture().x - 10.0, desk.on(0.0, 0.2).y) };
        desk.contact(Contact::Left, Phase::Down, start);
        desk.wait(0.05);
        desk.contact(Contact::Left, Phase::Move, start + point(60.0, 0.0));
        assert_eq!(desk.fingers.len(), 1);
        desk.shows(size);
        desk.wait(0.05);
        assert!(desk.fingers.is_empty());
        desk.contact(Contact::Left, Phase::Move, start + point(90.0, 0.0));
        desk.contact(Contact::Left, Phase::Up, start + point(90.0, 0.0));
        assert!(desk.fingers.is_empty());
        desk.wait(1.0);
    }
}

// ---- What else has a place on the picture

#[test]
fn files_have_no_place_and_a_question_no_frame() {
    let mut desk = desk(UPRIGHT);
    desk.shows(VIDEO);
    desk.wait(1.0);
    desk.errands();
    let at = desk.on(0.3, 0.6);
    desk.app.dropped(Content::Files(vec![PathBuf::from("a.pdf")]), at, desk.now);
    assert_eq!(desk.errands(), [Errand::Share { files: vec!["a.pdf".into()], at: None }]);
    let ask = Ask { id: json!(1), text: "?".into(), yes: String::new(), no: String::new(), area: Some([0.1, 0.8, 0.3, 0.9]), ..Default::default() };
    let mut asks = state(Mode::Approval);
    asks.ask = Some(ask);
    desk.state(asks);
    assert!(desk.has(Control::Drawer(Press::Yes)) && desk.look().contains("frame: None"));
    desk.shows(UPRIGHT);
    desk.wait(1.0);
    assert!(!desk.look().contains("frame: None"));
}
