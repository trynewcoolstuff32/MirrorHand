// SPDX-License-Identifier: FSL-1.1-MIT
//! What the service answers, as the main window needs it. Whatever is missing counts as not known: an older service
//! says less, and the window works with it all the same.

use serde_json::Value;

/// `GET /v1/status` and the event `state`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct State {
    pub bluetooth: bool,
    /// Whether mouse and keyboard reach the iPhone. An older service does not tell, then Bluetooth has to do.
    pub touch: Option<bool>,
    /// The person has taken over, or no AI may do anything.
    pub paused: bool,
    pub human: bool,
    pub picture: bool,
    pub name: String,
    pub model: String,
    /// Who is at work, and at what.
    pub who: String,
    pub step: String,
    pub what: String,
}

fn text(value: &Value) -> String {
    value.as_str().unwrap_or_default().to_owned()
}

fn list<T>(value: &Value, one: impl Fn(&Value) -> Option<T>) -> Vec<T> {
    value.as_array().map(|all| all.iter().filter_map(one).collect()).unwrap_or_default()
}

impl State {
    pub fn of(value: &Value) -> State {
        let phone = &value["phone"];
        State {
            bluetooth: value["bluetooth"] == true,
            touch: value["touch"].as_bool(),
            paused: value["paused"] == true,
            human: value["state"] == "human",
            picture: phone["picture"] == true,
            name: text(&phone["name"]),
            model: text(&phone["model"]),
            who: text(&value["who"]),
            step: text(&value["step"]),
            what: text(&value["what"]),
        }
    }

    /// Mouse and keyboard are there.
    pub fn input(&self) -> bool {
        self.bluetooth && self.touch != Some(false)
    }
}

/// One of `GET /v1/skills`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Skill {
    pub name: String,
    pub title: String,
    pub about: String,
    /// Name and what it is for.
    pub inputs: Vec<(String, String)>,
    pub problem: String,
    pub draft: bool,
    /// Its file, once it was asked for.
    pub text: Option<String>,
}

impl Skill {
    pub fn of(value: &Value) -> Option<Skill> {
        let name = value["name"].as_str().filter(|n| !n.is_empty())?.to_owned();
        let title = text(&value["title"]);
        let file = value["text"].as_str().map(str::to_owned);
        let mut inputs: Vec<_> = value["inputs"].as_object().map(|all| all.iter().map(|(k, v)| (k.clone(), text(v))).collect()).unwrap_or_default();
        // An object has no order, but the file has one.
        if let Some(file) = &file {
            inputs.sort_by_key(|(name, _)| file.find(&format!("`{{{name}}}`")).unwrap_or(usize::MAX));
        }
        Some(Skill {
            title: if title.is_empty() { name.clone() } else { title },
            name,
            about: text(&value["description"]),
            inputs,
            problem: text(&value["problem"]),
            draft: value["draft"] == true,
            text: file,
        })
    }

    pub fn all(answer: &Value) -> Vec<Skill> {
        list(&answer["skills"], Skill::of)
    }
}

/// An AI program, one of `GET /v1/clients`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Client {
    pub id: String,
    pub name: String,
    pub installed: bool,
    pub connected: bool,
    pub outdated: bool,
    pub problem: String,
    /// How the program notices a change, in German and in English.
    pub restart: [String; 2],
}

impl Client {
    pub fn of(value: &Value) -> Option<Client> {
        Some(Client {
            id: value["id"].as_str().filter(|n| !n.is_empty())?.to_owned(),
            name: text(&value["name"]),
            installed: value["installed"] == true,
            connected: value["connected"] == true,
            outdated: value["outdated"] == true,
            problem: text(&value["problem"]),
            restart: [text(&value["restart"]["de"]), text(&value["restart"]["en"])],
        })
    }

    pub fn all(answer: &Value) -> Vec<Client> {
        list(&answer["clients"], Client::of)
    }
}

/// One time that an iPhone was mirrored, of `GET /v1/connections`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Connection {
    pub name: String,
    pub model: String,
    /// Seconds since 1970.
    pub began: i64,
    pub running: bool,
    pub seconds: u64,
}

impl Connection {
    pub fn all(answer: &Value) -> Vec<Connection> {
        list(&answer["connections"], |c| {
            Some(Connection {
                name: text(&c["name"]),
                model: text(&c["model_name"]),
                began: c["began"].as_f64()? as i64,
                running: c["ended"].is_null(),
                seconds: c["seconds"].as_f64().unwrap_or_default().max(0.0) as u64,
            })
        })
    }
}

/// What came out of `POST /v1/doctor/try`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Trial {
    pub done: bool,
    pub code: String,
    /// What to do about it, for people.
    pub advice: String,
}

impl Trial {
    pub fn of(answer: &Value) -> Trial {
        let checks = answer["checks"].as_array().map(Vec::as_slice).unwrap_or_default();
        let bad = checks.iter().find(|c| c["ok"] == false);
        let advice = bad.map_or_else(String::new, |c| {
            let todo = c["todo"].as_array().and_then(|t| t.first()).map(text).unwrap_or_default();
            [text(&c["detail"]), todo].into_iter().filter(|t| !t.is_empty()).collect::<Vec<_>>().join(" ")
        });
        // An older service says only which checks are good.
        let done = answer["done"].as_bool().unwrap_or(!checks.is_empty() && bad.is_none());
        Trial { done, code: text(&answer["code"]), advice }
    }
}

/// So many bytes, as Explorer says it.
pub fn size(bytes: u64, comma: char) -> String {
    const UNITS: [&str; 4] = ["KB", "MB", "GB", "TB"];
    let mut value = bytes as f64 / 1024.0;
    let mut unit = 0;
    while value >= 1000.0 && unit + 1 < UNITS.len() {
        value /= 1024.0;
        unit += 1;
    }
    let number = if unit == 0 || value >= 100.0 { format!("{:.0}", value.ceil()) } else { format!("{value:.1}") };
    format!("{} {}", number.replace('.', &comma.to_string()), UNITS[unit])
}
