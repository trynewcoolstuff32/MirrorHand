// SPDX-License-Identifier: FSL-1.1-MIT
//! A short diary for the case that something does not work. What people type or see is never written here.
//!
//! It also says how each run has ended, because a program that is gone cannot be asked any more.

use std::any::Any;
use std::fs::{self, File};
use std::io::Write;
use std::panic;
use std::path::Path;
use std::sync::{Mutex, OnceLock};

use windows::Win32::Foundation::HMODULE;
use windows::Win32::System::Diagnostics::Debug::{EXCEPTION_POINTERS, SetUnhandledExceptionFilter};
use windows::Win32::System::LibraryLoader::{
    GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, GetModuleFileNameW, GetModuleHandleExW,
};
use windows::Win32::System::SystemInformation::GetLocalTime;
use windows::core::PCWSTR;

const LONGEST: u64 = 200_000;
/// The last words of a run that has ended as it should.
const ENDED: &str = "ended";

/// The file, and what was written last: an error that comes back twice a second is worth one line.
static DIARY: OnceLock<Mutex<(File, String)>> = OnceLock::new();

/// Goes on with the file, or begins it anew when it has become long. Without a diary everything else still works.
pub fn open(file: &Path) {
    let before = fs::read_to_string(file).unwrap_or_default();
    let long = before.len() as u64 > LONGEST;
    let opened = File::options().create(true).append(!long).write(true).truncate(long).open(file);
    let Ok(file) = opened else { return };
    let _ = DIARY.set(Mutex::new((file, String::new())));
    if before.lines().next_back().is_some_and(|last| !last.ends_with(ENDED)) {
        note("the last run broke off: it was stopped from outside, or it crashed");
    }
    note(concat!("started, version ", env!("CARGO_PKG_VERSION")));
}

pub fn close(why: &str) {
    note(&format!("{why}{ENDED}"));
}

pub fn note(text: &str) {
    let Some(diary) = DIARY.get() else { return };
    write(&mut diary.lock().unwrap_or_else(|e| e.into_inner()), text);
}

fn write(diary: &mut (File, String), text: &str) {
    if diary.1 != text {
        let t = unsafe { GetLocalTime() };
        let time = format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
        let _ = writeln!(diary.0, "{time} {text}");
        diary.1 = text.to_owned();
    }
}

/// From now on the diary says where the program broke off, whether by an error of its own or in a library.
pub fn watch() {
    panic::set_hook(Box::new(|info| {
        let place = info.location().map_or_else(String::new, ToString::to_string);
        last_words(&format!("stopped by an error in {place}: {}", harmless(info.payload())));
    }));
    unsafe { SetUnhandledExceptionFilter(Some(crashed)) };
}

/// The thread that breaks off may hold the diary itself, so nobody waits for it.
fn last_words(text: &str) {
    if let Some(mut diary) = DIARY.get().and_then(|d| d.try_lock().ok()) {
        write(&mut diary, text);
    }
}

/// The words of an error without anything that somebody may have typed or read. A fixed sentence contains nothing of
/// that kind. All others end at the first quotation mark: behind it Rust shows the text it failed on, and that text may
/// contain any mark itself, so nobody can say where it ends.
fn harmless(payload: &(dyn Any + Send)) -> String {
    if let Some(fixed) = payload.downcast_ref::<&'static str>() {
        return (*fixed).to_owned();
    }
    let Some(text) = payload.downcast_ref::<String>() else { return String::new() };
    let marks = ['"', '\'', '`', '«', '»', '“', '”', '„', '‘', '’', '\n'];
    match text.split_once(marks) {
        Some((before, _)) => format!("{}…", before.chars().take(200).collect::<String>()),
        None => text.chars().take(200).collect(),
    }
}

/// Something in this process has touched memory that is not its own. Windows ends it after this.
unsafe extern "system" fn crashed(info: *const EXCEPTION_POINTERS) -> i32 {
    const GO_ON: i32 = 0;
    let Some(record) = (unsafe { info.as_ref().and_then(|i| i.ExceptionRecord.as_ref()) }) else { return GO_ON };
    let (mut module, mut name) = (HMODULE::default(), [0u16; 260]);
    let address = record.ExceptionAddress as usize;
    let how = GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT;
    let known = unsafe { GetModuleHandleExW(how, PCWSTR(address as *const u16), &mut module) }.is_ok();
    let length = if known { unsafe { GetModuleFileNameW(Some(module), &mut name) as usize } } else { 0 };
    // Only the name of the file: its folder may contain that of the person.
    let path = String::from_utf16_lossy(&name[..length]);
    let library = path.rsplit('\\').next().unwrap_or_default();
    last_words(&format!("crashed with {:08X} in {library}+{:X}", record.ExceptionCode.0, address.wrapping_sub(module.0 as usize)));
    GO_ON
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One test, because there is only one diary in a process.
    #[test]
    fn it_says_how_each_run_ended_notes_an_error_once_and_never_grows_without_end() {
        let folder = std::env::temp_dir().join(format!("mirrorhand-log-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        let file = folder.join("window.log");
        note("nobody listens yet");
        fs::write(&file, "x".repeat(300_000)).unwrap();
        open(&file);
        note("the graphics card is gone");
        note("the graphics card is gone");
        note("it is back");
        close("");
        let read = || fs::read_to_string(&file).unwrap().lines().map(|l| l[20..].to_owned()).collect::<Vec<_>>();
        let broken = "the last run broke off: it was stopped from outside, or it crashed";
        assert_eq!(read(), [broken, "started, version 2.0.0", "the graphics card is gone", "it is back", "ended"]);
        assert_eq!(fs::read(&file).unwrap()[4], b'-', "with date and time");
        // The next run finds everything in order.
        open(&file);
        assert_eq!(read()[5..], ["started, version 2.0.0"]);
    }

    #[test]
    fn an_error_never_quotes_what_somebody_typed() {
        let words = |text: &str| harmless(&text.to_owned());
        assert_eq!(harmless(&"called `Option::unwrap()` on a `None` value"), "called `Option::unwrap()` on a `None` value");
        assert_eq!(words("index out of bounds: the len is 3 but the index is 7"), "index out of bounds: the len is 3 but the index is 7");
        let secret = "my \"secret\" isn't `this`\nand not that";
        for text in [
            std::panic::catch_unwind(|| _ = &secret[..99]).unwrap_err(),
            std::panic::catch_unwind(|| secret.strip_prefix("no").ok_or(secret).unwrap()).map(drop).unwrap_err(),
            std::panic::catch_unwind(|| panic!("no file «{secret}» here")).unwrap_err(),
        ] {
            let said = harmless(&*text);
            assert!(!["secret", "isn", "this", "that"].iter().any(|w| said.contains(w)), "{said}");
            assert!(!said.is_empty());
        }
        assert!(words(&"x".repeat(5000)).len() <= 200);
        assert_eq!(words("no `place` for \"it\""), "no …");
        assert_eq!(harmless(&7), "");
    }
}
