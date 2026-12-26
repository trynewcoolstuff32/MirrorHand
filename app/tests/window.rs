// SPDX-License-Identifier: FSL-1.1-MIT
//! The finished program with its real windows, on a desktop that no monitor shows. Everything around it is played: the
//! pictures by a writer, the Bluetooth part by a server, and the person by messages to the windows.

#[path = "../examples/play/server.rs"]
#[allow(dead_code)]
mod server;
#[path = "../examples/play/writer.rs"]
#[allow(dead_code)]
mod writer;

use std::cell::Cell;
use std::net::{Ipv4Addr, TcpListener, TcpStream};
use std::os::windows::io::AsRawHandle;
use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus};
use std::sync::atomic::{AtomicU32, Ordering};
use std::thread::sleep;
use std::time::{Duration, Instant};

use serde_json::{Value, json};
use windows::Win32::Foundation::{FILETIME, HANDLE, HWND, LPARAM, POINT, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::{
    BI_RGB, BITMAPINFO, BITMAPINFOHEADER, ClientToScreen, CreateCompatibleDC, CreateDIBSection, DIB_RGB_COLORS, DeleteDC, DeleteObject, HDC, SelectObject,
};
use windows::Win32::System::Threading::{GetProcessHandleCount, GetProcessTimes};
use windows::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{BOOL, w};

use server::{Server, TOKEN};
use writer::{ASLEEP, Writer};

const IPHONE: (u32, u32) = (500, 1080);
/// Long, because the PC may have other things to do: Windows alone has been seen to need 12 s to clear a process away.
const PATIENCE: Duration = Duration::from_secs(60);

struct Program {
    child: Child,
    command: Command,
    home: PathBuf,
    server: Server,
    writer: Writer,
}

impl Program {
    fn start(desk: &str) -> Program {
        let server = Server::start(0);
        let port = server.port;
        Program::with(desk, server, port, "")
    }

    /// `service`: a command line for what the program has to start itself.
    fn with(desk: &str, server: Server, port: u16, service: &str) -> Program {
        Program::given(desk, server, port, service, &[])
    }

    fn given(desk: &str, server: Server, port: u16, service: &str, args: &[&str]) -> Program {
        static NUMBER: AtomicU32 = AtomicU32::new(0);
        // Otherwise Windows tells this process other numbers than the program. Possible once only.
        let _ = unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
        let name = format!("mirrorhand-window-{}-{}", std::process::id(), NUMBER.fetch_add(1, Ordering::Relaxed));
        let home = std::env::temp_dir().join(&name);
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(home.join("token"), TOKEN).unwrap();
        let writer = Writer::create(&format!("Local\\{name}"), (IPHONE.0 * IPHONE.1 * 4) as usize, true);
        let mut command = Command::new(env!("CARGO_BIN_EXE_mirrorhand"));
        command
            .env("MIRRORHAND_HOME", &home)
            .env("MIRRORHAND_FRAMES", format!("Local\\{name}"))
            .env("MIRRORHAND_CONTROL", port.to_string())
            .env("MIRRORHAND_SERVICE", service)
            .env("MIRRORHAND_DESK", desk)
            .args(args);
        let child = command.spawn().unwrap();
        Program { child, command, home, server, writer }
    }

    /// A second run in the same folder.
    fn again(&mut self) -> Child {
        self.command.spawn().unwrap()
    }

    /// With a live picture in one colour.
    fn ready(desk: &str) -> Program {
        let mut program = Program::start(desk);
        program.picture([40, 160, 220, 0]);
        program.until("the picture is live", |p| p.color().is_some_and(|c| near(c, [40, 160, 220])));
        program
    }

    fn picture(&mut self, color: [u8; 4]) {
        self.writer.picture(IPHONE.0, IPHONE.1, true, |_, _| color);
    }

    #[track_caller]
    fn until(&mut self, what: &str, holds: impl Fn(&Program) -> bool) {
        let start = Instant::now();
        while !holds(self) {
            self.writer.beat();
            let log = || std::fs::read_to_string(self.home.join("window.log")).unwrap_or_default();
            assert!(start.elapsed() < PATIENCE, "never: {what}\n{:?}\n{}\n{}", self.server.log(), log(), self.look());
            sleep(Duration::from_millis(5));
        }
    }

    fn ends(&mut self) -> ExitStatus {
        let start = Instant::now();
        loop {
            if let Some(status) = self.child.try_wait().unwrap() {
                return status;
            }
            assert!(start.elapsed() < PATIENCE, "it goes on");
            sleep(Duration::from_millis(20));
        }
    }

    fn windows(&self, class: &str) -> Vec<HWND> {
        unsafe extern "system" fn add(window: HWND, list: LPARAM) -> BOOL {
            unsafe { (*(list.0 as *mut Vec<HWND>)).push(window) };
            true.into()
        }
        let mut all: Vec<HWND> = Vec::new();
        unsafe { EnumWindows(Some(add), LPARAM(&raw mut all as isize)).unwrap() };
        all.retain(|w| {
            let (mut process, mut name) = (0, [0u16; 64]);
            let length = unsafe {
                GetWindowThreadProcessId(*w, Some(&mut process));
                GetClassNameW(*w, &mut name)
            };
            process == self.child.id() && String::from_utf16_lossy(&name[..length as usize]) == class
        });
        all
    }

    /// Which windows are there and where, for a test that has failed.
    fn look(&self) -> String {
        let one = |class: &str, window: HWND| {
            let mut r = RECT::default();
            let (seen, small) = unsafe {
                let _ = GetWindowRect(window, &mut r);
                (IsWindowVisible(window).as_bool(), IsIconic(window).as_bool())
            };
            let state = if small {
                "minimized"
            } else if seen {
                "visible"
            } else {
                "hidden"
            };
            format!("{class}: {state} {},{} to {},{}\n", r.left, r.top, r.right, r.bottom)
        };
        ["MirrorHand", "MirrorHandPart", "MirrorHandCorner", "MirrorHandHome", "MirrorHandChat"]
            .iter()
            .flat_map(|c| self.windows(c).into_iter().map(|w| one(c, w)))
            .collect()
    }

    fn phone(&self) -> Option<HWND> {
        self.windows("MirrorHand").into_iter().find(|w| unsafe { IsWindowVisible(*w) }.as_bool())
    }

    fn place(&self) -> RECT {
        let mut place = RECT::default();
        unsafe { GetWindowRect(self.phone().unwrap(), &mut place).unwrap() };
        place
    }

    fn middle(&self) -> POINT {
        let r = self.place();
        POINT { x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 }
    }

    fn post(&self, message: u32, w: usize, l: isize) {
        unsafe { PostMessageW(self.phone(), message, WPARAM(w), LPARAM(l)).unwrap() };
    }

    fn mouse(&self, message: u32, buttons: usize, at: POINT) {
        let r = self.place();
        self.post(message, buttons, pack(POINT { x: at.x - r.left, y: at.y - r.top }));
    }

    /// Clicks until it has had an effect: before the Bluetooth part is reached a click does nothing, and nobody outside
    /// of the window knows when that is.
    #[track_caller]
    fn click_until(&mut self, what: &str, up: bool, holds: impl Fn(&Program) -> bool) {
        let (at, start, clicks) = (self.middle(), Instant::now(), Cell::new(0));
        self.until(what, |p| {
            if start.elapsed() >= Duration::from_millis(500 * clicks.get()) {
                clicks.set(clicks.get() + 1);
                p.mouse(WM_LBUTTONDOWN, 1, at);
                if up {
                    p.mouse(WM_LBUTTONUP, 0, at);
                }
            }
            holds(p)
        });
    }

    fn key(&self, down: bool, code: u16, scan: u16) {
        let bits = u32::from(scan) << 16 | 1 | if down { 0 } else { 0xC000_0000 };
        self.post(if down { WM_KEYDOWN } else { WM_KEYUP }, code.into(), bits as i32 as isize);
    }

    /// What Windows' own window manager shows of the phone, a quarter from the top where no text lies.
    fn color(&self) -> Option<[u8; 3]> {
        let window = self.phone()?;
        let r = self.place();
        let (width, height) = (r.right - r.left, r.bottom - r.top);
        let pixels = print(window, width, height);
        let at = ((height / 4 * width + width / 2) * 4) as usize;
        pixels.get(at..at + 3).map(|p| p.try_into().unwrap())
    }

    fn fingers(&self) -> Vec<Value> {
        self.server.log().into_iter().filter(|r| r["cmd"] == "finger").collect()
    }

    /// What the diary says, without the time.
    fn diary(&self) -> Vec<String> {
        let text = std::fs::read_to_string(self.home.join("window.log")).unwrap();
        text.lines().map(|l| l[20..].to_owned()).collect()
    }

    fn handles(&self) -> u32 {
        let mut count = 0;
        unsafe { GetProcessHandleCount(HANDLE(self.child.as_raw_handle()), &mut count).unwrap() };
        count
    }

    fn processor_time(&self) -> Duration {
        let [mut start, mut end, mut kernel, mut user] = [FILETIME::default(); 4];
        unsafe { GetProcessTimes(HANDLE(self.child.as_raw_handle()), &mut start, &mut end, &mut kernel, &mut user).unwrap() };
        let number = |t: FILETIME| u64::from(t.dwHighDateTime) << 32 | u64::from(t.dwLowDateTime);
        Duration::from_nanos((number(kernel) + number(user)) * 100)
    }
}

impl Drop for Program {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = std::fs::remove_dir_all(&self.home);
    }
}

