// SPDX-License-Identifier: FSL-1.1-MIT
//! Measures the window without an iPhone and without anybody seeing it: how long a picture and a movement of the mouse
//! take, and how much of a processor core it needs.
//!
//! `cargo run --release --features times --example measure -- <program> [pictures per second] [file for all times]`

#[path = "../play/server.rs"]
#[allow(dead_code)]
mod server;
#[path = "../play/writer.rs"]
#[allow(dead_code)]
mod writer;

use std::collections::HashMap;
use std::os::windows::io::AsRawHandle;
use std::process::{Child, Command};
use std::thread;
use std::time::{Duration, Instant};

use mirrorhand::app::Kind;
use mirrorhand::canvas::Canvas;
use mirrorhand::clock;
use mirrorhand::gpu::Gpu;
use mirrorhand::png::Pixels;
use mirrorhand::render::home_screen;
use mirrorhand::text::Lettering;
use serde_json::Value;
use server::{Server, TOKEN};
use windows::Win32::Foundation::{FILETIME, HANDLE, HWND, LPARAM, RECT, WPARAM};
use windows::Win32::System::Threading::GetProcessTimes;
use windows::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::BOOL;
use writer::Writer;

const DESK: &str = "20000,0,3440,1440,1";

/// Name, start and end of a part of the measurement, and the processor time in it.
type Part = (String, u64, u64, Duration);

struct Bench {
    child: Child,
    server: Server,
    writer: Writer,
    /// When each picture was ready in the shared memory.
    ready: HashMap<u64, u64>,
    count: u64,
    window: HWND,
    parts: Vec<Part>,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let program = args.next().ok_or("measure <program> [pictures per second]")?;
    let rate: f64 = args.next().map_or(Ok(60.0), |v| v.parse())?;
    let _ = unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
    let name = format!("mirrorhand-measure-{}", std::process::id());
    let home = std::env::temp_dir().join(&name);
    std::fs::create_dir_all(&home)?;
    std::fs::write(home.join("token"), TOKEN)?;
    let canvas = Canvas::new(Gpu::new()?, Lettering::new()?)?;
    let pages: Vec<Pixels> = (0..24).map(|i| Ok(half(&home_screen(&canvas, i as f32 / 24.0)?))).collect::<windows::core::Result<_>>()?;
    drop(canvas);
    let server = Server::start(0);
    let writer = Writer::create(&format!("Local\\{name}"), 16_800_000, true);
    let mut command = Command::new(program);
    command.env("MIRRORHAND_HOME", &home).env("MIRRORHAND_FRAMES", format!("Local\\{name}")).env("MIRRORHAND_CONTROL", server.port.to_string());
    let child = command.env("MIRRORHAND_SERVICE", "").env("MIRRORHAND_DESK", DESK).spawn()?;
    let mut bench = Bench { child, server, writer, ready: HashMap::new(), count: 0, window: HWND::default(), parts: Vec::new() };

