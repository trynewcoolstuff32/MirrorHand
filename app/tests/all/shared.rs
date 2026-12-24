// SPDX-License-Identifier: FSL-1.1-MIT
//! Settings that the studio writes and the window reads, and the combinations of keys in them.

use std::fs::{self, File};
use std::time::{Duration, SystemTime};

use mirrorhand::keys::{Act, Combo, Key, Keyboard, Layout, Shortcut, Shortcuts};
use mirrorhand::shared::{Shared, Watch};
use mirrorhand::words::Language;
use serde_json::json;

#[test]
fn without_a_file_everything_is_as_on_the_first_day() {
    let usual = Shared::default();
    assert_eq!((usual.language, usual.notify), (None, true));
    assert_eq!(usual.shortcuts.window, Combo::parse("Alt+I"));
    let words = Language::German.words();
    let said = |s| usual.shortcuts.keys(s).map(|c| c.text(words)).unwrap_or_default();
    assert_eq!([Shortcut::Home, Shortcut::Apps, Shortcut::Lock, Shortcut::VolumeUp].map(said), ["Strg 1", "Strg 2", "F4", "F6"]);
    assert_eq!(usual.shortcuts.keys(Shortcut::Turn), None, "not to be chosen");
}

#[test]
fn what_somebody_has_chosen_counts_and_nonsense_does_not() {
    let shared = Shared::of(&json!({
        "language": "en", "auto_connect": true, "notify": {"phone": true, "pc": false}, "picture": 1800,
        "shortcuts": {"window": "", "home": "Ctrl+Shift+H", "apps": "H", "lock": 7, "louder": "Win+Alt+Space"}
    }));
    assert_eq!((shared.language, shared.notify), (Some(Language::English), false));
    let words = Language::English.words();
    let said = |s| shared.shortcuts.keys(s).map(|c| c.text(words)).unwrap_or_default();
    assert_eq!(shared.shortcuts.window, None, "none wanted");
    assert_eq!([Shortcut::Home, Shortcut::Apps, Shortcut::Lock, Shortcut::VolumeUp].map(said), ["Ctrl Shift H", "Ctrl 2", "F4", "Win Alt Space"]);
    assert_eq!(Shared::of(&json!({"language": 5, "auto_connect": "yes", "notify": 1, "shortcuts": []})), Shared::default());
}

#[test]
fn combinations_as_windows_wants_them() {
    let parse = |text| Combo::parse(text).map(|c| (c.mods, c.key));
    assert_eq!(parse("Alt+I"), Some((1, 0x49)));
    assert_eq!(parse("Ctrl+Shift+F12"), Some((6, 0x7B)));
    assert_eq!(parse("Win+Space"), Some((8, 0x20)));
    assert_eq!((parse("F24"), parse("F25"), parse("F0")), (Some((0, 0x87)), None, None));
    for nonsense in ["", "I", "Shift+I", "Space", "Ctrl+", "Ctrl+Ä", "Foo+I", "Ctrl+II", "+"] {
        assert_eq!(parse(nonsense), None, "{nonsense}: a key alone would never reach another program again");
    }
}

#[test]
fn the_chosen_keys_work_and_the_old_ones_are_free() {
    let shortcuts = Shortcuts::of(&json!({"home": "Ctrl+Alt+H", "lock": "F9", "search": "", "louder": "Ctrl+4"}));
    let layout = Layout { ctrl_is_cmd: true, accent_left_of_one: false, shortcuts };
    let press = |keys: &[(u16, u16)]| {
        let mut keyboard = Keyboard::default();
        let acts = keys.iter().flat_map(|(scan, code)| keyboard.key(Key { scan: *scan, code: *code, down: true, altgr: false }, layout));
        acts.filter_map(|act| if let Act::Shortcut(s) = act { Some(s) } else { None }).collect::<Vec<_>>()
    };
    const CTRL: (u16, u16) = (0x1D, 0x11);
    const ALT: (u16, u16) = (0x38, 0x12);
    assert_eq!(press(&[CTRL, ALT, (0x23, 0x48)]), [Shortcut::Home]);
    assert_eq!(press(&[CTRL, (0x23, 0x48)]), []);
    assert_eq!(press(&[(0x43, 0x78)]), [Shortcut::Lock]);
    assert_eq!(press(&[(0x3E, 0x73)]), [], "F4 goes to the iPhone now");
    assert_eq!(press(&[CTRL, (0x02, 0x31)]), []);
    assert_eq!(press(&[CTRL, (0x03, 0x32)]), [Shortcut::Apps]);
    assert_eq!(press(&[CTRL, (0x04, 0x33)]), [], "none wanted");
    assert_eq!(press(&[CTRL, (0x05, 0x34)]), [Shortcut::VolumeUp], "what somebody has chosen comes before what is usual");
}

#[test]
fn a_change_is_noticed_within_seconds() {
    let folder = std::env::temp_dir().join(format!("mirrorhand-shared-{}", std::process::id()));
    fs::create_dir_all(&folder).unwrap();
    let file = folder.join("settings.json");
    let mut watch = Watch::new(file.clone());
    assert_eq!(watch.look(0.0), None, "as at the start");
    let write = |text: &str, ago: u64| {
        fs::write(&file, text).unwrap();
        File::options().write(true).open(&file).unwrap().set_modified(SystemTime::now() - Duration::from_secs(ago)).unwrap();
    };
    write(r#"{"language": "de"}"#, 60);
    assert_eq!(watch.look(1.0), None, "not with every picture");
    assert_eq!(watch.look(2.0).unwrap().language, Some(Language::German));
    assert_eq!(watch.look(10.0), None, "nothing new");
    write("{ half a", 30);
    assert_eq!(watch.look(20.0), Some(Shared::default()));
    fs::remove_file(&file).unwrap();
    write(r#"{"language": "de"}"#, 10);
    assert_eq!(watch.look(30.0).unwrap().language, Some(Language::German));
    fs::remove_file(&file).unwrap();
    assert_eq!(watch.look(40.0), Some(Shared::default()));
    fs::remove_dir_all(&folder).unwrap();
}
