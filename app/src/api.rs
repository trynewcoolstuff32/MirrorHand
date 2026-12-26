// SPDX-License-Identifier: FSL-1.1-MIT
//! The line to the local API of the service: everything that takes longer than a touch, such as files, the clipboard
//! or a question about the picture, and what happens without being asked.
//!
//! One connection carries one request. To stop a request that takes long, hang up: the other side notices.

use std::collections::HashMap;
use std::fs;
use std::io::{self, BufRead, BufReader, ErrorKind, Read, Write};
use std::net::{Ipv4Addr, Shutdown, TcpStream};
use std::path::PathBuf;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::Duration;

use serde::Deserialize;
use serde_json::{Value, json};

use crate::control::{Answer, Refusal};

/// What the window asks the service to do.
#[derive(Clone, Debug, PartialEq)]
pub enum Errand {
    /// Files of this PC to the iPhone. `at`: where they were dropped, on a screen that is 500 wide.
    Share {
        files: Vec<PathBuf>,
        at: Option<(u32, u32)>,
    },
    /// The same for the app that is open there, as with Cmd+V.
    FilesToPhone(Vec<PathBuf>),
    TextToPhone(String),
    /// What was copied on the iPhone. The person sees for some seconds how it is fetched there.
    FromPhone,
    /// Opens a page on the iPhone where the person chooses files for this PC.
    Receive,
    /// Starts the mirroring from here. The person has to unlock the iPhone for it.
    Connect,
    /// A page of the large window: `settings`, `doctor`, `devices`, …
    Studio(&'static str),
    /// About a part of the picture: left, top, right, bottom on a screen that is 500 wide.
    Ask {
        question: String,
        region: [u32; 4],
    },
    RecordStart,
    RecordStop {
        name: String,
    },
    RecordCancel,
    /// The iPhone becomes one more screen of this PC, and back.
    ExtendStart,
    ExtendStop,
    /// Changes settings that all parts share.
    Set(Value),
    /// What an AI shall do on the iPhone, in the person's words. `ai`: which one, empty for the one chosen last.
    Chat {
        text: String,
        ai: String,
    },
    /// The person is about to write to this AI. A program that runs already answers sooner.
    ChatPrepare(String),
    ChatStop,
    /// Forgets the conversation.
    ChatNew,
    /// Which programs there are and what was said so far.
    ChatState,
    /// Anything else, as the main window needs it. `patience`: seconds until nobody believes in an answer any more.
    Call {
        method: &'static str,
        path: String,
        body: Value,
        patience: u64,
    },
}

impl Errand {
    fn request(&self) -> (&'static str, &str, Value) {
        match self {
            Errand::Share { files, at } => {
                let mut body = json!({ "files": names(files) });
                if let Some((x, y)) = at {
                    body["at"] = json!([x, y]);
                }
                ("POST", "/v1/share", body)
            }
            Errand::FilesToPhone(files) => ("POST", "/v1/clipboard/to-phone", json!({ "files": names(files) })),
            Errand::TextToPhone(text) => ("POST", "/v1/clipboard/to-phone", json!({ "text": text })),
            Errand::FromPhone => ("POST", "/v1/clipboard/from-phone", json!({})),
            Errand::Receive => ("POST", "/v1/receive", json!({})),
            Errand::Connect => ("POST", "/v1/connect", json!({})),
            Errand::Studio(page) => ("POST", "/v1/studio", json!({"page": page, "show": true})),
            Errand::Ask { question, region } => ("POST", "/v1/ask", json!({"question": question, "region": region})),
            Errand::RecordStart => ("POST", "/v1/record/start", json!({})),
            Errand::RecordStop { name } => ("POST", "/v1/record/stop", json!({"name": name, "description": ""})),
            Errand::RecordCancel => ("POST", "/v1/record/cancel", json!({})),
            Errand::ExtendStart => ("POST", "/v1/extend/start", json!({"source": "desktop"})),
            Errand::ExtendStop => ("POST", "/v1/extend/stop", json!({})),
            Errand::Set(values) => ("PUT", "/v1/settings", values.clone()),
            Errand::Chat { text, ai } => ("POST", "/v1/chat", json!({"text": text, "ai": ai})),
            Errand::ChatPrepare(ai) => ("POST", "/v1/chat/prepare", json!({ "ai": ai })),
            Errand::ChatStop => ("POST", "/v1/chat/stop", json!({})),
            Errand::ChatNew => ("POST", "/v1/chat/new", json!({})),
            Errand::ChatState => ("GET", "/v1/chat", Value::Null),
            Errand::Call { method, path, body, .. } => (method, path, body.clone()),
        }
    }

