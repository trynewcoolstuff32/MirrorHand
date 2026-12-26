// SPDX-License-Identifier: FSL-1.1-MIT
//! The main window around `crate::home`. It is a window like every other: Windows moves it, sizes it, lays it beside
//! others and shows its layouts over the middle button. Only what is inside is drawn here. It lives on a thread of its
//! own, so that nothing it does can hold up the iPhone.

use std::cell::{Cell, RefCell};
use std::path::PathBuf;
use std::rc::Rc;
use std::sync::Arc;
use std::sync::atomic::{AtomicIsize, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use windows::UI::Composition::Compositor;
use windows::Win32::Foundation::{HANDLE, HINSTANCE, HWND, LPARAM, LRESULT, POINT, RECT, WAIT_OBJECT_0, WPARAM};
use windows::Win32::Graphics::Dwm::{DWMWA_USE_HOSTBACKDROPBRUSH, DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWINDOWATTRIBUTE, DwmSetWindowAttribute};
use windows::Win32::Graphics::Dxgi::{IDXGIDevice2, IDXGIFactory2};
use windows::Win32::Graphics::Gdi::{ClientToScreen, ScreenToClient};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::SystemServices::{MK_CONTROL, MK_SHIFT};
use windows::Win32::System::WinRT::{CreateDispatcherQueueController, DQTAT_COM_NONE, DQTYPE_THREAD_CURRENT, DispatcherQueueOptions};
use windows::Win32::UI::Controls::WM_MOUSELEAVE;
use windows::Win32::UI::HiDpi::{GetDpiForWindow, GetSystemMetricsForDpi};
use windows::Win32::UI::Input::KeyboardAndMouse::*;
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{BOOL, Interface, PCWSTR, Result, w};

use super::field::TextField;
use super::layers::register;
use super::surface::{Chain, Glass, PATIENCE};
use super::{Apartment, desktop, drop, input, share};
use crate::anim::Time;
use crate::api::{Api, Word};
use crate::app;
use crate::arrival::Image;
use crate::canvas::Canvas;
use crate::content::{self, Content};
use crate::frames::{Frames, Status};
use crate::geometry::{Point, point};
use crate::gpu::Gpu;
use crate::home::look::Look;
use crate::home::{Does, Effect, Held, Home, Key, Page, Shared};
use crate::phone::Picture;
use crate::place::{self, Monitor};
use crate::png::Pixels;
use crate::text::Lettering;
use crate::theme::home as t;
use crate::{clock, log, shell};

const CLASS: PCWSTR = w!("MirrorHandHome");
/// Another thread has something to say.
const RING: u32 = WM_APP + 1;
/// While Windows moves the window it does not come back to us, so a timer does.
const TIMER: usize = 1;
/// The small picture of the iPhone needs no more than this.
const LIVE: Time = 1.0 / 30.0;
/// How far one notch of the wheel rolls a page, in units.
const NOTCH: f32 = 66.0;
/// A finger that moves less than this has pressed and not rolled, in units.
const STILL: f32 = 7.0;
/// Large enough for the preview of one file.
const THUMBNAIL: u32 = 900;
/// After the share choice is gone Windows says within this time what became of it, or never.
const LAST_WORD: Time = 1.5;

/// What the window needs to know from the other one.
pub struct Plan {
    /// The folder with the settings and the token.
    pub home: PathBuf,
    pub frames: String,
    pub desk: Option<Monitor>,
}

/// What the person wants from the window with the iPhone.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Wish {
    Mirror,
    Disconnect,
}

enum Report {
    Go(Page),
    End,
    Word(Word),
    Thumbnail(PathBuf, Pixels),
    /// The files are ready for the share choice.
    Items(String, Vec<share::Item>),
    Shared(Shared),
}

/// Tells the thread of this window something, from any other one.
#[derive(Clone)]
struct Teller {
    to: Sender<Report>,
    window: Arc<AtomicIsize>,
}

impl Teller {
    fn tell(&self, report: Report) {
        let window = self.window.load(Ordering::Acquire);
        // Before there is a window, everything waits until its first look.
        if self.to.send(report).is_ok() && window != 0 {
            let _ = unsafe { PostMessageW(Some(HWND(std::ptr::with_exposed_provenance_mut(window as usize))), RING, WPARAM(0), LPARAM(0)) };
        }
    }
}

/// The main window, as the other one sees it.
pub struct MainWindow {
    teller: Teller,
    thread: JoinHandle<()>,
}

impl MainWindow {
    pub fn open(plan: Plan, page: Page, wish: impl Fn(Wish) + 'static + Send) -> MainWindow {
        let (to, news) = mpsc::channel();
        let teller = Teller { to, window: Arc::default() };
        let own = teller.clone();
        let thread = thread::spawn(move || {
            if let Err(error) = run(plan, page, own.clone(), news, Box::new(wish)) {
                log::note(&format!("no main window: {error}"));
            }
            own.window.store(0, Ordering::Release);
        });
        MainWindow { teller, thread }
    }

    pub fn is_open(&self) -> bool {
        !self.thread.is_finished()
    }

    /// To the front, with this page.
    pub fn go(&self, page: Page) {
        self.teller.tell(Report::Go(page));
    }
}

