// SPDX-License-Identifier: FSL-1.1-MIT
//! The line to the Bluetooth part, the only way to the iPhone: commands go out, the state comes in.
//!
//! Two connections: one for touches and keys with their answers, one that reports every change of the state. When the
//! first one closes, the other side lifts all fingers and keys, so a crash here never leaves a finger on the glass.
//! What has nothing to do with fingers, such as ending the mirroring, takes a connection of its own: its answer may
//! come late, and no touch shall wait for it.

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Error, ErrorKind, Read, Result, Write};
use std::net::{Ipv4Addr, Shutdown, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use serde::Deserialize;
use serde_json::{Value, json};

pub const PORT: u16 = 8765;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Phase {
    Down,
    Move,
    Up,
}

/// Keys of the iPhone that are not on a keyboard.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Button {
    Home,
    Apps,
    Search,
    Lock,
    VolumeUp,
    VolumeDown,
    /// Shows or hides the iPhone's own keyboard. It stays away while a real one is connected, and we are one.
    Keyboard,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Command {
    /// Position from 0 to 10000 on the upright iPhone.
    Finger {
        id: u8,
        phase: Phase,
        x: u16,
        y: u16,
    },
    /// All keys that are down now, as on a real keyboard.
    Keys {
        mods: u8,
        down: Vec<u8>,
    },
    Press(Button),
    Type(String),
    Pause,
    Resume,
    Answer {
        id: Value,
        yes: bool,
        /// The person has seen the question to its end.
        whole: bool,
    },
    /// Ends the mirroring. The iPhone stays paired.
    Disconnect,
    /// Ends the Bluetooth part itself.
    Quit,
    /// Why the iPhone is not connected. Nobody is told when that changes, so it has to be asked for.
    Status,
}

/// What a command was that waits for its answer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Sent {
    Move(u8),
    Status,
    /// If the connection breaks now, nobody knows whether it has arrived.
    Act,
}

impl Command {
    fn json(&self, token: &str) -> String {
        let mut request = match self {
            Command::Finger { id, phase, x, y } => {
                let phase = match phase {
                    Phase::Down => "down",
                    Phase::Move => "move",
                    Phase::Up => "up",
                };
                json!({"cmd": "finger", "id": id, "phase": phase, "x": x, "y": y})
            }
            Command::Keys { mods, down } => json!({"cmd": "keys", "mods": mods, "down": down}),
            Command::Press(button) => {
                let usage = match button {
                    Button::Home => "home",
                    Button::Apps => "apps",
                    Button::Search => "search",
                    Button::Lock => "lock",
                    Button::VolumeUp => "volup",
                    Button::VolumeDown => "voldown",
                    Button::Keyboard => "keyboard",
                };
                json!({"cmd": "consumer", "usage": usage})
            }
            Command::Type(text) => json!({"cmd": "type", "text": text}),
            Command::Pause => json!({"cmd": "pause"}),
            Command::Resume => json!({"cmd": "resume"}),
            Command::Answer { id, yes, whole } => json!({"cmd": "answer", "id": id, "yes": yes, "whole": whole}),
            Command::Disconnect => json!({"cmd": "disconnect"}),
            Command::Quit => json!({"cmd": "quit"}),
            Command::Status => json!({"cmd": "status"}),
        };
        sign(&mut request, token);
        format!("{request}\n")
    }

    /// The finger that a movement belongs to. Only the newest movement counts, everything else is sent one by one.
    fn moves(&self) -> Option<u8> {
        match self {
            Command::Finger { id, phase: Phase::Move, .. } => Some(*id),
            _ => None,
        }
    }

    fn sent(&self) -> Sent {
        match self {
            Command::Status => Sent::Status,
            _ => self.moves().map_or(Sent::Act, Sent::Move),
        }
    }

    /// Moves nothing on the iPhone, so it need not come in order with what does.
    fn aside(&self) -> bool {
        matches!(self, Command::Disconnect | Command::Quit)
    }

    /// How long the answer may take. Typing takes as long as the text is.
    fn patience(&self) -> Duration {
        match self {
            Command::Type(text) => PATIENCE + Duration::from_millis(50 * text.chars().count() as u64),
            _ if self.aside() => Duration::from_secs(20),
            _ => PATIENCE,
        }
    }
}

fn sign(request: &mut Value, token: &str) {
    request["token"] = token.into();
    request["who"] = "human".into();
}

#[derive(Clone, Copy, Debug, Default, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    #[default]
    Ready,
    Ai,
    Approval,
    Human,
    #[serde(other)]
    Offline,
}

