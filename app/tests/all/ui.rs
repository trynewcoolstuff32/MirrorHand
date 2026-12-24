// SPDX-License-Identifier: FSL-1.1-MIT
//! The blocks of the design: whether a person sees which one matters, which one is selected, and where the keyboard is.

use mirrorhand::canvas::{Canvas, Color};
use mirrorhand::geometry::{Rect, corners, point, rect, rounded};
use mirrorhand::gpu::Gpu;
use mirrorhand::icons::{self, Icon};
use mirrorhand::png::Pixels;
use mirrorhand::text::Lettering;
use mirrorhand::theme::{self, BLACK, DARK, LIGHT, Surface, WHITE};
use mirrorhand::ui::{self, Rank, Row, State, Ui};

struct Sheet {
    canvas: Canvas,
    size: (u32, u32),
}

impl Sheet {
    fn new(w: u32, h: u32) -> Sheet {
        Sheet { canvas: Canvas::new(Gpu::new().unwrap(), Lettering::new().unwrap()).unwrap(), size: (w, h) }
    }

    /// Draws on the ground of a page.
    fn on(&self, colors: &Surface, k: f32, draw: impl Fn(&Ui)) -> Pixels {
        let (w, h) = self.size;
        let out = self.canvas.gpu.off_screen(w, h).unwrap();
        let paint = |c: &Canvas| {
            c.fill(&rounded(rect(0.0, 0.0, w as f32, h as f32), 0.0), colors.page[1])?;
            draw(&Ui { canvas: c, colors, k });
            Ok(())
        };
        self.canvas.paint(&out.bitmap, paint).unwrap();
        Pixels { width: w, height: h, data: out.read(&self.canvas.gpu).unwrap() }
    }
}

fn at(pixels: &Pixels, x: u32, y: u32) -> Color {
    let i = ((y * pixels.width + x) * 4) as usize;
    let [b, g, r] = [0, 1, 2].map(|n| f32::from(pixels.data[i + n]) / 255.0);
    Color { r, g, b, a: 1.0 }
}

fn near(a: Color, b: Color) -> bool {
    [a.r - b.r, a.g - b.g, a.b - b.b].iter().all(|d| d.abs() < 0.012)
}

/// `over` on `ground`, as a person sees it.
fn on(over: Color, ground: Color) -> Color {
    Color { a: 1.0, ..ground.mix(Color { a: 1.0, ..over }, over.a) }
}

fn luminance(color: Color) -> f32 {
    let [r, g, b] = [color.r, color.g, color.b].map(|c| if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) });
    0.2126 * r + 0.7152 * g + 0.0722 * b
}

/// From 1, the same, to 21, black on white. The guidelines for readable text ask for 4.5, and for 3 where it is large.
fn contrast(a: Color, b: Color) -> f32 {
    let (a, b) = (luminance(a), luminance(b));
    (a.max(b) + 0.05) / (a.min(b) + 0.05)
}

const AT: Rect = rect(20.0, 20.0, 160.0, 40.0);

#[test]
fn text_can_be_read_on_every_ground() {
    for (name, s, behind) in [("light", LIGHT, [WHITE, theme::ASKING, BLACK]), ("dark", DARK, [WHITE, theme::ASKING, BLACK])] {
        for ground in s.page {
            assert!(contrast(s.ink, ground) > 12.0 && contrast(on(s.faint, ground), ground) > 4.5, "{name}, on a page");
            assert!(contrast(s.ink, on(s.grey, ground)) > 7.0, "{name}, on a quiet button");
        }
        assert!(contrast(s.on_blue, s.blue) > 3.0, "{name}, on the blue of the design");
        for glass in [s.glass[0], s.glass[1], s.sheet] {
            for desk in behind {
                let ground = on(glass, desk);
                assert!(contrast(s.ink, ground) > 7.0, "{name}: {:.1} on glass over {desk:?}", contrast(s.ink, ground));
            }
        }
    }
}

#[test]
fn only_the_main_button_is_blue_and_every_one_answers() {
    let sheet = Sheet::new(200, 80);
    for colors in [LIGHT, DARK] {
        let ground = colors.page[1];
        let draw = |rank, state| at(&sheet.on(&colors, 1.0, |ui| ui.button(AT, rank, "OK", None, state).unwrap()), 40, 40);
        let rest = State::default();
        let states = [rest, State::new(true, false), State::new(true, true), State { off: true, ..rest }];
        let [still, hover, pressed, off] = states.map(|s| draw(Rank::Main, s));
        assert!(near(still, colors.blue), "{still:?}");
        assert!(luminance(hover) > luminance(still) && luminance(pressed) < luminance(still));
        assert!(!near(off, still) && !near(off, ground), "what cannot be used is weaker, but there");
        assert!(near(draw(Rank::Quiet, rest), on(colors.grey, ground)) && !near(draw(Rank::Quiet, rest), ground));
        for rank in [Rank::Plain, Rank::Link] {
            assert!(near(draw(rank, rest), ground), "only a text");
        }
        for rank in [Rank::Quiet, Rank::Plain, Rank::Link] {
            let all = states[..3].iter().map(|s| luminance(draw(rank, *s))).collect::<Vec<_>>();
            assert!((all[1] - all[0]).abs() > 0.003 && (all[2] - all[0]).abs() > (all[1] - all[0]).abs(), "{rank:?} answers: {all:?}");
        }
    }
}