impl Drop for MainWindow {
    fn drop(&mut self) {
        self.teller.tell(Report::End);
        // It writes down where it stood. A dialog of Windows may hold it up, and then it goes with the program.
        for _ in 0..50 {
            if self.thread.is_finished() {
                return;
            }
            thread::sleep(Duration::from_millis(20));
        }
    }
}

/// What a person does with the window. Places are pixels of its inside.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Event {
    Hover(Option<Point>),
    Press(Point, Held),
    Release(Point),
    Lost,
    Wheel(f32, bool),
    Finger(u32, Touch, Point),
    Key(Key, Held),
    Paste,
    Focus(bool),
    Sized,
    Environment,
    Close,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Touch {
    Down,
    Move,
    Up,
    Gone,
}

/// What can lead back into this window before it is done, so nothing of it may be in use.
enum Later {
    Choose,
    Share(String, Vec<share::Item>),
    Minimize,
    Maximize,
    Close,
    Front,
}

thread_local! {
    static NOTES: RefCell<Vec<Event>> = const { RefCell::new(Vec::new()) };
    static HERE: RefCell<Option<Rc<RefCell<Room>>>> = const { RefCell::new(None) };
    /// Windows has the thread for itself: the window is moved, or a dialog is open.
    static AWAY: Cell<bool> = const { Cell::new(false) };
    /// For tests: Windows does not know how large everything is where no monitor is.
    static SCALE: Cell<Option<f32>> = const { Cell::new(None) };
}

fn note(event: Event) {
    NOTES.with_borrow_mut(|n| n.push(event));
}

/// Where the window stood last.
#[derive(Clone, Copy, Debug, Default, Deserialize, PartialEq, Serialize)]
struct Place {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    filled: bool,
}

/// What draws, with everything that is lost together with the graphics card.
struct Stage {
    canvas: Canvas,
    picture: Picture,
    factory: IDXGIFactory2,
    compositor: Compositor,
    glass: Glass,
    chain: Chain,
    attached: bool,
}

impl Stage {
    fn new(window: HWND, size: (u32, u32), letters: Lettering) -> Result<Stage> {
        let canvas = Canvas::new(Gpu::new()?, letters)?;
        let device: IDXGIDevice2 = canvas.gpu.device.cast()?;
        let factory = unsafe { device.GetAdapter()?.GetParent()? };
        let compositor = Compositor::new()?;
        let glass = Glass::new(&compositor, window)?;
        let chain = Chain::new(&factory, &canvas.gpu, size, 99)?;
        Ok(Stage { canvas, picture: Picture::default(), factory, compositor, glass, chain, attached: false })
    }
}

/// One finger on the window.
#[derive(Clone, Copy, Debug)]
struct Finger {
    id: u32,
    start: Point,
    last: Point,
    at: Time,
    /// Units per second.
    speed: f32,
    rolls: bool,
}

struct Room {
    window: HWND,
    home: Home,
    letters: Lettering,
    stage: Option<Stage>,
    try_at: Time,
    drawn: Option<Look>,
    /// Something new waits until the monitor has taken the last picture.
    wants: bool,
    frames: Frames,
    frame_at: Time,
    api: Api,
    news: Receiver<Report>,
    teller: Teller,
    wish: Box<dyn Fn(Wish)>,
    field: Option<TextField>,
    takes_files: Rc<Cell<bool>>,
    outbox: PathBuf,
    /// Remembers the place.
    file: PathBuf,
    place: Place,
    size: (u32, u32),
    scale: f32,
    glass: bool,
    desk: bool,
    finger: Option<Finger>,
    pressed: Option<(Time, Point)>,
    /// The share choice, and since when the window is in front again without a word about it.
    choice: Option<share::Choice>,
    silent: Option<Time>,
}

fn run(plan: Plan, page: Page, teller: Teller, news: Receiver<Report>, wish: Box<dyn Fn(Wish)>) -> Result<()> {
    let _apartment = Apartment::new()?;
    let queue = DispatcherQueueOptions { dwSize: size_of::<DispatcherQueueOptions>() as u32, threadType: DQTYPE_THREAD_CURRENT, apartmentType: DQTAT_COM_NONE };
    let _queue = unsafe { CreateDispatcherQueueController(queue)? };
    let desk = plan.desk.is_some();
    let room = Rc::new(RefCell::new(Room::new(plan, page, teller, news, wish)?));
    let (window, filled) = (room.borrow().window, room.borrow().place.filled);
    HERE.set(Some(room.clone()));
    step(true); // there is something to see from the first moment on
    let how = if desk {
        SW_SHOWNOACTIVATE
    } else if filled {
        SW_SHOWMAXIMIZED
    } else {
        SW_SHOWNORMAL
    };
    unsafe {
        let _ = ShowWindow(window, how);
        if !desk {
            let _ = SetForegroundWindow(window);
        }
    }
    talk(&room);
    HERE.set(None);
    Ok(())
}

