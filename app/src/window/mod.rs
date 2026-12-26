// SPDX-License-Identifier: FSL-1.1-MIT
//! The part with real windows: it waits for whatever comes first, tells the app, and brings to the monitor what the
//! app says is to be seen.

mod desktop;
mod drop;
mod field;
mod home;
mod input;
mod layers;
mod share;
mod surface;
mod symbol;
mod tip;
mod toast;

use std::cell::Cell;
use std::collections::VecDeque;
use std::path::PathBuf;
use std::rc::Rc;
use std::sync::mpsc::{self, Receiver, Sender};
use std::time::Duration;
use std::{env, fs, thread};

use windows::Win32::Foundation::{ERROR_ALREADY_EXISTS, GetLastError, HANDLE, LPARAM, WAIT_OBJECT_0, WPARAM};
use windows::Win32::Graphics::Dwm::DwmFlush;
use windows::Win32::System::DataExchange::GetClipboardSequenceNumber;
use windows::Win32::System::Ole::{OleInitialize, OleUninitialize};
use windows::Win32::System::Threading::{
    CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, CreateMutexW, CreateWaitableTimerExW, GetCurrentThreadId, SetWaitableTimer, TIMER_ALL_ACCESS,
};
use windows::Win32::System::WinRT::{CreateDispatcherQueueController, DQTAT_COM_NONE, DQTYPE_THREAD_CURRENT, DispatcherQueueOptions};
use windows::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
use windows::Win32::UI::Input::KeyboardAndMouse::{HOT_KEY_MODIFIERS, MOD_NOREPEAT, RegisterHotKey, UnregisterHotKey};
use windows::Win32::UI::Shell::SetCurrentProcessExplicitAppUserModelID;
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{Error, HSTRING, Owned, Result, w};

use crate::anim::Time;
use crate::api::{Api, Word};
use crate::app::{App, Cause, Effect, Kind, Message, View, Wheel};
use crate::arrival::Image;
use crate::control::{Command, Control, News};
use crate::frames::Frames;
use crate::geometry::rect;
use crate::home::Page;
use crate::keys::Combo;
use crate::place::Monitor;
use crate::png::Pixels;
use crate::service::{self, PATIENCE as FOR_THE_SERVICE, PAUSES, Plan, Service};
use crate::settings::Settings;
use crate::shared::Watch;
use crate::text::Lettering;
use crate::words::Language;
use crate::{clock, content, control, frames, log, png, settings, shell, times};
use field::TextField;
use home::{MainWindow, Plan as MainPlan, Wish};
use input::{Event, Hand};
use layers::{KINDS, Layers};
use surface::{Graphics, PATIENCE, Step};
use symbol::Symbol;
use tip::Tip;
use toast::Toasts;

pub struct Options {
    pub home: PathBuf,
    /// Name of the shared memory with the pictures.
    pub frames: String,
    /// Port of the Bluetooth part.
    pub port: u16,
    /// A desktop that no monitor shows, for tests: nothing there disturbs the person at this PC.
    pub desk: Option<Monitor>,
    /// Only the symbol next to the clock, as when Windows has just started.
    pub background: bool,
    /// The main window opens as well, with this page: `--page=files`.
    pub page: Option<Page>,
}

impl Options {
    pub fn from_env() -> Options {
        let given = |name| env::var(name).ok().filter(|v| !v.is_empty());
        Options {
            home: settings::home(),
            frames: given("MIRRORHAND_FRAMES").unwrap_or_else(|| frames::NAME.into()),
            port: given("MIRRORHAND_CONTROL").and_then(|v| v.parse().ok()).unwrap_or(control::PORT),
            desk: given("MIRRORHAND_DESK").and_then(|v| desk(&v)),
            background: env::args().any(|a| a == "--background"),
            page: env::args().find_map(|a| Page::named(a.strip_prefix("--page=")?)),
        }
    }
}

/// `x,y,width,height,scale`
fn desk(text: &str) -> Option<Monitor> {
    let numbers: Vec<f32> = text.split(',').map(|n| n.trim().parse().ok()).collect::<Option<_>>()?;
    let [x, y, w, h, scale] = numbers[..] else { return None };
    let area = rect(x, y, w, h);
    Some(Monitor { bounds: area, work: area, scale })
}

