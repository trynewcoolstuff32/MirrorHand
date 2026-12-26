// SPDX-License-Identifier: FSL-1.1-MIT
//! From the messages of Windows to events in the words of the app. The window procedures only take notes: Windows may
//! call them in the middle of anything, so the loop does the work afterwards.

use std::cell::{Cell, RefCell};

use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows::Win32::Graphics::Gdi::ClientToScreen;
use windows::Win32::UI::Controls::WM_MOUSELEAVE;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetKeyState, MAPVK_VK_TO_CHAR, MAPVK_VK_TO_VSC_EX, MAPVK_VSC_TO_VK, MapVirtualKeyW, ReleaseCapture, SetCapture, TME_LEAVE, TRACKMOUSEEVENT,
    TrackMouseEvent, VK_CONTROL, VK_ESCAPE, VK_F4, VK_MENU, VK_SHIFT,
};
use windows::Win32::UI::Input::Pointer::GetPointerType;
use windows::Win32::UI::Input::{GetCurrentInputMessageSource, IMDT_TOUCHPAD, INPUT_MESSAGE_SOURCE};
use windows::Win32::UI::Shell::{NIN_SELECT, NINF_KEY};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::w;

use crate::app::{Contact, Wheel};
use crate::content::Content;
use crate::control::Phase;
use crate::geometry::{Point, point, rect};
use crate::keys::Key;
use crate::log;
use crate::place::Monitor;

/// What is held down while the mouse moves.
const MK_LBUTTON: u32 = 0x01;
const MK_RBUTTON: u32 = 0x02;
const MK_SHIFT: u32 = 0x04;
const MK_CONTROL: u32 = 0x08;
const MK_MBUTTON: u32 = 0x10;

/// What a mouse, a pen or a finger does. Places in pixels of the desktop.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Hand {
    Contact(Contact, Phase, Point),
    Cancel(Contact),
    Hover(Option<Point>),
    Wheel {
        at: Point,
        notches: f32,
        wheel: Wheel,
        /// From a touchpad.
        fine: bool,
    },
}

#[derive(Clone, Debug, PartialEq)]
pub enum Event {
    /// On the phone, its bar or its menu.
    Phone(Hand),
    /// On the card above the clock, or on the menu of the symbol beside it.
    Corner(Hand),
    /// On the card for what has come from the iPhone.
    Arrival(Hand),
    /// A key for the card, by its number in Windows, and whether Shift is down.
    CornerKey(u16, bool),
    CornerFocus(bool),
    /// Files are held over the phone at this place, or no longer.
    Drag(Option<Point>),
    /// They were let go there.
    Drop(Content, Point),
    /// The symbol next to the clock was clicked, or its menu is wanted.
    Symbol(Point),
    SymbolMenu(Point),
    /// The taskbar has started anew and knows no symbols.
    Taskbar,
    /// All of the text in the field of the card, and how many lines it takes there.
    Typed(String, u32),
    /// On the column with the conversation beside the phone, and its field and keys.
    Chat(Hand),
    TypedBeside(String, u32),
    /// The key, and whether Ctrl is held with it.
    ChatKey(u16, bool),
    ChatFocus(bool),
    /// Enter in one of the fields.
    Submit,
    Key(Key),
    /// A character in UTF-16, and whether it is an accent that waits for its letter.
    Character(u16, bool),
    Focus(bool),
    Hotkey,
    /// By its button in the taskbar, or because the program was started once more.
    Show,
    Hide,
    /// Windows has done it already, for example to show the desktop.
    Minimized(bool),
    Close,
    /// Monitors, colours or something else that Windows decides.
    Environment,
    Woke,
    /// For tests: the graphics card is lost, in the step with this number.
    Lose(usize),
    /// For tests: the desktop that nobody sees is another one now.
    Desk(Monitor),
}

thread_local! {
    static NOTES: RefCell<Vec<Event>> = const { RefCell::new(Vec::new()) };
    static CURSOR: Cell<HCURSOR> = const { Cell::new(HCURSOR(std::ptr::null_mut())) };
    /// The window the mouse was over last.
    static UNDER: Cell<HWND> = const { Cell::new(HWND(std::ptr::null_mut())) };
    /// The next right Alt key is AltGr.
    static ALTGR: Cell<bool> = const { Cell::new(false) };
    static MINIMIZED: Cell<bool> = const { Cell::new(false) };
}

pub(super) fn note(event: Event) {
    NOTES.with_borrow_mut(|n| n.push(event));
}

/// `Event::Phone`, `Event::Corner` or `Event::Arrival`: whose window the hand is on.
type Whose = fn(Hand) -> Event;

/// Everything that has happened since the last call.
pub fn take() -> Vec<Event> {
    NOTES.take()
}

pub fn waits() -> bool {
    NOTES.with_borrow(|n| !n.is_empty())
}