/// Until the window is closed.
fn talk(room: &Rc<RefCell<Room>>) {
    let mut message = MSG::default();
    loop {
        while unsafe { PeekMessageW(&mut message, None, 0, 0, PM_REMOVE) }.as_bool() {
            if message.message == WM_QUIT {
                return;
            }
            // Windows says which character a key types only where people write.
            if room.borrow().field.as_ref().is_some_and(|f| f.owns(message.hwnd)) {
                let _ = unsafe { TranslateMessage(&message) };
            }
            unsafe { DispatchMessageW(&message) };
        }
        step(false);
        let (busy, seconds) = room.borrow().patience();
        if seconds > 0.0 && NOTES.with_borrow(Vec::is_empty) {
            let limit = (seconds * 1000.0).ceil() as u32;
            let woke = unsafe { MsgWaitForMultipleObjectsEx(busy.as_ref().map(std::slice::from_ref), limit, QS_ALLINPUT, MWMO_INPUTAVAILABLE) };
            if busy.is_some()
                && woke == WAIT_OBJECT_0
                && let Some(stage) = &mut room.borrow_mut().stage
            {
                stage.chain.taken();
            }
        }
    }
}

/// Brings everything up to date. Inside of a call to Windows from here nothing happens; the notes wait.
fn step(at_once: bool) {
    let Some(room) = HERE.with_borrow(Option::clone) else { return };
    let Ok(mut inside) = room.try_borrow_mut() else { return };
    let (later, window) = (inside.step(at_once, clock::now()), inside.window);
    std::mem::drop(inside);
    for task in later {
        perform(&room, window, task);
    }
}

fn perform(room: &Rc<RefCell<Room>>, window: HWND, task: Later) {
    match task {
        Later::Choose => {
            let was = away(window, true);
            let files = share::choose(window);
            away(window, was);
            match files {
                Ok(files) if !files.is_empty() => room.borrow_mut().home.add(files, clock::now()),
                Ok(_) => {}
                Err(error) => log::note(&format!("no choice of files: {error}")),
            }
        }
        Later::Share(title, items) => {
            let teller = room.borrow().teller.clone();
            let choice = share::open(window, &title, items, move |shared| teller.tell(Report::Shared(shared)));
            let mut room = room.borrow_mut();
            let shared = if choice.is_ok() { Shared::Open } else { Shared::Failed };
            (room.choice, room.silent) = (choice.inspect_err(|e| log::note(&format!("no share choice: {e}"))).ok(), None);
            room.home.shared(shared, clock::now());
        }
        Later::Minimize => _ = unsafe { ShowWindow(window, SW_MINIMIZE) },
        Later::Maximize => {
            let filled = unsafe { IsZoomed(window) }.as_bool();
            let _ = unsafe { ShowWindow(window, if filled { SW_RESTORE } else { SW_MAXIMIZE }) };
        }
        Later::Front => unsafe {
            if IsIconic(window).as_bool() {
                let _ = ShowWindow(window, SW_RESTORE);
            }
            let _ = SetForegroundWindow(window);
        },
        Later::Close => {
            room.borrow().remember();
            drop::refuse(window);
            let _ = unsafe { DestroyWindow(window) };
        }
    }
}

/// While Windows has the thread for itself, a timer keeps the window alive. Says how it was before.
fn away(window: HWND, on: bool) -> bool {
    unsafe {
        if on {
            SetTimer(Some(window), TIMER, 15, None);
        } else {
            let _ = KillTimer(Some(window), TIMER);
        }
    }
    AWAY.replace(on)
}

/// The invisible edge at which a window is made larger, in pixels.
fn edge(window: HWND) -> i32 {
    edge_at(unsafe { GetDpiForWindow(window) })
}

fn edge_at(dpi: u32) -> i32 {
    unsafe { GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi) + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi) }
}

/// How large everything is on the monitor of this window. A desktop that no monitor shows says it itself.
fn scale_of(window: HWND) -> f32 {
    SCALE.get().unwrap_or_else(|| unsafe { GetDpiForWindow(window) } as f32 / 96.0)
}

fn switch(window: HWND, attribute: DWMWINDOWATTRIBUTE, on: bool) -> bool {
    let on = BOOL::from(on);
    unsafe { DwmSetWindowAttribute(window, attribute, (&raw const on).cast(), size_of::<BOOL>() as u32) }.is_ok()
}

impl Place {
    /// Where it stood last, if a monitor still shows that. Otherwise in the middle of the one with the mouse.
    fn first(file: &std::path::Path, desk: Option<Monitor>) -> Place {
        let monitors = desk.map_or_else(desktop::monitors, |d| vec![d]);
        let old = std::fs::read(file).ok().and_then(|t| serde_json::from_slice::<Place>(&t).ok());
        if let Some(old) = old.filter(|o| o.is_seen(&monitors)) {
            return old;
        }
        let mut mouse = POINT::default();
        let _ = unsafe { GetCursorPos(&mut mouse) };
        let monitor = desk.unwrap_or_else(|| place::monitor(&monitors, point(mouse.x as f32, mouse.y as f32)));
        // The edges that nobody sees belong to the window as well.
        let edge = edge_at((monitor.scale * 96.0).round() as u32) as f32;
        let w = (t::SIZE.0 * monitor.scale + 2.0 * edge).min(monitor.work.w);
        let h = (t::SIZE.1 * monitor.scale + edge).min(monitor.work.h);
        let middle = monitor.work.center();
        Place { x: (middle.x - w / 2.0) as i32, y: (middle.y - h / 2.0) as i32, w: w as i32, h: h as i32, filled: false }
    }

