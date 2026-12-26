// SPDX-License-Identifier: FSL-1.1-MIT
//! Moments of the main window for `--render`, with everything made up: the names, the files, and the photo of a lake.
//! `design-…` are the pictures the window was built after, in the same size.

use serde_json::{Value, json};
use windows::Win32::Graphics::Direct2D::D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR;
use windows::core::Result;

use super::files::File;
use super::{Does, Held, Home, Key, Page};
use crate::anim::Time;
use crate::api::Word;
use crate::app::Env;
use crate::arrival::Image;
use crate::canvas::{Canvas, Group, rgb};
use crate::frames::{Header, Status};
use crate::geometry::{Path, point, rect, rounded};
use crate::phone::Picture;
use crate::png::Pixels;
use crate::render::Options;
use crate::theme::home as t;
use crate::theme::{BLACK, DARK, LIGHT, WHITE};
use crate::words::Language;

/// What stands in a made-up skill.
const MESSAGE: &str = "---\nname: message-max\n---\n\n## Inputs\n\n- `{empfänger}`: Name\n- `{nachricht}`: Text\n\n```act\n\
    open Messages # Chat öffnen\ntype \"{nachricht}\" # Entwurf eintragen\nexpect \"{empfänger}\" # Empfänger und Text prüfen\ntap \"Send\"\n```\n";

pub struct Story {
    pub home: Home,
    pub now: Time,
    lake: Image,
    german: bool,
}

