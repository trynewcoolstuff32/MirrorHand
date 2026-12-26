// SPDX-License-Identifier: FSL-1.1-MIT
//! The windows, their place in front of each other, and what Windows may not do with them.

use windows::Win32::Foundation::{HANDLE, HINSTANCE, HWND, RECT};
use windows::Win32::Graphics::Dwm::{DWMWA_TRANSITIONS_FORCEDISABLED, DWMWA_USE_HOSTBACKDROPBRUSH, DWMWINDOWATTRIBUTE, DwmSetWindowAttribute};
use windows::Win32::Graphics::Gdi::{CreateRectRgn, SetWindowRgn};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::Controls::{FEEDBACK_TYPE, SetWindowFeedbackSetting};
use windows::Win32::UI::Input::Ime::{HIMC, ImmAssociateContext};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{BOOL, HSTRING, PCWSTR, Result, w};

use super::input;
use crate::app::Kind;
use crate::geometry::Rect;

/// By this name a second start of the program finds the first one.
pub const CLASS: PCWSTR = w!("MirrorHand");
const PART: PCWSTR = w!("MirrorHandPart");
const CORNER: PCWSTR = w!("MirrorHandCorner");
const ARRIVAL: PCWSTR = w!("MirrorHandArrival");
const CHAT: PCWSTR = w!("MirrorHandChat");

/// From back to front.
pub const KINDS: [Kind; COUNT] =
    [Kind::Shadow, Kind::Stage, Kind::Drawer, Kind::Bar, Kind::Phone, Kind::Chat, Kind::Menu, Kind::Floor, Kind::Arrival, Kind::Card, Kind::Popup];
pub const COUNT: usize = 11;

pub struct Layers {
    all: [HWND; COUNT],
    places: [Rect; COUNT],
    /// Where Windows had each window after it was placed last. If it is somewhere else, somebody has moved it.
    real: [RECT; COUNT],
    shown: [bool; COUNT],
    /// The part of each window that takes the mouse, if it is not all of it.
    areas: [Option<Rect>; COUNT],
    on_top: Option<bool>,
    /// On a desktop that no monitor shows: no button in the taskbar, and never in front of what people work with.
    quiet: bool,
    /// This Windows can show the blurred desktop behind a window.
    pub glass: bool,
}

impl Layers {
    pub fn create(quiet: bool) -> Result<Layers> {
        const THROUGH: WINDOW_EX_STYLE = WINDOW_EX_STYLE(WS_EX_TRANSPARENT.0 | WS_EX_LAYERED.0);
        const ASIDE: WINDOW_EX_STYLE = WINDOW_EX_STYLE(WS_EX_NOREDIRECTIONBITMAP.0 | WS_EX_TOOLWINDOW.0 | WS_EX_NOACTIVATE.0);
        const TALLY: WINDOW_EX_STYLE = WINDOW_EX_STYLE(WS_EX_NOREDIRECTIONBITMAP.0 | WS_EX_APPWINDOW.0);
        const ABOVE: WINDOW_EX_STYLE = WINDOW_EX_STYLE(WS_EX_NOREDIRECTIONBITMAP.0 | WS_EX_TOOLWINDOW.0 | WS_EX_TOPMOST.0);
        let instance: HINSTANCE = unsafe { GetModuleHandleW(None)? }.into();
        register(instance, CLASS, input::phone);
        register(instance, PART, input::part);
        register(instance, CORNER, input::corner);
        register(instance, ARRIVAL, input::arrival);
        register(instance, CHAT, input::chat);
        let make = |class, style, more, owner| unsafe {
            CreateWindowExW(style, class, w!("MirrorHand"), WS_POPUP | more, 0, 0, 1, 1, owner, None, Some(instance), None)
        };
        // Windows keeps a window in front of its owner. So the shadow, which nobody can touch, owns all the others.
        let shadow = make(PART, ASIDE | THROUGH, WINDOW_STYLE(0), None)?;
        let stage = make(PART, ASIDE | THROUGH, WINDOW_STYLE(0), Some(shadow))?;
        let phone = make(CLASS, if quiet { ASIDE } else { TALLY }, WS_SYSMENU | WS_MINIMIZEBOX, Some(shadow))?;
        // These two come out from behind the phone, so it does not own them.
        let drawer = make(PART, ASIDE, WINDOW_STYLE(0), Some(shadow))?;
        let bar = make(PART, ASIDE, WINDOW_STYLE(0), Some(shadow))?;
        let menu = make(PART, ASIDE, WINDOW_STYLE(0), Some(phone))?;
        // Unlike the other parts it takes the keyboard: somebody writes there.
        const WRITES: WINDOW_EX_STYLE = WINDOW_EX_STYLE(WS_EX_NOREDIRECTIONBITMAP.0 | WS_EX_TOOLWINDOW.0);
        let chat = make(CHAT, WRITES, WINDOW_STYLE(0), Some(phone))?;
        // The card is there without the phone as well, so it has a floor of its own.
        let floor = make(PART, ABOVE | THROUGH | WS_EX_NOACTIVATE, WINDOW_STYLE(0), None)?;
        let arrival = make(ARRIVAL, ABOVE | WS_EX_NOACTIVATE, WINDOW_STYLE(0), Some(floor))?;
        let card = make(CORNER, ABOVE, WINDOW_STYLE(0), Some(floor))?;
        let popup = make(CORNER, ABOVE, WINDOW_STYLE(0), Some(floor))?;
        unsafe {
            for window in [shadow, stage, floor] {
                SetLayeredWindowAttributes(window, Default::default(), 255, LWA_ALPHA)?;
            }
            // As large as a monitor, but no program in full screen for which the taskbar should make room.
            SetPropW(stage, w!("NonRudeHWND"), Some(HANDLE(std::ptr::without_provenance_mut(1))))?;
            // The iPhone composes its characters itself.
            ImmAssociateContext(phone, HIMC::default());
        }
        [phone, drawer, bar, chat, menu, arrival, card, popup].into_iter().for_each(leave_touches_alone);
        let all = [shadow, stage, drawer, bar, phone, chat, menu, floor, arrival, card, popup];
        // The app has movements of its own.
        all.into_iter().for_each(|w| _ = switch_on(w, DWMWA_TRANSITIONS_FORCEDISABLED));
        let glass = [drawer, bar, chat, menu, arrival, card, popup].into_iter().all(|w| switch_on(w, DWMWA_USE_HOSTBACKDROPBRUSH));
        Ok(Layers {
            all,
            places: [Rect::default(); COUNT],
            real: [RECT::default(); COUNT],
            shown: [false; COUNT],
            areas: [None; COUNT],
            on_top: None,
            quiet,
            glass,
        })
    }