    /// The middle of its upper edge is where people take hold of it.
    fn is_seen(&self, monitors: &[Monitor]) -> bool {
        let handle = point(self.x as f32 + self.w as f32 / 2.0, self.y as f32 + 20.0);
        self.w >= 200 && self.h >= 200 && monitors.iter().any(|m| m.work.contains(handle))
    }
}

impl Room {
    fn new(plan: Plan, page: Page, teller: Teller, news: Receiver<Report>, wish: Box<dyn Fn(Wish)>) -> Result<Room> {
        let Plan { home: folder, frames, desk } = plan;
        let file = folder.join("main-window.json");
        let place = Place::first(&file, desk);
        SCALE.set(desk.map(|d| d.scale));
        let window = unsafe {
            let instance: HINSTANCE = GetModuleHandleW(None)?.into();
            register(instance, CLASS, procedure);
            // On a desktop that nobody sees: no button in the taskbar, and the keyboard stays where it is.
            let more = if desk.is_some() { WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE } else { WINDOW_EX_STYLE(0) };
            let style = WS_EX_NOREDIRECTIONBITMAP | more;
            CreateWindowExW(style, CLASS, w!("MirrorHand"), WS_OVERLAPPEDWINDOW, place.x, place.y, place.w, place.h, None, None, Some(instance), None)?
        };
        teller.window.store(window.0.expose_provenance() as isize, Ordering::Release);
        // While a window is made Windows does not ask which part of it is ours, so it has to be asked to do it now.
        unsafe { SetWindowPos(window, None, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)? };
        let glass = switch(window, DWMWA_USE_HOSTBACKDROPBRUSH, true);
        let env = desktop::env(glass);
        switch(window, DWMWA_USE_IMMERSIVE_DARK_MODE, env.dark);
        let letters = Lettering::new()?;
        let outbox = folder.join("outbox");
        let takes_files = Rc::new(Cell::new(true));
        if let Err(error) = drop::accept(window, takes_files.clone(), outbox.clone(), env.language.words().picture) {
            log::note(&format!("files cannot be dropped on the main window: {error}"));
        }
        let tell = teller.clone();
        let api = Api::start(folder, move |word| tell.tell(Report::Word(word)));
        let mut home = Home::new(env, letters.clone(), desktop::pc());
        home.go(page, clock::now());
        let mut room = Room {
            window,
            home,
            letters,
            stage: None,
            try_at: 0.0,
            drawn: None,
            wants: true,
            frames: Frames::new(&frames),
            frame_at: 0.0,
            api,
            news,
            teller,
            wish,
            field: None,
            takes_files,
            outbox,
            file,
            place,
            size: (1, 1),
            scale: 1.0,
            glass,
            desk: desk.is_some(),
            finger: None,
            pressed: None,
            choice: None,
            silent: None,
        };
        room.sized();
        Ok(room)
    }

    /// Takes over how large the window is now.
    fn sized(&mut self) {
        let (mut inside, mut outside) = (RECT::default(), RECT::default());
        let filled = unsafe {
            let _ = GetClientRect(self.window, &mut inside);
            let _ = GetWindowRect(self.window, &mut outside);
            IsZoomed(self.window).as_bool()
        };
        if self.small() || inside.right < 1 || inside.bottom < 1 {
            return;
        }
        self.scale = scale_of(self.window);
        self.place = if filled {
            Place { filled, ..self.place }
        } else {
            Place { x: outside.left, y: outside.top, w: outside.right - outside.left, h: outside.bottom - outside.top, filled }
        };
        let size = (inside.right as u32, inside.bottom as u32);
        if (size, filled) != (self.size, self.drawn.is_some() && filled) || self.drawn.is_none() {
            self.home.resized(size, self.scale, filled);
        }
        self.size = size;
    }

    fn small(&self) -> bool {
        unsafe { IsIconic(self.window) }.as_bool()
    }

    fn remember(&self) {
        let text = serde_json::to_vec_pretty(&self.place).unwrap_or_default();
        if let Err(error) = std::fs::write(&self.file, text) {
            log::note(&format!("cannot remember the main window: {error}"));
        }
    }

    fn step(&mut self, at_once: bool, now: Time) -> Vec<Later> {
        let mut later = Vec::new();
        for event in NOTES.take() {
            self.on(event, now, &mut later);
        }
        for event in input::take() {
            self.beside(event, now);
        }
        while let Ok(report) = self.news.try_recv() {
            self.hears(report, now, &mut later);
        }
        if self.silent.is_some_and(|s| now > s + LAST_WORD) {
            self.shared(Shared::Unclear, now);
        }
        if let Err(error) = self.look(now) {
            self.lose(&error, now);
        }
        self.home.tick(now);
        self.work(now, &mut later);
        if !self.small()
            && let Err(error) = self.show(at_once, now)
        {
            self.lose(&error, now);
        }
        self.accompany(now);
        later
    }