    /// Where it goes.
    pub fn path(&self) -> &str {
        self.request().1
    }

    /// Files wait for the person to take them on the iPhone, an AI for its thoughts. Everything else is quick.
    fn patience(&self) -> Duration {
        Duration::from_secs(match self {
            Errand::Share { .. } | Errand::FilesToPhone(_) => 900,
            Errand::Ask { .. } | Errand::FromPhone | Errand::Receive | Errand::TextToPhone(_) => 180,
            Errand::Connect => 90, // it takes up to 40 s, and waits for its turn before
            Errand::Call { patience, .. } => *patience,
            _ => 30,
        })
    }
}

fn names(files: &[PathBuf]) -> Vec<String> {
    files.iter().map(|f| f.to_string_lossy().into_owned()).collect()
}

/// What comes back.
#[derive(Clone, Debug, PartialEq)]
pub enum Word {
    /// The errand with this number is done.
    Done(u64, Errand, Answer),
    /// An event that comes by itself: its name, such as `notice` or `received`, and what it says.
    Event(String, Value),
    /// The service has ended, or the connection to it. It is looked for again.
    Gone,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Stage {
    Thinking,
    Working,
    Done,
    Stopped,
    /// Somebody has begun a new conversation.
    New,
    #[serde(other)]
    Failed,
}

/// The event `chat`: how far the AI is that works on a prompt of the person.
#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct Chat {
    #[serde(rename = "state")]
    pub stage: Stage,
    /// Its name, for people.
    #[serde(default)]
    pub ai: String,
    /// The answer so far.
    #[serde(default)]
    pub text: String,
    /// What it does just now: the name of a step and its target, or a line such as «open Settings; tap Display».
    #[serde(default)]
    pub step: String,
    #[serde(default)]
    pub what: String,
    /// Why it has failed.
    #[serde(default)]
    pub code: String,
    #[serde(default)]
    pub detail: String,
}

struct Inner {
    /// Folder with `api.json`, which holds port and token.
    home: PathBuf,
    tell: Box<dyn Fn(Word) + Send + Sync>,
    open: Mutex<Open>,
}

#[derive(Default)]
struct Open {
    /// The connections that wait for an answer, to hang up on them.
    /// The connection itself, not a second handle to it: Windows sometimes refuses to hang up through a second one.
    calls: HashMap<u64, Arc<TcpStream>>,
    events: Option<Arc<TcpStream>>,
    stop: bool,
}

#[derive(Deserialize)]
struct Door {
    port: u16,
    token: String,
}

/// So much has an answer at most. Pictures and films do not come this way.
const LARGEST: u64 = 1 << 24;
const RETRY: Duration = Duration::from_secs(1);
/// The other side sends a sign of life every ten seconds.
const SILENCE: Duration = Duration::from_secs(25);

impl Inner {
    fn open(&self) -> MutexGuard<'_, Open> {
        self.open.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Port and token are read every time: they change when the service starts anew.
    fn connect(&self) -> io::Result<(Arc<TcpStream>, Door)> {
        let door: Door = serde_json::from_slice(&fs::read(self.home.join("api.json"))?)?;
        let stream = TcpStream::connect_timeout(&(Ipv4Addr::LOCALHOST, door.port).into(), Duration::from_secs(1))?;
        stream.set_nodelay(true)?;
        stream.set_write_timeout(Some(Duration::from_secs(10)))?;
        Ok((Arc::new(stream), door))
    }

    fn call(&self, ticket: u64, errand: &Errand) -> Answer {
        let not_running = |error: io::Error| Refusal::new("NOT_RUNNING", error);
        let (stream, door) = self.connect().map_err(not_running)?;
        self.open().calls.insert(ticket, stream.clone());
        let (method, path, body) = errand.request();
        let body = if body.is_null() { String::new() } else { body.to_string() };
        let answer = (|| {
            stream.set_read_timeout(Some(errand.patience()))?;
            (&*stream).write_all(&request(method, path, &door, &body))?;
            read(&stream)
        })();
        let answer = answer.map_err(|error: io::Error| match error.kind() {
            ErrorKind::TimedOut | ErrorKind::WouldBlock => Refusal::new("NO_ANSWER", error),
            _ => Refusal::new("UNKNOWN_RESULT", error),
        })?;
        if answer["ok"] == true { Ok(answer) } else { Err(Refusal::of(&answer)) }
    }

