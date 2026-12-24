// SPDX-License-Identifier: FSL-1.1-MIT
//! What other programs drop or copy, in all the forms they offer it. No test touches the clipboard of this PC.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, SystemTime};

use mirrorhand::content::{Content, fits, free, take, tidy};
use mirrorhand::png::{self, Pixels};
use mirrorhand::shell;
use windows::Win32::Foundation::{DV_E_FORMATETC, E_NOTIMPL, S_OK};
use windows::Win32::System::Com::{
    FORMATETC, IAdviseSink, IDataObject, IDataObject_Impl, IEnumFORMATETC, IEnumSTATDATA, STGMEDIUM, STGMEDIUM_0, TYMED_HGLOBAL, TYMED_ISTREAM,
};
use windows::Win32::System::DataExchange::RegisterClipboardFormatW;
use windows::Win32::System::Memory::{GMEM_MOVEABLE, GlobalAlloc, GlobalLock, GlobalUnlock};
use windows::Win32::System::Ole::{CF_DIB, CF_UNICODETEXT, OleInitialize, OleUninitialize};
use windows::Win32::UI::Shell::{CFSTR_FILECONTENTS, CFSTR_FILEDESCRIPTORW, FILEDESCRIPTORW, SHCreateMemStream};
use windows::core::{BOOL, HRESULT, PCWSTR, Ref, Result, implement, w};

/// This thread takes part in what programs exchange, and has a folder of its own.
struct Place(PathBuf);

impl Place {
    fn new() -> Place {
        static NUMBER: AtomicU32 = AtomicU32::new(0);
        let name = format!("mirrorhand-content-{}-{}", std::process::id(), NUMBER.fetch_add(1, Ordering::Relaxed));
        let folder = std::env::temp_dir().join(name);
        std::fs::create_dir_all(&folder).unwrap();
        unsafe { OleInitialize(None).unwrap() };
        Place(folder)
    }

    /// Where the window writes what has no file yet.
    fn outbox(&self) -> PathBuf {
        self.0.join("outbox")
    }

    fn file(&self, name: &str, content: &[u8]) -> PathBuf {
        let file = self.0.join(name);
        std::fs::write(&file, content).unwrap();
        file
    }

    fn take(&self, data: &IDataObject) -> Content {
        take(data, &self.outbox(), "Bild")
    }
}