    fn on(&mut self, event: Event, now: Time, later: &mut Vec<Later>) {
        let home = &mut self.home;
        match event {
            Event::Hover(at) => home.hover(at, now),
            Event::Press(at, held) => self.press(at, held, now),
            Event::Release(at) => home.release(at, now),
            Event::Lost => home.cancel(),
            Event::Wheel(units, smooth) => home.wheel(units, smooth, now),
            Event::Finger(id, touch, at) => self.touched(id, touch, at, now),
            Event::Key(key, held) => _ = home.key(key, held, now),
            Event::Paste => {
                let picture = desktop::env(false).language.words().picture;
                if let Content::Files(files) = content::clipboard(&self.outbox, picture) {
                    home.go(Page::Files, now);
                    home.add(files, now);
                }
            }
            Event::Focus(here) => {
                home.focused(here);
                self.silent = self.choice.as_ref().filter(|_| here).map(|_| now);
            }
            Event::Sized => self.sized(),
            Event::Environment => {
                let env = desktop::env(self.glass);
                switch(self.window, DWMWA_USE_IMMERSIVE_DARK_MODE, env.dark);
                home.environment(env);
                self.sized();
            }
            Event::Close => later.push(Later::Close),
        }
    }

    fn press(&mut self, at: Point, held: Held, now: Time) {
        self.home.press(at, held, now);
        self.count(at, now);
    }

    /// The second press in the same place, soon after the first, opens a file.
    fn count(&mut self, at: Point, now: Time) {
        let near = |old: Point| (old.x - at.x).abs().max((old.y - at.y).abs()) <= STILL * self.scale;
        let twice = self.pressed.is_some_and(|(then, old)| now - then <= Time::from(unsafe { GetDoubleClickTime() }) / 1000.0 && near(old));
        if twice {
            self.home.double(at);
        }
        self.pressed = (!twice).then_some((now, at));
    }

    /// A finger presses where it goes down and up again. If it moves, it takes the page along.
    fn touched(&mut self, id: u32, touch: Touch, at: Point, now: Time) {
        if touch == Touch::Down {
            if self.finger.is_none() {
                self.finger = Some(Finger { id, start: at, last: at, at: now, speed: 0.0, rolls: false });
                self.home.touch(at, now);
            }
            return;
        }
        let Some(mut finger) = self.finger.filter(|f| f.id == id) else { return };
        let moved = (at.y - finger.last.y) / self.scale;
        if touch == Touch::Move {
            if !finger.rolls && (at.y - finger.start.y).abs() > STILL * self.scale {
                finger.rolls = true;
                self.home.cancel();
            }
            if finger.rolls {
                self.home.wheel(moved, false, now);
                let seconds = (now - finger.at).max(0.001) as f32;
                finger.speed = finger.speed * 0.6 + moved / seconds * 0.4;
                (finger.last, finger.at) = (at, now);
            }
            self.finger = Some(finger);
            return;
        }
        self.finger = None;
        if touch == Touch::Gone {
            self.home.cancel();
        } else if !finger.rolls {
            self.home.release(at, now);
            self.count(at, now);
        } else if now - finger.at < 0.08 && finger.speed.abs() > 100.0 {
            self.home.wheel(finger.speed * 0.25, true, now); // it goes on for a while, as on the iPhone
        }
        self.home.hover(None, now);
    }

    /// The text field, and files that are held over the window.
    fn beside(&mut self, event: input::Event, now: Time) {
        let home = &mut self.home;
        match event {
            input::Event::Typed(text, _) => home.typed(&text),
            input::Event::Submit => home.does(Does::Start, now),
            input::Event::CornerKey(key, shift) => {
                if let Some(key) = known(key, shift, false, false) {
                    home.key(key, Held { shift, ctrl: false }, now);
                }
            }
            input::Event::Drag(at) => home.held_over(at.is_some(), now),
            input::Event::Drop(Content::Files(files), _) => home.add(files, now),
            _ => {}
        }
    }

    fn hears(&mut self, report: Report, now: Time, later: &mut Vec<Later>) {
        match report {
            Report::Go(page) => {
                self.home.go(page, now);
                later.push(Later::Front);
            }
            Report::End => later.push(Later::Close),
            Report::Word(word) => self.home.word(word, now),
            Report::Thumbnail(file, pixels) => self.home.pictured(&file, Image::new(pixels)),
            Report::Items(title, items) => later.push(Later::Share(title, items)),
            Report::Shared(shared) => self.shared(shared, now),
        }
    }

    fn shared(&mut self, shared: Shared, now: Time) {
        self.silent = None;
        if self.choice.is_some() || shared == Shared::Failed {
            self.home.shared(shared, now);
        }
        // After this nothing more is to be expected.
        if matches!(shared, Shared::Done | Shared::Cancelled | Shared::Unclear | Shared::Failed) {
            self.choice = None;
        }
    }