    pub fn get(&self, kind: Kind) -> HWND {
        self.all[kind as usize]
    }

    fn real(&self, kind: Kind) -> RECT {
        let mut place = RECT::default();
        let _ = unsafe { GetWindowRect(self.get(kind), &mut place) };
        place
    }

    /// Moves everything that has a new place in one go, so that phone, shadow and bar stay together. When monitors come and
    /// go, Windows moves windows as well, each one by itself and at a time of its own.
    pub fn arrange(&mut self, places: Vec<(Kind, Rect)>) -> Result<()> {
        let astray = |kind: Kind| self.shown[kind as usize] && self.real(kind) != self.real[kind as usize];
        let moved: Vec<_> = places.into_iter().filter(|(kind, place)| self.places[*kind as usize] != *place || astray(*kind)).collect();
        if moved.is_empty() {
            return Ok(());
        }
        const ONLY_PLACE: SET_WINDOW_POS_FLAGS =
            SET_WINDOW_POS_FLAGS(SWP_NOACTIVATE.0 | SWP_NOZORDER.0 | SWP_NOOWNERZORDER.0 | SWP_NOREDRAW.0 | SWP_NOCOPYBITS.0);
        unsafe {
            let mut batch = BeginDeferWindowPos(moved.len() as i32)?;
            for (kind, r) in &moved {
                batch = DeferWindowPos(batch, self.get(*kind), None, r.x as i32, r.y as i32, r.w as i32, r.h as i32, ONLY_PLACE)?;
                self.places[*kind as usize] = *r;
            }
            EndDeferWindowPos(batch)?;
        }
        // Whatever Windows has made of it: asking for the same again would change nothing.
        moved.iter().for_each(|(kind, _)| self.real[*kind as usize] = self.real(*kind));
        Ok(())
    }

    /// Windows has hidden this one by itself.
    pub fn gone(&mut self, kind: Kind) {
        self.shown[kind as usize] = false;
    }

    pub fn show(&mut self, kind: Kind, shown: bool) {
        if std::mem::replace(&mut self.shown[kind as usize], shown) == shown {
            return;
        }
        if shown && matches!(kind, Kind::Drawer | Kind::Bar) {
            // `ShowWindow` would put it in front of the phone.
            const BEHIND: SET_WINDOW_POS_FLAGS =
                SET_WINDOW_POS_FLAGS(SWP_SHOWWINDOW.0 | SWP_NOACTIVATE.0 | SWP_NOMOVE.0 | SWP_NOSIZE.0 | SWP_NOOWNERZORDER.0 | SWP_NOREDRAW.0);
            let _ = unsafe { SetWindowPos(self.get(kind), Some(self.get(Kind::Phone)), 0, 0, 0, 0, BEHIND) };
            return;
        }
        let how = match (kind, shown) {
            (Kind::Phone, true) => SW_SHOWNOACTIVATE,
            // Hidden means minimized: its button in the taskbar is always a way back. The program that was used before
            // gets the keyboard again.
            (Kind::Phone, false) if !self.quiet => SW_MINIMIZE,
            (_, true) => SW_SHOWNA,
            (_, false) => SW_HIDE,
        };
        let _ = unsafe { ShowWindow(self.get(kind), how) };
    }

