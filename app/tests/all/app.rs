// SPDX-License-Identifier: FSL-1.1-MIT
//! The whole window without a window: events and time in, commands and places out.

use std::collections::BTreeMap;

use crate::desk::{A, CTRL, Desk, IPHONE, env, finger, monitor, state};
use mirrorhand::api::Word;
use mirrorhand::app::{Choice, Contact, Control, Cursor, Effect, Env, Message, Wheel};
use mirrorhand::control::{Ask, Button, Command, Mode, News, Phase, State};
use mirrorhand::frames::Status;
use mirrorhand::geometry::{Rect, point, rect};
use mirrorhand::island::Press;
use mirrorhand::keys::Shortcut;
use mirrorhand::place::Monitor;
use mirrorhand::service;
use mirrorhand::settings::Settings;
use mirrorhand::shared::Shared;
use mirrorhand::words::Language;
use serde_json::json;

// ---- Coordinates

#[test]
fn every_pixel_hits_what_it_shows_at_every_scaling_and_size() {
    for scale in [1.0, 1.25, 1.5, 1.75, 2.0, 2.5] {
        for size in [0.5, 0.7, 1.0, 1.3] {
            for picture in [(500, 1082), (1290, 2796), (750, 1334), (1082, 500)] {
                let mut desk = Desk::with(Settings { size, ..Default::default() }, vec![monitor(-3840.0, 3840.0, 2160.0, scale)]);
                desk.connect(picture);
                let p = desk.picture();
                assert_eq!((p.x.fract(), p.y.fract(), p.w.fract(), p.h.fract()), (0.0, 0.0, 0.0, 0.0), "whole pixels");
                assert!((p.w / p.h - picture.0 as f32 / picture.1 as f32).abs() < 0.003 * p.w / p.h, "not distorted");
                for (x, y) in [(0.0, 0.5), (0.5, 0.002), (0.31, 0.77), (0.999, 0.4), (0.25, 1.0)] {
                    // The middle of a pixel of the window.
                    let pixel = point((p.x + x * p.w).floor().min(p.right() - 1.0) + 0.5, (p.y + y * p.h).floor().min(p.bottom() - 1.0) + 0.5);
                    if desk.app.island_covers(pixel, desk.now) {
                        continue;
                    }
                    desk.click(Contact::Left, pixel);
                    let commands = desk.sent();
                    let (_, _, fx, fy) = commands.iter().find_map(finger).unwrap_or_else(|| panic!("no touch at {x} {y}, scale {scale}, size {size}"));
                    let (u, v) = ((pixel.x - p.x) / p.w, (pixel.y - p.y) / p.h);
                    let (want_x, want_y) = if picture.0 > picture.1 { (1.0 - v, u) } else { (u, v) };
                    assert!((f32::from(fx) / 1e4 - want_x).abs() <= 0.00006, "{fx} instead of {want_x}");
                    assert!((f32::from(fy) / 1e4 - want_y).abs() <= 0.00006, "{fy} instead of {want_y}");
                }
            }
        }
    }
}

#[test]
fn landscape_turns_the_coordinates_and_f12_takes_the_other_side() {
    let mut desk = Desk::ready(1.0);
    desk.app.picture((2778, 1284), desk.now);
    desk.wait(1.0);
    assert!(desk.picture().w > desk.picture().h);
    let at = desk.on(0.1, 0.2);
    desk.click(Contact::Left, at);
    assert_eq!(finger(&desk.sent()[0]).unwrap(), (1, Phase::Down, 8000, 1000));
    desk.app.shortcut(Shortcut::Turn, desk.now);
    desk.click(Contact::Left, at);
    let commands = desk.sent();
    assert_eq!(finger(&commands[0]).unwrap(), (1, Phase::Down, 2000, 9000));
}

/// Measured on an iPhone: turned to the left, a finger's x is the picture's y, and its y is 1 minus the picture's x.
#[test]
fn a_known_side_counts_everywhere_until_the_person_knows_better() {
    const SPOTS: [(f32, f32); 4] = [(0.1, 0.2), (0.9, 0.1), (0.25, 0.75), (0.5, 0.5)];
    let left = |(x, y): (f32, f32)| (y, 1.0 - x);
    let right = |(x, y): (f32, f32)| (1.0 - y, x);
    let mut desk = Desk::ready(1.0);
    desk.app.picture((2778, 1284), desk.now);
    desk.wait(1.0);
    let hits = |desk: &mut Desk, way: &dyn Fn((f32, f32)) -> (f32, f32), why: &str| {
        for at in SPOTS {
            let place = desk.on(at.0, at.1);
            desk.click(Contact::Left, place);
            let (_, _, x, y) = desk.sent().iter().find_map(finger).unwrap();
            let want = way(at);
            assert!((f32::from(x) / 1e4 - want.0).abs() < 0.0002 && (f32::from(y) / 1e4 - want.1).abs() < 0.0002, "{why}: {at:?} hits {x} {y}");
        }
    };
    let told = |desk: &mut Desk, turned: &str| desk.state(State { turned: turned.into(), ..state(Mode::Ready) });
    hits(&mut desk, &right, "nobody knows: as always");
    told(&mut desk, "left");
    hits(&mut desk, &left, "left");
    told(&mut desk, "right");
    hits(&mut desk, &right, "right");
    desk.app.shortcut(Shortcut::Turn, desk.now);
    hits(&mut desk, &left, "F12 counts more");
    told(&mut desk, "right");
    hits(&mut desk, &left, "and still does when the service says the same again");
    told(&mut desk, "left");
    told(&mut desk, "right");
    hits(&mut desk, &right, "but not when the iPhone was turned since");
    told(&mut desk, "sideways");
    hits(&mut desk, &left, "a word that this program does not know is nothing known, and F12 is remembered");
    // A side that becomes known while a finger lies there must not make it jump.
    let at = desk.on(0.2, 0.3);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.wait(0.1);
    told(&mut desk, "right");
    desk.wait(0.05);
    assert!(desk.fingers.is_empty());
}

#[test]
fn a_finger_is_lifted_when_the_picture_turns() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.wait(0.02);
    assert_eq!(desk.fingers.len(), 1);
    desk.app.picture((2778, 1284), desk.now);
    desk.wait(0.02);
    assert!(desk.fingers.is_empty());
    desk.contact(Contact::Left, Phase::Move, at);
    desk.contact(Contact::Left, Phase::Up, at);
    desk.wait(0.2);
    assert!(desk.fingers.is_empty());
}

// ---- Beside the picture