    bench.show(&pages[0], true);
    bench.pause(8.0);
    bench.window = bench.phone().ok_or("no window")?;
    bench.part("still", 4.0, rate, |_, _| {});
    bench.part("the same again", 6.0, rate, |b, _| b.show(&pages[0], false));
    let mut nearly = Pixels { width: pages[0].width, height: pages[0].height, data: pages[0].data.clone() };
    bench.part("nearly still", 8.0, rate, |b, i| {
        let at = (700 * nearly.width as usize + 100) * 4;
        nearly.data[at..at + 160].fill(i as u8);
        b.show(&nearly, true);
    });
    let page = |i: usize| &pages[if (i / pages.len()).is_multiple_of(2) { i % pages.len() } else { pages.len() - 1 - i % pages.len() }];
    bench.part("moving", 8.0, rate, |b, i| b.show(page(i), true));
    let mut hands = Vec::new();
    for (what, every) in [("mouse, 125 per second", 8.0), ("mouse, 1000 per second", 1.0)] {
        let (from, scale) = bench.ruler();
        bench.server.clear();
        let window = bench.window.0 as usize;
        let mouse = thread::spawn(move || drags(HWND(window as *mut _), every));
        bench.part(what, 6.0, rate, |b, i| b.show(page(i), true));
        let posted = mouse.join().unwrap();
        hands.push((what, posted, bench.server.timed(), from, scale));
    }
    unsafe { PostMessageW(Some(bench.window), WM_CLOSE, WPARAM(0), LPARAM(0))? };
    bench.child.wait()?;
    println!("{:<24} {:>6} {:>7} {:>7} {:>7}", "", "core", "rounds", "phone", "others");
    let marks = marks(&std::fs::read_to_string(home.join("times.txt")).unwrap_or_default());
    for part in &bench.parts {
        report(part, &marks);
    }
    println!("\nms, middle / 95 of 100 / longest");
    for (name, from, to, _) in &bench.parts {
        pictures(name, *from, *to, &marks, &bench.ready);
    }
    for (what, posted, came, from, scale) in &hands {
        movements(what, posted, came, *from, *scale);
    }
    if let Some(file) = args.next() {
        std::fs::copy(home.join("times.txt"), file)?;
    }
    std::fs::remove_dir_all(&home)?;
    Ok(())
}

impl Bench {
    fn show(&mut self, page: &Pixels, differs: bool) {
        let target = self.writer.start();
        unsafe { std::ptr::copy_nonoverlapping(page.data.as_ptr(), target, page.data.len()) };
        self.count += 1;
        self.ready.insert(self.count, clock::nanos());
        self.writer.finish(page.width, page.height, page.width * 4, differs);
    }

    fn pause(&self, seconds: f64) {
        let end = Instant::now() + Duration::from_secs_f64(seconds);
        while Instant::now() < end {
            self.writer.beat();
            thread::sleep(Duration::from_millis(20));
        }
    }

    /// Plays `each` as often as pictures come, a little too early or too late as over the air.
    fn part(&mut self, name: &str, seconds: f64, rate: f64, mut each: impl FnMut(&mut Bench, usize)) {
        let (start, before) = (clock::nanos(), self.processor_time());
        let mut chance = 1u32;
        for i in 0..(seconds * rate) as usize {
            chance = chance.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            let at = start + ((i as f64 + 0.5 * f64::from(chance >> 16) / 65536.0) / rate * 1e9) as u64;
            thread::sleep(Duration::from_nanos(at.saturating_sub(clock::nanos())));
            self.writer.beat();
            each(self, i);
        }
        self.parts.push((name.into(), start, clock::nanos(), self.processor_time() - before));
        self.pause(0.5);
    }

    fn processor_time(&self) -> Duration {
        let [mut start, mut end, mut kernel, mut user] = [FILETIME::default(); 4];
        unsafe { GetProcessTimes(HANDLE(self.child.as_raw_handle()), &mut start, &mut end, &mut kernel, &mut user).unwrap() };
        let number = |t: FILETIME| u64::from(t.dwHighDateTime) << 32 | u64::from(t.dwLowDateTime);
        Duration::from_nanos((number(kernel) + number(user)) * 100)
    }

    fn phone(&self) -> Option<HWND> {
        unsafe extern "system" fn add(window: HWND, list: LPARAM) -> BOOL {
            unsafe { (*(list.0 as *mut Vec<HWND>)).push(window) };
            true.into()
        }
        let mut all: Vec<HWND> = Vec::new();
        unsafe { EnumWindows(Some(add), LPARAM(&raw mut all as isize)).ok()? };
        all.into_iter().find(|w| {
            let (mut process, mut name) = (0, [0u16; 64]);
            let length = unsafe {
                GetWindowThreadProcessId(*w, Some(&mut process));
                GetClassNameW(*w, &mut name)
            };
            process == self.child.id() && String::from_utf16_lossy(&name[..length as usize]) == "MirrorHand"
        })
    }

