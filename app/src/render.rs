// SPDX-License-Identifier: FSL-1.1-MIT
//! `mirrorhand.exe --render <scene> <file>`: one moment of the app as a PNG file, without a window.
//!
//! A scene is a short story: things happen to the real `App` while its clock runs, then all of its windows are drawn
//! on top of each other the way Windows would do it.

use std::path::{Path, PathBuf};

use serde_json::{Value, json};
use windows::Win32::Graphics::Direct2D::D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR;
use windows::core::{Error, HRESULT, Result};

use crate::anim::Time;
use crate::api::{Errand, Word};
use crate::app::{App, Choice, Contact, Control, Env, Sheet};
use crate::arrival::{self, Image};
use crate::bar::Button;
use crate::canvas::{Canvas, Group, rgb};
use crate::card::Press;
use crate::content::Content;
use crate::control::{Ask, Mode, News, Phase, Refusal, State};
use crate::frames::{Header, Status, Wanted};
use crate::geometry::{Point, corners, point, rect, rounded};
use crate::gpu::{Gpu, OffScreen};
use crate::keys::Shortcut;
use crate::phone::Picture;
use crate::place::Monitor;
use crate::png::{self, Pixels};
use crate::settings::Settings;
use crate::shared::Shared;
use crate::text::{Lettering, Style, Weight};
use crate::theme::{DARK, LIGHT, WHITE};
use crate::ui::{self, Rank, Row, Ui};
use crate::words::Language;
use crate::{drawer, home, icons, service, waiting};

#[derive(Clone, Debug)]
pub struct Options {
    pub scale: f32,
    pub size: f32,
    pub dark: bool,
    pub language: Language,
    /// PNG files instead of the drawn home screen and the drawn desktop.
    pub picture: Option<PathBuf>,
    pub desk: Option<PathBuf>,
}