#[test]
fn swipes_from_beside_the_picture_begin_exactly_on_its_edge() {
    for scale in [1.0, 1.5, 2.0] {
        for contact in [Contact::Left, Contact::Touch(7), Contact::Pen] {
            let mut desk = Desk::ready(scale);
            let m = 20.0 * scale;
            let p = desk.picture();
            let up = (point(p.center().x, p.bottom() + m), desk.on(0.5, 0.6), (5000, 10000));
            let back = (point(p.x - m, p.y + 0.4 * p.h), desk.on(0.6, 0.4), (0, 4000));
            let forward = (point(p.right() + m, p.y + 0.4 * p.h), desk.on(0.3, 0.4), (10000, 4000));
            let control_center = (point(p.x + 0.92 * p.w, p.y - 0.3 * m), desk.on(0.9, 0.5), (9200, 0));
            let notices = (point(p.x + 0.08 * p.w, p.y - 0.3 * m), desk.on(0.1, 0.5), (800, 0));
            for (from, to, (x, y)) in [up, back, forward, control_center, notices] {
                desk.swipe(contact, from, to);
                let fingers: Vec<_> = desk.sent().iter().filter_map(finger).collect();
                let (_, phase, fx, fy) = fingers[0];
                assert_eq!(phase, Phase::Down);
                assert!(fx.abs_diff(x) <= 1 && fy.abs_diff(y) <= 1, "{contact:?} at {scale}: {fx} {fy} instead of {x} {y}");
                assert!(fingers.len() > 10 && fingers.last().unwrap().1 == Phase::Up);
                assert!(desk.fingers.is_empty());
            }
        }
    }
}

#[test]
fn a_finger_pulls_the_control_center_from_the_corner_itself() {
    let mut desk = Desk::ready(1.0);
    let p = desk.picture();
    let corner = point(p.right() + 8.0, p.y - 8.0);
    let to = desk.on(0.9, 0.5);
    desk.swipe(Contact::Touch(1), corner, to);
    assert_eq!(finger(&desk.sent()[0]).unwrap(), (1, Phase::Down, 10000, 0));
    desk.swipe(Contact::Left, corner, corner + point(-20.0, 40.0));
    assert!(desk.sent().is_empty(), "the mouse resizes there");
    assert!(desk.picture().w < p.w - 10.0);
}

#[test]
fn ctrl_4_swipes_down_from_the_upper_right_corner() {
    const FOUR: (u16, u16) = (0x05, 0x34);
    let ways = |desk: &mut Desk| {
        desk.wait(1.0);
        desk.sent().iter().filter_map(finger).map(|f| (f.1, f.2, f.3)).collect::<Vec<_>>()
    };
    let mut desk = Desk::ready(1.0);
    for ((scan, code), down) in [(CTRL, true), (FOUR, true), (FOUR, false), (CTRL, false)] {
        desk.key(scan, code, down);
    }
    let way = ways(&mut desk);
    assert_eq!((way[0], *way.last().unwrap()), ((Phase::Down, 9000, 37), (Phase::Up, 9000, 3900)));
    assert!(way.len() > 15 && desk.fingers.is_empty() && desk.keys == (0, vec![]));
    // Turned to the left, the upper right corner of the picture is the upper left one of the glass.
    desk.app.picture((2778, 1284), desk.now);
    desk.state(State { turned: "left".into(), ..state(Mode::Ready) });
    desk.wait(1.0);
    desk.effects.clear();
    desk.app.shortcut(Shortcut::ControlCenter, desk.now);
    let way = ways(&mut desk);
    assert_eq!((way[0], *way.last().unwrap()), ((Phase::Down, 37, 1000), (Phase::Up, 3900, 1000)));
    // With a home button it comes from below.
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 3840.0, 2160.0, 1.0)]);
    desk.connect((750, 1334));
    desk.app.shortcut(Shortcut::ControlCenter, desk.now);
    let way = ways(&mut desk);
    assert!(way[0] == (Phase::Down, 5000, 10000) && way.last().unwrap().2 < 6000, "{way:?}");
    // Nothing without a live picture.
    let mut desk = Desk::ready(1.0);
    desk.header(Status::Asleep);
    desk.app.shortcut(Shortcut::ControlCenter, desk.now);
    assert_eq!(ways(&mut desk), []);
}

#[test]
fn a_mouse_click_beside_the_picture_does_not_reach_the_iphone_but_a_finger_does() {
    let mut desk = Desk::ready(1.0);
    let beside = desk.on(0.0, 0.5) - point(15.0, 0.0);
    desk.click(Contact::Left, beside);
    assert!(desk.sent().is_empty());
    desk.click(Contact::Touch(1), beside);
    assert_eq!(finger(&desk.sent()[0]).unwrap(), (1, Phase::Down, 0, 5000));
}

#[test]
fn a_press_far_outside_does_nothing() {
    let mut desk = Desk::ready(1.0);
    let far = desk.on(0.0, 0.5) - point(60.0, 0.0);
    for contact in [Contact::Left, Contact::Right, Contact::Middle, Contact::Touch(3), Contact::Pen] {
        let into = desk.on(0.5, 0.5);
        desk.swipe(contact, far, into);
        assert!(desk.sent().is_empty(), "{contact:?}");
    }
}

// ---- Fingers

#[test]
fn two_fingers_a_third_and_a_pen() {
    let mut desk = Desk::ready(1.5);
    let (a, b, c) = (desk.on(0.3, 0.3), desk.on(0.7, 0.7), desk.on(0.5, 0.5));
    desk.contact(Contact::Touch(10), Phase::Down, a);
    desk.contact(Contact::Touch(11), Phase::Down, b);
    desk.contact(Contact::Touch(12), Phase::Down, c);
    desk.wait(0.05);
    assert_eq!(desk.fingers, BTreeMap::from([(1, (3000, 3000)), (2, (7000, 7000))]));
    let (a2, b2) = (desk.on(0.4, 0.4), desk.on(0.6, 0.6));
    desk.contact(Contact::Touch(10), Phase::Move, a2);
    desk.contact(Contact::Touch(11), Phase::Move, b2);
    desk.contact(Contact::Touch(12), Phase::Move, a);
    desk.wait(0.02);
    let near = |id: u8, want: u16| desk.fingers[&id].0 == want && desk.fingers[&id].1.abs_diff(want) < 6; // it trembles
    assert!(near(1, 4000) && near(2, 6000), "turning and pinching: {:?}", desk.fingers);
    desk.contact(Contact::Touch(11), Phase::Up, b2);
    desk.contact(Contact::Touch(12), Phase::Up, a);
    desk.wait(0.05);
    assert_eq!(desk.fingers.len(), 1);
    // The pen takes over; the ball of the hand does not disturb it.
    desk.contact(Contact::Pen, Phase::Down, c);
    desk.wait(0.05);
    desk.contact(Contact::Touch(13), Phase::Down, a);
    desk.wait(0.05);
    assert_eq!(desk.fingers, BTreeMap::from([(1, (5000, 5000))]));
    desk.contact(Contact::Pen, Phase::Up, c);
    desk.contact(Contact::Touch(13), Phase::Up, a);
    desk.contact(Contact::Touch(10), Phase::Up, a);
    desk.wait(0.2);
    assert!(desk.fingers.is_empty());
}

#[test]
fn losing_the_focus_lifts_everything_in_the_middle_of_a_drag() {
    for contact in [Contact::Left, Contact::Right, Contact::Touch(4), Contact::Pen] {
        let mut desk = Desk::ready(1.0);
        let (a, b) = (desk.on(0.5, 0.5), desk.on(0.5, 0.2));
        desk.contact(contact, Phase::Down, a);
        desk.key(A.0, A.1, true);
        desk.wait(0.02);
        assert_eq!((desk.fingers.len(), desk.keys.1.len()), (1, 1));
        desk.app.focus(false, desk.now);
        desk.wait(0.001);
        assert!(desk.fingers.is_empty(), "{contact:?}");
        assert_eq!(desk.keys, (0, vec![]));
        desk.effects.clear();
        desk.contact(contact, Phase::Move, b);
        desk.wait(0.7);
        desk.contact(contact, Phase::Up, b);
        desk.key(A.0, A.1, false);
        desk.wait(0.7);
        assert!(desk.sent().is_empty(), "nothing comes of the rest: {contact:?}");
    }
}

