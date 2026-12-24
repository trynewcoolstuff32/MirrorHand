// SPDX-License-Identifier: FSL-1.1-MIT
//! Plays the control port of the Bluetooth part and records what arrives. Like the real one it lifts the fingers and
//! keys of a connection that closes, and a finger that has not been heard of for a second.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::net::{Ipv4Addr, Shutdown, TcpListener, TcpStream};
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

pub const TOKEN: &str = "test-token";

#[derive(Default)]
struct Inner {
    /// Requests in the order they came, without the token. Those that only ask are not among them.
    log: Vec<Value>,
    /// When each of them came, on the clock of the window.
    times: Vec<u64>,
    /// The first command of each connection.
    firsts: Vec<Value>,
    asked: usize,
    why_not: String,
    state: Value,
    watchers: Vec<Arc<TcpStream>>,
    connections: Vec<Arc<TcpStream>>,
    refuse: Option<String>,
    /// Commands with an answer of their own.
    answers: HashMap<String, Value>,
    /// Answers wait this long, as reports do that go out over Bluetooth.
    delay: Duration,
    silent: bool,
    fingers: Vec<(u64, Instant)>,
    keys: Value,
}

#[derive(Clone)]
pub struct Server {
    pub port: u16,
    inner: Arc<Mutex<Inner>>,
}

impl Server {
    pub fn start(port: u16) -> Server {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).unwrap();
        let state = json!({"state": "ready", "who": "", "text": "", "ask": null, "bluetooth": true, "paused": false});
        let inner = Inner { state, keys: json!([0, []]), ..Default::default() };
        let server = Server { port: listener.local_addr().unwrap().port(), inner: Arc::new(Mutex::new(inner)) };
        let accepting = server.clone();
        thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let server = accepting.clone();
                thread::spawn(move || server.serve(stream));
            }
        });
        server
    }

    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap()
    }

    fn serve(&self, stream: TcpStream) {
        let stream = Arc::new(stream);
        self.inner().connections.push(stream.clone());
        let mut fingers: Vec<u64> = Vec::new();
        let mut first = true;
        for line in BufReader::new(&*stream).lines().map_while(Result::ok) {
            let came = mirrorhand::clock::nanos();
            let mut request: Value = serde_json::from_str(&line).unwrap();
            let allowed = request.as_object_mut().unwrap().remove("token") == Some(TOKEN.into());
            let watching = request["cmd"] == "watch";
            let (answer, delay) = {
                let mut inner = self.inner();
                if std::mem::take(&mut first) {
                    inner.firsts.push(request["cmd"].clone());
                }
                if !allowed {
                    (json!({"ok": false, "code": "WRONG_TOKEN", "detail": ""}), Duration::ZERO)
                } else if watching {
                    inner.watchers.push(stream.clone());
                    (event(&inner.state), Duration::ZERO)
                } else if request["cmd"] == "status" {
                    inner.asked += 1;
                    (json!({"ok": true, "bluetooth": inner.state["bluetooth"], "why_not": inner.why_not}), Duration::ZERO)
                } else {
                    inner.track(&request, &mut fingers);
                    let own = request["cmd"].as_str().and_then(|c| inner.answers.get(c)).cloned();
                    inner.log.push(request);
                    inner.times.push(came);
                    if inner.silent {
                        continue;
                    }
                    let refused = inner.refuse.as_ref().map(|code| json!({"ok": false, "code": code, "detail": ""}));
                    (refused.or(own).unwrap_or(json!({"ok": true})), inner.delay)
                }
            };
            thread::sleep(delay);
            if writeln!(&*stream, "{answer}").is_err() {
                break;
            }
        }
        let mut inner = self.inner();
        inner.fingers.retain(|f| !fingers.contains(&f.0));
    }

    pub fn log(&self) -> Vec<Value> {
        self.inner().log.clone()
    }

    /// The same with the time of each one in nanoseconds.
    pub fn timed(&self) -> Vec<(u64, Value)> {
        let inner = self.inner();
        inner.times.iter().copied().zip(inner.log.iter().cloned()).collect()
    }

    pub fn clear(&self) {
        let mut inner = self.inner();
        inner.log.clear();
        inner.times.clear();
    }

    pub fn firsts(&self) -> Vec<Value> {
        self.inner().firsts.clone()
    }

    /// How often somebody has asked for the status.
    pub fn asked(&self) -> usize {
        self.inner().asked
    }

    /// Why the iPhone is not connected, for whoever asks.
    pub fn why_not(&self, why: &str) {
        self.inner().why_not = why.into();
    }

    /// Fingers that lie on the glass now.
    pub fn fingers(&self) -> usize {
        self.inner().fingers.iter().filter(|f| f.1.elapsed() < Duration::from_secs(1)).count()
    }

    /// Modifiers and keys that are down now.
    pub fn keys(&self) -> Value {
        self.inner().keys.clone()
    }

    pub fn show(&self, state: Value) {
        let mut inner = self.inner();
        for (name, value) in state.as_object().unwrap() {
            inner.state[name] = value.clone();
        }
        let event = event(&inner.state);
        inner.tell(&event);
    }

    /// Something besides the state, for everybody who watches.
    pub fn tell(&self, event: &Value) {
        self.inner().tell(event);
    }

    /// How a command is answered from now on.
    pub fn answer(&self, command: &str, answer: Value) {
        self.inner().answers.insert(command.into(), answer);
    }

    pub fn refuse(&self, code: Option<&str>) {
        self.inner().refuse = code.map(str::to_owned);
    }

    pub fn delay(&self, delay: Duration) {
        self.inner().delay = delay;
    }

    pub fn silent(&self, silent: bool) {
        self.inner().silent = silent;
    }

    pub fn hang_up(&self) {
        let mut inner = self.inner();
        inner.watchers.clear();
        for connection in inner.connections.drain(..) {
            let _ = connection.shutdown(Shutdown::Both);
        }
    }
}

fn event(state: &Value) -> Value {
    let mut event = state.clone();
    event["event"] = "state".into();
    event
}

impl Inner {
    fn tell(&mut self, event: &Value) {
        let line = format!("{event}\n");
        self.watchers.retain(|w| (&**w).write_all(line.as_bytes()).is_ok());
    }

    fn track(&mut self, request: &Value, own: &mut Vec<u64>) {
        if request["cmd"] == "keys" {
            self.keys = json!([request["mods"], request["down"]]);
        }
        if request["cmd"] == "finger" {
            let id = request["id"].as_u64().unwrap();
            self.fingers.retain(|f| f.0 != id);
            if request["phase"] != "up" {
                self.fingers.push((id, Instant::now()));
                own.push(id);
            }
        }
    }
}
