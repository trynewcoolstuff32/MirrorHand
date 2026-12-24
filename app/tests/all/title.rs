// SPDX-License-Identifier: FSL-1.1-MIT
//! The upper edge with the three buttons that every window has, and the line at the lower edge that means Home. Neither
//! may take anything away from the iPhone.

use crate::desk::{Desk, IPHONE, env, finger, monitor};
use mirrorhand::app::{Choice, Contact, Control, Effect, Env};
use mirrorhand::bar::{BUTTONS, Button as B};
use mirrorhand::control::{Button, Command, Phase};
use mirrorhand::frames::Status;
use mirrorhand::geometry::{Point, point};
use mirrorhand::keys::Shortcut;
use mirrorhand::place::Monitor;
use mirrorhand::settings::Settings;
use mirrorhand::words::Language;

const HANDS: [Contact; 3] = [Contact::Left, Contact::Pen, Contact::Touch(7)];

fn press(desk: &mut Desk, button: B) {
    desk.point_at_bar();
    let at = desk.button(Control::Bar(button));
    desk.click(Contact::Left, at);
    desk.wait(1.0);
}

fn name(desk: &Desk, button: B) -> String {
    desk.app.buttons(desk.now).into_iter().find(|b| b.0 == Control::Bar(button)).expect("it is there").1
}

/// The laptop on which the usual size is the largest already, and a large monitor.
fn laptop() -> Monitor {
    monitor(0.0, 2880.0, 1800.0, 2.0)
}

fn large() -> Monitor {
    monitor(0.0, 3440.0, 1440.0, 1.0)
}

fn on(monitor: Monitor) -> Desk {
    let mut desk = Desk::with(Settings::default(), vec![monitor]);
    desk.connect(IPHONE);
    desk
}

/// How much of the height between the upper edge and the taskbar the phone and its bar fill.
fn fills(desk: &Desk, monitor: Monitor) -> f32 {
    (desk.scene().phone.bottom() - desk.scene().bar.y) / monitor.work.h
}

// ---- When the bar is there

#[test]
fn only_the_upper_edge_brings_the_bar() {
    let mut desk = Desk::ready(1.0);
    for place in [point(0.5, 0.5), point(0.5, 0.99), point(0.01, 0.5), point(0.5, 0.15)] {
        let at = desk.on(place.x, place.y);
        desk.app.hover(Some(at), desk.now);
        desk.wait(2.0);
        assert_eq!(desk.scene().bar_seen, 0.0, "{place:?}");
    }
    let edge = [desk.on(0.5, 0.0) + point(0.0, 5.0), desk.on(0.5, 0.0) - point(0.0, 8.0), desk.scene().bar.center()];
    for at in edge {
        desk.app.hover(Some(at), desk.now);
        desk.wait(0.4);
        assert_eq!(desk.scene().bar_seen, 1.0, "{at:?}");
        let away = desk.on(0.5, 0.5);
        desk.app.hover(Some(away), desk.now);
        desk.wait(1.0);
        assert_eq!(desk.scene().bar_seen, 0.0);
    }
}

#[test]
fn a_bar_that_is_not_there_has_no_buttons_to_press() {
    let mut desk = Desk::ready(1.0);
    for button in [B::Minimize, B::Large, B::Close] {
        let (at, before) = (desk.button(Control::Bar(button)), desk.picture());
        desk.click(Contact::Left, at);
        desk.wait(1.0);
        assert!(!desk.app.hidden() && desk.picture() == before && !desk.effects.contains(&Effect::Quit), "{button:?}");
    }
}

#[test]
fn a_tap_on_the_frame_above_the_picture_brings_it_for_a_finger() {
    for x in [0.02, 0.3, 0.5, 0.98] {
        let mut desk = Desk::ready(1.0);
        let frame = desk.on(x, 0.0) - point(0.0, 3.0);
        desk.click(Contact::Touch(1), frame);
        desk.wait(0.3);
        assert_eq!(desk.scene().bar_seen, 1.0);
        assert!(desk.sent().is_empty(), "nothing of it is for the iPhone");
        desk.wait(5.0);
        assert_eq!(desk.scene().bar_seen, 0.0);
    }
}