#[derive(Clone, Debug, Default, Deserialize, PartialEq)]
pub struct Ask {
    pub id: Value,
    pub text: String,
    #[serde(default)]
    pub yes: String,
    #[serde(default)]
    pub no: String,
    /// What it is about: left, top, right and bottom on the screen, each from 0 to 1.
    #[serde(default, rename = "box")]
    pub area: Option<[f32; 4]>,
    /// A yes counts only from somebody who has seen all of it.
    #[serde(default)]
    pub whole: bool,
    /// Of a message: who gets it, and what it says.
    #[serde(default)]
    pub to: String,
    #[serde(default)]
    pub body: String,
}

/// What the Bluetooth part says about itself and about the AI that works with the iPhone.
#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct State {
    #[serde(rename = "state")]
    pub mode: Mode,
    /// Name of the AI. Empty if none is involved.
    #[serde(default)]
    pub who: String,
    /// What it does, in the words of the program that does it.
    #[serde(default)]
    pub text: String,
    /// The same as the name of a step and its target, for saying it in the person's language. Empty while it thinks.
    #[serde(default)]
    pub step: String,
    #[serde(default)]
    pub what: String,
    #[serde(default)]
    pub ask: Option<Ask>,
    #[serde(default = "yes")]
    pub bluetooth: bool,
    #[serde(default)]
    pub paused: bool,
    /// How full the battery of the iPhone is, in percent, if it has said so.
    #[serde(default)]
    pub battery: Option<u8>,
    /// Which way iOS has turned its picture in landscape: `left`, `right`, or empty while nobody knows.
    #[serde(default)]
    pub turned: String,
}

fn yes() -> bool {
    true
}

/// Why something was not done: a code for programs and a sentence for people.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Refusal {
    pub code: String,
    pub detail: String,
}

impl Refusal {
    pub fn new(code: &str, detail: impl ToString) -> Refusal {
        Refusal { code: code.into(), detail: detail.to_string() }
    }

    /// From `{"ok": false, "code": …, "detail": …}`.
    pub fn of(answer: &Value) -> Refusal {
        let text = |name: &str| answer[name].as_str().unwrap_or_default().to_owned();
        Refusal { code: text("code"), detail: text("detail") }
    }
}

/// What another part of MirrorHand answers.
pub type Answer = std::result::Result<Value, Refusal>;

// A few of them pass through a channel now and then, so the size of the largest does not matter.
#[allow(clippy::large_enum_variant)]
#[derive(Clone, Debug, PartialEq)]
pub enum News {
    State(State),
    /// The answer to a command that moves nothing on the iPhone.
    Answer(Command, Answer),
    /// Why the iPhone is not connected: `another` one is, or it is `unclear` which of several is in use. Empty if there
    /// is nothing to say about it.
    WhyNot(String),
    /// The other side is gone. Commands are thrown away until the next `State`.
    Lost,
    /// A command was refused, with an error code such as `NO_BLUETOOTH`. `UNKNOWN_RESULT`: the connection broke
    /// before the answer came. Nothing is ever sent again by itself, it might have been done already.
    Refused(String),
}

const PATIENCE: Duration = Duration::from_secs(4);
const RETRY: Duration = Duration::from_millis(400);
/// As long as the iPhone is not connected, the reason may change.
const ASK_AGAIN: Duration = Duration::from_secs(3);
const LONGEST_LINE: u64 = 1 << 20;

#[derive(Default)]
struct Line {
    queue: VecDeque<Command>,
    /// Commands without an answer yet, and until when it has to come.
    open: VecDeque<(Sent, Instant)>,
    /// When the status was asked for last on this connection.
    asked: Option<Instant>,
    /// The iPhone is not connected, and this is why, as far as it is known.
    apart: bool,
    why_not: String,
    /// The connections themselves, not second handles to them: Windows sometimes refuses to hang up through a second one.
    socket: Option<Arc<TcpStream>>,
    watch: Option<Arc<TcpStream>>,
    stop: bool,
}

impl Line {
    fn push(&mut self, command: Command) {
        if let Some(finger) = command.moves() {
            // Only while nothing but movements waits; a lifted finger stays lifted where it was.
            let newer = self.queue.iter_mut().rev().take_while(|c| c.moves().is_some()).find(|c| c.moves() == Some(finger));
            if let Some(old) = newer {
                *old = command;
                return;
            }
        }
        self.queue.push_back(command);
    }

