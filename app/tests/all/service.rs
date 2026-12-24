// SPDX-License-Identifier: FSL-1.1-MIT
//! Starting and watching the service. This test program plays the service itself: the app starts it once more, with
//! one of the ignored tests at the top.

use std::ffi::OsStr;
use std::fs;
use std::net::{Ipv4Addr, TcpListener, TcpStream};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, exit};
use std::sync::mpsc::{Receiver, channel};
use std::thread::sleep;
use std::time::{Duration, Instant};

use mirrorhand::control;
use mirrorhand::service::{News, Plan, Service, words};
use windows::Win32::System::Threading::CREATE_BREAKAWAY_FROM_JOB;

use crate::server::{Server, TOKEN};

const AGES: Duration = Duration::from_secs(60);

/// The folder in which the service is started says on which port it shall answer.
fn port_here() -> u16 {
    fs::read_to_string("port").unwrap().parse().unwrap()
}

#[test]
#[ignore = "a service that works, for the tests below"]
fn plays_a_good_one() {
    let server = Server::start(port_here());
    let until = Instant::now() + AGES;
    while Instant::now() < until {
        if server.log().iter().any(|request| request["cmd"] == "quit") {
            fs::write("goodbye", "").unwrap();
            sleep(Duration::from_millis(200)); // its answer comes after the entry in the log
            exit(0);
        }
        sleep(Duration::from_millis(10));
    }
}

#[test]
#[ignore = "a service that ends at once, for the tests below"]
fn plays_a_broken_one() {
    eprintln!("Traceback (most recent call last):\nModuleNotFoundError: No module named 'mirrorhand'\n");
    exit(3);
}

#[test]
#[ignore = "a service that does not listen and has started two programs, one of them to stay, for the tests below"]
fn plays_a_deaf_one() {
    let mut other = this("plays_a_good_one", Path::new(".")).spawn().unwrap();
    let mut installer = this("plays_a_good_one", Path::new("installer"));
    let mut installer = installer.creation_flags(CREATE_BREAKAWAY_FROM_JOB.0).spawn().unwrap();
    sleep(AGES);
    let _ = (other.kill(), other.wait(), installer.kill(), installer.wait());
}

fn this(name: &str, folder: &Path) -> Command {
    let mut command = Command::new(std::env::current_exe().unwrap());
    command.args(["--exact", &format!("service::{name}"), "--ignored", "--nocapture"]).current_dir(folder);
    command
}

/// A port that was free a moment ago.
fn free() -> u16 {
    TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap().local_addr().unwrap().port()
}

fn answers(port: u16) -> bool {
    TcpStream::connect_timeout(&(Ipv4Addr::LOCALHOST, port).into(), Duration::from_millis(300)).is_ok()
}

/// Waits until somebody answers there, or nobody any more.
fn until_answers(port: u16, wanted: bool) {
    let until = Instant::now() + Duration::from_secs(30);
    while answers(port) != wanted {
        assert!(Instant::now() < until, "waited in vain, wanted: {wanted}");
        sleep(Duration::from_millis(20));
    }
}

struct Desk {
    folder: PathBuf,
    plan: Plan,
    news: Receiver<News>,
    service: Service,
}