pub fn set_cursor(cursor: HCURSOR) {
    if CURSOR.replace(cursor) != cursor {
        unsafe { SetCursor(Some(cursor)) };
    }
}

/// A message to the running window: somebody started the program again.
pub fn show_message() -> u32 {
    unsafe { RegisterWindowMessageW(w!("MirrorHand.Show")) }
}

/// A message for tests of the program that was not built for people.
fn lose_message() -> u32 {
    unsafe { RegisterWindowMessageW(w!("MirrorHand.Lose")) }
}

/// The same: width and height, then place from the left and scaling in per cent.
fn desk_message() -> u32 {
    unsafe { RegisterWindowMessageW(w!("MirrorHand.Desk")) }
}

fn desk(w: WPARAM, l: LPARAM) -> Monitor {
    let number = |bits: usize| (bits & 0xFFFF) as f32;
    let area = rect(number(l.0 as usize), 0.0, number(w.0), number(w.0 >> 16));
    Monitor { bounds: area, work: area, scale: number(l.0 as usize >> 16) / 100.0 }
}

/// The window with the iPhone. It has the keyboard.
pub unsafe extern "system" fn phone(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let done = match message {
        // The first click both brings the window to the front and counts for the iPhone.
        WM_MOUSEACTIVATE => Some(MA_ACTIVATE as isize),
        WM_POINTERACTIVATE => Some(PA_ACTIVATE as isize),
        _ => hands(window, message, w, l, Event::Phone).or_else(|| keyboard(message, w, l)).or_else(|| state(message, w, l)),
    };
    done.map_or_else(|| unsafe { DefWindowProcW(window, message, w, l) }, LRESULT)
}

/// The windows around it.
pub unsafe extern "system" fn part(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    aside(window, message, w, l, Event::Phone)
}

/// The column beside the phone. Like the card it takes the keyboard.
pub unsafe extern "system" fn chat(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let done = match message {
        WM_MOUSEACTIVATE => Some(MA_ACTIVATE as isize),
        WM_POINTERACTIVATE => Some(PA_ACTIVATE as isize),
        WM_DPICHANGED => Some(0),
        WM_ACTIVATE => {
            // Its text field is a window that it owns: the keyboard may go there without leaving the column.
            let other = HWND(std::ptr::with_exposed_provenance_mut(l.0 as usize));
            let active = w.0 as u32 & 0xFFFF != WA_INACTIVE;
            if active || other.is_invalid() || unsafe { GetWindow(other, GW_OWNER) }.ok() != Some(window) {
                note(Event::ChatFocus(active));
            }
            None
        }
        WM_KEYDOWN => {
            let held = |key: u16| unsafe { GetKeyState(key.into()) } < 0;
            note(Event::ChatKey(w.0 as u16, held(VK_CONTROL.0) && !held(VK_MENU.0)));
            Some(0)
        }
        // Alt+F4 does what Esc does: the program goes on.
        WM_CLOSE => {
            note(Event::ChatKey(VK_ESCAPE.0, false));
            Some(0)
        }
        _ => hands(window, message, w, l, Event::Chat),
    };
    done.map_or_else(|| unsafe { DefWindowProcW(window, message, w, l) }, LRESULT)
}

/// The same for the text field of the column, seen from there.
pub(super) fn field_beside_activates(field: HWND, w: WPARAM, l: LPARAM) {
    let other = HWND(std::ptr::with_exposed_provenance_mut(l.0 as usize));
    let active = w.0 as u32 & 0xFFFF != WA_INACTIVE;
    if active || other.is_invalid() || unsafe { GetWindow(field, GW_OWNER) }.ok() != Some(other) {
        note(Event::ChatFocus(active));
    }
}

/// The card for what has come from the iPhone. It appears while people do something else.
pub unsafe extern "system" fn arrival(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    aside(window, message, w, l, Event::Arrival)
}

/// A window that leaves the keyboard where it is.
fn aside(window: HWND, message: u32, w: WPARAM, l: LPARAM, whose: Whose) -> LRESULT {
    let done = match message {
        WM_MOUSEACTIVATE => Some(MA_NOACTIVATE as isize),
        WM_POINTERACTIVATE => Some(PA_NOACTIVATE as isize),
        // Otherwise Windows would change the size on another monitor. The app does that itself.
        WM_DPICHANGED => Some(0),
        // The Task Manager, `taskkill` and installers ask any window of a program. By itself Windows would destroy this
        // one and all that belong to it, and the program would go on without windows.
        WM_CLOSE => {
            note(Event::Close);
            Some(0)
        }
        _ => hands(window, message, w, l, whose),
    };
    done.map_or_else(|| unsafe { DefWindowProcW(window, message, w, l) }, LRESULT)
}