#[test]
fn a_contact_that_windows_takes_away_is_lifted() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    for contact in [Contact::Left, Contact::Touch(4)] {
        desk.contact(contact, Phase::Down, at);
        desk.wait(0.02);
        desk.app.cancel(contact, desk.now);
        desk.wait(0.001);
        assert!(desk.fingers.is_empty());
        // A second contact with the same number whose first end was lost.
        desk.contact(contact, Phase::Down, at);
        desk.wait(0.02);
        desk.contact(contact, Phase::Down, at);
        desk.wait(0.05);
        assert_eq!(desk.fingers.len(), 1);
        desk.contact(contact, Phase::Up, at);
        desk.wait(0.2);
        assert!(desk.fingers.is_empty());
    }
}

#[test]
fn the_wheel_scrolls_only_over_the_phone() {
    let mut desk = Desk::ready(1.0);
    let (on, beside) = (desk.on(0.5, 0.5), desk.on(-1.0, 0.5));
    desk.app.wheel(beside, -1.0, Wheel::Upright, false, desk.now);
    desk.wait(1.0);
    assert!(desk.sent().is_empty());
    desk.app.wheel(on, -1.0, Wheel::Upright, false, desk.now);
    desk.wait(1.0);
    let fingers: Vec<_> = desk.sent().iter().filter_map(finger).collect();
    assert!(fingers.last().unwrap().3 < fingers[0].3 - 1000);
    desk.app.wheel(on, 1.0, Wheel::Pinch, true, desk.now);
    desk.wait(0.05);
    assert_eq!(desk.fingers.len(), 2);
    desk.wait(1.0);
    assert!(desk.fingers.is_empty());
}

#[test]
fn the_middle_button_goes_home() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.click(Contact::Middle, at);
    assert_eq!(desk.sent(), [Command::Press(Button::Home)]);
}

// ---- Keyboard

#[test]
fn keys_pass_through_and_repeats_do_not() {
    let mut desk = Desk::ready(1.0);
    for _ in 0..30 {
        desk.key(A.0, A.1, true);
    }
    desk.key(A.0, A.1, false);
    assert_eq!(desk.sent(), [Command::Keys { mods: 0, down: vec![4] }, Command::Keys { mods: 0, down: vec![] }]);
}

#[test]
fn a_shortcut_lets_go_of_the_keys_first() {
    let mut desk = Desk::ready(1.0);
    desk.key(CTRL.0, CTRL.1, true);
    desk.key(0x03, 0x32, true);
    desk.key(0x03, 0x32, false);
    desk.key(CTRL.0, CTRL.1, false);
    let empty = Command::Keys { mods: 0, down: vec![] };
    assert_eq!(desk.sent(), [Command::Keys { mods: 8, down: vec![] }, empty, Command::Press(Button::Apps)]);
}

#[test]
fn text_from_the_emoji_panel_is_typed() {
    let mut desk = Desk::ready(1.0);
    assert!(desk.key(0, 0xE7, true), "Windows shall translate it");
    for unit in "😀".encode_utf16() {
        desk.app.character(unit, false, desk.now);
    }
    assert_eq!(desk.sent(), [Command::Type("😀".into())]);
}

// ---- Connection

#[test]
fn a_lost_connection_leaves_nothing_behind() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.key(A.0, A.1, true);
    desk.wait(0.02);
    desk.app.news(News::Lost, desk.now);
    desk.fingers.clear(); // the other side does that when a connection closes
    desk.keys = (0, vec![]);
    desk.effects.clear();
    let away = desk.on(0.5, 0.3);
    desk.contact(Contact::Left, Phase::Move, away);
    desk.wait(1.0);
    desk.contact(Contact::Left, Phase::Up, away);
    desk.key(A.0, A.1, false);
    desk.wait(0.5);
    assert!(desk.sent().is_empty());
    desk.click(Contact::Left, at);
    assert!(desk.sent().is_empty(), "nobody would hear it");
    desk.app.news(News::State(state(Mode::Ready)), desk.now);
    desk.wait(4.0);
    desk.click(Contact::Left, at);
    assert_eq!(desk.sent().len(), 2);
}

#[test]
fn an_interrupted_picture_stays_and_takes_no_touches() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.wait(0.02);
    desk.header(Status::Interrupted);
    desk.wait(0.02);
    assert!(desk.fingers.is_empty(), "lifted at once");
    desk.contact(Contact::Left, Phase::Up, at);
    desk.effects.clear();
    desk.click(Contact::Left, at);
    desk.app.shortcut(Shortcut::Home, desk.now);
    assert!(desk.sent().is_empty(), "nobody sees what it would do");
    desk.header(Status::Running);
    desk.click(Contact::Left, at);
    assert_eq!(desk.sent().len(), 2);
}

/// On the lock screen every digit would count as an attempt at the passcode.
#[test]
fn nothing_is_typed_or_touched_without_a_live_picture() {
    const DIGITS: [(u16, u16); 3] = [(0x02, 0x31), (0x05, 0x34), (0x4F, 0x61)];
    for status in [Status::Asleep, Status::Interrupted, Status::Waiting, Status::Connecting, Status::Missing] {
        let mut desk = Desk::ready(1.0);
        let at = desk.on(0.5, 0.5);
        desk.key(A.0, A.1, true);
        desk.contact(Contact::Touch(1), Phase::Down, at);
        desk.wait(0.05);
        assert_eq!((desk.keys.1.len(), desk.fingers.len()), (1, 1));
        desk.header(status);
        desk.collect();
        assert_eq!(desk.keys, (0, vec![]), "{status:?}: let go at once");
        assert!(desk.fingers.is_empty(), "{status:?}");
        desk.effects.clear();
        desk.contact(Contact::Touch(1), Phase::Up, at);
        for (scan, code) in DIGITS {
            desk.key(scan, code, true);
            desk.key(scan, code, false);
        }
        desk.key(0, 0xE7, true);
        desk.app.character(u16::from(b'7'), false, desk.now);
        desk.click(Contact::Left, at);
        desk.click(Contact::Touch(2), at);
        desk.app.wheel(at, 1.0, Wheel::Upright, false, desk.now);
        for shortcut in [Shortcut::Home, Shortcut::Search, Shortcut::Lock] {
            desk.app.shortcut(shortcut, desk.now);
        }
        desk.wait(0.5);
        let sent = desk.sent();
        let harmless = |c: &Command| *c == Command::Keys { mods: 0, down: vec![] };
        assert!(sent.iter().all(harmless), "{status:?}: {sent:?}");
        assert_eq!(desk.look().contains("asleep: 1.0"), status == Status::Asleep);
        // As soon as the picture is live again, everything goes on, without a word about parts that never were missing.
        desk.header(Status::Running);
        desk.app.picture(IPHONE, desk.now);
        desk.wait(0.5);
        assert!(!desk.look().contains("Missing"), "{status:?}");
        desk.click(Contact::Left, at);
        assert_eq!(desk.sent().len(), 2, "{status:?}");
    }
}