/// Shows the window until the person closes it.
pub fn run(options: Options) -> Result<()> {
    // Not possible after the first window, and unnecessary if a manifest has done it.
    let _ = unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
    let first = if options.desk.is_none() { first_here()? } else { Some(Owned::default()) };
    if first.is_none() {
        return Ok(());
    }
    let _ = fs::create_dir_all(&options.home);
    log::open(&options.home.join("window.log"));
    log::watch();
    times::open(&options.home);
    if options.desk.is_none() {
        // The button in the taskbar, the entry in the start menu and the messages belong together.
        let _ = unsafe { SetCurrentProcessExplicitAppUserModelID(toast::ID) };
    }
    // Also for files that are dragged here, and for the clipboard.
    let _apartment = Apartment::new()?;
    let queue = DispatcherQueueOptions { dwSize: size_of::<DispatcherQueueOptions>() as u32, threadType: DQTYPE_THREAD_CURRENT, apartmentType: DQTAT_COM_NONE };
    // Windows.UI.Composition works only on a thread that has one.
    let _queue = unsafe { CreateDispatcherQueueController(queue)? };
    let mut program = Program::new(options)?;
    program.run();
    times::save(0);
    let service = program.service.take();
    drop(program); // what people see goes at once, the service may take seconds
    drop(service);
    log::close("");
    Ok(())
}

/// This thread takes part in what programs exchange.
struct Apartment;

impl Apartment {
    fn new() -> Result<Apartment> {
        unsafe { OleInitialize(None)? };
        Ok(Apartment)
    }
}

impl Drop for Apartment {
    fn drop(&mut self) {
        unsafe { OleUninitialize() };
    }
}

/// Tells the person that nothing works, as there is no window that could.
pub fn complain(error: &Error) {
    log::close(&format!("no window: {error}, "));
    let text = format!("{}\n\n{error}", Language::of_windows().words().cannot_start);
    unsafe { MessageBoxW(None, &HSTRING::from(text), w!("MirrorHand"), MB_ICONERROR) };
}

/// Keeps others from starting. `None` if MirrorHand already runs; then its window comes to the front.
fn first_here() -> Result<Option<Owned<HANDLE>>> {
    // One that is just ending has no window any more, but it still waits for its service.
    for _ in 0..80 {
        unsafe {
            let mutex = Owned::new(CreateMutexW(None, false, w!("Local\\MirrorHandApp"))?);
            if GetLastError() != ERROR_ALREADY_EXISTS {
                return Ok(Some(mutex));
            }
            if let Ok(window) = FindWindowW(layers::CLASS, None) {
                let mut process = 0;
                GetWindowThreadProcessId(window, Some(&mut process));
                let _ = AllowSetForegroundWindow(process);
                let _ = PostMessageW(Some(window), input::show_message(), WPARAM(0), LPARAM(0));
                return Ok(None);
            }
        }
        thread::sleep(Duration::from_millis(100));
    }
    Ok(None)
}

struct Program {
    app: App,
    layers: Layers,
    /// `None` after the graphics card has failed, until `try_at`.
    graphics: Option<Graphics>,
    try_at: Time,
    letters: Lettering,
    frames: Frames,
    control: Control,
    api: Api,
    /// The other half of MirrorHand. `None` if this program does not know how to start it.
    service: Option<Service>,
    teller: Teller,
    news: Receiver<Report>,
    /// What the window remembers.
    file: PathBuf,
    /// What all parts share.
    shared: Watch,
    /// The key that works everywhere, as it is registered now.
    hotkey: Option<Combo>,
    desk: Option<Monitor>,
    background: bool,
    /// Come with the first message.
    toasts: Option<Toasts>,
    /// Only on a desktop that somebody sees.
    symbol: Option<Symbol>,
    /// Comes with the first word to the AI.
    field: Option<TextField>,
    /// The one of the column beside the phone.
    beside: Option<TextField>,
    /// Whether the phone takes files now. Windows asks while they are still on their way.
    takes_files: Rc<Cell<bool>>,
    /// For what has no file yet but needs one to be sent.
    outbox: PathBuf,
    /// So long it tries to keep the picture that is on the iPhone now.
    shoot_until: Time,
    /// What the diary knows about the windows: the monitors, whether the phone is hidden, and whether the card is open.
    known: (Vec<Monitor>, bool, bool),
    cursors: [HCURSOR; 4],
    /// The name of the button under the mouse. Without it the buttons work all the same.
    tip: Option<Tip>,
    timer: Owned<HANDLE>,
    /// The main window, once somebody has opened it.
    main: Option<MainWindow>,
    /// What it needs: the folder of the settings, and the name of the shared memory.
    base: (PathBuf, String),
}