/// The card above the clock and the menu of the symbol. Unlike the bar they take the keyboard.
pub unsafe extern "system" fn corner(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let done = match message {
        WM_MOUSEACTIVATE => Some(MA_ACTIVATE as isize),
        WM_POINTERACTIVATE => Some(PA_ACTIVATE as isize),
        WM_DPICHANGED => Some(0),
        WM_ACTIVATE => {
            corner_activates(window, w, l);
            None
        }
        WM_KEYDOWN => {
            corner_key(w.0 as u16);
            Some(0)
        }
        // Alt+F4 does what Esc does: the program goes on.
        WM_CLOSE => {
            corner_key(VK_ESCAPE.0);
            Some(0)
        }
        SYMBOL => {
            symbol(w, l);
            Some(0)
        }
        _ if message == taskbar_message() => {
            note(Event::Taskbar);
            Some(0)
        }
        _ => hands(window, message, w, l, Event::Corner),
    };
    done.map_or_else(|| unsafe { DefWindowProcW(window, message, w, l) }, LRESULT)
}

pub(super) fn corner_key(key: u16) {
    note(Event::CornerKey(key, unsafe { GetKeyState(VK_SHIFT.0.into()) } < 0));
}

/// The windows in the corner belong together: the keyboard may go from one to the other without leaving them.
pub(super) fn corner_activates(window: HWND, w: WPARAM, l: LPARAM) {
    let floor = |window: HWND| unsafe { GetAncestor(window, GA_ROOTOWNER) };
    let other = HWND(std::ptr::with_exposed_provenance_mut(l.0 as usize));
    let active = w.0 as u32 & 0xFFFF != WA_INACTIVE;
    if active || other.is_invalid() || floor(other) != floor(window) {
        note(Event::CornerFocus(active));
    }
}

/// The symbol next to the clock tells the card what happens to it.
pub(super) const SYMBOL: u32 = WM_APP + 1;
/// Chosen with the keyboard.
const NIN_KEYSELECT: u32 = NIN_SELECT | NINF_KEY;

fn symbol(w: WPARAM, l: LPARAM) {
    let at = place(LPARAM(w.0 as isize));
    match l.0 as u32 & 0xFFFF {
        NIN_SELECT | NIN_KEYSELECT => note(Event::Symbol(at)),
        WM_CONTEXTMENU => note(Event::SymbolMenu(at)),
        _ => {}
    }
}

/// What Windows says to all windows when the taskbar has started anew.
fn taskbar_message() -> u32 {
    unsafe { RegisterWindowMessageW(w!("TaskbarCreated")) }
}

fn hands(window: HWND, message: u32, w: WPARAM, l: LPARAM, whose: Whose) -> Option<isize> {
    if message == WM_SETCURSOR {
        unsafe { SetCursor(Some(CURSOR.get())) };
        return Some(1);
    }
    mouse(window, message, w, l, whose).or_else(|| touch(message, w, l, whose))
}

/// The middle of the pixel that a message names.
fn place(l: LPARAM) -> Point {
    let number = |bits: isize| f32::from(bits as u16 as i16) + 0.5;
    point(number(l.0), number(l.0 >> 16))
}

fn mouse(window: HWND, message: u32, w: WPARAM, l: LPARAM, whose: Whose) -> Option<isize> {
    let press = |contact, phase| {
        note(whose(Hand::Contact(contact, phase, on_desktop(window, l))));
        let others = w.0 as u32 & (MK_LBUTTON | MK_RBUTTON | MK_MBUTTON);
        unsafe {
            if phase == Phase::Down {
                SetCapture(window);
            } else if others == 0 {
                let _ = ReleaseCapture();
            }
        }
    };
    match message {
        WM_MOUSEMOVE => moved(window, w, on_desktop(window, l), whose),
        WM_LBUTTONDOWN => press(Contact::Left, Phase::Down),
        WM_RBUTTONDOWN => press(Contact::Right, Phase::Down),
        WM_MBUTTONDOWN => press(Contact::Middle, Phase::Down),
        WM_LBUTTONUP => press(Contact::Left, Phase::Up),
        WM_RBUTTONUP => press(Contact::Right, Phase::Up),
        WM_MBUTTONUP => press(Contact::Middle, Phase::Up),
        WM_CAPTURECHANGED if l.0 != window.0 as isize => {
            [Contact::Left, Contact::Right, Contact::Middle].into_iter().for_each(|c| note(whose(Hand::Cancel(c))));
        }
        WM_MOUSELEAVE if UNDER.get() == window => {
            UNDER.take();
            note(whose(Hand::Hover(None)));
        }
        WM_MOUSEWHEEL | WM_MOUSEHWHEEL => wheel(message, w, l, whose),
        _ => return None,
    }
    Some(0)
}

fn on_desktop(window: HWND, l: LPARAM) -> Point {
    let mut corner = POINT::default();
    let _ = unsafe { ClientToScreen(window, &mut corner) };
    place(l) + point(corner.x as f32, corner.y as f32)
}