#[test]
fn after_the_lock_button_nothing_is_typed_although_the_picture_still_runs() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.key(A.0, A.1, true);
    desk.app.shortcut(Shortcut::Lock, desk.now);
    desk.collect();
    assert_eq!(desk.keys, (0, vec![]));
    assert_eq!(desk.sent().last(), Some(&Command::Press(Button::Lock)));
    for _ in 0..12 {
        desk.key(0x02, 0x31, true);
        desk.key(0x02, 0x31, false);
        desk.click(Contact::Left, at);
    }
    let harmless = |c: &Command| *c == Command::Keys { mods: 0, down: vec![] };
    assert!(desk.sent().iter().all(harmless));
    // Pressed to wake the iPhone: the picture goes on, and so does everything else.
    desk.wait(1.0);
    desk.click(Contact::Left, at);
    assert_eq!(desk.sent().len(), 2);
}

#[test]
fn an_ai_that_says_nothing_thinks() {
    let mut desk = Desk::ready(1.0);
    desk.state(State { who: "Claude".into(), ..state(Mode::Ai) });
    assert!(desk.look().contains("überlegt"));
}

#[test]
fn before_the_first_picture_the_phone_is_a_handle() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 2560.0, 1440.0, 1.0)]);
    desk.app.show(desk.now);
    desk.app.focus(true, desk.now);
    desk.app.news(News::State(state(Mode::Ready)), desk.now);
    desk.wait(1.0);
    desk.effects.clear();
    let (from, before) = (desk.on(0.5, 0.5), desk.picture());
    desk.swipe(Contact::Left, from, from - point(100.0, 30.0));
    assert!(desk.sent().is_empty());
    let after = desk.picture();
    assert_eq!((after.x - before.x, after.y - before.y), (-100.0, -30.0));
}

#[test]
fn the_waiting_screen_turns_into_the_picture_and_back() {
    let mut desk = Desk::ready(1.0);
    assert!(desk.look().contains("waiting: None"));
    desk.header(Status::Waiting);
    desk.wait(0.2);
    assert!(desk.app.animates(desk.now) && !desk.look().contains("waiting: None"), "softly");
    desk.wait(1.0);
    assert!(desk.look().contains("live: 0.0"));
}

// ---- The island

fn asks(id: &str) -> State {
    let ask = Ask { id: json!(id), text: "Senden?".into(), yes: String::new(), no: String::new(), area: None };
    State { who: "Claude".into(), ask: Some(ask), ..state(Mode::Approval) }
}

#[test]
fn the_ai_can_be_paused_and_resumed() {
    let mut desk = Desk::ready(1.0);
    desk.state(State { who: "Claude".into(), step: "open".into(), what: "Safari".into(), ..state(Mode::Ai) });
    let at = desk.button(Control::Island(Press::Pause));
    desk.click(Contact::Left, at);
    assert_eq!(desk.sent(), [Command::Pause], "and the iPhone gets no touch");
    desk.state(State { who: "Claude".into(), ..state(Mode::Human) });
    let at = desk.button(Control::Island(Press::Resume));
    desk.click(Contact::Touch(1), at);
    assert_eq!(desk.sent(), [Command::Resume]);
}

#[test]
fn a_question_is_answered_once_and_goes_at_once() {
    let mut desk = Desk::ready(1.0);
    let (press_yes, press_no) = (Control::Island(Press::Yes), Control::Island(Press::No));
    desk.state(asks("q1"));
    let (yes, no) = (desk.button(press_yes), desk.button(press_no));
    desk.contact(Contact::Left, Phase::Down, yes);
    desk.contact(Contact::Left, Phase::Move, no);
    desk.contact(Contact::Left, Phase::Up, no);
    assert!(desk.sent().is_empty(), "pressed one, let go on the other");
    desk.click(Contact::Left, yes);
    assert_eq!(desk.sent(), [Command::Answer { id: json!("q1"), yes: true }]);
    assert!(!desk.has(press_yes));
    // The other side repeats the old question once more, then asks the next one.
    desk.state(asks("q1"));
    assert!(!desk.has(press_yes));
    desk.state(asks("q2"));
    let at = desk.button(press_no);
    desk.click(Contact::Left, at);
    assert_eq!(desk.sent(), [Command::Answer { id: json!("q2"), yes: false }]);
}

#[test]
fn what_a_question_is_about_is_framed_until_it_is_answered() {
    let mut desk = Desk::ready(1.0);
    let about = |id: &str| {
        let mut state = asks(id);
        state.ask.as_mut().unwrap().area = Some([0.25, 0.5, 0.75, 0.625]);
        state
    };
    let framed = |d: &Desk| d.look().contains("frame: Some(([0.25, 0.5, 0.75, 0.625], 1.0))");
    desk.state(about("q1"));
    assert!(framed(&desk));
    let yes = desk.button(Control::Island(Press::Yes));
    desk.click(Contact::Left, yes);
    desk.wait(0.5);
    assert!(desk.look().contains("frame: None"));
    // On a picture that has stopped the place may be wrong by now.
    desk.state(about("q2"));
    assert!(framed(&desk));
    desk.header(Status::Interrupted);
    desk.wait(0.5);
    assert!(desk.look().contains("frame: None"));
}

#[test]
fn a_question_does_not_cover_what_it_is_about() {
    let mut desk = Desk::ready(1.0);
    let picture = desk.picture();
    let mut ask = |id: &str, area: [f32; 4]| {
        let mut state = asks(id);
        state.ask.as_mut().unwrap().area = Some(area);
        desk.state(state);
        let yes = desk.button(Control::Island(Press::Yes));
        assert!(desk.app.island_covers(yes, desk.now), "its buttons move with it");
        (yes.y - picture.y) / picture.h
    };
    let usual = ask("low", [0.1, 0.8, 0.4, 0.9]);
    assert!(usual < 0.2);
    assert!(ask("top", [0.7, 0.05, 0.95, 0.1]) > 0.1 + usual / 2.0, "below the button at the top");
    assert_eq!(ask("all", [0.0, 0.0, 1.0, 1.0]), usual, "nowhere is room");
    desk.state(state(Mode::Ready));
    desk.wait(2.0);
    assert!(!desk.app.animates(desk.now));
}

#[test]
fn steps_are_said_in_the_persons_language_and_free_text_as_it_is() {
    let mut desk = Desk::ready(1.0);
    let ai = |step: &str, what: &str, text: &str| State { who: "Claude".into(), step: step.into(), what: what.into(), text: text.into(), ..state(Mode::Ai) };
    desk.state(ai("tap", "WLAN", "taps Wi-Fi"));
    assert!(desk.look().contains("tippt auf «WLAN»"));
    desk.state(ai("", "", "fills in the form"));
    assert!(desk.look().contains("fills in the form"));
    desk.state(ai("", "", ""));
    assert!(desk.look().contains("überlegt"));
}

