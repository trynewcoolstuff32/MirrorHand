// SPDX-License-Identifier: FSL-1.1-MIT
//! What has come from the iPhone, or was made here of its picture. A small card in the corner says so for some seconds,
//! without taking the keyboard. From there it can be opened, or pulled into any program.

use std::path::{Path, PathBuf};

use super::view::{Kind, Look, Sheet};
use super::{App, Contact, Effect};
use crate::anim::{Fade, Spring, Time};
use crate::arrival::{self, Content, Image, Layout, Press};
use crate::control::Phase;
use crate::geometry::{Point, Rect, point, rect};
use crate::place::{self, Monitor};
use crate::theme::arrival::{GAP, HEIGHT};
use crate::theme::card::{FOOT_OUT, HIGHEST, SIDE_OUT, WIDTH};
use crate::theme::motion;

/// How long it stays if nobody cares for it, and once the mouse has left it.
const STAYS: f64 = 8.0;
const STAYS_ON: f64 = 2.5;
/// A pull further than this takes the files along.
const SLACK: f32 = 6.0;
/// A finger that has pushed it so far to the right puts it away.
const AWAY: f32 = 50.0;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Grab {
    Button(Press),
    Files(Point),
    Nothing,
}

pub(super) struct Arrival {
    monitor: Monitor,
    /// They all lie in the same folder.
    files: Vec<PathBuf>,
    layout: Option<Layout>,
    picture: Option<Image>,
    seen: Fade,
    /// How far the card above the clock pushes it up.
    lift: Spring,
    until: Time,
    /// The mouse is over it.
    under: bool,
    hover: Option<Press>,
    grab: Option<(Contact, Grab)>,
    /// Windows moves the files with the mouse until the button is released.
    pulled: bool,
}

impl Arrival {
    pub fn new(monitor: Monitor) -> Arrival {
        Arrival {
            monitor,
            files: Vec::new(),
            layout: None,
            picture: None,
            seen: Fade::at(0.0),
            lift: Spring::at(0.0),
            until: 0.0,
            under: false,
            hover: None,
            grab: None,
            pulled: false,
        }
    }

    pub fn is_open(&self) -> bool {
        self.seen.target() > 0.0
    }

    fn shown(&self, now: Time) -> bool {
        self.is_open() || !self.seen.rests(now)
    }

    /// Everything that it and the card below ever need. The window keeps this size, so that nothing trembles.
    fn room(&self) -> Rect {
        let (work, s) = (self.monitor.work, self.monitor.scale);
        let bottom = (work.bottom() - FOOT_OUT * s).round();
        let left = (work.right() - (SIDE_OUT + WIDTH) * s).round();
        let top = (bottom - ((HIGHEST + GAP + HEIGHT) * s).round()).max(work.y);
        rect(left, top, (work.right() - left).round(), bottom - top)
    }

    /// The card where it lies when it has been pushed up so far. While it comes and goes it moves to the side.
    fn body(&self, lift: f32, now: Time) -> Rect {
        let (room, s) = (self.room(), self.monitor.scale);
        let high = (HEIGHT * s).round();
        let aside = (1.0 - self.seen.value(now)) * SIDE_OUT * s;
        rect(room.x + aside, (room.bottom() - high - lift.round()).max(room.y), (WIDTH * s).round(), high)
    }
}

/// Folders of a person have English names on the disk, whatever the language of Windows is.
fn known(name: &str, pictures: &'static str) -> String {
    if name == "Pictures" { pictures.to_owned() } else { name.to_owned() }
}

impl App {
    /// Files have come. They lie on this PC now.
    pub fn arrived(&mut self, files: Vec<PathBuf>, now: Time) {
        let Some(last) = files.last().cloned() else { return };
        let (home, seconds) = (self.monitors_home(), self.seconds(motion::ARRIVAL_IN));
        let arrival = &mut self.arrival;
        let fresh = !arrival.is_open();
        if fresh {
            *arrival = Arrival { seen: arrival.seen, ..Arrival::new(home) };
        }
        arrival.files.retain(|f| f.parent() == last.parent() && !files.contains(f));
        arrival.files.extend(files.into_iter().filter(|f| f.parent() == last.parent()));
        arrival.picture = None;
        arrival.until = now + STAYS;
        arrival.seen.aim(1.0, now, seconds);
        self.out.push(Effect::Picture(last));
        self.refresh_arrival();
        if fresh {
            self.arrival.lift = Spring::at(self.arrival_lift());
        }
    }

