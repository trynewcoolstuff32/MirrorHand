// SPDX-License-Identifier: FSL-1.1-MIT
//! The share choice of Windows, and the choice of files.

use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};

use windows::ApplicationModel::DataTransfer::{DataRequestedEventArgs, DataTransferManager};
use windows::Foundation::TypedEventHandler;
use windows::Storage::{IStorageItem, StorageFile, StorageFolder};
use windows::Win32::Foundation::{E_BOUNDS, HWND};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance, CoTaskMemFree};
use windows::Win32::UI::Shell::{
    FOS_ALLOWMULTISELECT, FOS_FILEMUSTEXIST, FOS_FORCEFILESYSTEM, FileOpenDialog, IDataTransferManagerInterop, IFileOpenDialog, SIGDN_FILESYSPATH,
};
use windows::core::{HSTRING, Interface, Result, factory, implement};
use windows_collections::{IIterable, IIterable_Impl, IIterator, IIterator_Impl};

use crate::home::Shared;

/// A file or a folder.
#[derive(Clone)]
pub struct Item(IStorageItem);

// Both classes of Windows behind it are agile: every thread may use them. The interface alone does not say so.
unsafe impl Send for Item {}
unsafe impl Sync for Item {}

/// A list as Windows wants it.
#[implement(IIterable<IStorageItem>)]
struct List(Vec<Item>);

#[implement(IIterator<IStorageItem>)]
struct Walk(Vec<Item>, AtomicUsize);

impl IIterable_Impl<IStorageItem> for List_Impl {
    fn First(&self) -> Result<IIterator<IStorageItem>> {
        Ok(Walk(self.0.clone(), AtomicUsize::new(0)).into())
    }
}

impl IIterator_Impl<IStorageItem> for Walk_Impl {
    fn Current(&self) -> Result<IStorageItem> {
        self.0.get(self.1.load(Relaxed)).map(|i| i.0.clone()).ok_or_else(|| E_BOUNDS.into())
    }

    fn HasCurrent(&self) -> Result<bool> {
        Ok(self.1.load(Relaxed) < self.0.len())
    }

    fn MoveNext(&self) -> Result<bool> {
        self.1.fetch_add(1, Relaxed);
        self.HasCurrent()
    }

    fn GetMany(&self, places: &mut [Option<IStorageItem>]) -> Result<u32> {
        let from = self.1.fetch_add(places.len(), Relaxed).min(self.0.len());
        let mut count = 0;
        for (place, item) in places.iter_mut().zip(&self.0[from..]) {
            *place = Some(item.0.clone());
            count += 1;
        }
        Ok(count)
    }
}

/// The files as Windows hands them on. Takes a moment, so it does not belong on the thread of a window.
pub fn items(files: &[PathBuf]) -> Result<Vec<Item>> {
    let one = |file: &PathBuf| -> Result<Item> {
        let path = HSTRING::from(file.as_path());
        let item: IStorageItem = if file.is_dir() {
            StorageFolder::GetFolderFromPathAsync(&path)?.join()?.cast()?
        } else {
            StorageFile::GetFileFromPathAsync(&path)?.join()?.cast()?
        };
        Ok(Item(item))
    };
    files.iter().map(one).collect()
}

/// Opens the choice over the window. `tell` hears what becomes of it, on the thread that Windows likes.
pub fn open(window: HWND, title: &str, items: Vec<Item>, tell: impl Fn(Shared) + Send + Sync + 'static) -> Result<Choice> {
    let interop = factory::<DataTransferManager, IDataTransferManagerInterop>()?;
    let manager: DataTransferManager = unsafe { interop.GetForWindow(window)? };
    let (tell, title) = (std::sync::Arc::new(tell), HSTRING::from(title));
    let chosen = tell.clone();
    let chooses = manager.TargetApplicationChosen(&TypedEventHandler::new(move |_, _| {
        chosen(Shared::Chosen);
        Ok(())
    }))?;
    let asks = manager.DataRequested(&TypedEventHandler::new(move |_, args: windows::core::Ref<DataRequestedEventArgs>| {
        let data = args.ok()?.Request()?.Data()?;
        data.Properties()?.SetTitle(&title)?;
        let files: IIterable<IStorageItem> = List(items.clone()).into();
        data.SetStorageItemsReadOnly(&files)?;
        let (done, gone) = (tell.clone(), tell.clone());
        data.ShareCompleted(&TypedEventHandler::new(move |_, _| {
            done(Shared::Done);
            Ok(())
        }))?;
        data.ShareCanceled(&TypedEventHandler::new(move |_, _| {
            gone(Shared::Cancelled);
            Ok(())
        }))?;
        Ok(())
    }))?;
    let choice = Choice { manager, asks, chooses };
    unsafe { interop.ShowShareUIForWindow(window)? };
    Ok(choice)
}

/// While it lives, Windows can ask for the files.
pub struct Choice {
    manager: DataTransferManager,
    asks: i64,
    chooses: i64,
}

impl Drop for Choice {
    fn drop(&mut self) {
        let _ = self.manager.RemoveDataRequested(self.asks);
        let _ = self.manager.RemoveTargetApplicationChosen(self.chooses);
    }
}

/// The person chooses files. Returns when the choice is closed, with nothing if it was cancelled.
pub fn choose(window: HWND) -> Result<Vec<PathBuf>> {
    unsafe {
        let dialog: IFileOpenDialog = CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)?;
        dialog.SetOptions(dialog.GetOptions()? | FOS_ALLOWMULTISELECT | FOS_FILEMUSTEXIST | FOS_FORCEFILESYSTEM)?;
        if dialog.Show(Some(window)).is_err() {
            return Ok(Vec::new());
        }
        let chosen = dialog.GetResults()?;
        let one = |index: u32| -> Result<PathBuf> {
            let name = chosen.GetItemAt(index)?.GetDisplayName(SIGDN_FILESYSPATH)?;
            let path = name.to_hstring();
            CoTaskMemFree(Some(name.0.cast()));
            Ok(PathBuf::from(path.to_os_string()))
        };
        (0..chosen.GetCount()?).map(one).collect()
    }
}
