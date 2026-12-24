// SPDX-License-Identifier: FSL-1.1-MIT
//! Files the way Windows itself handles them: folders of the person, small pictures, opening, copying and dragging.

use std::path::{Path, PathBuf};
use std::thread;

use windows::Win32::Foundation::{HGLOBAL, SIZE, WIN32_ERROR};
use windows::Win32::Graphics::Gdi::{BI_RGB, BITMAP, BITMAPINFO, BITMAPINFOHEADER, DIB_RGB_COLORS, GetDC, GetDIBits, GetObjectW, HBITMAP, ReleaseDC};
use windows::Win32::System::Com::{CoTaskMemFree, DVASPECT_CONTENT, FORMATETC, IDataObject, STGMEDIUM, STGMEDIUM_0, TYMED_HGLOBAL};
use windows::Win32::System::DataExchange::RegisterClipboardFormatW;
use windows::Win32::System::Memory::{GMEM_MOVEABLE, GlobalAlloc, GlobalLock, GlobalUnlock};
use windows::Win32::System::Ole::{CF_DIB, DROPEFFECT_COPY, DROPEFFECT_NONE, OleFlushClipboard, OleInitialize, OleSetClipboard, OleUninitialize};
use windows::Win32::System::SystemInformation::GetLocalTime;
use windows::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
use windows::Win32::UI::Shell::Common::ITEMIDLIST;
use windows::Win32::UI::Shell::{
    BHID_DataObject, FOLDERID_Pictures, FOLDERID_Videos, ILFindLastID, ILFree, IShellItemImageFactory, KF_FLAG_CREATE, SHCreateItemFromParsingName,
    SHCreateShellItemArrayFromIDLists, SHDoDragDrop, SHGetKnownFolderPath, SHOpenFolderAndSelectItems, SHParseDisplayName, SIIGBF_RESIZETOFIT, ShellExecuteW,
};
use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
use windows::core::{Error, HSTRING, Owned, PCWSTR, Result, w};

use crate::content::free;
use crate::png::Pixels;
use crate::{log, png};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Folder {
    Pictures,
    Videos,
}

/// Where the person keeps such things, which may be on another drive or in the cloud.
pub fn folder(which: Folder) -> Result<PathBuf> {
    let id = match which {
        Folder::Pictures => FOLDERID_Pictures,
        Folder::Videos => FOLDERID_Videos,
    };
    unsafe {
        let path = SHGetKnownFolderPath(&id, KF_FLAG_CREATE, None)?;
        let folder = path.to_hstring().to_os_string();
        CoTaskMemFree(Some(path.0.cast()));
        Ok(PathBuf::from(folder).join("MirrorHand"))
    }
}

/// The time as it may stand in the name of a file, sorted by itself.
pub fn stamp() -> String {
    let t = unsafe { GetLocalTime() };
    format!("{:04}-{:02}-{:02} {:02}.{:02}.{:02}", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond)
}

/// Explorer and other programs answer when they have time, and nothing here waits for it.
fn aside(what: &'static str, work: impl FnOnce() -> Result<()> + Send + 'static) {
    thread::spawn(move || unsafe {
        let apartment = OleInitialize(None);
        if let Err(e) = work() {
            log::note(&format!("{what}: {e}"));
        }
        if apartment.is_ok() {
            OleUninitialize();
        }
    });
}

/// With the program that the person has chosen for this kind of file.
pub fn open(file: PathBuf) {
    aside("a file does not open", move || {
        let code = unsafe { ShellExecuteW(None, PCWSTR::null(), &HSTRING::from(file.as_path()), None, None, SW_SHOWNORMAL) }.0 as usize;
        if code > 32 { Ok(()) } else { Err(WIN32_ERROR(code as u32).to_hresult().into()) }
    });
}

/// Explorer, with these files marked. They all lie in the same folder.
pub fn reveal(files: Vec<PathBuf>) {
    aside("a folder does not open", move || {
        let Some(folder) = files.first().and_then(|f| f.parent()) else { return Ok(()) };
        let folder = Id::of(folder)?;
        let files = files.iter().map(|f| Id::of(f)).collect::<Result<Vec<_>>>()?;
        let names: Vec<_> = files.iter().map(|f| unsafe { ILFindLastID(f.0) }.cast_const()).collect();
        unsafe { SHOpenFolderAndSelectItems(folder.0, Some(&names), 0) }
    });
}

/// How Windows names a file or a folder.
struct Id(*const ITEMIDLIST);

impl Id {
    fn of(path: &Path) -> Result<Id> {
        let mut id = std::ptr::null_mut();
        unsafe { SHParseDisplayName(&HSTRING::from(path), None, &mut id, 0, None)? };
        Ok(Id(id))
    }
}

impl Drop for Id {
    fn drop(&mut self) {
        unsafe { ILFree(Some(self.0)) }
    }
}

/// Asks Windows what a file looks like, which takes a moment, and hands the picture over if there is one.
pub fn thumbnail(file: PathBuf, size: u32, done: impl FnOnce(PathBuf, Pixels) + Send + 'static) {
    aside("no picture of a file", move || {
        let pixels = picture(&file, size)?;
        done(file, pixels);
        Ok(())
    });
}

/// Writes what the iPhone shows into a file and into the clipboard, and says where it lies.
pub fn keep(pixels: Pixels, done: impl FnOnce(PathBuf) + Send + 'static) {
    aside("a picture cannot be kept", move || {
        let folder = folder(Folder::Pictures)?;
        std::fs::create_dir_all(&folder)?;
        let file = free(&folder, &format!("iPhone {}.png", stamp()));
        png::save(&file, &pixels)?;
        done(file.clone());
        copy(&file, &std::fs::read(&file)?, &pixels)
    });
}