    /// The little picture of a file is ready.
    pub fn pictured(&mut self, file: &Path, picture: Image) {
        if self.arrival.files.last().is_some_and(|f| f == file) {
            self.arrival.picture = Some(picture);
        }
    }

    /// Windows has let go of the files. `taken`: another program has them now.
    pub fn pulled(&mut self, taken: bool, now: Time) {
        self.arrival.pulled = false;
        self.arrival.until = now + STAYS_ON;
        if taken {
            self.dismiss(now);
        }
    }

    pub fn arrival_is_open(&self) -> bool {
        self.arrival.is_open()
    }

    pub(super) fn dismiss(&mut self, now: Time) {
        let seconds = self.seconds(motion::ARRIVAL_OUT);
        let arrival = &mut self.arrival;
        arrival.seen.aim(0.0, now, seconds);
        (arrival.grab, arrival.hover) = (None, None);
    }

    /// Where the person looks: at the card if it is open, else at the iPhone.
    fn monitors_home(&self) -> Monitor {
        let iphone = if self.hidden { place::monitor(&self.monitors, point(0.0, 0.0)) } else { self.monitor };
        self.corner.stands_on().unwrap_or(iphone)
    }

    /// How far the card below pushes it up.
    fn arrival_lift(&self) -> f32 {
        let below = self.corner.stands_on().map_or(0.0, |m| self.corner.goal() + GAP * m.scale);
        below.min(self.arrival.room().h - HEIGHT * self.arrival.monitor.scale)
    }

    fn refresh_arrival(&mut self) {
        let words = self.words();
        let files = &self.arrival.files;
        let Some(last) = files.last() else { return };
        let name = |path: Option<&Path>| path.and_then(Path::file_name).unwrap_or_default().to_string_lossy().into_owned();
        // Pictures and films lie in a folder of our own inside of the one that everybody knows.
        let folder = last.parent().filter(|f| !f.ends_with("MirrorHand")).or_else(|| last.parent()?.parent());
        let content = Content {
            name: if files.len() == 1 { name(Some(last)) } else { words.files.replace("{}", &files.len().to_string()) },
            place: words.lies_in.replace("{}", &known(&name(folder), words.pictures)),
            count: files.len(),
            open: words.open,
            reveal: words.reveal,
            close: words.close,
        };
        let layout = Layout::new(&content, &self.env.surface, self.arrival.monitor.scale, &self.letters);
        self.arrival.layout = layout.ok(); // fails only without memory
    }

    // ---- What people do with it

    pub fn arrival_contact(&mut self, contact: Contact, phase: Phase, at: Point, now: Time) {
        self.arrival.hover = self.arrival_under(at, now);
        if phase == Phase::Down {
            let grab = match self.arrival.hover {
                Some(press) => Grab::Button(press),
                None if matches!(contact, Contact::Right | Contact::Middle) => Grab::Nothing,
                None => Grab::Files(at),
            };
            self.arrival.grab = Some((contact, grab));
            return;
        }
        let Some((_, grab)) = self.arrival.grab.filter(|g| g.0 == contact) else { return };
        let s = self.arrival.monitor.scale;
        match grab {
            Grab::Files(from) if contact == Contact::Left && far(from, at) > SLACK * s => {
                // Windows can pull files only with the mouse.
                (self.arrival.grab, self.arrival.pulled) = (None, true);
                self.out.push(Effect::Pull(self.arrival.files.clone()));
            }
            Grab::Files(from) if contact != Contact::Left && at.x - from.x > AWAY * s => self.dismiss(now),
            _ if phase == Phase::Move => {}
            Grab::Button(press) if self.arrival.hover == Some(press) => self.press_arrival(press, now),
            Grab::Files(from) if far(from, at) <= SLACK * s => self.press_arrival(Press::Open, now),
            _ => {}
        }
        if phase == Phase::Up {
            self.arrival.grab = None;
            if contact != Contact::Left {
                self.arrival.hover = None;
            }
        }
    }

    pub fn arrival_cancel(&mut self, contact: Contact) {
        self.arrival.grab.take_if(|g| g.0 == contact);
    }

    pub fn arrival_hover(&mut self, at: Option<Point>, now: Time) {
        self.arrival.under = at.is_some();
        self.arrival.hover = at.and_then(|at| self.arrival_under(at, now));
    }

