// SPDX-License-Identifier: FSL-1.1-MIT
//! Plays the other parts of MirrorHand, so that its window can be tried without an iPhone:
//! `cargo run --example play`. It has a port, a folder and a memory of its own and never reaches a real iPhone.
//!
//! Type the name of a situation and Enter. What the window sends to the iPhone is printed. Windows shows a message for
//! a new connection or notification only after `cargo run --example play messages`.

#[allow(dead_code)]
mod server;
#[allow(dead_code)]
mod service;
#[allow(dead_code)]
mod writer;

use std::io::BufRead;
use std::path::Path;
use std::process::Command;
use std::sync::mpsc::{self, RecvTimeoutError};
use std::time::{Duration, Instant};

use mirrorhand::canvas::Canvas;
use mirrorhand::gpu::Gpu;
use mirrorhand::png::{self, Pixels};
use mirrorhand::render::home_screen;
use mirrorhand::text::Lettering;
use serde_json::{Value, json};
use server::{Server, TOKEN};
use service::Service;
use writer::{ASLEEP, CONNECTING, INTERRUPTED, RUNNING, WAITING, Writer};

const FRAMES: &str = "Local\\MirrorHandPlay";
const PAGES: usize = 60;
const PHOTO: &str = "IMG_0815.png";
const HELP: &str = "waiting first pin connecting live moving lost asleep turned | ready ai thinks asks human offline | both one none | photo text notice | end";

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let home = std::env::temp_dir().join("mirrorhand-play");
    std::fs::create_dir_all(&home)?;
    std::fs::write(home.join("token"), TOKEN)?;
    let messages = std::env::args().any(|a| a == "messages");
    std::fs::write(home.join("settings.json"), json!({"notify": {"pc": messages}}).to_string())?;
    let (server, service) = (Server::start(0), Service::start(&home));
    talks("both", &service);
    carries(&service);
    let mut writer = Writer::create(FRAMES, 1284 * 2778 * 4, true);
    let canvas = Canvas::new(Gpu::new()?, Lettering::new()?)?;
    let still = home_screen(&canvas, 0.0)?;
    png::save(&home.join(PHOTO), &half(&still))?;
    let mut pages: Vec<Pixels> = Vec::new();
    let program = std::env::current_exe()?.with_file_name("../mirrorhand.exe");
    let window =
        Command::new(&program).env("MIRRORHAND_HOME", &home).env("MIRRORHAND_FRAMES", FRAMES).env("MIRRORHAND_CONTROL", server.port.to_string()).spawn();
    let mut window = window.map_err(|e| format!("{}: {e}. Build it with `cargo build`.", program.display()))?;
    println!("{HELP}");
    let (tell, lines) = mpsc::channel();
    std::thread::spawn(move || std::io::stdin().lock().lines().map_while(Result::ok).try_for_each(|line| tell.send(line)));
    let (mut moves, mut page, mut told, mut asked) = (false, 0, 0, 0);
    let mut story: Vec<Event> = Vec::new();
    loop {
        match lines.recv_timeout(Duration::from_millis(16)) {
            Ok(line) if line == "end" => break,
            Ok(line) => {
                moves = line == "moving";
                if !(plays(&line, &mut writer, &still) || speaks(&line, &server) || talks(&line, &service) || brings(&line, &service, &home)) {
                    println!("{HELP}");
                }
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => std::thread::sleep(Duration::from_millis(16)),
        }
        writer.beat();
        if moves {
            // The first time they are drawn one by one, or the window would wait for all of them.
            if pages.len() < PAGES {
                pages.push(half(&home_screen(&canvas, pages.len() as f32 / PAGES as f32)?));
            }
            page = (page + 1) % (2 * pages.len());
            show(&mut writer, &pages[page.min(2 * pages.len() - 1 - page)]);
        }
        let log: Vec<Value> = server.log();
        log[told..].iter().for_each(|request| println!("{request}"));
        told = log.len();
        let log = service.log();
        for (what, body) in &log[asked..] {
            println!("{what} {body}");
            match what.as_str() {
                "POST /v1/chat" => story = answers(),
                "POST /v1/chat/stop" => story = vec![(Instant::now(), "chat", chat("stopped", "", ""))],
                "POST /v1/share" => story = passes("to_phone", 25, 55, 80),
                "POST /v1/receive" => {
                    story = passes("from_phone", 30, 60, 62);
                    story.push((Instant::now() + Duration::from_millis(6300), "received", photo(&home)));
                }
                _ => {}
            }
        }
        asked = log.len();
        while story.first().is_some_and(|s| s.0 <= Instant::now()) {
            let (_, name, event) = story.remove(0);
            service.tell(name, &event);
        }
        if window.try_wait()?.is_some() {
            return Ok(());
        }
    }
    window.kill()?;
    Ok(())
}

/// What the AirPlay part does.
fn plays(what: &str, writer: &mut Writer, still: &Pixels) -> bool {
    match what {
        "waiting" | "first" | "pin" => {
            writer.device("", "", "8274");
            writer.put(172, ["waiting", "first", "pin"].iter().position(|w| *w == what).unwrap() as u32);
            writer.state(WAITING);
        }
        "connecting" => writer.state(CONNECTING),
        "live" => {
            writer.device("iPhone", "iPhone14,8", "");
            show(writer, still);
            writer.state(RUNNING);
        }
        "moving" => {}
        "lost" => writer.state(INTERRUPTED),
        "asleep" => writer.state(ASLEEP),
        "turned" => {
            let Pixels { width, height, data } = still;
            let mut turned = Vec::with_capacity(data.len());
            for y in 0..*width {
                for x in 0..*height {
                    let at = ((height - 1 - x) * width + y) as usize * 4;
                    turned.extend_from_slice(&data[at..at + 4]);
                }
            }
            show(writer, &Pixels { width: *height, height: *width, data: turned });
        }
        // An iPhone that takes this PC for a television sends only the video.
        "video" => {
            let (width, height) = (1280u32, 720u32);
            let pixel = |i: u32| {
                let (x, y) = ((i % width) as f32 / width as f32, (i / width) as f32 / height as f32);
                [200.0 - 90.0 * y, 90.0 + 70.0 * x, 60.0 + 180.0 * x * y, 255.0].map(|c| c as u8)
            };
            show(writer, &Pixels { width, height, data: (0..width * height).flat_map(pixel).collect() });
        }
        _ => return false,
    }
    true
}

