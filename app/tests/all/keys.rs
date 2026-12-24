// SPDX-License-Identifier: FSL-1.1-MIT
//! Keys as Windows reports them, and what the iPhone's keyboard then holds down.

use mirrorhand::keys::{Act, Key, Keyboard, Layout, Shortcut, Shortcuts};

fn swiss() -> Layout {
    Layout { ctrl_is_cmd: true, accent_left_of_one: false, shortcuts: Shortcuts::default() }
}

fn us() -> Layout {
    Layout { accent_left_of_one: true, ..swiss() }
}

// Scan code and virtual key code.
const A: (u16, u16) = (0x1E, 0x41);
const C: (u16, u16) = (0x2E, 0x43);
const G: (u16, u16) = (0x22, 0x47);
const N: (u16, u16) = (0x31, 0x4E);
const ONE: (u16, u16) = (0x02, 0x31);
const TWO: (u16, u16) = (0x03, 0x32);
const THREE: (u16, u16) = (0x04, 0x33);
const CTRL: (u16, u16) = (0x1D, 0x11);
const SHIFT: (u16, u16) = (0x2A, 0x10);
const ALT: (u16, u16) = (0x38, 0x12);
const TAB: (u16, u16) = (0x0F, 0x09);
const PACKET: (u16, u16) = (0x00, 0xE7);

fn key((scan, code): (u16, u16), down: bool) -> Key {
    Key { scan, code, down, altgr: false }
}

fn altgr(down: bool) -> Key {
    Key { scan: 0x138, code: 0x12, down, altgr: true }
}

/// Presses (`true`) and releases keys and collects what comes out.
fn play(keyboard: &mut Keyboard, layout: Layout, keys: &[((u16, u16), bool)]) -> Vec<Act> {
    keys.iter().flat_map(|(k, down)| keyboard.key(key(*k, *down), layout)).collect()
}

fn keys(mods: u8, down: &[u8]) -> Act {
    Act::Keys(mods, down.to_vec())
}

#[test]
fn a_key_goes_down_and_up() {
    let mut k = Keyboard::default();
    assert_eq!(play(&mut k, swiss(), &[(A, true), (A, false)]), [keys(0, &[4]), keys(0, &[])]);
}

#[test]
fn held_keys_are_not_repeated() {
    let mut k = Keyboard::default();
    assert_eq!(play(&mut k, swiss(), &[(A, true), (A, true), (A, true), (A, false), (A, false)]), [keys(0, &[4]), keys(0, &[])]);
}

#[test]
fn overlapping_keys_as_in_fast_typing() {
    let mut k = Keyboard::default();
    let acts = play(&mut k, swiss(), &[(A, true), (C, true), (A, false), (C, false)]);
    assert_eq!(acts, [keys(0, &[4]), keys(0, &[4, 6]), keys(0, &[6]), keys(0, &[])]);
}

#[test]
fn ctrl_is_cmd_unless_switched_off() {
    let copy = [(CTRL, true), (C, true), (C, false), (CTRL, false)];
    assert_eq!(play(&mut Keyboard::default(), swiss(), &copy), [keys(8, &[]), keys(8, &[6]), keys(8, &[]), keys(0, &[])]);
    let real = Layout { ctrl_is_cmd: false, ..swiss() };
    assert_eq!(play(&mut Keyboard::default(), real, &copy), [keys(1, &[]), keys(1, &[6]), keys(1, &[]), keys(0, &[])]);
    let right = (0x11D, 0x11);
    assert_eq!(play(&mut Keyboard::default(), swiss(), &[(right, true)]), [keys(0x80, &[])]);
}

#[test]
fn ctrl_tab_stays_ctrl_tab() {
    let acts = play(&mut Keyboard::default(), swiss(), &[(CTRL, true), (TAB, true), (TAB, false)]);
    assert_eq!(acts, [keys(8, &[]), keys(1, &[0x2B]), keys(8, &[])]);
}

#[test]
fn shift_and_the_left_alt_key_go_through() {
    let acts = play(&mut Keyboard::default(), swiss(), &[(SHIFT, true), (ALT, true), (N, true)]);
    assert_eq!(acts, [keys(2, &[]), keys(6, &[]), keys(6, &[0x11])]);
}