    fn arrival_under(&self, at: Point, now: Time) -> Option<Press> {
        self.arrival_buttons(now).into_iter().find(|b| b.2.contains(at)).map(|b| b.0)
    }

    pub fn press_arrival(&mut self, press: Press, now: Time) {
        let files = self.arrival.files.clone();
        match press {
            Press::Open if files.len() == 1 => self.out.extend(files.into_iter().map(Effect::Open)),
            Press::Open | Press::Reveal => self.out.push(Effect::Reveal(files)),
            Press::Close => {}
        }
        self.dismiss(now);
    }

    // ---- Time

    pub(super) fn tick_arrival(&mut self, now: Time) {
        if let Some(monitor) = self.corner.stands_on().filter(|m| *m != self.arrival.monitor) {
            self.arrival.monitor = monitor;
            self.refresh_arrival();
        }
        if !self.arrival.shown(now) {
            return;
        }
        let (lift, grow) = (self.arrival_lift(), self.feel(motion::CARD_GROWS));
        let arrival = &mut self.arrival;
        arrival.lift.aim(lift, now, grow);
        if arrival.under || arrival.pulled || arrival.grab.is_some() {
            arrival.until = arrival.until.max(now + STAYS_ON);
        } else if arrival.is_open() && now >= arrival.until {
            self.dismiss(now);
        }
    }

    pub(super) fn arrival_animates(&self, now: Time) -> bool {
        self.arrival.shown(now) && !(self.arrival.seen.rests(now) && self.arrival.lift.rests(now))
    }

    pub(super) fn arrival_next(&self, now: Time) -> Option<Time> {
        self.arrival.is_open().then_some(self.arrival.until).filter(|t| *t > now)
    }

    /// Colours, texts or monitors are others now.
    pub(super) fn arrival_environment(&mut self) {
        let middle = self.arrival.room().center();
        self.arrival.monitor = place::monitor(&self.monitors, middle);
        self.refresh_arrival();
    }

    // ---- What is to be seen

    /// The part of the monitor that both cards use, and its scaling.
    pub(super) fn arrival_room(&self) -> (Rect, f32) {
        (self.arrival.room(), self.arrival.monitor.scale)
    }

    /// Its window, and where the card in it lies on the desktop.
    pub(super) fn arrival_sheet(&self, now: Time) -> Option<(Sheet, Rect)> {
        let (arrival, env) = (&self.arrival, &self.env);
        let layout = arrival.layout.clone().filter(|_| arrival.shown(now))?;
        let place = arrival.room();
        let back = point(-place.x, -place.y);
        let body = arrival.body(arrival.lift.value(now), now);
        let pressed = arrival.grab.and_then(|(_, g)| if let Grab::Button(p) = g { Some(p) } else { None });
        let look = arrival::Look {
            layout,
            picture: arrival.picture.clone(),
            body: body.moved(back),
            hover: arrival.hover,
            pressed: pressed.filter(|p| arrival.hover == Some(*p)),
            surface: env.surface,
            glass: env.glass,
        };
        // Also where it is going to be, so that this need not change with every picture.
        let area = body.with(arrival.body(arrival.lift.target(), now)).moved(back).rounded();
        let sheet = Sheet { kind: Kind::Arrival, place, seen: arrival.seen.value(now), look: Look::Arrival(look.into()), area: Some(area) };
        Some((sheet, body))
    }

    /// Everything that can be pressed on it, with its name and its place on the desktop.
    pub fn arrival_buttons(&self, now: Time) -> Vec<(Press, &'static str, Rect)> {
        let arrival = &self.arrival;
        let Some(layout) = arrival.layout.as_ref().filter(|_| arrival.is_open()) else { return Vec::new() };
        layout.controls(arrival.body(arrival.lift.value(now), now)).collect()
    }

    /// Everything it says, with its place on the desktop.
    pub fn arrival_texts(&self, now: Time) -> Vec<(String, Rect)> {
        let arrival = &self.arrival;
        let Some(layout) = arrival.layout.as_ref().filter(|_| arrival.is_open()) else { return Vec::new() };
        layout.texts(arrival.body(arrival.lift.value(now), now)).map(|(text, place)| (text.to_owned(), place)).collect()
    }
}

fn far(from: Point, to: Point) -> f32 {
    (to.x - from.x).hypot(to.y - from.y)
}
