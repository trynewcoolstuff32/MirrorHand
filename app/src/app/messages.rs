// SPDX-License-Identifier: FSL-1.1-MIT
//! What is worth a message of Windows: that the iPhone has come, what the service has to say, and the notifications of
//! the iPhone itself.

use serde_json::Value;

use super::{App, Effect};
use crate::anim::Time;
use crate::devices;
use crate::frames::Status;

/// Seconds. An iPhone that comes back sooner has only lost the network for a moment.
const AWAY: f64 = 600.0;

/// All of it may come from strangers.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Message {
    /// A newer message with the same tag takes the place of the older one.
    pub tag: String,
    pub title: String,
    pub text: String,
    /// The app of the iPhone, in small letters.
    pub from: String,
    /// The label of a button that starts the mirroring. Empty for none.
    pub button: String,
}

/// What is said about the iPhone in use. When its picture is there, what was offered before is out of date.
const CONNECTED: &str = "connected";

/// The iPhone is there, even if it shows nothing just now.
fn there(status: Status) -> bool {
    matches!(status, Status::Running | Status::Interrupted | Status::Asleep)
}

impl App {
    pub(super) fn comes_and_goes(&mut self, was: Status, now: Time) {
        match (there(was), there(self.header.status)) {
            (true, false) => self.gone_at = Some(now),
            (false, true) => {
                let offered = std::mem::take(&mut self.connect.told);
                if self.gone_at.is_none_or(|t| now - t >= AWAY) {
                    self.welcome(now);
                }
                let replaced = matches!(self.out.last(), Some(Effect::Tell(m)) if m.tag == CONNECTED);
                if offered && !replaced {
                    self.out.push(Effect::Untell(CONNECTED.into()));
                }
            }
            _ => {}
        }
    }

    /// The window comes by itself, but the keyboard stays with whatever the person is doing.
    fn welcome(&mut self, now: Time) {
        if self.hidden && !self.closing {
            self.appear(now);
        }
        if self.shared.notify {
            let name = devices::name(&self.header.model, &self.header.name);
            let title = self.words().now_connected.replace("{}", name);
            self.out.push(Effect::Tell(Message { tag: CONNECTED.into(), title, ..Default::default() }));
        }
    }

    /// The service has something to say, in the language of the person. Whether they want it, it has asked itself.
    pub(super) fn message(&mut self, value: &Value) {
        let text = |name: &str| value[name].as_str().unwrap_or_default().trim().to_owned();
        let connects = value["does"] == "connect";
        if connects && there(self.header.status) {
            return; // the picture was quicker, and has said so already
        }
        self.connect.told |= connects;
        let button = if connects { text("button") } else { String::new() };
        self.out.push(Effect::Tell(Message { tag: text("tag"), title: text("title"), text: text("text"), from: String::new(), button }));
    }

    /// The button of such a message. The window shows how it goes on, and what the iPhone needs meanwhile.
    pub fn message_pressed(&mut self, now: Time) {
        self.show(now);
        if !there(self.header.status) {
            self.start_mirroring();
        }
    }

    /// Nobody looks at the window, so Windows says that it was in vain.
    pub(super) fn in_vain(&mut self, reason: String) {
        self.connect.told = true;
        let title = self.words().not_started.into();
        self.out.push(Effect::Tell(Message { tag: CONNECTED.into(), title, text: reason, ..Default::default() }));
    }

    /// A notification of the iPhone. They come only if the person wants them on this PC.
    pub(super) fn noticed(&mut self, value: &Value) {
        let text = |name: &str| value[name].as_str().unwrap_or_default().trim().to_owned();
        let tag = format!("iphone {}", text("id"));
        if value["change"] == "gone" {
            return self.out.push(Effect::Untell(tag));
        }
        // One that only changes has been seen already, and would jump up a second time.
        if value["change"] != "new" || value["silent"] == true {
            return;
        }
        let lines: Vec<String> = ["subtitle", "text"].map(text).into_iter().filter(|t| !t.is_empty()).collect();
        self.out.push(Effect::Tell(Message { tag, title: text("title"), text: lines.join("\n"), from: text("app"), ..Default::default() }));
    }
}
