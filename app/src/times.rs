// SPDX-License-Identifier: FSL-1.1-MIT
//! When the window did what, for finding out where a picture or a touch waits. Only a program that was built with
//! `--features times` writes this down, into `times.txt` in its folder. `examples/measure` reads it.

use std::cell::RefCell;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::clock;

thread_local! {
    static LINES: RefCell<(PathBuf, String)> = RefCell::default();
}

pub fn open(folder: &Path) {
    if cfg!(feature = "times") {
        LINES.with_borrow_mut(|(file, _)| *file = folder.join("times.txt"));
    }
}

/// One step, with a number that says which picture or window it was about.
#[inline]
pub fn mark(what: &str, which: u64) {
    if cfg!(feature = "times") {
        LINES.with_borrow_mut(|(_, lines)| lines.push_str(&format!("{} {what} {which}\n", clock::nanos())));
    }
}

/// Now and then, when there is nothing else to do.
pub fn save(least: usize) {
    if cfg!(feature = "times") {
        LINES.with_borrow_mut(|(file, lines)| {
            if lines.len() > least {
                let _ = OpenOptions::new().create(true).append(true).open(file).and_then(|mut f| f.write_all(lines.as_bytes()));
                lines.clear();
            }
        });
    }
}