fn moved(window: HWND, w: WPARAM, at: Point, whose: Whose) {
    if UNDER.replace(window) != window {
        let mut leave = TRACKMOUSEEVENT { cbSize: size_of::<TRACKMOUSEEVENT>() as u32, dwFlags: TME_LEAVE, hwndTrack: window, dwHoverTime: 0 };
        let _ = unsafe { TrackMouseEvent(&mut leave) };
    }
    for (button, contact) in [(MK_LBUTTON, Contact::Left), (MK_RBUTTON, Contact::Right), (MK_MBUTTON, Contact::Middle)] {
        if w.0 as u32 & button != 0 {
            note(whose(Hand::Contact(contact, Phase::Move, at)));
        }
    }
    note(whose(Hand::Hover(Some(at))));
}

fn wheel(message: u32, w: WPARAM, l: LPARAM, whose: Whose) {
    /// Wheels with a high resolution report less than this at a time.
    const NOTCH: f32 = 120.0;
    let (turned, held) = ((w.0 >> 16) as u16 as i16, w.0 as u32);
    let notches = f32::from(turned) / NOTCH;
    let mut source = INPUT_MESSAGE_SOURCE::default();
    let touchpad = unsafe { GetCurrentInputMessageSource(&mut source) }.is_ok() && source.deviceType == IMDT_TOUCHPAD;
    let (wheel, notches) = match message {
        WM_MOUSEHWHEEL => (Wheel::Sideways, notches),
        // Windows reports two fingers that spread on the touchpad as the wheel with Ctrl.
        _ if held & MK_CONTROL != 0 => (Wheel::Pinch, notches),
        // As everywhere in Windows: with Shift, down is to the right.
        _ if held & MK_SHIFT != 0 => (Wheel::Sideways, -notches),
        _ => (Wheel::Upright, notches),
    };
    note(whose(Hand::Wheel { at: place(l), notches, wheel, fine: touchpad }));
}

/// Fingers and pens on the screen of the PC. These messages never go on to Windows, or it would send them again as a
/// mouse, wait whether a tap becomes a long press, and take swipes for itself.
fn touch(message: u32, w: WPARAM, l: LPARAM, whose: Whose) -> Option<isize> {
    let has = |flag: u32| (w.0 >> 16) as u32 & flag != 0;
    let at = place(l);
    let contact = || {
        let id = w.0 as u32 & 0xFFFF;
        let mut kind = POINTER_INPUT_TYPE::default();
        let pen = unsafe { GetPointerType(id, &mut kind) }.is_ok() && kind == PT_PEN;
        if pen { Contact::Pen } else { Contact::Touch(id) }
    };
    note(whose(match message {
        WM_POINTERDOWN => Hand::Contact(contact(), Phase::Down, at),
        WM_POINTERUPDATE if has(POINTER_MESSAGE_FLAG_INCONTACT) => Hand::Contact(contact(), Phase::Move, at),
        WM_POINTERUPDATE => Hand::Hover(Some(at)), // a pen above the glass
        WM_POINTERUP if has(POINTER_MESSAGE_FLAG_CANCELED) => Hand::Cancel(contact()),
        WM_POINTERUP => Hand::Contact(contact(), Phase::Up, at),
        WM_POINTERCAPTURECHANGED => Hand::Cancel(contact()),
        WM_POINTERLEAVE => Hand::Hover(None),
        _ => return None,
    }));
    Some(0)
}

fn keyboard(message: u32, w: WPARAM, l: LPARAM) -> Option<isize> {
    match message {
        WM_SYSKEYDOWN if w.0 == usize::from(VK_F4.0) => return None, // Alt+F4 closes the window, as everywhere
        WM_KEYDOWN | WM_SYSKEYDOWN => key(w, l, true),
        WM_KEYUP | WM_SYSKEYUP => key(w, l, false),
        WM_CHAR | WM_SYSCHAR => note(Event::Character(w.0 as u16, false)),
        WM_DEADCHAR | WM_SYSDEADCHAR => note(Event::Character(w.0 as u16, true)),
        _ => return None,
    }
    Some(0)
}

const EXTENDED: isize = 1 << 24;
const HELD_ALREADY: isize = 1 << 30;

fn key(w: WPARAM, l: LPARAM, down: bool) {
    // Esc and Ctrl+K give the keyboard back from the text field of the chat. Held a moment longer, they repeat here, and
    // that is neither for the iPhone nor a wish to open the chat again. The iPhone repeats held keys by itself.
    if down && l.0 & HELD_ALREADY != 0 && [VK_ESCAPE.0, u16::from(b'K')].contains(&(w.0 as u16)) {
        return;
    }
    let code = w.0 as u16;
    let extended = l.0 & EXTENDED != 0;
    if code == VK_CONTROL.0 && !extended && altgr_follows() {
        ALTGR.set(true);
        return;
    }
    let mut scan = (l.0 >> 16) as u16 & 0xFF | u16::from(extended) << 8;
    if scan == 0 {
        // A program that types only said which key it means, not where it lies.
        let place = unsafe { MapVirtualKeyW(code.into(), MAPVK_VK_TO_VSC_EX) };
        scan = place as u16 & 0xFF | u16::from(place >> 8 == 0xE0) << 8;
    }
    let altgr = code == VK_MENU.0 && extended && ALTGR.take();
    note(Event::Key(Key { scan, code, down, altgr }));
}

