// SPDX-License-Identifier: FSL-1.1-MIT
//! Starts the other half of MirrorHand, the Python service, and keeps it running.
//!
//! Whoever is there first stays: if the control port answers already, for example because an AI program or a developer
//! has started the service, nothing is started here and nothing is ended here either.

use std::collections::VecDeque;
use std::ffi::{OsStr, OsString};
use std::io::{BufRead, BufReader, ErrorKind};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::os::windows::ffi::OsStringExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use windows::Win32::Foundation::{HANDLE, HLOCAL, LocalFree, WAIT_OBJECT_0};
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_BREAKAWAY_OK, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JobObjectExtendedLimitInformation, SetInformationJobObject,
};
use windows::Win32::System::Threading::{CREATE_NO_WINDOW, CreateEventW, INFINITE, SetEvent, WaitForMultipleObjects, WaitForSingleObject};
use windows::Win32::UI::Shell::CommandLineToArgvW;
use windows::core::{HSTRING, Result};

use crate::{control, log};

/// A command line that starts the service instead of the one that is installed beside this program.
pub const SERVICE: &str = "MIRRORHAND_SERVICE";
/// Seconds until the next start when it has ended by itself.
pub const PAUSES: [f32; 5] = [1.0, 2.0, 5.0, 10.0, 30.0];
/// Seconds between «please quit» and the end by force.
pub const PATIENCE: f32 = 5.0;
/// A service that has run for so long was fine: what comes next is a new problem.
const FINE: Duration = Duration::from_secs(60);
/// How often to look whether somebody else's service is still there.
const LOOK: Duration = Duration::from_secs(5);
/// So many lines are kept. The last one usually says why it has ended.
const LINES: usize = 12;

/// What to start, and how patiently.
#[derive(Clone, Debug)]
pub struct Plan {
    pub command: Vec<OsString>,
    pub folder: PathBuf,
    pub port: u16,
    /// The key of the control port, which the service writes.
    pub token: PathBuf,
    pub pauses: [f32; 5],
    pub patience: f32,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum News {
    Started,
    /// It has ended by itself: how often in a row, and what it said last.
    Ended(usize, String),
}

pub struct Service {
    stop: Arc<Stop>,
    thread: Option<JoinHandle<()>>,
}

/// The command from the environment, or the Python that the installer puts beside this program.
pub fn command() -> Option<(Vec<OsString>, PathBuf)> {
    if let Some(line) = std::env::var_os(SERVICE).filter(|l| !l.is_empty()) {
        return Some((words(&line), std::env::current_dir().ok()?));
    }
    let folder = std::env::current_exe().ok()?.parent()?.to_owned();
    let python = folder.join("python").join("python.exe");
    python.exists().then(|| (vec![python.into(), "-m".into(), "mirrorhand".into()], folder))
}

/// A command line, taken apart the way Windows does it.
pub fn words(line: &OsStr) -> Vec<OsString> {
    let mut count = 0;
    unsafe {
        let words = CommandLineToArgvW(&HSTRING::from(line), &mut count);
        if words.is_null() {
            return Vec::new();
        }
        let list = (0..count as usize).map(|i| OsString::from_wide((*words.add(i)).as_wide())).collect();
        LocalFree(Some(HLOCAL(words.cast())));
        list
    }
}

impl Service {
    /// Looks after the service on a thread of its own until `end`.
    pub fn start(plan: Plan, tell: impl Fn(News) + Send + 'static) -> Result<Service> {
        let stop = Arc::new(Stop::new()?);
        let stopped = stop.clone();
        let thread = thread::Builder::new().name("service".into()).spawn(move || watch(&plan, &stopped, &tell))?;
        Ok(Service { stop, thread: Some(thread) })
    }

