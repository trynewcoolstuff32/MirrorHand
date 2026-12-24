// SPDX-License-Identifier: FSL-1.1-MIT
//! The small parts by themselves: words, settings, places, shapes, movement, menus, and what the drawings show.

use std::path::PathBuf;

use mirrorhand::anim::{Fade, Feel, Spring};
use mirrorhand::geometry::{Rect, point, rect, rounded};
use mirrorhand::gpu::Gpu;
use mirrorhand::menu::{Entry, Menu};
use mirrorhand::phone::{Phone, Picture, Zone};
use mirrorhand::place::{self, Monitor};
use mirrorhand::png::{self, Pixels};
use mirrorhand::render::{self, Options, Painter, render};
use mirrorhand::settings::Settings;
use mirrorhand::text::Lettering;
use mirrorhand::theme;
use mirrorhand::words::{Language, doing};

/// A folder of its own for each test.
fn folder(test: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("mirrorhand-parts-{}-{test}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    folder
}

// ---- Words

#[test]
fn steps_have_words_in_both_languages() {
    for (step, what, german, english) in [
        ("open", "Safari", "öffnet Safari", "opens Safari"),
        ("open", "", "öffnet eine App", "opens an app"),
        ("tap", "Wi-Fi", "tippt auf «Wi-Fi»", "taps “Wi-Fi”"),
        ("tap", " 210.5 433 ", "tippt", "taps"),
        ("tap", "7", "tippt auf «7»", "taps “7”"),
        ("type", "12", "schreibt 12 Zeichen", "types 12 characters"),
        ("type", "1", "schreibt 1 Zeichen", "types 1 character"),
        ("scroll", "down 3", "scrollt nach unten", "scrolls down"),
        ("scroll", "Privacy", "scrollt zu «Privacy»", "scrolls to “Privacy”"),
        ("flick", "left", "wischt nach links", "swipes left"),
        ("flick", "Photos", "wischt", "swipes"),
        ("tap", "up", "tippt auf «up»", "taps “up”"),
        ("home", "", "geht zum Home-Bildschirm", "goes to the Home Screen"),
        ("pinch", "out", "zoomt", "zooms"),
    ] {
        assert_eq!(doing(step, what, "ignored", Language::German), german);
        assert_eq!(doing(step, what, "ignored", Language::English), english);
    }
    assert_eq!(doing("something new", "x", " checks the bill ", Language::German), "checks the bill");
    assert_eq!(doing("", "", "", Language::German), "");
}

// ---- Settings

#[test]
fn settings_come_back_and_a_broken_file_is_no_reason_to_fail() {
    let file = folder("settings").join("deeper").join("window.json");
    assert_eq!(Settings::load(&file), Settings::default(), "there is none on the first day");
    let settings = Settings { place: Some((-1200.5, 300.0)), size: 1.15, on_top: false, ctrl_is_cmd: false, ..Default::default() };
    settings.save(&file).unwrap();
    assert_eq!(Settings::load(&file), settings);
    for (text, wanted) in [
        ("", Settings::default()),
        ("{\"size\": 1.", Settings::default()),
        ("[1, 2]", Settings::default()),
        ("{\"size\": \"large\"}", Settings::default()),
        ("{\"size\": 1.3, \"from a later version\": {}}", Settings { size: 1.3, ..Default::default() }),
        ("{\"size\": 900, \"place\": [1e30, 0], \"small_place\": [10, 20]}", Settings { size: 3.0, small_place: Some((10.0, 20.0)), ..Default::default() }),
    ] {
        std::fs::write(&file, text).unwrap();
        assert_eq!(Settings::load(&file), wanted, "{text}");
    }
}

// ---- Places

const WORK: Rect = rect(0.0, 0.0, 1600.0, 1000.0);
const MONITOR: Monitor = Monitor { bounds: rect(0.0, 0.0, 1600.0, 1040.0), work: WORK, scale: 1.0 };

#[test]
fn the_nearest_monitor_counts() {
    let left = Monitor { bounds: rect(-1000.0, 0.0, 1000.0, 800.0), work: rect(-1000.0, 0.0, 1000.0, 760.0), scale: 2.0 };
    let both = [MONITOR, left];
    assert_eq!(place::monitor(&both, point(-5.0, 10.0)), left);
    assert_eq!(place::monitor(&both, point(5.0, 5000.0)), MONITOR);
    assert_eq!(place::monitor(&both, point(-4000.0, 5000.0)), left);
    assert!(place::monitor(&[], point(0.0, 0.0)).work.w > 0.0, "while a monitor is plugged in there may be none");
}

#[test]
fn a_size_never_leaves_the_monitor() {
    let picture = (1284, 2778);
    let fits = |size| Phone::new(picture, place::unit(picture, size, &MONITOR)).body;
    assert!(fits(0.5).h < fits(0.7).h && fits(0.7).h < fits(5.0).h);
    let high = place::inside(fits(5.0), &MONITOR);
    assert!(high.y >= 48.0 && high.bottom() <= 1000.0, "with room for the bar: {high:?}");
    assert!(place::unit((2778, 1284), 5.0, &MONITOR) * 2.0 < 5.0, "in landscape the width counts");
    assert!(place::unit((1, 1), 1.0, &Monitor { work: rect(0.0, 0.0, 1.0, 1.0), ..MONITOR }) > 0.0);
}

#[test]
fn edges_pull_and_hold() {
    let at = |x: f32| place::pulled(rect(x, 100.0, 300.0, 600.0), &MONITOR, false);
    assert_eq!(at(30.0), Some(12.0));
    assert_eq!(at(34.0), None);
    assert_eq!(at(1290.0), Some(1288.0));
    assert_eq!(at(700.0), None);
    let held = |x: f32| place::pulled(rect(x, 100.0, 300.0, 600.0), &MONITOR, true);
    assert_eq!(held(40.0), Some(12.0), "it takes more to get loose");
    assert_eq!(held(45.0), None);
}

#[test]
fn the_mini_window_goes_where_it_is_thrown() {
    let body = rect(700.0, 400.0, 160.0, 340.0);
    let corner = |x, y| place::corner(body, point(x, y), &MONITOR);
    assert_eq!(corner(0.0, 0.0), rect(12.0, 648.0, 160.0, 340.0));
    assert_eq!(corner(2000.0, -2000.0), rect(1428.0, 12.0, 160.0, 340.0));
    assert_eq!(corner(-2000.0, 2000.0), rect(12.0, 648.0, 160.0, 340.0));
}

#[test]
fn a_new_size_keeps_the_middle_or_the_edge() {
    let resized = |x: f32| place::resized(rect(x, 200.0, 300.0, 600.0), 360.0, 720.0, &MONITOR);
    assert_eq!(resized(600.0), rect(570.0, 140.0, 360.0, 720.0));
    assert_eq!(resized(12.0).x, 12.0);
    assert_eq!(resized(1288.0).right(), 1588.0);
}

#[test]
fn steps_and_corners_change_the_size() {
    assert_eq!(place::step(1.0, true), 1.15);
    assert_eq!(place::step(1.0, false), 0.85);
    assert_eq!(place::step(1.01, true), 1.15, "nearly there counts as there");
    assert_eq!(place::step(1.75, true), 1.75);
    assert_eq!(place::step(0.5, false), 0.5);
    let dragged = |to| place::dragged(1.0, point(0.0, 0.0), point(300.0, 600.0), to);
    assert_eq!(dragged(point(300.0, 600.0)), 1.0);
    assert_eq!(dragged(point(360.0, 720.0)), 1.2);
    assert_eq!(dragged(point(-600.0, 300.0)), 0.5, "across the diagonal nothing grows, and never below the smallest");
    assert_eq!(dragged(point(9000.0, 9000.0)), 1.75);
    assert_eq!(place::from_corner(point(100.0, 100.0), 30.0, 60.0, false, true), rect(70.0, 100.0, 30.0, 60.0));
    assert_eq!(place::from_corner(point(100.0, 100.0), 30.0, 60.0, true, false), rect(100.0, 40.0, 30.0, 60.0));
}

// ---- The phone

#[test]
fn what_a_hand_means_depends_on_where_it_comes_down() {
    let phone = Phone::new((1284, 2778), 1.0).moved(point(1000.0, 100.0));
    let (s, zone) = (phone.screen, |x, y| phone.zone(point(x, y), 1.0));
    let spot = |zone| match zone {
        Zone::Picture(at) => (0, at.x, at.y),
        Zone::Edge(at) => (1, at.x, at.y),
        other => panic!("{other:?}"),
    };
    assert_eq!(spot(zone(s.center().x, s.center().y)), (0, 0.5, 0.5));
    assert_eq!(spot(zone(s.center().x, s.bottom() + 20.0)), (1, 0.5, 1.0));
    assert_eq!(spot(zone(s.x - 20.0, s.center().y)), (1, 0.0, 0.5));
    assert_eq!(spot(zone(s.right() - 10.0, s.y - 3.0)).2, 0.0, "the whole side counts, up to its end");
    assert_eq!(zone(s.right() + 3.0, s.bottom() + 3.0), Zone::Corner { right: true, down: true });
    assert_eq!(zone(s.x + 1.0, s.bottom() - 1.0), Zone::Corner { right: false, down: true }, "beyond the round corner of the picture");
    assert_eq!(zone(s.center().x, s.bottom() + 25.0), Zone::Outside);
    assert_eq!(phone.zone(point(s.center().x, s.bottom() + 25.0), 1.5), Zone::Edge(phone.nearest(point(s.center().x, s.bottom()))));
}

#[test]
fn phones_with_a_home_button_have_nearly_square_corners() {
    let (new, old) = (Phone::new((1284, 2778), 1.0), Phone::new((750, 1334), 1.0));
    assert!(new.tall && !old.tall && old.corner() < new.corner() / 2.0);
    assert!(Phone::new((2778, 1284), 1.0).tall && !Phone::new((2778, 1284), 1.0).portrait());
    assert_eq!(Phone::mixed(new.numbers(), true), new, "a movement ends exactly on the phone at rest");
}

// ---- Shapes and movement

#[test]
fn rounded_corners_stay_inside_and_pass_where_a_circle_would() {
    for (area, radius) in [(rect(10.0, 20.0, 300.0, 600.0), 40.0), (rect(0.0, 0.0, 100.0, 30.0), 15.0), (rect(5.0, 5.0, 50.0, 50.0), 90.0)] {
        let path = rounded(area, radius);
        let on = |a: f32, b: f32, c: f32, d: f32| (a + 3.0 * b + 3.0 * c + d) / 8.0; // the middle of a curve
        let mut from = path.start;
        let mut middle = f32::MAX;
        for [a, b, to] in &path.curves {
            for p in [a, b, to] {
                let inside = area.inset(-0.01);
                assert!(p.x >= inside.x && p.x <= inside.right() && p.y >= inside.y && p.y <= inside.bottom(), "{p:?} is outside of {area:?}");
            }
            let half = point(on(from.x, a.x, b.x, to.x), on(from.y, a.y, b.y, to.y));
            middle = middle.min((half.x - area.right()).hypot(half.y - area.y));
            from = *to;
        }
        let round = radius.min(area.w.min(area.h) / 2.0);
        assert!((middle - round * (2.0_f32.sqrt() - 1.0)).abs() < 0.02 * round, "{middle} for a radius of {round}");
        assert!((from - path.start).x.abs() < 0.01 && (from - path.start).y.abs() < 0.01 && path.closed, "it ends where it began");
    }
    assert_eq!(rounded(WORK, 0.0).curves.len(), 4, "four sides");
}

#[test]
fn a_spring_that_is_turned_around_never_jumps() {
    let feel = Some(Feel { response: 0.4, damping: 0.8 });
    let mut spring = Spring::at(0.0);
    spring.aim(100.0, 1.0, feel);
    let (before, speed) = (spring.value(1.1), (spring.value(1.1) - spring.value(1.099)) / 0.001);
    spring.aim(-50.0, 1.1, feel);
    let after = (spring.value(1.101) - spring.value(1.1)) / 0.001;
    assert!((spring.value(1.1) - before).abs() < 0.01 && (after - speed).abs() < 0.05 * speed.abs(), "{speed} becomes {after}");
    assert!(!spring.rests(1.2) && spring.rests(9.0) && spring.value(9.0) == -50.0);
    spring.aim(7.0, 9.0, None);
    assert!(spring.value(9.0) == 7.0 && spring.rests(9.0), "without animations it is there at once");
    let stiff = Spring::thrown(0.0, 0.0, 10.0, 0.0, Some(Feel { response: 0.3, damping: 1.0 }));
    assert!((0..100).all(|i| stiff.value(f64::from(i) / 100.0) <= 10.0), "damped enough it never goes too far");
}

#[test]
fn a_fade_that_turns_back_halfway_takes_half_the_time() {
    let mut fade = Fade::at(0.0);
    fade.aim(1.0, 0.0, 1.0);
    let half = (0..1000).map(|i| f64::from(i) / 1000.0).find(|t| fade.value(*t) >= 0.5).unwrap();
    fade.aim(0.0, half, 1.0);
    assert!(!fade.rests(half + 0.49) && fade.rests(half + 0.52) && fade.value(half + 0.52) == 0.0);
}

// ---- The menu

#[test]
fn a_menu_stays_on_the_monitor_and_its_lines_are_no_entries() {
    let letters = Lettering::new().unwrap();
    let entries = || vec![Entry::new(1, "One", "Ctrl 1"), Entry::Line, Entry::new(2, "Two", ""), Entry::Line];
    let open = |under: Rect, touch| Menu::new(entries(), under, WORK, 1.0, touch, &letters).unwrap();
    let mut menu = open(rect(800.0, 100.0, 40.0, 40.0), false);
    assert!(menu.sheet.y > 140.0 && (menu.sheet.right() - 840.0).abs() < 1.0);
    assert!(open(rect(0.0, 100.0, 40.0, 40.0), false).sheet.x >= 0.0);
    assert!(open(rect(800.0, 950.0, 40.0, 40.0), false).sheet.bottom() < 950.0, "above, if there is no room below");
    assert!(open(rect(800.0, 100.0, 40.0, 40.0), true).sheet.h > menu.sheet.h, "more room for fingers");
    let low = Rect { h: 80.0, ..WORK };
    let tight = Menu::new(entries(), rect(800.0, 10.0, 40.0, 40.0), low, 1.0, true, &letters).unwrap();
    assert!(
        tight.sheet.bottom() <= low.bottom() && tight.choices().all(|(_, _, place)| place.bottom() <= low.bottom()),
        "lower rows, if there is no room for all"
    );
    assert_eq!(menu.chosen(), None);
    let mut seen = Vec::new();
    for down in [true, true, true, false] {
        menu.step(down);
        seen.push(menu.chosen().unwrap());
    }
    assert_eq!(seen, [1, 2, 1, 2], "around the ends and past the lines");
    let places: Vec<_> = menu.choices().map(|(does, text, place)| (does, text.to_owned(), place)).collect();
    assert_eq!(places.len(), 2);
    assert_eq!(menu.find(places[1].2.center()), Some(2));
    let between = point(places[0].2.center().x, (places[0].2.bottom() + places[1].2.y) / 2.0);
    assert_eq!(menu.find(between), None);
}

// ---- Drawings

const PLAIN: Options = Options { scale: 1.0, size: 1.0, dark: false, language: Language::English, picture: None, desk: None };

fn at(pixels: &Pixels, x: f32, y: f32) -> [u8; 3] {
    let i = (y as usize * pixels.width as usize + x as usize) * 4;
    pixels.data[i..i + 3].try_into().unwrap()
}

fn light(color: [u8; 3]) -> u32 {
    color.iter().map(|c| u32::from(*c)).sum()
}

#[test]
fn every_scene_can_be_drawn_and_none_equals_another() {
    let painter = Painter::new(None).unwrap();
    let mut all: Vec<(String, Vec<u8>)> = Vec::new();
    for (name, language) in render::names().split(", ").zip([Language::German, Language::English].into_iter().cycle()) {
        let options = Options { size: 0.7, dark: all.len() % 4 > 1, language, ..PLAIN };
        let picture = painter.draw(name, &options).unwrap();
        assert_eq!(picture.data.len(), (picture.width * picture.height * 4) as usize);
        for (other, data) in &all {
            assert!(*data != picture.data, "{name} looks like {other}");
        }
        all.push((name.into(), picture.data));
    }
    assert!(render("nothing", &PLAIN).is_err());
}

/// Windows cuts off the message of an error where it gets long. The list has to be complete all the same.
#[test]
fn a_wrong_scene_shows_all_there_are() {
    let file = std::env::temp_dir().join("mirrorhand-no-such-scene.png");
    let ran = std::process::Command::new(env!("CARGO_BIN_EXE_mirrorhand")).args(["--render", "nothing"]).arg(&file).output().unwrap();
    let said = String::from_utf8_lossy(&ran.stderr);
    assert!(!ran.status.success() && !file.exists());
    assert!(said.contains("«nothing»") && said.contains(&render::names()), "{said}");
}

/// The frame of the «Send» button of a question. Everybody has to see at once what they say yes to.
#[test]
fn a_question_leaves_only_its_subject_bright() {
    let painter = Painter::new(None).unwrap();
    let picture = |name| painter.draw(name, &PLAIN).unwrap();
    let (before, asked) = (picture("phone"), picture("asks"));
    let (w, h) = (before.width as f32, before.height as f32);
    let screen = Rect::around(point(w / 2.0, h / 2.0 + 24.0), 362.0, 783.0);
    let on = |p: &Pixels, x: f32, y: f32| light(at(p, screen.x + x * screen.w, screen.y + y * screen.h));
    let (inside, outside) = ((0.158, 0.93), (0.5, 0.7));
    assert!(on(&asked, inside.0, inside.1).abs_diff(on(&before, inside.0, inside.1)) <= 6, "as it was");
    assert!(on(&asked, outside.0, outside.1) * 10 < on(&before, outside.0, outside.1) * 8, "clearly darker");
}

#[test]
fn pictures_can_be_saved_and_loaded() {
    let file = folder("png").join("small.png");
    // Half transparent red, premultiplied, and opaque white.
    let small = Pixels { width: 2, height: 1, data: vec![0, 0, 128, 128, 255, 255, 255, 255] };
    png::save(&file, &small).unwrap();
    let back = png::load(&file).unwrap();
    assert_eq!((back.width, back.height, back.data), (2, 1, small.data));
    assert!(png::load(&folder("png").join("none.png")).is_err());
}

/// The writer may overwrite a picture while it is being copied to the graphics card.
#[test]
fn a_torn_picture_is_not_shown() {
    let gpu = Gpu::new().unwrap();
    let mut picture = Picture::default();
    let pixels = vec![200_u8; 8 * 8 * 4];
    let mut upload = |whole: bool| unsafe { picture.upload(&gpu, (8, 8), 32, pixels.as_ptr(), || whole).unwrap() };
    assert!(!upload(false));
    assert!(upload(true));
    assert!(!upload(false));
    assert!(picture.bitmap().is_some(), "the one before stays");
}

#[test]
fn the_colours_of_a_high_contrast_theme_are_used_as_they_are() {
    let (black, white, yellow) = (theme::BLACK, theme::WHITE, theme::ASKING);
    let surface = theme::contrast(black, white, yellow, black);
    assert_eq!((surface.solid, surface.sheet, surface.ink, surface.pressed), (black, black, white, yellow));
    assert_eq!(surface.shadow.a, 0.0);
}