/// On keyboards with AltGr Windows reports this key as Ctrl and right Alt in the same moment. Nobody pressed that Ctrl.
fn altgr_follows() -> bool {
    let mut next = MSG::default();
    unsafe {
        let waits = PeekMessageW(&mut next, None, WM_KEYFIRST, WM_KEYLAST, PM_NOREMOVE).as_bool();
        waits && next.wParam.0 == usize::from(VK_MENU.0) && next.lParam.0 & EXTENDED != 0 && next.time == GetMessageTime() as u32
    }
}

/// Whether the key left of the 1 types «`» in the layout that is on now.
pub fn accent_left_of_one() -> bool {
    const LEFT_OF_ONE: u32 = 0x29;
    unsafe { MapVirtualKeyW(MapVirtualKeyW(LEFT_OF_ONE, MAPVK_VSC_TO_VK), MAPVK_VK_TO_CHAR) == u32::from(b'`') }
}

fn state(message: u32, w: WPARAM, l: LPARAM) -> Option<isize> {
    let detail = w.0 as u32;
    if message == WM_SIZE {
        let minimized = detail == SIZE_MINIMIZED;
        if MINIMIZED.replace(minimized) != minimized {
            note(Event::Minimized(minimized));
        }
        return None;
    }
    note(match message {
        // Windows shuts down, signs the person out, or an installer needs the files of this program. Nobody waits until
        // the main loop has ended.
        WM_ENDSESSION if w.0 != 0 => {
            log::close("asked by Windows, ");
            Event::Close
        }
        // Without its window nobody could reach the program any more.
        WM_DESTROY => Event::Close,
        WM_SETFOCUS => Event::Focus(true),
        WM_KILLFOCUS => Event::Focus(false),
        WM_HOTKEY => Event::Hotkey,
        WM_CLOSE => Event::Close,
        // Alt alone would wait for a menu that does not exist, and the next key would go nowhere.
        WM_SYSCOMMAND if detail & 0xFFF0 == SC_KEYMENU => return Some(0),
        WM_SYSCOMMAND if detail & 0xFFF0 == SC_MINIMIZE => Event::Hide,
        WM_SYSCOMMAND if detail & 0xFFF0 == SC_RESTORE => Event::Show,
        WM_DISPLAYCHANGE | WM_SETTINGCHANGE | WM_SYSCOLORCHANGE | WM_DPICHANGED => Event::Environment,
        WM_POWERBROADCAST if [PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND].contains(&detail) => Event::Woke,
        _ if message == show_message() => Event::Show,
        _ if cfg!(debug_assertions) && message == lose_message() => Event::Lose(w.0),
        _ if cfg!(debug_assertions) && message == desk_message() => Event::Desk(desk(w, l)),
        _ => return None,
    });
    Some(0)
}

#[cfg(test)]
mod tests {
    use windows::Win32::Foundation::HINSTANCE;
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::System::SystemInformation::GetTickCount;
    use windows::core::PCWSTR;

    use super::*;
    use crate::window::layers;

    /// A real window that nobody sees, 300 pixels from the left and 400 from the top.
    struct Window(HWND);

    impl Window {
        fn new(class: PCWSTR, procedure: layers::Procedure) -> Window {
            unsafe {
                let instance: HINSTANCE = GetModuleHandleW(None).unwrap().into();
                layers::register(instance, class, procedure);
                let window = CreateWindowExW(Default::default(), class, None, WS_POPUP, 300, 400, 200, 100, None, None, Some(instance), None).unwrap();
                take();
                Window(window)
            }
        }

        fn phone() -> Window {
            Window::new(w!("MirrorHandTestPhone"), phone)
        }

        fn sends(&self, message: u32, w: u32, l: isize) -> isize {
            unsafe { SendMessageW(self.0, message, Some(WPARAM(w as usize)), Some(LPARAM(l))) }.0
        }

        /// What the app hears of a message.
        fn hears(&self, message: u32, w: u32, l: isize) -> Vec<Event> {
            self.sends(message, w, l);
            take()
        }

        /// Messages that have to come out of the queue one after the other.
        fn posts(&self, messages: &[(u32, u16, isize)]) -> Vec<Event> {
            unsafe {
                for (message, w, l) in messages {
                    PostMessageW(Some(self.0), *message, WPARAM(usize::from(*w)), LPARAM(*l)).unwrap();
                }
                let mut next = MSG::default();
                while PeekMessageW(&mut next, Some(self.0), 0, 0, PM_REMOVE).as_bool() {
                    DispatchMessageW(&next);
                }
            }
            take()
        }
    }

