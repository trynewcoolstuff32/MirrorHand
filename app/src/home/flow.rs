// SPDX-License-Identifier: FSL-1.1-MIT
//! What a skill does, step by step, in words for people. The service tells only how many steps there are, so they are
//! read from the file of the skill, whose format is described in `docs/SKILLS.md`.

use super::sign::Sign;
use crate::words::Language;

#[derive(Clone, Debug, PartialEq)]
pub struct Step {
    pub sign: Sign,
    pub text: String,
    /// The person is asked here, whatever else is allowed.
    pub asks: bool,
}

/// Name of the step in the file, its sign, and the sentence for it with and without a target: German, then English.
const STEPS: [(&str, Sign, [&str; 2], [&str; 2]); 18] = [
    ("open", Sign::App, ["{} öffnen", "App öffnen"], ["Open {}", "Open an app"]),
    ("home", Sign::Phone, ["", "Zum Home-Bildschirm"], ["", "Go to the Home Screen"]),
    ("back", Sign::Phone, ["", "Zurück gehen"], ["", "Go back"]),
    ("tap", Sign::Tap, ["Auf «{}» tippen", "Tippen"], ["Tap “{}”", "Tap"]),
    ("hold", Sign::Tap, ["«{}» gedrückt halten", "Gedrückt halten"], ["Hold “{}”", "Hold"]),
    ("double", Sign::Tap, ["Doppelt auf «{}» tippen", "Doppelt tippen"], ["Double-tap “{}”", "Double-tap"]),
    ("type", Sign::Pencil, ["{} eintragen", "Text eintragen"], ["Enter {}", "Enter text"]),
    ("paste", Sign::Pencil, ["{} einfügen", "Text einfügen"], ["Paste {}", "Paste text"]),
    ("clear", Sign::Pencil, ["", "Textfeld leeren"], ["", "Clear the text field"]),
    ("key", Sign::Key, ["Taste {} drücken", "Taste drücken"], ["Press {}", "Press a key"]),
    ("set", Sign::Switch, ["«{}» umstellen", "Schalter umstellen"], ["Set “{}”", "Flip a switch"]),
    ("scroll", Sign::Scroll, ["Zu «{}» scrollen", "Scrollen"], ["Scroll to “{}”", "Scroll"]),
    ("swipe", Sign::Scroll, ["", "Wischen"], ["", "Swipe"]),
    ("flick", Sign::Scroll, ["", "Wischen"], ["", "Swipe"]),
    ("expect", Sign::Scan, ["«{}» prüfen", "Bildschirm prüfen"], ["Check “{}”", "Check the screen"]),
    ("read", Sign::Scan, ["", "Bildschirm lesen"], ["", "Read the screen"]),
    ("wait", Sign::Clock, ["", "Warten"], ["", "Wait"]),
    ("skill", Sign::Bolt, ["Skill «{}» ausführen", "Skill ausführen"], ["Run the skill “{}”", "Run a skill"]),
];

/// With these words the remarks begin that MirrorHand itself needs. Any other remark is for people.
const REMARKS: [&str; 7] = ["or ", "was at ", "field at ", "empty field at ", "beside ", "looks like ", "then "];
/// Buttons that send something, as the starter skills name them.
const SENDS: [&str; 4] = ["send", "senden", "absenden", "verschicken"];
const CHATS: [&str; 5] = ["chat", "messages", "nachrichten", "whatsapp", "mail"];

/// The lines of the block `act`.
fn lines(file: &str) -> impl Iterator<Item = &str> {
    let mut inside = false;
    file.lines().map(str::trim).filter(move |line| {
        if let Some(kind) = line.strip_prefix("```") {
            inside = !inside && kind.trim() == "act";
            return false;
        }
        inside && !line.is_empty() && !line.starts_with('#')
    })
}

/// The step and its remark. A `#` inside of quotation marks belongs to a text.
fn parted(line: &str) -> (&str, &str) {
    let mut quoted = false;
    for (i, c) in line.char_indices() {
        match c {
            '"' => quoted = !quoted,
            '#' if !quoted => return (line[..i].trim(), line[i + 1..].trim()),
            _ => {}
        }
    }
    (line, "")
}