impl Drop for Place {
    fn drop(&mut self) {
        unsafe { OleUninitialize() };
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn named(name: PCWSTR) -> u16 {
    unsafe { RegisterClipboardFormatW(name) as u16 }
}

enum Form {
    Memory(Vec<u8>),
    Stream(Vec<u8>),
}

/// Another program that offers something: the kind of each form, and which file of several it is.
#[implement(IDataObject)]
struct Offer(Vec<(u16, i32, Form)>);

impl Offer {
    fn of(forms: Vec<(u16, i32, Form)>) -> IDataObject {
        Offer(forms).into()
    }

    fn one(kind: u16, content: &[u8]) -> IDataObject {
        Offer::of(vec![(kind, -1, Form::Memory(content.to_vec()))])
    }

    fn find(&self, wanted: *const FORMATETC) -> Option<&Form> {
        let wanted = unsafe { &*wanted };
        self.0.iter().find(|(kind, index, _)| *kind == wanted.cfFormat && *index == wanted.lindex).map(|f| &f.2)
    }
}

#[allow(non_snake_case)]
impl IDataObject_Impl for Offer_Impl {
    fn GetData(&self, wanted: *const FORMATETC) -> Result<STGMEDIUM> {
        let medium = |tymed: i32, u| STGMEDIUM { tymed: tymed as u32, u, pUnkForRelease: Default::default() };
        match self.find(wanted).ok_or(DV_E_FORMATETC)? {
            Form::Memory(content) => unsafe {
                let memory = GlobalAlloc(GMEM_MOVEABLE, content.len())?;
                std::ptr::copy_nonoverlapping(content.as_ptr(), GlobalLock(memory).cast(), content.len());
                let _ = GlobalUnlock(memory);
                Ok(medium(TYMED_HGLOBAL.0, STGMEDIUM_0 { hGlobal: memory }))
            },
            Form::Stream(content) => {
                let stream = unsafe { SHCreateMemStream(Some(content)) };
                Ok(medium(TYMED_ISTREAM.0, STGMEDIUM_0 { pstm: std::mem::ManuallyDrop::new(stream) }))
            }
        }
    }

    fn QueryGetData(&self, wanted: *const FORMATETC) -> HRESULT {
        if self.find(wanted).is_some() { S_OK } else { DV_E_FORMATETC }
    }

    fn GetDataHere(&self, _: *const FORMATETC, _: *mut STGMEDIUM) -> Result<()> {
        Err(E_NOTIMPL.into())
    }

    fn GetCanonicalFormatEtc(&self, _: *const FORMATETC, _: *mut FORMATETC) -> HRESULT {
        E_NOTIMPL
    }

    fn SetData(&self, _: *const FORMATETC, _: *const STGMEDIUM, _: BOOL) -> Result<()> {
        Err(E_NOTIMPL.into())
    }

    fn EnumFormatEtc(&self, _: u32) -> Result<IEnumFORMATETC> {
        Err(E_NOTIMPL.into())
    }

    fn DAdvise(&self, _: *const FORMATETC, _: u32, _: Ref<IAdviseSink>) -> Result<u32> {
        Err(E_NOTIMPL.into())
    }

    fn DUnadvise(&self, _: u32) -> Result<()> {
        Err(E_NOTIMPL.into())
    }

    fn EnumDAdvise(&self) -> Result<IEnumSTATDATA> {
        Err(E_NOTIMPL.into())
    }
}

fn letters(text: &str) -> Vec<u8> {
    text.encode_utf16().chain([0]).flat_map(u16::to_le_bytes).collect()
}

/// Files that only come into being when somebody takes them, such as the attachments of a mail.
fn promise(files: &[(&str, u32, Option<Form>)]) -> Vec<(u16, i32, Form)> {
    let mut list = (files.len() as u32).to_le_bytes().to_vec();
    for (name, attributes, _) in files {
        let mut one = FILEDESCRIPTORW { dwFileAttributes: *attributes, ..Default::default() };
        let mut letters = [0; 260];
        letters.iter_mut().zip(name.encode_utf16()).for_each(|(to, from)| *to = from);
        one.cFileName = letters;
        list.extend(unsafe { std::slice::from_raw_parts((&raw const one).cast::<u8>(), size_of::<FILEDESCRIPTORW>()) });
    }
    vec![(named(CFSTR_FILEDESCRIPTORW), -1, Form::Memory(list))]
}

fn with_contents(files: Vec<(&str, u32, Option<Form>)>) -> IDataObject {
    let mut forms = promise(&files);
    let contents = files.into_iter().enumerate().filter_map(|(i, f)| f.2.map(|form| (named(CFSTR_FILECONTENTS), i as i32, form)));
    forms.extend(contents);
    Offer::of(forms)
}

fn read(files: &Content) -> Vec<(String, Vec<u8>)> {
    let Content::Files(files) = files else { panic!("{files:?}") };
    files.iter().map(|f| (f.file_name().unwrap().to_string_lossy().into_owned(), std::fs::read(f).unwrap())).collect()
}

/// Red, green, blue and half of white.
fn pixels() -> Pixels {
    let data = [[0, 0, 255, 255], [0, 255, 0, 255], [255, 0, 0, 255], [128, 128, 128, 128]].concat();
    Pixels { width: 2, height: 2, data }
}

#[test]
fn files_are_taken_where_they_lie() {
    let place = Place::new();
    let files = [place.file("Grüsse.txt", b"a"), place.file("b (1).pdf", b"b")];
    // As Explorer hands them over.
    let data = shell::data(&files).unwrap();
    assert!(fits(&data));
    assert_eq!(place.take(&data), Content::Files(files.to_vec()));
    assert!(!place.outbox().exists(), "nothing is copied");
}

#[test]
fn text_comes_with_simple_line_ends() {
    let place = Place::new();
    let data = Offer::one(CF_UNICODETEXT.0, &letters("Grüsse\r\naus Bern 🏔"));
    assert!(fits(&data));
    assert_eq!(place.take(&data), Content::Text("Grüsse\naus Bern 🏔".into()));
    // Some programs hand over more memory than text.
    let data = Offer::one(CF_UNICODETEXT.0, &[letters("kurz"), vec![0x41; 9]].concat());
    assert_eq!(place.take(&data), Content::Text("kurz".into()));
}

#[test]
fn a_table_is_text_and_not_its_picture() {
    let place = Place::new();
    let picture = (named(w!("PNG")), -1, Form::Memory(b"\x89PNG".to_vec()));
    let data = Offer::of(vec![picture, (CF_UNICODETEXT.0, -1, Form::Memory(letters("1\t2")))]);
    assert_eq!(place.take(&data), Content::Text("1\t2".into()));
}

#[test]
fn a_picture_gets_a_file() {
    let place = Place::new();
    let sample = place.0.join("sample.png");
    png::save(&sample, &pixels()).unwrap();
    let content = std::fs::read(&sample).unwrap();
    let data = Offer::one(named(w!("PNG")), &content);
    assert!(fits(&data));
    assert_eq!(read(&place.take(&data)), [("Bild.png".to_owned(), content.clone())]);
    assert_eq!(read(&place.take(&data))[0].0, "Bild (2).png", "the first one may still be on its way");
}

/// A bitmap as programs of the last century copy it, in some of the kinds there are.
#[test]
fn a_bitmap_without_a_file_becomes_a_picture() {
    let head = |bits: u16, compression: u32, colors: u32, size: u32| {
        let mut h = 40u32.to_le_bytes().to_vec();
        h.extend(2i32.to_le_bytes());
        h.extend(2i32.to_le_bytes());
        h.extend(1u16.to_le_bytes());
        h.extend(bits.to_le_bytes());
        for n in [compression, size, 0, 0, colors, 0] {
            h.extend(n.to_le_bytes());
        }
        h
    };
    // The last line comes first: blue and white, then red and green.
    let full = [head(24, 0, 0, 16), vec![255, 0, 0, 255, 255, 255, 0, 0], vec![0, 0, 255, 0, 255, 0, 0, 0]].concat();
    let palette = [[0, 0, 255, 0], [0, 255, 0, 0], [255, 0, 0, 0], [255, 255, 255, 0]].concat();
    let few = [head(8, 0, 4, 8), palette, vec![2, 3, 0, 0], vec![0, 1, 0, 0]].concat();
    let masks: Vec<u8> = [0x00FF_0000u32, 0xFF00, 0xFF].iter().flat_map(|m| m.to_le_bytes()).collect();
    let rows = [[255, 0, 0, 0], [255, 255, 255, 0], [0, 0, 255, 0], [0, 255, 0, 0]].concat();
    let masked = [head(32, 3, 0, 16), masks, rows].concat();
    let colors = [[0, 0, 255], [0, 255, 0], [255, 0, 0], [255, 255, 255]];
    for (name, bitmap) in [("24 bits", full), ("palette", few), ("masks", masked)] {
        let place = Place::new();
        let data = Offer::one(CF_DIB.0, &bitmap);
        let Content::Files(files) = place.take(&data) else { panic!("{name}: nothing") };
        let picture = png::load(&files[0]).unwrap();
        let got: Vec<[u8; 3]> = picture.data.as_chunks::<4>().0.iter().map(|p| [p[0], p[1], p[2]]).collect();
        assert_eq!((picture.width, picture.height, &got[..]), (2, 2, &colors[..]), "{name}");
        assert_eq!(std::fs::read_dir(place.outbox()).unwrap().count(), 1, "nothing else is left behind");
    }
}

#[test]
fn files_that_do_not_exist_yet_are_written() {
    let place = Place::new();
    let long: Vec<u8> = (0..700_000u32).map(|i| i as u8).collect();
    let data = with_contents(vec![
        ("Rechnung.pdf", 0, Some(Form::Memory(b"%PDF".to_vec()))),
        ("Ordner", 0x10, None),
        (r"Ordner\Film.mov", 0, Some(Form::Stream(long.clone()))),
        ("fehlt.txt", 0, None),
        ("Rechnung.pdf", 0, Some(Form::Memory(b"zwei".to_vec()))),
    ]);
    assert!(fits(&data));
    let got = read(&place.take(&data));
    let names: Vec<&str> = got.iter().map(|f| f.0.as_str()).collect();
    assert_eq!(names, ["Rechnung.pdf", "Film.mov", "Rechnung (2).pdf"]);
    assert_eq!((&got[0].1[..], &got[2].1[..]), (&b"%PDF"[..], &b"zwei"[..]));
    assert!(got[1].1 == long, "all of a large one");
    assert!(!place.outbox().join("fehlt.txt").exists());
}

/// The names come from another program, perhaps from a mail of a stranger.
#[test]
fn no_name_leads_out_of_the_folder() {
    let place = Place::new();
    let names = [r"..\..\Start.lnk", "C:/Windows/x.dll", "..", "a:b|c?.txt", "", "nul\u{1}.txt "];
    let data = with_contents(names.iter().map(|n| (*n, 0, Some(Form::Memory(b"x".to_vec())))).collect());
    let Content::Files(files) = place.take(&data) else { panic!() };
    assert_eq!(files.len(), names.len());
    assert!(files.iter().all(|f| f.parent() == Some(&place.outbox())), "{files:?}");
    let names: Vec<_> = files.iter().map(|f| f.file_name().unwrap().to_string_lossy().into_owned()).collect();
    assert_eq!(names, ["Start.lnk", "x.dll", "_", "a_b_c_.txt", "_ (2)", "nul_.txt"]);
    assert_eq!(std::fs::read_dir(&place.0).unwrap().count(), 1);
}

#[test]
fn what_nobody_can_use_is_nothing() {
    let place = Place::new();
    let strange = Offer::one(named(w!("MirrorHand Test")), b"?");
    assert!(!fits(&strange));
    assert_eq!(place.take(&strange), Content::Nothing);
    for broken in [
        Offer::one(CF_DIB.0, &[1, 2, 3]),
        Offer::one(CF_DIB.0, &[7; 200]),
        Offer::one(CF_UNICODETEXT.0, &[0, 0]),
        Offer::one(named(CFSTR_FILEDESCRIPTORW), &[255; 4]),
        Offer::one(named(CFSTR_FILEDESCRIPTORW), &[1]),
    ] {
        assert_eq!(place.take(&broken), Content::Nothing);
    }
}

#[test]
fn a_new_file_never_replaces_an_old_one() {
    let place = Place::new();
    assert_eq!(free(&place.0, "a.b.txt"), place.0.join("a.b.txt"));
    place.file("a.b.txt", b"");
    place.file("a.b (2).txt", b"");
    assert_eq!(free(&place.0, "a.b.txt"), place.0.join("a.b (3).txt"));
    place.file("LIESMICH", b"");
    assert_eq!(free(&place.0, "LIESMICH"), place.0.join("LIESMICH (2)"));
}

#[test]
fn what_was_only_written_to_be_sent_is_gone_after_a_day() {
    let place = Place::new();
    let (old, new) = (place.file("old.png", b""), place.file("new.png", b""));
    let yesterday = SystemTime::now() - Duration::from_secs(25 * 3600);
    std::fs::File::options().write(true).open(&old).unwrap().set_modified(yesterday).unwrap();
    tidy(&place.0);
    assert!(!old.exists() && new.exists());
    tidy(Path::new(r"C:\there is no such folder"));
}

// ---- What this program hands over itself

#[test]
fn a_picture_goes_into_the_hands_of_others_as_file_and_as_picture() {
    let place = Place::new();
    let file = place.0.join("iPhone.png");
    png::save(&file, &pixels()).unwrap();
    let data = shell::offer(&file, &std::fs::read(&file).unwrap(), &pixels()).unwrap();
    assert_eq!(place.take(&data), Content::Files(vec![file.clone()]));
    // Paint and Word ask for a bitmap, browsers for a PNG.
    let form = |kind| FORMATETC { cfFormat: kind, dwAspect: 1, lindex: -1, tymed: TYMED_HGLOBAL.0 as u32, ..Default::default() };
    for kind in [CF_DIB.0, named(w!("PNG")), named(w!("CanUploadToCloudClipboard"))] {
        assert_eq!(unsafe { data.QueryGetData(&form(kind)) }, S_OK);
    }
    let bitmap = unsafe { data.GetData(&form(CF_DIB.0)).unwrap() };
    let start = unsafe { std::slice::from_raw_parts(GlobalLock(bitmap.u.hGlobal).cast::<u8>(), 44) };
    assert_eq!((&start[4..12], &start[40..44]), (&[2, 0, 0, 0, 2, 0, 0, 0][..], &[255, 0, 0, 255][..]), "2 x 2, the last line first");
}

#[test]
fn windows_draws_a_small_picture_of_a_file() {
    let place = Place::new();
    let file = place.0.join("photo.png");
    let red = Pixels { width: 400, height: 200, data: [0, 0, 255, 255].repeat(400 * 200) };
    png::save(&file, &red).unwrap();
    let small = shell::picture(&file, 64).unwrap();
    assert!(small.width == 64 && small.height == 32, "{} x {}", small.width, small.height);
    let at = (16 * 64 + 32) * 4;
    assert!(small.data[at] < 12 && small.data[at + 2] > 243 && small.data[at + 3] == 255, "{:?}", &small.data[at..at + 4]);
    // A file that nobody can draw has the symbol of its program.
    let other = shell::picture(&place.file("notes.mirrorhandtest", b"x"), 64).unwrap();
    assert!(other.data.as_chunks::<4>().0.iter().any(|p| p[3] > 0));
    assert!(shell::picture(&place.0.join("missing.png"), 64).is_err());
}

#[test]
fn pictures_have_a_folder_of_their_own_and_a_name_that_sorts() {
    let folder = shell::folder(shell::Folder::Pictures).unwrap();
    assert!(folder.is_absolute() && folder.ends_with("MirrorHand"));
    assert_ne!(folder, shell::folder(shell::Folder::Videos).unwrap());
    let stamp = shell::stamp();
    let digits: Vec<usize> = stamp.split([' ', '-', '.']).map(str::len).collect();
    assert_eq!(digits, [4, 2, 2, 2, 2, 2], "{stamp}");
}
