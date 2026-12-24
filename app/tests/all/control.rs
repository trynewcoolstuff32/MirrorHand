// SPDX-License-Identifier: FSL-1.1-MIT
//! The control client against a server on a real socket.

use std::path::PathBuf;
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant};

use crate::server::{Server, TOKEN};
use mirrorhand::control::{Button, Command, Control, Mode, News, Phase, Refusal, State, quit};
use serde_json::{Value, json};

fn token(test: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("mirrorhand-control-{}-{test}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    folder.join("token")
}

fn start(test: &str, server: &Server) -> (Control, Receiver<News>) {
    let file = token(test);
    std::fs::write(&file, format!("{TOKEN}\n")).unwrap();
    let (tell, news) = channel();
    let control = Control::start(server.port, file, move |n| {
        let _ = tell.send(n);
    });
    (control, news)
}

fn until(what: &str, mut done: impl FnMut() -> bool) {
    let start = Instant::now();
    while !done() {
        assert!(start.elapsed() < Duration::from_secs(8), "waited in vain: {what}");
        std::thread::sleep(Duration::from_millis(2));
    }
}

fn next(news: &Receiver<News>) -> News {
    news.recv_timeout(Duration::from_secs(8)).unwrap()
}

/// Commands and state use two connections. This waits for the one that carries commands.
fn ready(control: &Control, server: &Server) {
    until("connection for commands", || control.send(Command::Pause));
    until("first command", || server.log().len() == 1);
    server.clear();
}

fn finger(phase: Phase, x: u16) -> Command {
    Command::Finger { id: 1, phase, x, y: 5000 }
}

#[test]
fn commands_look_as_agreed() {
    let server = Server::start(0);
    let (control, news) = start("agreed", &server);
    assert!(matches!(next(&news), News::State(s) if s.mode == Mode::Ready && s.who.is_empty() && s.bluetooth));
    ready(&control, &server);
    let commands = [
        (finger(Phase::Down, 1), json!({"cmd": "finger", "id": 1, "phase": "down", "x": 1, "y": 5000})),
        (finger(Phase::Move, 2), json!({"cmd": "finger", "id": 1, "phase": "move", "x": 2, "y": 5000})),
        (finger(Phase::Up, 3), json!({"cmd": "finger", "id": 1, "phase": "up", "x": 3, "y": 5000})),
        (Command::Keys { mods: 8, down: vec![0x2C, 4] }, json!({"cmd": "keys", "mods": 8, "down": [44, 4]})),
        (Command::Press(Button::Home), json!({"cmd": "consumer", "usage": "home"})),
        (Command::Press(Button::Apps), json!({"cmd": "consumer", "usage": "apps"})),
        (Command::Press(Button::Search), json!({"cmd": "consumer", "usage": "search"})),
        (Command::Press(Button::Lock), json!({"cmd": "consumer", "usage": "lock"})),
        (Command::Press(Button::VolumeUp), json!({"cmd": "consumer", "usage": "volup"})),
        (Command::Press(Button::VolumeDown), json!({"cmd": "consumer", "usage": "voldown"})),
        (Command::Press(Button::Keyboard), json!({"cmd": "consumer", "usage": "keyboard"})),
        (Command::Type("ä\n«".into()), json!({"cmd": "type", "text": "ä\n«"})),
        (Command::Resume, json!({"cmd": "resume"})),
        (Command::Answer { id: json!(7), yes: true, whole: true }, json!({"cmd": "answer", "id": 7, "yes": true, "whole": true})),
    ];
    let expected: Vec<Value> = commands
        .iter()
        .map(|(_, json)| {
            let mut json = json.clone();
            json["who"] = "human".into();
            json
        })
        .collect();
    for (command, _) in commands {
        assert!(control.send(command));
    }
    until("all commands", || server.log().len() >= expected.len());
    assert_eq!(server.log(), expected);
}

#[test]
fn the_line_for_touches_shows_its_key_at_once_and_asks_again_only_while_the_iphone_is_missing() {
    let server = Server::start(0);
    let (control, news) = start("status", &server);
    next(&news);
    until("both connections", || server.firsts().len() == 2);
    assert!(["watch", "status"].iter().all(|c| server.firsts().contains(&json!(c))), "{:?}", server.firsts());
    ready(&control, &server);
    assert_eq!(server.asked(), 1);
    // Nobody is told of the reason, only that the iPhone is gone.
    server.why_not("another");
    server.show(json!({"state": "offline", "bluetooth": false}));
    assert!(matches!(next(&news), News::State(s) if !s.bluetooth));
    assert_eq!(next(&news), News::WhyNot("another".into()));
    server.why_not("unclear");
    assert_eq!(next(&news), News::WhyNot("unclear".into()), "it asks again by itself");
    let asked = server.asked();
    until("one more question", || server.asked() > asked);
    assert!(news.try_recv().is_err(), "the same reason once");
    server.show(json!({"state": "ready", "bluetooth": true}));
    assert!(matches!(next(&news), News::State(s) if s.bluetooth));
    let asked = server.asked();
    std::thread::sleep(Duration::from_millis(3600));
    assert!(server.asked() <= asked + 1, "with the iPhone there is nothing to ask");
    // The same reason as last time is news again.
    server.why_not("unclear");
    server.show(json!({"state": "offline", "bluetooth": false}));
    assert!(matches!(next(&news), News::State(s) if !s.bluetooth));
    assert_eq!(next(&news), News::WhyNot("unclear".into()));
    assert!(server.log().is_empty(), "and nothing of it reaches the iPhone: {:?}", server.log());
}

/// Two threads tell the news. The reason belongs to the state before it, however slowly that one is taken.
#[test]
fn the_reason_never_overtakes_the_state_it_belongs_to() {
    let server = Server::start(0);
    let file = token("order");
    std::fs::write(&file, format!("{TOKEN}\n")).unwrap();
    let (tell, news) = channel();
    let control = Control::start(server.port, file, move |n| {
        if matches!(&n, News::State(s) if !s.bluetooth) {
            std::thread::sleep(Duration::from_millis(200));
        }
        let _ = tell.send(n);
    });
    next(&news);
    ready(&control, &server);
    server.why_not("another");
    server.show(json!({"state": "offline", "bluetooth": false}));
    assert!(matches!(next(&news), News::State(s) if !s.bluetooth));
    assert_eq!(next(&news), News::WhyNot("another".into()));
}

#[test]
fn a_status_that_nobody_answers_is_no_touch_that_got_lost() {
    let server = Server::start(0);
    let (_control, news) = start("unanswered", &server);
    next(&news);
    until("the question", || server.asked() == 1);
    server.show(json!({"state": "offline", "bluetooth": false}));
    next(&news);
    server.hang_up();
    let mut told = Vec::new();
    until("the way back", || {
        told.extend(news.try_recv());
        matches!(told.last(), Some(News::State(_)))
    });
    assert!(!told.iter().any(|n| matches!(n, News::Refused(_))), "{told:?}");
}

#[test]
fn a_slow_line_gets_only_the_newest_movement() {
    let server = Server::start(0);
    let (control, _news) = start("newest", &server);
    ready(&control, &server);
    server.delay(Duration::from_millis(60));
    let start = Instant::now();
    control.send(finger(Phase::Down, 0));
    for x in 1..=200 {
        control.send(finger(Phase::Move, x));
        std::thread::sleep(Duration::from_millis(1));
    }
    control.send(finger(Phase::Up, 200));
    until("the finger to be lifted", || server.log().last().is_some_and(|l| l["phase"] == "up"));
    let log = server.log();
    let xs: Vec<u64> = log.iter().map(|l| l["x"].as_u64().unwrap()).collect();
    assert!(xs.is_sorted(), "in order: {xs:?}");
    let answers = start.elapsed().as_millis() as usize / 60;
    assert!((3..answers + 4).contains(&log.len()), "one movement per answer: {xs:?}");
    assert!(xs[xs.len() - 2] > 150, "the last movement before lifting is a recent one: {xs:?}");
}

#[test]
fn two_fingers_do_not_wait_for_each_other() {
    let server = Server::start(0);
    let (control, _news) = start("two", &server);
    ready(&control, &server);
    server.delay(Duration::from_millis(100));
    let second = |phase, x| Command::Finger { id: 2, phase, x, y: 1 };
    control.send(finger(Phase::Move, 1));
    control.send(second(Phase::Move, 1));
    (2..50).for_each(|x| {
        control.send(finger(Phase::Move, x));
        control.send(second(Phase::Move, x));
    });
    let last = |id: u64| server.log().iter().rfind(|l| l["id"] == id).map(|l| l["x"].clone());
    until("the newest place of both fingers", || last(1) == Some(json!(49)) && last(2) == Some(json!(49)));
    assert!(server.log().len() <= 5, "and little in between: {:?}", server.log());
}

#[test]
fn state_changes_arrive_and_strange_ones_do_no_harm() {
    let server = Server::start(0);
    let (_control, news) = start("states", &server);
    next(&news);
    server.show(json!({"state": "ai", "who": "Claude", "text": "opens Safari"}));
    assert!(matches!(next(&news), News::State(s) if s.mode == Mode::Ai && s.who == "Claude" && s.text == "opens Safari"));
    server.show(json!({"state": "approval", "ask": {"id": "a-1", "text": "Send?", "yes": "Send", "no": "Cancel"}}));
    let News::State(state) = next(&news) else { panic!() };
    assert_eq!(state.ask.unwrap().id, "a-1");
    server.show(json!({"state": "something new", "ask": null, "bluetooth": false, "extra": [1, 2]}));
    assert!(matches!(next(&news), News::State(s) if s.mode == Mode::Offline && !s.bluetooth));
}

/// Neither may wait behind a finger, nor a finger behind them.
#[test]
fn what_moves_nothing_on_the_iphone_takes_a_line_of_its_own() {
    let server = Server::start(0);
    let (control, news) = start("aside", &server);
    next(&news);
    ready(&control, &server);
    for (command, name) in [(Command::Disconnect, "disconnect"), (Command::Quit, "quit")] {
        assert!(control.send(command.clone()));
        assert_eq!(next(&news), News::Answer(command, Ok(json!({"ok": true}))));
        assert_eq!(server.log().last(), Some(&json!({"cmd": name, "who": "human"})));
    }
    server.answer("disconnect", json!({"ok": false, "code": "BUSY", "detail": "One after the other."}));
    control.send(Command::Disconnect);
    assert_eq!(next(&news), News::Answer(Command::Disconnect, Err(Refusal::new("BUSY", "One after the other."))));
    server.delay(Duration::from_millis(400));
    control.send(Command::Disconnect);
    std::thread::sleep(Duration::from_millis(50));
    control.send(finger(Phase::Down, 1));
    until("the finger", || server.fingers() == 1);
    assert!(news.try_recv().is_err(), "while the answer is still on its way");
}

#[test]
fn without_the_other_side_an_answer_comes_all_the_same() {
    let server = Server::start(0);
    let (control, news) = start("nobody", &server);
    next(&news);
    let file = token("nobody");
    std::fs::remove_file(&file).unwrap();
    control.send(Command::Disconnect);
    assert!(matches!(next(&news), News::Answer(Command::Disconnect, Err(r)) if r.code == "NOT_RUNNING"));
    assert!(!quit(server.port, &file), "nothing to end");
    std::fs::write(&file, TOKEN).unwrap();
    assert!(quit(server.port, &file));
    assert_eq!(server.log().last().unwrap()["cmd"], "quit");
}

#[test]
fn steps_and_what_a_question_is_about_arrive() {
    let server = Server::start(0);
    let (_control, news) = start("steps", &server);
    next(&news);
    server.show(json!({"state": "ai", "who": "Claude", "text": "", "step": "tap", "what": "Wi-Fi"}));
    assert!(matches!(next(&news), News::State(s) if s.step == "tap" && s.what == "Wi-Fi" && s.text.is_empty()));
    let ask = |area: Value| json!({"state": "approval", "ask": {"id": 1, "text": "Send?", "yes": "Yes", "no": "No", "box": area}});
    let area = |sent: Value| {
        server.show(ask(sent));
        let News::State(State { ask: Some(ask), .. }) = next(&news) else { panic!() };
        ask.area
    };
    assert_eq!(area(json!([0.1, 0.2, 0.5, 0.25])), Some([0.1, 0.2, 0.5, 0.25]));
    assert_eq!(area(Value::Null), None);
}

#[test]
fn a_break_in_the_middle_is_said_and_nothing_goes_out_twice() {
    let server = Server::start(0);
    let (control, news) = start("middle", &server);
    next(&news);
    ready(&control, &server);
    server.silent(true);
    control.send(Command::Press(Button::Lock));
    until("the button", || server.log().iter().any(|l| l["usage"] == "lock"));
    server.clear();
    server.silent(false);
    server.hang_up();
    let mut told = vec![next(&news), next(&news)];
    told.retain(|n| *n != News::Lost);
    assert_eq!(told, [News::Refused("UNKNOWN_RESULT".into())]);
    ready(&control, &server);
    assert!(server.log().iter().all(|l| l["usage"] != "lock"), "whoever wants it again presses again");
}

#[test]
fn reconnects_after_the_other_side_went_away() {
    let server = Server::start(0);
    let (control, news) = start("again", &server);
    next(&news);
    ready(&control, &server);
    control.send(finger(Phase::Down, 1));
    until("the finger", || server.fingers() == 1);
    server.hang_up();
    assert_eq!(next(&news), News::Lost);
    until("the finger to be lifted", || server.fingers() == 0);
    let mut again = next(&news);
    if again == News::Refused("UNKNOWN_RESULT".into()) {
        again = next(&news); // the finger had arrived, but not yet the answer that says so
    }
    assert!(matches!(again, News::State(_)), "and there it is again: {again:?}");
    server.clear();
    ready(&control, &server);
}

#[test]
fn nothing_is_kept_for_later_while_nobody_listens() {
    let server = Server::start(0);
    let file = token("later");
    let _ = std::fs::remove_file(&file);
    let (tell, news) = channel();
    let control = Control::start(server.port, file.clone(), move |n| {
        let _ = tell.send(n);
    });
    std::thread::sleep(Duration::from_millis(100));
    assert!(!control.send(finger(Phase::Down, 1)), "no token yet, no connection");
    std::fs::write(&file, "wrong").unwrap();
    std::thread::sleep(Duration::from_millis(900));
    assert!(news.try_recv().is_err(), "a wrong token is no connection");
    std::fs::write(&file, TOKEN).unwrap();
    assert!(matches!(next(&news), News::State(_)));
    assert!(server.log().iter().all(|l| l["cmd"] != "finger"));
}

#[test]
fn refusals_are_reported() {
    let server = Server::start(0);
    let (control, news) = start("refused", &server);
    next(&news);
    ready(&control, &server);
    server.refuse(Some("NO_BLUETOOTH"));
    control.send(Command::Press(Button::Home));
    assert_eq!(next(&news), News::Refused("NO_BLUETOOTH".into()));
}

#[test]
fn a_server_that_stops_answering_is_left() {
    let server = Server::start(0);
    let (control, news) = start("silent", &server);
    next(&news);
    ready(&control, &server);
    server.silent(true);
    control.send(finger(Phase::Down, 1));
    control.send(finger(Phase::Move, 2));
    control.send(finger(Phase::Move, 3));
    until("the finger", || server.fingers() == 1);
    until("a new connection, which lifts it", || server.fingers() == 0);
    server.silent(false);
    server.clear();
    ready(&control, &server);
}
