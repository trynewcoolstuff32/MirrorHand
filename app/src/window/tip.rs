// SPDX-License-Identifier: FSL-1.1-MIT
//! The name of the button under the mouse, in the small window that Windows has for this. So it looks and reads like
//! everywhere else, also for programs that read the screen aloud.

use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
use windows::Win32::UI::Controls::{
    TOOLTIPS_CLASSW, TTF_ABSOLUTE, TTF_TRACK, TTM_ADDTOOLW, TTM_GETBUBBLESIZE, TTM_TRACKACTIVATE, TTM_TRACKPOSITION, TTM_UPDATETIPTEXTW, TTS_ALWAYSTIP,
    TTS_NOPREFIX, TTTOOLINFOW,
};
use windows::Win32::UI::WindowsAndMessaging::{CreateWindowExW, DestroyWindow, SendMessageW, WINDOW_STYLE, WS_EX_TOPMOST, WS_POPUP};
use windows::core::{HSTRING, PWSTR, Result};

use crate::geometry::Rect;
use crate::theme::bar::TIP;

pub struct Tip {
    window: HWND,
    owner: HWND,
    shown: Option<(&'static str, Rect)>,
}

impl Tip {
    pub fn new(owner: HWND) -> Result<Tip> {
        let style = WS_POPUP | WINDOW_STYLE(TTS_NOPREFIX | TTS_ALWAYSTIP);
        let window = unsafe { CreateWindowExW(WS_EX_TOPMOST, TOOLTIPS_CLASSW, None, style, 0, 0, 0, 0, Some(owner), None, None, None)? };
        let tip = Tip { window, owner, shown: None };
        tip.tell(TTM_ADDTOOLW, 0, "");
        Ok(tip)
    }

    fn tell(&self, message: u32, w: usize, text: &str) -> isize {
        let mut text = HSTRING::from(text).to_vec();
        text.push(0);
        let about = TTTOOLINFOW {
            cbSize: size_of::<TTTOOLINFOW>() as u32,
            uFlags: TTF_TRACK | TTF_ABSOLUTE,
            hwnd: self.owner,
            uId: 1,
            lpszText: PWSTR(text.as_mut_ptr()),
            ..Default::default()
        };
        unsafe { SendMessageW(self.window, message, Some(WPARAM(w)), Some(LPARAM(&raw const about as isize))).0 }
    }

    /// Above what it belongs to, in its middle.
    pub fn show(&mut self, tip: Option<(&'static str, Rect)>, scale: f32) {
        if std::mem::replace(&mut self.shown, tip) == tip {
            return;
        }
        let Some((text, over)) = tip else {
            self.tell(TTM_TRACKACTIVATE, 0, "");
            return;
        };
        self.tell(TTM_UPDATETIPTEXTW, 0, text);
        let size = self.tell(TTM_GETBUBBLESIZE, 0, text) as u32;
        let (wide, high) = ((size & 0xFFFF) as f32, (size >> 16) as f32);
        let (x, y) = ((over.center().x - wide / 2.0) as i16, (over.y - high - TIP * scale) as i16);
        let place = LPARAM((u32::from(y as u16) << 16 | u32::from(x as u16)) as isize);
        unsafe { SendMessageW(self.window, TTM_TRACKPOSITION, None, Some(place)) };
        self.tell(TTM_TRACKACTIVATE, 1, text);
    }
}

impl Drop for Tip {
    fn drop(&mut self) {
        let _ = unsafe { DestroyWindow(self.window) };
    }
}