fn pack(at: POINT) -> isize {
    ((at.y as u16 as u32) << 16 | at.x as u16 as u32) as i32 as isize
}

fn near(a: [u8; 3], b: [u8; 3]) -> bool {
    a.iter().zip(b).all(|(a, b)| a.abs_diff(b) <= 3)
}

windows::core::link!("user32.dll" "system" fn PrintWindow(window: HWND, canvas: HDC, flags: u32) -> BOOL);

fn print(window: HWND, width: i32, height: i32) -> Vec<u8> {
    const RENDER_FULL_CONTENT: u32 = 2;
    let info = BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: width,
            biHeight: -height,
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB.0,
            ..Default::default()
        },
        ..Default::default()
    };
    unsafe {
        let canvas = CreateCompatibleDC(None);
        let mut bits = std::ptr::null_mut();
        let bitmap = CreateDIBSection(Some(canvas), &info, DIB_RGB_COLORS, &mut bits, None, 0).unwrap();
        let before = SelectObject(canvas, bitmap.into());
        let printed = PrintWindow(window, canvas, RENDER_FULL_CONTENT).as_bool();
        let pixels = if printed { std::slice::from_raw_parts(bits.cast::<u8>(), (width * height * 4) as usize).to_vec() } else { Vec::new() };
        SelectObject(canvas, before);
        let _ = DeleteObject(bitmap.into());
        let _ = DeleteDC(canvas);
        pixels
    }
}

