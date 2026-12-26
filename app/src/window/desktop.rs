// SPDX-License-Identifier: FSL-1.1-MIT
//! What Windows says about monitors, colours, movement and the name of this PC.

use windows::Win32::Foundation::{LPARAM, RECT};
use windows::Win32::Graphics::Gdi::{
    COLOR_HIGHLIGHT, COLOR_HIGHLIGHTTEXT, COLOR_WINDOW, COLOR_WINDOWTEXT, EnumDisplayMonitors, GetMonitorInfoW, GetSysColor, HDC, HMONITOR, MONITORINFO,
    SYS_COLOR_INDEX,
};
use windows::Win32::System::Registry::{HKEY_CURRENT_USER, RRF_RT_REG_DWORD, RegGetValueW};
use windows::Win32::System::SystemInformation::{ComputerNameDnsHostname, GetComputerNameExW};
use windows::Win32::UI::Accessibility::{HCF_HIGHCONTRASTON, HIGHCONTRASTW};
use windows::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI};
use windows::Win32::UI::WindowsAndMessaging::{GetSystemMetrics, SM_REMOTESESSION, SPI_GETCLIENTAREAANIMATION, SPI_GETHIGHCONTRAST, SystemParametersInfoW};
use windows::core::{BOOL, PCWSTR, PWSTR, w};

use crate::app::Env;
use crate::canvas::{Color, rgb};
use crate::geometry::{Rect, rect};
use crate::place::Monitor;
use crate::theme::{self, Surface};
use crate::words::Language;

pub fn monitors() -> Vec<Monitor> {
    unsafe extern "system" fn add(monitor: HMONITOR, _: HDC, _: *mut RECT, list: LPARAM) -> BOOL {
        let mut info = MONITORINFO { cbSize: size_of::<MONITORINFO>() as u32, ..Default::default() };
        let (mut dpi, mut same) = (96, 96);
        unsafe {
            if GetMonitorInfoW(monitor, &mut info).as_bool() {
                let _ = GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &mut dpi, &mut same);
                let list = &mut *(list.0 as *mut Vec<Monitor>);
                list.push(Monitor { bounds: area(info.rcMonitor), work: area(info.rcWork), scale: dpi as f32 / 96.0 });
            }
        }
        true.into()
    }
    let mut list: Vec<Monitor> = Vec::new();
    // Fails only if there is no desktop at all; then the list stays empty and the window waits at its usual place.
    let _ = unsafe { EnumDisplayMonitors(None, None, Some(add), LPARAM(&raw mut list as isize)) };
    list
}

fn area(r: RECT) -> Rect {
    rect(r.left as f32, r.top as f32, (r.right - r.left) as f32, (r.bottom - r.top) as f32)
}

/// Under this name the iPhone lists it. Empty if Windows does not say.
pub fn pc() -> String {
    let mut name = [0u16; 256];
    let mut length = name.len() as u32;
    let known = unsafe { GetComputerNameExW(ComputerNameDnsHostname, Some(PWSTR(name.as_mut_ptr())), &mut length) };
    known.map_or_else(|_| String::new(), |()| String::from_utf16_lossy(&name[..length as usize]))
}

/// `glass`: this Windows can show the blurred desktop behind a window.
pub fn env(glass: bool) -> Env {
    let contrast = contrast();
    let dark = contrast.map_or(personal(w!("AppsUseLightTheme")) == Some(0), |c| c.ink.g > 0.5);
    Env {
        surface: contrast.unwrap_or(if dark { theme::DARK } else { theme::LIGHT }),
        dark,
        motion: animations(),
        calm: weak(),
        glass: glass && contrast.is_none() && personal(w!("EnableTransparency")) != Some(0),
        language: Language::of_windows(),
    }
}

/// A switch on the page «Colours» of the Windows settings.
fn personal(name: PCWSTR) -> Option<u32> {
    let (mut value, mut size) = (0u32, 4);
    let key = w!("Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize");
    let read = unsafe { RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_DWORD, None, Some((&raw mut value).cast()), Some(&mut size)) };
    read.is_ok().then_some(value)
}

/// A PC with few processors, or one that is seen from afar: there, something that moves all day is not worth its price.
/// `MIRRORHAND_CALM=1` says so for any PC.
fn weak() -> bool {
    let told = std::env::var_os("MIRRORHAND_CALM").is_some_and(|v| v == "1");
    let few = std::thread::available_parallelism().is_ok_and(|n| n.get() <= 4);
    told || few || unsafe { GetSystemMetrics(SM_REMOTESESSION) } != 0
}

fn animations() -> bool {
    let mut on = BOOL(1);
    let _ = unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, Some((&raw mut on).cast()), Default::default()) };
    on.as_bool()
}

/// The colours of the person's own theme, if one with high contrast is on.
fn contrast() -> Option<Surface> {
    let mut theme = HIGHCONTRASTW { cbSize: size_of::<HIGHCONTRASTW>() as u32, ..Default::default() };
    unsafe { SystemParametersInfoW(SPI_GETHIGHCONTRAST, theme.cbSize, Some((&raw mut theme).cast()), Default::default()).ok()? };
    let on = theme.dwFlags.contains(HCF_HIGHCONTRASTON);
    on.then(|| theme::contrast(color(COLOR_WINDOW), color(COLOR_WINDOWTEXT), color(COLOR_HIGHLIGHT), color(COLOR_HIGHLIGHTTEXT)))
}

fn color(which: SYS_COLOR_INDEX) -> Color {
    rgb(unsafe { GetSysColor(which) }.swap_bytes() >> 8) // Windows has red in the lowest byte
}

#[cfg(test)]
mod tests {
    #[test]
    fn what_the_program_starts_with_knows_a_weak_pc() {
        // Nothing else reads it.
        unsafe { std::env::set_var("MIRRORHAND_CALM", "1") };
        assert!(super::env(false).calm);
    }

    #[test]
    fn this_pc_has_the_name_that_windows_shows() {
        let short = std::env::var("COMPUTERNAME").unwrap().to_lowercase(); // at most 15 letters
        assert!(!short.is_empty() && super::pc().to_lowercase().starts_with(&short));
    }
}