#[test]
fn shortcuts_of_the_window_do_not_reach_the_iphone() {
    let mut k = Keyboard::default();
    let acts = play(&mut k, swiss(), &[(CTRL, true), (ONE, true), (ONE, false), (TWO, true), (TWO, false), (THREE, true), (THREE, false), (CTRL, false)]);
    let shortcut = Act::Shortcut;
    assert_eq!(acts, [keys(8, &[]), keys(0, &[]), shortcut(Shortcut::Home), shortcut(Shortcut::Apps), shortcut(Shortcut::Search)]);
    // With Ctrl still down after a shortcut, the next key has it again.
    let acts = play(&mut k, swiss(), &[(CTRL, true), (ONE, true), (ONE, false), (C, true)]);
    assert_eq!(acts.last(), Some(&keys(8, &[6])));
}

#[test]
fn sizes_and_function_keys() {
    let one = |mods: &[(u16, u16)], k: (u16, u16)| {
        let mut keyboard = Keyboard::default();
        mods.iter().for_each(|m| drop(keyboard.key(key(*m, true), swiss())));
        match keyboard.key(key(k, true), swiss()).pop() {
            Some(Act::Shortcut(s)) => Some(s),
            _ => None,
        }
    };
    let (pad_plus, pad_minus, pad_zero, zero) = ((0x4E, 0x6B), (0x4A, 0x6D), (0x52, 0x60), (0x0B, 0x30));
    assert_eq!(one(&[CTRL], pad_plus), Some(Shortcut::Larger));
    assert_eq!(one(&[CTRL], pad_minus), Some(Shortcut::Smaller));
    assert_eq!(one(&[CTRL], pad_zero), Some(Shortcut::Original));
    assert_eq!(one(&[CTRL], zero), Some(Shortcut::Original));
    let (nine, pad_nine, four) = ((0x0A, 0x39), (0x49, 0x69), (0x05, 0x34));
    assert_eq!([nine, pad_nine].map(|k| one(&[CTRL], k)), [Some(Shortcut::Largest); 2]);
    assert_eq!((one(&[CTRL], four), one(&[], four), one(&[], nine)), (Some(Shortcut::ControlCenter), None, None));
    assert_eq!(one(&[], pad_plus), None);
    assert_eq!(one(&[CTRL, ALT], ONE), None, "Ctrl+Alt belongs to other programs");
    let expected = [Shortcut::Home, Shortcut::Apps, Shortcut::Search, Shortcut::Lock, Shortcut::VolumeDown, Shortcut::VolumeUp];
    for (i, expected) in expected.into_iter().enumerate() {
        assert_eq!(one(&[], (0x3B + i as u16, 0x70 + i as u16)), Some(expected));
        assert_eq!(one(&[SHIFT], (0x3B + i as u16, 0x70 + i as u16)), None);
    }
    assert_eq!(one(&[], (0x58, 0x7B)), Some(Shortcut::Turn));
    assert_eq!((one(&[CTRL, SHIFT], C), one(&[CTRL], C)), (Some(Shortcut::Fetch), None));
    let (v, s) = ((0x2F, 0x56), (0x1F, 0x53));
    assert_eq!((one(&[CTRL], v), one(&[CTRL, SHIFT], v)), (Some(Shortcut::Paste), None));
    assert_eq!((one(&[CTRL, SHIFT], s), one(&[CTRL], s)), (Some(Shortcut::Photo), None));
}

#[test]
fn ctrl_v_belongs_to_the_iphone_if_ctrl_is_not_cmd() {
    let real = Layout { ctrl_is_cmd: false, ..swiss() };
    let acts = play(&mut Keyboard::default(), real, &[(CTRL, true), ((0x2F, 0x56), true)]);
    assert_eq!(acts.last(), Some(&keys(1, &[0x19])));
}

#[test]
fn characters_of_the_third_level_are_sent_as_text() {
    let mut k = Keyboard::default();
    assert!(k.key(altgr(true), swiss()).is_empty(), "the iPhone does not hear of AltGr");
    assert_eq!(k.key(key(TWO, true), swiss()), [Act::Translate]);
    assert_eq!(k.character(0x40, false), [Act::Text("@".into())]);
    assert!(k.key(key(TWO, false), swiss()).is_empty());
    k.key(altgr(false), swiss());
    // Afterwards keys are keys again, and characters that Windows reports for them are ignored.
    assert_eq!(k.key(key(A, true), swiss()), [keys(0, &[4])]);
    assert!(k.character(0x61, false).is_empty());
}