#[test]
fn the_keyboard_is_seen_around_everything_that_can_be_pressed() {
    let sheet = Sheet::new(200, 80);
    let focus = State { focus: true, ..Default::default() };
    type Draw = fn(&Ui, State);
    let all: [Draw; 5] = [
        |ui, s| ui.button(AT, Rank::Main, "OK", None, s).unwrap(),
        |ui, s| ui.button(AT, Rank::Plain, "OK", Some(icons::bolt), s).unwrap(),
        |ui, s| ui.tool(AT, icons::folder, 20.0, false, s).unwrap(),
        |ui, s| ui.row(AT, Row { icon: Some(icons::gear), text: "Row", selected: false }, s).unwrap(),
        |ui, s| ui.row(AT, Row { icon: None, text: "Row", selected: true }, s).unwrap(),
    ];
    for (i, draw) in all.into_iter().enumerate() {
        let ring = |s| at(&sheet.on(&LIGHT, 1.0, |ui| draw(ui, s)), 100, 17);
        assert!(near(ring(State::default()), LIGHT.page[1]), "{i}: nothing beside it");
        assert!(contrast(ring(focus), LIGHT.page[1]) > 3.0, "{i}: a line around it");
    }
}

/// Whether a pixel of about this colour is in an area.
fn has(pixels: &Pixels, area: Rect, color: Color) -> bool {
    (area.y as u32..area.bottom() as u32).any(|y| (area.x as u32..area.right() as u32).any(|x| near(at(pixels, x, y), color)))
}

#[test]
fn a_selected_row_is_white_on_blue() {
    let sheet = Sheet::new(200, 80);
    let draw = |selected, off| {
        let row = Row { icon: Some(icons::folder), text: "Dateien", selected };
        sheet.on(&LIGHT, 1.2, |ui| ui.row(AT, row, State { off, ..Default::default() }).unwrap())
    };
    let words = rect(80.0, 22.0, 95.0, 36.0);
    let (rest, selected, off) = (draw(false, false), draw(true, false), draw(false, true));
    assert!(near(at(&rest, 175, 40), LIGHT.page[1]) && has(&rest, words, LIGHT.ink));
    assert!(near(at(&selected, 175, 40), LIGHT.blue) && has(&selected, words, WHITE));
    assert!(!has(&off, words, LIGHT.ink), "it cannot be used now");
    let bare = |text| sheet.on(&LIGHT, 1.0, |ui| ui.row(AT, Row { icon: None, text, selected: false }, State::default()).unwrap());
    assert!(has(&bare("W"), rect(20.0, 20.0, 30.0, 40.0), LIGHT.ink), "without a symbol the text begins at the left");
    assert!(near(at(&bare(&"W".repeat(60)), 175, 40), LIGHT.page[1]), "a long text ends before the row does");
}

#[test]
fn a_line_is_sharp_at_every_scaling() {
    let sheet = Sheet::new(40, 40);
    for (k, high) in [(0.7, 1), (1.0, 1), (1.4, 1), (1.6, 2), (3.0, 3)] {
        let drawn = sheet.on(&LIGHT, k, |ui| ui.line(5.0, 12.4, 30.0).unwrap());
        let rows: Vec<u32> = (0..40).filter(|y| !near(at(&drawn, 20, *y), LIGHT.page[1])).collect();
        assert_eq!(rows, (12..12 + high).collect::<Vec<_>>(), "at {k}");
        assert!(near(at(&drawn, 20, 12), on(LIGHT.line, LIGHT.page[1])));
    }
}

#[test]
fn the_wheel_goes_from_spoke_to_spoke() {
    let mut now = 100.0;
    let mut seen = Vec::new();
    for _ in 0..8 {
        let next = ui::next_turn(now);
        assert!(next > now && next - now <= theme::ui::TURN / 8.0 + 1e-9);
        assert_eq!(ui::turn(now), ui::turn(next - 1e-6), "nothing moves in between, so nothing has to be drawn");
        now = next + 1e-6;
        seen.push(ui::turn(now));
    }
    let mut all = seen.clone();
    all.sort_by(f32::total_cmp);
    all.dedup();
    assert_eq!(all.len(), 8, "{seen:?}");
    let sheet = Sheet::new(80, 80);
    let dark = |turn: f32| {
        let drawn = sheet.on(&LIGHT, 1.0, |ui| ui.wheel(point(40.0, 40.0), 60.0, turn).unwrap());
        [(40, 19), (61, 40), (40, 61), (19, 40)].map(|(x, y)| 1.0 - luminance(at(&drawn, x, y)))
    };
    for (i, turn) in [0.0, 0.25, 0.5, 0.75].into_iter().enumerate() {
        let four = dark(turn);
        assert!((0..4).all(|n| n == i || four[n] < four[i]), "at {turn} the spoke {i} is the strongest: {four:?}");
        assert!(four.iter().all(|d| *d > 0.08), "and all are there");
    }
}