/// What other threads tell this one.
enum Report {
    Control(News),
    Api(Word),
    Service(service::News),
    /// A picture of the iPhone lies here now.
    Kept(PathBuf),
    /// The small picture of a file.
    Thumbnail(PathBuf, Pixels),
    /// Windows has let go of the files that were pulled out of the card, and whether another program has them now.
    Pulled(bool),
    /// Somebody has clicked on a message, or on its button.
    Clicked(bool),
    /// Something was pressed in the main window that concerns this one.
    Wish(Wish),
}

/// Tells the thread of the window something, from any other thread.
#[derive(Clone)]
struct Teller {
    to: Sender<Report>,
    thread: u32,
}

impl Teller {
    fn tell(&self, report: Report) {
        // Any message ends the wait in `sleep`. Should it not arrive, the news is read a quarter of a second later.
        if self.to.send(report).is_ok() {
            let _ = unsafe { PostThreadMessageW(self.thread, WM_NULL, WPARAM(0), LPARAM(0)) };
        }
    }
}

/// What the app wants done with whole windows, after they have been brought up to date.
#[derive(Default)]
struct Wants {
    active: Option<Kind>,
    quit: bool,
}

impl Program {
    fn new(options: Options) -> Result<Program> {
        let Options { home, frames, port, desk, background, page } = options;
        let base = (home.clone(), frames.clone());
        let letters = Lettering::new()?;
        let layers = Layers::create(desk.is_some())?;
        let graphics = Graphics::new(letters.clone())?;
        let file = home.join("window.json");
        let settings = Settings::load(&file);
        let monitors = desk.map_or_else(desktop::monitors, |d| vec![d]);
        let known = (monitors.clone(), background, false);
        let mut app = App::new(settings, desktop::env(layers.glass), monitors, letters.clone(), clock::now());
        let mut shared = Watch::new(home.join("settings.json"));
        app.share(shared.look(clock::now()).unwrap_or_default(), clock::now());
        let (tell, news) = mpsc::channel();
        let teller = Teller { to: tell, thread: unsafe { GetCurrentThreadId() } };
        let tell = teller.clone();
        let service = service::command().and_then(|(command, folder)| {
            let plan = Plan { command, folder, port, token: home.join("token"), pauses: PAUSES, patience: FOR_THE_SERVICE };
            let service = Service::start(plan, move |news| tell.tell(Report::Service(news)));
            service.inspect_err(|e| log::note(&format!("nobody looks after the service: {e}"))).ok()
        });
        let tell = teller.clone();
        let control = Control::start(port, home.join("token"), move |news| tell.tell(Report::Control(news)));
        let outbox = home.join("outbox");
        content::tidy(&outbox);
        let takes_files = Rc::new(Cell::new(false));
        let taken = drop::accept(layers.get(Kind::Phone), takes_files.clone(), outbox.clone(), app.language().words().picture);
        if let Err(error) = taken {
            log::note(&format!("files cannot be dropped: {error}"));
        }
        let tell = teller.clone();
        let api = Api::start(home, move |word| tell.tell(Report::Api(word)));
        let symbol = desk.is_none().then(|| Symbol::new(layers.get(Kind::Card)));
        let cursors = [IDC_ARROW, IDC_SIZENWSE, IDC_SIZENESW, IDC_CROSS].map(|c| unsafe { LoadCursorW(None, c) }.unwrap_or_default());
        let timer = unsafe { Owned::new(CreateWaitableTimerExW(None, None, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS.0)?) };
        let tip = Tip::new(layers.get(Kind::Phone)).inspect_err(|e| log::note(&format!("no names for buttons: {e}"))).ok();
        let (graphics, frames) = (Some(graphics), Frames::new(&frames));
        let mut program = Program {
            app,
            layers,
            graphics,
            try_at: 0.0,
            letters,
            frames,
            control,
            api,
            service,
            teller,
            news,
            file,
            shared,
            hotkey: None,
            desk,
            background,
            toasts: None,
            symbol,
            field: None,
            beside: None,
            takes_files,
            outbox,
            shoot_until: 0.0,
            known,
            cursors,
            tip,
            timer,
            main: None,
            base,
        };
        program.listen_everywhere();
        page.into_iter().for_each(|page| program.open_main(page));
        Ok(program)
    }