    impl Drop for Window {
        fn drop(&mut self) {
            unsafe { DestroyWindow(self.0).unwrap() };
        }
    }

    fn at(x: i16, y: i16) -> isize {
        (u32::from(y as u16) << 16 | u32::from(x as u16)) as i32 as isize
    }

    #[test]
    fn a_mouse_presses_drags_and_lets_go_in_places_of_the_desktop() {
        let window = Window::phone();
        let place = point(310.5, 420.5);
        assert_eq!(window.hears(WM_MOUSEMOVE, 0, at(10, 20)), [Event::Phone(Hand::Hover(Some(place)))]);
        assert_eq!(window.hears(WM_LBUTTONDOWN, MK_LBUTTON, at(10, 20)), [Event::Phone(Hand::Contact(Contact::Left, Phase::Down, place))]);
        let outside = point(295.5, 399.5);
        let moved = [Event::Phone(Hand::Contact(Contact::Left, Phase::Move, outside)), Event::Phone(Hand::Hover(Some(outside)))];
        assert_eq!(window.hears(WM_MOUSEMOVE, MK_LBUTTON, at(-5, -1)), moved, "to the left of the window the numbers are negative");
        // The window that lets the mouse go hears of it itself, and that is nothing new.
        assert_eq!(window.hears(WM_LBUTTONUP, 0, at(10, 20))[0], Event::Phone(Hand::Contact(Contact::Left, Phase::Up, place)));
        assert_eq!(window.hears(WM_RBUTTONDOWN, MK_RBUTTON, at(0, 0)).len(), 1);
        let cancelled = [Contact::Left, Contact::Right, Contact::Middle].map(|c| Event::Phone(Hand::Cancel(c)));
        assert_eq!(window.hears(WM_CAPTURECHANGED, 0, 0), cancelled, "another program has taken the mouse");
        assert!(window.hears(WM_CAPTURECHANGED, 0, window.0.0 as isize).is_empty());
        assert_eq!(window.hears(WM_MOUSELEAVE, 0, 0), [Event::Phone(Hand::Hover(None))]);
        assert!(window.hears(WM_MOUSELEAVE, 0, 0).is_empty(), "it has left already");
    }

    #[test]
    fn wheels_and_touchpads_are_told_apart() {
        let window = Window::phone();
        let wheel = |message, turned: i16, held| match window.hears(message, u32::from(turned as u16) << 16 | held, at(700, 800))[..] {
            [Event::Phone(Hand::Wheel { at, notches, wheel, fine })] if at == point(700.5, 800.5) => (notches, wheel, fine),
            ref other => panic!("{other:?}"),
        };
        assert_eq!(wheel(WM_MOUSEWHEEL, 120, 0), (1.0, Wheel::Upright, false));
        assert_eq!(wheel(WM_MOUSEWHEEL, -30, 0), (-0.25, Wheel::Upright, false), "a part of a step, but no touchpad");
        assert_eq!(wheel(WM_MOUSEHWHEEL, -240, 0), (-2.0, Wheel::Sideways, false));
        assert_eq!(wheel(WM_MOUSEWHEEL, 12, MK_CONTROL), (0.1, Wheel::Pinch, false));
        assert_eq!(wheel(WM_MOUSEWHEEL, 1, 0), (1.0 / 120.0, Wheel::Upright, false), "the smallest part there is");
    }

    #[test]
    fn with_shift_the_wheel_goes_sideways() {
        let window = Window::phone();
        let wheel = |message, turned: i16, held| match window.hears(message, u32::from(turned as u16) << 16 | held, at(700, 800))[..] {
            [Event::Phone(Hand::Wheel { notches, wheel, .. })] => (notches, wheel),
            ref other => panic!("{other:?}"),
        };
        assert_eq!(wheel(WM_MOUSEWHEEL, -120, MK_SHIFT), (1.0, Wheel::Sideways), "down is to the right, as everywhere in Windows");
        assert_eq!(wheel(WM_MOUSEWHEEL, 30, MK_SHIFT), (-0.25, Wheel::Sideways));
        assert_eq!(wheel(WM_MOUSEHWHEEL, 120, MK_SHIFT), (1.0, Wheel::Sideways), "is sideways already");
        assert_eq!(wheel(WM_MOUSEWHEEL, 120, MK_SHIFT | MK_CONTROL), (1.0, Wheel::Pinch));
        assert_eq!(wheel(WM_MOUSEWHEEL, i16::MIN, MK_SHIFT).1, Wheel::Sideways);
    }

