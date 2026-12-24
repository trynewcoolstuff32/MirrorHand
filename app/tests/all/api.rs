// SPDX-License-Identifier: FSL-1.1-MIT
//! The client of the local API against a server on a real socket.

use std::path::PathBuf;
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant};

use crate::backend::Service;
use mirrorhand::api::{Api, Chat, Errand, Stage, Word};
use mirrorhand::control::Refusal;
use serde::Deserialize;
use serde_json::{Value, json};

fn folder(test: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("mirrorhand-api-{}-{test}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    folder
}

fn start(home: PathBuf) -> (Api, Receiver<Word>) {
    let (tell, words) = channel();
    let api = Api::start(home, move |word| {
        let _ = tell.send(word);
    });
    (api, words)
}

fn next(words: &Receiver<Word>) -> Word {
    words.recv_timeout(Duration::from_secs(8)).unwrap()
}

/// The next answer, past all events.
fn done(words: &Receiver<Word>) -> (u64, Errand, Result<Value, Refusal>) {
    loop {
        if let Word::Done(ticket, errand, answer) = next(words) {
            return (ticket, errand, answer);
        }
    }
}

fn until(what: &str, mut done: impl FnMut() -> bool) {
    let start = Instant::now();
    while !done() {
        assert!(start.elapsed() < Duration::from_secs(8), "waited in vain: {what}");
        std::thread::sleep(Duration::from_millis(2));
    }
}

#[test]
fn errands_look_as_agreed() {
    let home = folder("agreed");
    let service = Service::start(&home);
    let (api, words) = start(home);
    let file = PathBuf::from(r"C:\Files\Übung 1.docx");
    let region = [10, 20, 300, 400];
    let errands = [
        (Errand::Share { files: vec![file.clone()], at: None }, "POST /v1/share", json!({"files": [r"C:\Files\Übung 1.docx"]})),
        (Errand::Share { files: vec![file.clone(), file], at: Some((250, 1000)) }, "POST /v1/share", {
            json!({"files": [r"C:\Files\Übung 1.docx", r"C:\Files\Übung 1.docx"], "at": [250, 1000]})
        }),
        (Errand::FilesToPhone(vec!["a.txt".into()]), "POST /v1/clipboard/to-phone", json!({"files": ["a.txt"]})),
        (Errand::TextToPhone("Grüsse\n".into()), "POST /v1/clipboard/to-phone", json!({"text": "Grüsse\n"})),
        (Errand::FromPhone, "POST /v1/clipboard/from-phone", json!({})),
        (Errand::Receive, "POST /v1/receive", json!({})),
        (Errand::Studio("doctor"), "POST /v1/studio", json!({"page": "doctor", "show": true})),
        (Errand::Ask { question: "explain".into(), region }, "POST /v1/ask", json!({"question": "explain", "region": region})),
        (Errand::RecordStart, "POST /v1/record/start", json!({})),
        (Errand::RecordStop { name: "Mail".into() }, "POST /v1/record/stop", json!({"name": "Mail", "description": ""})),
        (Errand::RecordCancel, "POST /v1/record/cancel", json!({})),
        (Errand::ExtendStart, "POST /v1/extend/start", json!({"source": "desktop"})),
        (Errand::ExtendStop, "POST /v1/extend/stop", json!({})),
        (Errand::Set(json!({"auto_connect": true})), "PUT /v1/settings", json!({"auto_connect": true})),
        (Errand::Chat { text: "Hallo".into(), ai: "Codex".into() }, "POST /v1/chat", json!({"text": "Hallo", "ai": "Codex"})),
        (Errand::ChatPrepare("Codex".into()), "POST /v1/chat/prepare", json!({"ai": "Codex"})),
        (Errand::ChatStop, "POST /v1/chat/stop", json!({})),
        (Errand::ChatState, "GET /v1/chat", Value::Null),
    ];
    for (ticket, (errand, what, body)) in errands.into_iter().enumerate() {
        api.send(ticket as u64, errand.clone());
        assert_eq!(done(&words), (ticket as u64, errand, Ok(json!({"ok": true}))));
        assert_eq!(service.log().last(), Some(&(what.to_owned(), body)));
    }
}

#[test]
fn a_refusal_comes_with_its_reason() {
    let home = folder("refused");
    let service = Service::start(&home);
    let (api, words) = start(home);
    service.answer("POST /v1/ask", 422, json!({"ok": false, "code": "AI_FAILED", "detail": "It is tired."}));
    api.send(7, Errand::Ask { question: "translate".into(), region: [0, 0, 9, 9] });
    let (answered, _, answer) = done(&words);
    assert_eq!((answered, answer), (7, Err(Refusal::new("AI_FAILED", "It is tired."))));
}

#[test]
fn without_a_service_it_says_so_and_finds_it_as_soon_as_it_is_there() {
    let home = folder("later");
    let _ = std::fs::remove_file(home.join("api.json"));
    let (api, words) = start(home.clone());
    api.send(1, Errand::Studio("settings"));
    assert!(matches!(done(&words), (1, _, Err(refusal)) if refusal.code == "NOT_RUNNING"));
    let _service = Service::start(&home);
    assert_eq!(next(&words), Word::Event("state".into(), json!({"event": "state"})), "without being asked again");
    // From now on the file names a port where nobody listens.
    std::fs::write(home.join("api.json"), json!({"port": 1, "token": "x"}).to_string()).unwrap();
    api.send(2, Errand::Studio("settings"));
    assert!(matches!(done(&words), (2, _, Err(refusal)) if refusal.code == "NOT_RUNNING"));
}

#[test]
fn events_arrive_and_go_on_after_a_break() {
    let home = folder("events");
    let service = Service::start(&home);
    let (_api, words) = start(home);
    let hello = Word::Event("state".into(), json!({"event": "state"}));
    assert_eq!(next(&words), hello);
    until("the listener", || service.listeners() == 1);
    let files = json!({"event": "received", "files": [{"path": "C:\\Downloads\\Tür.png", "name": "Tür.png", "size": 12}]});
    service.tell("received", &files);
    assert_eq!(next(&words), Word::Event("received".into(), files), "signs of life in between are no events");
    service.hang_up();
    assert_eq!(next(&words), Word::Gone);
    assert_eq!(next(&words), hello, "it connects again");
}

#[test]
fn what_the_ai_says_can_be_read() {
    let chat = |value: Value| Chat::deserialize(&value).unwrap();
    let working = chat(json!({"state": "working", "ai": "Claude", "text": "", "step": "tap", "what": "Display"}));
    assert_eq!((working.stage, working.ai.as_str(), working.step.as_str(), working.what.as_str()), (Stage::Working, "Claude", "tap", "Display"));
    assert_eq!(chat(json!({"state": "done", "text": "Fertig."})).text, "Fertig.");
    let strange = chat(json!({"state": "something new", "code": "AI_FAILED", "detail": "It is tired.", "extra": 1}));
    assert_eq!((strange.stage, strange.detail.as_str()), (Stage::Failed, "It is tired."));
}

#[test]
fn whoever_cancels_hangs_up_and_hears_nothing_more_of_it() {
    let home = folder("cancelled");
    let service = Service::start(&home);
    let (api, words) = start(home);
    service.hold(true);
    // Many times: through a second handle to the connection, Windows hung up almost always, but not always.
    for i in 1..=40 {
        api.send(i as u64, Errand::Share { files: Vec::new(), at: None });
        until("the request", || service.log().len() == i);
        api.cancel(i as u64);
        until("the other side to notice", || service.cancelled() == i);
    }
    service.hold(false);
    api.send(50, Errand::RecordStart);
    assert_eq!(done(&words).0, 50);
}

#[test]
fn an_answer_that_breaks_off_is_not_taken_for_one() {
    let home = folder("broken");
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    std::fs::write(home.join("api.json"), json!({"port": listener.local_addr().unwrap().port(), "token": "x"}).to_string()).unwrap();
    std::thread::spawn(move || {
        for mut stream in listener.incoming().flatten() {
            use std::io::{Read, Write};
            let mut start = [0; 4096];
            let read = stream.read(&mut start).unwrap();
            let events = start[..read].starts_with(b"GET");
            let answer: &[u8] = if events { b"no web server at all\n" } else { b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\n{\"ok\": true" };
            let _ = stream.write_all(answer);
        }
    });
    let (api, words) = start(home);
    api.send(1, Errand::ExtendStop);
    assert!(matches!(done(&words), (1, _, Err(refusal)) if refusal.code == "UNKNOWN_RESULT"));
}