#[test]
fn a_command_that_may_have_got_lost_is_said_and_not_repeated() {
    let mut desk = Desk::ready(1.0);
    desk.app.news(News::Refused("UNKNOWN_RESULT".into()), desk.now);
    desk.wait(1.0);
    assert!(desk.look().contains("Unklar, ob das ankam"));
    desk.wait(3.0);
    assert!(!desk.look().contains("Unklar, ob das ankam") && desk.sent().is_empty());
}

#[test]
fn the_pill_at_rest_lets_touches_through() {
    let mut desk = Desk::ready(1.0);
    let p = desk.picture();
    desk.click(Contact::Left, point(p.center().x, p.y + 24.0));
    assert_eq!(desk.sent().len(), 2);
}

#[test]
fn missing_bluetooth_is_said_and_said_again_on_a_try() {
    let mut desk = Desk::ready(1.0);
    let says = |d: &Desk| d.look().contains("Steuerung fehlt: Bluetooth am iPhone einschalten");
    desk.app.news(News::State(State { bluetooth: false, ..state(Mode::Offline) }), desk.now);
    desk.wait(1.0);
    assert!(!says(&desk), "a short interruption is not worth a word");
    desk.wait(4.0);
    assert!(says(&desk));
    desk.wait(4.0);
    assert!(!says(&desk), "but it does not stay in the way");
    let at = desk.on(0.5, 0.5);
    desk.click(Contact::Left, at);
    assert!(says(&desk) && desk.sent().is_empty());
}

// ---- The window

#[test]
fn a_closed_lid_leaves_the_window_where_it_is() {
    let mut desk = Desk::ready(1.5);
    let at = desk.point_at_bar();
    desk.swipe(Contact::Left, at, at + point(900.0, 300.0));
    desk.wait(2.0);
    let (before, monitors) = (desk.scene().phone, vec![monitor(0.0, 3840.0, 2160.0, 1.5)]);
    desk.app.environment(env(), Vec::new(), desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().phone, before);
    desk.app.environment(env(), monitors, desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().phone, before);
}

#[test]
fn the_bar_comes_with_the_mouse_and_goes_after_a_while() {
    let mut desk = Desk::ready(1.0);
    assert_eq!(desk.scene().bar_seen, 0.0);
    let at = desk.on(0.5, 0.01);
    desk.app.hover(Some(at), desk.now);
    desk.wait(0.10);
    assert!((0.1..1.0).contains(&desk.scene().bar_seen));
    desk.wait(0.09);
    assert_eq!(desk.scene().bar_seen, 1.0, "after 180 ms");
    desk.wait(5.0);
    assert_eq!(desk.scene().bar_seen, 1.0, "as long as the mouse is there");
    let bar = desk.scene().bar.center();
    desk.app.hover(Some(bar), desk.now);
    desk.wait(1.0);
    assert_eq!(desk.scene().bar_seen, 1.0);
    desk.app.hover(None, desk.now);
    desk.wait(0.59);
    assert_eq!(desk.scene().bar_seen, 1.0);
    desk.wait(0.16);
    assert_eq!(desk.scene().bar_seen, 0.0, "600 ms of rest and 140 ms to leave");
}

#[test]
fn a_finger_finds_the_bar_and_its_buttons() {
    use mirrorhand::bar::Button as B;
    let mut desk = Desk::ready(1.0);
    let bar = desk.scene().bar;
    desk.click(Contact::Touch(1), bar.center());
    desk.wait(0.3);
    assert_eq!(desk.scene().bar_seen, 1.0);
    assert!(desk.sent().is_empty());
    for (button, command) in [(B::Home, Button::Home), (B::Apps, Button::Apps)] {
        let at = desk.button(Control::Bar(button));
        desk.click(Contact::Touch(1), at + point(20.0, 20.0));
        assert_eq!(desk.sent(), [Command::Press(command)], "a finger needs 44 pixels");
    }
    desk.wait(5.0);
    assert_eq!(desk.scene().bar_seen, 0.0);
    // Nothing hovers over a touch screen. A finger on the picture brings the bar as the mouse does.
    let on = desk.on(0.5, 0.5);
    desk.contact(Contact::Touch(1), Phase::Down, on);
    desk.wait(6.0);
    assert_eq!(desk.scene().bar_seen, 1.0, "as long as the finger is there");
    desk.contact(Contact::Touch(1), Phase::Up, on);
    desk.wait(3.9);
    assert_eq!(desk.scene().bar_seen, 1.0);
    desk.wait(1.0);
    assert_eq!(desk.scene().bar_seen, 0.0);
    desk.effects.clear();
    // Tapping just above the picture shows it too, pulling down from there opens the Control Center.
    let above = desk.on(0.8, 0.0) - point(0.0, 14.0);
    desk.click(Contact::Touch(1), above);
    desk.wait(0.3);
    assert_eq!((desk.scene().bar_seen, desk.sent().len()), (1.0, 0));
}

#[test]
fn a_button_that_the_hand_leaves_is_not_pressed() {
    let mut desk = Desk::ready(1.0);
    desk.point_at_bar();
    let at = desk.button(Control::Bar(mirrorhand::bar::Button::Home));
    desk.swipe(Contact::Left, at, at + point(80.0, 0.0));
    assert!(desk.sent().is_empty());
}

#[test]
fn dragging_the_bar_moves_the_phone_pixel_by_pixel() {
    for contact in [Contact::Left, Contact::Touch(9)] {
        let mut desk = Desk::ready(1.5);
        let from = desk.point_at_bar();
        desk.click(contact, from);
        desk.wait(0.3);
        let before = desk.scene().phone;
        desk.contact(contact, Phase::Down, from);
        for i in 1..=100 {
            let by = point(-5.0 * i as f32, 1.0 * i as f32);
            desk.contact(contact, Phase::Move, from + by);
            if i > 5 {
                let now = desk.scene();
                assert_eq!((now.phone.x - before.x, now.phone.y - before.y), (by.x, by.y));
                assert!(now.stage.is_none(), "moving needs no redrawing");
                assert!((now.bar.center().x - now.phone.center().x).abs() <= 1.0);
            }
        }
        desk.contact(contact, Phase::Up, from);
        assert!(desk.effects.iter().any(|e| matches!(e, Effect::Save(s) if s.place.is_some())), "and the place is remembered");
        assert!(desk.sent().is_empty());
    }
}

#[test]
fn where_the_hand_lets_go_counts_even_if_no_movement_was_reported() {
    let mut desk = Desk::ready(1.0);
    let (from, before) = (desk.point_at_bar(), desk.picture());
    desk.contact(Contact::Left, Phase::Down, from);
    desk.contact(Contact::Left, Phase::Up, from + point(-300.0, 50.0));
    let moved = desk.picture();
    assert_eq!((moved.x - before.x, moved.y - before.y), (-300.0, 50.0));
    let corner = point(moved.x + 2.0, moved.bottom() - 2.0);
    desk.contact(Contact::Left, Phase::Down, corner);
    desk.contact(Contact::Left, Phase::Up, corner + point(60.0, -130.0));
    desk.wait(1.0);
    assert!(desk.picture().w < moved.w - 40.0);
}

