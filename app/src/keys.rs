// SPDX-License-Identifier: FSL-1.1-MIT
//! From the keys of this PC to a keyboard the iPhone believes in.
//!
//! Keys go through as physical keys: the iPhone applies its own layout, repeats held keys itself and knows shortcuts.
//! Only the third level (AltGr) differs between Windows and Apple, there the finished character is sent instead.

use serde_json::Value;

use crate::words::Words;

/// One message from Windows. `scan` has 0x100 added for the keys of the extended block.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Key {
    pub scan: u16,
    pub code: u16,
    pub down: bool,
    /// The right Alt key of a layout that types more characters with it.
    pub altgr: bool,
}

/// Shortcuts of the window itself.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Shortcut {
    Home,
    Apps,
    Search,
    Lock,
    VolumeUp,
    VolumeDown,
    Larger,
    Smaller,
    Original,
    /// As large as the monitor allows.
    Largest,
    ControlCenter,
    /// The other landscape side is up.
    Turn,
    /// Opens the drawer beside the phone for the keyboard, and closes it.
    Tools,
    /// What this PC has in its clipboard, on the iPhone.
    Paste,
    /// Keeps what the iPhone shows as a picture.
    Photo,
    /// Copies on the iPhone and brings it to this PC.
    Fetch,
    /// Opens the conversation with the AI beside the phone, and closes it.
    Chat,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Act {
    /// All keys that are down now: modifiers as bits, the others as HID usages.
    Keys(u8, Vec<u8>),
    Text(String),
    Shortcut(Shortcut),
    /// Windows shall say which character this key types; it comes back through `character`.
    Translate,
}

/// A key with its modifiers, as people choose it in the settings: `Ctrl+Shift+H`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Combo {
    /// As Windows counts them for keys that work everywhere: Alt 1, Ctrl 2, Shift 4, Windows 8.
    pub mods: u32,
    /// The virtual key code.
    pub key: u32,
}

const MODS: [(&str, u32); 4] = [("Win", 8), ("Ctrl", 2), ("Alt", 1), ("Shift", 4)];
const VK_SPACE: u32 = 0x20;
const VK_F1: u32 = 0x70;

impl Combo {
    /// `None` if it makes no sense, or if it would take a plain letter away from every text.
    pub fn parse(text: &str) -> Option<Combo> {
        let mut parts: Vec<&str> = text.split('+').collect();
        let name = parts.pop()?;
        let mods = parts.iter().try_fold(0, |all, part| MODS.iter().find(|m| m.0 == *part).map(|m| all | m.1))?;
        let key = match name.as_bytes() {
            [c] if c.is_ascii_uppercase() || c.is_ascii_digit() => u32::from(*c),
            [b'F', digits @ ..] => VK_F1 - 1 + str::from_utf8(digits).ok()?.parse::<u32>().ok().filter(|n| (1..=24).contains(n))?,
            b"Space" => VK_SPACE,
            _ => return None,
        };
        (mods & !4 != 0 || key >= VK_F1).then_some(Combo { mods, key })
    }

    /// As menus write it.
    pub fn text(self, words: &Words) -> String {
        let name = |(name, bit): &(&'static str, u32)| match bit {
            2 => words.ctrl,
            4 => words.shift,
            _ => name,
        };
        let key = match self.key {
            VK_SPACE => words.space.to_owned(),
            VK_F1.. => format!("F{}", self.key - VK_F1 + 1),
            letter => char::from(letter as u8).to_string(),
        };
        let mods = MODS.iter().filter(|m| self.mods & m.1 != 0).map(|m| name(m).to_owned());
        mods.chain([key]).collect::<Vec<_>>().join(" ")
    }
}

/// The keys of the window that the person can choose. `None`: none, so that they reach the iPhone.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Shortcuts {
    /// Shows and hides the window from everywhere.
    pub window: Option<Combo>,
    chosen: [Option<Combo>; CHOICES.len()],
}

/// Their names in the settings, and the keys until somebody chooses others: those of iPhone Mirroring, with Ctrl in
/// place of Cmd. The first one counts if two have the same keys. So what is new comes last: the person may have given its
/// keys to something else already.
const CHOICES: [(Shortcut, &str, &str); 7] = [
    (Shortcut::Home, "home", "Ctrl+1"),
    (Shortcut::Apps, "apps", "Ctrl+2"),
    (Shortcut::Search, "search", "Ctrl+3"),
    (Shortcut::Lock, "lock", "F4"),
    (Shortcut::VolumeDown, "quieter", "F5"),
    (Shortcut::VolumeUp, "louder", "F6"),
    (Shortcut::ControlCenter, "control", "Ctrl+4"),
];

impl Default for Shortcuts {
    fn default() -> Shortcuts {
        Shortcuts::of(&Value::Null)
    }
}