    #[test]
    fn fingers_arrive_as_they_are_and_never_reach_windows() {
        const IN_CONTACT: u32 = POINTER_MESSAGE_FLAG_INCONTACT << 16;
        let window = Window::phone();
        let (finger, place) = (Contact::Touch(7), point(650.5, 480.5));
        for (message, flags, heard) in [
            (WM_POINTERDOWN, IN_CONTACT, Event::Phone(Hand::Contact(finger, Phase::Down, place))),
            (WM_POINTERUPDATE, IN_CONTACT, Event::Phone(Hand::Contact(finger, Phase::Move, place))),
            (WM_POINTERUPDATE, 0, Event::Phone(Hand::Hover(Some(place)))),
            (WM_POINTERUP, 0, Event::Phone(Hand::Contact(finger, Phase::Up, place))),
            (WM_POINTERUP, POINTER_MESSAGE_FLAG_CANCELED << 16, Event::Phone(Hand::Cancel(finger))),
            (WM_POINTERCAPTURECHANGED, 0, Event::Phone(Hand::Cancel(finger))),
            (WM_POINTERLEAVE, 0, Event::Phone(Hand::Hover(None))),
        ] {
            // 0 tells Windows that the message is dealt with, so that no mouse is made of it.
            assert_eq!(window.sends(message, 7 | flags, at(650, 480)), 0);
            assert_eq!(take(), [heard]);
        }
    }

    #[test]
    fn the_first_touch_brings_the_window_to_the_front_and_counts() {
        let window = Window::phone();
        assert_eq!(window.sends(WM_MOUSEACTIVATE, 0, 0), MA_ACTIVATE as isize);
        assert_eq!(window.sends(WM_POINTERACTIVATE, 0, 0), PA_ACTIVATE as isize);
        let bar = Window::new(w!("MirrorHandTestPart"), part);
        assert_eq!(bar.sends(WM_MOUSEACTIVATE, 0, 0), MA_NOACTIVATE as isize, "the bar leaves the keyboard where it is");
        assert_eq!(bar.sends(WM_POINTERACTIVATE, 0, 0), PA_NOACTIVATE as isize);
        assert_eq!(bar.hears(WM_KEYDOWN, 0x41, 0x1E << 16), []);
        let card = Window::new(w!("MirrorHandTestArrival"), arrival);
        assert_eq!(card.sends(WM_MOUSEACTIVATE, 0, 0), MA_NOACTIVATE as isize, "nor does what has arrived");
        assert_eq!(card.hears(WM_MOUSEMOVE, 0, at(0, 0)), [Event::Arrival(Hand::Hover(Some(point(300.5, 400.5))))]);
    }

    fn typed(scan: u16, code: u16, down: bool) -> Event {
        Event::Key(Key { scan, code, down, altgr: false })
    }

    #[test]
    fn keys_keep_their_place_on_the_keyboard() {
        let window = Window::phone();
        assert_eq!(window.hears(WM_KEYDOWN, 0x41, 0x1E << 16), [typed(0x1E, 0x41, true)]);
        assert_eq!(window.hears(WM_KEYUP, 0x41, 0x1E << 16), [typed(0x1E, 0x41, false)]);
        assert_eq!(window.hears(WM_KEYDOWN, 0x26, 0x48 << 16 | EXTENDED), [typed(0x148, 0x26, true)], "the arrow, not the 8 beside it");
        let [Event::Key(key)] = window.hears(WM_KEYDOWN, 0x26, 0)[..] else { panic!() };
        assert_eq!(key.scan & 0xFF, 0x48, "a program that types gives no place");
        assert_eq!(window.hears(WM_CHAR, 0xE4, 0), [Event::Character(0xE4, false)]);
        assert_eq!(window.hears(WM_DEADCHAR, 0x5E, 0), [Event::Character(0x5E, true)]);
        // Esc held down in the text field of the chat repeats here once the keyboard is back.
        assert_eq!(window.hears(WM_KEYDOWN, VK_ESCAPE.0.into(), 0x01 << 16 | HELD_ALREADY), []);
    }

    #[test]
    fn altgr_is_one_key_and_ctrl_with_alt_are_two() {
        let window = Window::phone();
        let ctrl = (WM_KEYDOWN, VK_CONTROL.0, 0x1D << 16);
        let right_alt = (WM_KEYDOWN, VK_MENU.0, 0x38 << 16 | EXTENDED);
        // Both in the same tick of the clock, as Windows reports them.
        let start = unsafe { GetTickCount() };
        while unsafe { GetTickCount() } == start {}
        assert_eq!(window.posts(&[ctrl, right_alt]), [Event::Key(Key { scan: 0x138, code: VK_MENU.0, down: true, altgr: true })]);
        assert_eq!(window.posts(&[ctrl]), [typed(0x1D, VK_CONTROL.0, true)]);
        assert_eq!(window.posts(&[right_alt]), [typed(0x138, VK_MENU.0, true)]);
    }

