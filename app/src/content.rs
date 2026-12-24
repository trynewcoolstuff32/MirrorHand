// SPDX-License-Identifier: FSL-1.1-MIT
//! What a person drops on the window or pastes into it. Programs offer the same thing in several forms: files that
//! exist, files that only come into being when somebody takes them, pictures and text.

use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use windows::Win32::Foundation::{HGLOBAL, S_OK};
use windows::Win32::System::Com::{DVASPECT_CONTENT, FORMATETC, IDataObject, STGMEDIUM, TYMED_HGLOBAL, TYMED_ISTREAM};
use windows::Win32::System::DataExchange::RegisterClipboardFormatW;
use windows::Win32::System::Memory::{GlobalLock, GlobalSize, GlobalUnlock};
use windows::Win32::System::Ole::{CF_DIB, CF_HDROP, CF_UNICODETEXT, OleGetClipboard, ReleaseStgMedium};
use windows::Win32::UI::Shell::{CFSTR_FILECONTENTS, CFSTR_FILEDESCRIPTORW, DragQueryFileW, FILEDESCRIPTORW, HDROP};
use windows::core::{PCWSTR, w};

use crate::{log, png};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Content {
    Files(Vec<PathBuf>),
    Text(String),
    Nothing,
}

/// Pictures as most programs of today copy them, transparent where they are.
const PNG: PCWSTR = w!("PNG");
const DIRECTORY: u32 = 0x10;

/// Whether anything of this can be used. Asked while the pointer is still on its way, so nothing is fetched.
pub fn fits(data: &IDataObject) -> bool {
    let forms = [CF_HDROP.0, named(CFSTR_FILEDESCRIPTORW), CF_UNICODETEXT.0, named(PNG), CF_DIB.0];
    forms.into_iter().any(|kind| unsafe { data.QueryGetData(&form(kind, -1, TYMED_HGLOBAL.0 as u32)) } == S_OK)
}

/// The clipboard of this PC, like `take`.
pub fn clipboard(folder: &Path, picture: &str) -> Content {
    match unsafe { OleGetClipboard() } {
        Ok(data) => take(&data, folder, picture),
        Err(e) => {
            log::note(&format!("the clipboard belongs to another program: {e}"));
            Content::Nothing
        }
    }
}

/// Takes the best form: files, then text, then a picture. A table from a spreadsheet offers all of them, and its
/// text is what a person means. Files that do not exist yet are written into `folder`.
pub fn take(data: &IDataObject, folder: &Path, picture: &str) -> Content {
    let files = existing(data).or_else(|| promised(data, folder)).unwrap_or_default();
    if !files.is_empty() {
        return Content::Files(files);
    }
    if let Some(text) = text(data).filter(|t| !t.is_empty()) {
        return Content::Text(text);
    }
    match drawn(data, folder, picture) {
        Ok(Some(file)) => Content::Files(vec![file]),
        Ok(None) => Content::Nothing,
        Err(e) => {
            log::note(&format!("a picture cannot be taken over: {e}"));
            Content::Nothing
        }
    }
}

/// A path in `folder` that is not in use yet: «name.txt», «name (2).txt», …
pub fn free(folder: &Path, name: &str) -> PathBuf {
    let plain = Path::new(name);
    let stem = plain.file_stem().unwrap_or_default().to_string_lossy();
    let end = plain.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    let mut path = folder.join(name);
    let mut count = 1;
    while path.exists() {
        count += 1;
        path = folder.join(format!("{stem} ({count}){end}"));
    }
    path
}

/// Removes what was only written to be sent, once it is a day old.
pub fn tidy(folder: &Path) {
    let old = |entry: &fs::DirEntry| entry.metadata().and_then(|m| m.modified()).ok()?.elapsed().ok().filter(|age| age.as_secs() > 24 * 3600);
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        if old(&entry).is_some() {
            let _ = fs::remove_file(entry.path());
        }
    }
}

fn named(name: PCWSTR) -> u16 {
    unsafe { RegisterClipboardFormatW(name) as u16 }
}

fn form(kind: u16, index: i32, tymed: u32) -> FORMATETC {
    FORMATETC { cfFormat: kind, ptd: std::ptr::null_mut(), dwAspect: DVASPECT_CONTENT.0, lindex: index, tymed }
}

/// Something that another program has handed over. It has to be given back.
struct Medium(STGMEDIUM);

impl Drop for Medium {
    fn drop(&mut self) {
        unsafe { ReleaseStgMedium(&mut self.0) }
    }
}

impl Medium {
    fn get(data: &IDataObject, kind: u16, index: i32) -> Option<Medium> {
        let form = form(kind, index, (TYMED_HGLOBAL.0 | TYMED_ISTREAM.0) as u32);
        unsafe { data.GetData(&form) }.ok().map(Medium)
    }

    fn memory(&self) -> Option<HGLOBAL> {
        (self.0.tymed == TYMED_HGLOBAL.0 as u32).then_some(unsafe { self.0.u.hGlobal })
    }

    fn bytes(&self) -> Option<Vec<u8>> {
        let mut bytes = Vec::new();
        self.write(&mut bytes).ok()?;
        Some(bytes)
    }