    /// Takes the key that shows and hides the window in every program, or another one once the person has chosen it.
    fn listen_everywhere(&mut self) {
        const NUMBER: i32 = 1;
        let wanted = self.app.everywhere().filter(|_| self.desk.is_none());
        if wanted == self.hotkey {
            return;
        }
        let window = Some(self.layers.get(Kind::Phone));
        if self.hotkey.is_some() {
            let _ = unsafe { UnregisterHotKey(window, NUMBER) };
        }
        self.hotkey = wanted;
        if let Some(Combo { mods, key }) = wanted
            && let Err(error) = unsafe { RegisterHotKey(window, NUMBER, HOT_KEY_MODIFIERS(mods) | MOD_NOREPEAT, key) }
        {
            log::note(&format!("the key for the window belongs to another program: {error}"));
        }
    }

    /// Brings the main window to the front, or opens it.
    fn open_main(&mut self, page: Page) {
        if let Some(main) = self.main.as_ref().filter(|m| m.is_open()) {
            return main.go(page);
        }
        let (home, frames) = self.base.clone();
        let teller = self.teller.clone();
        self.main = Some(MainWindow::open(MainPlan { home, frames, desk: self.desk }, page, move |wish| teller.tell(Report::Wish(wish))));
    }

    fn tell(&mut self, message: &Message) {
        if self.desk.is_some() {
            return; // nobody sees this desktop, but everybody would see the message
        }
        if self.toasts.is_none() {
            let picture = self.file.with_file_name("symbol.png");
            let toasts = symbol::logo(64).and_then(|logo| png::save(&picture, &logo)).and_then(|()| Toasts::new(&picture));
            self.toasts = toasts.inspect_err(|e| log::note(&format!("no messages: {e}"))).ok();
        }
        let teller = self.teller.clone();
        if let Some(toasts) = &mut self.toasts
            && let Err(error) = toasts.show(message, move |button| teller.tell(Report::Clicked(button)))
        {
            log::note(&format!("a message did not appear: {error}"));
        }
    }

    fn run(&mut self) {
        if !self.background {
            self.app.show(clock::now());
        }
        let mut rang = false;
        let mut before = clock::now();
        loop {
            // It never waits for more than a moment, so the PC must have slept.
            let slept = clock::now() - std::mem::replace(&mut before, clock::now());
            if slept > 60.0 {
                log::note(&format!("the PC slept for {:.0} min", slept / 60.0));
            }
            self.listen();
            let now = clock::now();
            self.look(rang, now);
            if let Some(shared) = self.shared.look(now) {
                self.app.share(shared, now);
                self.listen_everywhere();
            }
            self.app.tick(now);
            self.note_changes();
            self.takes_files.set(self.app.takes_files());
            let wants = self.work(now);
            if wants.quit {
                return;
            }
            self.shoot(now);
            if let Err(error) = self.show(now) {
                self.lose(&error, now);
            }
            self.accompany(now);
            if let Some(kind) = wants.active {
                self.activate(kind, now);
            }
            times::mark("sleeps", 0);
            rang = self.sleep(now);
            times::mark("wakes", rang.into());
            times::save(1 << 16);
        }
    }

    /// What people do and what other parts report.
    fn listen(&mut self) {
        let mut message = MSG::default();
        loop {
            let got = unsafe { PeekMessageW(&mut message, None, 0, 0, PM_REMOVE) }.as_bool();
            if got {
                times::mark("message", message.message.into());
                unsafe { DispatchMessageW(&message) };
            }
            let types = self.events();
            if !got {
                break;
            }
            if types || got && [&self.field, &self.beside].into_iter().flatten().any(|f| f.owns(message.hwnd)) {
                let _ = unsafe { TranslateMessage(&message) };
            }
        }
        while let Ok(report) = self.news.try_recv() {
            match report {
                Report::Control(news) => self.app.news(news, clock::now()),
                Report::Service(news) => self.app.service(news),
                Report::Api(word) => self.app.word(word, unsafe { GetClipboardSequenceNumber() }, clock::now()),
                Report::Kept(file) => self.app.arrived(vec![file], clock::now()),
                Report::Thumbnail(file, pixels) => self.app.pictured(&file, Image::new(pixels)),
                Report::Pulled(taken) => self.app.pulled(taken, clock::now()),
                Report::Clicked(false) => self.app.show(clock::now()),
                Report::Clicked(true) => self.app.message_pressed(clock::now()),
                Report::Wish(Wish::Mirror) => self.app.show(clock::now()),
                Report::Wish(Wish::Disconnect) => _ = self.control.send(Command::Disconnect),
            }
        }
    }

