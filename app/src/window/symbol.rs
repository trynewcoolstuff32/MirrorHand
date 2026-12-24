// SPDX-License-Identifier: FSL-1.1-MIT
//! The symbol next to the clock: the logo, a small dot when something needs attention, and the state as a tooltip.

use windows::Win32::Foundation::{HINSTANCE, HWND};
use windows::Win32::Graphics::Gdi::{
    BI_RGB, BITMAPINFO, BITMAPINFOHEADER, CreateBitmap, CreateDIBSection, DIB_RGB_COLORS, DeleteObject, GetDC, HGDIOBJ, ReleaseDC,
};
use windows::Win32::Graphics::Gdi::{CreateCompatibleDC, DeleteDC, SelectObject};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::HiDpi::GetSystemMetricsForDpi;
use windows::Win32::UI::Shell::{
    NIF_ICON, NIF_MESSAGE, NIF_SHOWTIP, NIF_TIP, NIM_ADD, NIM_DELETE, NIM_MODIFY, NIM_SETVERSION, NOTIFYICON_VERSION_4, NOTIFYICONDATAW, Shell_NotifyIconW,
};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{Error, Owned, PCWSTR, Result};

use super::input;
use crate::app::Badge;
use crate::canvas::Color;
use crate::png::Pixels;
use crate::theme;

pub struct Symbol {
    window: HWND,
    shown: Option<Badge>,
    icon: Option<Owned<HICON>>,
}

impl Symbol {
    /// `window` hears of clicks.
    pub fn new(window: HWND) -> Symbol {
        Symbol { window, shown: None, icon: None }
    }

    fn data(&self) -> NOTIFYICONDATAW {
        NOTIFYICONDATAW { cbSize: size_of::<NOTIFYICONDATAW>() as u32, hWnd: self.window, uID: 1, ..Default::default() }
    }

    pub fn show(&mut self, badge: Badge) -> Result<()> {
        if self.shown.as_ref() == Some(&badge) {
            return Ok(());
        }
        let size = unsafe { GetSystemMetricsForDpi(SM_CXSMICON, (badge.scale * 96.0) as u32) }.max(16) as u32;
        let mut pixels = logo(size)?;
        if let Some(color) = badge.dot {
            dot(&mut pixels, color);
        }
        let icon = to_icon(&pixels)?;
        let mut data = self.data();
        data.uFlags = NIF_ICON | NIF_TIP | NIF_SHOWTIP | NIF_MESSAGE;
        data.uCallbackMessage = input::SYMBOL;
        data.hIcon = *icon;
        let last = data.szTip.len() - 1;
        for (to, from) in data.szTip[..last].iter_mut().zip(badge.text.encode_utf16()) {
            *to = from;
        }
        let first = self.shown.is_none();
        unsafe {
            if !Shell_NotifyIconW(if first { NIM_ADD } else { NIM_MODIFY }, &data).as_bool() {
                return Err(Error::from_thread()); // no taskbar yet; it will say when there is one
            }
            if first {
                data.Anonymous.uVersion = NOTIFYICON_VERSION_4;
                let _ = Shell_NotifyIconW(NIM_SETVERSION, &data);
            }
        }
        // Windows has made a copy, but the tooltip of an older symbol may still show the old one.
        self.icon = Some(icon);
        self.shown = Some(badge);
        Ok(())
    }

    /// The taskbar has forgotten it.
    pub fn again(&mut self) {
        self.shown = None;
    }
}

impl Drop for Symbol {
    fn drop(&mut self) {
        if self.shown.is_some() {
            let _ = unsafe { Shell_NotifyIconW(NIM_DELETE, &self.data()) };
        }
    }
}

/// The logo in this size, from the resources of the program: small sizes are drawn on whole pixels there.
pub fn logo(size: u32) -> Result<Pixels> {
    const ICON: PCWSTR = PCWSTR(std::ptr::without_provenance(1));
    let side = size as i32;
    unsafe {
        let instance: HINSTANCE = GetModuleHandleW(None)?.into();
        // Programs without resources, such as the player for tests, get the sign that Windows has for any program.
        let icon = LoadImageW(Some(instance), ICON, IMAGE_ICON, side, side, Default::default()).map(|i| Owned::new(HICON(i.0)));
        let icon = icon.or_else(|_| {
            LoadImageW(None, PCWSTR(std::ptr::without_provenance(32512)), IMAGE_ICON, side, side, LR_SHARED)
                .map(|i| Owned::new(CopyIcon(HICON(i.0)).unwrap_or_default()))
        })?;
        let mut bits = std::ptr::null_mut();
        let dc = CreateCompatibleDC(None);
        let bitmap = CreateDIBSection(Some(dc), &upright(size), DIB_RGB_COLORS, &mut bits, None, 0)?;
        let before = SelectObject(dc, bitmap.into());
        let drawn = DrawIconEx(dc, 0, 0, *icon, side, side, 0, None, DI_NORMAL);
        let data = std::slice::from_raw_parts(bits.cast::<u8>(), (size * size * 4) as usize).to_vec();
        SelectObject(dc, before);
        let _ = DeleteObject(HGDIOBJ::from(bitmap));
        let _ = DeleteDC(dc);
        drawn?;
        Ok(Pixels { width: size, height: size, data })
    }
}