    /// Which number the port gets for which line of the window: two clicks tell.
    fn ruler(&self) -> (f64, f64) {
        self.server.clear();
        let height = height(self.window);
        let lines = [height * 3 / 10, height * 7 / 10];
        for y in lines {
            mouse(self.window, WM_LBUTTONDOWN, 1, y);
            self.pause(0.2);
            mouse(self.window, WM_LBUTTONUP, 0, y);
            self.pause(0.5);
        }
        let log = self.server.log();
        let downs: Vec<f64> = log.iter().filter(|r| r["phase"] == "down").filter_map(|r| r["y"].as_f64()).collect();
        let scale = (downs[1] - downs[0]) / f64::from(lines[1] - lines[0]);
        (downs[0] - scale * f64::from(lines[0]), scale)
    }
}

fn height(window: HWND) -> i32 {
    let mut place = RECT::default();
    unsafe { GetWindowRect(window, &mut place).unwrap() };
    place.bottom - place.top
}

fn mouse(window: HWND, message: u32, buttons: usize, y: i32) {
    let place = LPARAM(((y as u32) << 16 | 150) as isize);
    unsafe { PostMessageW(Some(window), message, WPARAM(buttons), place).unwrap() };
}

/// Drags up and down for five seconds. Every stroke goes over each line once. Returns when the hand was where.
fn drags(window: HWND, every: f64) -> Vec<(u64, i32)> {
    let (start, mut posted, height) = (Instant::now(), Vec::new(), height(window));
    let (top, length) = (height / 4, 400);
    let mut down = true;
    while start.elapsed() < Duration::from_millis(5000) {
        let line = |i: i32| if down { top + i } else { top + length - i };
        mouse(window, WM_LBUTTONDOWN, 1, line(0));
        let begin = Instant::now();
        let steps = (600.0 / every) as i32;
        for step in 1..=steps {
            thread::sleep((begin + Duration::from_secs_f64(f64::from(step) * every / 1000.0)).saturating_duration_since(Instant::now()));
            let y = line(step * length / steps);
            posted.push((clock::nanos(), y));
            mouse(window, WM_MOUSEMOVE, 1, y);
        }
        mouse(window, WM_LBUTTONUP, 0, line(length));
        thread::sleep(Duration::from_millis(250));
        down = !down;
    }
    posted
}

type Marks = Vec<(u64, String, u64)>;

fn marks(text: &str) -> Marks {
    let mark = |line: &str| {
        let mut words = line.split(' ');
        Some((words.next()?.parse().ok()?, words.next()?.to_owned(), words.next()?.parse().ok()?))
    };
    text.lines().filter_map(mark).collect()
}

fn report((name, from, to, used): &Part, marks: &Marks) {
    let seconds = (to - from) as f64 / 1e9;
    let many = |what: &str, of: &dyn Fn(u64) -> bool| {
        let here = marks.iter().filter(|m| (*from..*to).contains(&m.0) && m.1 == what && of(m.2));
        here.count() as f64 / seconds
    };
    let phone = Kind::Phone as u64;
    println!(
        "{name:<24} {:>4.0} % {:>7.0} {:>7.0} {:>7.0}",
        used.as_secs_f64() / seconds * 100.0,
        many("wakes", &|_| true),
        many("presented", &|w| w == phone),
        many("presented", &|w| w != phone)
    );
}