    /// True if Windows shall say which character the key types.
    fn events(&mut self) -> bool {
        let mut types = false;
        for event in input::take() {
            let (app, now) = (&mut self.app, clock::now());
            match event {
                Event::Phone(hand) => self.on_phone(hand, now),
                Event::Corner(hand) => self.in_corner(hand, now),
                Event::Arrival(hand) => self.on_arrival(hand, now),
                Event::CornerKey(key, shift) => app.corner_key(key, shift, now),
                Event::CornerFocus(focused) => app.corner_focus(focused, now),
                Event::Drag(at) => app.held_over(at, now),
                Event::Drop(content, at) => app.dropped(content, at, now),
                Event::Symbol(at) => app.symbol(at, now),
                Event::SymbolMenu(at) => app.open_popup(at, now),
                Event::Taskbar => self.symbol.iter_mut().for_each(Symbol::again),
                Event::Typed(text, lines) => app.typed(text, lines, now),
                Event::Chat(hand) => self.in_chat(hand, now),
                Event::TypedBeside(text, lines) => app.typed_beside(text, lines, now),
                Event::ChatKey(key, ctrl) => app.chat_key(key, ctrl, now),
                Event::ChatFocus(focused) => app.chat_focus(focused, now),
                Event::Submit => app.submit(now),
                Event::Key(key) => types = app.key(key, input::accent_left_of_one(), now),
                Event::Character(unit, accent) => app.character(unit, accent, now),
                Event::Focus(focused) => app.focus(focused, now),
                Event::Hotkey => app.toggle(now),
                Event::Show => app.show(now),
                Event::Hide => app.hide(now),
                Event::Minimized(true) if !app.hidden() => {
                    log::note("window: minimized from outside");
                    self.layers.gone(Kind::Phone);
                    app.vanish(now);
                    if !app.hidden() {
                        log::note("window: back at once, because its monitor has gone");
                    }
                }
                Event::Minimized(false) if app.hidden() => app.show(now),
                Event::Minimized(_) => {}
                Event::Close => app.close(now),
                Event::Environment => self.environment(now),
                Event::Desk(desk) if self.desk.is_some() => {
                    self.desk = Some(desk);
                    self.environment(now);
                }
                Event::Desk(_) => {}
                Event::Woke => app.woke(now),
                Event::Lose(step) => surface::lose(Step::ALL[step % Step::ALL.len()]),
            }
        }
        types
    }

    fn environment(&mut self, now: Time) {
        let monitors = self.desk.map_or_else(desktop::monitors, |d| vec![d]);
        if monitors != self.known.0 {
            let list = |all: &[Monitor]| {
                let one = |m: &Monitor| format!("{}x{} at {},{} with {:.0} %", m.bounds.w, m.bounds.h, m.bounds.x, m.bounds.y, m.scale * 100.0);
                if all.is_empty() { "none".into() } else { all.iter().map(one).collect::<Vec<_>>().join("; ") }
            };
            log::note(&format!("monitors: {}, before: {}", list(&monitors), list(&self.known.0)));
            self.known.0.clone_from(&monitors);
        }
        self.app.environment(desktop::env(self.layers.glass), monitors, now);
    }

    /// Writes down when the phone and the card come and go, for whoever has to find out why something was not there.
    fn note_changes(&mut self) {
        let (hidden, card) = (self.app.hidden(), self.app.card_is_open());
        if std::mem::replace(&mut self.known.1, hidden) != hidden && !self.app.closing() {
            log::note(if hidden { "window: hidden" } else { "window: shown" });
        }
        if std::mem::replace(&mut self.known.2, card) != card && !self.app.closing() {
            log::note(match self.app.uncalled() {
                Some(Cause::Question(_)) => "card: shown, because of a question",
                Some(Cause::Waits) => "card: shown, because an AI waits for the person",
                None if card => "card: shown",
                None => "card: closed",
            });
        }
    }