impl Shortcuts {
    /// `chosen`: the names above with a combination each, or an empty text for none.
    pub fn of(chosen: &Value) -> Shortcuts {
        let combo = |name: &str, usual: &str| match chosen[name].as_str() {
            Some("") => None,
            text => text.and_then(Combo::parse).or_else(|| Combo::parse(usual)),
        };
        Shortcuts { window: combo("window", "Alt+I"), chosen: CHOICES.map(|(_, name, usual)| combo(name, usual)) }
    }

    pub fn keys(&self, shortcut: Shortcut) -> Option<Combo> {
        self.chosen[CHOICES.iter().position(|c| c.0 == shortcut)?]
    }

    /// `mods` as the iPhone knows them.
    fn find(&self, code: u16, mods: u8) -> Option<Shortcut> {
        let bit = |held: u8, bit: u32| if mods & held == 0 { 0 } else { bit };
        let pressed = Combo { mods: bit(ALT, 1) | bit(CTRL, 2) | bit(SHIFT, 4) | bit(CMD, 8), key: code.into() };
        self.chosen.iter().position(|c| *c == Some(pressed)).map(|i| CHOICES[i].0)
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Layout {
    pub ctrl_is_cmd: bool,
    /// The key left of the 1 types «`», as on American and British keyboards. On the others Apple has it and the key
    /// next to the left shift key the other way round.
    pub accent_left_of_one: bool,
    pub shortcuts: Shortcuts,
}

const CTRL: u8 = 0x11;
const SHIFT: u8 = 0x22;
const ALT: u8 = 0x44;
pub const CMD: u8 = 0x88;

const KEY_TAB: u8 = 0x2B;
/// The keys V, C and X, as the iPhone knows them.
pub const PASTE: u8 = 0x19;
pub const COPY: [u8; 2] = [0x06, 0x1B];
/// The left Cmd key as a bit.
pub const LEFT_CMD: u8 = 0x08;
/// A keyboard report has room for six keys.
const ROOM: usize = 6;

/// Virtual key codes of Windows that matter here.
const VK_PACKET: u16 = 0xE7;
const VK_NUMPAD: std::ops::RangeInclusive<u16> = 0x60..=0x69;
const VK_DECIMAL: u16 = 0x6E;

#[derive(Clone, Debug, Default)]
pub struct Keyboard {
    /// Scan code and usage of the keys that are down. Released by scan code: the usage may have changed meanwhile.
    down: Vec<(u16, u8)>,
    mods: u8,
    sent: (u8, Vec<u8>),
    altgr: bool,
    /// The next characters from Windows are for the iPhone.
    wants_text: bool,
    /// An accent of the third level waits for its letter.
    accent: bool,
    first_half: Option<u16>,
}

impl Keyboard {
    pub fn key(&mut self, key: Key, layout: Layout) -> Vec<Act> {
        if key.code == VK_PACKET {
            self.wants_text = true;
            return if key.down { vec![Act::Translate] } else { Vec::new() };
        }
        if key.altgr {
            self.altgr = key.down;
            return Vec::new();
        }
        let Some(usage) = usage(key, layout) else { return Vec::new() };
        if usage >= 0xE0 {
            let bit = 1 << (usage - 0xE0);
            self.mods = if key.down { self.mods | bit } else { self.mods & !bit };
            return self.report(layout);
        }
        let held = self.down.iter().position(|k| k.0 == key.scan);
        match held {
            Some(i) if !key.down => {
                self.down.remove(i);
                return self.report(layout);
            }
            None if key.down => {}
            // Windows repeats held keys, the iPhone does so by itself. And a shortcut of the window was never sent.
            _ => return Vec::new(),
        }
        if self.altgr || self.accent {
            (self.wants_text, self.accent) = (true, false);
            return vec![Act::Translate];
        }
        self.wants_text = false;
        let chosen = layout.shortcuts.find(key.code, self.mods);
        if let Some(shortcut) = chosen.or_else(|| shortcut(usage, self.mods, layout)) {
            let mut acts = self.release();
            acts.push(Act::Shortcut(shortcut));
            return acts;
        }
        if self.down.len() < ROOM {
            self.down.push((key.scan, usage));
        }
        self.report(layout)
    }

    /// A character from Windows, as UTF-16. `accent`: it waits for the letter it belongs to.
    pub fn character(&mut self, unit: u16, accent: bool) -> Vec<Act> {
        if !self.wants_text {
            return Vec::new();
        }
        if accent {
            self.accent = true;
            return Vec::new();
        }
        let units = [self.first_half.take().unwrap_or(0), unit];
        if (0xD800..0xDC00).contains(&unit) {
            self.first_half = Some(unit);
            return Vec::new();
        }
        let text = String::from_utf16_lossy(if units[0] == 0 { &units[1..] } else { &units });
        if text.chars().any(char::is_control) { Vec::new() } else { vec![Act::Text(text)] }
    }

    /// Lets go of everything the iPhone thinks is pressed.
    pub fn release(&mut self) -> Vec<Act> {
        self.down.clear();
        let was = std::mem::take(&mut self.sent);
        if was == self.sent { Vec::new() } else { vec![Act::Keys(0, Vec::new())] }
    }

    /// The window lost the focus or the connection broke: what is held now will never be reported as released.
    pub fn forget(&mut self) {
        *self = Keyboard::default();
    }

    fn report(&mut self, layout: Layout) -> Vec<Act> {
        let mut mods = self.mods;
        // Cmd+Tab does nothing on an iPhone, but Ctrl+Tab changes the tab in Safari, as everybody expects.
        if layout.ctrl_is_cmd && self.down.iter().all(|k| k.1 != KEY_TAB) {
            mods = mods & !CTRL | (mods & CTRL) << 3;
        }
        let now = (mods, self.down.iter().map(|k| k.1).collect());
        if now == self.sent {
            return Vec::new();
        }
        self.sent = now.clone();
        vec![Act::Keys(now.0, now.1)]
    }
}

/// The keys of the window that are always the same. The iPhone itself has no use for the function keys.
fn shortcut(usage: u8, mods: u8, layout: Layout) -> Option<Shortcut> {
    let ctrl = mods & CTRL != 0 && mods & (ALT | CMD) == 0;
    Some(match usage {
        PASTE if ctrl && mods & SHIFT == 0 && layout.ctrl_is_cmd => Shortcut::Paste,
        0x16 if ctrl && mods & SHIFT != 0 => Shortcut::Photo,
        0x0E if ctrl && mods & SHIFT == 0 => Shortcut::Chat,
        0x06 if ctrl && mods & SHIFT != 0 && layout.ctrl_is_cmd => Shortcut::Fetch,
        0x27 | 0x62 if ctrl => Shortcut::Original,
        0x26 | 0x61 if ctrl => Shortcut::Largest,
        0x57 if ctrl => Shortcut::Larger,
        0x2D | 0x56 if ctrl => Shortcut::Smaller,
        0x3A if mods == 0 => Shortcut::Home,
        0x3B if mods == 0 => Shortcut::Apps,
        0x3C if mods == 0 => Shortcut::Search,
        0x42 if mods == 0 => Shortcut::Tools,
        0x45 if mods == 0 => Shortcut::Turn,
        _ => return None,
    })
}

/// The HID usage of a key (keyboard page). 0 in the tables: no such key.
fn usage(key: Key, layout: Layout) -> Option<u8> {
    let usage = match key.scan {
        0x29 if !layout.accent_left_of_one => 0x64,
        0x56 if !layout.accent_left_of_one => 0x35,
        // The number pad types digits only with Num Lock. An iPhone does not know Num Lock and always would.
        0x47..=0x53 if ![0x4A, 0x4E].contains(&key.scan) && !VK_NUMPAD.contains(&key.code) && key.code != VK_DECIMAL => EXTENDED[key.scan as usize],
        scan @ ..0x59 => NORMAL[scan as usize],
        scan @ 0x100..0x15E => EXTENDED[scan as usize - 0x100],
        _ => 0,
    };
    (usage != 0).then_some(usage)
}

#[rustfmt::skip]
const NORMAL: [u8; 0x59] = [
    // 0     1     2     3     4     5     6     7     8     9     A     B     C     D     E     F
    0x00, 0x29, 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x2D, 0x2E, 0x2A, 0x2B,
    0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30, 0x28, 0xE0, 0x04, 0x16,
    0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F, 0x33, 0x34, 0x35, 0xE1, 0x31, 0x1D, 0x1B, 0x06, 0x19,
    0x05, 0x11, 0x10, 0x36, 0x37, 0x38, 0xE5, 0x55, 0xE2, 0x2C, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E,
    0x3F, 0x40, 0x41, 0x42, 0x43, 0x00, 0x00, 0x5F, 0x60, 0x61, 0x56, 0x5C, 0x5D, 0x5E, 0x57, 0x59,
    0x5A, 0x5B, 0x62, 0x63, 0x00, 0x00, 0x64, 0x44, 0x45,
];

/// Enter and slash of the number pad, right Ctrl and Alt, and the block with the arrows. The Windows keys are left
/// out: they belong to Windows.
#[rustfmt::skip]
const EXTENDED: [u8; 0x5E] = [
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x58, 0xE4, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x54, 0x00, 0x00, 0xE6, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x4A, 0x52, 0x4B, 0x00, 0x50, 0x00, 0x4F, 0x00, 0x4D,
    0x51, 0x4E, 0x49, 0x4C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
];