const DESK: &str = "20000,0,1600,1200,1";

#[test]
fn pictures_arrive_and_a_locked_iphone_goes_out_of_focus() {
    let mut program = Program::ready(DESK);
    program.picture([200, 30, 60, 0]);
    program.until("the next picture is there", |p| p.color().is_some_and(|c| near(c, [200, 30, 60])));
    program.writer.state(ASLEEP);
    program.until("the picture is dark", |p| p.color().is_some_and(|c| c[0] < 130));
    program.picture([200, 30, 60, 0]);
    program.until("the picture is back", |p| p.color().is_some_and(|c| near(c, [200, 30, 60])));
}

#[test]
fn mouse_and_keys_reach_the_iphone() {
    let mut program = Program::ready(DESK);
    program.click_until("a click is a touch", true, |p| p.fingers().last().is_some_and(|f| f["phase"] == "up"));
    let touch = &program.fingers()[0];
    let about = |v: &Value, wanted: i64| (v.as_i64().unwrap() - wanted).abs() < 60;
    assert!(touch["phase"] == "down" && about(&touch["x"], 5000) && about(&touch["y"], 5000), "{touch}");
    assert_eq!(touch["who"], "human");

    // Messages about fingers cannot be sent to another program; `src/window/input.rs` tests those.

    program.server.clear();
    program.key(true, 0x41, 0x1E);
    program.until("a key is down", |p| p.server.keys() == json!([0, [4]]));
    program.post(WM_KILLFOCUS, 0, 0);
    program.until("the key is let go when the window is not in front any more", |p| p.server.keys() == json!([0, []]));
}