    fn on_phone(&mut self, hand: Hand, now: Time) {
        let app = &mut self.app;
        match hand {
            Hand::Contact(contact, phase, at) => app.contact(contact, phase, at, now),
            Hand::Cancel(contact) => app.cancel(contact, now),
            Hand::Hover(at) => {
                app.hover(at, now);
                if let Some(at) = at {
                    input::set_cursor(self.cursors[app.cursor(at, now) as usize]);
                }
            }
            Hand::Wheel { at, notches, wheel, fine } => app.wheel(at, notches, wheel, fine, now),
        }
    }

    fn in_corner(&mut self, hand: Hand, now: Time) {
        input::set_cursor(self.cursors[0]);
        match hand {
            Hand::Contact(contact, phase, at) => self.app.corner_contact(contact, phase, at, now),
            Hand::Cancel(contact) => self.app.corner_cancel(contact),
            Hand::Hover(at) => self.app.corner_hover(at, now),
            Hand::Wheel { wheel: Wheel::Sideways, .. } => {}
            Hand::Wheel { notches, .. } => self.app.corner_wheel(notches, now),
        }
    }

    fn in_chat(&mut self, hand: Hand, now: Time) {
        input::set_cursor(self.cursors[0]);
        match hand {
            Hand::Contact(contact, phase, at) => self.app.chat_contact(contact, phase, at, now),
            Hand::Cancel(contact) => self.app.chat_cancel(contact),
            Hand::Hover(at) => self.app.chat_hover(at),
            Hand::Wheel { wheel: Wheel::Sideways, .. } => {}
            Hand::Wheel { notches, .. } => self.app.chat_wheel(notches, now),
        }
    }

    fn on_arrival(&mut self, hand: Hand, now: Time) {
        input::set_cursor(self.cursors[0]);
        match hand {
            Hand::Contact(contact, phase, at) => self.app.arrival_contact(contact, phase, at, now),
            Hand::Cancel(contact) => self.app.arrival_cancel(contact),
            Hand::Hover(at) => self.app.arrival_hover(at, now),
            Hand::Wheel { .. } => {}
        }
    }

    /// The state of the shared memory, and the newest picture in it.
    fn look(&mut self, rang: bool, now: Time) {
        if self.frames.poll(now) {
            self.app.header(self.frames.header(), now);
        } else if rang {
            self.frames.false_alarm(now);
        }
        if self.graphics.is_none() && now >= self.try_at {
            match Graphics::new(self.letters.clone()) {
                Ok(graphics) => {
                    log::note("graphics: built anew");
                    self.graphics = Some(graphics);
                }
                Err(error) => self.lose(&error, now),
            }
        }
        let Some(Graphics { canvas, picture, .. }) = self.graphics.as_mut().filter(|_| !self.app.hidden()) else { return };
        // The memory is as large as its header says, or `Frames` would not have handed the picture out.
        let new = self.frames.picture(now, |p| {
            surface::reach(Step::Upload)?;
            unsafe { picture.upload(&canvas.gpu, p.size, p.stride, p.data, p.whole) }
        });
        match new {
            Ok(true) => {
                times::mark("uploaded", self.frames.header().count);
                self.app.picture(self.frames.header().size, now);
            }
            Ok(false) => {}
            Err(error) => self.lose(&error, now),
        }
    }