/// The first text in quotation marks, or else what stands there.
fn target(rest: &str) -> &str {
    match rest.split_once('"').and_then(|(_, after)| after.split_once('"')) {
        Some((inside, _)) => inside,
        None => rest,
    }
}

/// The name of an input as a person would write it above a field.
pub fn label(name: &str) -> String {
    let name = name.replace(['_', '-'], " ");
    let mut letters = name.chars();
    letters.next().map_or_else(String::new, |first| first.to_uppercase().chain(letters).collect())
}

/// `{text}` is what the person has entered as «Text».
fn named(target: &str) -> String {
    match target.strip_prefix('{').and_then(|t| t.strip_suffix('}')) {
        Some(input) if !input.contains(['{', '}']) => label(input),
        _ => target.to_owned(),
    }
}

/// All steps of a skill. `ask`: what to say instead of the step that sends something, if the person is asked before.
pub fn steps(file: &str, ask: Option<&str>, language: Language) -> Vec<Step> {
    let one = |line| {
        let (step, remark) = parted(line);
        let (name, rest) = step.split_once(' ').unwrap_or((step, ""));
        let (name, rest) = (name.trim_end_matches('?'), rest.trim());
        let what = target(rest);
        let remarks: Vec<&str> = remark.split(';').map(str::trim).filter(|r| !r.is_empty()).collect();
        let own = remarks.iter().find(|r| !REMARKS.iter().any(|known| r.starts_with(known)) && **r != "sends what was typed");
        let mut others = remarks.iter().filter(|r| r.starts_with("or ")).flat_map(|r| r.split('"').skip(1).step_by(2));
        let is_send = |text: &str| SENDS.contains(&text.to_lowercase().as_str());
        let sends = ["tap", "hold"].contains(&name) && (is_send(what) || others.any(is_send) || remarks.contains(&"sends what was typed"));
        if let Some(ask) = ask.filter(|_| sends) {
            return Step { sign: Sign::Hand, text: ask.to_owned(), asks: true };
        }
        let Some((_, sign, german, english)) = STEPS.iter().find(|s| s.0 == name) else {
            return Step { sign: Sign::Tap, text: own.map_or(step, |o| o).to_owned(), asks: false };
        };
        let chat = name == "open" && CHATS.iter().any(|c| what.to_lowercase().contains(c));
        let [with, without] = if language == Language::German { german } else { english };
        // Places in numbers say nothing to a person.
        let numbers = what.bytes().all(|b| b.is_ascii_digit() || b" .,".contains(&b));
        let sentence = if with.is_empty() || numbers { (*without).to_owned() } else { with.replace("{}", &named(what)) };
        Step { sign: if chat { Sign::Bubble } else { *sign }, text: own.map_or(sentence, |o| (*o).to_owned()), asks: false }
    };
    lines(file).map(one).collect()
}

/// The sign for a skill in the list: that of the first step that says something about it.
pub fn sign(name: &str, about: &str) -> Sign {
    let text = format!("{name} {about}").to_lowercase();
    const KINDS: [(&[&str], Sign); 9] = [
        (&["message", "chat", "whatsapp", "mail", "nachricht", "schreib"], Sign::Bubble),
        (&["alarm", "timer", "clock", "wecker", "calendar", "reminder", "kalender", "termin"], Sign::Clock),
        (&["note", "notiz", "text"], Sign::Pencil),
        (&["wifi", "wlan", "low-power", "mode", "modus", "strom", "setting", "einstell"], Sign::Switch),
        (&["call", "anruf"], Sign::Bell),
        (&["spotify", "music", "musik", "play"], Sign::Sound),
        (&["search", "find", "such"], Sign::Search),
        (&["travel", "maps", "route", "weather", "wetter"], Sign::App),
        (&["feed", "digest", "inbox", "story", "briefing"], Sign::Scan),
    ];
    KINDS.iter().find(|k| k.0.iter().any(|w| text.contains(w))).map_or(Sign::Bolt, |k| k.1)
}