impl Desk {
    fn new(test: &str, plays: &str, port: Option<u16>, pauses: [f32; 5]) -> Desk {
        let folder = std::env::temp_dir().join(format!("mirrorhand-service-{test}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        fs::create_dir_all(&folder).unwrap();
        let port = port.unwrap_or_else(free);
        fs::write(folder.join("port"), port.to_string()).unwrap();
        fs::write(folder.join("token"), TOKEN).unwrap();
        fs::create_dir(folder.join("installer")).unwrap();
        fs::write(folder.join("installer/port"), free().to_string()).unwrap();
        let command = this(plays, &folder);
        let command = std::iter::once(command.get_program()).chain(command.get_args()).map(OsStr::to_owned).collect();
        let patience = if plays == "plays_a_deaf_one" { 1.0 } else { 10.0 };
        let plan = Plan { command, folder: folder.clone(), port, token: folder.join("token"), pauses, patience };
        let (tell, news) = channel();
        let service = Service::start(plan.clone(), move |n| _ = tell.send(n)).unwrap();
        Desk { folder, plan, news, service }
    }

    fn news(&self) -> News {
        self.news.recv_timeout(Duration::from_secs(30)).expect("something happens")
    }
}

impl Drop for Desk {
    fn drop(&mut self) {
        self.service.end();
        let _ = fs::remove_dir_all(&self.folder);
    }
}

#[test]
fn it_starts_the_service_and_asks_it_to_end() {
    let mut desk = Desk::new("good", "plays_a_good_one", None, [0.0; 5]);
    assert_eq!(desk.news(), News::Started);
    until_answers(desk.plan.port, true);
    desk.service.end();
    assert!(desk.folder.join("goodbye").exists(), "it had time to lift all fingers");
    assert!(!answers(desk.plan.port));
    assert!(desk.news.try_recv().is_err(), "an end that was wanted is not worth a word");
}

#[test]
fn one_that_runs_already_is_left_alone() {
    let server = Server::start(0);
    let mut desk = Desk::new("other", "plays_a_good_one", Some(server.port), [0.0; 5]);
    sleep(Duration::from_millis(600));
    desk.service.end();
    assert!(desk.news.try_recv().is_err() && !desk.folder.join("goodbye").exists());
    assert!(server.log().is_empty() && answers(server.port));
}

#[test]
fn one_that_ends_by_itself_comes_back_and_says_why() {
    let desk = Desk::new("broken", "plays_a_broken_one", None, [0.0, 0.1, 0.1, 0.1, 0.1]);
    for turn in 1..=3 {
        assert_eq!(desk.news(), News::Started);
        assert_eq!(desk.news(), News::Ended(turn, "ModuleNotFoundError: No module named 'mirrorhand'".into()));
    }
}

#[test]
fn the_app_can_end_in_every_pause() {
    let mut desk = Desk::new("pause", "plays_a_broken_one", None, [60.0; 5]);
    assert_eq!((desk.news(), matches!(desk.news(), News::Ended(1, _))), (News::Started, true));
    let start = Instant::now();
    desk.service.end();
    assert!(start.elapsed() < Duration::from_secs(5));
}

#[test]
fn one_that_does_not_listen_is_ended_with_all_that_belongs_to_it() {
    let mut desk = Desk::new("deaf", "plays_a_deaf_one", None, [0.0; 5]);
    assert_eq!(desk.news(), News::Started);
    // The other program answers here, but it belongs to the service, and its key is wrong.
    let installer = fs::read_to_string(desk.folder.join("installer/port")).unwrap().parse().unwrap();
    until_answers(desk.plan.port, true);
    until_answers(installer, true);
    fs::write(desk.folder.join("token"), "wrong").unwrap();
    let start = Instant::now();
    desk.service.end();
    assert!(start.elapsed() >= Duration::from_secs(1), "it had time");
    sleep(Duration::from_millis(300));
    assert!(!answers(desk.plan.port), "nothing is left behind");
    // The installer of a new version ends MirrorHand to replace it. It must not end with it.
    assert!(answers(installer), "except what has left on purpose");
    fs::write(desk.folder.join("token"), TOKEN).unwrap();
    assert!(control::quit(installer, &desk.folder.join("token")));
    until_answers(installer, false);
}

#[test]
fn a_program_that_is_missing_is_reported() {
    let mut desk = Desk::new("missing", "plays_a_good_one", None, [0.0; 5]);
    desk.service.end();
    let plan = Plan { command: words(OsStr::new(r#""C:\does not exist\python.exe" -m mirrorhand"#)), pauses: [60.0; 5], ..desk.plan.clone() };
    let (tell, news) = channel();
    let _service = Service::start(plan, move |n| _ = tell.send(n)).unwrap();
    let News::Ended(1, reason) = news.recv_timeout(Duration::from_secs(10)).unwrap() else { panic!("it cannot have started") };
    assert!(!reason.is_empty());
}

#[test]
fn a_command_line_is_taken_apart_like_windows_does_it() {
    let line = OsStr::new(r#""C:\my programs\python.exe" -m mirrorhand "a b" c"#);
    assert_eq!(words(line), [r"C:\my programs\python.exe", "-m", "mirrorhand", "a b", "c"]);
}