/// The way of each picture from the shared memory to the window manager.
fn pictures(name: &str, from: u64, to: u64, marks: &Marks, ready: &HashMap<u64, u64>) {
    const STEPS: [&str; 7] = ["until it wakes", "upload", "until it draws", "draw", "present", "until taken", "all of it"];
    let phone = Kind::Phone as u64;
    // Windows reports each picture once, in the same order. Before the first one it reports that there is room.
    let all = |what: &'static str| marks.iter().filter(move |m| m.1 == what && m.2 == phone).map(|m| m.0);
    let taken: HashMap<u64, u64> = all("presented").zip(all("taken").skip(1)).collect();
    let known = |what: &str| marks.iter().rev().find(|m| m.1 == what).map_or(1, |m| m.2);
    let (beat, period) = (known("beat"), known("period"));
    let refresh = |t: u64| t + (beat + 1_000_000 * period).wrapping_sub(t.saturating_sub(1_000_000)) % period - 1_000_000.min(t);
    let mut replaced = 0;
    let mut ways: [Vec<f64>; STEPS.len()] = Default::default();
    for (i, (at, _, count)) in marks.iter().enumerate().filter(|(_, m)| m.1 == "uploaded" && (from..to).contains(&m.0)) {
        let next = |what: &str| marks[i..].iter().find(|m| m.1 == what && m.2 == phone).map(|m| m.0);
        let another = marks[i + 1..].iter().find(|m| m.1 == "uploaded").map_or(u64::MAX, |m| m.0);
        let (Some(born), Some(woke)) = (ready.get(count), marks[..i].iter().rev().find(|m| m.1 == "wakes")) else { continue };
        let (Some(draws), Some(drawn), Some(presented)) = (next("draws"), next("drawn"), next("presented")) else { continue };
        if draws > another {
            continue; // the next picture came first
        }
        // What replaces another one is reported early. The monitor gets both kinds with its next refresh.
        let Some(taken) = taken.get(&presented).map(|t| refresh(*t)) else { continue };
        if taken > another {
            replaced += 1;
            continue;
        }
        let times = [*born, woke.0, *at, draws, drawn, presented, taken];
        for (way, pair) in ways.iter_mut().zip(times.windows(2)) {
            way.push((pair[1] as f64 - pair[0] as f64) / 1e6);
        }
        ways[6].push((taken - born) as f64 / 1e6);
    }
    if ways[0].is_empty() {
        return;
    }
    println!("{name}: {} pictures, {replaced} more were replaced by the next one", ways[0].len());
    for (what, way) in STEPS.iter().zip(&mut ways) {
        println!("  {what:<18} {}", spread(way));
    }
}

/// How old the place was that a command carried: since when the hand had been somewhere else.
fn movements(name: &str, posted: &[(u64, i32)], came: &[(u64, Value)], from: f64, scale: f64) {
    let line = |request: &Value| Some(((request["y"].as_f64()? - from) / scale).round() as i32);
    let moves: Vec<(u64, i32)> = came.iter().filter(|c| c.1["phase"] == "move").filter_map(|c| Some((c.0, line(&c.1)?))).collect();
    let mut ages: Vec<f64> = moves
        .iter()
        .filter_map(|(at, line)| {
            let i = posted.iter().rposition(|p| p.0 <= *at && (p.1 - line).abs() <= 1)?;
            let next = posted.get(i + 1)?.0;
            // While the hand rests between two strokes nothing gets old.
            (at.saturating_sub(posted[i].0) < 200_000_000).then(|| at.saturating_sub(next) as f64 / 1e6)
        })
        .collect();
    let mut gaps: Vec<f64> = moves.windows(2).map(|m| (m[1].0 - m[0].0) as f64 / 1e6).filter(|g| *g < 100.0).collect();
    println!("{name}: {} places of the hand, {} commands", posted.len(), moves.len());
    println!("  {:<18} {}", "age of the place", spread(&mut ages));
    println!("  {:<18} {}", "between commands", spread(&mut gaps));
}

fn spread(values: &mut [f64]) -> String {
    values.sort_by(f64::total_cmp);
    let at = |part: f64| values.get(((values.len() as f64 - 1.0) * part) as usize).copied().unwrap_or(f64::NAN);
    format!("{:>6.2} / {:>6.2} / {:>6.2}", at(0.5), at(0.95), at(1.0))
}

/// Every second pixel of every second line: about what an iPhone sends.
fn half(page: &Pixels) -> Pixels {
    let line = page.width as usize * 4;
    let lines = page.data.chunks(line).step_by(2);
    let data = lines.flat_map(|l| l.chunks(4).step_by(2).flatten().copied()).collect();
    Pixels { width: page.width.div_ceil(2), height: page.height.div_ceil(2), data }
}