/// Four bytes per pixel, the first line at the top.
fn upright(size: u32) -> BITMAPINFO {
    BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: size as i32,
            biHeight: -(size as i32),
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB.0,
            ..Default::default()
        },
        ..Default::default()
    }
}

/// A dot in the lower right corner with a gap around it, so that it stands out from the logo. The pixels are
/// premultiplied, blue first.
pub(crate) fn dot(pixels: &mut Pixels, color: Color) {
    const FINE: u32 = 4;
    let size = pixels.width as f32;
    let radius = size * theme::symbol::DOT;
    let (center, gap) = (size - radius, size * theme::symbol::GAP);
    for y in 0..pixels.height {
        for x in 0..pixels.width {
            // How much of the pixel lies in the dot, and how much in the dot with its gap.
            let part = |radius: f32| {
                let inside = |i: u32| {
                    let at = |n: u32, i: u32| n as f32 + (i as f32 + 0.5) / FINE as f32 - center;
                    at(x, i % FINE).hypot(at(y, i / FINE)) <= radius
                };
                (0..FINE * FINE).filter(|i| inside(*i)).count() as f32 / (FINE * FINE) as f32
            };
            let (dot, hole) = (part(radius), part(radius + gap));
            let i = ((y * pixels.width + x) * 4) as usize;
            for (byte, color) in pixels.data[i..i + 4].iter_mut().zip([color.b, color.g, color.r, 1.0]) {
                *byte = (f32::from(*byte) * (1.0 - hole) + color * 255.0 * dot).round() as u8;
            }
        }
    }
}

fn to_icon(pixels: &Pixels) -> Result<Owned<HICON>> {
    let mut bits = std::ptr::null_mut();
    unsafe {
        let screen = GetDC(None);
        let color = CreateDIBSection(Some(screen), &upright(pixels.width), DIB_RGB_COLORS, &mut bits, None, 0);
        ReleaseDC(None, screen);
        let color = color?;
        std::ptr::copy_nonoverlapping(pixels.data.as_ptr(), bits.cast(), pixels.data.len());
        // The opacity of the colours says what is to be seen. Windows wants the old mask all the same.
        let side = pixels.width as i32;
        let mask = CreateBitmap(side, side, 1, 1, None);
        let icon = CreateIconIndirect(&ICONINFO { fIcon: true.into(), hbmMask: mask, hbmColor: color, ..Default::default() });
        let _ = DeleteObject(HGDIOBJ::from(mask));
        let _ = DeleteObject(HGDIOBJ::from(color));
        Ok(Owned::new(icon?))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::theme::ASKING;

    #[test]
    fn a_dot_covers_the_corner_and_leaves_a_gap() {
        let size = 32;
        let mut pixels = Pixels { width: size, height: size, data: vec![255; (size * size * 4) as usize] };
        dot(&mut pixels, ASKING);
        let at = |x: u32, y: u32| {
            let i = ((y * size + x) * 4) as usize;
            [pixels.data[i], pixels.data[i + 1], pixels.data[i + 2], pixels.data[i + 3]]
        };
        assert_eq!(at(24, 24), [0x0A, 0x9F, 0xFF, 0xFF], "the dot has its colour");
        assert_eq!(at(15, 24)[3], 0, "between dot and logo the taskbar shines through");
        assert_eq!(at(4, 4), [255; 4], "the rest is untouched");
    }

    #[test]
    fn the_logo_comes_in_the_size_that_the_taskbar_has() {
        for size in [16, 24, 32] {
            let pixels = logo(size).unwrap();
            assert_eq!((pixels.width, pixels.height), (size, size));
            assert!(pixels.data.chunks(4).any(|p| p[3] == 255) && pixels.data.chunks(4).any(|p| p[3] == 0));
            assert!(!to_icon(&pixels).unwrap().is_invalid());
        }
    }
}