    /// The state of the shared memory, and the newest picture in it if somebody would see it.
    fn look(&mut self, now: Time) -> Result<()> {
        if self.frames.poll(now) {
            self.home.header(self.frames.header());
        }
        if self.stage.is_none() && now >= self.try_at {
            self.stage = Some(Stage::new(self.window, self.size, self.letters.clone())?);
            (self.drawn, self.frame_at) = (None, 0.0);
            self.frames.again();
        }
        if !self.lives() || now < self.frame_at + LIVE * 0.9 {
            return Ok(());
        }
        let Some(Stage { canvas, picture, .. }) = &mut self.stage else { return Ok(()) };
        // The memory is as large as its header says, or `Frames` would not have handed the picture out.
        if self.frames.picture(now, |p| unsafe { picture.upload(&canvas.gpu, p.size, p.stride, p.data, p.whole) })? {
            self.frame_at = now;
            self.home.pictured_live(self.frames.header().count);
        }
        Ok(())
    }

    /// The iPhone moves on this page.
    fn lives(&self) -> bool {
        self.home.wants_picture() && !self.small() && self.frames.header().status == Status::Running
    }

    fn work(&mut self, now: Time, later: &mut Vec<Later>) {
        for effect in self.home.take() {
            match effect {
                Effect::Ask(ticket, errand) => self.api.send(ticket, errand),
                Effect::Cancel(ticket) => self.api.cancel(ticket),
                Effect::Mirror => (self.wish)(Wish::Mirror),
                Effect::Disconnect => (self.wish)(Wish::Disconnect),
                Effect::Open(file) => shell::open(file),
                Effect::Reveal(files) => shell::reveal(files),
                Effect::Choose => later.push(Later::Choose),
                Effect::Share(files) => self.share(files, now),
                Effect::Picture(file) => {
                    let teller = self.teller.clone();
                    shell::thumbnail(file, THUMBNAIL, move |file, pixels| teller.tell(Report::Thumbnail(file, pixels)));
                }
                Effect::Write(text) => self.write(&text),
                // Drawn as well. Reading it aloud needs more than this window has so far.
                Effect::Say(_) => {}
                Effect::Minimize => later.push(Later::Minimize),
                Effect::Maximize => later.push(Later::Maximize),
                Effect::Close => later.push(Later::Close),
            }
        }
    }

    /// Windows needs a moment to find the files, and nothing stands still meanwhile.
    fn share(&mut self, files: Vec<PathBuf>, _now: Time) {
        let teller = self.teller.clone();
        let name = files.first().and_then(|f| f.file_name()).map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        let title = if files.len() > 1 { format!("{name} +{}", files.len() - 1) } else { name };
        thread::spawn(move || {
            let Ok(_apartment) = Apartment::new() else { return };
            teller.tell(match share::items(&files) {
                Ok(items) => Report::Items(title, items),
                Err(error) => {
                    log::note(&format!("files cannot be shared: {error}"));
                    Report::Shared(Shared::Failed)
                }
            });
        });
    }

    fn write(&mut self, text: &str) {
        if self.field.is_none() {
            let field = TextField::new(self.window, false, app::View::Card);
            self.field = field.inspect_err(|e| log::note(&format!("no text field: {e}"))).ok();
        }
        self.field.iter().for_each(|f| f.write(text));
    }

    fn show(&mut self, at_once: bool, now: Time) -> Result<()> {
        let Some(stage) = &mut self.stage else { return Ok(()) };
        stage.canvas.gpu.works()?;
        if !stage.chain.fits(self.size) {
            stage.chain = Chain::new(&stage.factory, &stage.canvas.gpu, self.size, 99)?;
            (stage.attached, self.drawn) = (false, None);
        }
        self.wants = !stage.chain.takes(now) && !at_once;
        if self.wants {
            return Ok(());
        }
        let look = self.home.look(now);
        if self.drawn.as_ref() != Some(&look) {
            self.wants = !stage.chain.draw(&stage.canvas, now, |c| look.draw(c, &stage.picture))?;
            if self.wants {
                return Ok(());
            }
            self.drawn = Some(look);
        }
        if !stage.attached {
            stage.glass.attach(&stage.compositor, &stage.chain)?;
            stage.attached = true;
        }
        let behind = self.drawn.as_ref().and_then(Look::glass).map(|side| (side, 0.0));
        stage.glass.show(behind, 1.0, now)?;
        Ok(())
    }

    fn lose(&mut self, error: &windows::core::Error, now: Time) {
        log::note(&format!("graphics of the main window: {error}"));
        (self.stage, self.try_at) = (None, now + 0.5);
    }

    /// The text field, which Windows draws itself.
    fn accompany(&mut self, now: Time) {
        self.takes_files.set(true);
        let Some(field) = &mut self.field else { return };
        let writing = self.home.writing(now).filter(|_| !unsafe { IsIconic(self.window) }.as_bool()).map(|w| {
            let mut corner = POINT::default();
            let _ = unsafe { ClientToScreen(self.window, &mut corner) };
            let colors = self.home.colors();
            app::Writing {
                place: w.place.moved(point(corner.x as f32, corner.y as f32)),
                rests: true,
                scale: self.scale,
                ink: colors.ink,
                ground: crate::canvas::Color { a: 1.0, ..colors.ground.mix(crate::canvas::Color { a: 1.0, ..colors.field }, colors.field.a) },
                letters: t::ROW.0,
                hint: w.hint,
            }
        });
        if let Ok(true) = field.place(writing)
            && !self.desk
        {
            field.activate();
        }
    }