    /// Reads events until the connection ends.
    fn listen(&self) -> io::Result<()> {
        let (stream, door) = self.connect()?;
        {
            let mut open = self.open();
            if open.stop {
                return Ok(());
            }
            open.events = Some(stream.clone());
        }
        stream.set_read_timeout(Some(SILENCE))?;
        (&*stream).write_all(&request("GET", "/v1/events", &door, ""))?;
        let mut lines = BufReader::new(&*stream);
        if head(&mut lines)?.0 != 200 {
            return Err(ErrorKind::InvalidData.into());
        }
        let end = self.hear(&mut lines);
        if !self.open().stop {
            (self.tell)(Word::Gone);
        }
        end
    }

    fn hear(&self, lines: &mut impl BufRead) -> io::Result<()> {
        let (mut name, mut data) = (String::new(), String::new());
        loop {
            let line = line(lines)?;
            if let Some(rest) = line.strip_prefix("event:") {
                name = rest.trim().to_owned();
            } else if let Some(rest) = line.strip_prefix("data:") {
                data.push_str(rest.trim_start());
            } else if line.is_empty() {
                let (name, data) = (std::mem::take(&mut name), std::mem::take(&mut data));
                if let Ok(value) = serde_json::from_str(&data) {
                    (self.tell)(Word::Event(name, value));
                }
            }
        }
    }
}

fn request(method: &str, path: &str, door: &Door, body: &str) -> Vec<u8> {
    let Door { port, token } = door;
    let about = if body.is_empty() { String::new() } else { format!("Content-Type: application/json\r\nContent-Length: {}\r\n", body.len()) };
    format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\n{about}Connection: close\r\n\r\n{body}").into_bytes()
}

/// One line without its end.
fn line(lines: &mut impl BufRead) -> io::Result<String> {
    let mut line = Vec::new();
    lines.take(LARGEST).read_until(b'\n', &mut line)?;
    if line.pop() != Some(b'\n') {
        return Err(ErrorKind::UnexpectedEof.into());
    }
    if line.last() == Some(&b'\r') {
        line.pop();
    }
    String::from_utf8(line).map_err(|_| ErrorKind::InvalidData.into())
}

/// The status and how long the body is, if the other side says so.
fn head(lines: &mut impl BufRead) -> io::Result<(u16, Option<u64>)> {
    let first = line(lines)?;
    let status = first.split(' ').nth(1).and_then(|s| s.parse().ok()).ok_or(ErrorKind::InvalidData)?;
    let mut length = None;
    loop {
        let line = line(lines)?;
        if line.is_empty() {
            return Ok((status, length));
        }
        if let Some((name, value)) = line.split_once(':')
            && name.eq_ignore_ascii_case("content-length")
        {
            length = value.trim().parse().ok();
        }
    }
}

fn read(stream: &TcpStream) -> io::Result<Value> {
    let mut lines = BufReader::new(stream);
    let (_, length) = head(&mut lines)?;
    let mut body = Vec::new();
    lines.take(length.unwrap_or(LARGEST).min(LARGEST)).read_to_end(&mut body)?;
    if length.is_some_and(|length| length != body.len() as u64) {
        return Err(ErrorKind::UnexpectedEof.into());
    }
    Ok(serde_json::from_slice(&body)?)
}

pub struct Api {
    inner: Arc<Inner>,
}

impl Api {
    /// Listens for events from now on, also when the service starts later. `tell` is called from other threads.
    pub fn start(home: PathBuf, tell: impl Fn(Word) + Send + Sync + 'static) -> Api {
        let inner = Arc::new(Inner { home, tell: Box::new(tell), open: Mutex::default() });
        let listener = inner.clone();
        thread::spawn(move || {
            loop {
                let _ = listener.listen();
                if listener.open().stop {
                    return;
                }
                thread::sleep(RETRY);
            }
        });
        Api { inner }
    }

    /// Starts an errand. Its answer comes as `Word::Done` with the same number.
    pub fn send(&self, ticket: u64, errand: Errand) {
        let inner = self.inner.clone();
        thread::spawn(move || {
            let answer = inner.call(ticket, &errand);
            // Whoever cancelled it does not want to hear about it.
            let cancelled = inner.open().calls.remove(&ticket).is_none() && !matches!(&answer, Err(r) if r.code == "NOT_RUNNING");
            if !cancelled {
                (inner.tell)(Word::Done(ticket, errand, answer));
            }
        });
    }

    pub fn cancel(&self, ticket: u64) {
        if let Some(call) = self.inner.open().calls.remove(&ticket) {
            let _ = call.shutdown(Shutdown::Both);
        }
    }
}

impl Drop for Api {
    fn drop(&mut self) {
        let mut open = self.inner.open();
        open.stop = true;
        let calls: Vec<_> = open.calls.drain().map(|c| c.1).collect();
        for stream in open.events.take().into_iter().chain(calls) {
            let _ = stream.shutdown(Shutdown::Both);
        }
    }
}