    /// Lets clicks beside `area` reach what lies behind the window.
    pub fn cut(&mut self, kind: Kind, area: Option<Rect>) {
        if std::mem::replace(&mut self.areas[kind as usize], area) == area {
            return;
        }
        let region = area.map(|r| unsafe { CreateRectRgn(r.x as i32, r.y as i32, r.right() as i32, r.bottom() as i32) });
        unsafe { SetWindowRgn(self.get(kind), region, false) }; // from now on the region belongs to Windows
    }

    /// The phone and what belongs to it. The card is always in front.
    pub fn stay_on_top(&mut self, on: bool) -> Result<()> {
        if self.on_top.replace(on) == Some(on) {
            return Ok(());
        }
        const ONLY_ORDER: SET_WINDOW_POS_FLAGS = SET_WINDOW_POS_FLAGS(SWP_NOACTIVATE.0 | SWP_NOMOVE.0 | SWP_NOSIZE.0 | SWP_NOOWNERZORDER.0);
        let level = if on { HWND_TOPMOST } else { HWND_NOTOPMOST };
        self.all[..Kind::Floor as usize].iter().try_for_each(|w| unsafe { SetWindowPos(*w, Some(level), 0, 0, 0, 0, ONLY_ORDER) })
    }

    pub fn activate(&self, kind: Kind) {
        // Windows may refuse while the person types somewhere else. Then the button in the taskbar flashes.
        let _ = unsafe { SetForegroundWindow(self.get(kind)) };
    }
}

impl Drop for Layers {
    fn drop(&mut self) {
        // The others go with their owner.
        for floor in [Kind::Shadow, Kind::Floor] {
            let _ = unsafe { DestroyWindow(self.get(floor)) };
        }
    }
}

pub(super) type Procedure =
    unsafe extern "system" fn(HWND, u32, windows::Win32::Foundation::WPARAM, windows::Win32::Foundation::LPARAM) -> windows::Win32::Foundation::LRESULT;

pub(super) fn register(instance: HINSTANCE, name: PCWSTR, procedure: Procedure) {
    const ICON: PCWSTR = PCWSTR(std::ptr::without_provenance(1));
    let icon = |size: SYSTEM_METRICS_INDEX| unsafe {
        let size = GetSystemMetrics(size);
        LoadImageW(Some(instance), ICON, IMAGE_ICON, size, size, LR_SHARED).map_or(HICON::default(), |i| HICON(i.0))
    };
    let class = WNDCLASSEXW {
        cbSize: size_of::<WNDCLASSEXW>() as u32,
        lpfnWndProc: Some(procedure),
        hInstance: instance,
        hIcon: icon(SM_CXICON),
        hIconSm: icon(SM_CXSMICON),
        lpszClassName: name,
        ..Default::default()
    };
    unsafe { RegisterClassExW(&class) };
}

/// Touches and pens reach the iPhone as they are: no ring while a finger rests, no waves, no gestures of Windows.
fn leave_touches_alone(window: HWND) {
    let off = BOOL(0);
    for feedback in 1..=11 {
        let _ = unsafe { SetWindowFeedbackSetting(window, FEEDBACK_TYPE(feedback), 0, size_of::<BOOL>() as u32, Some((&raw const off).cast())) };
    }
    // TABLET_DISABLE_ PRESSANDHOLD, PENTAPFEEDBACK, PENBARRELFEEDBACK, TOUCHUIFORCEOFF, FLICKS and FLICKFALLBACKKEYS.
    const DISABLE: usize = 0x1 | 0x8 | 0x10 | 0x200 | 0x1_0000 | 0x10_0000;
    let name = HSTRING::from("MicrosoftTabletPenServiceProperty");
    let _ = unsafe { SetPropW(window, &name, Some(HANDLE(std::ptr::without_provenance_mut(DISABLE)))) };
}

fn switch_on(window: HWND, attribute: DWMWINDOWATTRIBUTE) -> bool {
    let on = BOOL(1);
    unsafe { DwmSetWindowAttribute(window, attribute, (&raw const on).cast(), size_of::<BOOL>() as u32) }.is_ok()
}