/// What the Bluetooth part reports.
fn speaks(what: &str, server: &Server) -> bool {
    let state = |state: &str, step: &str, what: &str| {
        let who = if state == "ready" { "" } else { "Claude" };
        let (paused, bluetooth) = (state == "human", state != "offline");
        json!({"state": state, "who": who, "text": "", "step": step, "what": what, "ask": null, "paused": paused, "bluetooth": bluetooth})
    };
    let mut next = match what {
        "ready" | "human" | "offline" => state(what, "", ""),
        "ai" => state("ai", "open", "Safari"),
        "thinks" => state("ai", "", ""),
        "asks" => state("approval", "", ""),
        _ => return false,
    };
    if what == "asks" {
        next["ask"] = json!({"id": 1, "text": "Send the message to Anna?", "yes": "Yes", "no": "No", "box": [0.088, 0.894, 0.228, 0.959]});
    }
    server.show(next);
    true
}

/// Which programs there are on this PC that can answer.
fn talks(what: &str, service: &Service) -> bool {
    let programs = match what {
        "both" => json!(["Claude", "Codex"]),
        "one" => json!(["Claude"]),
        "none" => json!([]),
        _ => return false,
    };
    service.answer("GET /v1/chat", 200, json!({"ok": true, "ai": programs, "chosen": "", "messages": [], "now": null}));
    true
}

/// When it comes, its name, and what it says.
type Event = (Instant, &'static str, Value);

fn chat(state: &str, step: &str, text: &str) -> Value {
    json!({"state": state, "ai": "Claude", "text": text, "step": step, "what": ""})
}

/// What the AI does after a prompt, and when.
fn answers() -> Vec<Event> {
    let after = |tenths: u64, event| (Instant::now() + Duration::from_millis(100 * tenths), "chat", event);
    let answer = "Dark mode is on now. It turns itself off again at seven in the morning, as you had it before.";
    vec![
        after(2, chat("thinking", "", "")),
        after(18, chat("working", "open Settings", "")),
        after(30, chat("working", "tap Display; set Dark", "")),
        after(45, chat("working", "look", "")),
        after(60, chat("done", "", answer)),
    ]
}

/// How the service answers when something shall go over: only once the page is open there.
fn carries(service: &Service) {
    for (what, tenths, answer) in [
        ("POST /v1/share", 20, json!({"ok": true, "how": "page", "text": "Now save it on the iPhone"})),
        ("POST /v1/clipboard/to-phone", 10, json!({"ok": true, "how": "pasted"})),
        ("POST /v1/clipboard/from-phone", 15, json!({"ok": true, "text": "Copied there", "files": []})),
        ("POST /v1/receive", 15, json!({"ok": true, "text": "Now choose on the iPhone"})),
    ] {
        service.answer(what, 200, answer);
        service.delay(what, Duration::from_millis(100 * tenths));
    }
}

/// A file on its way, and when the person has closed the page. All in tenths of a second.
fn passes(way: &'static str, from: u64, to: u64, end: u64) -> Vec<Event> {
    let event = |tenths: u64, state: &str| {
        let part = ((tenths - from) as f64 / (to - from) as f64).min(1.0);
        (Instant::now() + Duration::from_millis(100 * tenths), "share", json!({"state": state, "way": way, "done": part, "name": PHOTO}))
    };
    (from..=to).map(|tenths| event(tenths, "running")).chain([event(end, "done")]).collect()
}

fn photo(home: &Path) -> Value {
    json!({"files": [{"path": home.join(PHOTO), "name": PHOTO, "size": 1}], "text": false})
}

/// What comes from the iPhone.
fn brings(what: &str, service: &Service, home: &Path) -> bool {
    match what {
        "photo" => service.tell("received", &photo(home)),
        "text" => service.tell("received", &json!({"files": [], "text": true})),
        "back" => {
            let text = "Unlock it, then click Connect to see it on this PC.";
            service.tell("message", &json!({"tag": "connected", "title": "Your iPhone is here", "text": text, "button": "Connect", "does": "connect"}));
        }
        "notice" => {
            let notice =
                json!({"id": "a-1", "change": "new", "app": "Messages", "title": "Anna", "subtitle": "", "text": "See you at eight?", "silent": false});
            service.tell("notice", &notice);
        }
        _ => return false,
    }
    true
}

/// Every second pixel of every second line. Sixty whole pictures would need nearly a gigabyte.
fn half(page: &Pixels) -> Pixels {
    let line = page.width as usize * 4;
    let lines = page.data.chunks(line).step_by(2);
    let data = lines.flat_map(|l| l.chunks(4).step_by(2).flatten().copied()).collect();
    Pixels { width: page.width.div_ceil(2), height: page.height.div_ceil(2), data }
}

fn show(writer: &mut Writer, page: &Pixels) {
    let target = writer.start();
    unsafe { std::ptr::copy_nonoverlapping(page.data.as_ptr(), target, page.data.len()) };
    writer.finish(page.width, page.height, page.width * 4, true);
}