#[test]
fn what_is_meant_for_the_iphone_at_its_upper_edge_still_gets_there() {
    for hand in HANDS {
        let mut desk = Desk::ready(1.0);
        // The bar is there and the hand is on the status bar.
        desk.point_at_bar();
        let status = desk.on(0.2, 0.005);
        desk.app.hover(Some(status), desk.now);
        desk.click(hand, status);
        let taps: Vec<_> = desk.sent().iter().filter_map(finger).map(|f| (f.1, f.2)).collect();
        assert_eq!((taps[0], taps.last().unwrap().0), ((Phase::Down, 2000), Phase::Up), "{hand:?}");
        // The messages from the left and the Control Center from the right: in the picture, and above it once the bar has
        // gone.
        for (x, y) in [(0.2, 2.0), (0.9, 2.0), (0.2, -5.0), (0.9, -5.0)] {
            if y < 0.0 {
                desk.app.hover(None, desk.now);
                desk.wait(6.0);
            }
            let from = desk.on(x, 0.0) + point(0.0, y);
            let to = desk.on(x, 0.6);
            desk.swipe(hand, from, to);
            desk.wait(1.0);
            let ways: Vec<_> = desk.sent().iter().filter_map(finger).collect();
            assert!(ways[0].1 == Phase::Down && ways[0].3 < 100, "{hand:?} from {y}: {:?}", ways[0]);
            assert!(ways.last().unwrap().1 == Phase::Up && ways.last().unwrap().3 > 5500, "{hand:?} from {y}");
        }
        assert!(desk.fingers.is_empty() && !desk.app.hidden());
    }
}

// ---- The buttons

#[test]
fn the_buttons_stand_in_their_usual_order_and_have_names() {
    let mut desk = Desk::ready(1.0);
    let right: Vec<f32> = BUTTONS.iter().map(|b| desk.button(Control::Bar(*b)).x).collect();
    assert!(right.windows(2).all(|x| x[1] - x[0] >= 40.0), "{right:?}");
    assert_eq!(BUTTONS[BUTTONS.len() - 3..], [B::Minimize, B::Large, B::Close]);
    let names = |desk: &Desk| [B::Minimize, B::Large, B::Close].map(|b| name(desk, b));
    assert_eq!(names(&desk), ["Minimieren", "Maximieren", "Schliessen"]);
    press(&mut desk, B::Large);
    assert_eq!(names(&desk), ["Minimieren", "Wiederherstellen", "Schliessen"]);
    let monitors = vec![monitor(0.0, 3840.0, 2160.0, 1.0)];
    desk.app.environment(Env { language: Language::English, ..env() }, monitors, desk.now);
    assert_eq!(names(&desk), ["Minimize", "Restore", "Close"]);
}

#[test]
fn minimizing_goes_to_the_taskbar_and_comes_back_as_it_was() {
    let mut desk = Desk::ready(1.0);
    let before = desk.picture();
    press(&mut desk, B::Minimize);
    assert!(desk.app.hidden() && !desk.scene().visible);
    assert!(desk.sent().is_empty() && !desk.effects.contains(&Effect::Quit), "the program goes on");
    desk.app.show(desk.now); // what a click on its button in the taskbar does
    desk.wait(1.0);
    assert!(!desk.app.hidden() && desk.picture() == before);
}

#[test]
fn closing_does_the_same_as_the_menu() {
    let effects = |close: fn(&mut Desk)| {
        let mut desk = Desk::ready(1.0);
        desk.effects.clear();
        close(&mut desk);
        desk.wait(1.0);
        assert!(desk.app.hidden());
        format!("{:?}", desk.effects)
    };
    let button = effects(|d| press(d, B::Close));
    assert!(button.contains("Quit"));
    assert_eq!(button, effects(|d| d.app.choose(Choice::Quit, d.now)));
    assert_eq!(button, effects(|d| d.app.close(d.now)), "and as Alt+F4");
}

#[test]
fn large_fills_the_height_and_the_next_click_brings_everything_back() {
    let mut desk = on(large());
    let (before, form) = (desk.picture(), desk.picture().w / desk.picture().h);
    assert!(fills(&desk, large()) < 0.7);
    press(&mut desk, B::Large);
    let now = desk.picture();
    assert!((0.97..=1.0).contains(&fills(&desk, large())), "{}", fills(&desk, large()));
    assert!((now.w / now.h - form).abs() < 0.002, "in the same shape");
    assert!(now.right() <= 3440.0 && now.bottom() <= 1392.0 && desk.scene().bar.y >= 0.0);
    // What the next start begins with is the size of before.
    let saved = desk.effects.iter().rev().find_map(|e| if let Effect::Save(s) = e { Some(s.clone()) } else { None }).unwrap();
    assert_eq!((saved.size, saved.place), (1.0, Some((before.center().x, before.center().y))));
    press(&mut desk, B::Large);
    assert_eq!(desk.picture(), before);
}

#[test]
fn where_the_usual_size_is_the_largest_the_button_makes_it_smaller() {
    let mut desk = on(laptop());
    let before = desk.picture();
    assert!(fills(&desk, laptop()) > 0.97);
    assert_eq!(name(&desk, B::Large), "Wiederherstellen");
    press(&mut desk, B::Large);
    let smaller = desk.picture();
    assert!((smaller.h / before.h - 0.75).abs() < 0.01, "{smaller:?}");
    assert_eq!(name(&desk, B::Large), "Maximieren");
    press(&mut desk, B::Large);
    assert!((1.0..1.01).contains(&(desk.picture().h / before.h)), "all the room there is");
    press(&mut desk, B::Large);
    assert_eq!(desk.picture(), smaller);
}