#[test]
fn while_somebody_writes_beside_the_phone_no_key_reaches_the_iphone() {
    let mut program = Program::ready(DESK);
    program.click_until("the iPhone is reached", true, |p| p.fingers().last().is_some_and(|f| f["phase"] == "up"));
    let chat = program.windows("MirrorHandChat")[0];
    let seen = |w: HWND| unsafe { IsWindowVisible(w) }.as_bool();
    assert!(!seen(chat));
    program.key(true, 0x11, 0x1D);
    program.key(true, 0x4B, 0x25);
    program.key(false, 0x4B, 0x25);
    program.key(false, 0x11, 0x1D);
    program.until("the column is there", |_| seen(chat));

    program.server.clear();
    program.key(true, 0x41, 0x1E);
    program.key(false, 0x41, 0x1E);
    sleep(Duration::from_millis(300));
    let log = program.server.log();
    assert!(!log.iter().any(|c| c.to_string().contains("[4]")), "{log:?}");

    // Esc in the column gives the keyboard back.
    unsafe { PostMessageW(Some(chat), WM_KEYDOWN, WPARAM(0x1B), LPARAM(0x0001_0001)).unwrap() };
    program.until("a key reaches the iPhone again", |p| {
        p.key(true, 0x41, 0x1E);
        p.server.keys() == json!([0, [4]])
    });
}

/// A finger on the glass when the program dies would stay there for good if the other side did not hear of it.
#[test]
fn nothing_stays_pressed_when_the_program_dies() {
    let mut program = Program::ready(DESK);
    program.click_until("a finger is down", false, |p| p.server.fingers() == 1);
    program.child.kill().unwrap();
    program.until("it is lifted", |p| p.server.fingers() == 0);
}

#[test]
fn a_picture_that_stands_still_costs_nothing() {
    let mut program = Program::ready(DESK);
    // The drawer says for a moment that the iPhone is there, and the bar shows itself.
    let settled = Instant::now() + Duration::from_secs(6);
    program.until("everything rests", |_| Instant::now() > settled);
    let before = program.processor_time();
    let end = Instant::now() + Duration::from_secs(3);
    program.until("three seconds have passed", |_| Instant::now() > end);
    let used = program.processor_time() - before;
    assert!(used < Duration::from_millis(60), "{used:?} in three seconds");
}

#[test]
fn the_program_never_takes_the_keyboard_from_the_person_in_tests() {
    let mut program = Program::ready(DESK);
    let all = |p: &Program| ["MirrorHand", "MirrorHandPart", "MirrorHandArrival", "MirrorHandCorner", "MirrorHandChat"].map(|class| p.windows(class)).concat();
    program.until("windows exist", |p| all(p).len() == 11);
    let front = unsafe { GetForegroundWindow() };
    let ours = all(&program);
    assert!(!ours.contains(&front));
    for window in ours {
        let mut place = RECT::default();
        unsafe { GetWindowRect(window, &mut place).unwrap() };
        assert!(place.left >= 19000 || place.right - place.left <= 1, "{place:?}");
    }
}