#[test]
fn accents_of_the_third_level_wait_for_their_letter() {
    let mut k = Keyboard::default();
    k.key(altgr(true), swiss());
    k.key(key(N, true), swiss());
    assert!(k.character(0x7E, true).is_empty());
    k.key(key(N, false), swiss());
    k.key(altgr(false), swiss());
    assert_eq!(k.key(key(N, true), swiss()), [Act::Translate]);
    assert_eq!(k.character(0xF1, false), [Act::Text("ñ".into())]);
    assert_eq!(k.key(key(A, true), swiss()), [keys(0, &[4])]);
}

#[test]
fn the_emoji_panel_of_windows_works() {
    let mut k = Keyboard::default();
    let mut acts = Vec::new();
    for unit in "é😀".encode_utf16() {
        assert_eq!(k.key(key(PACKET, true), swiss()), [Act::Translate]);
        acts.extend(k.character(unit, false));
        assert!(k.key(key(PACKET, false), swiss()).is_empty());
    }
    assert_eq!(acts, [Act::Text("é".into()), Act::Text("😀".into())]);
    k.key(key(PACKET, true), swiss());
    assert!(k.character(0x08, false).is_empty(), "control characters are not text");
}

#[test]
fn apple_has_two_iso_keys_the_other_way_round() {
    let (left_of_one, next_to_shift) = ((0x29, 0xBF), (0x56, 0xE2));
    let usage = |k, layout| Keyboard::default().key(key(k, true), layout);
    assert_eq!(usage(left_of_one, swiss()), [keys(0, &[0x64])]);
    assert_eq!(usage(next_to_shift, swiss()), [keys(0, &[0x35])]);
    assert_eq!(usage(left_of_one, us()), [keys(0, &[0x35])]);
    assert_eq!(usage(next_to_shift, us()), [keys(0, &[0x64])]);
}

#[test]
fn the_number_pad_obeys_num_lock() {
    let usage = |scan, code| Keyboard::default().key(key((scan, code), true), swiss());
    assert_eq!(usage(0x47, 0x67), [keys(0, &[0x5F])], "7");
    assert_eq!(usage(0x47, 0x24), [keys(0, &[0x4A])], "the same key without Num Lock: Home");
    assert_eq!(usage(0x53, 0x6E), [keys(0, &[0x63])], "decimal point");
    assert_eq!(usage(0x53, 0x2E), [keys(0, &[0x4C])], "Delete");
    assert!(usage(0x4C, 0x0C).is_empty(), "the 5 in the middle is nothing without Num Lock");
    assert_eq!(usage(0x4A, 0x6D), [keys(0, &[0x56])]);
    assert_eq!(usage(0x4E, 0x6B), [keys(0, &[0x57])]);
    assert_eq!(usage(0x11C, 0x0D), [keys(0, &[0x58])]);
    assert_eq!(usage(0x148, 0x26), [keys(0, &[0x52])], "arrow up");
}

#[test]
fn windows_keys_and_unknown_keys_stay_here() {
    for scan in [0x15B, 0x15C, 0x15D, 0x122, 0x59, 0x70, 0xFF, 0x1FF, 0x0, 0x54] {
        assert!(Keyboard::default().key(key((scan, 0x5B), true), swiss()).is_empty(), "{scan:#x}");
    }
}

#[test]
fn a_seventh_key_has_no_room_and_does_not_get_stuck() {
    let mut k = Keyboard::default();
    for scan in 0x10..0x18 {
        k.key(key((scan, 0x41), true), swiss());
    }
    let last = (0x10..0x18).flat_map(|scan| k.key(key((scan, 0x41), false), swiss())).last();
    assert_eq!(last, Some(keys(0, &[])));
}

#[test]
fn everything_is_released_once() {
    let mut k = Keyboard::default();
    play(&mut k, swiss(), &[(CTRL, true), (G, true)]);
    assert_eq!(k.release(), [keys(0, &[])]);
    assert!(k.release().is_empty());
    k.forget();
    assert!(play(&mut k, swiss(), &[(G, false), (CTRL, false)]).is_empty(), "late releases say nothing new");
}