    /// The status comes before everything else on a connection: the other side soon hangs up on whoever has not shown
    /// the key yet.
    fn ask_why(&mut self) {
        if self.asked.is_none_or(|t| self.apart && t.elapsed() >= ASK_AGAIN) {
            self.asked = Some(Instant::now());
            self.queue.push_front(Command::Status);
        }
    }

    /// The next command to send. A movement waits until the one before it has been answered: that is when its report
    /// has left the PC. Sending faster would only make the finger lag behind.
    fn pop(&mut self) -> Option<Command> {
        let only_moves = self.queue.iter().all(|c| c.moves().is_some());
        let busy = |finger: u8| only_moves && self.open.iter().any(|(sent, _)| *sent == Sent::Move(finger));
        let i = self.queue.iter().position(|c| c.moves().is_none_or(|finger| !busy(finger)))?;
        self.queue.remove(i)
    }
}

struct Shared {
    line: Mutex<Line>,
    changed: Condvar,
    port: u16,
    token: PathBuf,
    tell: Box<dyn Fn(News) + Send + Sync>,
}

impl Shared {
    fn line(&self) -> MutexGuard<'_, Line> {
        self.line.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Opens a connection and hands out the token for it. The token is read every time: it changes when the
    /// Bluetooth part is set up anew.
    fn connect(&self) -> Result<(Arc<TcpStream>, String)> {
        let token = std::fs::read_to_string(&self.token)?.trim().to_owned();
        let stream = TcpStream::connect_timeout(&(Ipv4Addr::LOCALHOST, self.port).into(), Duration::from_secs(1))?;
        stream.set_nodelay(true)?;
        stream.set_write_timeout(Some(PATIENCE))?;
        Ok((Arc::new(stream), token))
    }

    /// Waits before the next try. False when the window closes.
    fn pause(&self) -> bool {
        let line = self.line();
        !self.changed.wait_timeout_while(line, RETRY, |l| !l.stop).map_or(true, |(l, _)| l.stop)
    }

    /// `reached` becomes true with the first state.
    fn watch(&self, reached: &mut bool) -> Result<()> {
        let (stream, token) = self.connect()?;
        {
            let mut line = self.line();
            if line.stop {
                return Ok(());
            }
            line.watch = Some(stream.clone());
        }
        let mut request = json!({"cmd": "watch", "whole": true});
        sign(&mut request, &token);
        writeln!(&*stream, "{request}")?;
        let mut lines = BufReader::new(&*stream);
        loop {
            let message = read(&mut lines)?;
            if message["ok"] == false {
                return Err(Error::other(message["code"].to_string()));
            }
            if let Ok(state) = State::deserialize(&message) {
                *reached = true;
                let apart = !state.bluetooth;
                // First the state: as soon as the line knows of it, the other thread asks for the reason and tells it.
                (self.tell)(News::State(state));
                {
                    let mut line = self.line();
                    line.apart = apart;
                    if apart {
                        line.asked = None; // the reason of the last time may no longer be true
                    } else {
                        line.why_not.clear();
                    }
                }
                self.changed.notify_all();
            }
        }
    }

    /// Sends one command on a connection of its own.
    fn ask(&self, command: &Command) -> Answer {
        let talk = || -> Result<Value> {
            let (stream, token) = self.connect()?;
            stream.set_read_timeout(Some(command.patience()))?;
            (&*stream).write_all(command.json(&token).as_bytes())?;
            read(&mut BufReader::new(&*stream))
        };
        let answer = talk().map_err(|error| match error.kind() {
            ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::UnexpectedEof => Refusal::new("NO_ANSWER", error),
            _ => Refusal::new("NOT_RUNNING", error),
        })?;
        if answer["ok"] == true { Ok(answer) } else { Err(Refusal::of(&answer)) }
    }

    /// Sends commands as they come until the connection breaks or the window closes.
    fn write(&self, mut stream: &TcpStream, token: &str) -> Result<()> {
        loop {
            let mut line = self.line();
            let command = loop {
                if line.stop || line.socket.is_none() {
                    return Ok(());
                }
                line.ask_why();
                if let Some(command) = line.pop() {
                    let last = line.open.back().map_or(Instant::now(), |o| o.1.max(Instant::now() + PATIENCE) - PATIENCE);
                    let until = last + command.patience();
                    line.open.push_back((command.sent(), until));
                    break command;
                }
                if line.open.front().is_some_and(|o| o.1 < Instant::now()) {
                    return Err(ErrorKind::TimedOut.into());
                }
                line = self.changed.wait_timeout(line, Duration::from_millis(500)).map_or_else(|e| e.into_inner().0, |r| r.0);
            };
            drop(line);
            stream.write_all(command.json(token).as_bytes())?;
        }
    }