/// What the file looks like in Explorer: its content if Windows can draw it, else the symbol of its program.
pub fn picture(file: &Path, size: u32) -> Result<Pixels> {
    unsafe {
        let item: IShellItemImageFactory = SHCreateItemFromParsingName(&HSTRING::from(file), None)?;
        let picture = Owned::new(item.GetImage(SIZE { cx: size as i32, cy: size as i32 }, SIIGBF_RESIZETOFIT)?);
        pixels(*picture)
    }
}

unsafe fn pixels(picture: HBITMAP) -> Result<Pixels> {
    unsafe {
        let mut about = BITMAP::default();
        if GetObjectW(picture.into(), size_of::<BITMAP>() as i32, Some((&raw mut about).cast())) == 0 {
            return Err(Error::from_thread());
        }
        let (width, height) = (about.bmWidth, about.bmHeight.abs());
        let mut header = BITMAPINFO { bmiHeader: head(width, -height), ..Default::default() };
        let mut data = vec![0; (width * height * 4) as usize];
        let screen = GetDC(None);
        let lines = GetDIBits(screen, picture, 0, height as u32, Some(data.as_mut_ptr().cast()), &mut header, DIB_RGB_COLORS);
        ReleaseDC(None, screen);
        if lines != height {
            return Err(Error::from_thread());
        }
        // Pictures without transparency leave the opacity at zero, which would make them invisible.
        if data.as_chunks::<4>().0.iter().all(|p| p[3] == 0) {
            data.as_chunks_mut::<4>().0.iter_mut().for_each(|p| p[3] = 255);
        }
        Ok(Pixels { width: width as u32, height: height as u32, data })
    }
}

/// 32 bits for each pixel. A negative height: the first line is the top one.
fn head(width: i32, height: i32) -> BITMAPINFOHEADER {
    let size = size_of::<BITMAPINFOHEADER>() as u32;
    BITMAPINFOHEADER { biSize: size, biWidth: width, biHeight: height, biPlanes: 1, biBitCount: 32, biCompression: BI_RGB.0, ..Default::default() }
}

/// The files as Explorer would hand them over, in all forms that other programs ask for.
pub fn data(files: &[PathBuf]) -> Result<IDataObject> {
    let files = files.iter().map(|f| Id::of(f)).collect::<Result<Vec<_>>>()?;
    let ids: Vec<_> = files.iter().map(|f| f.0).collect();
    unsafe { SHCreateShellItemArrayFromIDLists(&ids)?.BindToHandler(None, &BHID_DataObject) }
}

/// Into the clipboard. Only on a thread with an apartment, like that of the window.
fn copy(file: &Path, png: &[u8], pixels: &Pixels) -> Result<()> {
    let data = offer(file, png, pixels)?;
    unsafe {
        OleSetClipboard(&data)?;
        OleFlushClipboard()
    }
}

/// A picture with its file: the file for programs that take files, the picture for those that take pictures.
pub fn offer(file: &Path, png: &[u8], pixels: &Pixels) -> Result<IDataObject> {
    let data = data(&[file.to_owned()])?;
    let named = |name| unsafe { RegisterClipboardFormatW(name) as u16 };
    put(&data, named(w!("PNG")), png)?;
    put(&data, CF_DIB.0, &bitmap(pixels))?;
    // Windows shall not send it to the other devices of the person over the internet.
    put(&data, named(w!("CanUploadToCloudClipboard")), &[0; 4])?;
    Ok(data)
}

/// As older programs expect it: the last line first.
fn bitmap(pixels: &Pixels) -> Vec<u8> {
    let head = head(pixels.width as i32, pixels.height as i32);
    let mut all = unsafe { std::slice::from_raw_parts((&raw const head).cast::<u8>(), size_of_val(&head)) }.to_vec();
    pixels.data.chunks_exact(pixels.width as usize * 4).rev().for_each(|line| all.extend(line));
    all
}

/// Adds a form to what is handed over.
pub fn put(data: &IDataObject, kind: u16, content: &[u8]) -> Result<()> {
    let form = FORMATETC { cfFormat: kind, ptd: std::ptr::null_mut(), dwAspect: DVASPECT_CONTENT.0, lindex: -1, tymed: TYMED_HGLOBAL.0 as u32 };
    unsafe {
        let memory: HGLOBAL = GlobalAlloc(GMEM_MOVEABLE, content.len())?;
        std::ptr::copy_nonoverlapping(content.as_ptr(), GlobalLock(memory).cast(), content.len());
        let _ = GlobalUnlock(memory);
        let medium = STGMEDIUM { tymed: TYMED_HGLOBAL.0 as u32, u: STGMEDIUM_0 { hGlobal: memory }, pUnkForRelease: Default::default() };
        // From now on it belongs to the receiver.
        data.SetData(&form, &medium, true)
    }
}

/// The person pulls files out of a window of the thread `from`, with the button held down. Windows moves them until
/// the button is released, on a thread of its own: the picture of the iPhone goes on meanwhile. `done` hears whether
/// another program has taken them.
pub fn drag(files: Vec<PathBuf>, from: u32, done: impl FnOnce(bool) + Send + 'static) {
    thread::spawn(move || unsafe {
        let taken = OleInitialize(None).and_then(|()| {
            let here = GetCurrentThreadId();
            // Without this, Windows would not tell this thread that the button is down.
            let _ = AttachThreadInput(here, from, true);
            let effect = data(&files).and_then(|data| SHDoDragDrop(None, &data, None, DROPEFFECT_COPY));
            let _ = AttachThreadInput(here, from, false);
            OleUninitialize();
            effect
        });
        done(match taken {
            Ok(effect) => effect != DROPEFFECT_NONE,
            Err(e) => {
                log::note(&format!("files cannot be dragged: {e}"));
                false
            }
        });
    });
}