    #[test]
    fn windows_tells_about_focus_size_sleep_and_the_end() {
        let window = Window::phone();
        for (message, w, heard) in [
            (WM_SETFOCUS, 0, vec![Event::Focus(true)]),
            (WM_KILLFOCUS, 0, vec![Event::Focus(false)]),
            (WM_HOTKEY, 1, vec![Event::Hotkey]),
            (WM_CLOSE, 0, vec![Event::Close]),
            (WM_SYSCOMMAND, SC_MINIMIZE, vec![Event::Hide]),
            (WM_SYSCOMMAND, SC_RESTORE | 2, vec![Event::Show]), // the last four bits are for Windows itself
            (WM_SYSCOMMAND, SC_CLOSE, vec![Event::Close]),
            (WM_SYSCOMMAND, SC_KEYMENU, vec![]),
            (WM_SIZE, SIZE_RESTORED, vec![]),
            (WM_SIZE, SIZE_MINIMIZED, vec![Event::Minimized(true)]),
            (WM_SIZE, SIZE_MINIMIZED, vec![]),
            (WM_SIZE, SIZE_RESTORED, vec![Event::Minimized(false)]),
            (WM_DISPLAYCHANGE, 32, vec![Event::Environment]),
            (WM_SETTINGCHANGE, 0, vec![Event::Environment]),
            (WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC, vec![Event::Woke]),
            (WM_POWERBROADCAST, PBT_APMSUSPEND, vec![]),
            (show_message(), 0, vec![Event::Show]),
        ] {
            assert_eq!(window.hears(message, w, 0), heard, "message {message:#x} with {w:#x}");
        }
        // Windows makes SC_CLOSE of Alt+F4, but only for the window that has the keyboard, and here nobody may take that.
        assert_eq!(keyboard(WM_SYSKEYDOWN, WPARAM(VK_F4.0.into()), LPARAM(0)), None);
        drop(window);
        assert_eq!(take(), [Event::Close], "a program without its window ends");
    }

    #[test]
    fn a_window_around_the_phone_closes_the_program_and_not_itself() {
        for (class, procedure) in [(w!("MirrorHandTestPart"), part as layers::Procedure), (w!("MirrorHandTestArrival"), arrival)] {
            let window = Window::new(class, procedure);
            assert_eq!(window.hears(WM_CLOSE, 0, 0), [Event::Close]);
            assert_eq!(window.hears(WM_SYSCOMMAND, SC_CLOSE, 0), [Event::Close], "it is still there");
        }
    }

    #[test]
    fn the_card_hears_of_its_symbol_its_keys_and_who_has_the_keyboard() {
        let window = Window::new(w!("MirrorHandTestCorner"), corner);
        let clock = 2140 << 16 | 3700;
        for (what, event) in [(NIN_SELECT, Event::Symbol as fn(Point) -> Event), (NIN_KEYSELECT, Event::Symbol), (WM_CONTEXTMENU, Event::SymbolMenu)] {
            assert_eq!(window.hears(SYMBOL, clock, what as isize), [event(point(3700.5, 2140.5))]);
        }
        assert!(window.hears(SYMBOL, clock, WM_MOUSEMOVE as isize).is_empty());
        assert_eq!(window.hears(taskbar_message(), 0, 0), [Event::Taskbar]);
        assert_eq!(window.hears(WM_KEYDOWN, VK_ESCAPE.0.into(), 0), [Event::CornerKey(VK_ESCAPE.0, false)]);
        assert_eq!(window.hears(WM_CLOSE, 0, 0), [Event::CornerKey(VK_ESCAPE.0, false)]);
        let pressed = Event::Corner(Hand::Contact(Contact::Left, Phase::Down, point(305.5, 405.5)));
        assert_eq!(window.hears(WM_LBUTTONDOWN, MK_LBUTTON, at(5, 5)), [pressed]);
        window.hears(WM_LBUTTONUP, 0, at(5, 5));
        assert_eq!(window.sends(WM_MOUSEACTIVATE, 0, 0), MA_ACTIVATE as isize);
        // To the text field, which belongs to it, and to another program.
        let make = |owner| unsafe { CreateWindowExW(Default::default(), w!("Static"), None, WS_POPUP, 0, 0, 9, 9, owner, None, None, None) }.unwrap();
        let (field, other) = (make(Some(window.0)), make(None));
        assert!(window.hears(WM_ACTIVATE, WA_INACTIVE, field.0 as isize).is_empty());
        assert_eq!(window.hears(WM_ACTIVATE, WA_INACTIVE, other.0 as isize), [Event::CornerFocus(false)]);
        assert_eq!(window.hears(WM_ACTIVATE, WA_INACTIVE, 0), [Event::CornerFocus(false)]);
        // Windows gives it the keyboard then, and says so once more.
        assert_eq!(window.hears(WM_ACTIVATE, WA_ACTIVE, 0)[0], Event::CornerFocus(true));
        unsafe { DestroyWindow(other).unwrap() };
    }
}
