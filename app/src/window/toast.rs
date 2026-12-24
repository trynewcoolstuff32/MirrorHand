// SPDX-License-Identifier: FSL-1.1-MIT
//! Messages in the way of Windows itself: it keeps the quiet hours of the person, lists what was missed, and has a
//! switch for each program.

use std::collections::VecDeque;
use std::path::Path;

use windows::Data::Xml::Dom::XmlDocument;
use windows::Foundation::TypedEventHandler;
use windows::UI::Notifications::{ToastActivatedEventArgs, ToastNotification, ToastNotificationManager, ToastNotifier};
use windows::Win32::System::Registry::{HKEY_CURRENT_USER, REG_SZ, RegSetKeyValueW};
use windows::core::{HSTRING, IInspectable, Interface, Result, h, w};

use crate::app::Message;

/// By this name Windows knows the program. The installer gives it to the entry in the start menu as well.
pub const ID: &HSTRING = h!("MirrorHand");
const GROUP: &HSTRING = h!("iPhone");
/// What Windows reports when the button was pressed, and not the message itself.
const BUTTON: &str = "button";
/// So many can still be clicked. Windows lists hardly more, and each one is kept until then.
const MOST: usize = 40;

pub struct Toasts {
    notifier: ToastNotifier,
    /// Windows tells of a click only while the message still exists here.
    shown: VecDeque<(String, ToastNotification)>,
}

impl Toasts {
    /// `symbol`: a picture of the program, as a PNG file.
    pub fn new(symbol: &Path) -> Result<Toasts> {
        // A program without a package has to introduce itself.
        for (name, value) in [(w!("DisplayName"), ID.clone()), (w!("IconUri"), HSTRING::from(symbol))] {
            let size = (value.len() as u32 + 1) * 2;
            let key = w!("Software\\Classes\\AppUserModelId\\MirrorHand");
            unsafe { RegSetKeyValueW(HKEY_CURRENT_USER, key, name, REG_SZ.0, Some(value.as_ptr().cast()), size).ok()? };
        }
        Ok(Toasts { notifier: ToastNotificationManager::CreateToastNotifierWithId(ID)?, shown: VecDeque::new() })
    }

    /// `clicked`: whether it was the button.
    pub fn show(&mut self, message: &Message, clicked: impl Fn(bool) + Send + Sync + 'static) -> Result<()> {
        let content = XmlDocument::new()?;
        content.LoadXml(&HSTRING::from(xml(message)))?;
        let toast = ToastNotification::CreateToastNotification(&content)?;
        toast.SetTag(&tag(&message.tag))?;
        toast.SetGroup(GROUP)?;
        toast.Activated(&TypedEventHandler::new(move |_, what: windows::core::Ref<'_, IInspectable>| {
            let what = what.as_ref().and_then(|w| w.cast::<ToastActivatedEventArgs>().ok()).and_then(|w| w.Arguments().ok());
            clicked(what.is_some_and(|w| w == BUTTON));
            Ok(())
        }))?;
        self.notifier.Show(&toast)?;
        self.shown.retain(|(tag, _)| *tag != message.tag);
        self.shown.push_back((message.tag.clone(), toast));
        self.shown.drain(..self.shown.len().saturating_sub(MOST));
        Ok(())
    }

    pub fn remove(&mut self, name: &str) {
        self.shown.retain(|(tag, _)| tag != name);
        let _ = ToastNotificationManager::History().and_then(|list| list.RemoveGroupedTagWithId(&tag(name), GROUP, ID));
    }
}

impl Drop for Toasts {
    /// Nobody is there any more who could answer a click.
    fn drop(&mut self) {
        let _ = ToastNotificationManager::History().and_then(|list| list.ClearWithId(ID));
    }
}

/// Windows allows 64 characters.
fn tag(name: &str) -> HSTRING {
    HSTRING::from(name.chars().take(64).collect::<String>())
}

/// Without a sound: the iPhone makes one itself, and a connection is no reason for noise.
fn xml(message: &Message) -> String {
    let line = |more: &str, text: &str| if text.trim().is_empty() { String::new() } else { format!("<text{more}>{}</text>", plain(text)) };
    let lines = [line("", &message.title), line("", &message.text), line(" placement=\"attribution\"", &message.from)].concat();
    let button = match message.button.as_str() {
        "" => String::new(),
        label => format!("<actions><action content=\"{}\" arguments=\"{BUTTON}\"/></actions>", plain(label)),
    };
    format!("<toast><visual><binding template=\"ToastGeneric\">{lines}</binding></visual>{button}<audio silent=\"true\"/></toast>")
}

/// As text or between quotation marks inside of XML, whatever somebody has written.
fn plain(text: &str) -> String {
    let mut out = String::new();
    for c in text.chars() {
        match c {
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '&' => out.push_str("&amp;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            '\n' => out.push('\n'),
            '\u{FFFE}' | '\u{FFFF}' => {}
            c if c.is_control() => {}
            c => out.push(c),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use windows::Data::Xml::Dom::XmlElement;

    use super::*;

    #[test]
    fn a_stranger_cannot_change_more_than_the_text() {
        let message = Message {
            tag: "7".into(),
            title: "Mia & <Leo>".into(),
            text: "</text><image src=\"http://x\"/>\u{0}\u{1b}\u{ffff}\nZeile".into(),
            ..Default::default()
        };
        let content = XmlDocument::new().unwrap();
        content.LoadXml(&HSTRING::from(xml(&message))).unwrap();
        let texts = content.GetElementsByTagName(h!("text")).unwrap();
        assert_eq!(texts.Length().unwrap(), 2);
        assert_eq!(texts.Item(0).unwrap().InnerText().unwrap(), "Mia & <Leo>");
        assert_eq!(texts.Item(1).unwrap().InnerText().unwrap(), "</text><image src=\"http://x\"/>\nZeile");
        assert_eq!(content.GetElementsByTagName(h!("image")).unwrap().Length().unwrap(), 0);
    }

    #[test]
    fn a_button_says_exactly_what_it_was_given_and_there_is_one_only_with_a_label() {
        let load = |button: &str| {
            let title = "Tom & Jerry's \"<b>\"".to_owned();
            let content = XmlDocument::new().unwrap();
            content.LoadXml(&HSTRING::from(xml(&Message { tag: "connected".into(), title, button: button.into(), ..Default::default() }))).unwrap();
            assert_eq!(content.GetElementsByTagName(h!("text")).unwrap().Item(0).unwrap().InnerText().unwrap(), "Tom & Jerry's \"<b>\"");
            content.GetElementsByTagName(h!("action")).unwrap()
        };
        assert_eq!(load("").Length().unwrap(), 0);
        let label = "\" arguments=\"x\"/><action content='1' & <2>";
        let buttons = load(label);
        assert_eq!(buttons.Length().unwrap(), 1);
        let button = buttons.Item(0).unwrap().cast::<XmlElement>().unwrap();
        assert_eq!(button.GetAttribute(h!("content")).unwrap(), label);
        assert_eq!(button.GetAttribute(h!("arguments")).unwrap(), BUTTON);
    }

    #[test]
    fn the_app_stands_below() {
        let xml = xml(&Message { title: "Mia".into(), from: "WhatsApp".into(), ..Default::default() });
        assert!(xml.contains("<text>Mia</text><text placement=\"attribution\">WhatsApp</text>") && xml.contains("silent=\"true\""), "{xml}");
    }

    #[test]
    fn a_tag_is_never_too_long() {
        assert_eq!(tag(&"ä".repeat(100)).len(), 64);
    }
}