/// As when somebody lets Windows show the desktop: only the phone hears of it, but everything has to go.
#[test]
fn what_windows_minimizes_goes_as_a_whole_and_comes_back() {
    let mut program = Program::ready(DESK);
    let phone = program.phone().unwrap();
    let parts = |p: &Program| p.windows("MirrorHandPart").into_iter().filter(|w| unsafe { IsWindowVisible(*w) }.as_bool()).count();
    program.until("the shadow is there", |p| parts(p) > 0);
    unsafe { ShowWindowAsync(phone, SW_SHOWMINNOACTIVE).unwrap() };
    program.until("nothing is left", |p| parts(p) == 0);
    unsafe { ShowWindowAsync(phone, SW_SHOWNOACTIVATE).unwrap() };
    program.until("it is back", |p| parts(p) > 0 && p.color().is_some_and(|c| near(c, [40, 160, 220])));
}

#[test]
fn closing_ends_the_program_and_it_remembers_its_place() {
    let mut program = Program::ready("20000,0,1600,1200,1.5");
    program.post(WM_CLOSE, 0, 0);
    assert!(program.ends().success());
    let remembered: Value = serde_json::from_str(&std::fs::read_to_string(program.home.join("window.json")).unwrap()).unwrap();
    assert!(remembered["place"][0].as_f64().unwrap() > 20000.0, "{remembered}");
    assert_eq!(program.diary(), ["started, version 2.0.0", "ended"], "no error on the way");
}

/// The Task Manager asks one window, `taskkill` all of them, and an installer says that the session ends.
#[test]
fn whoever_closes_any_window_of_it_ends_the_program() {
    const COMPANION: &str = "MirrorHandPart";
    let companions = Program::ready(DESK).windows(COMPANION).len();
    assert!(companions >= 5, "{companions}");
    let last = |p: &Program| p.diary().last().cloned().unwrap_or_default();
    for which in 0..companions + 2 {
        let mut program = Program::ready(DESK);
        let close = |window: HWND| unsafe { _ = PostMessageW(Some(window), WM_CLOSE, WPARAM(0), LPARAM(0)) };
        match which.checked_sub(companions) {
            None => close(program.windows(COMPANION)[which]),
            Some(0) => ["MirrorHandCorner", COMPANION, "MirrorHand", "MirrorHandArrival"].iter().flat_map(|c| program.windows(c)).for_each(close),
            _ => program.post(WM_ENDSESSION, 1, 0),
        }
        assert!(program.ends().success(), "{which}");
        assert_eq!(last(&program), "ended", "{which}");
        assert!(program.home.join("window.json").exists(), "it remembers its place");
    }
}

/// As after a reset of the graphics card, a new driver or a long sleep: everything on it is built anew in the same
/// windows, wherever the program was just then, also if the card goes a second time meanwhile.
#[test]
fn a_lost_graphics_card_comes_back_in_every_step() {
    const STEPS: usize = 6;
    let mut program = Program::ready(DESK);
    let lose = unsafe { RegisterWindowMessageW(w!("MirrorHand.Lose")) };
    let again = |p: &Program| p.diary().iter().filter(|l| *l == "graphics: built anew").count();
    let mut handles = 0;
    for round in 0..3 {
        for step in 0..STEPS {
            let (before, blue) = (again(&program), (60 + 30 * step + 10 * round) as u8);
            program.post(lose, step, 0);
            // The PC has just woken up, so all of this comes at once.
            program.post(WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC as usize, 0);
            program.post(WM_DISPLAYCHANGE, 32, 0);
            program.until("the loss was noticed", |p| again(p) > before);
            program.picture([blue, 90, 200, 0]);
            program.until("the picture is back", |p| p.color().is_some_and(|c| near(c, [blue, 90, 200])));
            // Look, Window, Upload, Draw and Commit fail after everything was built, Build before.
            let losses = if step < 2 { 1 } else { 2 };
            program.until("it was built as often as it was lost", |p| again(p) == before + losses);
        }
        if round == 0 {
            handles = program.handles();
        }
    }
    assert!(program.handles() < handles + 60, "{handles} and then {}", program.handles());
    let diary = program.diary();
    assert!(diary[1..].iter().all(|l| l.starts_with("graphics: ")), "{diary:?}");
    program.click_until("and it can be operated", true, |p| p.fingers().last().is_some_and(|f| f["phase"] == "up"));
    program.post(WM_CLOSE, 0, 0);
    assert!(program.ends().success());
}