    /// Does what the app wants done outside. That may lead to more, as when something is pasted.
    fn work(&mut self, now: Time) -> Wants {
        let mut wants = Wants::default();
        let mut effects = VecDeque::from(self.app.take());
        while let Some(effect) = effects.pop_front() {
            match effect {
                Effect::Send(command) => _ = self.control.send(command),
                Effect::Ask(ticket, errand) => self.api.send(ticket, errand),
                Effect::Cancel(ticket) => self.api.cancel(ticket),
                Effect::Paste => {
                    let picture = self.app.language().words().picture;
                    self.app.paste(unsafe { GetClipboardSequenceNumber() }, || content::clipboard(&self.outbox, picture), now);
                    effects.extend(self.app.take());
                }
                Effect::Picture(file) => {
                    let (teller, size) = (self.teller.clone(), 256);
                    shell::thumbnail(file, size, move |file, pixels| teller.tell(Report::Thumbnail(file, pixels)));
                }
                Effect::Open(file) => shell::open(file),
                Effect::Reveal(files) => shell::reveal(files),
                Effect::Pull(files) => {
                    let teller = self.teller.clone();
                    shell::drag(files, teller.thread, move |taken| teller.tell(Report::Pulled(taken)));
                }
                Effect::Main(page) => self.open_main(page),
                Effect::Shoot => self.shoot_until = now + 0.5,
                Effect::Write(text) => [&self.field, &self.beside].into_iter().flatten().for_each(|f| f.write(&text)),
                Effect::Copy(view, text) => {
                    let field = if view == View::Card { &self.field } else { &self.beside };
                    field.iter().for_each(|f| f.write(&text));
                }
                Effect::Tell(message) => self.tell(&message),
                Effect::Untell(tag) => self.toasts.iter_mut().for_each(|t| t.remove(&tag)),
                Effect::Save(settings) => {
                    if let Err(error) = settings.save(&self.file) {
                        log::note(&format!("cannot remember: {error}"));
                    }
                }
                Effect::Activate => wants.active = Some(Kind::Phone),
                Effect::ActivateCard => wants.active = Some(Kind::Card),
                Effect::ActivatePopup => wants.active = Some(Kind::Popup),
                Effect::ActivateChat => wants.active = Some(Kind::Chat),
                Effect::Quit => wants.quit = true,
            }
        }
        wants
    }

    /// Keeps the picture that the iPhone shows, as large as it was sent. If the next one replaces it meanwhile, the
    /// next round tries again, and nobody sees the difference.
    fn shoot(&mut self, now: Time) {
        if now >= self.shoot_until {
            return;
        }
        self.frames.again();
        let mut shot = None;
        let whole = self.frames.picture(now, |p| {
            shot = Some(p.copy());
            Ok::<_, Error>((p.whole)())
        });
        if let (Some(pixels), Ok(true)) = (shot, whole) {
            self.shoot_until = 0.0;
            self.frames.again(); // it may be a new one that is on no monitor yet
            let teller = self.teller.clone();
            shell::keep(pixels, move |file| teller.tell(Report::Kept(file)));
        }
    }

    fn activate(&mut self, kind: Kind, now: Time) {
        if self.desk.is_none() {
            let field = match kind {
                Kind::Card => self.field.as_ref(),
                Kind::Chat => self.beside.as_ref(),
                _ => None,
            };
            match field.filter(|f| f.is_there()) {
                Some(field) => field.activate(),
                None => self.layers.activate(kind),
            }
        } else if kind == Kind::Phone {
            // On a desktop that nobody sees the keyboard stays with the person.
            self.app.focus(true, now);
        } else if kind == Kind::Chat {
            self.app.chat_focus(true, now);
        } else {
            self.app.corner_focus(true, now);
        }
    }

    /// The text field and the symbol next to the clock, which Windows draws itself.
    fn accompany(&mut self, now: Time) {
        if let Some(tip) = &mut self.tip {
            let place = self.app.tip(now);
            tip.show(place, self.app.scale());
        }
        if let Some(symbol) = &mut self.symbol {
            // Without a taskbar there is no symbol. `Event::Taskbar` says when there is one.
            let _ = symbol.show(self.app.badge(now));
        }
        let writing = self.app.writing(now);
        if self.field.is_none() && writing.is_some() {
            let field = TextField::new(self.layers.get(Kind::Card), true, View::Card);
            self.field = field.inspect_err(|e| log::note(&format!("no text field: {e}"))).ok();
        }
        if let Some(field) = &mut self.field
            && let Ok(true) = field.place(writing)
        {
            field.write(self.app.draft()); // what was written beside the phone
            if self.desk.is_none() {
                field.activate();
            }
        }
        let writing = self.app.writing_beside(now);
        if self.beside.is_none() && writing.is_some() {
            let field = TextField::new(self.layers.get(Kind::Chat), false, View::Chat);
            self.beside = field.inspect_err(|e| log::note(&format!("no text field: {e}"))).ok();
        }
        // It takes the keyboard only when somebody asks for it: at the start the keys are for the iPhone.
        if let Some(field) = &mut self.beside
            && let Ok(true) = field.place(writing)
        {
            field.write(self.app.draft());
            // The column had the keyboard before its field was there.
            if self.desk.is_none() && self.app.chat_has_keyboard() {
                field.activate();
            }
        }
    }