#[test]
fn a_double_click_on_the_bar_does_the_same_and_one_click_nothing() {
    for hand in HANDS {
        let mut desk = on(large());
        let before = desk.picture();
        let mut twice = |pause: f64| {
            let at = desk.point_at_bar();
            desk.click(hand, at);
            desk.wait(pause);
            desk.click(hand, at);
            desk.wait(1.0);
            desk.picture()
        };
        assert_eq!(twice(0.6), before, "two clicks with a pause are two clicks");
        assert!(twice(0.05).h > before.h * 1.3, "{hand:?}");
        assert_eq!(twice(0.05), before);
    }
}

#[test]
fn what_the_hand_does_with_a_large_phone_counts() {
    // Taken somewhere else it gets small again there.
    let mut desk = on(large());
    let before = desk.picture();
    press(&mut desk, B::Large);
    let from = desk.point_at_bar();
    desk.swipe(Contact::Left, from, from - point(1500.0, 0.0));
    desk.wait(1.0);
    let there = desk.picture().center().x;
    press(&mut desk, B::Large);
    assert!((desk.picture().center().x - there).abs() < 2.0 && desk.picture().h == before.h);
    // Another size that the person chooses is the new one.
    press(&mut desk, B::Large);
    desk.app.shortcut(Shortcut::Smaller, desk.now);
    desk.wait(1.0);
    let chosen = desk.picture().h;
    press(&mut desk, B::Large);
    press(&mut desk, B::Large);
    assert_eq!(desk.picture().h, chosen);
}

#[test]
fn ctrl_9_makes_it_as_large_as_the_button_does_and_never_smaller() {
    let mut desk = on(large());
    let before = desk.picture();
    let largest = |desk: &mut Desk| {
        desk.app.shortcut(Shortcut::Largest, desk.now);
        desk.wait(1.0);
        desk.picture()
    };
    let now = largest(&mut desk);
    assert!((0.97..=1.0).contains(&fills(&desk, large())));
    assert_eq!(largest(&mut desk), now, "again nothing happens");
    press(&mut desk, B::Large);
    assert_eq!(desk.picture(), before, "the button brings it back");
}

#[test]
fn a_large_phone_stays_large_on_another_monitor() {
    let mut desk = on(large());
    press(&mut desk, B::Large);
    let tall = monitor(0.0, 3840.0, 2160.0, 1.0);
    desk.app.environment(env(), vec![tall], desk.now);
    desk.wait(1.0);
    assert!((0.97..=1.0).contains(&fills(&desk, tall)));
    press(&mut desk, B::Large);
    assert!(fills(&desk, tall) < 0.5, "and gets as small as it was");
}

#[test]
fn next_to_the_smallest_phone_all_buttons_can_be_reached() {
    for (x, scale) in [(0.0, 1.0), (0.0, 1.5), (9000.0, 1.0), (9000.0, 2.0)] {
        let settings = Settings { size: 0.5, place: Some((x, 700.0)), ..Default::default() };
        let area = monitor(0.0, 3840.0, 2160.0, scale);
        let mut desk = Desk::with(settings, vec![area]);
        desk.connect(IPHONE);
        desk.point_at_bar();
        let bar = desk.scene().bar;
        assert!(bar.x >= 0.0 && bar.right() <= 3840.0, "{bar:?}");
        for (control, _, place) in desk.app.buttons(desk.now) {
            assert!(!matches!(control, Control::Bar(_)) || bar.x <= place.x && place.right() <= bar.right(), "{control:?}");
        }
        press(&mut desk, B::Close);
        assert!(desk.effects.contains(&Effect::Quit));
    }
}

#[test]
fn a_mouse_that_rests_on_a_button_learns_its_name() {
    let mut desk = Desk::ready(1.0);
    desk.point_at_bar();
    let at = desk.button(Control::Bar(B::Large));
    desk.app.hover(Some(at), desk.now);
    desk.wait(0.5);
    assert_eq!(desk.app.tip(desk.now), None);
    assert!(desk.app.next(desk.now).is_some_and(|t| t - desk.now < 0.11), "the window wakes for it");
    desk.wait(0.2);
    let (text, place) = desk.app.tip(desk.now).unwrap();
    assert!(text == "Maximieren" && place.contains(at));
    desk.click(Contact::Left, at);
    assert_eq!(desk.app.tip(desk.now), None, "whoever clicks knows it");
    let home = desk.button(Control::Bar(B::Home));
    desk.wait(1.0);
    desk.app.hover(Some(home), desk.now);
    desk.wait(0.7);
    assert_eq!(desk.app.tip(desk.now), None, "the bar has moved away");
    desk.point_at_bar();
    let home = desk.button(Control::Bar(B::Home));
    desk.app.hover(Some(home), desk.now);
    desk.wait(0.7);
    assert_eq!(desk.app.tip(desk.now).unwrap().0, "Home-Bildschirm");
    desk.app.hover(None, desk.now);
    assert_eq!(desk.app.tip(desk.now), None);
}