/// Another monitor, also while the window is minimized: phone, bar and card stand on it, and an AI that waits for the
/// person can always be let go on.
#[test]
fn on_another_monitor_everything_stands_where_it_belongs() {
    const LARGE: &str = "monitors: 3440x1440 at 24000,0 with 100 %, before: 1600x1200 at 20000,0 with 100 %";
    const LAPTOP: &str = "monitors: 2880x1800 at 20000,0 with 200 %, before: 3440x1440 at 24000,0 with 100 %";
    let mut program = Program::ready(DESK);
    let message = unsafe { RegisterWindowMessageW(w!("MirrorHand.Desk")) };
    let desk = |p: &Program, x: isize, w: usize, h: usize, percent: isize| p.post(message, w | h << 16, x | percent << 16);
    let seen = |p: &Program, class: &str| -> Vec<RECT> {
        let shown = p.windows(class).into_iter().filter(|w| unsafe { IsWindowVisible(*w).as_bool() && !IsIconic(*w).as_bool() });
        let place = |window: HWND| {
            let mut place = RECT::default();
            unsafe { GetWindowRect(window, &mut place).unwrap() };
            place
        };
        shown.map(place).collect()
    };
    // Around the phone the window has an edge to grab, and that may stand out.
    const EDGE: i32 = 48;
    let within = |r: &RECT, x: i32, w: i32, h: i32| r.left >= x - EDGE && r.right <= x + w + EDGE && r.top >= -EDGE && r.bottom <= h + EDGE;
    program.until("the shadow is there", |p| !seen(p, "MirrorHandPart").is_empty());

    // Windows minimizes the phone in the same moment.
    let phone = program.phone().unwrap();
    unsafe { ShowWindowAsync(phone, SW_SHOWMINNOACTIVE).unwrap() };
    desk(&program, 24000, 3440, 1440, 100);
    program.until("it stands on the other monitor", |p| seen(p, "MirrorHand").iter().any(|r| within(r, 24000, 3440, 1440)));

    // The person minimizes it, and an AI waits.
    unsafe { ShowWindowAsync(phone, SW_SHOWMINNOACTIVE).unwrap() };
    program.until("it is gone", |p| seen(p, "MirrorHand").is_empty() && seen(p, "MirrorHandPart").is_empty());
    program.server.show(json!({"state": "human", "who": "Test", "paused": true}));
    program.until("the card is there", |p| seen(p, "MirrorHandCorner").iter().any(|r| within(r, 24000, 3440, 1440) && r.right - r.left > 300));
    let settled = Instant::now() + Duration::from_secs(6);
    program.until("the monitor stays for a while", |_| Instant::now() > settled);
    desk(&program, 20000, 2880, 1800, 200);
    program.until("the card follows", |p| seen(p, "MirrorHandCorner").iter().any(|r| within(r, 20000, 2880, 1800) && r.right - r.left > 600));
    assert!(seen(&program, "MirrorHand").is_empty(), "the phone stays where the person wanted it");
    unsafe { ShowWindowAsync(phone, SW_SHOWNOACTIVATE).unwrap() };
    program.until("the phone comes back there", |p| seen(p, "MirrorHand").iter().any(|r| within(r, 20000, 2880, 1800)));
    program.until("the card is not needed any more", |p| seen(p, "MirrorHandCorner").is_empty());

    // Windows moves windows by itself when monitors come and go.
    let place = program.place();
    unsafe { SetWindowPos(phone, None, 15000, 400, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS).unwrap() };
    program.until("it does not stay there", |p| p.place() == place);

    let diary = program.diary();
    let lines = |text: &str| diary.iter().filter(|l| *l == text).count();
    assert_eq!((lines(LARGE), lines(LAPTOP), lines("window: minimized from outside")), (1, 1, 2), "{diary:?}");
    assert_eq!((lines("card: shown, because an AI waits for the person"), lines("card: closed")), (1, 1), "{diary:?}");
    assert!(!diary.iter().any(|l| l.contains("Test")), "nothing about who and what: {diary:?}");
}