    fn show(&mut self, now: Time) -> Result<()> {
        let Some(graphics) = &mut self.graphics else { return Ok(()) };
        graphics.works()?;
        let (sheets, animates) = (self.app.sheets(now), self.app.animates(now));
        let sheet = |kind| sheets.iter().find(|s| s.kind == kind);
        // The phone is there even while it is drawn on the stage: it takes the touches.
        let there = KINDS.map(|kind| sheet(kind).is_some_and(|s| s.seen > 0.0 || kind == Kind::Phone));
        for kind in KINDS.into_iter().filter(|k| there[*k as usize]) {
            self.layers.show(kind, true);
        }
        self.layers.stay_on_top(self.app.scene(now).on_top)?;
        for kind in [Kind::Arrival, Kind::Card] {
            self.layers.cut(kind, sheet(kind).and_then(|s| s.area));
        }
        // What leaves with this picture must not move before it has left.
        let leaves = |kind: Kind| graphics.shows(kind) && sheet(kind).is_none_or(|s| s.seen == 0.0);
        let (later, at_once): (Vec<_>, Vec<_>) = sheets.iter().map(|s| (s.kind, s.place)).partition(|(kind, _)| leaves(*kind));
        self.layers.arrange(at_once)?;
        for kind in KINDS {
            match sheet(kind).filter(|s| s.seen > 0.0) {
                Some(sheet) => graphics.paint(self.layers.get(kind), sheet, animates, now)?,
                None => graphics.clear(kind, now)?,
            }
        }
        graphics.commit()?;
        self.layers.arrange(later)?;
        for kind in KINDS.into_iter().filter(|k| !there[*k as usize]) {
            self.layers.show(kind, false);
        }
        Ok(())
    }

    /// The graphics card was reset, got a new driver or has no memory left. Everything on it is built anew.
    fn lose(&mut self, error: &Error, now: Time) {
        log::note(&format!("graphics: {error}"));
        self.graphics = None;
        self.frames.again();
        self.try_at = now + 0.5;
    }

    /// Waits for whatever comes first. True if the writer of the pictures has rung.
    fn sleep(&mut self, now: Time) -> bool {
        if input::waits() {
            times::mark("woke", 1000);
            return false;
        }
        if self.app.scene(now).glides {
            // A window that only moves is not drawn, so the beat of the monitor has to come from somewhere else.
            let _ = unsafe { DwmFlush() };
            return false;
        }
        let animates = self.app.animates(now);
        let (bell, limit) = if self.app.hidden() { (None, 0.25) } else { self.frames.wait(now) };
        let busy: Vec<(usize, HANDLE)> = self.graphics.iter().flat_map(|g| g.busy(animates)).collect();
        let held = self.graphics.as_ref().and_then(Graphics::held);
        let mut until = now + limit;
        if !busy.is_empty() {
            until = until.min(now + PATIENCE);
        } else if animates {
            until = until.min(now + if held.is_some() { PATIENCE } else { 0.004 });
        }
        until = held.map_or(until, |t| until.min(t));
        until = self.app.next(now).map_or(until, |t| until.min(t));
        if self.graphics.is_none() {
            until = until.min(self.try_at);
        }
        let seconds = until - clock::now();
        if seconds <= 0.0 {
            times::mark("woke", 1001);
            return false;
        }
        let mut handles = vec![*self.timer];
        handles.extend(bell);
        let first = handles.len();
        handles.extend(busy.iter().map(|b| b.1));
        let woke = unsafe {
            // The timer is exact. The other limit is there in case that it fails.
            let _ = SetWaitableTimer(*self.timer, &-((seconds * 1e7) as i64).max(1), 0, None, None, false);
            MsgWaitForMultipleObjectsEx(Some(&handles), (seconds * 1000.0) as u32 + 20, QS_ALLINPUT, MWMO_INPUTAVAILABLE)
        };
        let index = woke.0.wrapping_sub(WAIT_OBJECT_0.0) as usize;
        times::mark("woke", index as u64 + if index >= first { 100 } else { 0 });
        if let Some((surface, _)) = index.checked_sub(first).and_then(|i| busy.get(i))
            && let Some(graphics) = &mut self.graphics
        {
            graphics.taken(*surface);
        }
        bell.is_some() && index == 1
    }
}