#[test]
fn the_edges_of_the_monitor_pull_the_phone() {
    let mut desk = Desk::ready(1.0);
    let from = desk.point_at_bar();
    // The distance of the black body to the right side of the monitor.
    let gap_of = |desk: &Desk| 3840.0 - desk.picture().right() - 6.0;
    let gap = gap_of(&desk);
    desk.contact(Contact::Left, Phase::Down, from);
    let place = |desk: &mut Desk, wanted: f32| {
        desk.contact(Contact::Left, Phase::Move, from + point(gap - wanted, 0.0));
        desk.wait(0.4);
        // The hand goes on trembling a little.
        desk.contact(Contact::Left, Phase::Move, from + point(gap - wanted, 0.0));
        gap_of(desk)
    };
    assert_eq!(place(&mut desk, 40.0), 40.0);
    assert_eq!(place(&mut desk, 25.0), 12.0, "near the edge it is drawn there");
    assert_eq!(place(&mut desk, 40.0), 12.0, "and holds on a little longer");
    assert_eq!(place(&mut desk, 60.0), 60.0, "until the hand has gone far enough");
    assert_eq!(place(&mut desk, 61.0), 61.0);
}

#[test]
fn the_phone_cannot_be_lost() {
    let mut desk = Desk::ready(1.0);
    for target in [point(-5000.0, -5000.0), point(9000.0, 9000.0), point(-5000.0, 9000.0), point(9000.0, -9000.0)] {
        let from = desk.point_at_bar();
        desk.swipe(Contact::Left, from, target);
        let bar = desk.scene().bar;
        let (w, h) = (bar.right().min(3840.0) - bar.x.max(0.0), bar.bottom().min(2112.0) - bar.y.max(0.0));
        assert!(w > 60.0 && h == bar.h, "the bar stays in reach: {bar:?}");
        // Back to the middle for the next round.
        let from = desk.point_at_bar();
        desk.swipe(Contact::Left, from, point(1900.0, 600.0));
    }
}

#[test]
fn another_monitor_with_another_scaling_changes_the_size() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 2560.0, 1440.0, 1.0), monitor(2560.0, 3840.0, 2160.0, 2.0)]);
    desk.connect(IPHONE);
    let from = desk.point_at_bar();
    let (before, hand) = (desk.picture(), (from.x - desk.scene().bar.x) / desk.scene().bar.w);
    desk.contact(Contact::Left, Phase::Down, from);
    let to = point(4000.0, 300.0);
    desk.contact(Contact::Left, Phase::Move, to);
    desk.wait(0.5);
    let after = desk.picture();
    assert!((after.w / before.w - 2.0).abs() < 0.01, "{before:?} {after:?}");
    let bar = desk.scene().bar;
    assert!(((to.x - bar.x) / bar.w - hand).abs() < 0.02, "the hand still holds the same place of the bar");
}

#[test]
fn a_corner_changes_the_size_and_the_opposite_one_stays() {
    let mut desk = Desk::ready(1.0);
    let p = desk.scene().phone;
    let corner = point(p.x + 6.0, p.y + 6.0);
    assert_eq!(desk.app.cursor(corner, desk.now), Cursor::Falling);
    assert_eq!(desk.app.cursor(point(p.right() - 6.0, p.y + 6.0), desk.now), Cursor::Rising);
    let fixed = desk.picture();
    desk.contact(Contact::Left, Phase::Down, corner);
    for i in 1..=20 {
        desk.contact(Contact::Left, Phase::Move, corner + point(6.0, 12.0) * i as f32);
        assert!(desk.scene().stage.is_some(), "drawn where nothing can jump");
        // The black edge gets thinner by up to two pixels.
        assert!((desk.picture().right() - fixed.right()).abs() <= 2.0 && (desk.picture().bottom() - fixed.bottom()).abs() <= 2.0);
    }
    desk.contact(Contact::Left, Phase::Up, corner + point(6.0, 12.0) * 20.0);
    desk.wait(1.0);
    let small = desk.picture();
    assert!(small.w < fixed.w - 80.0 && desk.scene().stage.is_none());
    assert!((small.w / small.h - fixed.w / fixed.h).abs() < 0.003);
    assert!(desk.sent().is_empty());
}

#[test]
fn sizes_step_up_and_down_and_end_at_the_monitor() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 1920.0, 1080.0, 1.0)]);
    desk.connect(IPHONE);
    let mut last = desk.picture().h;
    for _ in 0..10 {
        desk.app.shortcut(Shortcut::Larger, desk.now);
        desk.wait(1.0);
        assert!(desk.picture().h >= last && desk.picture().bottom() <= 1032.0 && desk.scene().bar.y >= 0.0);
        last = desk.picture().h;
    }
    for _ in 0..12 {
        desk.app.shortcut(Shortcut::Smaller, desk.now);
        desk.wait(1.0);
        assert!(desk.picture().h <= last);
        last = desk.picture().h;
    }
    assert!((last / 784.0 - 0.5).abs() < 0.02, "{last}");
    desk.app.shortcut(Shortcut::Original, desk.now);
    desk.wait(1.0);
    assert!((desk.picture().w - 362.0).abs() <= 1.0);
}

#[test]
fn changing_the_size_ends_exactly_where_the_windows_are() {
    let mut desk = Desk::ready(1.5);
    desk.app.shortcut(Shortcut::Larger, desk.now);
    let mut last = None;
    for _ in 0..400 {
        desk.wait(0.004);
        if desk.scene().stage.is_none() {
            break;
        }
        last = Some(desk.picture());
    }
    let (last, rest) = (last.unwrap(), desk.picture());
    assert!((last.x - rest.x).abs() < 0.5 && (last.w - rest.w).abs() < 0.5 && (last.h - rest.h).abs() < 0.5, "{last:?} {rest:?}");
}

/// A surface for everything between two monitors could be larger than a graphics card allows.
#[test]
fn the_stage_covers_only_the_monitor_it_is_needed_on() {
    let settings = Settings { place: Some((5000.0, 500.0)), ..Settings::default() };
    let mut desk = Desk::with(settings, vec![monitor(0.0, 3840.0, 2160.0, 1.0), monitor(3840.0, 1920.0, 1080.0, 1.0)]);
    let second = Some(rect(3840.0, 0.0, 1920.0, 1080.0));
    desk.app.show(desk.now);
    assert_eq!(desk.scene().stage, second);
    desk.wait(1.0);
    assert_eq!(desk.scene().stage, None);
    desk.app.shortcut(Shortcut::Smaller, desk.now);
    assert_eq!(desk.scene().stage, second);
}

#[test]
fn the_mini_window_flies_into_a_corner_and_grows_on_a_click() {
    let mut desk = Desk::ready(1.0);
    desk.app.choose(Choice::Small, desk.now);
    desk.wait(1.0);
    let small = desk.scene().phone;
    assert!(small.w < 170.0 && 3840.0 - small.right() == 12.0 && 2112.0 - small.bottom() == 12.0, "{small:?}");
    assert_eq!(desk.scene().bar_seen, 0.0);
    // Pushed to the left it goes on to the left side.
    let from = small.center();
    desk.contact(Contact::Left, Phase::Down, from);
    for i in 1..=10 {
        desk.now += 0.01;
        desk.contact(Contact::Left, Phase::Move, from - point(180.0 * i as f32, 0.0));
    }
    desk.contact(Contact::Left, Phase::Up, from - point(1800.0, 0.0));
    assert!(desk.scene().glides);
    desk.wait(1.5);
    assert_eq!(desk.scene().phone.x, 12.0);
    let at = desk.scene().phone.center();
    desk.click(Contact::Left, at);
    desk.wait(1.0);
    assert!(desk.scene().phone.w > 380.0);
    assert!(desk.sent().is_empty(), "none of that is for the iPhone");
}