#[test]
fn the_next_start_knows_that_the_last_run_broke_off() {
    let mut program = Program::ready(DESK);
    program.child.kill().unwrap();
    program.child.wait().unwrap();
    program.child = program.again();
    program.until("it runs again", |p| p.diary().len() >= 3);
    assert_eq!(program.diary()[1..], ["the last run broke off: it was stopped from outside, or it crashed", "started, version 2.0.0"]);
}

#[test]
fn a_program_without_its_other_parts_waits() {
    let mut program = Program::start(DESK);
    program.server.hang_up();
    program.until("the waiting screen is there", |p| p.color().is_some_and(|c| c != [0, 0, 0]));
}

#[test]
#[ignore = "the service, for the test below"]
fn plays_the_service() {
    let given = |name| std::env::var(name).unwrap();
    let server = Server::start(given("MIRRORHAND_CONTROL").parse().unwrap());
    let until = Instant::now() + PATIENCE;
    while Instant::now() < until {
        if server.log().iter().any(|request| request["cmd"] == "quit") {
            std::fs::write(PathBuf::from(given("MIRRORHAND_HOME")).join("goodbye"), "").unwrap();
            std::process::exit(0);
        }
        sleep(Duration::from_millis(10));
    }
}

#[test]
fn it_starts_its_service_and_takes_it_along_when_it_ends() {
    // Until the service listens, nobody holds this port. So it is none of those that Windows gives to the other tests.
    let free = |port: &u16| TcpListener::bind((Ipv4Addr::LOCALHOST, *port)).is_ok();
    let port = (20_000 + (std::process::id() % 20_000) as u16..).find(free).unwrap();
    let service = format!("\"{}\" --exact plays_the_service --ignored", std::env::current_exe().unwrap().display());
    let mut program = Program::with(DESK, Server::start(0), port, &service);
    let answers = move || TcpStream::connect_timeout(&(Ipv4Addr::LOCALHOST, port).into(), Duration::from_millis(300)).is_ok();
    program.until("the service answers", |p| answers() && p.phone().is_some());
    program.post(WM_CLOSE, 0, 0);
    assert!(program.ends().success());
    assert!(program.home.join("goodbye").exists(), "it was asked, and it had time to lift all fingers: {:?}", program.diary());
    assert!(!answers(), "and it is gone");
}

/// The main window, as Windows and a person meet it.
struct Main<'a>(&'a mut Program);

impl Main<'_> {
    fn window(&self) -> Option<HWND> {
        self.0.windows("MirrorHandHome").into_iter().find(|w| unsafe { IsWindowVisible(*w) }.as_bool())
    }

    /// Its inside, on the desktop.
    fn place(&self) -> RECT {
        let (mut r, mut corner) = (RECT::default(), POINT::default());
        unsafe {
            GetClientRect(self.window().unwrap(), &mut r).unwrap();
            let _ = ClientToScreen(self.window().unwrap(), &mut corner);
        }
        RECT { left: corner.x, top: corner.y, right: corner.x + r.right, bottom: corner.y + r.bottom }
    }

    /// Which part of the window lies at this place of its inside.
    fn hit(&self, x: i32, y: i32) -> u32 {
        let r = self.place();
        let at = pack(POINT { x: r.left + x, y: r.top + y });
        unsafe { SendMessageW(self.window().unwrap(), WM_NCHITTEST, None, Some(LPARAM(at))) }.0 as u32
    }

    fn click(&self, x: i32, y: i32) {
        for (message, buttons) in [(WM_MOUSEMOVE, 0), (WM_LBUTTONDOWN, 1), (WM_LBUTTONUP, 0)] {
            unsafe { PostMessageW(self.window(), message, WPARAM(buttons), LPARAM(pack(POINT { x, y }))).unwrap() };
        }
    }
}

/// Blue, Green, Red.
fn is_blue([b, g, r]: [u8; 3]) -> bool {
    b > 200 && r < 60 && g > 90
}