/// Name, and what has happened until then.
type Scene = (&'static str, fn(&mut Play));

const SCENES: &[Scene] = &[
    ("phone", Play::connect),
    ("bar", |p| {
        p.connect();
        p.point_at(None);
    }),
    ("hover", |p| {
        p.connect();
        p.point_at(Some(Button::Apps));
    }),
    ("pressed", |p| {
        p.connect();
        let at = p.point_at(Some(Button::Home));
        p.app.contact(Contact::Left, Phase::Down, at, p.now);
    }),
    ("close", |p| {
        p.connect();
        p.point_at(Some(Button::Close));
    }),
    ("large", |p| {
        p.connect();
        let at = p.point_at(Some(Button::Large));
        p.app.contact(Contact::Left, Phase::Down, at, p.now);
        p.app.contact(Contact::Left, Phase::Up, at, p.now);
        p.wait(0.5);
        p.point_at(None);
    }),
    ("menu", |p| {
        p.open_menu();
        let at = p.find(Control::Menu(Choice::Do(Shortcut::Larger)));
        p.app.hover(Some(at), p.now);
    }),
    ("drawer", |p| {
        p.connect();
        p.open_drawer();
        let at = p.find(Control::Drawer(drawer::Press::Text));
        p.app.hover(Some(at), p.now);
    }),
    ("drawer-narrow", |p| {
        p.connect();
        p.pull_drawer(40.0);
    }),
    ("drawer-song", |p| {
        p.connect();
        p.event("media", json!({"title": "Good Morning", "artist": "The Neighbors", "playing": true}));
        p.open_drawer();
    }),
    ("drawer-works", |p| {
        p.state(Mode::Ai, "Safari", None);
        p.wait(1.0);
        p.open_drawer();
    }),
    ("text", |p| {
        p.connect();
        p.open_drawer();
        p.press(Control::Drawer(drawer::Press::Text));
        let [from, to] = [p.on(0.12, 0.30), p.on(0.86, 0.46)];
        p.app.contact(Contact::Left, Phase::Down, from, p.now);
        p.app.contact(Contact::Left, Phase::Move, to, p.now);
    }),
    ("picture-first", |p| {
        p.state(Mode::Offline, "", None);
        p.wait(6.0);
    }),
    ("connected", |p| {
        p.connect();
        p.header(Status::Waiting, "");
        p.wait(1.0);
        p.header(Status::Running, "");
        p.app.picture(p.size, p.now);
    }),
    ("works", |p| p.state(Mode::Ai, "Safari", None)),
    // The person has switched the orange frame off.
    ("works-unframed", |p| {
        p.app.share(Shared { ai_frame: false, ..Default::default() }, p.now);
        p.state(Mode::Ai, "Safari", None);
    }),
    ("human", |p| p.state(Mode::Human, "", None)),
    ("asks", |p| p.state(Mode::Approval, "", Some(p.question()))),
    ("asks-message", |p| {
        let body = p.either("Bin in 10 Minuten da. Soll ich noch etwas mitbringen?", "There in 10 minutes. Shall I bring something?");
        let (yes, no) = (p.either("Senden", "Send"), p.either("Abbrechen", "Cancel"));
        let ask = Ask { id: json!(1), text: body.into(), yes: yes.into(), no: no.into(), whole: true, to: "Mia".into(), body: body.into(), area: None };
        p.state(Mode::Approval, "", Some(ask));
    }),
    ("interrupted", |p| {
        p.connect();
        p.header(Status::Interrupted, "");
    }),
    ("locked", |p| {
        p.connect();
        p.header(Status::Asleep, "");
    }),
    ("bluetooth", |p| {
        p.connect();
        p.state(Mode::Offline, "", None);
        p.wait(4.0);
    }),
    ("bluetooth-rest", |p| {
        p.connect();
        p.state(Mode::Offline, "", None);
        p.wait(12.0);
    }),
    ("touch", |p| {
        p.connect();
        for (id, x, y) in [(1, 0.35, 0.62), (2, 0.66, 0.44)] {
            let at = p.on(x, y);
            p.app.contact(Contact::Touch(id), Phase::Down, at, p.now);
        }
        p.wait(0.2);
    }),
    ("waiting", |p| p.header(Status::Missing, "")),
    ("trouble", |p| {
        p.header(Status::Missing, "");
        p.app.service(service::News::Ended(3, "ModuleNotFoundError: No module named 'winrt'".into()));
    }),
    ("connect", |p| p.comes(true)),
    ("connect-hint", |p| {
        p.comes(true);
        p.wait(32.0);
    }),
    ("connect-offer", |p| {
        p.comes(true);
        p.event("state", json!({"phone": {"connect": true}}));
    }),
    ("connect-runs", |p| {
        p.comes(true);
        p.event("state", json!({"phone": {"connect": true}}));
        p.press(Control::Waiting(waiting::Press::Connect));
    }),
    ("connect-failed", |p| {
        p.comes(true);
        p.app.word(Word::Done(1, Errand::Connect, Err(Refusal::new("CONNECT_FAILED", "the list of receivers has not opened"))), 0, p.now);
    }),
    ("unclear", |p| {
        p.state(Mode::Offline, "", None);
        p.app.news(News::WhyNot("unclear".into()), p.now);
        p.wait(12.0);
        p.app.news(News::Refused("NO_BLUETOOTH".into()), p.now);
        p.wait(1.0);
    }),
    ("connect-first", |p| {
        p.app.header(&Header { status: Status::Waiting, pin: "4812".into(), wants_pin: Wanted::Soon, ..Default::default() }, p.now);
        p.wait(1.0);
    }),
    ("pin", |p| {
        p.header(Status::Waiting, "4812");
        p.app.header(&Header { status: Status::Waiting, pin: "4812".into(), wants_pin: Wanted::Now, ..Default::default() }, p.now);
        p.wait(1.0);
    }),
    ("arrives", |p| {
        p.header(Status::Waiting, "4812");
        p.wait(1.0);
        p.header(Status::Running, "");
        p.app.picture(p.size, p.now);
        p.wait(0.12);
    }),
    ("drag", |p| {
        p.connect();
        let at = p.on(0.4, 0.5);
        p.app.held_over(Some(at), p.now);
    }),
    ("flies", |p| {
        p.connect();
        p.drop();
        p.wait(0.20);
    }),
    ("sends", |p| {
        p.connect();
        p.drop();
        p.event("share", json!({"state": "running", "way": "to_phone", "done": 0.64, "name": ""}));
    }),
    ("sent", |p| {
        p.connect();
        p.drop();
        p.wait(0.6);
        let text = p.either("In Dateien abgelegt", "Saved to Files");
        p.app.word(Word::Done(1, Errand::Share { files: Vec::new(), at: None }, Ok(json!({"text": text}))), 0, p.now);
    }),
    ("film", |p| {
        p.connect();
        p.app.picture(VIDEO, p.now);
    }),
    ("film-large", |p| {
        p.connect();
        p.app.picture(VIDEO, p.now);
        p.wait(1.0);
        p.press(Control::Drawer(drawer::Press::Large));
    }),
    ("photo", |p| {
        p.connect();
        p.app.shortcut(Shortcut::Photo, p.now);
        p.wait(0.1);
    }),
    ("arrived", |p| {
        p.app.hide(p.now);
        p.arrive(&["IMG_0815.jpg"]);
        let at = p.find(Control::Arrival(arrival::Press::Open));
        p.app.arrival_hover(Some(at), p.now);
    }),
    ("arrived-many", |p| {
        p.state(Mode::Ready, "", None);
        p.arrive(&["Notes.pdf", "IMG_0814.jpg", "IMG_0815.jpg"]);
        p.open_card(None);
    }),
    ("grows", |p| {
        p.connect();
        p.app.shortcut(Shortcut::Smaller, p.now);
        p.wait(0.10);
    }),
    ("small", |p| {
        p.state(Mode::Ai, "Safari", None);
        p.app.set_small(true, p.now);
    }),
    ("card", |p| {
        p.state_of("Codex", Mode::Ai, "Safari", None);
        p.open_card(None);
    }),
    ("card-hover", |p| {
        p.state_of("Codex", Mode::Ai, "Safari", None);
        p.open_card(Some(Press::Talk));
    }),
    ("card-ready", |p| {
        p.state(Mode::Ready, "", None);
        p.open_card(Some(Press::Disconnect));
    }),
    ("card-human", |p| {
        p.state(Mode::Human, "", None);
        p.open_card(None);
    }),
    ("card-asks", |p| {
        p.app.hide(p.now);
        p.state(Mode::Approval, "", Some(p.question()));
    }),
    ("card-off", |p| {
        p.header(Status::Waiting, "");
        p.open_card(None);
    }),
    ("chat", |p| {
        p.state(Mode::Ready, "", None);
        p.open_chat(&["Claude", "Codex"]);
    }),
    ("chat-types", |p| {
        p.state(Mode::Ready, "", None);
        p.open_chat(&["Claude", "Codex"]);
        let text = p.either("Schreib Mia, dass ich zehn Minuten später komme, und such mir dann", "Tell Mia that I am ten minutes late, and then find me");
        p.app.typed(text.into(), 3, p.now);
    }),
    ("chat-works", |p| {
        p.open_chat(&["Claude", "Codex"]);
        p.prompt();
        p.state(Mode::Ai, "Safari", None);
    }),
    ("chat-answer", |p| {
        p.state(Mode::Ready, "", None);
        p.open_chat(&["Claude"]);
        p.prompt();
        let text = p.either(
            "Dein nächster Termin ist heute um 14 Uhr: Zahnarzt, Bahnhofstrasse 12. Du musst um 13:35 Uhr los.",
            "Your next appointment is today at 2 pm: dentist, 12 Station Road. You have to leave at 1:35 pm.",
        );
        p.says(text);
    }),
    ("chat-long", |p| {
        p.state(Mode::Ready, "", None);
        p.open_chat(&["Claude"]);
        p.prompt();
        let text = p.either("Das habe ich gefunden. ", "That is what I have found. ");
        p.says(&text.repeat(22));
        p.wait(1.0);
        p.app.corner_wheel(-1.5, p.now);
    }),
    ("chat-none", |p| {
        p.state(Mode::Ready, "", None);
        p.open_chat(&[]);
    }),
    ("phone-chat", |p| {
        p.state(Mode::Ready, "", None);
        p.open_beside(&["Claude", "Codex"]);
    }),
    ("phone-chat-works", |p| {
        p.open_beside(&["Claude", "Codex"]);
        p.prompt();
        p.state(Mode::Ai, "Safari", None);
    }),
    ("phone-chat-answer", |p| {
        p.state(Mode::Ready, "", None);
        p.open_beside(&["Claude"]);
        p.prompt();
        let text = p.either(
            "Dein nächster Termin ist heute um 14 Uhr: Zahnarzt, Bahnhofstrasse 12. Du musst um 13:35 Uhr los.",
            "Your next appointment is today at 2 pm: dentist, 12 Station Road. You have to leave at 1:35 pm.",
        );
        p.says(text);
        p.wait(0.6);
        let text = p.either("Stell mir dafür einen Wecker.", "Set an alarm for that.");
        p.app.typed_beside(text.into(), 1, p.now);
        p.app.submit(p.now);
        let text = p.either("Der Wecker steht auf 13:30 Uhr.", "The alarm is set to 1:30 pm.");
        p.says(text);
    }),
    ("phone-chat-none", |p| {
        p.state(Mode::Ready, "", None);
        p.open_beside(&[]);
    }),
    ("blocks", |_| ()),
    ("chat-grows", |p| {
        p.state(Mode::Ready, "", None);
        p.open_card(None);
        p.wait(0.6);
        p.app.press_card(Press::Talk, p.now);
        p.wait(0.11);
    }),
];

/// These end in the middle of a movement.
const MOVING: [&str; 5] = ["arrives", "flies", "photo", "grows", "chat-grows"];

/// These show the phone and nothing beside it.
const ALONE: [&str; 7] = ["phone", "bar", "hover", "pressed", "close", "touch", "photo"];

/// What an iPhone sends to a television.
const VIDEO: (u32, u32) = (2560, 1440);

struct Play {
    app: App,
    now: Time,
    size: (u32, u32),
    german: bool,
}

impl Play {
    /// `beyond`: so far the monitor goes on to both sides of the picture.
    fn new(options: &Options, desk: &Pixels, beyond: f32, size: (u32, u32), letters: Lettering) -> Play {
        let s = options.scale;
        let bounds = rect(0.0, 0.0, desk.width as f32, desk.height as f32);
        let wide = rect(-beyond * s, 0.0, bounds.w + 2.0 * beyond * s, bounds.h);
        let monitor = Monitor { bounds: wide, work: rect(wide.x, 0.0, wide.w, wide.h - 48.0 * s), scale: s };
        let surface = if options.dark { DARK } else { LIGHT };
        let env = Env { surface, dark: options.dark, motion: true, calm: false, glass: true, language: options.language };
        let place = Some((bounds.w / 2.0, bounds.h / 2.0 + 24.0 * s));
        let settings = Settings { size: options.size, place, ..Default::default() };
        let app = App::new(settings, env, vec![monitor], letters, 1.0);
        let mut play = Play { app, now: 1.0, size, german: options.language == Language::German };
        play.app.show(play.now);
        play.wait(1.0);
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

    fn header(&mut self, status: Status, pin: &str) {
        let (name, model) = ("iPhone".into(), "iPhone14,8".into());
        self.app.header(&Header { status, count: 1, name, model, pin: pin.into(), ..Default::default() }, self.now);
    }

    /// A known iPhone without a picture, and perhaps without Bluetooth.
    fn comes(&mut self, bluetooth: bool) {
        self.header(Status::Running, "");
        self.app.picture(self.size, self.now);
        self.header(Status::Waiting, "4812");
        self.bluetooth(if bluetooth { Mode::Ready } else { Mode::Offline }, "", "", None);
        self.wait(1.0);
    }

    fn press(&mut self, control: Control) {
        let at = self.find(control);
        self.app.contact(Contact::Left, Phase::Down, at, self.now);
        self.app.contact(Contact::Left, Phase::Up, at, self.now);
    }

    fn connect(&mut self) {
        self.state(Mode::Ready, "", None);
        self.wait(6.0);
    }

    fn state(&mut self, mode: Mode, opens: &str, ask: Option<Ask>) {
        self.state_of(if mode == Mode::Ready { "" } else { "Claude" }, mode, opens, ask);
    }

    fn state_of(&mut self, who: &str, mode: Mode, opens: &str, ask: Option<Ask>) {
        self.header(Status::Running, "");
        self.app.picture(self.size, self.now);
        self.bluetooth(mode, who, opens, ask);
    }

    fn bluetooth(&mut self, mode: Mode, who: &str, opens: &str, ask: Option<Ask>) {
        let step = if opens.is_empty() { "" } else { "open" };
        let bluetooth = mode != Mode::Offline;
        let state = State {
            mode,
            who: who.into(),
            text: String::new(),
            step: step.into(),
            what: opens.into(),
            ask,
            bluetooth,
            paused: mode == Mode::Human,
            battery: Some(82),
            turned: String::new(),
        };
        self.app.news(News::State(state), self.now);
    }

    fn either<'a>(&self, german: &'a str, english: &'a str) -> &'a str {
        if self.german { german } else { english }
    }

    fn question(&self) -> Ask {
        let text = self.either("«Bin in 10 Minuten da» an Mia senden?", "Send «There in 10 minutes» to Mia?");
        let yes = self.either("Senden", "Send");
        Ask { id: json!(1), text: text.into(), yes: yes.into(), no: "No".into(), area: Some([0.088, 0.894, 0.228, 0.959]), ..Default::default() }
    }

    fn on(&self, x: f32, y: f32) -> Point {
        let p = self.app.picture_place(self.now);
        point(p.x + x * p.w, p.y + y * p.h)
    }

    fn find(&self, control: Control) -> Point {
        let all = self.app.buttons(self.now);
        all.iter().find(|b| b.0 == control).map_or(Point::default(), |b| b.2.center())
    }

    /// The mouse on a button of the bar, or on the bar beside them.
    fn point_at(&mut self, button: Option<Button>) -> Point {
        let bar = self.app.scene(self.now).bar;
        let at = button.map_or(point(bar.x + 60.0, bar.center().y), |b| self.find(Control::Bar(b)));
        self.app.hover(Some(at), self.now);
        self.wait(0.6);
        self.app.hover(Some(at), self.now);
        at
    }

    /// The card without the phone, and the mouse on one of its buttons.
    fn open_card(&mut self, button: Option<Press>) {
        self.app.hide(self.now);
        self.app.open_card(None, self.now);
        self.wait(0.6);
        let at = button.map(|b| self.find(Control::Card(b)));
        self.app.corner_hover(at, self.now);
    }

    fn open_chat(&mut self, programs: &[&str]) {
        self.open_card(None);
        self.app.press_card(Press::Talk, self.now);
        let state = json!({"ok": true, "ai": programs, "chosen": programs.first(), "messages": [], "now": null});
        self.app.word(Word::Done(1, Errand::ChatState, Ok(state)), 0, self.now);
        self.wait(0.6);
    }

    /// The column beside the phone.
    fn open_beside(&mut self, programs: &[&str]) {
        self.app.toggle_chat(self.now);
        let state = json!({"ok": true, "ai": programs, "chosen": programs.first(), "messages": [], "now": null});
        self.app.word(Word::Done(1, Errand::ChatState, Ok(state)), 0, self.now);
        self.wait(1.0);
    }

    fn prompt(&mut self) {
        let text = self.either("Wann ist mein nächster Termin, und wann muss ich los?", "When is my next appointment, and when do I have to leave?");
        self.app.typed(text.into(), 2, self.now);
        self.app.submit(self.now);
        self.wait(0.6);
    }

    fn says(&mut self, text: &str) {
        self.app.word(Word::Event("chat".into(), json!({"state": "done", "ai": "Claude", "text": text})), 0, self.now);
    }

    fn event(&mut self, name: &str, value: Value) {
        self.app.word(Word::Event(name.into(), value), 0, self.now);
    }

    /// Lets two files go over the iPhone.
    fn drop(&mut self) {
        let names = self.either("Bericht.docx", "Report.docx");
        let at = self.on(0.62, 0.70);
        self.app.dropped(Content::Files(vec![names.into(), "a.pdf".into()]), at, self.now);
    }

    fn arrive(&mut self, names: &[&str]) {
        let files: Vec<_> = names.iter().map(|n| json!({"path": format!("C:\\Users\\person\\Downloads\\{n}")})).collect();
        self.event("received", json!({"files": files, "text": false}));
        let last = format!("C:\\Users\\person\\Downloads\\{}", names.last().expect("a file"));
        self.app.pictured(last.as_ref(), Image::new(sunset(160, 120)));
        self.wait(0.6);
    }

    fn open_drawer(&mut self) {
        self.press(Control::Drawer(drawer::Press::Grip));
        self.wait(1.0);
    }

    /// The mouse on the outer edge of the drawer pulls it, so many pixels at a scaling of 100 %.
    fn pull_drawer(&mut self, by: f32) {
        let at = self.find(Control::Drawer(drawer::Press::Grip));
        let end = at + point(by * self.app.scale(), 0.0);
        self.app.contact(Contact::Left, Phase::Down, at, self.now);
        self.app.contact(Contact::Left, Phase::Move, end, self.now);
        self.app.contact(Contact::Left, Phase::Up, end, self.now);
        self.wait(1.0);
    }

    fn open_menu(&mut self) {
        self.connect();
        self.open_drawer();
        self.press(Control::Drawer(drawer::Press::More));
        self.wait(0.3);
    }
}

pub fn names() -> String {
    SCENES.iter().map(|s| s.0).chain(home::scenes::SCENES.iter().map(|s| s.0)).collect::<Vec<_>>().join(", ")
}

fn find(scene: &str) -> Result<&'static Scene> {
    let unknown = || Error::new(HRESULT(0x8007_0057_u32 as i32), format!("unknown scene «{scene}»"));
    SCENES.iter().find(|s| s.0 == scene).ok_or_else(unknown)
}

/// Draws one scene.
pub fn render(scene: &str, options: &Options) -> Result<Pixels> {
    if home::scenes::find(scene).is_none() {
        find(scene)?;
    }
    Painter::new(options.picture.as_deref())?.draw(scene, options)
}

/// What takes long and is the same for all scenes: the graphics card, and what the iPhone shows.
pub struct Painter {
    canvas: Canvas,
    picture: Picture,
    size: (u32, u32),
}

impl Painter {
    /// `file`: a picture in place of the drawn home screen.
    pub fn new(file: Option<&Path>) -> Result<Painter> {
        let canvas = Canvas::new(Gpu::new()?, Lettering::new()?)?;
        let shown = file.map_or_else(|| home_screen(&canvas, 0.0), png::load)?;
        let mut picture = Picture::default();
        let size = (shown.width, shown.height);
        unsafe { picture.upload(&canvas.gpu, size, size.0 * 4, shown.data.as_ptr(), || true)? };
        Ok(Painter { canvas, picture, size })
    }

    pub fn draw(&self, scene: &str, options: &Options) -> Result<Pixels> {
        if let Some(story) = home::scenes::find(scene) {
            return home::scenes::draw(&self.canvas, &self.picture, story, options);
        }
        let (name, story) = find(scene)?;
        if *name == "blocks" {
            return blocks(&self.canvas, options);
        }
        let desk = match &options.desk {
            Some(file) => png::load(file)?,
            None if ["card", "chat", "arrived"].iter().any(|n| name.starts_with(n)) => desktop(&self.canvas, (520.0, 640.0), options)?,
            None if self.size.0 > self.size.1 || *name == "film-large" => desktop(&self.canvas, (1240.0, 700.0), options)?,
            None if ALONE.contains(name) => desktop(&self.canvas, (640.0, 1000.0), options)?,
            None => desktop(&self.canvas, (1120.0, 1000.0), options)?,
        };
        let mut play = Play::new(options, &desk, if ALONE.contains(name) { 400.0 } else { 0.0 }, self.size, self.canvas.letters.clone());
        story(&mut play);
        if !MOVING.contains(name) {
            play.wait(1.3);
        }
        let mut video = Picture::default();
        let shown = sunset(160, 90);
        unsafe { video.upload(&self.canvas.gpu, (shown.width, shown.height), shown.width * 4, shown.data.as_ptr(), || true)? };
        let picture = if name.starts_with("film") { &video } else { &self.picture };
        compose(&self.canvas, &play.app.sheets(play.now), picture, &desk)
    }
}

/// All blocks of the design on one page, and on glass, to see whether they belong together.
fn blocks(canvas: &Canvas, options: &Options) -> Result<Pixels> {
    const ICONS: [icons::Icon; 14] = [
        icons::camera,
        icons::text_frame,
        icons::letter_frame,
        icons::folder,
        icons::bolt,
        icons::gear,
        icons::hand,
        icons::pen,
        icons::grid,
        icons::sheets,
        icons::plane,
        icons::mirroring,
        icons::lock,
        icons::dots,
    ];
    let k = options.scale;
    let colors = if options.dark { DARK } else { LIGHT };
    let desk = desktop(canvas, (640.0, 420.0), options)?;
    let out = canvas.gpu.off_screen(desk.width, desk.height)?;
    let at = |x: f32, y: f32, w: f32, h: f32| rect(x, y, w, h).times(k);
    canvas.paint(&out.bitmap, |c| {
        c.picture(&desk, rect(0.0, 0.0, desk.width as f32, desk.height as f32))?;
        let ui = Ui { canvas: c, colors: &colors, k };
        let page = at(0.0, 0.0, 420.0, 420.0);
        c.gradient(&rounded(page, 0.0), (point(0.0, 0.0), colors.page[0]), (point(0.0, page.h), colors.page[1]))?;
        let [rest, hover, pressed] = [ui::State::default(), ui::State::new(true, false), ui::State::new(true, true)];
        let states = [rest, hover, pressed, ui::State { focus: true, ..rest }, ui::State { off: true, ..rest }];
        for (i, rank) in [Rank::Main, Rank::Quiet, Rank::Plain, Rank::Link].into_iter().enumerate() {
            for (n, state) in states.into_iter().enumerate() {
                ui.button(at(16.0 + 79.0 * n as f32, 16.0 + 46.0 * i as f32, 72.0, 35.0), rank, "OK", None, state)?;
            }
        }
        ui.button(at(16.0, 206.0, 170.0, 35.0), Rank::Main, "Start", Some(icons::play), rest)?;
        ui.button(at(200.0, 206.0, 150.0, 35.0), Rank::Quiet, "Pen", Some(icons::pen), rest)?;
        ui.wheel(at(364.0, 206.0, 35.0, 35.0).center(), 22.0 * k, 0.25)?;
        for (i, icon) in ICONS.into_iter().enumerate() {
            ui.tool(at(16.0 + 55.0 * (i % 7) as f32, 254.0 + 40.0 * (i / 7) as f32, 38.0, 38.0), icon, 22.0 * k, i == 6, if i == 1 { hover } else { rest })?;
        }
        ui.line(16.0 * k, 342.0 * k, 388.0 * k)?;
        ui.row(at(16.0, 350.0, 190.0, 38.0), Row { icon: Some(icons::folder), text: "Files", selected: true }, rest)?;
        ui.row(at(212.0, 350.0, 190.0, 38.0), Row { icon: Some(icons::bolt), text: "Skills", selected: false }, hover)?;
        let glass = at(450.0, 40.0, 160.0, 250.0);
        let shape = corners(glass, [0.0, 22.0 * k, 22.0 * k, 0.0]);
        c.gradient(&shape, (point(0.0, glass.y), colors.glass[0]), (point(0.0, glass.bottom()), colors.glass[1]))?;
        for (i, icon) in ICONS[..6].iter().enumerate() {
            let row = Row { icon: Some(*icon), text: "Row", selected: i == 1 };
            ui.row(at(458.0, 48.0 + 39.0 * i as f32, 144.0, 37.0), row, rest)?;
        }
        ui.button(at(458.0, 300.0, 144.0, 35.0), Rank::Quiet, "Cancel", None, rest)
    })?;
    Ok(Pixels { width: out.width, height: out.height, data: out.read(&canvas.gpu)? })
}

/// Puts the windows on top of each other, as the window manager does.
fn compose(canvas: &Canvas, sheets: &[Sheet], picture: &Picture, desk: &Pixels) -> Result<Pixels> {
    let gpu = &canvas.gpu;
    let (w, h) = (desk.width, desk.height);
    let whole = rect(0.0, 0.0, w as f32, h as f32);
    let mut ground = Picture::default();
    unsafe { ground.upload(gpu, (w, h), w * 4, desk.data.as_ptr(), || true)? };
    let put = |c: &Canvas, image: &OffScreen, at| c.stretch(&image.bitmap, at, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
    let mut out = gpu.off_screen(w, h)?;
    canvas.paint(&out.bitmap, |c| {
        c.stretch(ground.bitmap().expect("just uploaded"), whole, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
        Ok(())
    })?;
    for sheet in sheets.iter().filter(|s| s.seen > 0.0) {
        // Each window has its own surface, so that a picture shows it if something is cut off at its border.
        let window = gpu.off_screen(sheet.place.w as u32, sheet.place.h as u32)?;
        canvas.paint(&window.bitmap, |c| sheet.look.draw(c, picture))?;
        let next = gpu.off_screen(w, h)?;
        canvas.paint(&next.bitmap, |c| {
            put(c, &out, whole);
            c.group(Group { opacity: sheet.seen, ..Default::default() }, |c| {
                if let Some((area, radius)) = sheet.look.glass() {
                    let glass = rounded(area.moved(point(sheet.place.x, sheet.place.y)), radius);
                    let behind = |c: &Canvas| {
                        put(c, &out, whole);
                        Ok(())
                    };
                    c.group(Group { clip: Some(&glass), ..Default::default() }, |c| c.blurred(30.0, behind))?;
                }
                put(c, &window, sheet.place);
                Ok(())
            })
        })?;
        out = next;
    }
    Ok(Pixels { width: w, height: h, data: out.read(gpu)? })
}

/// A photo that nobody has taken.
fn sunset(width: u32, height: u32) -> Pixels {
    let pixel = |i: u32| {
        let (x, y) = ((i % width) as f32 / width as f32, (i / width) as f32 / height as f32);
        let round = width as f32 / height as f32;
        let sun = 1.0 - (((x - 0.62) * round).hypot(y - 0.52) * 6.0).min(1.0);
        let sky = rgb(0x2B3A7A).mix(rgb(0xFF9D5C), (y * 1.5).min(1.0)).mix(WHITE, sun);
        let color = if y > 0.66 { rgb(0x16223F).mix(rgb(0xE08A5A), 0.25 * (1.0 - (x - 0.62).abs() * 2.5).max(0.0)) } else { sky };
        [color.b, color.g, color.r, 1.0].map(|c| (c * 255.0) as u8)
    };
    Pixels { width, height, data: (0..width * height).flat_map(pixel).collect() }
}

/// A home screen of its own making: pictures in the documentation show nothing private and nobody's trademarks.
/// `shift` slides it to the next page (0 to 1).
pub fn home_screen(canvas: &Canvas, shift: f32) -> Result<Pixels> {
    const NAMES: [&str; 20] = [
        "Mail", "Calendar", "Photos", "Camera", "Maps", "Clock", "Weather", "Notes", "Music", "Books", "Games", "Health", "Home", "Wallet", "Files", "Tips",
        "News", "Stocks", "Podcasts", "Settings",
    ];
    let (w, h) = (1284.0, 2778.0);
    let out = canvas.gpu.off_screen(w as u32, h as u32)?;
    let whole = rounded(rect(0.0, 0.0, w, h), 0.0);
    let (gap, tile) = ((w - 4.0 * 180.0) / 5.0, 180.0);
    canvas.paint(&out.bitmap, |c| {
        c.gradient(&whole, (point(0.0, 0.0), rgb(0x16246B)), (point(500.0, h), rgb(0xD9738A)))?;
        c.blurred(220.0, |c| {
            c.dot(point(1050.0, 700.0), 420.0, rgb(0x4A7DFF).alpha(0.75))?;
            c.dot(point(150.0, 1650.0), 480.0, rgb(0x9A4DFF).alpha(0.65))?;
            c.dot(point(1000.0, 2350.0), 420.0, rgb(0xFFB26B).alpha(0.75))
        })?;
        c.text("9:41", &Style::new(51.0, 1.0, Weight::Semibold, WHITE).centered(), rect(90.0, 50.0, 220.0, 70.0))?;
        c.stroke(&rounded(rect(1086.0, 66.0, 76.0, 38.0), 12.0), 4.0, WHITE.alpha(0.5))?;
        c.fill(&rounded(rect(1093.0, 73.0, 56.0, 24.0), 7.0), WHITE)?;
        let label = Style::new(36.0, 1.0, Weight::Medium, WHITE).centered();
        for (i, name) in NAMES.iter().enumerate() {
            for page in 0..2 {
                let (column, row) = ((i % 4) as f32, (i / 4) as f32);
                let x = gap + column * (tile + gap) + (page as f32 - shift) * w;
                let at = rect(x, 250.0 + row * 300.0, tile, tile);
                app_tile(c, at, i + page * 7)?;
                c.text(name, &label, rect(at.x - 60.0, at.bottom() + 12.0, tile + 120.0, 44.0))?;
            }
        }
        c.fill(&rounded(rect(w / 2.0 - 130.0, 2230.0, 260.0, 90.0), 45.0), WHITE.alpha(0.22))?;
        c.text("Search", &label, rect(w / 2.0 - 130.0, 2230.0, 260.0, 90.0))?;
        c.fill(&rounded(rect(36.0, 2430.0, w - 72.0, 288.0), 110.0), WHITE.alpha(0.26))?;
        (0..4).try_for_each(|i| app_tile(c, rect(gap + i as f32 * (tile + gap), 2484.0, tile, tile), i * 3 + 2))
    })?;
    Ok(Pixels { width: out.width, height: out.height, data: out.read(&canvas.gpu)? })
}

fn app_tile(c: &Canvas, at: crate::geometry::Rect, i: usize) -> Result<()> {
    const COLORS: [(u32, u32); 8] = [
        (0x56B8FF, 0x0A6CFF),
        (0xFF8A66, 0xF0386B),
        (0x7DE38A, 0x1FA34A),
        (0xFFD75E, 0xFF9F0A),
        (0xB08CFF, 0x6A3DE8),
        (0x5EE0D8, 0x1192A8),
        (0xF4F6FA, 0xD5DBE6),
        (0x5B6270, 0x23272F),
    ];
    const SYMBOLS: [icons::Icon; 7] = [icons::home, icons::person, icons::cards, icons::play, icons::keyboard, icons::check, icons::dots];
    let (from, to) = COLORS[i % 8];
    c.gradient(&rounded(at, 41.0), (point(0.0, at.y), rgb(from)), (point(0.0, at.bottom()), rgb(to)))?;
    SYMBOLS[i % 7](c, at.center(), 96.0, if i % 8 == 6 { rgb(0x3A4252) } else { WHITE })
}

/// A desktop with something on it that shines through the glass.
fn desktop(canvas: &Canvas, (w, h): (f32, f32), options: &Options) -> Result<Pixels> {
    let s = options.scale;
    let (w, h) = ((w * s).round(), (h * s).round());
    let out = canvas.gpu.off_screen(w as u32, h as u32)?;
    let colors = if options.dark { [0x0B1020, 0x1E2A4A, 0x3B2A55] } else { [0xDDE9F8, 0x9DBDE6, 0xF2C9B8] };
    let [top, spot, bottom] = colors.map(rgb);
    canvas.paint(&out.bitmap, |c| {
        c.gradient(&rounded(rect(0.0, 0.0, w, h), 0.0), (point(0.0, 0.0), top), (point(w * 0.4, h), bottom))?;
        c.blurred(90.0 * s, |c| c.dot(point(w * 0.8, h * 0.35), 190.0 * s, spot))?;
        let paper = if options.dark { rgb(0x20242E) } else { WHITE };
        c.fill(&rounded(rect(-40.0 * s, 60.0 * s, w * 0.5, h * 0.55), 10.0 * s), paper)?;
        (0..12).try_for_each(|i| {
            let long = w * (0.40 - 0.05 * (i % 3) as f32);
            c.fill(&rounded(rect(20.0 * s, (88.0 + 34.0 * i as f32) * s, long, 9.0 * s), 4.5 * s), rgb(0x8A93A6).alpha(0.55))
        })
    })?;
    Ok(Pixels { width: out.width, height: out.height, data: out.read(&canvas.gpu)? })
}
