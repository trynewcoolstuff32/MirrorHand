// SPDX-License-Identifier: FSL-1.1-MIT
//! Plays the local API of the service: it records what is asked, answers as it was told to, and sends events.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, ErrorKind, Read, Write};
use std::net::{Ipv4Addr, Shutdown, TcpListener, TcpStream};
use std::path::Path;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

const TOKEN: &str = "test-token-of-the-api";

#[derive(Default)]
struct Inner {
    /// For example `POST /v1/studio` and the body.
    log: Vec<(String, Value)>,
    answers: HashMap<String, (u16, Value)>,
    delays: HashMap<String, Duration>,
    listeners: Vec<TcpStream>,
    holds: bool,
    cancelled: usize,
}

#[derive(Clone)]
pub struct Service {
    port: u16,
    inner: Arc<Mutex<Inner>>,
}

impl Service {
    /// Writes port and token to `api.json` in `home`, as the real one does.
    pub fn start(home: &Path) -> Service {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let service = Service { port: listener.local_addr().unwrap().port(), inner: Arc::default() };
        let accepting = service.clone();
        thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let service = accepting.clone();
                thread::spawn(move || service.serve(stream));
            }
        });
        std::fs::write(home.join("api.json"), json!({"port": service.port, "token": TOKEN}).to_string()).unwrap();
        service
    }

    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap()
    }

    fn serve(&self, mut stream: TcpStream) {
        let mut lines = BufReader::new(&stream);
        let mut next = || {
            let mut line = String::new();
            lines.read_line(&mut line).unwrap();
            line.trim_end().to_owned()
        };
        let first = next();
        let (mut length, mut allowed) = (0, false);
        loop {
            let line = next();
            if line.is_empty() {
                break;
            }
            let (name, value) = line.split_once(": ").unwrap();
            match name {
                "Content-Length" => length = value.parse().unwrap(),
                "Authorization" => allowed = value == format!("Bearer {TOKEN}"),
                _ => {}
            }
        }
        let mut body = vec![0; length];
        lines.read_exact(&mut body).unwrap();
        let what = first.trim_end_matches(" HTTP/1.1").to_owned();
        if !allowed {
            return answer(&mut stream, 401, &json!({"ok": false, "code": "WRONG_TOKEN", "detail": ""}));
        }
        if what == "GET /v1/events" {
            let start = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nretry: 1000\n\nevent: state\ndata: {\"event\": \"state\"}\n\n";
            stream.write_all(start.as_bytes()).unwrap();
            return self.inner().listeners.push(stream);
        }
        let (until, (status, value)) = {
            let mut inner = self.inner();
            let asked = if body.is_empty() { Value::Null } else { serde_json::from_slice(&body).unwrap() };
            inner.log.push((what.clone(), asked));
            let until = Instant::now() + inner.delays.get(&what).copied().unwrap_or_default();
            (until, inner.answers.get(&what).cloned().unwrap_or((200, json!({"ok": true}))))
        };
        if self.waits(&stream, until) { answer(&mut stream, status, &value) } else { self.inner().cancelled += 1 }
    }

    /// Holds the answer back as long as wanted. False if nobody waits for it any more.
    fn waits(&self, stream: &TcpStream, until: Instant) -> bool {
        // Windows does not promise anything about a connection on which waiting has once timed out.
        stream.set_nonblocking(true).unwrap();
        while self.inner().holds || Instant::now() < until {
            match stream.peek(&mut [0]) {
                Err(e) if e.kind() == ErrorKind::WouldBlock => thread::sleep(Duration::from_millis(5)),
                _ => return false,
            }
        }
        stream.set_nonblocking(false).unwrap();
        true
    }

    pub fn log(&self) -> Vec<(String, Value)> {
        self.inner().log.clone()
    }

    /// For example `POST /v1/share`.
    pub fn answer(&self, what: &str, status: u16, value: Value) {
        self.inner().answers.insert(what.into(), (status, value));
    }

    /// The answer to this one takes so long.
    pub fn delay(&self, what: &str, delay: Duration) {
        self.inner().delays.insert(what.into(), delay);
    }

    pub fn hold(&self, holds: bool) {
        self.inner().holds = holds;
    }

    pub fn cancelled(&self) -> usize {
        self.inner().cancelled
    }

    pub fn tell(&self, event: &str, value: &Value) {
        let text = format!(": still here\n\nid: 7\nevent: {event}\ndata: {value}\n\n");
        self.inner().listeners.retain_mut(|l| l.write_all(text.as_bytes()).is_ok());
    }

    pub fn listeners(&self) -> usize {
        self.inner().listeners.len()
    }

    /// Ends all connections that wait for events.
    pub fn hang_up(&self) {
        self.inner().listeners.drain(..).for_each(|l| l.shutdown(Shutdown::Both).unwrap());
    }
}

fn answer(stream: &mut TcpStream, status: u16, value: &Value) {
    let body = value.to_string();
    let _ = write!(stream, "HTTP/1.1 {status} Whatever\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len());
}