#[test]
fn the_main_window_is_one_like_every_other_and_goes_without_the_iphone() {
    let server = Server::start(0);
    let port = server.port;
    let mut program = Program::given(DESK, server, port, "", &["--page=files"]);
    program.until("the main window is there", |p| p.windows("MirrorHandHome").iter().any(|w| unsafe { IsWindowVisible(*w) }.as_bool()));
    let front = unsafe { GetForegroundWindow() };
    let main = Main(&mut program);
    let r = main.place();
    // The edges that nobody sees are a little wider on some monitors, and Windows thinks of the nearest one.
    let near = |a: i32, b: i32| (a - b).abs() < 12;
    assert!(near(r.right - r.left, 960) && near(r.bottom - r.top, 600), "as in the design, and nothing of it belongs to Windows: {r:?}");
    // The second page is marked, and a press on the first one goes there.
    program.until("the page with the files", |p| p.windows("MirrorHandHome").len() == 1 && is_blue(pixel_of(p, 20, 152)));
    let main = Main(&mut program);
    main.click(80, 110);
    program.until("the first page", |p| is_blue(pixel_of(p, 20, 110)) && !is_blue(pixel_of(p, 20, 152)));

    let main = Main(&mut program);
    assert_eq!(main.hit(480, 14), HTCAPTION, "it can be moved by its head");
    assert_eq!(main.hit(480, 300), HTCLIENT);
    assert_eq!(main.hit(480, 1), HTTOP, "and sized at its upper edge");
    let button = (0..240).rev().map(|i| 720 + i).find(|x| main.hit(*x, 19) == HTMAXBUTTON).expect("Windows shows its layouts there");
    assert_eq!(main.hit(button + 46, 19), HTCLIENT, "closing is ours");

    // Smaller than this nothing would have its place any more.
    let window = main.window().unwrap();
    unsafe { SetWindowPos(window, None, 0, 0, 300, 200, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE).unwrap() };
    let r = main.place();
    assert!((760..780).contains(&(r.right - r.left)) && (520..540).contains(&(r.bottom - r.top)), "{r:?}");
    program.until("it is drawn in its new size", |p| is_blue(pixel_of(p, 20, 110)));

    let main = Main(&mut program);
    main.click(r.right - r.left - 23, 19);
    program.until("it is closed", |p| p.windows("MirrorHandHome").is_empty());
    assert!(program.phone().is_some(), "the iPhone stays");
    assert!(program.child.try_wait().unwrap().is_none());
    let place: Value = serde_json::from_slice(&std::fs::read(program.home.join("main-window.json")).unwrap()).unwrap();
    assert!(place["x"].as_i64().unwrap() > 20000 && place["filled"] == false, "it remembers its place: {place}");
    assert_eq!(unsafe { GetForegroundWindow() }, front, "it never took the keyboard");
    assert_eq!(program.diary(), ["started, version 2.0.0"], "no error on the way");
}

fn pixel_of(program: &Program, x: i32, y: i32) -> [u8; 3] {
    let Some(window) = program.windows("MirrorHandHome").into_iter().next() else { return [0; 3] };
    let (mut whole, mut corner) = (RECT::default(), POINT::default());
    unsafe {
        let _ = GetWindowRect(window, &mut whole);
        let _ = ClientToScreen(window, &mut corner);
    }
    let width = whole.right - whole.left;
    let pixels = print(window, width, whole.bottom - whole.top);
    let at = (((corner.y - whole.top + y) * width + corner.x - whole.left + x) * 4) as usize;
    pixels.get(at..at + 3).map_or([0; 3], |p| p.try_into().unwrap())
}

#[test]
fn both_windows_end_together() {
    let server = Server::start(0);
    let port = server.port;
    let mut program = Program::given(DESK, server, port, "", &["--page=settings"]);
    program.until("the main window is there", |p| !p.windows("MirrorHandHome").is_empty() && p.phone().is_some());
    program.post(WM_CLOSE, 0, 0);
    assert!(program.ends().success());
    assert!(program.home.join("main-window.json").exists() && program.home.join("window.json").exists());
    assert_eq!(program.diary(), ["started, version 2.0.0", "ended"]);
}
