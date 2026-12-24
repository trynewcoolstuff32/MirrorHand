// SPDX-License-Identifier: FSL-1.1-MIT
//! Files that a person drags from another program over the iPhone.

use std::cell::Cell;
use std::path::PathBuf;
use std::rc::Rc;

use windows::Win32::Foundation::{HWND, POINT, POINTL};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance, IDataObject};
use windows::Win32::System::Ole::{DROPEFFECT, DROPEFFECT_COPY, DROPEFFECT_NONE, IDropTarget, IDropTarget_Impl, RegisterDragDrop, RevokeDragDrop};
use windows::Win32::System::SystemServices::MODIFIERKEYS_FLAGS;
use windows::Win32::UI::Shell::{CLSID_DragDropHelper, IDropTargetHelper};
use windows::core::{Ref, Result, implement};

use super::input::{Event, note};
use crate::content;
use crate::geometry::{Point, point};

/// Windows calls it only on the thread that has registered it. The compiler cannot know that.
#[implement(IDropTarget, Agile = false)]
struct Target(Here);

unsafe impl Send for Here {}
unsafe impl Sync for Here {}

struct Here {
    window: HWND,
    /// Shows the files under the pointer, as every window of Windows does.
    pictures: Option<IDropTargetHelper>,
    open: Rc<Cell<bool>>,
    fits: Cell<bool>,
    folder: PathBuf,
    picture: &'static str,
}

/// From now on the window hears of files that are dragged over it. `open` says at any time whether it takes them,
/// `folder` is for files that do not exist yet, `picture` is what a picture without a name is called.
pub fn accept(window: HWND, open: Rc<Cell<bool>>, folder: PathBuf, picture: &'static str) -> Result<()> {
    unsafe {
        let pictures = CoCreateInstance(&CLSID_DragDropHelper, None, CLSCTX_INPROC_SERVER).ok();
        let target: IDropTarget = Target(Here { window, pictures, open, fits: Cell::new(false), folder, picture }).into();
        RegisterDragDrop(window, &target)
    }
}

/// Before the window goes. Otherwise Windows keeps what `accept` has given it.
pub fn refuse(window: HWND) {
    let _ = unsafe { RevokeDragDrop(window) };
}

fn place(at: &POINTL) -> (POINT, Point) {
    (POINT { x: at.x, y: at.y }, point(at.x as f32 + 0.5, at.y as f32 + 0.5))
}

impl Here {
    /// Only ever a copy: with «move» the other program would delete its files.
    fn answer(&self, effect: *mut DROPEFFECT) -> DROPEFFECT {
        let copy = unsafe { *effect } & DROPEFFECT_COPY;
        let answer = if self.fits.get() && self.open.get() { copy } else { DROPEFFECT_NONE };
        unsafe { *effect = answer };
        answer
    }

    fn over(&self, at: Point, answer: DROPEFFECT) {
        note(Event::Drag((answer != DROPEFFECT_NONE).then_some(at)));
    }
}

impl IDropTarget_Impl for Target_Impl {
    fn DragEnter(&self, data: Ref<IDataObject>, _: MODIFIERKEYS_FLAGS, at: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        let data = data.ok()?;
        self.0.fits.set(content::fits(data));
        let (pixel, at) = place(at);
        let answer = self.0.answer(effect);
        self.0.over(at, answer);
        self.0.pictures.iter().for_each(|p| _ = unsafe { p.DragEnter(self.0.window, data, &pixel, answer) });
        Ok(())
    }

    fn DragOver(&self, _: MODIFIERKEYS_FLAGS, at: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        let (pixel, at) = place(at);
        let answer = self.0.answer(effect);
        self.0.over(at, answer);
        self.0.pictures.iter().for_each(|p| _ = unsafe { p.DragOver(&pixel, answer) });
        Ok(())
    }

    fn DragLeave(&self) -> Result<()> {
        note(Event::Drag(None));
        self.0.pictures.iter().for_each(|p| _ = unsafe { p.DragLeave() });
        Ok(())
    }

    fn Drop(&self, data: Ref<IDataObject>, _: MODIFIERKEYS_FLAGS, at: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        let data = data.ok()?;
        let (pixel, at) = place(at);
        let answer = self.0.answer(effect);
        self.0.pictures.iter().for_each(|p| _ = unsafe { p.Drop(data, &pixel, answer) });
        note(Event::Drag(None));
        if answer != DROPEFFECT_NONE {
            note(Event::Drop(content::take(data, &self.0.folder, self.0.picture), at));
        }
        Ok(())
    }
}
