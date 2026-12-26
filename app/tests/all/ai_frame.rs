// SPDX-License-Identifier: FSL-1.1-MIT
//! The orange frame around the iPhone while an AI works, on real pixels: the window behind the phone is drawn alone.

use mirrorhand::anim::Time;
use mirrorhand::app::{App, Env, Kind, Look, Sheet};
use mirrorhand::canvas::Canvas;
use mirrorhand::control::{Ask, Mode, News, State};
use mirrorhand::frames::{Header, Status};
use mirrorhand::geometry::{Rect, rect};
use mirrorhand::gpu::Gpu;
use mirrorhand::place::Monitor;
use mirrorhand::settings::Settings;
use mirrorhand::shared::Shared;
use mirrorhand::text::Lettering;
use mirrorhand::theme::DARK;
use mirrorhand::words::Language;
use serde_json::json;

struct Play {
    app: App,
    now: Time,
    canvas: Canvas,
}

impl Play {
    fn new() -> Play {
        Play::with(true, false)
    }

    /// `motion`: whether Windows shows animations. `calm`: whether the PC is weak.
    fn with(motion: bool, calm: bool) -> Play {
        let letters = Lettering::new().unwrap();
        let canvas = Canvas::new(Gpu::new().unwrap(), letters.clone()).unwrap();
        let env = Env { surface: DARK, dark: true, motion, calm, glass: true, language: Language::English };
        let screen = rect(0.0, 0.0, 1920.0, 1080.0);
        let monitor = Monitor { bounds: screen, work: screen, scale: 1.0 };
        let mut app = App::new(Settings::default(), env, vec![monitor], letters, 1.0);
        app.show(1.0);
        app.header(&Header { status: Status::Running, count: 1, ..Default::default() }, 1.0);
        app.picture((1170, 2532), 1.0);
        let mut play = Play { app, now: 1.0, canvas };
        play.wait(8.0);
        play
    }

    fn wait(&mut self, seconds: f64) {
        let end = self.now + seconds;
        while self.now < end {
            self.now += 0.01;
            self.app.tick(self.now);
            self.app.take();
        }
    }

    fn state(&mut self, mode: Mode, seconds: f64) {
        let ask = (mode == Mode::Approval).then(|| Ask { id: json!(1), text: "Send?".into(), ..Default::default() });
        let state = State {
            mode,
            who: "Claude".into(),
            text: String::new(),
            step: String::new(),
            what: String::new(),
            ask,
            bluetooth: mode != Mode::Offline,
            paused: mode == Mode::Human,
            battery: None,
            turned: String::new(),
        };
        self.app.news(News::State(state), self.now);
        self.wait(seconds);
    }

    fn switch(&mut self, on: bool) {
        self.app.share(Shared { ai_frame: on, ..Default::default() }, self.now);
        self.wait(1.0);
    }

    /// The colour as red, green, blue and alpha so many pixels left of the screen and right of it, at a quarter of its
    /// height, where neither the bar nor the handle of the drawer lies.
    fn beside(&self, away: f32) -> [[u8; 4]; 2] {
        let sheets = self.app.sheets(self.now);
        let shadow: &Sheet = sheets.iter().find(|s| s.kind == Kind::Shadow).expect("a shadow");
        let screen: Rect = self.app.picture_place(self.now);
        let out = self.canvas.gpu.off_screen(shadow.place.w as u32, shadow.place.h as u32).unwrap();
        self.canvas.paint(&out.bitmap, |c| shadow.look.draw(c, &Default::default())).unwrap();
        let data = out.read(&self.canvas.gpu).unwrap();
        let y = (screen.y - shadow.place.y + screen.h / 4.0) as usize;
        [screen.x - away, screen.right() + away - 1.0].map(|x| {
            let at = (y * out.width as usize + (x - shadow.place.x) as usize) * 4;
            [data[at + 2], data[at + 1], data[at], data[at + 3]]
        })
    }