    /// What to wait for, and how long at most.
    fn patience(&self) -> (Option<HANDLE>, Time) {
        let now = clock::now();
        if self.small() {
            return (None, 1.0);
        }
        let animates = self.home.animates(now);
        let mut until = now + 0.25;
        if self.lives() {
            until = until.min((self.frame_at + LIVE).max(now + 0.002));
        }
        until = self.home.next(now).map_or(until, |t| until.min(t));
        until = self.silent.map_or(until, |t| until.min(t + LAST_WORD + 0.01));
        let busy = self.stage.as_ref().filter(|_| self.wants || animates).map(|s| *s.chain.waitable);
        if busy.is_some() {
            until = until.min(now + PATIENCE);
        }
        (busy, (until - now).max(0.0))
    }
}

// ---- What Windows says

/// The keys that mean something here.
fn known(key: u16, shift: bool, ctrl: bool, alt: bool) -> Option<Key> {
    Some(match VIRTUAL_KEY(key) {
        VK_LEFT if alt => Key::Back,
        _ if alt => return None,
        VK_BROWSER_BACK => Key::Back,
        VK_TAB if shift => Key::BackTab,
        VK_TAB => Key::Tab,
        VK_RETURN | VK_SPACE => Key::Enter,
        VK_ESCAPE => Key::Escape,
        VK_UP => Key::Up,
        VK_DOWN => Key::Down,
        VK_LEFT => Key::Left,
        VK_RIGHT => Key::Right,
        VK_HOME => Key::Home,
        VK_END => Key::End,
        VK_PRIOR => Key::PageUp,
        VK_NEXT => Key::PageDown,
        VK_DELETE => Key::Delete,
        VK_A if ctrl => Key::All,
        _ => return None,
    })
}

fn low(l: LPARAM) -> POINT {
    POINT { x: i32::from(l.0 as i16), y: i32::from((l.0 >> 16) as i16) }
}

/// From the desktop into the window.
fn inside(window: HWND, l: LPARAM) -> Point {
    let mut at = low(l);
    let _ = unsafe { ScreenToClient(window, &mut at) };
    point(at.x as f32 + 0.5, at.y as f32 + 0.5)
}

fn track(window: HWND, outside: bool) {
    let flags = if outside { TME_LEAVE | TME_NONCLIENT } else { TME_LEAVE };
    let mut leave = TRACKMOUSEEVENT { cbSize: size_of::<TRACKMOUSEEVENT>() as u32, dwFlags: flags, hwndTrack: window, dwHoverTime: 0 };
    let _ = unsafe { TrackMouseEvent(&mut leave) };
}

/// Which part of the window lies here: an edge, the bar to move it by, the button with the layouts, or a thing of ours.
fn hit(window: HWND, l: LPARAM) -> u32 {
    let at = inside(window, l);
    let mut size = RECT::default();
    let filled = unsafe {
        let _ = GetClientRect(window, &mut size);
        IsZoomed(window).as_bool()
    };
    let edge = edge(window) as f32;
    let shape = HERE.with_borrow(|here| {
        let room = here.as_ref()?.try_borrow().ok()?;
        Some((room.home.button(at), room.home.moves_by(at)))
    });
    let (button, moves) = shape.unwrap_or_default();
    match button {
        _ if !filled && at.y < edge / 2.0 && at.x < edge => HTTOPLEFT,
        _ if !filled && at.y < edge / 2.0 && at.x > size.right as f32 - edge => HTTOPRIGHT,
        _ if !filled && at.y < edge / 2.0 => HTTOP,
        Some(Does::Maximize) => HTMAXBUTTON,
        None if moves => HTCAPTION,
        _ => HTCLIENT,
    }
}

unsafe extern "system" fn procedure(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let done = answer(window, message, w, l);
    // In the middle of a movement nobody else would bring the window up to date.
    if AWAY.get() && matches!(message, WM_SIZE | WM_MOVE | WM_TIMER | RING) {
        step(message == WM_SIZE);
    }
    done.map_or_else(|| unsafe { DefWindowProcW(window, message, w, l) }, LRESULT)
}

