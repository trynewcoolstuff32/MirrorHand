// SPDX-License-Identifier: FSL-1.1-MIT
//! The text field on the card is one of Windows: it knows every way to write there is, from the touch keyboard to
//! dictation and emojis. It cannot draw on glass, so it lies in a small window of its own exactly over the field that
//! the card draws, and takes its place as soon as nothing moves any more.

use std::cell::{Cell, RefCell};

use windows::Win32::Foundation::{COLORREF, HINSTANCE, HWND, LPARAM, LRESULT, POINTL, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::{
    ANTIALIASED_QUALITY, CreateFontW, DEFAULT_CHARSET, DT_END_ELLIPSIS, DT_NOPREFIX, DT_SINGLELINE, DrawTextW, FW_NORMAL, GetDC, HFONT, InvalidateRect,
    ReleaseDC, SelectObject, SetBkMode, SetTextColor, TRANSPARENT,
};
use windows::Win32::System::LibraryLoader::{GetModuleHandleW, LoadLibraryW};
use windows::Win32::UI::Controls::RichEdit::*;
use windows::Win32::UI::Controls::{EM_GETLINECOUNT, EM_POSFROMCHAR, EM_SETSEL};
use windows::Win32::UI::HiDpi::GetDpiForWindow;
use windows::Win32::UI::Input::KeyboardAndMouse::{GetKeyState, SetFocus, VK_CONTROL, VK_ESCAPE, VK_MENU, VK_RETURN, VK_SHIFT, VK_TAB};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{HSTRING, Owned, PCWSTR, Result, w};

use super::input::{self, Event, note};
use super::layers::register;
use crate::app::{View, Writing};
use crate::canvas::Color;
use crate::theme::{card, font};

const FRAME: PCWSTR = w!("MirrorHandField");
/// Longer than anything a person types, and short enough for a paste by mistake.
const LONGEST: isize = 8000;
/// Where the field waits while the card moves. It keeps the keyboard there, so that no letter gets lost.
const ASIDE: i32 = -32000;
/// Twentieths of a point, in which the field wants its sizes, for one pixel at 100 %.
const TWIPS: f32 = 15.0;

thread_local! {
    /// What the field of Windows does with a message that is not for us.
    static OWN: Cell<WNDPROC> = const { Cell::new(None) };
    /// One for each field: that of the card, and that of the column beside the phone.
    static HINT: RefCell<[Option<Hint>; 2]> = const { RefCell::new([None, None]) };
    /// Whether nothing stands in a field, so that the hint is to be seen.
    static EMPTY: Cell<[bool; 2]> = const { Cell::new([true; 2]) };
}

/// What stands in the field as long as nobody has written anything there.
struct Hint {
    text: Vec<u16>,
    font: Owned<HFONT>,
    color: COLORREF,
}

pub struct TextField {
    view: View,
    frame: HWND,
    edit: HWND,
    shown: Option<Writing>,
    /// Scaling of the monitor, which the field multiplies all sizes with by itself.
    dpi: u32,
}

impl TextField {
    /// `owner`: the window it always stays in front of, and goes with. `above`: also in front of all other programs.
    pub fn new(owner: HWND, above: bool, view: View) -> Result<TextField> {
        unsafe {
            LoadLibraryW(w!("msftedit.dll"))?;
            let instance: HINSTANCE = GetModuleHandleW(None)?.into();
            register(instance, FRAME, frame);
            let style = if above { WS_EX_TOOLWINDOW | WS_EX_TOPMOST } else { WS_EX_TOOLWINDOW };
            let frame = CreateWindowExW(style, FRAME, w!("MirrorHand"), WS_POPUP, ASIDE, ASIDE, 1, 1, Some(owner), None, Some(instance), None)?;
            SetWindowLongPtrW(frame, GWLP_USERDATA, view as isize);
            let lines = WINDOW_STYLE((ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN) as u32);
            let edit =
                CreateWindowExW(Default::default(), MSFTEDIT_CLASS, None, WS_CHILD | WS_VISIBLE | lines, 0, 0, 1, 1, Some(frame), None, Some(instance), None)?;
            let own = SetWindowLongPtrW(edit, GWLP_WNDPROC, letters as *const () as isize);
            OWN.set(std::mem::transmute::<isize, WNDPROC>(own));
            let field = TextField { view, frame, edit, shown: None, dpi: 0 };
            field.tell(EM_SETTEXTMODE, (TM_PLAINTEXT.0 | TM_MULTILEVELUNDO.0) as usize, 0);
            field.tell(EM_EXLIMITTEXT, 0, LONGEST);
            field.tell(EM_SETEVENTMASK, 0, ENM_CHANGE as isize);
            Ok(field)
        }
    }

    fn tell(&self, message: u32, w: usize, l: isize) -> isize {
        unsafe { SendMessageW(self.edit, message, Some(WPARAM(w)), Some(LPARAM(l))) }.0
    }

    /// Lies where the card wants it, waits beside the desktop while the card moves, or is not there. True if it has
    /// just come.
    pub fn place(&mut self, writing: Option<Writing>) -> Result<bool> {
        let Some(writing) = writing else {
            if self.shown.take().is_some() {
                unsafe {
                    if GetForegroundWindow() == self.frame {
                        // Otherwise Windows would choose who gets the keyboard, and the card would take it for a farewell.
                        let _ = SetForegroundWindow(GetWindow(self.frame, GW_OWNER)?);
                    }
                    let _ = ShowWindow(self.frame, SW_HIDE);
                }
            }
            return Ok(false);
        };
        let old = self.shown.as_ref();
        if old == Some(&writing) {
            return Ok(false);
        }
        let (new, r) = (old.is_none(), writing.place);
        let (x, y) = if writing.rests { (r.x as i32, r.y as i32) } else { (ASIDE, ASIDE) };
        let quietly = SWP_NOACTIVATE | SWP_NOZORDER | SWP_SHOWWINDOW;
        unsafe {
            SetWindowPos(self.frame, None, x, y, r.w as i32, r.h as i32, quietly)?;
            SetWindowPos(self.edit, None, 0, 0, r.w as i32, r.h as i32, SWP_NOACTIVATE | SWP_NOZORDER)?;
        }
        let dpi = unsafe { GetDpiForWindow(self.edit) };
        if dpi != self.dpi
            || old
                .is_none_or(|o| (o.scale, o.letters, o.ink, o.ground, &o.hint) != (writing.scale, writing.letters, writing.ink, writing.ground, &writing.hint))
        {
            self.dpi = dpi;
            self.dress(&writing);
        }
        self.shown = Some(writing);
        Ok(new)
    }

    /// Whether a message is for this field. Windows has to say which character a key types there.
    pub fn owns(&self, window: HWND) -> bool {
        window == self.edit
    }

    /// Whether it can take the keyboard.
    pub fn is_there(&self) -> bool {
        self.shown.is_some()
    }

    /// The same letters and colours as in the drawn field. The lines get their height from the letters in both.
    fn dress(&self, writing: &Writing) {
        let color = |c: Color| {
            let byte = |v: f32| (v * 255.0).round() as u32;
            COLORREF(byte(c.r) | byte(c.g) << 8 | byte(c.b) << 16)
        };
        let own = self.dpi as f32 / 96.0;
        let twips = |pixels: f32| (pixels * writing.scale / own * TWIPS).round() as i32;
        let mut format = CHARFORMATW {
            cbSize: size_of::<CHARFORMATW>() as u32,
            dwMask: CFM_FACE | CFM_SIZE | CFM_COLOR,
            yHeight: twips(writing.letters),
            crTextColor: color(writing.ink),
            ..Default::default()
        };
        for (to, from) in format.szFaceName.iter_mut().zip(font::FAMILY_FIELD.encode_utf16()) {
            *to = from;
        }
        self.tell(EM_SETBKGNDCOLOR, 0, color(writing.ground).0 as isize);
        self.tell(EM_SETCHARFORMAT, SCF_DEFAULT as usize, (&raw const format) as isize);
        self.tell(EM_SETCHARFORMAT, SCF_ALL as usize, (&raw const format) as isize);
        let high = -(writing.letters * writing.scale).round() as i32;
        let (weight, quality) = (FW_NORMAL.0 as i32, ANTIALIASED_QUALITY);
        let name = &HSTRING::from(font::FAMILY_FIELD);
        let font =
            unsafe { Owned::new(CreateFontW(high, 0, 0, 0, weight, 0, 0, 0, DEFAULT_CHARSET, Default::default(), Default::default(), quality, 0, name)) };
        let grey = color(writing.ground.mix(writing.ink, card::HINT));
        HINT.with_borrow_mut(|h| h[self.view as usize] = Some(Hint { text: writing.hint.encode_utf16().collect(), font, color: grey }));
        let _ = unsafe { InvalidateRect(Some(self.edit), None, true) };
    }

    pub fn write(&self, text: &str) {
        let _ = unsafe { SetWindowTextW(self.edit, &HSTRING::from(text)) };
        self.tell(EM_SETSEL, usize::MAX, -1); // the cursor behind it
    }

    pub fn activate(&self) {
        unsafe {
            let _ = SetForegroundWindow(self.frame);
            let _ = SetFocus(Some(self.edit));
        }
    }
}

unsafe extern "system" fn frame(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let view = view_of(window);
    match message {
        WM_ACTIVATE if view == View::Card => input::corner_activates(window, w, l),
        WM_ACTIVATE => input::field_beside_activates(window, w, l),
        // As in the card: Alt+F4 does what Esc does, and the field stays for the next time.
        WM_CLOSE => {
            leave(view, VK_ESCAPE.0);
            return LRESULT(0);
        }
        // The field tells its frame that the text has changed.
        WM_COMMAND if w.0 as u32 >> 16 == EN_CHANGE => {
            let edit = HWND(std::ptr::with_exposed_provenance_mut(l.0 as usize));
            let mut text = vec![0u16; unsafe { GetWindowTextLengthW(edit) } as usize + 1];
            let length = unsafe { GetWindowTextW(edit, &mut text) } as usize;
            let lines = unsafe { SendMessageW(edit, EM_GETLINECOUNT, None, None) }.0 as u32;
            let mut empty = EMPTY.get();
            if std::mem::replace(&mut empty[view as usize], length == 0) != (length == 0) {
                EMPTY.set(empty);
                // The field draws only what has changed, and it does not know about the hint.
                let _ = unsafe { InvalidateRect(Some(edit), None, true) };
            }
            let text = String::from_utf16_lossy(&text[..length]).replace("\r\n", "\n");
            note(match view {
                View::Card => Event::Typed(text, lines),
                View::Chat => Event::TypedBeside(text, lines),
            });
            return LRESULT(0);
        }
        _ => {}
    }
    unsafe { DefWindowProcW(window, message, w, l) }
}

/// Which field the window of its frame belongs to.
fn view_of(frame: HWND) -> View {
    if unsafe { GetWindowLongPtrW(frame, GWLP_USERDATA) } == View::Chat as isize { View::Chat } else { View::Card }
}

/// A key that the field does not keep for itself.
fn leave(view: View, key: u16) {
    match view {
        View::Card => input::corner_key(key),
        // Of the keys that leave the field, only K does so with Ctrl.
        View::Chat => note(Event::ChatKey(key, key == u16::from(b'K'))),
    }
}

/// Sees the keys before the field does. Enter sends. In the card Esc closes and Tab goes on to the buttons. Beside the
/// phone Esc gives the keyboard back to the iPhone, Ctrl+K closes the column, and Tab does nothing.
unsafe extern "system" fn letters(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let view = view_of(unsafe { GetParent(window) }.unwrap_or_default());
    let held = |key: u16| unsafe { GetKeyState(key.into()) } < 0;
    let sends = |key: u16| key == VK_RETURN.0 && !held(VK_SHIFT.0);
    let leaves = |key: u16| {
        let chat = view == View::Chat && key == u16::from(b'K') && held(VK_CONTROL.0) && !held(VK_MENU.0);
        chat || [VK_ESCAPE.0, VK_TAB.0].contains(&key)
    };
    let key = w.0 as u16;
    match message {
        WM_KEYDOWN if sends(key) => note(Event::Submit),
        WM_KEYDOWN if leaves(key) => leave(view, key),
        // The characters of the same keys. Ctrl+K types the eleventh of the control characters.
        WM_CHAR if sends(key) || [VK_ESCAPE.0, VK_TAB.0].contains(&key) || view == View::Chat && key == 0x0B => {}
        WM_PAINT => {
            let done = unsafe { CallWindowProcW(OWN.get(), window, message, w, l) };
            if EMPTY.get()[view as usize] {
                unsafe { hint(window, view) };
            }
            return done;
        }
        _ => return unsafe { CallWindowProcW(OWN.get(), window, message, w, l) },
    }
    LRESULT(0)
}

/// Where the first letter will stand.
unsafe fn hint(window: HWND, view: View) {
    HINT.with_borrow_mut(|hints| {
        let Some(hint) = &mut hints[view as usize] else { return };
        let mut at = POINTL::default();
        let mut place = RECT::default();
        unsafe {
            SendMessageW(window, EM_POSFROMCHAR, Some(WPARAM((&raw mut at) as usize)), Some(LPARAM(0)));
            let _ = GetClientRect(window, &mut place);
            (place.left, place.top) = (at.x, at.y);
            // Otherwise the cursor would leave a line behind when it blinks the next time.
            let _ = HideCaret(Some(window));
            let canvas = GetDC(Some(window));
            let before = SelectObject(canvas, (*hint.font).into());
            SetBkMode(canvas, TRANSPARENT);
            SetTextColor(canvas, hint.color);
            DrawTextW(canvas, &mut hint.text, &mut place, DT_NOPREFIX | DT_SINGLELINE | DT_END_ELLIPSIS);
            SelectObject(canvas, before);
            ReleaseDC(Some(window), canvas);
            let _ = ShowCaret(Some(window));
        }
    });
}

#[cfg(test)]
mod tests {
    use windows::Win32::UI::Input::KeyboardAndMouse::{GetKeyboardState, SetKeyboardState};

    use super::*;
    use crate::geometry::rect;
    use crate::text::Lettering;
    use crate::theme::{BLACK, WHITE};
    use input::take;

    /// A field and the window it belongs to, where no monitor shows them.
    struct Desk {
        field: TextField,
        card: HWND,
    }

    impl Desk {
        fn new(scale: f32) -> Desk {
            let class = w!("Static");
            let card = unsafe { CreateWindowExW(WS_EX_TOOLWINDOW, class, None, WS_POPUP, ASIDE, ASIDE, 9, 9, None, None, None, None) }.unwrap();
            let mut field = TextField::new(card, true, View::Card).unwrap();
            assert!(field.place(Some(writing(scale))).unwrap(), "it has just come");
            assert!(!field.place(Some(writing(scale))).unwrap());
            take();
            Desk { field, card }
        }

        fn sends(&self, message: u32, key: u16) -> Vec<Event> {
            self.field.tell(message, key.into(), 0);
            take()
        }

        fn types(&self, text: &str) -> Event {
            text.encode_utf16().for_each(|c| _ = self.field.tell(WM_CHAR, c.into(), 0));
            take().pop().expect("it tells what was typed")
        }
    }

    impl Drop for Desk {
        fn drop(&mut self) {
            unsafe { DestroyWindow(self.card).unwrap() };
        }
    }

    fn writing(scale: f32) -> Writing {
        let place = rect(ASIDE as f32, ASIDE as f32, 280.0 * scale, 88.0 * scale);
        Writing { place, rests: true, scale, ink: BLACK, ground: WHITE, letters: card::TEXT.0, hint: "What shall I do?".into() }
    }

    fn shift(down: bool) {
        let mut keys = [0; 256];
        unsafe {
            GetKeyboardState(&mut keys).unwrap();
            keys[usize::from(VK_SHIFT.0)] = if down { 0x80 } else { 0 };
            SetKeyboardState(&keys).unwrap();
        }
    }

    #[test]
    fn what_is_typed_is_told_with_the_number_of_its_lines() {
        let desk = Desk::new(1.0);
        assert_eq!(desk.types("Grüsse 👋"), Event::Typed("Grüsse 👋".into(), 1));
        let long = " und noch viel mehr Text, als in eine Zeile passt";
        assert_eq!(desk.types(long), Event::Typed(format!("Grüsse 👋{long}"), 2));
        desk.field.write("eins\nzwei\ndrei");
        assert_eq!(take().last(), Some(&Event::Typed("eins\nzwei\ndrei".into(), 3)));
        assert_eq!(desk.types("!"), Event::Typed("eins\nzwei\ndrei!".into(), 3), "the cursor stands at the end");
        desk.field.write("");
        assert_eq!(take().last(), Some(&Event::Typed(String::new(), 1)));
    }

    #[test]
    fn enter_sends_shift_enter_does_not_and_esc_and_tab_are_for_the_card() {
        let desk = Desk::new(1.0);
        shift(false);
        desk.types("a");
        assert_eq!(desk.sends(WM_KEYDOWN, VK_RETURN.0), [Event::Submit]);
        assert!(desk.sends(WM_CHAR, 13).is_empty(), "no empty line is left behind");
        assert_eq!(desk.sends(WM_KEYDOWN, VK_ESCAPE.0), [Event::CornerKey(VK_ESCAPE.0, false)]);
        assert_eq!(desk.sends(WM_KEYDOWN, VK_TAB.0), [Event::CornerKey(VK_TAB.0, false)]);
        assert!(desk.sends(WM_CHAR, 9).is_empty());
        shift(true);
        assert_eq!(desk.sends(WM_KEYDOWN, VK_RETURN.0), [Event::Typed("a\n".into(), 2)]);
        assert!(desk.sends(WM_CHAR, 13).is_empty(), "the key has made the new line already");
        shift(false);
        assert_eq!(desk.types("b"), Event::Typed("a\nb".into(), 2));
    }

    /// Otherwise the text would jump when the field takes the place of the drawn one.
    #[test]
    fn its_lines_are_as_high_as_the_drawn_ones() {
        for scale in [1.0, 1.25, 1.5, 2.0] {
            let desk = Desk::new(scale);
            desk.field.write("eins\nzwei\ndrei");
            let y = |index: isize| {
                let mut at = POINTL::default();
                desk.field.tell(EM_POSFROMCHAR, (&raw mut at) as usize, index);
                at.y as f32
            };
            let drawn = Lettering::new().unwrap().measure("X", &card::TEXT.at(scale, BLACK), 99.0).unwrap().y;
            let high = (y(10) - y(0)) / 2.0;
            assert!((high - drawn).abs() < 1.0 && high <= card::LINE * scale, "{high} and {drawn} at {scale}");
        }
    }

    #[test]
    fn it_waits_beside_the_desktop_while_the_card_moves() {
        let mut desk = Desk::new(1.0);
        let place = |desk: &Desk| {
            let mut place = Default::default();
            unsafe { GetWindowRect(desk.field.frame, &mut place) }.unwrap();
            (place.left, place.top, unsafe { IsWindowVisible(desk.field.frame) }.as_bool())
        };
        let at = |x: f32, rests| Writing { place: rect(x, -31000.0, 280.0, 22.0), rests, ..writing(1.0) };
        desk.field.place(Some(at(-31000.0, false))).unwrap();
        assert_eq!(place(&desk), (ASIDE, ASIDE, true), "so it keeps the keyboard");
        desk.field.place(Some(at(-31000.0, true))).unwrap();
        assert_eq!(place(&desk), (-31000, -31000, true));
        assert!(desk.field.is_there());
        desk.field.place(None).unwrap();
        assert!(!place(&desk).2 && !desk.field.is_there());
    }
}
