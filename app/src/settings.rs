// SPDX-License-Identifier: FSL-1.1-MIT
//! What the window remembers. A broken file is no reason not to start: then everything is as on the first day.

use std::path::{Path, PathBuf};
use std::{fs, io};

use serde::{Deserialize, Serialize};

use crate::drawer::Width;

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
#[serde(default)]
pub struct Settings {
    /// Middle of the phone on the desktop, in pixels.
    pub place: Option<(f32, f32)>,
    /// Middle of the mini window.
    pub small_place: Option<(f32, f32)>,
    /// 1: as large as in the design.
    pub size: f32,
    pub on_top: bool,
    /// Ctrl on this keyboard is Cmd for the iPhone.
    pub ctrl_is_cmd: bool,
    /// In landscape the iPhone is held the other way round. It does not tell which side is up.
    pub other_side_up: bool,
    /// An iPhone was connected through Bluetooth before, so it need not be paired again.
    pub paired: bool,
    /// How far the drawer beside the phone is out, and how far it goes at the next click.
    pub drawer: Width,
    pub drawer_opens: Width,
    /// The column with the conversation stands beside the phone.
    pub chat: bool,
}

impl Default for Settings {
    fn default() -> Settings {
        Settings {
            place: None,
            small_place: None,
            size: 1.0,
            on_top: true,
            ctrl_is_cmd: true,
            other_side_up: false,
            paired: false,
            drawer: Width::Closed,
            drawer_opens: Width::Wide,
            chat: false,
        }
    }
}

/// The folder that all parts of MirrorHand share.
pub fn home() -> PathBuf {
    let given = std::env::var_os("MIRRORHAND_HOME").filter(|v| !v.is_empty());
    given.map_or_else(|| PathBuf::from(std::env::var_os("USERPROFILE").unwrap_or_default()).join(".mirrorhand"), PathBuf::from)
}

impl Settings {
    pub fn load(file: &Path) -> Settings {
        let text = fs::read_to_string(file).unwrap_or_default();
        let settings: Settings = serde_json::from_str(&text).unwrap_or_default();
        // Numbers that no window can have, whoever wrote them.
        let sane = |p: &(f32, f32)| p.0.abs() < 1e5 && p.1.abs() < 1e5;
        Settings {
            size: if settings.size.is_finite() { settings.size.clamp(0.4, 3.0) } else { 1.0 },
            place: settings.place.filter(sane),
            small_place: settings.small_place.filter(sane),
            // A click that opens nothing would look broken.
            drawer_opens: if settings.drawer_opens == Width::Closed { Width::Wide } else { settings.drawer_opens },
            ..settings
        }
    }

    /// Writes a new file and lets it take the place of the old one, so that a crash never leaves half a file.
    pub fn save(&self, file: &Path) -> io::Result<()> {
        if let Some(folder) = file.parent() {
            fs::create_dir_all(folder)?;
        }
        let new = file.with_extension("new");
        fs::write(&new, serde_json::to_string_pretty(self)?)?;
        fs::rename(&new, file)
    }
}