fn answer(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> Option<isize> {
    match message {
        WM_NCCALCSIZE if w.0 != 0 => {
            // All of the window is ours, except for the edges at which it is sized. A window that fills the monitor
            // reaches over its upper edge.
            let sizes = l.0 as *mut NCCALCSIZE_PARAMS;
            unsafe {
                let top = (*sizes).rgrc[0].top;
                DefWindowProcW(window, message, w, l);
                (*sizes).rgrc[0].top = if IsZoomed(window).as_bool() { top + edge(window) } else { top };
            }
            return Some(0);
        }
        WM_NCHITTEST => {
            let hits = unsafe { DefWindowProcW(window, message, w, l) }.0;
            return Some(if hits == HTCLIENT as isize { hit(window, l) as isize } else { hits });
        }
        WM_GETMINMAXINFO => {
            let scale = scale_of(window);
            let edge = edge(window);
            let least = POINT { x: (t::LEAST.0 * scale) as i32 + 2 * edge, y: (t::LEAST.1 * scale) as i32 + edge };
            unsafe { (*(l.0 as *mut MINMAXINFO)).ptMinTrackSize = least };
            return Some(0);
        }
        WM_ERASEBKGND => return Some(1),
        WM_SETCURSOR if l.0 as u32 & 0xFFFF == HTCLIENT => {
            unsafe { SetCursor(LoadCursorW(None, IDC_ARROW).ok()) };
            return Some(1);
        }
        WM_ENTERSIZEMOVE | WM_ENTERMENULOOP => _ = away(window, true),
        WM_EXITSIZEMOVE | WM_EXITMENULOOP => {
            away(window, false);
            note(Event::Sized);
        }
        WM_SIZE | WM_MOVE => {
            note(Event::Sized);
            return Some(0);
        }
        WM_TIMER | RING => return Some(0),
        WM_DPICHANGED => {
            let r = unsafe { *(l.0 as *const RECT) };
            let _ = unsafe { SetWindowPos(window, None, r.left, r.top, r.right - r.left, r.bottom - r.top, SWP_NOACTIVATE | SWP_NOZORDER) };
            note(Event::Environment);
            return Some(0);
        }
        WM_DISPLAYCHANGE | WM_SETTINGCHANGE | WM_SYSCOLORCHANGE => note(Event::Environment),
        WM_ACTIVATE => note(Event::Focus(w.0 as u32 & 0xFFFF != WA_INACTIVE)),
        WM_CLOSE => {
            note(Event::Close);
            return Some(0);
        }
        // Windows may end this program as soon as it has the answer, so nothing can wait for the next step.
        WM_ENDSESSION if w.0 != 0 => HERE.with_borrow(|here| {
            if let Some(room) = here.as_ref().and_then(|room| room.try_borrow().ok()) {
                room.remember();
            }
        }),
        WM_DESTROY => {
            unsafe { PostQuitMessage(0) };
            return Some(0);
        }
        _ => return mouse(window, message, w, l).or_else(|| keyboard(message, w)),
    }
    None
}

fn mouse(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> Option<isize> {
    let here = || point(low(l).x as f32 + 0.5, low(l).y as f32 + 0.5);
    let has = |flag: u32| w.0 as u32 & flag != 0;
    let on_button = w.0 as u32 == HTMAXBUTTON;
    match message {
        WM_MOUSEMOVE => {
            track(window, false);
            note(Event::Hover(Some(here())));
        }
        WM_MOUSELEAVE | WM_NCMOUSELEAVE => note(Event::Hover(None)),
        WM_LBUTTONDOWN => {
            unsafe { SetCapture(window) };
            note(Event::Press(here(), Held { shift: has(MK_SHIFT.0), ctrl: has(MK_CONTROL.0) }));
        }
        WM_LBUTTONUP => {
            note(Event::Release(here()));
            let _ = unsafe { ReleaseCapture() };
        }
        WM_CAPTURECHANGED => note(Event::Lost),
        WM_XBUTTONUP if (w.0 >> 16) as u16 == XBUTTON1 => {
            note(Event::Key(Key::Back, Held::default()));
            return Some(1);
        }
        // The button over which Windows shows its layouts belongs to the frame for Windows, and to us for everything else.
        WM_NCMOUSEMOVE => {
            track(window, true);
            note(Event::Hover(on_button.then(|| inside(window, l))));
            return on_button.then_some(0);
        }
        WM_NCLBUTTONDOWN | WM_NCLBUTTONDBLCLK if on_button => note(Event::Press(inside(window, l), Held::default())),
        WM_NCLBUTTONUP if on_button => note(Event::Release(inside(window, l))),
        WM_MOUSEWHEEL => {
            let turned = (w.0 >> 16) as u16 as i16;
            note(Event::Wheel(f32::from(turned) / 120.0 * NOTCH, turned % 120 == 0));
        }
        WM_POINTERDOWN | WM_POINTERUPDATE | WM_POINTERUP | WM_POINTERCAPTURECHANGED => {
            let touch = match message {
                WM_POINTERDOWN => Touch::Down,
                WM_POINTERUPDATE => Touch::Move,
                WM_POINTERUP => Touch::Up,
                _ => Touch::Gone,
            };
            note(Event::Finger(w.0 as u32 & 0xFFFF, touch, inside(window, l)));
        }
        _ => return None,
    }
    Some(0)
}

fn keyboard(message: u32, w: WPARAM) -> Option<isize> {
    if !matches!(message, WM_KEYDOWN | WM_SYSKEYDOWN) {
        return None;
    }
    let down = |key: VIRTUAL_KEY| unsafe { GetKeyState(key.0.into()) } < 0;
    let (shift, ctrl) = (down(VK_SHIFT), down(VK_CONTROL));
    if ctrl && w.0 as u16 == VK_V.0 {
        note(Event::Paste);
        return Some(0);
    }
    let key = known(w.0 as u16, shift, ctrl, message == WM_SYSKEYDOWN)?;
    note(Event::Key(key, Held { shift, ctrl }));
    Some(0)
}