#[test]
fn the_hotkey_hides_and_shows_and_a_hidden_phone_lifts_its_fingers() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.wait(0.02);
    desk.app.toggle(desk.now);
    desk.wait(0.001);
    assert!(desk.fingers.is_empty());
    assert!(desk.scene().visible, "it fades");
    desk.wait(1.0);
    assert!(!desk.scene().visible);
    assert_eq!(desk.app.next(desk.now), None, "nothing to do while hidden");
    desk.effects.clear();
    desk.app.toggle(desk.now);
    desk.wait(1.0);
    assert!(desk.scene().visible && desk.scene().stage.is_none());
    assert!(desk.effects.contains(&Effect::Activate));
}

#[test]
fn without_animations_everything_jumps() {
    let mut desk = Desk::ready(1.0);
    let monitors = vec![monitor(0.0, 3840.0, 2160.0, 1.0)];
    desk.app.environment(Env { motion: false, ..env() }, monitors, desk.now);
    desk.wait(0.5);
    desk.app.shortcut(Shortcut::Larger, desk.now);
    assert!(!desk.app.animates(desk.now) && desk.scene().stage.is_none());
    desk.app.toggle(desk.now);
    assert!(!desk.scene().visible);
    desk.app.toggle(desk.now);
    assert!(desk.scene().visible && desk.scene().stage.is_none());
}

#[test]
fn a_still_picture_needs_no_work() {
    let mut desk = Desk::ready(1.0);
    desk.wait(5.0);
    assert_eq!(desk.app.next(desk.now), None);
    let before = desk.look();
    desk.wait(60.0);
    assert_eq!(desk.look(), before);
}

/// The window draws as often as the monitor shows a picture. A finger has to be lifted on time all the same.
#[test]
fn animations_do_not_hide_when_a_finger_is_due() {
    let mut desk = Desk::ready(1.0);
    let at = desk.on(0.5, 0.5);
    desk.contact(Contact::Left, Phase::Down, at);
    desk.contact(Contact::Left, Phase::Up, at);
    assert!(desk.app.animates(desk.now), "the dot appears");
    let due = desk.app.next(desk.now).expect("the finger has to be lifted") - desk.now;
    assert!((0.03..=0.08).contains(&due), "in {due} s");
}

#[test]
fn a_monitor_that_goes_away_gives_the_phone_back() {
    let (left, right) = (monitor(0.0, 1920.0, 1080.0, 1.0), monitor(1920.0, 1920.0, 1080.0, 1.0));
    let settings = Settings { place: Some((3200.0, 500.0)), ..Default::default() };
    let mut desk = Desk::with(settings, vec![left, right]);
    desk.connect(IPHONE);
    assert!(desk.scene().phone.x > 1920.0);
    desk.app.environment(env(), vec![left], desk.now);
    desk.wait(0.5);
    let phone: Rect = desk.picture();
    assert!(phone.x >= 0.0 && phone.right() <= 1920.0);
}

/// Windows 11 minimizes what stands on a monitor that is unplugged, or whose lid is closed.
#[test]
fn a_phone_that_goes_with_its_monitor_stands_on_the_other_one_again() {
    let (laptop, large) = (monitor(0.0, 2880.0, 1800.0, 2.0), monitor(0.0, 3440.0, 1440.0, 1.0));
    let ready = || {
        let mut desk = Desk::with(Settings::default(), vec![laptop]);
        desk.connect(IPHONE);
        desk
    };
    let stands = |desk: &Desk, on: Monitor| {
        let phone = desk.picture();
        assert!(!desk.app.hidden() && desk.scene().visible);
        assert!(phone.x >= 0.0 && phone.right() <= on.work.right() && phone.y >= 0.0 && phone.bottom() <= on.work.bottom(), "{phone:?}");
        assert!(!desk.effects.contains(&Effect::Activate), "whoever types goes on typing");
    };
    // Windows says the one or the other first.
    let mut desk = ready();
    desk.app.environment(env(), vec![large], desk.now);
    desk.wait(1.0);
    desk.app.vanish(desk.now);
    desk.wait(1.0);
    stands(&desk, large);
    desk.app.vanish(desk.now);
    desk.wait(1.0);
    assert!(desk.app.hidden(), "a second time it is meant");
    let mut desk = ready();
    desk.app.vanish(desk.now);
    desk.wait(2.0);
    assert!(desk.app.hidden());
    desk.app.environment(env(), vec![large], desk.now);
    desk.wait(1.0);
    stands(&desk, large);
    // Minimized a while ago, or hidden by the person: that is how they want it, and it comes back on the right monitor.
    for waits in [true, false] {
        let mut desk = ready();
        if waits {
            desk.app.vanish(desk.now);
            desk.wait(20.0);
        } else {
            desk.app.hide(desk.now);
            desk.wait(0.5);
        }
        desk.app.environment(env(), vec![large], desk.now);
        desk.wait(10.0);
        assert!(desk.app.hidden());
        desk.app.show(desk.now);
        desk.wait(1.0);
        desk.effects.clear();
        stands(&desk, large);
    }
    // And whoever closes the program meanwhile does not get it back.
    let mut desk = ready();
    desk.app.environment(env(), vec![large], desk.now);
    desk.app.close(desk.now);
    desk.app.vanish(desk.now);
    desk.wait(1.0);
    assert!(desk.app.hidden() && desk.effects.contains(&Effect::Quit));
}

// ---- The menu

#[test]
fn the_menu_opens_chooses_and_closes() {
    let mut desk = Desk::ready(1.0);
    desk.point_at_bar();
    let more = desk.button(Control::Bar(mirrorhand::bar::Button::More));
    desk.click(Contact::Left, more);
    desk.wait(0.2);
    assert!(desk.scene().menu.is_some());
    let at = desk.button(Control::Menu(Choice::OnTop));
    desk.click(Contact::Left, at);
    desk.wait(0.3);
    assert!(desk.scene().menu.is_none() && !desk.scene().on_top);
    // With the keyboard: open, down, Enter.
    desk.point_at_bar();
    desk.click(Contact::Left, more);
    desk.key(0x150, 0x28, true);
    desk.key(0x1C, 0x0D, true);
    assert_eq!(desk.sent(), [Command::Press(Button::Search)]);
    // A click beside it closes it and does nothing else.
    desk.wait(0.5);
    desk.point_at_bar();
    desk.click(Contact::Left, more);
    assert!(desk.scene().menu.is_some());
    let beside = desk.on(0.2, 0.9);
    desk.click(Contact::Left, beside);
    desk.wait(0.3);
    assert!(desk.scene().menu.is_none() && desk.sent().is_empty());
}