    /// What the window behind the phone shows, at a few moments between two steps of a breath and beyond.
    fn looks(&mut self) -> Vec<Look> {
        (0..6)
            .map(|_| {
                self.wait(0.07);
                self.app.sheets(self.now).into_iter().find(|s| s.kind == Kind::Shadow).expect("a shadow").look
            })
            .collect()
    }

    /// The line is there, in its warm orange.
    fn framed(&self) -> bool {
        let orange = |[r, g, b, a]: &[u8; 4]| *a > 200 && (200..235).contains(r) && (105..140).contains(g) && (70..110).contains(b);
        self.beside(1.0).iter().all(orange)
    }

    fn bare(&self) -> bool {
        // Only the dark shadow is there, next to the screen and where the glow would be.
        [1.0, 10.0].into_iter().all(|away| self.beside(away).iter().all(|[r, g, _, _]| *r < 20 && *g < 20))
    }

    /// The colour of the glow at every tenth of a second of one breath, and whether the line stayed all the time.
    fn breath(&mut self) -> (u8, u8) {
        let glows: Vec<u8> = (0..20)
            .map(|_| {
                self.wait(0.1);
                assert!(self.framed(), "{:?}", self.beside(1.0));
                self.beside(10.0)[0][0]
            })
            .collect();
        (*glows.iter().min().unwrap(), *glows.iter().max().unwrap())
    }
}

#[test]
fn an_orange_frame_is_there_only_while_an_ai_works_or_asks() {
    let mut play = Play::new();
    play.state(Mode::Ai, 1.0);
    play.state(Mode::Approval, 0.05);
    assert!(play.framed(), "a question does not make it blink: {:?}", play.beside(1.0));
    play.wait(1.0);
    assert!(play.framed(), "{:?}", play.beside(1.0));
    for mode in [Mode::Ready, Mode::Human, Mode::Offline] {
        play.state(Mode::Ai, 1.0);
        assert!(play.framed(), "{:?}", play.beside(1.0));
        play.state(mode, 1.0);
        assert!(play.bare(), "{mode:?} {:?}", play.beside(1.0));
    }
}

#[test]
fn it_fades_in_and_the_person_can_switch_it_off_at_any_time() {
    let mut play = Play::new();
    play.state(Mode::Ai, 0.15);
    assert!(!play.framed() && !play.bare(), "halfway: {:?}", play.beside(1.0));
    play.wait(1.0);
    assert!(play.framed());
    play.switch(false);
    assert!(play.bare(), "{:?}", play.beside(1.0));
    play.switch(true);
    assert!(play.framed());
}

#[test]
fn the_glow_breathes_and_the_line_holds_still() {
    let mut play = Play::new();
    play.state(Mode::Ai, 1.0);
    let (low, high) = play.breath();
    assert!(low > 25 && high > low + 25, "{low} to {high}");
    assert!(play.app.next(play.now).is_some_and(|t| t - play.now <= 0.05 + 1e-6), "the next step of the breath");
}

#[test]
fn without_animations_or_on_a_weak_pc_the_glow_stands_still() {
    // As the program starts: with what `env` has found, and nothing said afterwards.
    for mut play in [Play::with(false, false), Play::with(true, true)] {
        play.state(Mode::Ai, 1.0);
        let (low, high) = play.breath();
        assert!(low > 25 && low == high, "{low} to {high}");
    }
}

#[test]
fn without_a_frame_nothing_is_drawn_anew() {
    let mut play = Play::new();
    for (mode, on) in [(Mode::Ready, true), (Mode::Human, true), (Mode::Offline, true), (Mode::Ai, false)] {
        play.switch(on);
        play.state(mode, 30.0); // long enough for the drawer to have had its say
        let looks = play.looks();
        assert!(looks.windows(2).all(|two| two[0] == two[1]), "{mode:?}, switched {on}");
    }
}

#[test]
fn it_is_on_until_somebody_says_no() {
    assert!(Shared::default().ai_frame);
    assert!(Shared::of(&json!({"ai_frame": "no"})).ai_frame);
    assert!(!Shared::of(&json!({"ai_frame": false})).ai_frame);
}
