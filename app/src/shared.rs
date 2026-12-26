// SPDX-License-Identifier: FSL-1.1-MIT
//! The settings that all parts of MirrorHand share. The studio and the service write them. The window reads the file,
//! and asks the service when it wants something changed.

use std::fs;
use std::path::PathBuf;
use std::time::SystemTime;

use serde_json::Value;

use crate::anim::Time;
use crate::keys::Shortcuts;
use crate::words::Language;

/// So often the file is looked at.
const EVERY: Time = 2.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Shared {
    /// `None`: that of Windows.
    pub language: Option<Language>,
    /// Windows says when an iPhone has connected.
    pub notify: bool,
    /// An orange frame around the iPhone while an AI works.
    pub ai_frame: bool,
    pub shortcuts: Shortcuts,
}

impl Default for Shared {
    fn default() -> Shared {
        Shared::of(&Value::Null)
    }
}

impl Shared {
    /// What is missing or makes no sense counts as not set, as in all other parts.
    pub fn of(file: &Value) -> Shared {
        Shared {
            language: match file["language"].as_str() {
                Some("de") => Some(Language::German),
                Some("en") => Some(Language::English),
                _ => None,
            },
            notify: file["notify"]["pc"].as_bool().unwrap_or(true),
            ai_frame: file["ai_frame"].as_bool().unwrap_or(true),
            shortcuts: Shortcuts::of(&file["shortcuts"]),
        }
    }
}

/// Notices when somebody has changed them.
pub struct Watch {
    file: PathBuf,
    /// When the file was written that was read last.
    written: Option<SystemTime>,
    next: Time,
}

impl Watch {
    pub fn new(file: PathBuf) -> Watch {
        Watch { file, written: None, next: 0.0 }
    }

    /// The settings, if the file is not the one from last time.
    pub fn look(&mut self, now: Time) -> Option<Shared> {
        if now < self.next {
            return None;
        }
        self.next = now + EVERY;
        let written = fs::metadata(&self.file).and_then(|m| m.modified()).ok();
        if written == self.written {
            return None;
        }
        let text = if written.is_some() { fs::read(&self.file).ok()? } else { Vec::new() }; // busy: again in a moment
        self.written = written;
        Some(Shared::of(&serde_json::from_slice(&text).unwrap_or_default()))
    }
}