#[test]
fn the_menu_has_the_control_center_and_the_original_size() {
    let mut desk = Desk::ready(1.0);
    let usual = desk.picture();
    desk.app.shortcut(Shortcut::Larger, desk.now);
    desk.wait(1.0);
    assert!(desk.picture().h > usual.h);
    let mut choose = |shortcut, text: &str| {
        desk.point_at_bar();
        let more = desk.button(Control::Bar(mirrorhand::bar::Button::More));
        desk.click(Contact::Left, more);
        desk.wait(0.2);
        desk.effects.clear();
        let buttons = desk.app.buttons(desk.now);
        let (_, said, place) = buttons.iter().find(|b| b.0 == Control::Menu(Choice::Do(shortcut))).expect("it is in the menu");
        assert_eq!(said, text);
        desk.click(Contact::Left, place.center());
        desk.wait(1.0);
        (desk.picture().h, desk.sent().iter().filter_map(finger).count())
    };
    assert_eq!(choose(Shortcut::Original, "Originalgrösse"), (usual.h, 0));
    assert!(choose(Shortcut::ControlCenter, "Kontrollzentrum").1 > 15);
}

/// A small laptop with a touch screen: the last entry ends the program and must stay in reach.
#[test]
fn a_menu_for_fingers_fits_on_a_small_monitor() {
    let small = monitor(0.0, 1920.0, 1200.0, 1.5);
    let mut desk = Desk::with(Settings::default(), vec![small]);
    desk.connect((1284, 2778));
    desk.point_at_bar();
    let more = desk.button(Control::Bar(mirrorhand::bar::Button::More));
    desk.click(Contact::Touch(1), more);
    desk.wait(0.2);
    let rows: Vec<_> = desk.app.buttons(desk.now).into_iter().filter(|b| matches!(b.0, Control::Menu(_))).map(|b| b.2).collect();
    assert_eq!(rows.len(), 18);
    assert!(rows[0].h > 35.0 * 1.5, "made for fingers: {:?}", rows[0]);
    assert!(rows[0].y >= small.work.y && rows[17].bottom() <= small.work.bottom(), "{:?}", rows[17]);
}

#[test]
fn quitting_saves_fades_and_then_ends() {
    let mut desk = Desk::ready(1.0);
    desk.app.choose(Choice::Quit, desk.now);
    desk.wait(0.05);
    assert!(desk.effects.iter().any(|e| matches!(e, Effect::Save(_))) && !desk.effects.contains(&Effect::Quit));
    desk.wait(1.0);
    assert!(desk.effects.contains(&Effect::Quit));
}

#[test]
fn a_service_that_does_not_start_is_no_secret() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 1920.0, 1080.0, 1.0)]);
    desk.app.show(desk.now);
    desk.app.open_card(None, desk.now);
    let card = |desk: &Desk, text: &str| desk.app.corner_texts(desk.now).iter().any(|t| t.0 == text);
    let ended = |desk: &mut Desk, times| {
        desk.app.service(service::News::Ended(times, "No module named 'mirrorhand'".into()));
        desk.wait(0.1);
    };
    ended(&mut desk, 2);
    assert!(card(&desk, "Empfänger startet") && !desk.look().contains("No module"), "the first failures are normal");
    ended(&mut desk, 3);
    assert!(card(&desk, "Der Dienst startet nicht") && desk.look().contains("No module named 'mirrorhand'"));
    desk.app.service(service::News::Started);
    desk.wait(0.1);
    assert!(card(&desk, "Der Dienst startet nicht"), "it may well end again");
    desk.state(state(Mode::Ready));
    assert!(card(&desk, "Empfänger startet") && !desk.look().contains("No module"));
}

fn told(desk: &mut Desk) -> Vec<String> {
    desk.collect();
    let effects = std::mem::take(&mut desk.effects);
    effects.into_iter().filter_map(|e| if let Effect::Tell(message) = e { Some(message.title) } else { None }).collect()
}

#[test]
fn an_iphone_that_comes_is_announced_once() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 1920.0, 1080.0, 1.0)]);
    desk.header(Status::Waiting);
    assert_eq!(told(&mut desk), Vec::<String>::new());
    desk.header(Status::Connecting);
    desk.header(Status::Running);
    assert_eq!(told(&mut desk), ["Test iPhone ist jetzt verbunden"]);
    for (status, seconds) in [(Status::Interrupted, 30.0), (Status::Waiting, 599.0), (Status::Running, 5.0), (Status::Asleep, 4000.0), (Status::Running, 1.0)] {
        desk.header(status);
        desk.wait(seconds);
        assert_eq!(told(&mut desk), Vec::<String>::new(), "{status:?}");
    }
    desk.header(Status::Waiting);
    desk.wait(601.0);
    desk.header(Status::Running);
    assert_eq!(told(&mut desk).len(), 1, "that is a new visit");
}

#[test]
fn the_window_comes_with_the_iphone_but_leaves_the_keyboard_where_it_is() {
    let mut desk = Desk::with(Settings::default(), vec![monitor(0.0, 1920.0, 1080.0, 1.0)]);
    let shared = |notify: bool| Shared::of(&json!({"notify": {"pc": notify}}));
    desk.app.share(shared(false), desk.now);
    assert!(desk.app.hidden(), "as after a start with Windows");
    desk.header(Status::Running);
    desk.collect();
    assert!(!desk.app.hidden() && !desk.effects.contains(&Effect::Activate));
    assert_eq!(told(&mut desk), Vec::<String>::new(), "switched off");
}

#[test]
fn notifications_of_the_iphone_become_messages_of_windows() {
    let mut desk = Desk::ready(1.0);
    let mut send = |value| {
        desk.app.word(Word::Event("notice".into(), value), 0, desk.now);
        desk.collect();
        std::mem::take(&mut desk.effects)
    };
    let new = json!({"id": "a-7", "change": "new", "app": "Messages", "title": "Mia", "subtitle": "", "text": "Bis gleich", "silent": false});
    let message = Message { tag: "iphone a-7".into(), title: "Mia".into(), text: "Bis gleich".into(), from: "Messages".into(), ..Default::default() };
    assert_eq!(send(new), [Effect::Tell(message)]);
    assert_eq!(send(json!({"id": "a-7", "change": "changed", "title": "Mia (2)"})), []);
    assert_eq!(send(json!({"id": "a-7", "change": "gone"})), [Effect::Untell("iphone a-7".into())]);
    assert_eq!(send(json!({"id": "a-8", "change": "new", "title": "News", "silent": true})), []);
}

#[test]
fn the_person_chooses_the_language_and_the_keys() {
    let mut desk = Desk::ready(1.0);
    let title = |desk: &Desk| desk.app.badge(desk.now).text;
    assert!(title(&desk).contains("Verbunden"));
    desk.app.share(Shared::of(&json!({"language": "en", "shortcuts": {"home": "Ctrl+Shift+H", "window": ""}})), desk.now);
    assert!(title(&desk).contains("Connected"));
    assert_eq!(desk.app.everywhere(), None);
    desk.app.environment(env(), vec![monitor(0.0, 3840.0, 2160.0, 1.0)], desk.now);
    assert_eq!(desk.app.language(), Language::English, "whatever Windows speaks");
    let (shift, h) = ((0x2A, 0x10), (0x23, 0x48));
    for (scan, code) in [CTRL, shift, h] {
        desk.key(scan, code, true);
    }
    assert!(desk.sent().contains(&Command::Press(Button::Home)));
}