    /// Ends what was started here, and returns once it is gone.
    pub fn end(&mut self) {
        self.stop.now();
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

impl Drop for Service {
    fn drop(&mut self) {
        self.end();
    }
}

fn watch(plan: &Plan, stop: &Stop, tell: &dyn Fn(News)) {
    let mut failures = 0;
    loop {
        if answers(plan.port) {
            failures = 0;
            if stop.within(LOOK) {
                return;
            }
            continue;
        }
        let began = Instant::now();
        let last_words = match Running::start(plan) {
            Ok(mut running) => {
                tell(News::Started);
                if !running.ends_before(stop) {
                    return running.end(plan);
                }
                running.last_words()
            }
            Err(e) => e.to_string(),
        };
        failures = if began.elapsed() >= FINE { 1 } else { failures + 1 };
        log::note(&format!("the service has ended after {:.0} s: {last_words}", began.elapsed().as_secs_f32()));
        tell(News::Ended(failures, last_words));
        let pause = plan.pauses[failures.min(plan.pauses.len()) - 1];
        if stop.within(Duration::from_secs_f32(pause)) {
            return;
        }
    }
}

fn answers(port: u16) -> bool {
    TcpStream::connect_timeout(&SocketAddr::from((Ipv4Addr::LOCALHOST, port)), Duration::from_millis(500)).is_ok()
}

/// Set once, when this program wants to end.
struct Stop(OwnedHandle);

impl Stop {
    fn new() -> Result<Stop> {
        Ok(Stop(unsafe { OwnedHandle::from_raw_handle(CreateEventW(None, true, false, None)?.0) }))
    }

    fn now(&self) {
        let _ = unsafe { SetEvent(HANDLE(self.0.as_raw_handle())) };
    }

    fn within(&self, time: Duration) -> bool {
        unsafe { WaitForSingleObject(HANDLE(self.0.as_raw_handle()), time.as_millis() as u32) == WAIT_OBJECT_0 }
    }
}

struct Running {
    child: Child,
    /// Closing it ends the service and all that it has started. Windows does that too if this program crashes.
    job: Option<OwnedHandle>,
    listener: Option<JoinHandle<()>>,
    lines: Arc<Mutex<VecDeque<String>>>,
}

impl Running {
    fn start(plan: &Plan) -> std::io::Result<Running> {
        let Some((program, arguments)) = plan.command.split_first() else { return Err(ErrorKind::NotFound.into()) };
        let mut command = Command::new(program);
        command.args(arguments).current_dir(&plan.folder).creation_flags(CREATE_NO_WINDOW.0);
        let mut child = command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::piped()).spawn()?;
        let job = tie(&child).map_err(|e| log::note(&format!("the service would survive a crash: {e}"))).ok();
        let lines = Arc::new(Mutex::new(VecDeque::new()));
        let kept = lines.clone();
        let listener = child.stderr.take().map(|errors| {
            thread::spawn(move || {
                for line in BufReader::new(errors).split(b'\n').map_while(|l| l.ok()) {
                    let line = String::from_utf8_lossy(&line).trim().to_owned();
                    if let Ok(mut kept) = kept.lock()
                        && !line.is_empty()
                    {
                        kept.push_back(line);
                        if kept.len() > LINES {
                            kept.pop_front();
                        }
                    }
                }
            })
        });
        Ok(Running { child, job, listener, lines })
    }

    /// Waits. False if this program wants to end first.
    fn ends_before(&self, stop: &Stop) -> bool {
        let both = [HANDLE(stop.0.as_raw_handle()), HANDLE(self.child.as_raw_handle())];
        unsafe { WaitForMultipleObjects(&both, false, INFINITE) != WAIT_OBJECT_0 }
    }

    fn last_words(&mut self) -> String {
        let code = self.child.wait().ok().and_then(|s| s.code()).unwrap_or(-1);
        // What it has started may still hold the other end of the line.
        self.job = None;
        self.listener.take().map(JoinHandle::join);
        let line = self.lines.lock().ok().and_then(|l| l.back().cloned());
        line.unwrap_or_else(|| format!("code {code}"))
    }

    /// Politely, so that no finger stays on the iPhone, and by force if that does not help.
    fn end(&mut self, plan: &Plan) {
        let until = Instant::now() + Duration::from_secs_f32(plan.patience);
        let mut asked = false;
        while Instant::now() < until {
            if !matches!(self.child.try_wait(), Ok(None)) {
                return;
            }
            // One that has only just started does not listen yet.
            asked = asked || control::quit(plan.port, &plan.token);
            thread::sleep(Duration::from_millis(50));
        }
        log::note("the service does not end by itself");
        self.job = None;
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn tie(child: &Child) -> Result<OwnedHandle> {
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    // The service starts the installer of a new version. That one ends this program, so it has to be able to leave.
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
    unsafe {
        let job = OwnedHandle::from_raw_handle(CreateJobObjectW(None, None)?.0);
        let (handle, size) = (HANDLE(job.as_raw_handle()), size_of_val(&limits) as u32);
        SetInformationJobObject(handle, JobObjectExtendedLimitInformation, (&raw const limits).cast(), size)?;
        AssignProcessToJobObject(handle, HANDLE(child.as_raw_handle()))?;
        Ok(job)
    }
}