type Scene = (&'static str, fn(&mut Story));

pub const SCENES: &[Scene] = &[
    ("design-01", |s| s.here()),
    ("design-03", |s| {
        s.header(Status::Running);
        s.state(json!({"bluetooth": false, "touch": false, "phone": {"picture": true}}));
        s.home.go(Page::Input, s.now);
    }),
    ("design-05", |s| {
        s.here();
        s.files();
    }),
    ("design-06", |s| {
        s.here();
        s.skill();
    }),
    ("home-alone", |s| {
        s.state(json!({"bluetooth": false, "phone": {}}));
        s.home.key(Key::Tab, Held::default(), s.now);
        s.home.key(Key::Tab, Held::default(), s.now);
    }),
    ("home-menu", |s| {
        s.here();
        s.home.look(s.now);
        s.home.does(Does::More, s.now);
    }),
    ("home-trial", |s| {
        s.header(Status::Running);
        s.state(json!({"bluetooth": false, "touch": false, "phone": {"picture": true}}));
        s.home.go(Page::Input, s.now);
        s.state(json!({"bluetooth": true, "touch": true, "phone": {"picture": true}}));
        s.wait(3.0);
    }),
    ("home-trial-failed", |s| {
        s.here();
        s.home.go(Page::Input, s.now);
        s.home.does(Does::Try, s.now);
        let detail = if s.german { "Getippt wird, aber der Zeiger trifft daneben." } else { "Typing works, but the pointer misses its target." };
        s.answer("/v1/doctor/try", json!({"done": false, "checks": [{"id": "tap", "ok": false, "detail": detail}]}));
    }),
    ("home-files-empty", |s| {
        s.here();
        s.home.go(Page::Files, s.now);
    }),
    ("home-files-paper", |s| {
        s.here();
        s.files();
        s.home.files.pick(1, Held::default());
    }),
    ("home-skills", |s| {
        s.here();
        s.home.go(Page::Skills, s.now);
        s.skills();
    }),
    ("home-access", |s| {
        s.here();
        s.home.go(Page::Access, s.now);
        s.clients();
    }),
    ("home-history", |s| {
        s.here();
        s.home.go(Page::History, s.now);
        let one = |began: i64, seconds: u64, open: bool| json!({"name": "Mein iPhone", "model_name": "iPhone 14 Plus", "began": began, "ended": if open { Value::Null } else { json!(began) }, "seconds": seconds});
        let day = 1_766_570_400;
        let list = json!([one(day, 700, true), one(day - 9_000, 4_350, false), one(day - 86_400, 41, false), one(day - 400_000, 1_260, false)]);
        s.answer("/v1/connections", json!({ "connections": list }));
        s.home.wall(day + 700);
    }),
    ("home-settings", |s| {
        s.here();
        s.home.go(Page::Settings, s.now);
        s.values();
    }),
];

impl Story {
    fn wait(&mut self, seconds: f64) {
        let end = self.now + seconds;
        while self.now < end {
            self.now += 0.05;
            self.home.tick(self.now);
        }
    }

    fn header(&mut self, status: Status) {
        let name = if self.german { "Mein iPhone" } else { "My iPhone" };
        self.home.header(&Header { status, count: 1, name: name.into(), model: "iPhone14,8".into(), size: (1284, 2778), ..Default::default() });
    }

    fn state(&mut self, value: Value) {
        self.home.word(Word::Event("state".into(), value), self.now);
    }

    /// Answers the last question to this address.
    fn answer(&mut self, path: &str, value: Value) {
        for effect in self.home.take().into_iter().rev() {
            match effect {
                super::Effect::Ask(ticket, errand @ crate::api::Errand::Call { .. }) if errand.path() == path => {
                    return self.home.word(Word::Done(ticket, errand, Ok(value)), self.now);
                }
                _ => {}
            }
        }
        panic!("nobody has asked for {path}");
    }

    /// The iPhone is mirrored, with mouse and keyboard.
    fn here(&mut self) {
        self.header(Status::Running);
        self.state(json!({"bluetooth": true, "touch": true, "paused": true, "phone": {"picture": true}}));
    }

    fn files(&mut self) {
        self.home.go(Page::Files, self.now);
        let [photo, plan, text] = if self.german { ["Seeufer.jpg", "Fahrplan.pdf", "Ideen.txt"] } else { ["Lakeside.jpg", "Timetable.pdf", "Ideas.txt"] };
        let list = [(photo, 2_516_582, Some(self.lake.clone())), (plan, 151_552, None), (text, 4_096, None)];
        self.home.files.show(list.map(|(name, size, image)| File::made_up(name, size, image)).into());
    }

    fn values(&mut self) {
        let approvals = json!({"send": "ask", "pay": "ask"});
        let values = json!({
            "autostart": true, "auto_connect": true, "sound": false, "ai_frame": true, "notify": {"pc": true}, "notices": true, "journal": {"on": true}, "approvals": approvals,
        });
        self.answer("/v1/settings", values);
    }

    fn skills(&mut self) {
        let one = |name: &str, german: [&str; 2], english: [&str; 2]| {
            let [title, about] = if self.german { german } else { english };
            json!({"name": name, "title": title, "description": about, "inputs": {"empfänger": "Name", "nachricht": "Text"}})
        };
        let list = json!([
            one(
                "message-max",
                ["Max schreiben", "Schreibt eine Nachricht und fragt vor dem Senden."],
                ["Text Max", "Writes a message and asks before it is sent."]
            ),
            one("set-alarm", ["Wecker stellen", "Stellt einen Wecker auf die gewünschte Zeit."], ["Set an alarm", "Sets an alarm for the time you want."]),
            one("low-power", ["Stromsparmodus", "Schaltet den Stromsparmodus ein oder aus."], ["Low Power Mode", "Turns Low Power Mode on or off."]),
            one("quick-note", ["Schnelle Notiz", "Legt eine neue Notiz an."], ["Quick note", "Creates a new note."]),
            one("weekly-digest", ["Wochenrückblick", "Liest, was in der Woche neu war."], ["Weekly digest", "Reads what was new this week."]),
        ]);
        self.answer("/v1/skills", json!({ "skills": list }));
    }

    fn skill(&mut self) {
        self.home.go(Page::Skills, self.now);
        self.skills();
        self.home.does(Does::Skill(0), self.now);
        let title = if self.german { "Max schreiben" } else { "Text Max" };
        let inputs = json!({"nachricht": "Text", "empfänger": "Name"});
        self.answer("/v1/skills/message-max", json!({"name": "message-max", "title": title, "inputs": inputs, "text": MESSAGE}));
        self.home.look(self.now);
        for (i, text) in ["Max Mustermann", "Ich bin um 19 Uhr da."].into_iter().enumerate() {
            self.home.does(Does::Input(i), self.now);
            self.home.typed(text);
        }
        self.home.leave_field(self.now);
        self.home.focus = None;
    }

    fn clients(&mut self) {
        let one = |id: &str, name: &str, installed: bool, connected: bool| json!({"id": id, "name": name, "installed": installed, "connected": connected});
        self.state(json!({"bluetooth": true, "touch": true, "paused": false, "phone": {"picture": true}}));
        let list =
            json!([one("a", "Claude Code", true, true), one("b", "Codex", true, false), one("c", "Cursor", true, false), one("d", "VS Code", false, false)]);
        self.answer("/v1/clients", json!({ "clients": list }));
    }
}

pub fn find(name: &str) -> Option<fn(&mut Story)> {
    SCENES.iter().find(|s| s.0 == name).map(|s| s.1)
}

/// The window on a desktop, as large as in the pictures of the design if `scale` is 1.4333.
pub fn draw(canvas: &Canvas, picture: &Picture, story: fn(&mut Story), options: &Options) -> Result<Pixels> {
    let s = options.scale;
    let surface = if options.dark { DARK } else { LIGHT };
    let env = Env { surface, dark: options.dark, motion: true, calm: false, glass: true, language: options.language };
    let mut home = Home::new(env, canvas.letters.clone(), "MEIN-PC".into());
    let (w, h) = ((t::SIZE.0 * s).round(), (t::SIZE.1 * s).round());
    home.resized((w as u32, h as u32), s, false);
    let mut story_told = Story { home, now: 1.0, lake: Image::new(lake(canvas)?), german: options.language == Language::German };
    story_told.home.look(1.0);
    story(&mut story_told);
    // Until nothing moves any more. The last look may move something itself, so there are two.
    story_told.home.look(story_told.now);
    story_told.wait(0.6);
    let look = story_told.home.look(story_told.now);

    let desk = desktop(canvas, s, options.dark)?;
    let place = rect((55.8 * s).round(), (55.1 * s).round(), w, h);
    let whole = rect(0.0, 0.0, desk.width as f32, desk.height as f32);
    let window = canvas.gpu.off_screen(w as u32, h as u32)?;
    canvas.paint(&window.bitmap, |c| look.draw(c, picture))?;
    let out = canvas.gpu.off_screen(desk.width, desk.height)?;
    let shape = rounded(place, 8.0 * s);
    canvas.paint(&out.bitmap, |c| {
        c.stretch(&desk.bitmap, whole, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
        c.blurred(14.0 * s, |c| c.fill(&rounded(place.moved(point(0.0, 9.0 * s)), 8.0 * s), BLACK.alpha(0.42)))?;
        c.group(Group { clip: Some(&shape), ..Default::default() }, |c| {
            c.blurred(30.0 * s, |c| {
                c.stretch(&desk.bitmap, whole, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
                Ok(())
            })?;
            c.stretch(&window.bitmap, place, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
            Ok(())
        })?;
        c.stroke(&shape, s.max(1.0), if options.dark { WHITE.alpha(0.20) } else { WHITE.alpha(0.75) })
    })?;
    Ok(Pixels { width: out.width, height: out.height, data: out.read(&canvas.gpu)? })
}

/// Soft sheets, one behind the other: warm at the left, cool at the right.
fn desktop(canvas: &Canvas, s: f32, dark: bool) -> Result<crate::gpu::OffScreen> {
    let (w, h) = ((1071.6 * s).round(), (714.4 * s).round());
    let out = canvas.gpu.off_screen(w as u32, h as u32)?;
    // Drawn in the units of the design, 1536 wide.
    let k = w / 1536.0;
    let at = |x: f32, y: f32| point(x, y) * k;
    let placed = |path: Path| path.placed(point(0.0, 0.0), k);
    let night = if dark { 0.42 } else { 0.0 };
    let tone = |hex: u32| rgb(hex).mix(rgb(0x0B0C12), night);
    canvas.paint(&out.bitmap, |c| {
        c.gradient(&rounded(rect(0.0, 0.0, w, h), 0.0), (at(0.0, 100.0), tone(0xA27C66)), (at(1536.0, 700.0), tone(0x7F97B6)))?;
        c.blurred(110.0 * k, |c| {
            c.dot(at(60.0, 420.0), 190.0 * k, tone(0xDDBB9B))?;
            c.dot(at(480.0, 40.0), 130.0 * k, tone(0xD6C5BA))?;
            c.dot(at(760.0, 60.0), 160.0 * k, tone(0x7A604F))?;
            c.dot(at(1060.0, 60.0), 120.0 * k, tone(0xCDBFB9))?;
            c.dot(at(1330.0, 60.0), 170.0 * k, tone(0x55505C))?;
            c.dot(at(1540.0, 330.0), 130.0 * k, tone(0xDAD3D2))
        })?;
        let sheet = |path: Path, from: (f32, f32, u32), to: (f32, f32, u32)| {
            let path = placed(path);
            c.gradient(&path, (at(from.0, from.1), tone(from.2)), (at(to.0, to.1), tone(to.2)))?;
            c.blurred(1.2 * k, |c| c.stroke(&path, 4.0 * k, WHITE.alpha(0.55 * (1.0 - night))))
        };
        sheet(
            Path::from(-10.0, 815.0).curve(point(120.0, 660.0), point(420.0, 520.0), point(520.0, 700.0)).to(520.0, 1040.0).to(-10.0, 1040.0).close(),
            (0.0, 800.0, 0xB99A86),
            (430.0, 1000.0, 0xBDB2B4),
        )?;
        sheet(
            Path::from(400.0, 1040.0).curve(point(520.0, 800.0), point(900.0, 700.0), point(1200.0, 720.0)).to(1200.0, 1040.0).close(),
            (450.0, 900.0, 0x4B4568),
            (1050.0, 1020.0, 0x69719E),
        )?;
        sheet(
            Path::from(1020.0, 1040.0).curve(point(1060.0, 760.0), point(1300.0, 560.0), point(1550.0, 320.0)).to(1550.0, 1040.0).close(),
            (1100.0, 1000.0, 0x6B86AF),
            (1536.0, 420.0, 0x93A6BF),
        )
    })?;
    Ok(out)
}

/// A photo nobody has taken: a lake in the evening, with mountains behind it.
fn lake(canvas: &Canvas) -> Result<Pixels> {
    let (w, h) = (1000.0, 502.0);
    let out = canvas.gpu.off_screen(w as u32, h as u32)?;
    let shore = 288.0;
    let whole = rounded(rect(0.0, 0.0, w, h), 0.0);
    let ridge = |points: &[(f32, f32)], low: f32| {
        let path = points.iter().skip(1).fold(Path::from(points[0].0, points[0].1), |path, p| path.to(p.0, p.1));
        path.to(w + 10.0, low).to(-10.0, low).close()
    };
    let far = [
        (190.0, 190.0),
        (250.0, 168.0),
        (318.0, 146.0),
        (366.0, 158.0),
        (412.0, 150.0),
        (462.0, 128.0),
        (506.0, 146.0),
        (566.0, 108.0),
        (640.0, 80.0),
        (690.0, 104.0),
        (742.0, 124.0),
        (800.0, 98.0),
        (836.0, 90.0),
        (884.0, 118.0),
        (1010.0, 150.0),
    ];
    let middle = [(330.0, 288.0), (440.0, 222.0), (560.0, 190.0), (680.0, 172.0), (790.0, 164.0), (900.0, 120.0), (1010.0, 104.0)];
    let near = [(560.0, 288.0), (700.0, 258.0), (800.0, 216.0), (900.0, 190.0), (1010.0, 148.0)];
    // The same world twice: as it is, and upside down in the water.
    let world = |c: &Canvas| -> Result<()> {
        c.gradient(&whole, (point(0.0, 0.0), rgb(0x8FAECB)), (point(40.0, shore), rgb(0xFFD79A)))?;
        c.blurred(26.0, |c| {
            c.dot(point(140.0, 150.0), 120.0, rgb(0xFFC56E).alpha(0.8))?;
            c.dot(point(142.0, 146.0), 40.0, rgb(0xFFF3CF))
        })?;
        c.blurred(5.0, |c| {
            [(270.0, 92.0, 80.0), (350.0, 88.0, 50.0), (400.0, 30.0, 40.0), (810.0, 44.0, 52.0), (600.0, 84.0, 60.0)]
                .into_iter()
                .try_for_each(|(x, y, wide)| c.fill(&rounded(rect(x - wide, y, wide * 2.0, 9.0), 4.5), rgb(0xFFE0B8).alpha(0.75)))
        })?;
        let mountains = ridge(&far, shore);
        c.gradient(&mountains, (point(600.0, 80.0), rgb(0x8E98AE)), (point(600.0, shore), rgb(0x5F7088)))?;
        c.group(Group { clip: Some(&mountains), ..Default::default() }, |c| {
            for (x, y, wide) in [(640.0, 80.0, 92.0), (836.0, 90.0, 76.0), (462.0, 128.0, 58.0), (318.0, 146.0, 60.0), (566.0, 108.0, 50.0)] {
                let snow = Path::from(x, y - 4.0)
                    .to(x + wide, y + wide * 0.55)
                    .to(x + wide * 0.62, y + wide * 0.44)
                    .to(x + wide * 0.40, y + wide * 0.62)
                    .to(x + wide * 0.12, y + wide * 0.36)
                    .to(x - wide * 0.18, y + wide * 0.60)
                    .to(x - wide * 0.46, y + wide * 0.38)
                    .to(x - wide, y + wide * 0.62);
                c.gradient(&snow.close(), (point(x - wide, y), rgb(0xFFF4E4)), (point(x + wide, y), rgb(0xC3CEE0)))?;
            }
            Ok(())
        })?;
        c.gradient(&ridge(&middle, shore), (point(600.0, 160.0), rgb(0x46566A)), (point(600.0, shore), rgb(0x3E5148)))?;
        c.gradient(&ridge(&near, shore), (point(900.0, 160.0), rgb(0x53683A)), (point(820.0, shore), rgb(0x8A8F3A)))?;
        // A wood on the left shore.
        (0..46).try_for_each(|i| {
            let x = 60.0 + i as f32 * 8.0;
            let tall = (92.0 - i as f32 * 1.7) * (0.72 + 0.28 * ((i * 37 % 17) as f32 / 17.0));
            let tree = Path::from(x, shore - tall).to(x + 9.0 + tall * 0.06, shore).to(x - 9.0 - tall * 0.06, shore).close();
            c.fill(&tree, rgb(0x3A3F1E).mix(rgb(0x9A7A22), 0.45 * (1.0 - i as f32 / 46.0)))
        })
    };
    canvas.paint(&out.bitmap, |c| {
        world(c)?;
        let water = rounded(rect(0.0, shore, w, h - shore), 0.0);
        c.group(Group { clip: Some(&water), ..Default::default() }, |c| {
            c.mirrored(shore, |c| c.blurred(3.5, world))?;
            c.gradient(&water, (point(0.0, shore), rgb(0x3C5468).alpha(0.30)), (point(0.0, h), rgb(0x18303F).alpha(0.72)))?;
            (0..70).try_for_each(|i| {
                let (x, y) = ((i * 173 % 1000) as f32, shore + 8.0 + (i * i * 7 % 200) as f32);
                let wide = 14.0 + (y - shore) * 0.32;
                c.fill(&rounded(rect(x - wide, y, wide * 2.0, 1.4), 0.7), rgb(0xFFDDA6).alpha(if x < 420.0 { 0.42 } else { 0.14 }))
            })
        })?;
        // Leaves close to the camera, and stones in the water.
        c.stroke(&Path::from(8.0, 330.0).curve(point(30.0, 200.0), point(48.0, 90.0), point(60.0, -10.0)), 17.0, rgb(0x33251A))?;
        (0..210).try_for_each(|i| {
            let (a, b) = ((i * 97 % 211) as f32 / 211.0, (i * 53 % 197) as f32 / 197.0);
            let (x, y) = if i % 3 == 0 { (a * 120.0 - 8.0, 150.0 + b * 300.0) } else { (a * 235.0 - 8.0, b * b * 135.0 + a * 12.0) };
            let color = rgb(0x4C4A16).mix(rgb(0xE0A326), (i * 31 % 100) as f32 / 100.0);
            c.dot(point(x, y), 6.0 + (i % 5) as f32 * 1.6, color.alpha(0.92))
        })?;
        for (x, y, wide, tall) in
            [(108.0, 442.0, 66.0, 44.0), (236.0, 462.0, 96.0, 64.0), (134.0, 412.0, 46.0, 28.0), (318.0, 488.0, 58.0, 26.0), (412.0, 494.0, 66.0, 18.0)]
        {
            let stone = rect(x - wide / 2.0, y - tall / 2.0, wide, tall);
            c.gradient(
                &rounded(stone, tall * 0.48),
                (point(x - wide / 2.0, y - tall / 2.0), rgb(0x9A8670)),
                (point(x + wide / 3.0, y + tall / 2.0), rgb(0x2B2B30)),
            )?;
        }
        Ok(())
    })?;
    Ok(Pixels { width: out.width, height: out.height, data: out.read(&canvas.gpu)? })
}