#[test]
fn a_button_is_as_wide_as_its_text_needs() {
    let letters = Lettering::new().unwrap();
    let wide = |text, icon, k| ui::button_wide(&letters, text, icon, k).unwrap();
    assert!(wide("Senden", false, 1.0) < wide("Bildschirm öffnen", false, 1.0));
    assert!(wide("Senden", true, 1.0) > wide("Senden", false, 1.0) + theme::ui::BUTTON_ICON);
    assert!((wide("Senden", false, 2.0) - 2.0 * wide("Senden", false, 1.0)).abs() <= 2.0);
}

const NEW: [(&str, Icon); 12] = [
    ("camera", icons::camera),
    ("text frame", icons::text_frame),
    ("letter frame", icons::letter_frame),
    ("folder", icons::folder),
    ("bolt", icons::bolt),
    ("gear", icons::gear),
    ("hand", icons::hand),
    ("pen", icons::pen),
    ("grid", icons::grid),
    ("sheets", icons::sheets),
    ("plane", icons::plane),
    ("mirroring", icons::mirroring),
];

#[test]
fn every_symbol_stays_in_its_square_and_fills_it() {
    let sheet = Sheet::new(80, 80);
    let mut all: Vec<Pixels> = Vec::new();
    for (name, icon) in NEW {
        let drawn = sheet.on(&LIGHT, 1.0, |ui| icon(ui.canvas, point(40.0, 40.0), 50.0, BLACK).unwrap());
        let marked: Vec<(u32, u32)> = (0..80 * 80).map(|i| (i % 80, i / 80)).filter(|(x, y)| !near(at(&drawn, *x, *y), LIGHT.page[1])).collect();
        let [left, right] = [marked.iter().map(|p| p.0).min(), marked.iter().map(|p| p.0).max()].map(Option::unwrap);
        let [top, bottom] = [marked.iter().map(|p| p.1).min(), marked.iter().map(|p| p.1).max()].map(Option::unwrap);
        assert!(left >= 13 && top >= 13 && right <= 67 && bottom <= 67, "{name}: {left} {top} {right} {bottom}");
        assert!((right - left).max(bottom - top) >= 40, "{name} is as large as the others");
        assert!(((left + right) as i32 - 80).abs() <= 6 && ((top + bottom) as i32 - 80).abs() <= 6, "{name} is in the middle: {left} {top} {right} {bottom}");
        assert!(all.iter().all(|other| other.data != drawn.data), "{name} looks like another one");
        all.push(drawn);
    }
}

#[test]
fn what_leans_on_something_is_square_on_that_side() {
    let area = rect(10.0, 20.0, 60.0, 200.0);
    let path = corners(area, [0.0, 24.0, 24.0, 0.0]);
    let points: Vec<_> = std::iter::once(path.start).chain(path.curves.iter().flatten().copied()).collect();
    let touches = |x: f32, y: f32| points.iter().any(|p| (p.x - x).abs() < 0.01 && (p.y - y).abs() < 0.01);
    assert!(touches(10.0, 20.0) && touches(10.0, 220.0), "square where it leans on the phone");
    assert!(!touches(70.0, 20.0) && !touches(70.0, 220.0), "round outside");
    assert!(points.iter().all(|p| p.x.is_finite() && p.y.is_finite() && area.inset(-0.01).contains(*p)));
    // A side with only one round end may use all of its length for it.
    let grip = corners(rect(0.0, 0.0, 20.0, 200.0), [0.0, 18.0, 18.0, 0.0]);
    let least = grip.curves.iter().flatten().filter(|p| p.y == 0.0).map(|p| p.x).fold(f32::MAX, f32::min);
    assert!(least < 2.0, "{least}");
    let same = |a: f32| corners(area, [a; 4]) == rounded(area, a);
    assert!(same(0.0) && same(12.0) && same(500.0));
}

#[test]
fn a_high_contrast_theme_has_lines_instead_of_shades() {
    let (black, white, yellow) = (BLACK, WHITE, theme::ASKING);
    let s = theme::contrast(black, white, yellow, black);
    assert_eq!((s.page, s.side, s.grey, s.faint, s.line, s.grey_line), ([black; 2], black, black, white, white, white));
    assert_eq!((s.blue, s.on_blue), (yellow, black));
    let sheet = Sheet::new(200, 80);
    let quiet = sheet.on(&s, 1.0, |ui| ui.button(AT, Rank::Quiet, "OK", None, State::default()).unwrap());
    assert!(near(at(&quiet, 100, 20), white), "a line around the button");
    let selected = sheet.on(&s, 1.0, |ui| ui.row(AT, Row { icon: None, text: "Row", selected: true }, State::default()).unwrap());
    assert!(near(at(&selected, 170, 40), yellow) && has(&selected, rect(30.0, 25.0, 60.0, 30.0), black));
}