    fn answers(&self, stream: &TcpStream) -> Result<()> {
        let mut lines = BufReader::new(stream);
        loop {
            let answer = read(&mut lines)?;
            let mut line = self.line();
            let about_status = matches!(line.open.pop_front(), Some((Sent::Status, _)));
            let why = answer["why_not"].as_str().unwrap_or_default();
            let news = about_status && line.why_not != why;
            if news {
                line.why_not = why.to_owned();
            }
            drop(line);
            self.changed.notify_all();
            if news {
                (self.tell)(News::WhyNot(why.to_owned()));
            }
            if !about_status && answer["ok"] == false {
                (self.tell)(News::Refused(answer["code"].as_str().unwrap_or_default().to_owned()));
            }
        }
    }

    fn command(self: &Arc<Self>) -> Result<()> {
        let (stream, token) = self.connect()?;
        let reader = stream.clone();
        {
            let mut line = self.line();
            line.queue.clear();
            line.open.clear();
            line.asked = None;
            line.socket = Some(stream.clone());
        }
        let shared = self.clone();
        let answers = thread::spawn(move || {
            let _ = shared.answers(&reader);
            shared.hang_up();
        });
        let sent = self.write(&stream, &token);
        self.hang_up();
        let _ = answers.join();
        let line = self.line();
        let unknown = !line.stop && line.open.iter().any(|(sent, _)| *sent == Sent::Act);
        drop(line);
        if unknown {
            (self.tell)(News::Refused("UNKNOWN_RESULT".into()));
        }
        sent
    }

    fn hang_up(&self) {
        let mut line = self.line();
        if let Some(socket) = line.socket.take() {
            let _ = socket.shutdown(Shutdown::Both);
        }
        line.queue.clear();
        self.changed.notify_all();
    }
}

fn read(lines: &mut BufReader<&TcpStream>) -> Result<Value> {
    let mut text = Vec::new();
    lines.take(LONGEST_LINE).read_until(b'\n', &mut text)?;
    if text.last() != Some(&b'\n') {
        return Err(ErrorKind::UnexpectedEof.into());
    }
    serde_json::from_slice(&text).map_err(Error::from)
}

pub struct Control {
    shared: Arc<Shared>,
}

impl Control {
    /// Keeps trying to reach the Bluetooth part. `tell` is called from other threads.
    pub fn start(port: u16, token: PathBuf, tell: impl Fn(News) + Send + Sync + 'static) -> Control {
        let shared = Arc::new(Shared { line: Mutex::default(), changed: Condvar::new(), port, token, tell: Box::new(tell) });
        let watcher = shared.clone();
        thread::spawn(move || {
            loop {
                let mut reached = false;
                let _ = watcher.watch(&mut reached);
                if reached {
                    watcher.line().why_not.clear();
                    (watcher.tell)(News::Lost);
                }
                if !watcher.pause() {
                    return;
                }
            }
        });
        let commander = shared.clone();
        thread::spawn(move || {
            loop {
                let _ = commander.command();
                if !commander.pause() {
                    return;
                }
            }
        });
        Control { shared }
    }

    /// Without a connection the command is dropped: a touch that arrives seconds later would hit something else.
    pub fn send(&self, command: Command) -> bool {
        if command.aside() {
            let shared = self.shared.clone();
            thread::spawn(move || {
                let answer = shared.ask(&command);
                (shared.tell)(News::Answer(command, answer));
            });
            return true;
        }
        let mut line = self.shared.line();
        if line.socket.is_none() {
            return false;
        }
        line.push(command);
        self.shared.changed.notify_all();
        true
    }
}

/// Asks the Bluetooth part to end. True if it has said that it will.
pub fn quit(port: u16, token: &Path) -> bool {
    let shared = Shared { line: Mutex::default(), changed: Condvar::new(), port, token: token.into(), tell: Box::new(|_| {}) };
    shared.ask(&Command::Quit).is_ok()
}

impl Drop for Control {
    fn drop(&mut self) {
        let mut line = self.shared.line();
        line.stop = true;
        for socket in [line.socket.take(), line.watch.take()].into_iter().flatten() {
            let _ = socket.shutdown(Shutdown::Both);
        }
        self.shared.changed.notify_all();
    }
}