// ---- The line that means Home

fn line(desk: &Desk) -> Point {
    desk.on(0.5, 0.9887)
}

#[test]
fn a_click_on_the_line_at_the_lower_edge_goes_home() {
    for hand in HANDS {
        for scale in [1.0, 2.0] {
            let mut desk = Desk::ready(scale);
            for at in [line(&desk), desk.on(0.35, 0.981), desk.on(0.65, 0.999)] {
                desk.click(hand, at);
                assert_eq!(desk.sent(), [Command::Press(Button::Home)], "{hand:?}, and no finger lies down");
            }
        }
    }
    // A finger that comes down a little below it means it as well.
    let mut desk = Desk::ready(1.0);
    let below = desk.on(0.5, 1.0) + point(0.0, 4.0);
    desk.click(Contact::Touch(1), below);
    assert_eq!(desk.sent(), [Command::Press(Button::Home)]);
}

#[test]
fn a_swipe_that_begins_on_the_line_stays_a_swipe() {
    for hand in HANDS {
        let mut desk = Desk::ready(1.0);
        let (from, to) = (line(&desk), desk.on(0.5, 0.5));
        desk.swipe(hand, from, to);
        desk.wait(1.0);
        let sent = desk.sent();
        assert!(!sent.contains(&Command::Press(Button::Home)), "{hand:?}");
        let ways: Vec<_> = sent.iter().filter_map(finger).collect();
        assert_eq!((ways[0].1, ways[0].3), (Phase::Down, 9887), "from where the hand came down");
        assert_eq!((ways.last().unwrap().1, ways.last().unwrap().3), (Phase::Up, 5000));
    }
}

#[test]
fn nothing_else_near_the_lower_edge_is_taken_from_the_app() {
    // The lowest buttons of an app, the keys beside the space bar, and the corners.
    let places = [point(0.5, 0.975), point(0.5, 0.96), point(0.30, 0.99), point(0.70, 0.99), point(0.05, 0.99), point(0.95, 0.99)];
    for hand in HANDS {
        for place in places {
            let mut desk = Desk::ready(1.0);
            let at = desk.on(place.x, place.y);
            desk.click(hand, at);
            let sent = desk.sent();
            let phases: Vec<Phase> = sent.iter().filter_map(finger).map(|f| f.1).collect();
            assert!(!sent.contains(&Command::Press(Button::Home)), "{hand:?} at {place:?}");
            assert_eq!((phases.first(), phases.last()), (Some(&Phase::Down), Some(&Phase::Up)), "{hand:?} at {place:?}");
        }
    }
}

#[test]
fn the_line_is_there_only_where_the_iphone_has_one() {
    const TURNED: (u32, u32) = (2778, 1284);
    const WITH_BUTTON: (u32, u32) = (750, 1334);
    for form in [TURNED, WITH_BUTTON] {
        let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
        desk.connect(form);
        let at = line(&desk);
        desk.click(Contact::Left, at);
        let sent = desk.sent();
        assert!(!sent.contains(&Command::Press(Button::Home)) && sent.iter().any(|c| finger(c).is_some()), "{form:?}");
    }
    // The right button is a long press, wherever it is.
    let mut desk = Desk::ready(1.0);
    let at = line(&desk);
    desk.contact(Contact::Right, Phase::Down, at);
    desk.wait(0.7);
    desk.contact(Contact::Right, Phase::Up, at);
    desk.wait(0.2);
    assert!(!desk.sent().contains(&Command::Press(Button::Home)));
}

#[test]
fn on_a_locked_iphone_or_without_a_picture_the_line_does_nothing() {
    for status in [Status::Asleep, Status::Interrupted, Status::Waiting] {
        let mut desk = Desk::ready(1.0);
        desk.header(status);
        desk.wait(1.0);
        desk.effects.clear();
        let at = line(&desk);
        desk.click(Contact::Left, at);
        assert!(desk.sent().is_empty(), "{status:?}");
    }
    // While a video plays that is all the iPhone sends, nobody knows what lies there.
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect((666, 1440));
    desk.app.picture((2560, 1440), desk.now);
    desk.wait(1.0);
    desk.effects.clear();
    let at = line(&desk);
    desk.click(Contact::Left, at);
    assert!(desk.sent().is_empty());
}