    fn write(&self, to: &mut dyn Write) -> std::io::Result<()> {
        if let Some(memory) = self.memory() {
            unsafe {
                let start = GlobalLock(memory).cast::<u8>().cast_const();
                if start.is_null() {
                    return Err(std::io::Error::last_os_error());
                }
                let done = to.write_all(std::slice::from_raw_parts(start, GlobalSize(memory)));
                let _ = GlobalUnlock(memory);
                return done;
            }
        }
        if self.0.tymed != TYMED_ISTREAM.0 as u32 {
            return Err(std::io::ErrorKind::Unsupported.into());
        }
        let Some(stream) = (unsafe { (*self.0.u.pstm).clone() }) else { return Ok(()) };
        let mut part = vec![0; 1 << 18];
        loop {
            let mut count = 0;
            unsafe { stream.Read(part.as_mut_ptr().cast(), part.len() as u32, Some(&mut count)).ok()? };
            if count == 0 {
                return Ok(());
            }
            to.write_all(&part[..count as usize])?;
        }
    }
}

fn existing(data: &IDataObject) -> Option<Vec<PathBuf>> {
    let medium = Medium::get(data, CF_HDROP.0, -1)?;
    let list = HDROP(medium.memory()?.0);
    let count = unsafe { DragQueryFileW(list, u32::MAX, None) };
    let path = |i| {
        let mut name = vec![0; unsafe { DragQueryFileW(list, i, None) } as usize + 1];
        let length = unsafe { DragQueryFileW(list, i, Some(&mut name)) } as usize;
        PathBuf::from(windows::core::HSTRING::from_wide(&name[..length]).to_os_string())
    };
    Some((0..count).map(path).collect())
}

/// Attachments of a mail, files in a ZIP folder, pictures of a website: they are written when somebody takes them.
fn promised(data: &IDataObject, folder: &Path) -> Option<Vec<PathBuf>> {
    let list = Medium::get(data, named(CFSTR_FILEDESCRIPTORW), -1)?.bytes()?;
    let count = u32::from_le_bytes(list.get(..4)?.try_into().ok()?) as usize;
    let contents = named(CFSTR_FILECONTENTS);
    let mut files = Vec::new();
    for (i, one) in list[4..].as_chunks::<{ size_of::<FILEDESCRIPTORW>() }>().0.iter().take(count).enumerate() {
        let one = unsafe { one.as_ptr().cast::<FILEDESCRIPTORW>().read_unaligned() };
        let (name, attributes) = (one.cFileName, one.dwFileAttributes);
        let end = name.iter().position(|c| *c == 0).unwrap_or(name.len());
        if attributes & DIRECTORY != 0 {
            continue;
        }
        let file = free(folder, &harmless(&String::from_utf16_lossy(&name[..end])));
        let written = Medium::get(data, contents, i as i32).ok_or_else(|| std::io::ErrorKind::NotFound.into()).and_then(|content| {
            fs::create_dir_all(folder)?;
            content.write(&mut File::create(&file)?)
        });
        match written {
            Ok(()) => files.push(file),
            Err(e) => {
                let _ = fs::remove_file(&file);
                log::note(&format!("a file cannot be taken over: {e}"));
            }
        }
    }
    Some(files)
}

/// A name from another program, without folders and without what Windows does not allow in names.
fn harmless(name: &str) -> String {
    let last = name.rsplit(['\\', '/']).next().unwrap_or_default();
    let clean: String = last.chars().map(|c| if c.is_control() || "<>:\"|?*".contains(c) { '_' } else { c }).collect();
    let clean = clean.trim_matches([' ', '.']);
    if clean.is_empty() { "_".into() } else { clean.into() }
}

fn text(data: &IDataObject) -> Option<String> {
    let bytes = Medium::get(data, CF_UNICODETEXT.0, -1)?.bytes()?;
    let letters: Vec<u16> = bytes.as_chunks().0.iter().map(|two| u16::from_le_bytes(*two)).take_while(|c| *c != 0).collect();
    Some(String::from_utf16_lossy(&letters).replace("\r\n", "\n"))
}

fn drawn(data: &IDataObject, folder: &Path, name: &str) -> std::io::Result<Option<PathBuf>> {
    let get = |kind| Medium::get(data, kind, -1).and_then(|m| m.bytes());
    let ready = get(named(PNG)).filter(|bytes| bytes.starts_with(b"\x89PNG"));
    let Some(bytes) = ready.clone().or_else(|| bitmap(&get(CF_DIB.0)?)) else { return Ok(None) };
    fs::create_dir_all(folder)?;
    let file = free(folder, &format!("{name}.png"));
    if ready.is_some() {
        fs::write(&file, bytes)?;
        return Ok(Some(file));
    }
    // Windows reads every kind of bitmap from a file, so it does not have to be understood here.
    let raw = free(folder, &format!("{name}.bmp"));
    fs::write(&raw, bytes)?;
    let saved = png::load(&raw).and_then(|pixels| png::save(&file, &pixels));
    let _ = fs::remove_file(&raw);
    saved?;
    Ok(Some(file))
}

/// The clipboard holds a BMP file without its first 14 bytes, which say where the pixels begin.
fn bitmap(content: &[u8]) -> Option<Vec<u8>> {
    let number = |at: usize| Some(u32::from_le_bytes(content.get(at..at + 4)?.try_into().ok()?));
    let (header, bits, compression, colors) = (number(0)?, number(14)? & 0xFFFF, number(16)?, number(32)?);
    let masks = match (header, compression) {
        (40, 3) => 12,
        (40, 6) => 16,
        _ => 0,
    };
    let colors = if colors == 0 && bits <= 8 { 1 << bits } else { colors.min(256) };
    let mut file = b"BM".to_vec();
    file.extend((14 + content.len() as u32).to_le_bytes());
    file.extend([0; 4]);
    file.extend((14 + header + masks + 4 * colors).to_le_bytes());
    file.extend(content);
    Some(file)
}
